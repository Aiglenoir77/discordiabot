"""Module « Giveaways » : concours à bouton persistant, conditions, tirage pondéré et fin automatique."""
from __future__ import annotations

import asyncio
import logging
import random
from datetime import datetime
from typing import Any

import discord

from discordiabot.i18n import _, lazy_gettext, ngettext
from discordiabot.home import HomeEvent
from discordiabot.modules.base import Module

from . import logic
from .repo import SCHEMA, Repo
from .views import GiveawayJoinButton, GiveawayLeaveButton, build_embed, build_view, leave_view

log = logging.getLogger("discordiabot.giveaways")


class GiveawayError(Exception):
    """Erreur avec un message prêt à afficher (déjà traduit)."""


def _error_text(exc: Exception) -> str:
    if isinstance(exc, discord.Forbidden):
        return _("permissions insuffisantes dans le salon (voir, envoyer des messages, intégrer des liens)")
    if isinstance(exc, discord.HTTPException):
        return _("erreur Discord %(status)s : %(text)s", status=exc.status, text=exc.text)[:300]
    return str(exc)[:300] or exc.__class__.__name__


class GiveawaysModule(Module):
    name = "giveaways"
    member_data = {'giveaways_entries': ('user_id',)}
    group = "Communauté"  # i18n: ok
    nav_order = 3
    title = lazy_gettext("Giveaways")
    description = lazy_gettext(
        "Concours avec bouton « Participer », conditions (rôle, niveau, âge du compte), tirage au sort et fin automatique.")
    icon = "🎁"
    glyph = "gift"
    enabled_by_default = False
    default_config: dict[str, Any] = {"default_channel_id": ""}
    schema = SCHEMA

    #: délai d'anti-rebond avant de mettre à jour le compteur de participants (secondes)
    refresh_delay: float = 5.0

    def __init__(self, core):
        super().__init__(core)
        self._lock: asyncio.Lock | None = None
        self._pending: dict[int, asyncio.Task] = {}
        self._items_registered = False
        self.rng: random.Random = random.SystemRandom()

    # --- accès ------------------------------------------------------------------------------------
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

    def levels_available(self) -> bool:
        return "levels" in self.core.modules

    async def member_level(self, user_id: int | str) -> int | None:
        """Niveau du membre si le module Niveaux est présent (None sinon ; 0 s'il n'a jamais gagné d'XP)."""
        if not self.levels_available():
            return None
        try:
            row = await self.core.db.fetchone("SELECT level FROM levels_members WHERE user_id = ?", (str(user_id),))
        except Exception:  # table absente ou schéma différent : condition ignorée
            log.warning("giveaways : lecture du niveau impossible", exc_info=True)
            return None
        return int(row["level"] or 0) if row else 0

    # --- points d'extension -----------------------------------------------------------------------
    def cog(self):
        from .cog import GiveawaysCog

        return GiveawaysCog(self)

    # --- accueil du tableau de bord ---------------------------------------------------------------
    async def home_events(self) -> list[HomeEvent]:
        out = []
        for g in await self.repo.list("running"):
            when = logic.parse_utc(g["ends_at_utc"])
            if when is not None:
                out.append(HomeEvent(when, _("Fin du giveaway"), g["prize"],
                                     ngettext("%(n)s inscrit", "%(n)s inscrits", int(g["entries"] or 0)),
                                     f"/modules/giveaways/{g['id']}"))
        return out

    def router(self):
        from .web import build_router

        return build_router(self)

    async def on_ready(self) -> None:
        if not self._items_registered and self.core.bot is not None:
            self.core.bot.add_dynamic_items(GiveawayJoinButton, GiveawayLeaveButton)
            self._items_registered = True

    # --- Discord : salons et messages -------------------------------------------------------------
    async def _channel(self, channel_id: Any):
        channel = self.core.channel(channel_id)
        if channel is None and self.core.bot is not None and str(channel_id or "").isdigit():
            try:
                channel = await self.core.bot.fetch_channel(int(channel_id))
            except discord.HTTPException:
                channel = None
        return channel

    async def refresh_message(self, gid: int) -> bool:
        """Réédite l'embed et le bouton du giveaway. Ne lève pas."""
        try:
            gw = await self.repo.get(gid)
            if not gw or not gw.get("message_id"):
                return False
            channel = await self._channel(gw["channel_id"])
            if channel is None:
                return False
            count = await self.repo.count(gid)
            with self.server_locale():
                embed = build_embed(gw, count, self.levels_available())
                view = build_view(gw)
            await channel.get_partial_message(int(gw["message_id"])).edit(embed=embed, view=view)
            return True
        except Exception:
            log.warning("giveaways : mise à jour du message %s impossible", gid, exc_info=True)
            return False

    def schedule_refresh(self, gid: int) -> None:
        """Anti-rebond : une seule mise à jour du message par fenêtre de ``refresh_delay`` secondes."""
        if gid in self._pending and not self._pending[gid].done():
            return

        async def later():
            try:
                await asyncio.sleep(self.refresh_delay)
            finally:
                self._pending.pop(gid, None)
            await self.refresh_message(gid)

        self._pending[gid] = asyncio.create_task(later())

    async def _log(self, title: str, gw: dict[str, Any], color: int, extra: dict[str, str] | None = None) -> None:
        """Journal staff : à appeler sous ``with self.server_locale()`` (titre et clés déjà traduits)."""
        embed = discord.Embed(title=title, color=color)
        embed.add_field(name=_("Prix"), value=(gw.get("prize") or "?")[:1024])
        embed.add_field(name=_("Salon"), value=f"<#{gw['channel_id']}>")
        embed.add_field(name=_("Giveaway"), value=f"#{gw['id']}")
        for k, v in (extra or {}).items():
            embed.add_field(name=k, value=(v or "—")[:1024], inline=False)
        await self.core.emit_log(embed, "giveaways")

    # --- création ---------------------------------------------------------------------------------
    async def start(self, data: dict[str, Any], ends_at: datetime, host_id: int | str | None = None) -> dict[str, Any]:
        """Crée le giveaway et publie son message. Lève GiveawayError."""
        if not self.core.connected:
            raise GiveawayError(_("Le bot est hors ligne : impossible de publier le giveaway."))
        if not await self.is_enabled():
            raise GiveawayError(_("Le module Giveaways est désactivé."))
        channel = await self._channel(data.get("channel_id"))
        if channel is None:
            raise GiveawayError(_("Salon introuvable."))
        row = {**data, "ends_at_utc": logic.to_iso(ends_at), "host_id": str(host_id) if host_id else None}
        gid = await self.repo.create(row)
        gw = await self.repo.get(gid)
        try:
            with self.server_locale():
                embed, view = build_embed(gw, 0, self.levels_available()), build_view(gw)
            msg = await channel.send(embed=embed, view=view, allowed_mentions=discord.AllowedMentions.none())
        except Exception as exc:  # noqa: BLE001
            await self.repo.delete(gid)
            raise GiveawayError(_("Publication impossible : %(error)s", error=_error_text(exc))) from exc
        await self.repo.set_message(gid, msg.id)
        gw = await self.repo.get(gid)
        with self.server_locale():
            await self._log(_("🎁 Giveaway lancé"), gw, 0xE91E63, {
                _("Fin"): f"<t:{logic.unix(gw['ends_at_utc'])}:f>", _("Gagnants"): str(gw["winners_count"]),
                _("Organisé par"): f"<@{host_id}>" if host_id else _("tableau de bord"),
            })
        return gw

    # --- interactions -----------------------------------------------------------------------------
    @staticmethod
    async def _reply(interaction: discord.Interaction, message: str, view: discord.ui.View | None = None) -> None:
        kwargs: dict[str, Any] = {"ephemeral": True}
        if view is not None:
            kwargs["view"] = view
        if interaction.response.is_done():
            await interaction.followup.send(message, **kwargs)
        else:
            await interaction.response.send_message(message, **kwargs)

    async def handle_join(self, interaction: discord.Interaction, gid: int) -> None:
        with self.member_locale(interaction):
            await self._handle_join(interaction, gid)

    async def _handle_join(self, interaction: discord.Interaction, gid: int) -> None:
        if not await self.is_enabled():
            await self._reply(interaction, _("Les giveaways sont momentanément désactivés. Réessaie plus tard."))
            return
        gw = await self.repo.get(gid)
        if not gw:
            await self._reply(interaction, _("Ce giveaway n'existe plus."))
            return
        if gw["status"] != "running" or (logic.parse_utc(gw["ends_at_utc"]) or self.now()) <= self.now():
            await self._reply(interaction, _("⌛ Ce giveaway est terminé : les participations sont closes."))
            return
        member = interaction.user
        if interaction.guild is None or not isinstance(member, discord.Member):
            await self._reply(interaction, _("Ce giveaway ne fonctionne que sur le serveur."))
            return
        if member.bot:
            await self._reply(interaction, _("Les bots ne peuvent pas participer."))
            return
        if await self.repo.has_entry(gid, member.id):
            await self._reply(interaction, _("✅ Tu participes déjà à ce giveaway. Veux-tu te retirer ?"),
                              view=leave_view(gid))
            return
        role_ids = [r.id for r in member.roles]
        role_name = None
        if gw.get("required_role_id"):
            role = interaction.guild.get_role(int(gw["required_role_id"]))
            role_name = role.name if role else None
        ok, reason = logic.check_eligibility(
            member_role_ids=role_ids, required_role_id=gw.get("required_role_id") or None,
            required_role_name=role_name, min_level=int(gw.get("min_level") or 0),
            member_level=await self.member_level(member.id) if gw.get("min_level") else None,
            min_account_age_days=int(gw.get("min_account_age_days") or 0),
            account_created_at=member.created_at, now=self.now(),
        )
        if not ok:
            await self._reply(interaction, reason)
            return
        weight = logic.entry_weight(role_ids, logic.load_ids(gw.get("bonus_role_ids")))
        await self.repo.add_entry(gid, member.id, weight)
        bonus = " " + _("Tu as **%(n)s entrées** grâce à tes rôles bonus ✨", n=weight) if weight > 1 else ""
        await self._reply(interaction, _("🎉 Participation enregistrée pour **%(prize)s** ! Bonne chance !",
                                         prize=gw["prize"]) + bonus)
        self.schedule_refresh(gid)

    async def handle_leave(self, interaction: discord.Interaction, gid: int) -> None:
        with self.member_locale(interaction):
            await self._handle_leave(interaction, gid)

    async def _handle_leave(self, interaction: discord.Interaction, gid: int) -> None:
        gw = await self.repo.get(gid)
        if not gw or gw["status"] != "running":
            text = _("Ce giveaway est terminé : impossible de se retirer.")
        elif await self.repo.remove_entry(gid, interaction.user.id):
            text = _("🚪 Tu ne participes plus au giveaway **%(prize)s**.", prize=gw["prize"])
            self.schedule_refresh(gid)
        else:
            text = _("Tu ne participais pas à ce giveaway.")
        try:
            await interaction.response.edit_message(content=text, view=None)
        except Exception:  # message éphémère expiré : simple réponse
            await self._reply(interaction, text)

    # --- fin, relance, annulation -----------------------------------------------------------------
    async def _announce(self, gw: dict[str, Any], winners: list[str], reroll: bool = False) -> None:
        channel = await self._channel(gw["channel_id"])
        if channel is None:
            raise GiveawayError(_("Salon introuvable : annonce impossible."))
        kwargs: dict[str, Any] = {
            "allowed_mentions": discord.AllowedMentions(
                everyone=False, roles=False, replied_user=False, users=[discord.Object(id=int(w)) for w in winners]),
        }
        if gw.get("message_id"):
            kwargs["reference"] = discord.MessageReference(
                message_id=int(gw["message_id"]), channel_id=int(gw["channel_id"]), fail_if_not_exists=False)
        with self.server_locale():
            text = logic.announce_text(gw["prize"], winners, reroll=reroll)
        await channel.send(text, **kwargs)

    async def end(self, gid: int, now: datetime | None = None) -> tuple[bool, str]:
        """Termine le giveaway : tirage, annonce, mise à jour du message et du journal."""
        if not self.core.connected:
            return False, _("Le bot est hors ligne : impossible de terminer le giveaway maintenant.")
        async with self.lock:
            gw = await self.repo.get(gid)
            if not gw:
                return False, _("Giveaway introuvable.")
            if gw["status"] != "running":
                return False, _("Ce giveaway n'est plus en cours.")
            entries = await self.repo.entries(gid)
            winners = logic.pick_winners([(e["user_id"], e["weight"]) for e in entries],
                                         int(gw["winners_count"] or 1), self.rng)
            now = now or self.now()
            await self.repo.finish(gid, "ended", winners, logic.to_iso(now))
            task = self._pending.pop(gid, None)
            if task:
                task.cancel()
            gw = await self.repo.get(gid)
            error = ""
            try:
                await self._announce(gw, winners)
            except Exception as exc:  # noqa: BLE001
                with self.server_locale():
                    error = _error_text(exc)
                log.warning("giveaways : annonce %s impossible : %s", gid, error)
            await self.refresh_message(gid)
            with self.server_locale():
                await self._log(_("🏆 Giveaway terminé"), gw, 0x2ECC71, {
                    _("Participants"): str(len(entries)), _("Gagnants"): logic.winners_text(winners),
                    **({_("Erreur d'annonce"): error} if error else {}),
                })
        if not winners:
            return True, _("« %(prize)s » terminé : aucun participant.", prize=gw["prize"])
        return True, ngettext("« %(prize)s » terminé : %(n)s gagnant tiré.", "« %(prize)s » terminé : %(n)s gagnants tirés.",
                              len(winners), prize=gw["prize"])

    async def reroll(self, gid: int, count: int = 1) -> tuple[bool, str, list[str]]:
        """Tire ``count`` nouveaux gagnants parmi les participants qui n'ont pas encore gagné."""
        if not self.core.connected:
            return False, _("Le bot est hors ligne : relance impossible."), []
        count = max(1, min(int(count or 1), logic.MAX_WINNERS))
        async with self.lock:
            gw = await self.repo.get(gid)
            if not gw:
                return False, _("Giveaway introuvable."), []
            if gw["status"] != "ended":
                return False, _("On ne peut relancer le tirage que d'un giveaway terminé."), []
            previous = logic.load_ids(gw["winners"])
            entries = await self.repo.entries(gid)
            new = logic.pick_winners([(e["user_id"], e["weight"]) for e in entries], count, self.rng,
                                     exclude=previous)
            if not new:
                return False, _("Plus aucun participant disponible pour un nouveau tirage."), []
            await self.repo.set_winners(gid, previous + new)
            gw = await self.repo.get(gid)
            try:
                await self._announce(gw, new, reroll=True)
            except Exception as exc:  # noqa: BLE001
                log.warning("giveaways : annonce de relance %s : %s", gid, _error_text(exc))
            await self.refresh_message(gid)
            with self.server_locale():
                await self._log(_("🔁 Giveaway : nouveau tirage"), gw, 0x3498DB,
                                {_("Nouveaux gagnants"): logic.winners_text(new)})
        return True, _("Nouveau tirage pour « %(prize)s » : %(winners)s.", prize=gw["prize"],
                       winners=logic.winners_text(new)), new

    async def cancel(self, gid: int) -> tuple[bool, str]:
        async with self.lock:
            gw = await self.repo.get(gid)
            if not gw:
                return False, _("Giveaway introuvable.")
            if gw["status"] != "running":
                return False, _("Ce giveaway n'est plus en cours.")
            await self.repo.finish(gid, "cancelled", [], logic.to_iso(self.now()))
            gw = await self.repo.get(gid)
            await self.refresh_message(gid)
            with self.server_locale():
                await self._log(_("❌ Giveaway annulé"), gw, 0x95A5A6)
        return True, _("« %(prize)s » annulé.", prize=gw["prize"])

    async def tick(self, now: datetime | None = None) -> int:
        """Un passage de la boucle : termine les giveaways échus (y compris pendant une coupure). Ne lève pas."""
        try:
            if not self.core.connected or not await self.is_enabled():
                return 0
            now = now or self.now()
            due = await self.repo.due(logic.to_iso(now))
            for gw in due:
                try:
                    await self.end(gw["id"], now)
                except Exception:
                    log.exception("giveaways : fin du giveaway %s", gw.get("id"))
            return len(due)
        except Exception:
            log.exception("giveaways : tick")
            return 0
