"""Module « Sondages » : sondages à boutons, choix unique ou multiple, résultats en direct ou à la fin."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any

import discord

from discordiabot.i18n import _, lazy_gettext, ngettext
from discordiabot.modules.base import Module

from . import logic
from .repo import SCHEMA, Repo
from .views import PollVoteButton, build_embed, build_view

log = logging.getLogger("discordiabot.polls")


class PollError(Exception):
    """Erreur avec un message déjà traduit, prêt à afficher."""


def _error_text(exc: Exception) -> str:
    if isinstance(exc, discord.Forbidden):
        return _("permissions insuffisantes dans le salon (voir, envoyer des messages, intégrer des liens)")
    if isinstance(exc, discord.HTTPException):
        return _("erreur Discord %(status)s : %(text)s", status=exc.status, text=exc.text)[:300]
    return str(exc)[:300] or exc.__class__.__name__


class PollsModule(Module):
    name = "polls"
    member_data = {'polls_votes': ('user_id',)}
    group = "Communauté"  # i18n: ok
    nav_order = 4
    title = lazy_gettext("Sondages")
    description = lazy_gettext(
        "Sondages à boutons : choix unique ou multiple, anonymes ou non, résultats en direct ou à la fin.")
    icon = "📊"
    glyph = "poll"
    enabled_by_default = False
    default_config: dict[str, Any] = {"allow_everyone": False, "default_channel_id": ""}
    schema = SCHEMA

    #: anti-rebond des mises à jour de l'embed (secondes)
    refresh_delay: float = 3.0

    def __init__(self, core):
        super().__init__(core)
        self._lock: asyncio.Lock | None = None
        self._pending: dict[int, asyncio.Task] = {}
        self._items_registered = False

    @property
    def repo(self) -> Repo:
        return Repo(self.core.db)

    @property
    def lock(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    @staticmethod
    def now() -> datetime:
        return datetime.now(logic.UTC)

    def cog(self):
        from .cog import PollsCog

        return PollsCog(self)

    def router(self):
        from .web import build_router

        return build_router(self)

    async def on_ready(self) -> None:
        if not self._items_registered and self.core.bot is not None:
            self.core.bot.add_dynamic_items(PollVoteButton)
            self._items_registered = True

    # --- Discord ----------------------------------------------------------------------------------
    async def _channel(self, channel_id: Any):
        channel = self.core.channel(channel_id)
        if channel is None and self.core.bot is not None and str(channel_id or "").isdigit():
            try:
                channel = await self.core.bot.fetch_channel(int(channel_id))
            except discord.HTTPException:
                channel = None
        return channel

    async def refresh_message(self, pid: int) -> bool:
        try:
            poll = await self.repo.get(pid)
            if not poll or not poll.get("message_id"):
                return False
            channel = await self._channel(poll["channel_id"])
            if channel is None:
                return False
            votes = await self.repo.votes(pid)
            with self.server_locale():
                embed, view = build_embed(poll, votes), build_view(poll)
            await channel.get_partial_message(int(poll["message_id"])).edit(embed=embed, view=view)
            return True
        except Exception:
            log.warning("polls : mise à jour du message %s impossible", pid, exc_info=True)
            return False

    def schedule_refresh(self, pid: int) -> None:
        if pid in self._pending and not self._pending[pid].done():
            return

        async def later():
            try:
                await asyncio.sleep(self.refresh_delay)
            finally:
                self._pending.pop(pid, None)
            await self.refresh_message(pid)

        self._pending[pid] = asyncio.create_task(later())

    async def create(self, *, channel_id: Any, question: str, options: list[dict[str, str]], multiple: bool = False,
                     anonymous: bool = True, live_results: bool = True, ends_at: datetime | None = None,
                     required_role_id: str = "", created_by: Any = None) -> dict[str, Any]:
        """Enregistre et publie un sondage. Lève PollError."""
        errors = logic.validate_poll(question, options)
        if errors:
            raise PollError(" ".join(errors))
        if not self.core.connected:
            raise PollError(_("Le bot est hors ligne : impossible de publier le sondage."))
        if not await self.is_enabled():
            raise PollError(_("Le module Sondages est désactivé."))
        channel = await self._channel(channel_id)
        if channel is None:
            raise PollError(_("Salon introuvable."))
        pid = await self.repo.create({
            "channel_id": str(channel_id), "question": question.strip(),
            "options": options, "multiple": multiple, "anonymous": anonymous, "live_results": live_results,
            "ends_at_utc": logic.to_iso(ends_at) if ends_at else None,
            "required_role_id": str(required_role_id or ""), "created_by": str(created_by) if created_by else None,
        })
        poll = await self.repo.get(pid)
        try:
            with self.server_locale():
                embed, view = build_embed(poll, []), build_view(poll)
            msg = await channel.send(embed=embed, view=view, allowed_mentions=discord.AllowedMentions.none())
        except Exception as exc:  # noqa: BLE001
            await self.repo.delete(pid)
            raise PollError(_("Publication impossible : %(error)s", error=_error_text(exc))) from exc
        await self.repo.set_message(pid, msg.id)
        poll = await self.repo.get(pid)
        with self.server_locale():
            embed = discord.Embed(title=_("📊 Sondage créé"), color=0x3498DB)
            embed.add_field(name=_("Question"), value=poll["question"][:1024], inline=False)
            embed.add_field(name=_("Salon"), value=f"<#{poll['channel_id']}>")
            embed.add_field(name=_("Créé par"), value=f"<@{created_by}>" if created_by else _("tableau de bord"))
        await self.core.emit_log(embed, "polls")
        return poll

    # --- votes ------------------------------------------------------------------------------------
    @staticmethod
    async def _reply(interaction: discord.Interaction, message: str) -> None:
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)

    async def vote(self, pid: int, user_id: Any, index: int) -> tuple[set[int], str]:
        """Applique un clic (sans contrôle d'accès). Renvoie (nouveau choix, action)."""
        poll = await self.repo.get(pid)
        if not poll:
            raise PollError(_("Ce sondage n'existe plus."))
        n = len(logic.load_options(poll["options"]))
        if not 0 <= index < n:
            raise PollError(_("Cette option n'existe plus."))
        current = await self.repo.user_choice(pid, user_id)
        choice, action = logic.apply_vote(current, index, bool(poll["multiple"]))
        await self.repo.set_choice(pid, user_id, choice)
        return choice, action

    async def handle_vote(self, interaction: discord.Interaction, pid: int, index: int) -> None:
        with self.member_locale(interaction):
            await self._handle_vote(interaction, pid, index)

    async def _handle_vote(self, interaction: discord.Interaction, pid: int, index: int) -> None:
        if not await self.is_enabled():
            await self._reply(interaction, _("Les sondages sont momentanément désactivés. Réessaie plus tard."))
            return
        poll = await self.repo.get(pid)
        if not poll:
            await self._reply(interaction, _("Ce sondage n'existe plus."))
            return
        ends = logic.parse_utc(poll.get("ends_at_utc"))
        if poll["status"] != "running" or (ends is not None and ends <= self.now()):
            await self._reply(interaction, _("⌛ Ce sondage est terminé : les votes sont clos."))
            return
        member = interaction.user
        if poll.get("required_role_id"):
            role_ids = {str(r.id) for r in getattr(member, "roles", [])}
            if str(poll["required_role_id"]) not in role_ids:
                role = interaction.guild.get_role(int(poll["required_role_id"])) if interaction.guild else None
                name = f"**{role.name}**" if role else _("requis")
                await self._reply(interaction, _("🔒 Il te faut le rôle %(name)s pour voter à ce sondage.", name=name))
                return
        try:
            choice, action = await self.vote(pid, member.id, index)
        except PollError as exc:
            await self._reply(interaction, str(exc))
            return
        options = logic.load_options(poll["options"])
        await self._reply(interaction, logic.vote_message(action, options, choice, index, bool(poll["live_results"])))
        self.schedule_refresh(pid)

    # --- fin --------------------------------------------------------------------------------------
    async def end(self, pid: int, now: datetime | None = None) -> tuple[bool, str]:
        async with self.lock:
            poll = await self.repo.get(pid)
            if not poll:
                return False, _("Sondage introuvable.")
            if poll["status"] != "running":
                return False, _("Ce sondage est déjà terminé.")
            await self.repo.close(pid, logic.to_iso(now or self.now()))
            task = self._pending.pop(pid, None)
            if task:
                task.cancel()
            poll = await self.repo.get(pid)
            votes = await self.repo.votes(pid)
            options = logic.load_options(poll["options"])
            counts, voters = logic.tally(votes, len(options))
            win = logic.winners(options, counts)
            await self.refresh_message(pid)
            channel = await self._channel(poll["channel_id"]) if self.core.bot is not None else None
            if channel is not None and poll.get("message_id"):
                with self.server_locale():
                    voters_text = ngettext("%(n)s votant", "%(n)s votants", voters)
                    text = (_("📊 Le sondage **%(question)s** est terminé ! ", question=poll["question"])
                            + (_("Résultat : 🏆 %(winners)s (%(voters)s).", winners=" / ".join(win), voters=voters_text)
                               if win else _("Personne n'a voté.")))
                try:
                    await channel.send(text, allowed_mentions=discord.AllowedMentions.none(),
                                       reference=discord.MessageReference(
                                           message_id=int(poll["message_id"]), channel_id=int(poll["channel_id"]),
                                           fail_if_not_exists=False))
                except Exception:
                    log.warning("polls : annonce de fin %s impossible", pid, exc_info=True)
            with self.server_locale():
                embed = discord.Embed(title=_("📊 Sondage terminé"), color=0x95A5A6,
                                      description="\n".join(logic.results_lines(options, counts))[:4000])
                embed.add_field(name=_("Question"), value=poll["question"][:1024], inline=False)
                embed.add_field(name=_("Votants"), value=str(voters))
                embed.add_field(name=_("Salon"), value=f"<#{poll['channel_id']}>")
            await self.core.emit_log(embed, "polls")
        return True, _("Sondage « %(question)s » terminé.", question=poll["question"])

    async def delete(self, pid: int) -> tuple[bool, str]:
        poll = await self.repo.get(pid)
        if not poll:
            return False, _("Sondage introuvable.")
        if poll.get("message_id") and self.core.connected:
            channel = await self._channel(poll["channel_id"])
            if channel is not None:
                try:
                    await channel.get_partial_message(int(poll["message_id"])).delete()
                except Exception:
                    log.info("polls : message du sondage %s déjà supprimé ou inaccessible", pid)
        await self.repo.delete(pid)
        return True, _("Sondage « %(question)s » supprimé.", question=poll["question"])

    async def tick(self, now: datetime | None = None) -> int:
        """Termine les sondages échus (y compris après une coupure). Ne lève pas."""
        try:
            if not self.core.connected or not await self.is_enabled():
                return 0
            now = now or self.now()
            due = await self.repo.due(logic.to_iso(now))
            for poll in due:
                try:
                    await self.end(poll["id"], now)
                except Exception:
                    log.exception("polls : fin du sondage %s", poll.get("id"))
            return len(due)
        except Exception:
            log.exception("polls : tick")
            return 0
