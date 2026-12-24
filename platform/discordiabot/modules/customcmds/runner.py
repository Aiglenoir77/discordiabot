"""Exécution d'une commande personnalisée (préfixe ou slash)."""
from __future__ import annotations

import contextlib
import logging
from typing import TYPE_CHECKING, Any

import discord

from discordiabot.i18n import _

from . import logic

if TYPE_CHECKING:
    from .module import CustomCommandsModule

log = logging.getLogger("discordiabot.customcmds")

#: seules les mentions d'utilisateurs notifient (jamais @everyone/@here ni les rôles)
ALLOWED_MENTIONS = discord.AllowedMentions(everyone=False, roles=False, users=True, replied_user=True)


def build_message(cmd: dict[str, Any], values: dict[str, Any]) -> tuple[str | None, discord.Embed | None]:
    """(contenu, embed) de la réponse, variables remplacées."""
    if cmd.get("response_type") == "embed":
        title = logic.render(cmd.get("embed_title") or "", values)[:256]
        desc = logic.render(cmd.get("embed_description") or "", values)[: logic.EMBED_DESCRIPTION_MAX]
        embed = discord.Embed(title=title or None, description=desc or None,
                              colour=logic.parse_color(cmd.get("embed_color")))
        img = (cmd.get("embed_image_url") or "").strip()
        if img.startswith(("http://", "https://")):
            embed.set_image(url=logic.render(img, values))
        footer = logic.render(cmd.get("embed_footer") or "", values)[:2048]
        if footer:
            embed.set_footer(text=footer)
        content = logic.render(cmd.get("content") or "", values)[: logic.CONTENT_MAX] or None
        return content, embed
    text = logic.render(cmd.get("content") or "", values)[: logic.CONTENT_MAX]
    return (text or None), None


class Responder:
    kind = "prefix"

    async def send(self, cmd: dict[str, Any], content: str | None, embed: discord.Embed | None) -> None: ...
    async def notice(self, text: str) -> None: ...
    async def prepare(self, cmd: dict[str, Any]) -> None: ...
    async def finish(self, cmd: dict[str, Any], sent: bool, summary: str) -> None: ...


class PrefixResponder(Responder):
    kind = "prefix"

    def __init__(self, message: discord.Message):
        self.message = message

    async def send(self, cmd, content, embed) -> None:
        kwargs: dict[str, Any] = {"content": content, "allowed_mentions": ALLOWED_MENTIONS}
        if embed is not None:
            kwargs["embed"] = embed
        if cmd.get("dm"):
            try:
                await self.message.author.send(**kwargs)
                return
            except discord.Forbidden:
                await self.message.channel.send(_("%(user)s, je ne peux pas t'envoyer de message privé (MP fermés ?).",
                                                  user=self.message.author.mention),
                                                allowed_mentions=ALLOWED_MENTIONS, delete_after=15)
                return
        if cmd.get("reply"):
            await self.message.reply(**kwargs)
        else:
            await self.message.channel.send(**kwargs)

    async def notice(self, text: str) -> None:
        await self.message.reply(text, allowed_mentions=ALLOWED_MENTIONS, delete_after=15)

    async def finish(self, cmd, sent, summary) -> None:
        if not sent and summary and not cmd.get("delete_trigger"):
            with contextlib.suppress(discord.HTTPException):
                await self.message.add_reaction("✅")
        if cmd.get("delete_trigger"):
            with contextlib.suppress(discord.Forbidden, discord.NotFound, discord.HTTPException):
                await self.message.delete()


class SlashResponder(Responder):
    kind = "slash"

    def __init__(self, interaction: discord.Interaction):
        self.interaction = interaction

    async def _send(self, **kwargs: Any) -> None:
        kwargs.setdefault("allowed_mentions", ALLOWED_MENTIONS)
        if self.interaction.response.is_done():
            await self.interaction.followup.send(**kwargs)
        else:
            await self.interaction.response.send_message(**kwargs)

    async def prepare(self, cmd) -> None:
        if not self.interaction.response.is_done():
            await self.interaction.response.defer(ephemeral=bool(cmd.get("ephemeral") or cmd.get("dm")),
                                                  thinking=True)

    async def send(self, cmd, content, embed) -> None:
        kwargs: dict[str, Any] = {"content": content}
        if embed is not None:
            kwargs["embed"] = embed
        if cmd.get("dm"):
            try:
                await self.interaction.user.send(allowed_mentions=ALLOWED_MENTIONS, **kwargs)
                await self._send(content=_("📬 Réponse envoyée en message privé."), ephemeral=True)
            except discord.Forbidden:
                await self._send(content=_("Je ne peux pas t'envoyer de message privé (MP fermés ?)."), ephemeral=True)
            return
        await self._send(ephemeral=bool(cmd.get("ephemeral")), **kwargs)

    async def notice(self, text: str) -> None:
        await self._send(content=text, ephemeral=True)

    async def finish(self, cmd, sent, summary) -> None:
        if not sent:
            await self._send(content=summary or _("✅ C'est fait."), ephemeral=True)


async def apply_roles(cmd: dict[str, Any], member: Any, guild: discord.Guild, label: str,
                      reason: str | None = None) -> tuple[list[discord.Role], list[discord.Role], str]:
    """Applique ajout / retrait / bascule à l'auteur. (ajoutés, retirés, message d'erreur)."""
    if not logic.has_role_actions(cmd) or not isinstance(member, discord.Member):
        return [], [], ""
    add_ids, remove_ids = logic.role_changes([r.id for r in member.roles], cmd)
    to_add = [r for r in (guild.get_role(int(i)) for i in add_ids) if r is not None]
    to_remove = [r for r in (guild.get_role(int(i)) for i in remove_ids) if r is not None]
    missing = len(add_ids) + len(remove_ids) - len(to_add) - len(to_remove)
    if reason is None:
        reason = _("Commande personnalisée %(label)s", label=label)
    error = ""
    try:
        if to_add:
            await member.add_roles(*to_add, reason=reason)
        if to_remove:
            await member.remove_roles(*to_remove, reason=reason)
    except discord.Forbidden:
        return [], [], _("⚠️ Je n'ai pas pu modifier tes rôles : il me faut la permission « Gérer les rôles » "
                         "et mon rôle doit être placé au-dessus des rôles concernés. Préviens un administrateur.")
    except discord.HTTPException as e:
        log.warning("Rôles de la commande %s : %s", label, e)
        return [], [], _("⚠️ Discord a refusé la modification des rôles, réessaie plus tard.")
    if missing:
        error = _("⚠️ Un ou plusieurs rôles configurés pour cette commande n'existent plus.")
    return to_add, to_remove, error


def role_summary(added: list[discord.Role], removed: list[discord.Role]) -> str:
    parts = []
    if added:
        parts.append(_("✅ Rôle(s) ajouté(s) : %(roles)s", roles=", ".join(r.mention for r in added)))
    if removed:
        parts.append(_("➖ Rôle(s) retiré(s) : %(roles)s", roles=", ".join(r.mention for r in removed)))
    return "\n".join(parts)


def log_embed(*, user: Any, channel: Any, label: str, added: list, removed: list, error: str) -> discord.Embed:
    embed = discord.Embed(
        title=_("✨ Commande personnalisée"),
        description=_("%(user)s a utilisé `%(label)s` dans %(channel)s", user=getattr(user, "mention", user),
                      label=label, channel=getattr(channel, "mention", "?")),
        colour=0xE67E22 if error else 0x5865F2,
    )
    if added:
        embed.add_field(name=_("Rôles ajoutés"), value=", ".join(r.mention for r in added)[:1024], inline=False)
    if removed:
        embed.add_field(name=_("Rôles retirés"), value=", ".join(r.mention for r in removed)[:1024], inline=False)
    if error:
        embed.add_field(name=_("Erreur"), value=error[:1024], inline=False)
    embed.set_footer(text=_("Membre : %(id)s", id=getattr(user, "id", "")))
    return embed


async def execute(module: "CustomCommandsModule", cmd: dict[str, Any], *, user: Any, guild: discord.Guild,
                  channel: Any, args: str, responder: Responder, label: str) -> None:
    """Contrôles (salon, rôles, délai), compteur, actions de rôles, réponse, journal."""
    slash = responder.kind == "slash"
    cfg = await module.get_config()
    role_ids = [r.id for r in getattr(user, "roles", [])]
    access = logic.check_access(cmd, role_ids, getattr(channel, "id", None))
    base_values = logic.context_values(user=user, guild=guild, channel=channel, args=args, uses=cmd.get("uses", 0))
    if access == "channel":
        if slash:
            await responder.notice(_("Cette commande n'est pas disponible dans ce salon."))
        return
    if access == "role":
        msg = logic.render(cfg.get("permission_message") or "", base_values).strip()
        if msg:
            await responder.notice(msg[:2000])
        elif slash:
            await responder.notice(_("⛔ Tu n'as pas la permission d'utiliser cette commande."))
        return
    left = module.cooldowns.hit(cmd["id"], getattr(user, "id", 0), int(cmd.get("cooldown_seconds") or 0))
    if left > 0:
        if slash or not cfg.get("silent_cooldown"):
            await responder.notice(_("⏳ Patiente encore %(delay)s avant de réutiliser cette commande.",
                                     delay=logic.format_seconds(left)))
        return

    if logic.has_role_actions(cmd):
        await responder.prepare(cmd)
    uses = await module.repo.increment_uses(cmd["id"])
    values = {**base_values, "uses": str(uses)}
    with module.server_locale():
        reason = _("Commande personnalisée %(label)s", label=label)
    added, removed, error = await apply_roles(cmd, user, guild, label, reason)
    content, embed = build_message(cmd, values)
    sent = False
    if content or embed:
        await responder.send(cmd, content, embed)
        sent = True
    summary = role_summary(added, removed)
    if error:
        await responder.notice(error)
        sent = sent or slash
    await responder.finish(cmd, sent, summary)
    if logic.has_role_actions(cmd):
        with module.server_locale():
            emb = log_embed(user=user, channel=channel, label=label, added=added, removed=removed, error=error)
        await module.core.emit_log(emb, "customcmds")
