"""Pages web du module tickets : réglages, panneaux, liste des tickets, transcriptions."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from discordiabot.i18n import _
from discordiabot.web.deps import flash, form_bool, form_int, get_core, redirect, render

from .logic import (
    CLOSE_MODES,
    DEFAULT_COLOR,
    DEFAULT_NAME_TEMPLATE,
    DEFAULT_WELCOME,
    MAX_CATEGORIES,
    MAX_QUESTIONS,
    STYLES,
    clean_id,
    format_duration,
    format_number,
    normalize_color,
    parse_categories,
    validate_panel,
)
from .transcript import CSP

if TYPE_CHECKING:
    from .module import TicketsModule


def panel_from_form(form: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    style = str(form.get("style") or "buttons")
    panel = {
        "title": str(form.get("title") or "").strip(),
        "description": str(form.get("description") or "").replace("\r\n", "\n").strip(),
        "color": normalize_color(form.get("color")),
        "style": style,
        "channel_id": clean_id(form.get("channel_id")),
        "enabled": 1 if form_bool(form, "enabled") else 0,
    }
    return panel, parse_categories(str(form.get("categories_json") or "[]"))


def discord_categories(core: Any) -> list[dict[str, str]]:
    guild = core.guild()
    if guild is None:
        return []
    return [{"id": str(c.id), "name": c.name} for c in sorted(guild.categories, key=lambda c: c.position)]


def message_link(guild_id: int, panel: dict[str, Any]) -> str:
    if not (clean_id(panel.get("channel_id")) and clean_id(panel.get("message_id"))):
        return ""
    return f"https://discord.com/channels/{guild_id}/{panel['channel_id']}/{panel['message_id']}"


def age_seconds(stamp: str | None) -> float | None:
    """Ancienneté d'un horodatage UTC de la base ; ``None`` s'il est illisible."""
    try:
        return max(0.0, (datetime.now(timezone.utc) - datetime.fromisoformat(stamp or "").replace(tzinfo=timezone.utc)).total_seconds())
    except ValueError:
        return None


def build_router(module: "TicketsModule") -> APIRouter:
    router = APIRouter()
    base = f"/modules/{module.name}"

    async def _render_form(request: Request, panel: dict[str, Any], categories: list[dict[str, Any]],
                           errors: list[str] | None = None, status: int = 200):
        core = get_core(request)
        response = render(
            request, "tickets/form.html", module=module, enabled=await module.is_enabled(), panel=panel,
            categories_json=json.dumps(categories, ensure_ascii=False), errors=errors or [],
            channels=core.text_channels(), roles=core.roles(), dcategories=discord_categories(core),
            styles=STYLES, link=message_link(core.settings.guild_id, panel),
            max_categories=MAX_CATEGORIES, max_questions=MAX_QUESTIONS,
            default_template=DEFAULT_NAME_TEMPLATE, default_welcome=str(DEFAULT_WELCOME),
        )
        response.status_code = status
        return response

    # --- accueil et réglages -------------------------------------------------------------------
    @router.get("")
    async def index(request: Request):
        core = get_core(request)
        channels = {c["id"]: c["name"] for c in core.text_channels()}
        panels = await module.repo.list_panels()
        for p in panels:
            p["link"] = message_link(core.settings.guild_id, p)
            p["channel_name"] = channels.get(p["channel_id"], "")
        stats = await module.repo.stats()
        stats["avg_claim"] = format_duration(stats["avg_claim_seconds"])
        stats["avg_resolve"] = format_duration(stats["avg_resolve_seconds"])
        opened = sorted(await module.repo.list_tickets(status="open"), key=lambda t: t["opened_at"] or "")
        for t in opened:
            t["age"] = format_duration(age_seconds(t["opened_at"]))
        return render(
            request, "tickets/index.html", module=module, enabled=await module.is_enabled(),
            panels=panels, styles=STYLES, stats=stats, config=await module.get_config(),
            channels=core.text_channels(), close_modes=CLOSE_MODES,
            waiting=[t for t in opened if not t["claimed_by_name"]], claimed=[t for t in opened if t["claimed_by_name"]],
            fmt=format_number, guild_id=core.settings.guild_id,
        )

    @router.post("/settings")
    async def settings(request: Request):
        form = await request.form()
        mode = str(form.get("close_mode") or "delete")
        cfg = await module.update_config(
            max_open_per_category=max(0, min(form_int(form, "max_open_per_category", 1) or 0, 10)),
            cooldown=max(0, min(form_int(form, "cooldown", 60) or 0, 86400)),
            transcript_channel_id=clean_id(form.get("transcript_channel_id")),
            dm_transcript=form_bool(form, "dm_transcript"),
            close_mode=mode if mode in CLOSE_MODES else "delete",
            delete_delay=max(0, min(form_int(form, "delete_delay", 5) or 0, 300)),
            ping_staff=form_bool(form, "ping_staff"),
        )
        await get_core(request).db.audit("tickets_settings", json.dumps(cfg))
        flash(request, _("Réglages des tickets enregistrés."))
        return redirect(f"{base}#reglages")

    # --- panneaux ------------------------------------------------------------------------------
    @router.get("/panels/new")
    async def new_panel(request: Request):
        panel = {"id": None, "channel_id": "", "message_id": "", "title": _("🎫 Besoin d'aide ?"),
                 "description": _("Clique sur le bouton correspondant à ta demande : un salon privé avec le staff "
                                  "sera créé pour toi."),
                 "color": DEFAULT_COLOR, "style": "buttons", "enabled": 1}
        return await _render_form(request, panel, [])

    @router.post("/panels/new")
    async def create_panel(request: Request):
        panel, categories = panel_from_form(await request.form())
        errors = validate_panel(panel, categories)
        if errors:
            panel.update(id=None, message_id="")
            return await _render_form(request, panel, categories, errors, status=400)
        panel_id = await module.repo.create_panel(panel)
        await module.repo.save_categories(panel_id, categories)
        await get_core(request).db.audit("tickets_panel_create", panel["title"])
        flash(request, _("Panneau « %(title)s » créé. Publie-le pour l'afficher sur Discord.", title=panel["title"]))
        return redirect(f"{base}/panels/{panel_id}")

    @router.get("/panels/{panel_id:int}")
    async def edit_panel(request: Request, panel_id: int):
        panel = await module.repo.get_panel(panel_id)
        if panel is None:
            flash(request, _("Panneau introuvable."), "error")
            return redirect(f"{base}#panneaux")
        return await _render_form(request, panel, await module.repo.categories(panel_id))

    @router.post("/panels/{panel_id:int}")
    async def save_panel(request: Request, panel_id: int):
        from .module import PublishError

        old = await module.repo.get_panel(panel_id)
        if old is None:
            flash(request, _("Panneau introuvable."), "error")
            return redirect(f"{base}#panneaux")
        form = await request.form()
        panel, categories = panel_from_form(form)
        errors = validate_panel(panel, categories)
        if errors:
            panel.update(id=panel_id, message_id=old["message_id"])
            return await _render_form(request, panel, categories, errors, status=400)
        await module.repo.update_panel(panel_id, panel)
        await module.repo.save_categories(panel_id, categories)
        flash(request, _("Panneau « %(title)s » enregistré.", title=panel["title"]))
        if old["message_id"] and old["channel_id"] != panel["channel_id"]:
            await module.repo.set_message(panel_id, "")
            flash(request, _("Salon modifié : un nouveau message sera publié ; pense à supprimer l'ancien."), "info")
        if form.get("action") == "publish":
            try:
                flash(request, await module.publish(panel_id))
            except PublishError as exc:
                flash(request, str(exc), "error")
        elif old["message_id"]:
            flash(request, _("Le message déjà publié n'est pas modifié tant que tu ne cliques pas sur « Mettre à jour »."),
                  "info")
        return redirect(f"{base}/panels/{panel_id}")

    @router.post("/panels/{panel_id:int}/publish")
    async def publish_panel(request: Request, panel_id: int):
        from .module import PublishError

        try:
            flash(request, await module.publish(panel_id))
        except PublishError as exc:
            flash(request, str(exc), "error")
        return redirect(f"{base}/panels/{panel_id}" if await module.repo.get_panel(panel_id) else f"{base}#panneaux")

    @router.post("/panels/{panel_id:int}/delete")
    async def delete_panel(request: Request, panel_id: int):
        form = await request.form()
        panel = await module.repo.get_panel(panel_id)
        warnings = await module.delete_panel(panel_id, delete_message=form_bool(form, "delete_message"))
        if panel is not None:
            flash(request, _("Panneau « %(title)s » supprimé (l'historique des tickets est conservé).", title=panel["title"]))
        for w in warnings:
            flash(request, w, "error" if panel is None else "info")
        return redirect(f"{base}#panneaux")

    # --- tickets -------------------------------------------------------------------------------
    @router.get("/tickets")
    async def tickets(request: Request, status: str = "", category: str = "", q: str = ""):
        status = status if status in ("open", "closed") else ""
        category_id = int(category) if category.isdigit() else None
        q = q.strip()[:100]
        rows = await module.repo.list_tickets(status=status, category_id=category_id, query=q)
        for t in rows:
            t["has_transcript"] = module.transcript_file(t["id"]).is_file()
        return render(
            request, "tickets/tickets.html", module=module, enabled=await module.is_enabled(), tickets=rows,
            status=status, category=category_id, q=q, categories=await module.repo.all_categories(),
            fmt=format_number, guild_id=get_core(request).settings.guild_id,
        )

    @router.get("/tickets/{ticket_id:int}/transcript")
    async def transcript(request: Request, ticket_id: int):
        ticket = await module.repo.get_ticket(ticket_id)
        if ticket is None:
            raise HTTPException(status_code=404, detail=_("Ticket inconnu"))
        path = module.transcript_file(ticket["id"])  # chemin dérivé de l'id entier, jamais de la requête
        if not path.is_file():
            raise HTTPException(status_code=404, detail=_("Pas de transcription pour ce ticket"))
        return HTMLResponse(path.read_text(encoding="utf-8"), headers={
            "Content-Security-Policy": CSP + "; frame-ancestors 'self'",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
        })

    @router.post("/tickets/{ticket_id:int}/close")
    async def close(request: Request, ticket_id: int):
        from .module import TicketError

        form = await request.form()
        try:
            flash(request, await module.close_from_web(ticket_id, str(form.get("reason") or "").strip()[:500]))
        except TicketError as exc:
            flash(request, str(exc), "error")
        return redirect(base if form.get("from") == "index" else f"{base}/tickets")

    return router
