"""Pages web du module Anniversaires (monté sous /modules/birthdays)."""
from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi import APIRouter, Request

from discordiabot.i18n import _
from discordiabot.web.deps import flash, redirect, render

from . import STATUS_OK, logic, status_label

if TYPE_CHECKING:
    from . import BirthdaysModule

BASE = "/modules/birthdays"


def build_router(module: "BirthdaysModule") -> APIRouter:
    router = APIRouter()

    @router.get("")
    async def index(request: Request, edit: str = ""):
        core = module.core
        today = module.today()
        cfg = await module.get_config()
        guild = core.guild()
        rows = logic.upcoming(await module.repo.list(), today, None)
        for r in rows:
            r["date_text"] = logic.format_date(r["day"], r["month"], r.get("year"))
            r["when_text"] = logic.days_text(r["days_until"])
            r["left"] = guild is not None and guild.get_member(int(r["user_id"])) is None
            r["age_now"] = logic.compute_age(r["day"], r["month"], r.get("year"), today)
        calendar = [
            {"name": str(name).capitalize(), "items": sorted((r for r in rows if r["month"] == i),
                                                        key=lambda r: (r["day"], str(r["username"]).lower()))}
            for i, name in enumerate(logic.MONTHS, start=1)
        ]
        editing = None
        if edit.isdigit():
            editing = await module.repo.get(int(edit))
        history = await module.repo.history(20)
        for h in history:
            h["ok"] = h["status"] == STATUS_OK
            h["status_text"] = status_label(h["status"])
        return render(
            request, "birthdays/index.html",
            module=module, enabled=await module.is_enabled(), config=cfg, rows=rows, calendar=calendar,
            editing=editing, history=history, members=module.members(), months=logic.MONTHS,
            channels=core.text_channels(), roles=core.roles(), variables=logic.VARIABLES,
            today_text=logic.format_date(today.day, today.month, today.year),
            max_year=today.year - logic.MIN_AGE, min_year=logic.MIN_YEAR,
        )

    @router.post("/config")
    async def save_config(request: Request):
        form = await request.form()
        data, errors = logic.validate_config(form)
        if errors:
            for e in errors:
                flash(request, e, "error")
            return redirect(BASE + "#reglages")
        await module.update_config(**data)
        await module.core.db.audit("birthdays_config", "")
        flash(request, _("Réglages enregistrés."))
        return redirect(BASE + "#reglages")

    @router.post("/save")
    async def save(request: Request):
        form = await request.form()
        user_id = logic.clean_id(form.get("member_id")) or logic.clean_id(form.get("user_id"))
        if not user_id:
            flash(request, _("Choisissez un membre ou indiquez un identifiant Discord valide."), "error")
            return redirect(BASE)
        member = module.member(user_id)
        existing = await module.repo.get(int(user_id))
        username = (
            getattr(member, "display_name", None)
            or str(form.get("username") or "").strip()[:100]
            or (existing or {}).get("username")
            or user_id
        )
        year = str(form.get("year") or "").strip() or None
        errors = await module.set_birthday(int(user_id), username, form.get("day"), form.get("month"), year)
        if errors:
            for e in errors:
                flash(request, e, "error")
            return redirect(f"{BASE}?edit={user_id}" if existing else BASE)
        await module.core.db.audit("birthdays_save", f"{user_id} {form.get('day')}/{form.get('month')}")
        flash(request, _("Anniversaire de %(name)s enregistré.", name=username))
        return redirect(BASE)

    @router.post("/{user_id}/delete")
    async def delete(request: Request, user_id: int):
        row = await module.repo.get(user_id)
        if row and await module.repo.delete(user_id):
            await module.core.db.audit("birthdays_delete", str(user_id))
            flash(request, _("Anniversaire de %(name)s supprimé.", name=row["username"] or user_id))
        else:
            flash(request, _("Anniversaire introuvable."), "error")
        return redirect(BASE)

    @router.post("/announce")
    async def announce(request: Request):
        form = await request.form()
        ok, text = await module.announce_now(force=form.get("force") in ("on", "true", "1"))
        flash(request, text, "ok" if ok else "error")
        return redirect(BASE)

    return router
