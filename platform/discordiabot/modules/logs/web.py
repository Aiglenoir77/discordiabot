"""Pages web du journal : réglages, log de test, historique."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from itertools import groupby
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from babel.dates import format_date
from fastapi import APIRouter, Request

from discordiabot.i18n import _, current_locale
from discordiabot.modules.logs.embeds import ALL_EVENTS, MODULE_EVENTS, SERVER_EVENTS, build_test_embed
from discordiabot.web.deps import flash, form_bool, form_int, redirect, render

if TYPE_CHECKING:
    from discordiabot.modules.logs import LogsModule

PER_PAGE = 50


def parse_ids(text: str) -> list[str]:
    """Extrait les ids Discord (suites de 15 à 22 chiffres) d'un texte libre."""
    return re.findall(r"\d{15,22}", text or "")


def _local_dt(value: str, tz: str) -> datetime | None:
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).astimezone(ZoneInfo(tz))
    except (ValueError, KeyError, TypeError):
        return None


def _day_label(day: date, today: date) -> str:
    if day == today:
        return _("Aujourd'hui")
    if day == today - timedelta(days=1):
        return _("Hier")
    return format_date(day, "full", locale=current_locale().replace("-", "_"))


def readable(summary: str, guild: Any) -> str:
    """Résumé lisible hors de Discord : mentions remplacées par les noms connus, sans gras ni code."""
    def name(m: re.Match[str]) -> str:
        kind, oid = m.group(1), int(m.group(2))
        if guild is None:
            return m.group(2)
        if kind == "#":
            found = guild.get_channel_or_thread(oid)
            return f"#{found.name}" if found else m.group(2)
        found = guild.get_role(oid) if kind == "@&" else guild.get_member(oid)
        return f"@{found.name if kind == '@&' else found.display_name}" if found else m.group(2)
    return re.sub(r"\*\*|`", "", re.sub(r"<(@&|@!?|#)(\d{15,22})>", name, summary or ""))


def build_router(module: "LogsModule") -> APIRouter:
    router = APIRouter()
    base = f"/modules/{module.name}"

    @router.get("")
    async def page(request: Request, category: str = "", q: str = "", page: int = 1):
        core = module.core
        cfg = await module.settings()
        category = category if category in ALL_EVENTS else ""
        q = q.strip()[:100]
        total = await module.count(category or None, q)
        pages = max(1, -(-total // PER_PAGE))
        page = min(max(1, page), pages)
        entries = await module.recent(category or None, PER_PAGE, (page - 1) * PER_PAGE, q)
        guild = core.guild()
        channels = core.all_channels()
        names = {c["id"]: c["name"] for c in channels}
        for e in entries:
            dt = _local_dt(e["ts"], core.settings.timezone)
            member = guild.get_member(int(e["user_id"])) if guild and str(e["user_id"] or "").isdigit() else None
            e.update(day=dt.date() if dt else None, time=dt.strftime("%H:%M") if dt else e["ts"],
                     label=ALL_EVENTS.get(e["category"], e["category"]), text=readable(e["summary"], guild),
                     member=member.display_name if member else "", channel=names.get(e["channel_id"] or "", ""))
        today = datetime.now(ZoneInfo(core.settings.timezone)).date()
        days = [{"label": _day_label(d, today) if d else "", "entries": list(rows)} for d, rows in groupby(entries, key=lambda e: e["day"])]
        return render(
            request, "logs/settings.html",
            module=module, enabled=await module.is_enabled(), cfg=cfg, channels=core.text_channels(), all_channels=channels,
            server_events=SERVER_EVENTS, module_events=MODULE_EVENTS, all_events=ALL_EVENTS,
            days=days, total=total, page=page, pages=pages, category=category, q=q,
            log_channel=names.get(cfg["channel_id"], ""),
        )

    @router.post("")
    async def save(request: Request):
        form = await request.form()
        cfg = await module.settings()
        channel_id = str(form.get("channel_id") or "").strip()
        ids = parse_ids(channel_id)
        cfg["channel_id"] = ids[0] if ids else ""
        cfg["events"] = {key: form_bool(form, f"event_{key}") for key in ALL_EVENTS}
        ignored: list[str] = []
        for value in form.getlist("ignored_channels") + parse_ids(str(form.get("ignored_extra") or "")):
            value = str(value).strip()
            if value.isdigit() and value not in ignored:
                ignored.append(value)
        cfg["ignored_channels"] = ignored
        cfg["ignore_bots"] = form_bool(form, "ignore_bots")
        retention = form_int(form, "retention_days", cfg["retention_days"]) or 30
        cfg["retention_days"] = min(max(retention, 1), 3650)
        await module.set_config(cfg)
        await module.core.db.audit("logs_config", f"salon={cfg['channel_id']} ignorés={len(ignored)}")
        await module.purge_old(force=True)
        flash(request, _("Réglages du journal enregistrés."))
        return redirect(base + "#reglages")

    @router.post("/test")
    async def test(request: Request):
        with module.server_locale():  # le journal du staff est dans la langue du serveur
            embed = build_test_embed()
        ok = await module.dispatch(embed, "general", "test", force=True)
        if ok:
            flash(request, _("Log de test envoyé dans le salon de logs."))
        elif not module.core.connected:
            flash(request, _("Bot hors ligne : le log de test a été inscrit dans l'historique mais pas envoyé."), "error")
        else:
            flash(request, _("Échec de l'envoi : vérifiez le salon de logs et les permissions du bot."), "error")
        return redirect(base + "#reglages")

    return router
