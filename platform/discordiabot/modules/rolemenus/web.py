"""Pages web du module rolemenus : liste, création/édition, publication, suppression, duplication."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Request

from discordiabot.modules.rolemenus.logic import (
    BUTTON_STYLES,
    DEFAULT_COLOR,
    MAX_OPTIONS,
    MAX_REACTIONS,
    MODES,
    STYLES,
    clean_id,
    normalize_color,
    validate_menu,
)
from discordiabot.i18n import _
from discordiabot.web.deps import flash, form_bool, form_int, get_core, redirect, render

if TYPE_CHECKING:
    from discordiabot.modules.rolemenus.module import RoleMenusModule


def menu_from_form(form: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Formulaire → (menu, options). Les lignes d'option entièrement vides sont ignorées."""
    style = str(form.get("style") or "buttons")
    mode = str(form.get("mode") or "normal")
    menu = {
        "name": str(form.get("name") or "").strip(),
        "channel_id": clean_id(form.get("channel_id")),
        "title": str(form.get("title") or "").strip(),
        "description": str(form.get("description") or "").replace("\r\n", "\n").strip(),
        "color": normalize_color(form.get("color")),
        "style": style,
        "mode": mode,
        "max_roles": form_int(form, "max_roles", 0) or 0,
        "required_role_id": clean_id(form.get("required_role_id")),
        "enabled": 1 if form_bool(form, "enabled") else 0,
    }
    columns = {
        key: form.getlist(f"opt_{key}")
        for key in ("id", "role_id", "label", "emoji", "description", "button_style")
    }
    count = max((len(v) for v in columns.values()), default=0)
    options = []
    for i in range(count):
        row = {k: (str(v[i]).strip() if i < len(v) else "") for k, v in columns.items()}
        if not (row["role_id"] or row["label"] or row["emoji"] or row["description"]):
            continue
        row["role_id"] = clean_id(row["role_id"]) or row["role_id"]
        row["button_style"] = row["button_style"] or "secondary"
        options.append(row)
    return menu, options


def message_link(guild_id: int, menu: dict[str, Any]) -> str:
    if not (clean_id(menu.get("channel_id")) and clean_id(menu.get("message_id"))):
        return ""
    return f"https://discord.com/channels/{guild_id}/{menu['channel_id']}/{menu['message_id']}"


def build_router(module: "RoleMenusModule") -> APIRouter:
    router = APIRouter()
    base = f"/modules/{module.name}"

    def _form_context(request: Request) -> dict[str, Any]:
        core = get_core(request)
        return dict(
            module=module, channels=core.text_channels(), roles=core.roles(),
            styles=STYLES, modes=MODES, button_styles=BUTTON_STYLES,
            max_options=MAX_OPTIONS, max_reactions=MAX_REACTIONS,
        )

    async def _render_form(request: Request, menu: dict[str, Any], options: list[dict[str, Any]],
                           errors: list[str] | None = None, status: int = 200):
        core = get_core(request)
        response = render(
            request, "rolemenus/form.html",
            enabled=await module.is_enabled(), menu=menu, options=options, errors=errors or [],
            link=message_link(core.settings.guild_id, menu), **_form_context(request),
        )
        response.status_code = status
        return response

    @router.get("")
    async def index(request: Request):
        core = get_core(request)
        channels = {c["id"]: c["name"] for c in core.text_channels()}
        menus = await module.repo.list_menus()
        for m in menus:
            m["link"] = message_link(core.settings.guild_id, m)
            m["channel_name"] = channels.get(m["channel_id"], "")
        return render(
            request, "rolemenus/index.html",
            module=module, enabled=await module.is_enabled(), menus=menus, styles=STYLES, modes=MODES,
        )

    @router.get("/new")
    async def new(request: Request):
        menu = {
            "id": None, "name": "", "channel_id": "", "message_id": "", "title": _("🎭 Choisis tes rôles"),
            "description": _("Clique sur les boutons ci-dessous pour ajouter ou retirer un rôle."),
            "color": DEFAULT_COLOR, "style": "buttons", "mode": "normal", "max_roles": 0,
            "required_role_id": "", "enabled": 1,
        }
        return await _render_form(request, menu, [])

    @router.post("/new")
    async def create(request: Request):
        menu, options = menu_from_form(await request.form())
        errors = validate_menu(menu, options)
        if errors:
            menu.update(id=None, message_id="")
            return await _render_form(request, menu, options, errors, status=400)
        menu_id = await module.repo.create_menu(menu)
        await module.repo.save_options(menu_id, options)
        await get_core(request).db.audit("rolemenus_create", menu["name"])
        flash(request, _("Menu « %(name)s » créé. Publie-le pour l'afficher sur Discord.", name=menu["name"]))
        return redirect(f"{base}/{menu_id}")

    @router.get("/{menu_id:int}")
    async def edit(request: Request, menu_id: int):
        menu = await module.repo.get_menu(menu_id)
        if menu is None:
            flash(request, _("Menu introuvable."), "error")
            return redirect(base)
        return await _render_form(request, menu, await module.repo.options(menu_id))

    @router.post("/{menu_id:int}")
    async def save(request: Request, menu_id: int):
        from discordiabot.modules.rolemenus.module import PublishError

        old = await module.repo.get_menu(menu_id)
        if old is None:
            flash(request, _("Menu introuvable."), "error")
            return redirect(base)
        form = await request.form()
        menu, options = menu_from_form(form)
        errors = validate_menu(menu, options)
        if errors:
            menu.update(id=menu_id, message_id=old["message_id"])
            return await _render_form(request, menu, options, errors, status=400)
        await module.repo.update_menu(menu_id, menu)
        await module.repo.save_options(menu_id, options)
        flash(request, _("Menu « %(name)s » enregistré.", name=menu["name"]))
        if old["message_id"] and old["channel_id"] != menu["channel_id"]:
            flash(request, _("Salon modifié : un nouveau message sera publié dans le nouveau salon ; "
                           "pense à supprimer l'ancien."), "info")
        if form.get("action") == "publish":
            try:
                flash(request, await module.publish(menu_id))
            except PublishError as exc:
                flash(request, str(exc), "error")
        elif old["message_id"]:
            flash(request, _("Le message déjà publié n'est pas modifié tant que tu ne cliques pas sur « Mettre à jour »."),
                  "info")
        return redirect(f"{base}/{menu_id}")

    @router.post("/{menu_id:int}/publish")
    async def publish(request: Request, menu_id: int):
        from discordiabot.modules.rolemenus.module import PublishError

        try:
            flash(request, await module.publish(menu_id))
        except PublishError as exc:
            flash(request, str(exc), "error")
        return redirect(request.headers.get("referer") or base)

    @router.post("/{menu_id:int}/delete")
    async def delete(request: Request, menu_id: int):
        form = await request.form()
        menu = await module.repo.get_menu(menu_id)
        warnings = await module.delete(menu_id, delete_message=form_bool(form, "delete_message"))
        if menu is not None:
            flash(request, _("Menu « %(name)s » supprimé.", name=menu["name"]))
        for w in warnings:
            flash(request, w, "error" if menu is None else "info")
        return redirect(base)

    @router.post("/{menu_id:int}/duplicate")
    async def duplicate(request: Request, menu_id: int):
        new_id = await module.repo.duplicate_menu(menu_id)
        if new_id is None:
            flash(request, _("Menu introuvable."), "error")
            return redirect(base)
        flash(request, _("Menu dupliqué (non publié)."))
        return redirect(f"{base}/{new_id}")

    return router
