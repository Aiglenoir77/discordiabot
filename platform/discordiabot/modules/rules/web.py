"""Pages web du module règlement."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Request

from discordiabot.i18n import _
from discordiabot.web.deps import flash, form_bool, get_core, redirect, render

if TYPE_CHECKING:
    from discordiabot.modules.rules import RulesModule


def config_from_form(form: Any, cfg: dict[str, Any], default_label: str = "") -> dict[str, Any]:
    from discordiabot.modules.rules import clean_id, normalize_color

    new = dict(cfg)
    new["channel_id"] = clean_id(form.get("channel_id"))
    new["role_id"] = clean_id(form.get("role_id"))
    new["title"] = str(form.get("title") or "").strip()
    new["text"] = str(form.get("text") or "").replace("\r\n", "\n").strip()
    new["color"] = normalize_color(form.get("color"))
    new["button_label"] = str(form.get("button_label") or "").strip()[:80] or default_label
    new["confirm_message"] = str(form.get("confirm_message") or "").strip()
    new["toggle_remove"] = form_bool(form, "toggle_remove")
    new["message_id"] = clean_id(form.get("message_id"))
    return new


def build_router(module: "RulesModule") -> APIRouter:
    router = APIRouter()
    base = f"/modules/{module.name}"

    @router.get("")
    async def page(request: Request):
        core = get_core(request)
        cfg = await module.get_config()
        count, recent = await module.acceptance_stats(20)
        return render(
            request, "rules/index.html",
            module=module, enabled=await module.is_enabled(), cfg=cfg,
            channels=core.text_channels(), roles=core.roles(),
            count=count, recent=recent,
            link=(f"https://discord.com/channels/{core.settings.guild_id}/{cfg['channel_id']}/{cfg['message_id']}"
                  if cfg["channel_id"] and cfg["message_id"] else ""),
        )

    async def _save(request: Request) -> list[str]:
        from discordiabot.modules.rules import EMBED_DESCRIPTION_LIMIT

        form = await request.form()
        cfg = config_from_form(form, await module.get_config(), module.default_label())
        await module.set_config(cfg)
        warnings = []
        if not cfg["channel_id"]:
            warnings.append(_("Aucun salon choisi pour le règlement."))
        if not cfg["role_id"]:
            warnings.append(_("Aucun rôle choisi : le bouton ne pourra rien attribuer."))
        if len(cfg["text"]) > EMBED_DESCRIPTION_LIMIT:
            warnings.append(_("Le texte dépasse %(limit)s caractères : Discord le refusera.", limit=EMBED_DESCRIPTION_LIMIT))
        return warnings

    @router.post("")
    async def save(request: Request):
        warnings = await _save(request)
        flash(request, _("Réglages du règlement enregistrés."))
        for w in warnings:
            flash(request, w, "info")
        return redirect(base)

    @router.post("/publish")
    async def publish(request: Request):
        from discordiabot.modules.rules import PublishError

        await _save(request)
        try:
            flash(request, await module.publish())
        except PublishError as exc:
            flash(request, str(exc), "error")
        return redirect(base)

    return router
