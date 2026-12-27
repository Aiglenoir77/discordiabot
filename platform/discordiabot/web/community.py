"""Page publique de la communauté (/public) et ses réglages dans le tableau de bord (/community).

Désactivée par défaut : l'administrateur choisit explicitement ce qui est visible (sessions à venir,
giveaways en cours, classements, activité globale, liens vers les pages publiques des modules).
Aucune donnée privée (identifiants Discord, salons, modération, membres masqués) n'est exposée.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from discordiabot import changelog, i18n
from discordiabot.i18n import _
from discordiabot.web import auth, icons
from discordiabot.web.deps import flash, form_bool, redirect, render, require_login, require_manager

if TYPE_CHECKING:
    from discordiabot.core import Core

log = logging.getLogger("discordiabot.web.community")

META_KEY = "community_public"
TAGLINE_MAX = 180
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{3,8}$")
INVITE_RE = re.compile(r"^https://(?:discord\.gg/[A-Za-z0-9-]+|discord\.com/invite/[A-Za-z0-9-]+)$")

DEFAULT_CONFIG: dict[str, Any] = {
    "enabled": False,
    "tagline": "",
    "invite_url": "",
    "show_stats": True,
    "show_sessions": True,
    "show_giveaways": True,
    "show_levels": True,
    "show_economy": False,
    "show_links": True,
}


def _clean_tagline(value: Any) -> str:
    return " ".join("".join(c if c.isprintable() else " " for c in str(value or "")).split())[:TAGLINE_MAX].strip()


def clean_invite(value: Any) -> tuple[str, bool]:
    raw = str(value or "").strip()
    if not raw:
        return "", True
    if len(raw) > 120 or not INVITE_RE.match(raw):
        return "", False
    p = urlparse(raw)
    return (raw, True) if p.scheme == "https" and p.netloc in ("discord.gg", "discord.com") else ("", False)


async def get_config(core: "Core") -> dict[str, Any]:
    await auth.ensure_schema(core.db)
    raw = await auth.get_meta(core.db, META_KEY)
    cfg = dict(DEFAULT_CONFIG)
    if raw:
        try:
            loaded = json.loads(raw)
            if isinstance(loaded, dict):
                for k in DEFAULT_CONFIG:
                    if k in loaded:
                        cfg[k] = loaded[k]
        except ValueError:
            pass
    cfg["tagline"] = _clean_tagline(cfg.get("tagline"))
    invite, ok = clean_invite(cfg.get("invite_url"))
    cfg["invite_url"] = invite if ok else ""
    for k in ("enabled", "show_stats", "show_sessions", "show_giveaways", "show_levels", "show_economy", "show_links"):
        cfg[k] = bool(cfg.get(k))
    return cfg


async def set_config(core: "Core", cfg: dict[str, Any]) -> dict[str, Any]:
    await auth.ensure_schema(core.db)
    clean = {
        "enabled": bool(cfg.get("enabled")),
        "tagline": _clean_tagline(cfg.get("tagline")),
        "invite_url": clean_invite(cfg.get("invite_url"))[0],
        "show_stats": bool(cfg.get("show_stats")),
        "show_sessions": bool(cfg.get("show_sessions")),
        "show_giveaways": bool(cfg.get("show_giveaways")),
        "show_levels": bool(cfg.get("show_levels")),
        "show_economy": bool(cfg.get("show_economy")),
        "show_links": bool(cfg.get("show_links")),
    }
    await auth.set_meta(core.db, META_KEY, json.dumps(clean, ensure_ascii=False))
    return clean


def _parse_utc(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _fmt_when(when: datetime, now: datetime, tz: ZoneInfo) -> tuple[str, str]:
    loc = when.astimezone(tz)
    days = (loc.date() - now.date()).days
    if days <= 0:
        day = _("Aujourd'hui")
    elif days == 1:
        day = _("Demain")
    else:
        day = i18n.format_day(loc)
    return day, loc.strftime("%H:%M")


async def _safe(coro: Any, default: Any = None) -> Any:
    try:
        async with asyncio.timeout(2.5):
            return await coro
    except Exception:  # noqa: BLE001 — un module indisponible ne casse jamais la page publique
        return default


async def _economy_public_on(core: "Core", enabled_mods: set[str]) -> bool:
    if "economy" not in enabled_mods or "economy" not in core.modules:
        return False
    cfg = await _safe(core.modules["economy"].get_config(), {})
    return bool(isinstance(cfg, dict) and cfg.get("public_enabled"))


async def collect_public(core: "Core", cfg: dict[str, Any]) -> dict[str, Any]:
    enabled_mods = await core.db.enabled_modules()
    tz = ZoneInfo(core.settings.timezone)
    now = datetime.now(timezone.utc).astimezone(tz)
    guild = core.guild()
    member_count = getattr(guild, "member_count", None) if guild is not None else None

    activity = None
    if cfg["show_stats"] and "stats" in enabled_mods and "stats" in core.modules:
        panel = await _safe(core.modules["stats"].home_panel(), None)
        if panel and isinstance(panel.context, dict):
            ctx = panel.context
            activity = {
                "messages": ctx.get("messages", 0),
                "voice": ctx.get("voice", "0 min"),
                "days": ctx.get("days", []),
            }

    sessions_list: list[dict[str, Any]] = []
    if cfg["show_sessions"] and "sessions" in enabled_mods and "sessions" in core.modules:
        smod = core.modules["sessions"]
        rows = await _safe(smod.repo.upcoming(limit=8), []) or []
        games = {g["name"]: g.get("color") or "" for g in (await _safe(smod.repo.games(), []) or [])}
        for s in rows:
            when = _parse_utc(s.get("starts_at_utc"))
            if when is None:
                continue
            live = s.get("status") == "live"
            day, hm = _fmt_when(when, now, tz)
            sessions_list.append({
                "game": str(s.get("game") or ""),
                "color": (col if COLOR_RE.match(col := str(games.get(s.get("game") or "", ""))) else ""),
                "title": str(s.get("title") or ""),
                "description": str(s.get("description") or "")[:160],
                "day": _("En ce moment") if live else day,
                "time": hm,
                "going": int(s.get("going") or 0),
                "slots": int(s.get("slots") or 0),
                "live": live,
            })

    giveaways_list: list[dict[str, Any]] = []
    if cfg["show_giveaways"] and "giveaways" in enabled_mods and "giveaways" in core.modules:
        rows = await _safe(core.modules["giveaways"].repo.list("running"), []) or []
        for g in rows[:6]:
            when = _parse_utc(g.get("ends_at_utc"))
            day, hm = _fmt_when(when, now, tz) if when else ("", "")
            giveaways_list.append({
                "prize": str(g.get("prize") or ""),
                "winners": int(g.get("winners_count") or 1),
                "entries": int(g.get("entries") or 0),
                "day": day,
                "time": hm,
            })

    levels_top: list[dict[str, Any]] = []
    levels_total = 0
    if cfg["show_levels"] and "levels" in enabled_mods and "levels" in core.modules:
        lmod = core.modules["levels"]
        rows = await _safe(lmod.repo.top(5), []) or []
        stats = await _safe(lmod.repo.stats(), {}) or {}
        levels_total = int(stats.get("members") or 0)
        for i, r in enumerate(rows, start=1):
            name = str(r.get("username") or "").strip() or _("Membre")
            levels_top.append({
                "rank": i,
                "name": name,
                "initial": name[:1].upper() or "?",
                "level": int(r.get("level") or 0),
                "xp": int(r.get("xp") or 0),
            })

    economy_top: list[dict[str, Any]] = []
    economy_meta: dict[str, str] = {}
    econ_public = await _economy_public_on(core, enabled_mods)
    if cfg["show_economy"] and econ_public:
        emod = core.modules["economy"]
        ecfg = await _safe(emod.get_config(), {}) or {}
        rows = [r for r in (await _safe(emod.repo.top(5), []) or []) if int(r.get("balance") or 0) > 0]
        economy_meta = {
            "name": str(ecfg.get("currency_name") or ""),
            "symbol": str(ecfg.get("currency_symbol") or ""),
        }
        for i, r in enumerate(rows, start=1):
            name = str(r.get("username") or "").strip() or _("Membre")
            economy_top.append({
                "rank": i,
                "name": name,
                "initial": name[:1].upper() or "?",
                "balance": int(r.get("balance") or 0),
            })

    public_links: list[dict[str, str]] = []
    if cfg["show_links"]:
        for m in core.modules.values():
            if m.name not in enabled_mods or m.public_router() is None:
                continue
            if m.name == "economy" and not econ_public:
                continue
            public_links.append({
                "name": m.name,
                "title": str(m.title),
                "description": str(m.description),
                "href": f"/public/{m.name}",
                "path": icons.ICONS.get(getattr(m, "glyph", ""), ""),
                "icon": getattr(m, "icon", ""),
            })

    return {
        "guild_name": core.community_name,
        "member_count": member_count,
        "activity": activity,
        "sessions": sessions_list,
        "giveaways": giveaways_list,
        "levels": levels_top,
        "levels_total": levels_total,
        "economy": economy_top,
        "economy_meta": economy_meta,
        "links": public_links,
    }


def build_public_router(core: "Core") -> APIRouter:
    router = APIRouter()

    @router.get("/public", include_in_schema=False)
    async def community_page(request: Request):
        cfg = await get_config(core)
        if not cfg["enabled"]:
            return HTMLResponse(
                f"<!doctype html><meta charset=utf-8><title>{_('Introuvable')}</title><p>{_('Page publique désactivée.')}</p>",
                status_code=404,
            )
        data = await collect_public(core, cfg)
        return render(request, "community_public.html", cfg=cfg, **data)

    @router.get("/public/community", include_in_schema=False)
    async def community_alias():
        return RedirectResponse("/public", status_code=302)

    @router.get("/public/nouveautes", include_in_schema=False)
    async def community_changelog(request: Request):
        cfg = await get_config(core)
        if not cfg["enabled"]:
            return HTMLResponse(
                f"<!doctype html><meta charset=utf-8><title>{_('Introuvable')}</title><p>{_('Page publique désactivée.')}</p>",
                status_code=404,
            )
        data = changelog.releases_view(i18n.current_locale())
        return render(request, "community_public_changelog.html", cfg=cfg, guild_name=core.community_name, cl=data)

    @router.get("/public/changelog", include_in_schema=False)
    async def community_changelog_alias():
        return RedirectResponse("/public/nouveautes", status_code=302)

    return router


def build_admin_router(core: "Core") -> APIRouter:
    router = APIRouter(dependencies=[Depends(require_login), Depends(require_manager)])

    @router.get("/community")
    async def community_settings(request: Request):
        cfg = await get_config(core)
        enabled_mods = await core.db.enabled_modules()
        econ_public = await _economy_public_on(core, enabled_mods)
        return render(request, "community_admin.html", cfg=cfg, enabled_mods=enabled_mods,
                      econ_public=econ_public, guild_name=core.community_name)

    @router.post("/community")
    async def community_save(request: Request):
        form = await request.form()
        invite, ok = clean_invite(form.get("invite_url"))
        if not ok:
            flash(request, _("Lien d'invitation Discord invalide (https://discord.gg/… attendu)."), "error")
            return redirect("/community")
        saved = await set_config(core, {
            "enabled": form_bool(form, "enabled"),
            "tagline": form.get("tagline"),
            "invite_url": invite,
            "show_stats": form_bool(form, "show_stats"),
            "show_sessions": form_bool(form, "show_sessions"),
            "show_giveaways": form_bool(form, "show_giveaways"),
            "show_levels": form_bool(form, "show_levels"),
            "show_economy": form_bool(form, "show_economy"),
            "show_links": form_bool(form, "show_links"),
        })
        await core.db.audit("community_public", "activée" if saved["enabled"] else "désactivée")
        flash(request, _("Page publique enregistrée."))
        return redirect("/community")

    return router
