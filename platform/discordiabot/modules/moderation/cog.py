"""Commandes slash de modération."""
from __future__ import annotations

import functools
import logging
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

import discord
from discord import app_commands
from discord.app_commands import locale_str
from discord.ext import commands

from discordiabot.i18n import _, lazy_gettext

from . import logic
from .embeds import log_embed

if TYPE_CHECKING:
    from .module import ModerationModule

log = logging.getLogger("discordiabot.moderation")

REASON_MAX = 400


def _localized(func):
    """Les réponses d'une commande slash sont dans la langue du client Discord du membre."""
    @functools.wraps(func)
    async def wrapper(self, interaction, *args, **kwargs):
        with self.module.member_locale(interaction):
            return await func(self, interaction, *args, **kwargs)
    return wrapper


def _name(user: discord.abc.User) -> str:
    return str(user)


def _mention(user: discord.abc.User) -> str:
    return f"{user.mention} ({user})"


class ModerationCog(commands.Cog, name="Modération"):  # i18n: ok
    def __init__(self, module: "ModerationModule"):
        self.module = module
        self.core = module.core

    # --- garde-fous ----------------------------------------------------------------------
    async def _guard(self, interaction: discord.Interaction) -> bool:
        if interaction.guild is None:
            await self._reply(interaction, _("Cette commande s'utilise uniquement sur un serveur."))
            return False
        if not await self.module.is_enabled():
            await self._reply(interaction, _("Le module Modération est désactivé."))
            return False
        return True

    @staticmethod
    async def _reply(interaction: discord.Interaction, text: str | None, **kwargs: Any) -> None:
        if interaction.response.is_done():
            await interaction.followup.send(text, ephemeral=True, **kwargs)
        else:
            await interaction.response.send_message(text, ephemeral=True, **kwargs)

    @staticmethod
    def _check(interaction: discord.Interaction, target: discord.abc.User) -> str | None:
        guild = interaction.guild
        actor = interaction.user
        me = guild.me
        return logic.check_target(
            actor_id=actor.id,
            target_id=target.id,
            owner_id=guild.owner_id,
            target_is_bot=target.bot,
            actor_top=actor.top_role.position if isinstance(actor, discord.Member) else None,
            target_top=target.top_role.position if isinstance(target, discord.Member) else None,
            bot_top=me.top_role.position if me else None,
        )

    async def _record(self, interaction: discord.Interaction, *, target_id: int | str, target_name: str,
                      action: str, reason: str | None, duration: int | None = None,
                      source: str = "discord", moderator: discord.abc.User | None = None) -> int:
        moderator = moderator or interaction.user
        return await self.module.repo.add(
            guild_id=interaction.guild.id, user_id=target_id, user_name=target_name,
            moderator_id=moderator.id, moderator_name=_name(moderator), action=action,
            reason=reason or "", duration_seconds=duration, source=source,
        )

    def _audit(self, user: discord.abc.User, reason: str | None) -> str:
        """Raison du journal d'audit Discord, dans la langue du serveur."""
        with self.module.server_locale():
            return logic.audit_reason(_name(user), reason)

    async def _log(self, **kwargs: Any) -> None:
        with self.module.server_locale():
            embed = log_embed(**kwargs)
        await self.core.emit_log(embed, "moderation")

    async def _dm(self, guild: discord.Guild, user: discord.abc.User, action: str, reason: str | None,
                  duration: int | None = None) -> bool:
        return await self.module.send_dm(user, server=guild.name, action=action, reason=reason,
                                         duration=duration)

    @staticmethod
    def _dm_note(sent: bool) -> str:
        return " " + _("(MP envoyé)") if sent else ""

    # --- sanctions automatiques ------------------------------------------------------------
    async def _escalate(self, interaction: discord.Interaction, member: discord.Member) -> str:
        """Applique le palier atteint après un avertissement. Renvoie une phrase pour la réponse."""
        guild = interaction.guild
        count, step = await self.module.escalation_for(guild.id, member.id)
        if not step:
            return ""
        cfg = await self.module.get_config()
        if logic.is_exempt([r.id for r in member.roles], cfg.get("exempt_roles")):
            return "\n" + _("Palier de %(count)s avertissements atteint, mais ce membre est exempté des sanctions automatiques.", count=count)
        me = guild.me
        if me and member.top_role.position >= me.top_role.position:
            return "\n" + _("⚠️ Palier de %(count)s avertissements atteint, mais mon rôle est trop bas pour sanctionner.", count=count)
        action, duration = step["action"], step.get("duration_seconds") or None
        with self.module.server_locale():
            reason = _("Sanction automatique : %(count)s avertissements", count=count)
        bot_user = me or self.core.bot.user
        dm_sent = await self._dm(guild, member, action, reason, duration)  # avant expulsion/bannissement
        try:
            if action == "timeout":
                await member.timeout(timedelta(seconds=duration), reason=reason)
            elif action == "kick":
                await member.kick(reason=reason)
            elif action == "ban":
                await guild.ban(member, reason=reason, delete_message_seconds=0)
        except (discord.Forbidden, discord.HTTPException) as e:
            log.warning("Sanction automatique impossible : %s", e)
            return "\n" + _("⚠️ Palier de %(count)s avertissements atteint, mais la sanction a échoué (%(error)s).",
                            count=count, error=e.__class__.__name__)
        iid = await self._record(interaction, target_id=member.id, target_name=_name(member), action=action,
                                 reason=reason, duration=duration if action == "timeout" else None,
                                 source="auto", moderator=bot_user)
        await self._log(action=action, target=_mention(member), moderator=_mention(bot_user), reason=reason,
                        duration=duration if action == "timeout" else None, infraction_id=iid, source="auto")
        label = str(logic.ACTION_LABELS[action]).lower()
        if action == "timeout":
            label = _("%(label)s de %(duration)s", label=label, duration=logic.format_duration(duration))
        return "\n" + _("⚙️ Sanction automatique (%(count)s avertissements) : %(label)s%(dm)s.",
                        count=count, label=label, dm=self._dm_note(dm_sent))

    # --- commandes -------------------------------------------------------------------------
    @app_commands.command(name="warn", description=locale_str("Avertir un membre"))
    @app_commands.rename(membre=locale_str("membre"), raison=locale_str("raison"))
    @app_commands.describe(membre=locale_str("Membre à avertir"), raison=locale_str("Raison de l'avertissement"))
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.guild_only()
    @_localized
    async def warn(self, interaction: discord.Interaction, membre: discord.Member,
                   raison: app_commands.Range[str, 1, REASON_MAX]) -> None:
        if not await self._guard(interaction):
            return
        if err := self._check(interaction, membre):
            return await self._reply(interaction, err)
        await interaction.response.defer(ephemeral=True, thinking=True)
        iid = await self._record(interaction, target_id=membre.id, target_name=_name(membre),
                                 action="warn", reason=raison)
        dm_sent = await self._dm(interaction.guild, membre, "warn", raison)
        count = await self.module.repo.count_active_warns(interaction.guild.id, membre.id)
        await self._log(action="warn", target=_mention(membre), moderator=_mention(interaction.user),
                        reason=raison, infraction_id=iid,
                        extra={lazy_gettext("Avertissements actifs"): str(count)})
        extra = await self._escalate(interaction, membre)
        await self._reply(interaction, _("⚠️ %(member)s a été averti (n° %(id)s, %(count)s avertissement(s) actif(s))%(dm)s.",
                                         member=membre.mention, id=iid, count=count,
                                         dm=self._dm_note(dm_sent)) + extra)

    @app_commands.command(name="timeout", description=locale_str("Exclure temporairement un membre (28 jours max)"))
    @app_commands.rename(membre=locale_str("membre"), duree=locale_str("durée"), raison=locale_str("raison"))
    @app_commands.describe(membre=locale_str("Membre à exclure"), duree=locale_str("Durée : 10m, 2h, 1d, 1w, 1h30m…"),
                           raison=locale_str("Raison de l'exclusion"))
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.guild_only()
    @_localized
    async def timeout(self, interaction: discord.Interaction, membre: discord.Member, duree: str,
                      raison: app_commands.Range[str, 1, REASON_MAX] | None = None) -> None:
        if not await self._guard(interaction):
            return
        if err := self._check(interaction, membre):
            return await self._reply(interaction, err)
        try:
            seconds = logic.parse_duration(duree)
        except logic.DurationError as e:
            return await self._reply(interaction, str(e))
        try:
            await membre.timeout(timedelta(seconds=seconds),
                                 reason=self._audit(interaction.user, raison))
        except discord.Forbidden:
            return await self._reply(interaction, _("Je n'ai pas la permission d'exclure ce membre."))
        iid = await self._record(interaction, target_id=membre.id, target_name=_name(membre),
                                 action="timeout", reason=raison, duration=seconds)
        dm_sent = await self._dm(interaction.guild, membre, "timeout", raison, seconds)
        await self._log(action="timeout", target=_mention(membre), moderator=_mention(interaction.user),
                        reason=raison, duration=seconds, infraction_id=iid)
        await self._reply(interaction, _("🔇 %(member)s est exclu pour %(duration)s (n° %(id)s)%(dm)s.",
                                         member=membre.mention, duration=logic.format_duration(seconds), id=iid,
                                         dm=self._dm_note(dm_sent)))

    @app_commands.command(name="untimeout", description=locale_str("Lever l'exclusion temporaire d'un membre"))
    @app_commands.rename(membre=locale_str("membre"), raison=locale_str("raison"))
    @app_commands.describe(membre=locale_str("Membre concerné"), raison=locale_str("Raison"))
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.guild_only()
    @_localized
    async def untimeout(self, interaction: discord.Interaction, membre: discord.Member,
                        raison: app_commands.Range[str, 1, REASON_MAX] | None = None) -> None:
        if not await self._guard(interaction):
            return
        if not membre.is_timed_out():
            return await self._reply(interaction, _("%(member)s n'est pas exclu.", member=membre.mention))
        if err := self._check(interaction, membre):
            return await self._reply(interaction, err)
        try:
            await membre.timeout(None, reason=self._audit(interaction.user, raison))
        except discord.Forbidden:
            return await self._reply(interaction, _("Je n'ai pas la permission de modifier ce membre."))
        await self.module.repo.deactivate(interaction.guild.id, membre.id, "timeout")
        iid = await self._record(interaction, target_id=membre.id, target_name=_name(membre),
                                 action="untimeout", reason=raison)
        await self._log(action="untimeout", target=_mention(membre), moderator=_mention(interaction.user),
                        reason=raison, infraction_id=iid)
        await self._reply(interaction, _("🔊 L'exclusion de %(member)s est levée.", member=membre.mention))

    @app_commands.command(name="kick", description=locale_str("Expulser un membre du serveur"))
    @app_commands.rename(membre=locale_str("membre"), raison=locale_str("raison"))
    @app_commands.describe(membre=locale_str("Membre à expulser"), raison=locale_str("Raison de l'expulsion"))
    @app_commands.default_permissions(kick_members=True)
    @app_commands.guild_only()
    @_localized
    async def kick(self, interaction: discord.Interaction, membre: discord.Member,
                   raison: app_commands.Range[str, 1, REASON_MAX] | None = None) -> None:
        if not await self._guard(interaction):
            return
        if err := self._check(interaction, membre):
            return await self._reply(interaction, err)
        dm_sent = await self._dm(interaction.guild, membre, "kick", raison)  # avant : plus de serveur commun après
        try:
            await membre.kick(reason=self._audit(interaction.user, raison))
        except discord.Forbidden:
            return await self._reply(interaction, _("Je n'ai pas la permission d'expulser ce membre."))
        iid = await self._record(interaction, target_id=membre.id, target_name=_name(membre),
                                 action="kick", reason=raison)
        await self._log(action="kick", target=_mention(membre), moderator=_mention(interaction.user),
                        reason=raison, infraction_id=iid)
        await self._reply(interaction, _("👢 %(member)s a été expulsé (n° %(id)s)%(dm)s.", member=membre, id=iid, dm=self._dm_note(dm_sent)))

    @app_commands.command(name="ban", description=locale_str("Bannir un utilisateur du serveur"))
    @app_commands.rename(membre=locale_str("membre"), raison=locale_str("raison"), jours=locale_str("supprimer_messages"))
    @app_commands.describe(membre=locale_str("Utilisateur à bannir (membre ou non)"), raison=locale_str("Raison du bannissement"),
                           jours=locale_str("Supprimer ses messages des N derniers jours (0 à 7)"))
    @app_commands.default_permissions(ban_members=True)
    @app_commands.guild_only()
    @_localized
    async def ban(self, interaction: discord.Interaction, membre: discord.User,
                  raison: app_commands.Range[str, 1, REASON_MAX] | None = None,
                  jours: app_commands.Range[int, 0, 7] = 0) -> None:
        if not await self._guard(interaction):
            return
        if err := self._check(interaction, membre):
            return await self._reply(interaction, err)
        await interaction.response.defer(ephemeral=True, thinking=True)
        dm_sent = False
        if isinstance(membre, discord.Member):
            dm_sent = await self._dm(interaction.guild, membre, "ban", raison)
        try:
            await interaction.guild.ban(membre, reason=self._audit(interaction.user, raison),
                                        delete_message_seconds=jours * 86400)
        except discord.Forbidden:
            return await self._reply(interaction, _("Je n'ai pas la permission de bannir cet utilisateur."))
        except discord.HTTPException as e:
            return await self._reply(interaction, _("Bannissement impossible : %(error)s", error=e.text or e))
        iid = await self._record(interaction, target_id=membre.id, target_name=_name(membre),
                                 action="ban", reason=raison)
        extra = ({lazy_gettext("Messages supprimés"): lazy_gettext("%(n)s dernier(s) jour(s)", n=jours)}
                 if jours else None)
        await self._log(action="ban", target=_mention(membre), moderator=_mention(interaction.user),
                        reason=raison, infraction_id=iid, extra=extra)
        await self._reply(interaction, _("🔨 %(member)s a été banni (n° %(id)s)%(dm)s.", member=membre, id=iid, dm=self._dm_note(dm_sent)))

    @app_commands.command(name="unban", description=locale_str("Révoquer le bannissement d'un utilisateur"))
    @app_commands.rename(user_id=locale_str("identifiant"), raison=locale_str("raison"))
    @app_commands.describe(user_id=locale_str("Identifiant Discord de l'utilisateur banni"), raison=locale_str("Raison"))
    @app_commands.default_permissions(ban_members=True)
    @app_commands.guild_only()
    @_localized
    async def unban(self, interaction: discord.Interaction, user_id: str,
                    raison: app_commands.Range[str, 1, REASON_MAX] | None = None) -> None:
        if not await self._guard(interaction):
            return
        uid = user_id.strip().strip("<@!>")
        if not uid.isdigit():
            return await self._reply(interaction, _("Identifiant invalide : il doit être numérique."))
        guild = interaction.guild
        try:
            ban_entry = await guild.fetch_ban(discord.Object(id=int(uid)))
        except discord.NotFound:
            return await self._reply(interaction, _("Cet utilisateur n'est pas banni."))
        except discord.Forbidden:
            return await self._reply(interaction, _("Je n'ai pas la permission de consulter les bannissements."))
        user = ban_entry.user
        try:
            await guild.unban(user, reason=self._audit(interaction.user, raison))
        except discord.Forbidden:
            return await self._reply(interaction, _("Je n'ai pas la permission de débannir."))
        await self.module.repo.deactivate(guild.id, user.id, "ban")
        iid = await self._record(interaction, target_id=user.id, target_name=_name(user),
                                 action="unban", reason=raison)
        await self._log(action="unban", target=f"{user} ({user.id})", moderator=_mention(interaction.user),
                        reason=raison, infraction_id=iid)
        await self._reply(interaction, _("✅ %(user)s n'est plus banni.", user=user))

    @app_commands.command(name="clear", description=locale_str("Supprimer des messages récents (moins de 14 jours)"))
    @app_commands.rename(nombre=locale_str("nombre"), membre=locale_str("membre"))
    @app_commands.describe(nombre=locale_str("Nombre de messages à supprimer (1 à 100)"),
                           membre=locale_str("Ne supprimer que les messages de ce membre"))
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.guild_only()
    @_localized
    async def clear(self, interaction: discord.Interaction, nombre: app_commands.Range[int, 1, 100],
                    membre: discord.Member | None = None) -> None:
        if not await self._guard(interaction):
            return
        channel = interaction.channel
        if not hasattr(channel, "purge"):
            return await self._reply(interaction, _("Impossible de nettoyer ce type de salon."))
        await interaction.response.defer(ephemeral=True, thinking=True)
        after = datetime.now(timezone.utc) - timedelta(days=14) + timedelta(minutes=1)
        state = {"n": 0}

        def check(msg: discord.Message) -> bool:
            if state["n"] >= nombre or (membre and msg.author.id != membre.id):
                return False
            state["n"] += 1
            return True

        try:
            deleted = await channel.purge(limit=nombre if not membre else 500, check=check, after=after,
                                          oldest_first=False,
                                          reason=self._audit(interaction.user, "/clear"))
        except discord.Forbidden:
            return await self._reply(interaction, _("Je n'ai pas la permission de supprimer des messages ici."))
        except discord.HTTPException as e:
            return await self._reply(interaction, _("Suppression interrompue : %(error)s", error=e.text or e))
        target_id, target_name = (membre.id, _name(membre)) if membre else (channel.id, f"#{channel.name}")
        with self.module.server_locale():
            detail = _("%(n)s message(s) supprimé(s) dans #%(channel)s", n=len(deleted), channel=channel.name)
        iid = await self._record(interaction, target_id=target_id, target_name=target_name, action="clear",
                                 reason=detail)
        await self._log(action="clear", target=_mention(membre) if membre else channel.mention,
                        moderator=_mention(interaction.user), reason=detail, infraction_id=iid)
        await self._reply(interaction, _("🧹 %(n)s message(s) supprimé(s).", n=len(deleted))
                          + ("" if len(deleted) else " " + _("(Les messages de plus de 14 jours ne sont pas concernés.)")))

    @app_commands.command(name="infractions", description=locale_str("Afficher l'historique de modération d'un membre"))
    @app_commands.rename(membre=locale_str("membre"))
    @app_commands.describe(membre=locale_str("Membre concerné"))
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.guild_only()
    @_localized
    async def infractions(self, interaction: discord.Interaction, membre: discord.User) -> None:
        if not await self._guard(interaction):
            return
        repo = self.module.repo
        rows = await repo.list(guild_id=interaction.guild.id, user=str(membre.id), limit=15)
        rows = [r for r in rows if r["user_id"] == str(membre.id)]
        total = await repo.count(guild_id=interaction.guild.id, user=str(membre.id))
        warns = await repo.count_active_warns(interaction.guild.id, membre.id)
        if not rows:
            return await self._reply(interaction, _("Aucune entrée pour %(member)s.", member=membre.mention))
        embed = discord.Embed(title=_("Historique de %(member)s", member=membre), color=discord.Color.blurple(),
                              description=_("%(warns)s avertissement(s) actif(s) · %(total)s entrée(s) au total",
                                            warns=warns, total=total))
        for r in rows:
            label = str(logic.ACTION_LABELS.get(r["action"], r["action"]))
            if r["duration_seconds"]:
                label += f" ({logic.format_duration(r['duration_seconds'])})"
            if not r["active"]:
                label = (_("~~%(label)s~~ (révoqué)", label=label) if r["action"] in ("warn", "note")
                         else _("%(label)s (terminé)", label=label))
            embed.add_field(
                name=(_("n° %(id)s", id=r["id"]) + f" · {r['ts'][:10]} · {label}")[:256],
                value=_("%(reason)s — par %(moderator)s", reason=r["reason"] or _("Aucune raison"),
                        moderator=r["moderator_name"] or "?")[:1024],
                inline=False,
            )
        if total > len(rows):
            embed.set_footer(text=_("15 entrées les plus récentes ; historique complet sur le tableau de bord."))
        await self._reply(interaction, None, embed=embed)

    @app_commands.command(name="slowmode", description=locale_str("Régler le mode lent du salon (0 pour le désactiver)"))
    @app_commands.rename(secondes=locale_str("secondes"))
    @app_commands.describe(secondes=locale_str("Délai entre deux messages, en secondes (0 à 21600)"))
    @app_commands.default_permissions(manage_channels=True)
    @app_commands.guild_only()
    @_localized
    async def slowmode(self, interaction: discord.Interaction,
                       secondes: app_commands.Range[int, 0, logic.MAX_SLOWMODE_SECONDS]) -> None:
        if not await self._guard(interaction):
            return
        channel = interaction.channel
        if not isinstance(channel, (discord.TextChannel, discord.Thread, discord.VoiceChannel)):
            return await self._reply(interaction, _("Le mode lent n'est pas disponible dans ce salon."))
        try:
            await channel.edit(slowmode_delay=secondes,
                               reason=self._audit(interaction.user, "/slowmode"))
        except discord.Forbidden:
            return await self._reply(interaction, _("Je n'ai pas la permission de modifier ce salon."))
        with self.module.server_locale():
            detail = _("#%(channel)s : %(value)s", channel=channel.name,
                       value=logic.format_duration(secondes) if secondes else _("désactivé"))
        iid = await self._record(interaction, target_id=channel.id, target_name=f"#{channel.name}",
                                 action="slowmode", reason=detail)
        await self._log(action="slowmode", target=channel.mention, moderator=_mention(interaction.user),
                        reason=detail, infraction_id=iid)
        if secondes:
            await self._reply(interaction, _("🐢 Mode lent réglé sur %(duration)s.",
                                             duration=logic.format_duration(secondes)))
        else:
            await self._reply(interaction, _("🐢 Mode lent désactivé."))

    async def cog_app_command_error(self, interaction: discord.Interaction,
                                    error: app_commands.AppCommandError) -> None:
        log.exception("Commande de modération", exc_info=error)
        try:
            with self.module.member_locale(interaction):
                await self._reply(interaction, _("Une erreur est survenue pendant la commande."))
        except discord.HTTPException:
            pass
