"""Pages web du module bienvenue."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Request

from discordiabot.modules.welcome.formatting import (
    SAMPLE_VALUES,
    VARIABLES,
    clean_id,
    normalize_color,
    parse_id_list,
    render_template,
)
from discordiabot.i18n import _
from discordiabot.web.deps import flash, form_bool, get_core, redirect, render

if TYPE_CHECKING:
    from discordiabot.modules.welcome import WelcomeModule


def _text(form: Any, key: str) -> str:
    return str(form.get(key) or "").replace("\r\n", "\n").strip()


def config_from_form(form: Any, cfg: dict[str, Any]) -> dict[str, Any]:
    new = dict(cfg)
    new["join_enabled"] = form_bool(form, "join_enabled")
    new["join_channel_id"] = clean_id(form.get("join_channel_id"))
    new["join_mode"] = "embed" if form.get("join_mode") == "embed" else "text"
    new["join_title"] = _text(form, "join_title")
    new["join_text"] = _text(form, "join_text")
    new["join_color"] = normalize_color(form.get("join_color"))
    new["join_thumbnail"] = form_bool(form, "join_thumbnail")
    new["leave_enabled"] = form_bool(form, "leave_enabled")
    new["leave_channel_id"] = clean_id(form.get("leave_channel_id"))
    new["leave_text"] = _text(form, "leave_text")
    new["dm_enabled"] = form_bool(form, "dm_enabled")
    new["dm_text"] = _text(form, "dm_text")
    # Liste déroulante multiple (bot en ligne) ou saisie libre d'ids (bot hors ligne)
    if "autoroles_text" in form:
        new["autoroles"] = parse_id_list(form.get("autoroles_text"))
    else:
        new["autoroles"] = parse_id_list(form.getlist("autoroles"))
    new["ignore_bots"] = form_bool(form, "ignore_bots")
    return new


def build_router(module: "WelcomeModule") -> APIRouter:
    router = APIRouter()
    base = f"/modules/{module.name}"

    @router.get("")
    async def page(request: Request):
        core = get_core(request)
        cfg = await module.get_config()
        preview = {
            "join_title": render_template(cfg["join_title"], SAMPLE_VALUES),
            "join_text": render_template(cfg["join_text"], SAMPLE_VALUES),
            "leave_text": render_template(cfg["leave_text"], SAMPLE_VALUES),
            "dm_text": render_template(cfg["dm_text"], SAMPLE_VALUES),
        }
        return render(
            request, "welcome/index.html",
            module=module, enabled=await module.is_enabled(), cfg=cfg,
            channels=core.text_channels(), roles=core.roles(),
            variables=VARIABLES, preview=preview,
            samples={k: str(v) for k, v in SAMPLE_VALUES.items()},
        )

    async def _save(request: Request) -> None:
        form = await request.form()
        await module.set_config(config_from_form(form, await module.get_config()))

    @router.post("")
    async def save(request: Request):
        await _save(request)
        flash(request, _("Réglages de bienvenue enregistrés."))
        return redirect(base)

    @router.post("/test")
    async def test(request: Request):
        from discordiabot.modules.welcome import SendError

        await _save(request)
        try:
            flash(request, await module.send_test())
        except SendError as exc:
            flash(request, str(exc), "error")
        return redirect(base)

    return router
