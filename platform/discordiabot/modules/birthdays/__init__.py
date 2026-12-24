"""Module « Anniversaires » : dates d'anniversaire des membres, annonce quotidienne, rôle du jour, MP."""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, time, timezone
from typing import Any
from zoneinfo import ZoneInfo

import discord

from discordiabot.i18n import _, lazy_gettext, ngettext
from discordiabot.home import HomeEvent
from discordiabot.modules.base import Module

from . import logic
from .repo import SCHEMA, Repo
from discordiabot.instance import instance_id

log = logging.getLogger("discordiabot.birthdays")

STATUS_OK = "annoncé"  # i18n: ok (valeur stockée en base ; affichée via status_label)
STATUS_ERROR = "erreur"  # i18n: ok


class BirthdaysModule(Module):
    name = "birthdays"
    bot_permissions = ("manage_roles",)
    member_data = {'birthdays': ('user_id',), 'birthdays_announced': ('user_id',)}
    group = "Communauté"  # i18n: ok
    nav_order = 5
    title = lazy_gettext("Anniversaires")
    description = lazy_gettext(
        "Les membres enregistrent leur date d'anniversaire ; le bot la fête chaque année dans le salon choisi.")
    icon = "🎂"
    glyph = "cake"
    enabled_by_default = False
    default_config = {
        "channel_id": instance_id("BIRTHDAYS_CHANNEL"),
        "announce_time": "09:00",
        "message_template": lazy_gettext(
            "🎂 Joyeux anniversaire {user} ! Tu fêtes tes **{age} ans** aujourd'hui, "
            "toute la famille {server} te souhaite une excellente journée 🎉"),
        "message_template_no_age": lazy_gettext(
            "🎂 Joyeux anniversaire {user} ! Toute la famille {server} "
            "te souhaite une excellente journée 🎉"),
        "embed_enabled": True,
        "embed_title": lazy_gettext("🎉 Joyeux anniversaire !"),
        "embed_color": logic.DEFAULT_COLOR,
        "role_id": "",
        "dm_enabled": False,
        "dm_template": lazy_gettext(
            "🎂 Joyeux anniversaire {username} ! Toute l'équipe de {server} pense à toi aujourd'hui."),
        "show_age": True,
    }
    schema = SCHEMA

    def __init__(self, core):
        super().__init__(core)
        self._lock: asyncio.Lock | None = None

    # --- accès ----------------------------------------------------------------------------
    @property
    def repo(self) -> Repo:
        return Repo(self.core.db)

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.core.settings.timezone)

    @property
    def lock(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    @staticmethod
    def now() -> datetime:
        return datetime.now(timezone.utc)

    def today(self, now: datetime | None = None) -> date:
        return (now or self.now()).astimezone(self.tz).date()

    def member(self, user_id: int | str) -> Any | None:
        g = self.core.guild()
        return g.get_member(int(user_id)) if g is not None else None

    def members(self) -> list[dict[str, str]]:
        """Membres humains du serveur pour la liste déroulante du web (vide si bot hors ligne)."""
        g = self.core.guild()
        if g is None:
            return []
        return sorted(
            ({"id": str(m.id), "name": m.display_name} for m in g.members if not m.bot),
            key=lambda m: m["name"].lower(),
        )

    # --- points d'extension ---------------------------------------------------------------
    def cog(self):
        from .cog import BirthdaysCog

        return BirthdaysCog(self)

    # --- accueil du tableau de bord ---------------------------------------------------------------
    async def home_events(self) -> list[HomeEvent]:
        cfg = await self.get_config()
        at = logic.parse_hhmm(cfg.get("announce_time")) or time(9)
        detail = _("Annonce automatique") if cfg.get("channel_id") else _("Aucun salon d'annonce choisi")
        guild, out = self.core.guild(), []
        for b in logic.upcoming(await self.repo.list(), self.today(), None):
            if b["days_until"] > 7:
                break
            member = self.member(b["user_id"])
            if guild is not None and member is None:  # parti du serveur
                continue
            name = getattr(member, "display_name", None) or b["username"] or _("un membre")
            out.append(HomeEvent(datetime.combine(b["next_date"], at, self.tz), _("Anniversaire : %(name)s", name=name),
                                 detail, href="/modules/birthdays"))
        return out

    def router(self):
        from .web import build_router

        return build_router(self)

    # --- enregistrement ---------------------------------------------------------------------
    async def set_birthday(self, user_id: int, username: str, day: int, month: int, year: int | None,
                           today: date | None = None) -> list[str]:
        """Valide puis enregistre ; renvoie la liste des erreurs (vide si enregistré)."""
        errors = logic.validate_birthday(day, month, year, today or self.today())
        if errors:
            return errors
        await self.repo.upsert(user_id, username, int(day), int(month), int(year) if year else None)
        return []

    # --- annonces ---------------------------------------------------------------------------
    async def _channel(self, cfg: dict[str, Any]):
        channel = self.core.channel(cfg.get("channel_id"))
        if channel is None and self.core.bot is not None and cfg.get("channel_id"):
            try:
                channel = await self.core.bot.fetch_channel(int(cfg["channel_id"]))
            except (discord.HTTPException, ValueError):
                channel = None
        return channel

    async def announce_member(self, member: Any, bday: dict[str, Any], today: date, cfg: dict[str, Any],
                              force: bool = False) -> str | None:
        """Annonce un anniversaire. Renvoie le statut, ou None si déjà annoncé aujourd'hui (sans force).

        Publié dans la langue du serveur, même si l'appel vient d'une page web ouverte dans une autre langue."""
        with self.server_locale():
            return await self._announce_member(member, bday, today, cfg, force)

    async def _announce_member(self, member: Any, bday: dict[str, Any], today: date, cfg: dict[str, Any],
                               force: bool) -> str | None:
        key = today.isoformat()
        if not await self.repo.mark_announced(member.id, key, "en cours") and not force:  # i18n: ok
            return None
        guild = getattr(member, "guild", None) or self.core.guild()
        age = logic.compute_age(bday["day"], bday["month"], bday.get("year"), today)
        username = getattr(member, "display_name", None) or getattr(member, "name", "")
        values = {"user": member.mention, "username": username, "server": getattr(guild, "name", "")}
        text = logic.announcement_text(cfg, values, age)
        errors: list[str] = []

        channel = await self._channel(cfg)
        if channel is None:
            errors.append(_("salon d'annonce introuvable"))
        else:
            allowed = discord.AllowedMentions(everyone=False, roles=False, users=True)
            try:
                if cfg.get("embed_enabled"):
                    embed = discord.Embed(
                        title=logic.render_template(cfg.get("embed_title") or "", values)[:256] or None,
                        description=text[:4096], colour=logic.parse_color(cfg.get("embed_color")),
                    )
                    avatar = getattr(getattr(member, "display_avatar", None), "url", None)
                    if avatar:
                        embed.set_thumbnail(url=avatar)
                    await channel.send(content=member.mention, embed=embed, allowed_mentions=allowed)
                else:
                    await channel.send(content=text, allowed_mentions=allowed)
            except Exception as exc:  # noqa: BLE001
                errors.append(_("message : %(error)s", error=_error_text(exc)))

        role_given = ""
        role_id = logic.clean_id(cfg.get("role_id"))
        if role_id and guild is not None:
            role = guild.get_role(int(role_id))
            if role is None:
                errors.append(_("rôle d'anniversaire introuvable"))
            else:
                try:
                    await member.add_roles(role, reason=_("Anniversaire"))
                    role_given = role_id
                except Exception as exc:  # noqa: BLE001
                    errors.append(_("rôle : %(error)s", error=_error_text(exc)))

        if cfg.get("dm_enabled") and cfg.get("dm_template"):
            try:
                await member.send(logic.render_template(cfg["dm_template"], {**values, "age": age or ""})[:2000])
            except Exception as exc:  # noqa: BLE001  (MP fermés : sans gravité)
                errors.append(_("MP : %(error)s", error=_error_text(exc)))

        status = STATUS_OK if not errors else f"{STATUS_ERROR} : " + " ; ".join(errors)
        await self.repo.update_announced(member.id, key, status[:500], role_given)
        if username and username != bday.get("username"):
            await self.repo.set_username(member.id, username)
        await self._log(member, bday, age, status, cfg)
        return status

    async def _log(self, member: Any, bday: dict[str, Any], age: int | None, status: str,
                   cfg: dict[str, Any]) -> None:
        ok = status == STATUS_OK
        embed = discord.Embed(title=_("🎂 Anniversaire : %(status)s", status=status_label(status))[:256],
                              color=discord.Color.green() if ok else discord.Color.red())
        embed.add_field(name=_("Membre"), value=f"{member.mention} (`{member.id}`)")
        date_text = logic.format_date(bday["day"], bday["month"])
        if age is not None and cfg.get("show_age", True):
            date_text += _(" — %(age)s ans", age=age)
        embed.add_field(name=_("Date"), value=date_text)
        await self.core.emit_log(embed, "birthdays")

    async def remove_expired_roles(self, today: date) -> int:
        """Retire le rôle d'anniversaire attribué les jours précédents. Renvoie le nombre traité."""
        rows = await self.repo.roles_to_remove(today.isoformat())
        guild = self.core.guild()
        with self.server_locale():
            end_reason = _("Fin de la journée d'anniversaire")
        for row in rows:
            try:
                member = guild.get_member(int(row["user_id"])) if guild is not None else None
                role = guild.get_role(int(row["role_id"])) if guild is not None else None
                if member is not None and role is not None and role in getattr(member, "roles", []):
                    await member.remove_roles(role, reason=end_reason)
            except Exception:  # noqa: BLE001  (on ne réessaie pas en boucle chaque minute)
                log.exception("birthdays : retrait du rôle pour %s", row["user_id"])
            await self.repo.mark_role_removed(row["user_id"], row["date_local"])
        return len(rows)

    async def announce_today(self, today: date, cfg: dict[str, Any], force: bool = False) -> list[str]:
        """Annonce les anniversaires du jour (membres présents uniquement). Renvoie les statuts."""
        guild = self.core.guild()
        if guild is None:
            return []
        statuses = []
        for bday in await self.repo.list():
            if not logic.is_birthday_today(bday["day"], bday["month"], today):
                continue
            member = guild.get_member(int(bday["user_id"]))
            if member is None or getattr(member, "bot", False):
                continue  # a quitté le serveur : on garde la date, sans annonce
            try:
                status = await self.announce_member(member, bday, today, cfg, force=force)
            except Exception as exc:  # noqa: BLE001
                log.exception("birthdays : annonce de %s", bday["user_id"])
                status = f"{STATUS_ERROR} : {_error_text(exc)}"
            if status is not None:
                statuses.append(status)
        return statuses

    async def tick(self, now: datetime | None = None) -> int:
        """Un passage de la boucle (toutes les minutes). Ne lève jamais. Renvoie le nombre d'annonces faites."""
        try:
            if not self.core.connected or not await self.is_enabled():
                return 0
            now_local = (now or self.now()).astimezone(self.tz)
            today = now_local.date()
            cfg = await self.get_config()
            async with self.lock:
                await self.remove_expired_roles(today)
                # « déjà annoncé » est géré membre par membre (birthdays_announced) : on ne regarde ici que l'heure
                if not logic.should_announce(now_local, cfg.get("announce_time") or "09:00", False):
                    return 0
                return len(await self.announce_today(today, cfg))
        except Exception:
            log.exception("birthdays : tick")
            return 0

    async def announce_now(self, force: bool = False) -> tuple[bool, str]:
        """Bouton « Annoncer aujourd'hui maintenant » du web. Renvoie (succès, message)."""
        if not self.core.connected:
            return False, _("Le bot est hors ligne : annonce impossible.")
        today = self.today()
        cfg = await self.get_config()
        async with self.lock:
            statuses = await self.announce_today(today, cfg, force=force)
        if not statuses:
            return True, _("Aucun anniversaire à annoncer aujourd'hui (ou déjà annoncé).")
        errors = [s for s in statuses if s != STATUS_OK]
        if errors:
            return False, _("%(n)s annonce(s), %(errors)s avec erreur : %(first)s", n=len(statuses), errors=len(errors), first=errors[0])
        return True, ngettext("%(n)s anniversaire annoncé.", "%(n)s anniversaires annoncés.", len(statuses))


def status_label(status: str) -> str:
    """Statut enregistré (``annoncé`` / ``erreur : …``, valeurs stockées en base) dans la langue courante."""
    if status == STATUS_OK:
        return _("annoncé")
    if status.startswith(STATUS_ERROR):
        return _("erreur") + status[len(STATUS_ERROR):]
    return status


def _error_text(exc: Exception) -> str:
    if isinstance(exc, discord.Forbidden):
        return _("permissions insuffisantes")
    if isinstance(exc, discord.HTTPException):
        return _("erreur Discord %(status)s", status=exc.status)
    return str(exc)[:200] or exc.__class__.__name__


MODULE = BirthdaysModule
