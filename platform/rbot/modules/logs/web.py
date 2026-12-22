"""Pages web du journal : réglages, log de test, historique."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request

from rbot.i18n import _
from rbot.modules.logs.embeds import ALL_EVENTS, MODULE_EVENTS, SERVER_EVENTS, build_test_embed
from rbot.web.deps import flash, form_bool, form_int, redirect, render

if TYPE_CHECKING:
    from rbot.modules.logs import LogsModule


def parse_ids(text: str) -> list[str]:
    """Extrait les ids Discord (suites de 15 à 22 chiffres) d'un texte libre."""
    return re.findall(r"\d{15,22}", text or "")


def _local_time(value: str, tz: str) -> str:
    try:
        dt = datetime.strptime(value, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        return dt.astimezone(ZoneInfo(tz)).strftime("%d/%m/%Y %H:%M:%S")
    except Exception:
        return value


def build_router(module: "LogsModule") -> APIRouter:
    router = APIRouter()
    base = f"/modules/{module.name}"

    @router.get("")
    async def page(request: Request, category: str = ""):
        core = module.core
        cfg = await module.settings()
        category = category if category in ALL_EVENTS else ""
        entries = await module.recent(category or None, 100)
        for e in entries:
            e["local_ts"] = _local_time(e["ts"], core.settings.timezone)
            e["label"] = ALL_EVENTS.get(e["category"], e["category"])
        channels = core.text_channels()
        text_ids = {c["id"] for c in channels}
        guild = core.guild()
        names = {}
        if guild:
            for cid in cfg["ignored_channels"]:
                ch = guild.get_channel(int(cid))
                if ch is not None:
                    names[cid] = ch.name
        other_ignored = [c for c in cfg["ignored_channels"] if c not in text_ids]
        return render(
            request, "logs/settings.html",
            module=module, enabled=await module.is_enabled(), cfg=cfg, channels=channels,
            server_events=SERVER_EVENTS, module_events=MODULE_EVENTS, all_events=ALL_EVENTS,
            entries=entries, category=category, ignored_names=names, other_ignored=other_ignored,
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
        return redirect(base)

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
        return redirect(base)

    return router
