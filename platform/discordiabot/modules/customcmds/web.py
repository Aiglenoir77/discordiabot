"""Pages web du module Commandes personnalisées."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Request

from discordiabot.i18n import _
from discordiabot.web.deps import flash, form_bool, form_int, redirect, render

from . import logic

if TYPE_CHECKING:
    from .module import CustomCommandsModule

BASE = "/modules/customcmds"

EMPTY = {
    "id": None, "name": "", "description": "", "trigger_type": "prefix", "aliases": [], "response_type": "text",
    "content": "", "embed_title": "", "embed_description": "", "embed_color": logic.DEFAULT_COLOR,
    "embed_image_url": "", "embed_footer": "", "reply": False, "delete_trigger": False, "ephemeral": False,
    "dm": False, "add_role_ids": [], "remove_role_ids": [], "toggle_role_ids": [], "allowed_role_ids": [],
    "allowed_channel_ids": [], "cooldown_seconds": 0, "uses": 0, "enabled": True,
}


def parse_form(form: Any) -> dict[str, Any]:
    def text(key: str, limit: int) -> str:
        return str(form.get(key) or "").strip()[:limit]

    def ids(key: str) -> list[str]:
        values = form.getlist(key)
        if len(values) == 1:  # saisie libre (bot hors ligne) : « 1, 2, 3 »
            return logic.parse_id_list(values[0])
        return logic.parse_id_list(values)

    return {
        "name": logic.normalize_name(form.get("name")),
        "description": text("description", 200),
        "trigger_type": str(form.get("trigger_type") or "prefix"),
        "aliases": logic.parse_aliases(str(form.get("aliases") or "")),
        "response_type": str(form.get("response_type") or "text"),
        "content": str(form.get("content") or "").strip()[: logic.CONTENT_MAX],
        "embed_title": text("embed_title", 256),
        "embed_description": str(form.get("embed_description") or "").strip()[: logic.EMBED_DESCRIPTION_MAX],
        "embed_color": logic.normalize_color(form.get("embed_color")),
        "embed_image_url": text("embed_image_url", 500),
        "embed_footer": text("embed_footer", 2048),
        "reply": form_bool(form, "reply"),
        "delete_trigger": form_bool(form, "delete_trigger"),
        "ephemeral": form_bool(form, "ephemeral"),
        "dm": form_bool(form, "dm"),
        "add_role_ids": ids("add_role_ids"),
        "remove_role_ids": ids("remove_role_ids"),
        "toggle_role_ids": ids("toggle_role_ids"),
        "allowed_role_ids": ids("allowed_role_ids"),
        "allowed_channel_ids": ids("allowed_channel_ids"),
        "cooldown_seconds": max(0, min(form_int(form, "cooldown_seconds", 0) or 0, 7 * 86400)),
        "enabled": form_bool(form, "enabled"),
    }


def _is_slash(cmd: dict[str, Any] | None) -> bool:
    return bool(cmd) and cmd.get("trigger_type") in ("slash", "both")


def build_router(module: "CustomCommandsModule") -> APIRouter:
    router = APIRouter()
    core = module.core

    async def apply_slash(request: Request) -> None:
        """Enregistre/synchronise les commandes slash si nécessaire et affiche le résultat."""
        result = await module.slash.apply()
        if result is None and core.bot is None:
            result = ("info", _("Commandes slash : modification appliquée au prochain démarrage du bot."))
        if result:
            flash(request, result[1], result[0])

    async def edit_page(request: Request, cmd: dict[str, Any], errors: list[str] | None = None,
                        status: int = 200):
        cfg = await module.get_config()
        resp = render(
            request, "customcmds/edit.html", module=module, cmd=cmd, errors=errors or [],
            roles=core.roles(), channels=core.text_channels(), trigger_types=logic.TRIGGER_TYPES,
            response_types=logic.RESPONSE_TYPES, variables=logic.VARIABLES, samples=logic.SAMPLE_VALUES,
            prefix=cfg.get("prefix") or "!", slash_limit=logic.SLASH_LIMIT,
        )
        resp.status_code = status
        return resp

    @router.get("")
    async def index(request: Request):
        cmds = await module.repo.list()
        cfg = await module.get_config()
        return render(
            request, "customcmds/index.html", module=module, enabled=await module.is_enabled(), cfg=cfg,
            cmds=cmds, trigger_types=logic.TRIGGER_TYPES, slash_count=sum(1 for c in cmds if _is_slash(c) and c["enabled"]),
            slash_limit=logic.SLASH_LIMIT, skipped=module.slash.skipped,
        )

    @router.post("/settings")
    async def save_settings(request: Request):
        form = await request.form()
        prefix = str(form.get("prefix") or "").strip()
        if not prefix or len(prefix) > 5 or any(ch.isspace() for ch in prefix):
            flash(request, _("Préfixe invalide : 1 à 5 caractères, sans espace."), "error")
            return redirect(BASE + "#reglages")
        await module.update_config(
            prefix=prefix,
            permission_message=str(form.get("permission_message") or "").strip()[:500],
            silent_cooldown=form_bool(form, "silent_cooldown"),
        )
        await core.db.audit("customcmds_settings", f"préfixe {prefix}")
        flash(request, _("Réglages enregistrés."))
        return redirect(BASE + "#reglages")

    @router.get("/new")
    async def new(request: Request):
        return await edit_page(request, dict(EMPTY))

    @router.get("/{cmd_id:int}")
    async def edit(request: Request, cmd_id: int):
        cmd = await module.repo.get(cmd_id)
        if not cmd:
            flash(request, _("Commande introuvable."), "error")
            return redirect(BASE)
        return await edit_page(request, cmd)

    @router.post("/save")
    async def save(request: Request):
        form = await request.form()
        cmd_id = form_int(form, "id")
        old = await module.repo.get(cmd_id) if cmd_id else None
        if cmd_id and not old:
            flash(request, _("Commande introuvable."), "error")
            return redirect(BASE)
        data = parse_form(form)
        errors = await module.validation_errors(data, exclude_id=cmd_id)
        if errors:
            return await edit_page(request, {**EMPTY, **(old or {}), **data, "id": cmd_id}, errors, status=400)
        if old:
            await module.repo.update(cmd_id, data)
            module.cooldowns.reset(cmd_id)
            await core.db.audit("customcmds_update", f"{data['name']} (n° {cmd_id})")
            flash(request, _("Commande « %(name)s » mise à jour.", name=data["name"]))
        else:
            cmd_id = await module.repo.create(data)
            await core.db.audit("customcmds_create", f"{data['name']} (n° {cmd_id})")
            flash(request, _("Commande « %(name)s » créée.", name=data["name"]))
        if _is_slash(old) or _is_slash(data):
            await apply_slash(request)
        return redirect(BASE)

    @router.post("/{cmd_id:int}/delete")
    async def delete(request: Request, cmd_id: int):
        cmd = await module.repo.get(cmd_id)
        if not cmd:
            flash(request, _("Commande introuvable."), "error")
            return redirect(BASE)
        await module.repo.delete(cmd_id)
        module.cooldowns.reset(cmd_id)
        await core.db.audit("customcmds_delete", f"{cmd['name']} (n° {cmd_id})")
        flash(request, _("Commande « %(name)s » supprimée.", name=cmd["name"]))
        if _is_slash(cmd):
            await apply_slash(request)
        return redirect(BASE)

    @router.post("/{cmd_id:int}/duplicate")
    async def duplicate(request: Request, cmd_id: int):
        new_id = await module.repo.duplicate(cmd_id)
        if not new_id:
            flash(request, _("Commande introuvable."), "error")
            return redirect(BASE)
        copy = await module.repo.get(new_id)
        await core.db.audit("customcmds_duplicate", f"{cmd_id} -> {copy['name']}")
        flash(request, _("Copie « %(name)s » créée (désactivée) : modifiez-la puis activez-la.", name=copy["name"]))
        return redirect(f"{BASE}/{new_id}")

    @router.post("/{cmd_id:int}/toggle")
    async def toggle(request: Request, cmd_id: int):
        cmd = await module.repo.get(cmd_id)
        if not cmd:
            flash(request, _("Commande introuvable."), "error")
            return redirect(BASE)
        enabled = not cmd["enabled"]
        if enabled:
            errors = await module.validation_errors({**cmd, "enabled": True}, exclude_id=cmd_id)
            if errors:
                flash(request, _("Activation impossible : %(errors)s", errors=" ".join(errors)), "error")
                return redirect(BASE)
        await module.repo.set_enabled(cmd_id, enabled)
        await core.db.audit("customcmds_toggle", f"{cmd['name']} -> {'on' if enabled else 'off'}")
        if enabled:
            flash(request, _("Commande « %(name)s » activée.", name=cmd["name"]))
        else:
            flash(request, _("Commande « %(name)s » désactivée.", name=cmd["name"]))
        if _is_slash(cmd):
            await apply_slash(request)
        return redirect(BASE)

    return router
