"""Pages web du module Niveaux & XP : tableau de bord à onglets (connexion requise) et classement public."""
from __future__ import annotations

import asyncio
import csv
import io
import time
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request
from fastapi.responses import Response

from babel.dates import format_datetime

from discordiabot.i18n import _, current_locale, ngettext, pgettext
from discordiabot.web.deps import flash, form_bool, form_int, redirect, render

from . import logic
from .card import render_rank_card

if TYPE_CHECKING:
    from .module import LevelsModule

PER_PAGE = 25
BASE = "/modules/levels"
PUBLIC_BASE = "/public/levels"
MAX_BOOST_DAYS = 14


# --- utilitaires d'affichage ------------------------------------------------------------------
def _tz(module: "LevelsModule") -> ZoneInfo:
    try:
        return ZoneInfo(module.core.settings.timezone or "Europe/Paris")
    except Exception:
        return ZoneInfo("Europe/Paris")


def fmt_date(ts: float, tz: ZoneInfo) -> str:
    """Horodatage → « 30/11 à 21:05 » (format traduit)."""
    d = datetime.fromtimestamp(float(ts), tz)
    pattern = pgettext("motif de date Babel", "dd/MM 'à' HH:mm")
    try:
        return format_datetime(d, pattern, locale=current_locale().replace("-", "_"))
    except Exception:
        return d.strftime("%d/%m %H:%M")


def ago(ts: float, now: float) -> str:
    """Durée relative : « à l'instant », « il y a 5 min », « il y a 3 h », « il y a 2 j » (traduite)."""
    s = max(0, int(now - float(ts)))
    if s < 60:
        return _("à l'instant")
    if s < 3600:
        return _("il y a %(n)s min", n=s // 60)
    if s < 86400:
        return _("il y a %(n)s h", n=s // 3600)
    return _("il y a %(n)s j", n=s // 86400)


def voice_time(minutes: int) -> str:
    """Temps en vocal : « 45 min », « 31 h 48 »."""
    hours, rest = divmod(int(minutes), 60)
    return _("%(h)s h %(m)s", h=hours, m=f"{rest:02d}") if hours else _("%(n)s min", n=rest)


def _decorate(r: dict[str, Any], rank: int) -> dict[str, Any]:
    level, cur, req = logic.level_from_total_xp(r["xp"])
    r.update(rank=r.get("rank") or rank, level=level, cur=cur, req=req,
             pct=round(100 * cur / req, 1) if req else 0, xp_label=logic.format_xp(r["xp"]),
             voice_label=voice_time(r.get("voice_minutes") or 0), initial=(r.get("username") or "?")[:1].upper())
    return r


async def leaderboard_page(module: "LevelsModule", page: int, search: str | None = None) -> dict[str, Any]:
    repo = module.repo
    search = (search or "").strip()[:100]
    total = await repo.count(search)
    pages = max(1, -(-total // PER_PAGE))
    page = min(max(1, page), pages)
    offset = (page - 1) * PER_PAGE
    rows = await repo.top(PER_PAGE, offset, search)
    for i, r in enumerate(rows, start=offset + 1):
        _decorate(r, i)
    return {"rows": rows, "total": total, "page": page, "pages": pages, "q": search}


async def podium(module: "LevelsModule") -> list[dict[str, Any]]:
    return [_decorate(r, i) for i, r in enumerate(await module.repo.top(3), start=1)]


def _rows(labels: list[dict[str, Any]], mults: dict[str, Any]) -> list[dict[str, Any]]:
    names = {x["id"]: x["name"] for x in labels}
    return [{"id": k, "mult": v, "name": names.get(k, k)} for k, v in (mults or {}).items()]


def boost_view(module: "LevelsModule", cfg: dict[str, Any], now: float) -> dict[str, Any]:
    tz = _tz(module)
    boost = cfg.get("boost") or {}
    active = logic.boost_active(cfg, now)
    factor = logic.boost_factor(cfg, now)
    default_end = datetime.fromtimestamp(now, tz).replace(second=0, microsecond=0) + timedelta(hours=24)
    return {
        "active": active, "factor": factor, "label": logic.format_factor(factor) if active else "",
        "ends": fmt_date(boost.get("ends_at") or 0, tz) if active else "",
        "remaining_h": round((float(boost.get("ends_at") or 0) - now) / 3600, 1) if active else 0,
        "channel": str(boost.get("channel") or logic.DEFAULT_BOOST_CHANNEL),
        "default_until": default_end.strftime("%Y-%m-%dT%H:%M"),
        "choices": [(m, logic.format_factor(m)) for m in logic.BOOST_CHOICES],
    }


def hierarchy_warnings(module: "LevelsModule", rewards: list[dict[str, Any]]) -> set[str]:
    """Rôles récompenses placés au-dessus (ou au niveau) du rôle le plus haut du bot : impossibles à attribuer."""
    guild = module.core.guild()
    me = getattr(guild, "me", None) if guild else None
    if me is None:
        return set()
    top = me.top_role.position
    out = set()
    for r in rewards:
        role = guild.get_role(int(r["role_id"]))
        if role is not None and role.position >= top:
            out.add(r["role_id"])
    return out


def _stub_member(row: dict[str, Any]) -> SimpleNamespace:
    """Membre minimal (bot hors ligne ou membre parti) pour grant_xp depuis le web."""
    uid = int(row["user_id"])
    return SimpleNamespace(id=uid, bot=False, display_name=row.get("username") or str(uid), name=str(uid),
                           mention=f"<@{uid}>", roles=[], guild=None,
                           display_avatar=SimpleNamespace(url=row.get("avatar_url") or None))


def sample_card_data() -> dict[str, Any]:
    level, cur, req = logic.level_from_total_xp(9_450)
    return {"username": "Alex", "level": level, "rank": 3, "xp": cur, "xp_required": req,
            "total_xp": 9_450, "messages": 512, "avatar": None}


async def _index_context(module: "LevelsModule", request: Request, page: int = 1, q: str = "",
                         **extra: Any) -> dict[str, Any]:
    core = module.core
    cfg = await module.get_config()
    now = time.time()
    tz = _tz(module)
    roles = core.roles()
    channels = core.all_channels()
    role_names = {r["id"]: r["name"] for r in roles}
    rewards = logic.normalize_rewards(cfg.get("rewards"))
    warn = hierarchy_warnings(module, rewards)
    rewards = [dict(r, name=role_names.get(r["role_id"], r["role_id"]), warn=r["role_id"] in warn,
                    xp=logic.total_xp_for_level(r["level"]), msgs=logic.estimated_messages(cfg, r["level"]))
               for r in rewards]
    events = await module.repo.recent_events(6)
    for e in events:
        e["when"] = ago(e["ts"], now)
        e["date"] = fmt_date(e["ts"], tz)
        e["initial"] = (e.get("username") or "?")[:1].upper()
    stats = await module.repo.stats()
    card = logic.normalize_card_theme(cfg.get("card"))
    return dict(
        module=module, enabled=await module.is_enabled(), cfg=cfg, roles=roles, channels=channels,
        text_channels=core.text_channels(), rewards=rewards, warn_roles=[role_names.get(i, i) for i in warn],
        targets=logic.LEVELUP_TARGETS, presets=logic.PRESETS, current_preset=logic.preset_for(cfg),
        role_mults=_rows(roles, cfg.get("role_multipliers")),
        channel_mults=_rows(channels, cfg.get("channel_multipliers")),
        variants_text="\n".join(cfg.get("levelup_variants") or []),
        levelup_message=(logic.default_levelup_message()
                         if cfg.get("levelup_message") == logic.DEFAULT_LEVELUP_MESSAGE
                         else cfg.get("levelup_message")),
        stats=stats, events=events, events_7d=await module.repo.count_events_since(now - 7 * 86400),
        podium=await podium(module), boost=boost_view(module, cfg, now),
        sim=logic.simulate(cfg, 20), curve=logic.curve_svg_points(50),
        curve_levels=[logic.total_xp_for_level(lv) for lv in range(0, 51)],
        card=card, backgrounds={k: dict(v, css=logic.css_gradient(k)) for k, v in logic.CARD_BACKGROUNDS.items()},
        connected=core.connected,
        board_base=BASE, public_base=PUBLIC_BASE,
        **(await leaderboard_page(module, page, q)), **extra,
    )


def build_router(module: "LevelsModule") -> APIRouter:
    router = APIRouter()
    core = module.core

    @router.get("")
    async def index(request: Request, page: int = 1, q: str = ""):
        return render(request, "levels/index.html", **await _index_context(module, request, page, q))

    @router.post("/settings")
    async def save_settings(request: Request):
        form = await request.form()
        xp_min = max(0, min(form_int(form, "xp_min", 15), 10_000))
        xp_max = max(0, min(form_int(form, "xp_max", 25), 10_000))
        cooldown = max(0, min(form_int(form, "cooldown", 60), 86_400))
        preset = logic.PRESETS.get(str(form.get("preset") or ""))
        if preset:
            xp_min, xp_max, cooldown = preset["xp_min"], preset["xp_max"], preset["cooldown"]
        if xp_min > xp_max:
            xp_min, xp_max = xp_max, xp_min
        target = str(form.get("levelup_target") or "current")
        if target not in logic.LEVELUP_TARGETS:
            target = "current"
        channel = logic.parse_id_list([form.get("levelup_channel") or ""])
        if target == "channel" and not channel:
            flash(request, _("Choisissez un salon pour les annonces de niveau (ou un autre mode)."), "error")
            return redirect(BASE + "#reglages")
        rewards = logic.normalize_rewards(
            {"level": lv, "role_id": str(rid).strip().strip("<@&>")}
            for lv, rid in zip(form.getlist("reward_level"), form.getlist("reward_role"))
        )
        public_url = str(form.get("public_url") or "").strip()[:200]
        if public_url and not public_url.startswith(("http://", "https://")):
            flash(request, _("L'adresse publique doit commencer par http:// ou https://."), "error")
            return redirect(BASE + "#reglages")
        image_url = str(form.get("card_image") or "").strip()
        if image_url and not image_url.startswith("https://"):
            flash(request, _("L'image de fond de la carte doit être une adresse https://."), "error")
            return redirect(BASE + "#carte")
        message = str(form.get("levelup_message") or "").strip()[:1500]
        if not message or message == logic.default_levelup_message():
            message = logic.DEFAULT_LEVELUP_MESSAGE
        changes: dict[str, Any] = dict(
            xp_min=xp_min, xp_max=xp_max, cooldown=cooldown,
            voice_enabled=form_bool(form, "voice_enabled"),
            voice_xp_per_minute=max(0, min(form_int(form, "voice_xp_per_minute", 10), 10_000)),
            ignore_bots=form_bool(form, "ignore_bots"),
            no_xp_channels=logic.parse_id_list(form.getlist("no_xp_channels")),
            no_xp_roles=logic.parse_id_list(form.getlist("no_xp_roles")),
            role_multipliers=logic.parse_multipliers(form.getlist("rmult_id"), form.getlist("rmult_value")),
            channel_multipliers=logic.parse_multipliers(form.getlist("cmult_id"), form.getlist("cmult_value")),
            levelup_enabled=form_bool(form, "levelup_enabled"),
            levelup_target=target,
            levelup_channel=channel[0] if channel else "",
            levelup_message=message,
            levelup_random=form_bool(form, "levelup_random"),
            levelup_variants=logic.parse_variants(str(form.get("levelup_variants") or "")),
            levelup_embed=form_bool(form, "levelup_embed"),
            rewards=rewards,
            keep_old_rewards=form_bool(form, "keep_old_rewards"),
            public_url=public_url,
        )
        if "card_bg" in form:  # champs de la carte de rang présents
            changes["card"] = logic.normalize_card_theme({
                "accent": form.get("card_accent"), "background": form.get("card_bg"), "image_url": image_url,
                "show_rank": form_bool(form, "card_show_rank"), "show_messages": form_bool(form, "card_show_messages"),
            })
        await module.update_config(**changes)
        await core.db.audit("levels_settings", f"{len(rewards)} récompense(s)")
        flash(request, _("Réglages des niveaux enregistrés."))
        tab = str(form.get("tab") or "")
        return redirect(BASE + (f"#{tab}" if tab.isalpha() else ""))

    # --- carte de rang : aperçu en direct ---------------------------------------------------
    @router.get("/card-preview.png")
    async def card_preview(request: Request, accent: str = "", bg: str = "", image: str = "",
                           rank: str = "1", messages: str = "0"):
        cfg = await module.get_config()
        stored = logic.normalize_card_theme(cfg.get("card"))
        theme = logic.normalize_card_theme({
            "accent": accent or stored["accent"], "background": bg or stored["background"],
            "image_url": image if "image" in request.query_params else stored["image_url"],
            "show_rank": rank in ("1", "on", "true"), "show_messages": messages in ("1", "on", "true"),
        })
        background = await module.fetch_image(theme["image_url"]) if theme["image_url"] else None
        png = await asyncio.to_thread(render_rank_card, sample_card_data(), theme, background)
        return Response(png, media_type="image/png", headers={"Cache-Control": "no-store"})

    # --- classement : actions par membre ------------------------------------------------------
    @router.post("/member/{user_id}/xp")
    async def edit_member_xp(request: Request, user_id: str):
        form = await request.form()
        action = str(form.get("action") or "")
        amount = max(0, min(form_int(form, "amount", 0) or 0, 10_000_000))
        row = await module.repo.get(user_id) if user_id.isdigit() else None
        back = (request.headers.get("referer") or BASE) + "#classement"
        if row is None or action not in ("set", "add", "remove"):
            flash(request, _("Membre ou opération invalide."), "error")
            return redirect(back)
        guild = core.guild()
        member = guild.get_member(int(user_id)) if guild else None
        member = member or _stub_member(row)
        if action == "add":
            res = await module.grant_xp(member, amount, announce=False)
        elif action == "remove":
            res = await module.grant_xp(member, -amount, announce=False)
        else:
            res = await module.grant_xp(member, 0, set_to=amount, announce=False)
        name = row["username"] or user_id
        await core.db.audit("levels_xp", f"{name} ({user_id}) : {action} {amount} → {res['xp']}")
        flash(request, _("XP de %(name)s : %(old)s → %(new)s (niveau %(level)s).", name=name, old=res["old_xp"],
                         new=res["xp"], level=res["level"]))
        return redirect(back)

    @router.post("/reset/{user_id}")
    async def reset_member(request: Request, user_id: str):
        row = await module.repo.get(user_id)
        if not row or not await module.repo.reset(user_id):
            flash(request, _("Membre introuvable dans le classement."), "error")
        else:
            await core.db.audit("levels_reset", f"{row['username']} ({user_id})")
            await _resync_member(module, user_id)
            flash(request, _("XP de %(name)s réinitialisée.", name=row["username"] or user_id))
        return redirect((request.headers.get("referer") or BASE) + "#classement")

    @router.get("/export.csv")
    async def export_csv(request: Request):
        rows = await module.repo.all_ranked()
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")
        w.writerow(["rang", "id", "pseudo", "niveau", "xp", "messages", "minutes_vocal"])
        for i, r in enumerate(rows, start=1):
            w.writerow([i, r["user_id"], r["username"], logic.level_from_total_xp(r["xp"])[0], r["xp"],
                        r["messages"], r["voice_minutes"]])
        stamp = datetime.now(_tz(module)).strftime("%Y-%m-%d")
        return Response("﻿" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="classement-{stamp}.csv"'})  # i18n: ok

    @router.post("/reset-all")
    async def reset_all(request: Request):
        form = await request.form()
        if str(form.get("confirm") or "") != "RESET":
            flash(request, _("Confirmation manquante : rien n'a été effacé."), "error")
            return redirect(BASE + "#zone-dangereuse")
        n = await module.repo.reset_all()
        await core.db.audit("levels_reset_all", f"{n} membre(s)")
        flash(request, ngettext("XP de tout le serveur réinitialisée (%(n)s membre). Les rôles récompenses déjà "
                                "attribués ne sont pas retirés.",
                                "XP de tout le serveur réinitialisée (%(n)s membres). Les rôles récompenses déjà "
                                "attribués ne sont pas retirés.", n), "info")
        return redirect(BASE)

    # --- événement XP boostée -------------------------------------------------------------------
    @router.post("/boost")
    async def start_boost(request: Request):
        form = await request.form()
        try:
            mult = float(str(form.get("multiplier") or "").replace(",", "."))
        except ValueError:
            mult = 0
        if mult not in logic.BOOST_CHOICES:
            flash(request, _("Multiplicateur invalide : choisissez ×1,5, ×2 ou ×3."), "error")
            return redirect(BASE + "#outils")
        now = time.time()
        try:
            until = datetime.strptime(str(form.get("until") or ""), "%Y-%m-%dT%H:%M").replace(tzinfo=_tz(module))
            ends = until.timestamp()
        except ValueError:
            ends = 0
        if ends <= now + 60 or ends > now + MAX_BOOST_DAYS * 86400:
            flash(request, _("Date de fin invalide : elle doit être dans le futur (au plus %(days)s jours).",
                             days=MAX_BOOST_DAYS), "error")
            return redirect(BASE + "#outils")
        channel = logic.parse_id_list([form.get("channel") or ""])
        cfg = await module.get_config()
        boost = dict(cfg.get("boost") or {})
        boost["channel"] = channel[0] if channel else logic.DEFAULT_BOOST_CHANNEL
        await module.update_config(boost=boost)
        announce = form_bool(form, "announce")
        sent = await module.start_boost(mult, ends, announce=announce, now=now)
        await core.db.audit("levels_boost", f"{logic.format_factor(mult)} jusqu'à {fmt_date(ends, _tz(module))}")
        msg = _("XP boostée %(factor)s lancée jusqu'au %(date)s.", factor=logic.format_factor(mult),
                date=fmt_date(ends, _tz(module)))
        if announce:
            msg += " " + (_("Annonce publiée.") if sent else
                          _("Annonce non publiée (bot hors ligne ou salon introuvable)."))
        flash(request, msg, "ok" if sent or not announce else "info")
        return redirect(BASE + "#outils")

    @router.post("/boost/stop")
    async def stop_boost(request: Request):
        await module.stop_boost()
        await core.db.audit("levels_boost", "arrêt")
        flash(request, _("Événement XP boostée arrêté."))
        return redirect(BASE + "#outils")

    return router


async def _resync_member(module: "LevelsModule", user_id: str) -> None:
    """Après une réinitialisation : retire les rôles récompenses si le bot est connecté."""
    guild = module.core.guild()
    if guild is None:
        return
    member = guild.get_member(int(user_id))
    if member is not None:
        await module.sync_rewards(member, 0)


def build_public_router(module: "LevelsModule") -> APIRouter:
    router = APIRouter()

    @router.get("")
    async def public_leaderboard(request: Request, page: int = 1):
        board = await leaderboard_page(module, page)
        cfg = await module.get_config()
        now = time.time()
        return render(request, "levels/public.html", module=module, enabled=await module.is_enabled(),
                      guild_name=module.core.community_name,
                      stats=await module.repo.stats(), podium=await podium(module) if board["page"] == 1 else [],
                      boost=boost_view(module, cfg, now), board_base=PUBLIC_BASE, **board)

    return router
