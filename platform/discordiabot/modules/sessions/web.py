"""Pages web du module sessions (monté sous /modules/sessions)."""
from __future__ import annotations

from datetime import time, timedelta
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Request

from discordiabot.i18n import _
from discordiabot.web.deps import flash, form_bool, form_int, redirect, render

from . import dates, logic
from .module import SessionError

if TYPE_CHECKING:
    from .module import SessionsModule

BASE = "/modules/sessions"
BADGES = {"planned": "info", "live": "ok", "done": "", "cancelled": "error"}


def build_router(module: "SessionsModule") -> APIRouter:
    router = APIRouter()

    def categories() -> list[dict[str, str]]:
        guild = module.core.guild()
        if guild is None:
            return []
        return [{"id": str(c.id), "name": c.name} for c in guild.categories]

    async def games_map() -> dict[str, dict[str, Any]]:
        return {g["name"].lower(): g for g in await module.repo.games()}

    def decorate(s: dict[str, Any], games: dict[str, dict[str, Any]], channels: list[dict]) -> dict[str, Any]:
        tz = dates.as_tz(module.tz)
        start = logic.parse_utc(s["starts_at_utc"])
        loc = start.astimezone(tz) if start else None
        game = games.get((s.get("game") or "").lower())
        chan = next((c for c in channels if c["id"] == str(s.get("channel_id"))), None)
        going = int(s.get("going") or 0)
        return {
            **s,
            "start_label": dates.format_local(start, tz),
            "time_label": f"{loc:%H:%M}" if loc else "",
            "date_label": f"{loc:%d/%m}" if loc else "",
            "status_text": str(logic.STATUSES.get(s["status"], s["status"])),
            "badge": BADGES.get(s["status"], ""),
            "places": logic.places_text(going, int(s["slots"])),
            "full": going >= int(s["slots"]),
            "color": logic.normalize_color(game["color"]) if game else "#6B97FF",
            "image": game["image_url"] if game else "",
            "organizer": module.member_name(s["organizer_id"]) if s.get("organizer_id") else _("Tableau de bord"),
            "channel_text": ("#" + chan["name"]) if chan else (f"#{s['channel_id']}" if s.get("channel_id") else "—"),
            "recurrence_text": dates.describe_recurrence(start, tz) if s.get("recurrence") == "weekly" and start else "",
            "duration_text": dates.format_minutes(s.get("duration_min") or 0),
        }

    def week_days(offset: int, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        tz = dates.as_tz(module.tz)
        today = module.now().astimezone(tz).date()
        monday = today - timedelta(days=today.weekday()) + timedelta(weeks=offset)
        days = []
        for i in range(7):
            d = monday + timedelta(days=i)
            days.append({
                "label": dates.weekday_short(d.weekday()), "num": d.day,
                "month": dates.month_short(d.month), "today": d == today, "past": d < today,
                "sessions": [s for s in rows if (logic.parse_utc(s["starts_at_utc"]).astimezone(tz).date() == d)],
            })
        return days

    @router.get("")
    async def index(request: Request):
        core = module.core
        cfg = await module.get_config()
        channels, roles = core.text_channels(), core.roles()
        games_list = await module.repo.games()
        gmap = {g["name"].lower(): g for g in games_list}
        offset = max(-8, min(52, form_int(request.query_params, "semaine", 0) or 0))
        tz = dates.as_tz(module.tz)
        today = module.now().astimezone(tz).date()
        monday = today - timedelta(days=today.weekday()) + timedelta(weeks=offset)
        wk_start = dates.local_to_utc(monday, time(0, 0), tz)
        wk_end = dates.local_to_utc(monday + timedelta(days=7), time(0, 0), tz)
        week_rows = [decorate(s, gmap, channels) for s in await module.repo.between(logic.to_iso(wk_start),
                                                                                    logic.to_iso(wk_end))]
        upcoming = [decorate(s, gmap, channels) for s in await module.repo.upcoming()]
        past = [decorate(s, gmap, channels) for s in await module.repo.past(30)]
        return render(
            request, "sessions/index.html", module=module, enabled=await module.is_enabled(), config=cfg,
            channels=channels, roles=roles, categories=categories(), games=games_list, upcoming=upcoming, past=past,
            days=week_days(offset, week_rows), offset=offset,
            week_label=_("Semaine du %(day)s %(month)s", day=monday.day, month=dates.month_short(monday.month)),
            live_count=sum(1 for s in upcoming if s["status"] == "live"),
        )

    async def render_new(request: Request, values: dict[str, Any], errors: list[str] | None = None, status: int = 200):
        core = module.core
        resp = render(request, "sessions/new.html", module=module, enabled=await module.is_enabled(), v=values,
                      errors=errors or [], games=await module.repo.games(), channels=core.text_channels(),
                      roles=core.roles())
        resp.status_code = status
        return resp

    @router.get("/new")
    async def new(request: Request):
        cfg = await module.get_config()
        return await render_new(request, {
            "channel_id": cfg.get("channel_id") or "", "slots": cfg.get("default_slots") or 5,
            "duration": dates.format_minutes(int(cfg.get("default_duration") or 120)).replace(" ", "")})

    @router.post("/create")
    async def create(request: Request):
        form = await request.form()
        values = {k: str(form.get(k) or "").strip() for k in
                  ("game", "when", "when_at", "slots", "duration", "description", "role_id", "channel_id")}
        values["weekly"] = form_bool(form, "weekly")
        errors: list[str] = []
        when = None
        text = values["when"] or values["when_at"]
        try:
            when = dates.parse_when(text, module.now(), module.tz)
        except dates.DateError as exc:
            errors.append(str(exc))
        try:
            minutes = logic.parse_duration_minutes(values["duration"])
        except dates.DateError as exc:
            errors.append(str(exc))
            minutes = logic.DEFAULT_DURATION
        data = {"game": values["game"], "slots": form_int(form, "slots", 0), "duration_min": minutes,
                "description": values["description"], "role_id": values["role_id"],
                "channel_id": values["channel_id"],
                "recurrence": "weekly" if (values["weekly"] or (when and when.weekly)) else ""}
        errors += logic.validate_session(data)
        if errors:
            return await render_new(request, values, errors, status=422)
        data["starts_at_utc"] = logic.to_iso(when.start)
        try:
            s = await module.create_session(data)
        except SessionError as exc:
            return await render_new(request, values, [str(exc)], status=422)
        await module.core.db.audit("sessions_create", f"{s['id']} {s['game']}")
        flash(request, _("Session « %(game)s » publiée pour le %(date)s.", game=s["game"],
                         date=dates.format_local(when.start, module.tz)))
        return redirect(f"{BASE}/{s['id']}")

    # --- jeux ------------------------------------------------------------------------------------------------
    @router.post("/games")
    async def save_game(request: Request):
        form = await request.form()
        game, errors = logic.validate_game(form.get("name"), form.get("color"), form.get("image_url"))
        if errors:
            flash(request, " ".join(errors), "error")
        else:
            existed = await module.repo.game_by_name(game["name"])
            await module.repo.upsert_game(game["name"], game["color"], game["image_url"])
            await module.core.db.audit("sessions_game", game["name"])
            if existed:
                flash(request, _("Jeu « %(name)s » mis à jour.", name=game["name"]))
            else:
                flash(request, _("Jeu « %(name)s » ajouté.", name=game["name"]))
        return redirect(f"{BASE}#jeux")

    @router.post("/games/{gid}/delete")
    async def delete_game(request: Request, gid: int):
        row = await module.repo.delete_game(gid)
        if row:
            await module.core.db.audit("sessions_game_delete", row["name"])
            flash(request, _("Jeu « %(name)s » retiré du catalogue.", name=row["name"]))
        else:
            flash(request, _("Jeu introuvable."), "error")
        return redirect(f"{BASE}#jeux")

    # --- réglages --------------------------------------------------------------------------------------------
    @router.post("/config")
    async def save_config(request: Request):
        form = await request.form()
        ids = {k: str(form.get(k) or "").strip() for k in ("channel_id", "voice_category_id", "create_role_id")}
        if any(v and not v.isdigit() for v in ids.values()):
            flash(request, _("Salon, catégorie ou rôle invalide."), "error")
            return redirect(f"{BASE}#reglages")
        try:
            duration = logic.parse_duration_minutes(form.get("default_duration"))
        except dates.DateError as exc:
            flash(request, str(exc), "error")
            return redirect(f"{BASE}#reglages")
        slots = max(logic.MIN_SLOTS, min(logic.MAX_SLOTS, form_int(form, "default_slots", 5) or 5))
        await module.update_config(
            **ids, default_duration=duration, default_slots=slots,
            remind_60=form_bool(form, "remind_60"), remind_15=form_bool(form, "remind_15"),
            remind_dm=form_bool(form, "remind_dm"), remind_channel=form_bool(form, "remind_channel"),
            auto_voice=form_bool(form, "auto_voice"), native_event=form_bool(form, "native_event"),
            auto_thread=form_bool(form, "auto_thread"),
        )
        await module.core.db.audit("sessions_config", "")
        flash(request, _("Réglages enregistrés."))
        return redirect(f"{BASE}#reglages")

    # --- détail ----------------------------------------------------------------------------------------------
    @router.get("/{sid}")
    async def detail(request: Request, sid: int):
        s = await module.repo.get(sid)
        if not s:
            flash(request, _("Session introuvable."), "error")
            return redirect(BASE)
        parts = await module.repo.participants(sid)
        s["going"] = logic.counts(parts)["going"]
        groups = []
        for status in ("going", "waitlist", "maybe", "declined"):
            ids = logic.ordered(parts, status)
            ts = {str(p["user_id"]): p["ts"] for p in parts}
            groups.append({"status": status, "label": str(logic.RSVP_LABELS[status]),
                           "people": [{"id": u, "name": module.member_name(u), "ts": ts[u][:19],
                                       "organizer": u == str(s.get("organizer_id") or "")} for u in ids]})
        return render(request, "sessions/detail.html", module=module, enabled=await module.is_enabled(),
                      s=decorate(s, await games_map(), module.core.text_channels()), groups=groups,
                      jump=module.jump_url(s))

    async def _action(request: Request, sid: int, ok: bool, text: str, audit: str, target: str | None = None):
        if ok:
            await module.core.db.audit(audit, str(sid))
        flash(request, text, "ok" if ok else "error")
        return redirect(target or f"{BASE}/{sid}")

    @router.post("/{sid}/cancel")
    async def cancel(request: Request, sid: int):
        form = await request.form()
        ok, text = await module.cancel(sid, stop_series=form_bool(form, "stop_series"))
        return await _action(request, sid, ok, text, "sessions_cancel")

    @router.post("/{sid}/reschedule")
    async def reschedule(request: Request, sid: int):
        form = await request.form()
        try:
            when = dates.parse_when(str(form.get("when") or form.get("when_at") or ""), module.now(), module.tz)
        except dates.DateError as exc:
            flash(request, str(exc), "error")
            return redirect(f"{BASE}/{sid}")
        ok, text = await module.reschedule(sid, when.start)
        return await _action(request, sid, ok, text, "sessions_reschedule")

    @router.post("/{sid}/republish")
    async def republish(request: Request, sid: int):
        ok, text = await module.republish(sid)
        return await _action(request, sid, ok, text, "sessions_republish")

    @router.post("/{sid}/lock")
    async def lock(request: Request, sid: int):
        s = await module.repo.get(sid)
        if not s:
            flash(request, _("Session introuvable."), "error")
            return redirect(BASE)
        ok, text = await module.set_locked(sid, not s["locked"])
        return await _action(request, sid, ok, text, "sessions_lock")

    @router.post("/{sid}/delete")
    async def delete(request: Request, sid: int):
        s = await module.repo.get(sid)
        if not s:
            flash(request, _("Session introuvable."), "error")
        elif s["status"] in ("planned", "live"):
            flash(request, _("Annule d'abord cette session avant de la retirer de l'historique."), "error")
        else:
            await module.repo.delete(sid)
            await module.core.db.audit("sessions_delete", f"{sid} {s['game']}")
            flash(request, _("« %(game)s » retirée de l'historique.", game=s["game"]))
        return redirect(f"{BASE}#historique")

    return router

