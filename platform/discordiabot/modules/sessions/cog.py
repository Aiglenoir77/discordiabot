"""Commandes /session et boucle des sessions (rappels, démarrage, fin) toutes les 30 s."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.app_commands import locale_str
from discord.ext import commands, tasks

from discordiabot.i18n import _

from . import dates, logic
from .module import SessionError

if TYPE_CHECKING:
    from .module import SessionsModule

log = logging.getLogger("discordiabot.sessions")


class SessionsCog(commands.Cog, name="Sessions"):
    session = app_commands.Group(name="session", description=locale_str("Sessions de jeu planifiées"), guild_only=True)

    def __init__(self, module: "SessionsModule"):
        self.module = module

    # --- boucle ------------------------------------------------------------------------------------------
    async def cog_load(self) -> None:
        if not self.loop.is_running():
            self.loop.start()

    async def cog_unload(self) -> None:
        self.loop.cancel()

    @tasks.loop(seconds=30)
    async def loop(self) -> None:
        await self.module.tick()  # ne lève jamais

    @loop.before_loop
    async def _wait_ready(self) -> None:
        await self.module.core.bot.wait_until_ready()

    @loop.error
    async def _on_error(self, error: BaseException) -> None:
        log.error("sessions : boucle arrêtée", exc_info=error)

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after) -> None:
        await self.module.handle_voice_state(member, before, after)

    # --- outils ------------------------------------------------------------------------------------------
    async def _guard(self, interaction: discord.Interaction) -> bool:
        if not await self.module.is_enabled():
            await interaction.response.send_message(_("Le module Sessions de jeu est désactivé."), ephemeral=True)
            return False
        return True

    async def game_autocomplete(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        try:
            games = [g["name"] for g in await self.module.repo.games()]
        except Exception:
            games = []
        cur = (current or "").strip()
        low = cur.lower()
        matches = [g for g in games if low in g.lower()] if low else games
        choices = []
        if cur and not any(g.lower() == low for g in games):
            choices.append(cur[:80])  # texte libre
        choices += matches
        return [app_commands.Choice(name=c[:100], value=c[:100]) for c in choices[:25]]

    async def session_autocomplete(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[int]]:
        try:
            rows = await self.module.repo.upcoming(100)
        except Exception:
            return []
        out = []
        for s in rows:
            if not await self.module.can_manage(interaction.user, s):
                continue
            label = f"#{s['id']} {s['game']} · {dates.format_local(logic.parse_utc(s['starts_at_utc']), self.module.tz)}"
            if current and current.lower() not in label.lower():
                continue
            out.append(app_commands.Choice(name=label[:100], value=int(s["id"])))
        return out[:25]

    # --- commandes ---------------------------------------------------------------------------------------
    @session.command(name=locale_str("créer"), description=locale_str("Planifier une session de jeu"))
    @app_commands.describe(
        jeu=locale_str("Jeu (liste ou texte libre)"),
        quand=locale_str("Ex. ce soir 21h, demain 20:30, samedi 21h, dans 2h, tous les vendredis 21h"),
        places=locale_str("Nombre de places, organisateur compris"),
        description=locale_str("Détails (mode, rang, niveau…)"), role=locale_str("Rôle à mentionner"),
        duree=locale_str("Durée estimée, ex. 2h ou 1h30"))
    @app_commands.rename(jeu=locale_str("jeu"), quand=locale_str("quand"), places=locale_str("places"),
                         description=locale_str("description"), role=locale_str("rôle"), duree=locale_str("durée"))
    @app_commands.autocomplete(jeu=game_autocomplete)
    async def create(self, interaction: discord.Interaction, jeu: app_commands.Range[str, 1, 80],
                     quand: app_commands.Range[str, 1, 80],
                     places: app_commands.Range[int, logic.MIN_SLOTS, logic.MAX_SLOTS] = 5,
                     description: app_commands.Range[str, 0, 1000] | None = None,
                     role: discord.Role | None = None, duree: str | None = None) -> None:
        with self.module.member_locale(interaction):
            if not await self._guard(interaction):
                return
            if not await self.module.can_create(interaction.user):
                await interaction.response.send_message(_("❌ Il te faut le rôle requis pour créer une session."),
                                                        ephemeral=True)
                return
            try:
                when = dates.parse_when(quand, self.module.now(), self.module.tz)
                cfg = await self.module.get_config()
                minutes = logic.parse_duration_minutes(duree, int(cfg.get("default_duration")
                                                                  or logic.DEFAULT_DURATION))
            except dates.DateError as exc:
                await interaction.response.send_message(f"❌ {exc}", ephemeral=True)
                return
            if role is not None and role.is_default():
                await interaction.response.send_message(_("❌ Mentionner @everyone n'est pas permis."), ephemeral=True)
                return
            await interaction.response.defer(ephemeral=True, thinking=True)
            data = {"game": jeu.strip(), "starts_at_utc": logic.to_iso(when.start), "slots": places,
                    "duration_min": minutes, "description": description or "",
                    "role_id": str(role.id) if role else "", "recurrence": "weekly" if when.weekly else ""}
            try:
                s = await self.module.create_session(data, organizer_id=interaction.user.id)
            except SessionError as exc:
                await interaction.followup.send(f"❌ {exc}", ephemeral=True)
                return
            ts = logic.unix(s["starts_at_utc"])
            text = _("✅ Session **%(game)s** publiée dans <#%(channel)s> pour le <t:%(ts)s:F> (<t:%(ts)s:R>). "
                     "Tu es inscrit d'office ; ⚙️ sous l'annonce pour la gérer.",
                     game=s["game"], channel=s["channel_id"], ts=ts)
            if when.weekly:
                text += " " + _("Récurrence : %(rule)s.", rule=dates.describe_recurrence(when.start, self.module.tz))
            await interaction.followup.send(text, ephemeral=True)

    @session.command(name=locale_str("liste"), description=locale_str("Les prochaines sessions de jeu"))
    async def list_(self, interaction: discord.Interaction) -> None:
        with self.module.member_locale(interaction):
            if not await self._guard(interaction):
                return
            rows = await self.module.repo.upcoming(15)
            if not rows:
                await interaction.response.send_message(_("Aucune session prévue. Lance-toi avec `/session créer`."),
                                                        ephemeral=True)
                return
            lines = []
            for s in rows:
                link = self.module.jump_url(s)
                start = logic.unix(s["starts_at_utc"])
                state = _("🟢 en cours") if s["status"] == "live" else f"<t:{start}:R>"
                line = _("**%(game)s** · <t:%(start)s:f> (%(state)s) · %(places)s", game=s["game"], start=start,
                         state=state, places=logic.places_text(s["going"], s["slots"]))
                if link:
                    line += " · " + _("[annonce](%(link)s)", link=link)
                lines.append(line)
            embed = discord.Embed(title=_("📅 Prochaines sessions"), description="\n".join(lines)[:4000],
                                  color=0x6B97FF)
            await interaction.response.send_message(embed=embed, ephemeral=True)

    @session.command(name=locale_str("moi"), description=locale_str("Mes prochaines sessions"))
    async def mine(self, interaction: discord.Interaction) -> None:
        with self.module.member_locale(interaction):
            if not await self._guard(interaction):
                return
            rows = await self.module.repo.for_user(interaction.user.id)
            if not rows:
                await interaction.response.send_message(_("Tu n'es inscrit à aucune session à venir."),
                                                        ephemeral=True)
                return
            lines = []
            for s in rows[:20]:
                part = await self.module.repo.participant(int(s["id"]), interaction.user.id)
                role = _("organisateur") if str(s.get("organizer_id")) == str(interaction.user.id) else ""
                status = str(logic.RSVP_LABELS.get(part["status"], "")) if part else ""
                tag = " · ".join(x for x in (role, status.lower()) if x)
                link = self.module.jump_url(s)
                line = _("**%(game)s** · <t:%(start)s:f> · %(tag)s", game=s["game"],
                         start=logic.unix(s["starts_at_utc"]), tag=tag)
                if link:
                    line += " · " + _("[annonce](%(link)s)", link=link)
                lines.append(line)
            embed = discord.Embed(title=_("📅 Mes sessions"), description="\n".join(lines)[:4000], color=0x6B97FF)
            await interaction.response.send_message(embed=embed, ephemeral=True)

    @session.command(name=locale_str("annuler"),
                     description=locale_str("Annuler une session (organisateur ou modérateur)"))
    @app_commands.describe(session=locale_str("Session à annuler"),
                           serie=locale_str("Arrêter aussi les prochaines occurrences (hebdo)"))
    @app_commands.rename(session=locale_str("session"), serie=locale_str("série"))
    @app_commands.autocomplete(session=session_autocomplete)
    async def cancel(self, interaction: discord.Interaction, session: int, serie: bool = False) -> None:
        with self.module.member_locale(interaction):
            if not await self._guard(interaction):
                return
            s = await self.module.repo.get(session)
            if not s:
                await interaction.response.send_message(_("❌ Session introuvable."), ephemeral=True)
                return
            if not await self.module.can_manage(interaction.user, s):
                await interaction.response.send_message(
                    _("❌ Seuls l'organisateur et les modérateurs peuvent l'annuler."), ephemeral=True)
                return
            await interaction.response.defer(ephemeral=True)
            ok, text = await self.module.cancel(session, by=interaction.user.id, stop_series=serie)
            await interaction.followup.send(("✅ " if ok else "❌ ") + text, ephemeral=True)
