"""Pages web du constructeur d'embeds (monté sous /modules/embeds)."""
from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from discordiabot.i18n import _
from discordiabot.web.deps import flash, form_bool, redirect, render

from . import logic

if TYPE_CHECKING:
    from . import EmbedsModule

BASE = "/modules/embeds"

def _example() -> dict[str, Any]:
    """Message d'exemple d'un nouveau modèle (dans la langue du visiteur)."""
    return {
        "content": "",
        "embeds": [{
            "title": _("Bienvenue sur le serveur !"),
            "description": _("Présentez-vous dans le salon dédié et lisez le **règlement**.\nBonne visite 👋"),
            "color": logic.DEFAULT_COLOR,
            "footer": {"text": "DiscordiaBot"},
            "timestamp": "now",
        }],
    }


def _mentions_from_form(form: Any):
    return logic.allowed_mentions(
        everyone=form_bool(form, "allow_everyone"), roles=form_bool(form, "allow_roles"),
        users=form_bool(form, "allow_users"),
    )


def build_router(module: "EmbedsModule") -> APIRouter:
    from . import PublishError

    router = APIRouter()
    repo = lambda: module.repo  # noqa: E731

    def channel_name(channels: list[dict], cid: Any) -> str:
        for c in channels:
            if c["id"] == str(cid):
                return "#" + c["name"]
        return f"#{cid}"

    def decorate_posts(posts: list[dict], channels: list[dict]) -> list[dict]:
        gid = module.core.settings.guild_id
        return [
            {**p, "channel_text": channel_name(channels, p["channel_id"]),
             "link": logic.message_link(gid, p["channel_id"], p["message_id"])}
            for p in posts
        ]

    async def render_editor(request: Request, tpl: dict[str, Any], errors: list[str] | None = None,
                            status: int = 200, form: Any = None):
        core = module.core
        channels = core.text_channels()
        posts = decorate_posts(await repo().posts(tpl["id"]), channels) if tpl.get("id") else []
        resp = render(
            request, "embeds/editor.html",
            module=module, enabled=await module.is_enabled(), tpl=tpl, errors=errors or [],
            channels=channels, posts=posts, connected=core.connected,
            form={k: form.get(k) for k in form.keys()} if form is not None else {},
            limits={
                "content": logic.MAX_CONTENT, "embeds": logic.MAX_EMBEDS, "title": logic.MAX_TITLE,
                "description": logic.MAX_DESCRIPTION, "fields": logic.MAX_FIELDS, "field_name": logic.MAX_FIELD_NAME,
                "field_value": logic.MAX_FIELD_VALUE, "footer": logic.MAX_FOOTER, "author": logic.MAX_AUTHOR,
                "total": logic.MAX_TOTAL, "buttons": logic.MAX_BUTTONS, "label": logic.MAX_BUTTON_LABEL,
            },
        )
        resp.status_code = status
        return resp

    @router.get("")
    async def index(request: Request):
        channels = module.core.text_channels()
        templates = [
            {**t, "summary": logic.summary(t["payload"]), "embed_count": len(t["payload"].get("embeds") or [])}
            for t in await repo().list_templates()
        ]
        return render(
            request, "embeds/index.html",
            module=module, enabled=await module.is_enabled(), templates=templates,
            posts=decorate_posts(await repo().posts(limit=30), channels), connected=module.core.connected,
        )

    @router.get("/new")
    async def new(request: Request):
        return await render_editor(request, {"id": None, "name": "", "payload": _example()})

    @router.get("/{template_id}/edit")
    async def edit(request: Request, template_id: int):
        tpl = await repo().get_template(template_id)
        if not tpl:
            flash(request, _("Modèle introuvable."), "error")
            return redirect(BASE)
        return await render_editor(request, tpl)

    @router.post("/api/validate")
    async def api_validate(request: Request):
        """Import JSON : corps brut → {ok, payload, errors, total}."""
        text = (await request.body()).decode("utf-8", errors="replace")
        payload, errors = logic.parse_json_text(text)
        return JSONResponse({
            "ok": not errors, "payload": payload, "errors": errors,
            "total": logic.total_length(payload) if payload else 0,
        })

    @router.post("/save")
    async def save(request: Request):
        form = await request.form()
        raw_id = str(form.get("id") or "").strip()
        name = str(form.get("name") or "").strip()
        action = str(form.get("action") or "save")
        errors: list[str] = []
        try:
            payload = json.loads(str(form.get("payload") or "{}"))
        except json.JSONDecodeError:
            payload, errors = {}, [_("Le contenu de l'éditeur est illisible (JSON invalide).")]
        if raw_id and not raw_id.isdigit():
            errors.append(_("Identifiant de modèle invalide."))
        errors += logic.validate_name(name)
        errors += logic.validate_payload(payload)
        tpl_id = int(raw_id) if raw_id.isdigit() else None
        if errors:
            return await render_editor(request, {"id": tpl_id, "name": name, "payload": payload}, errors, 422, form)

        payload = logic.normalize_payload(payload)
        if tpl_id is not None:
            if not await repo().get_template(tpl_id):
                flash(request, _("Modèle introuvable."), "error")
                return redirect(BASE)
            await repo().update_template(tpl_id, name, payload)
            await module.core.db.audit("embeds_template_update", f"{tpl_id} {name}")
        else:
            tpl_id = await repo().create_template(name, payload)
            await module.core.db.audit("embeds_template_create", f"{tpl_id} {name}")
        tpl = {"id": tpl_id, "name": name, "payload": payload}
        flash(request, _("Modèle « %(name)s » enregistré.", name=name))

        mentions = _mentions_from_form(form)
        try:
            if action == "publish":
                channel_id = str(form.get("channel_id") or "").strip()
                if not channel_id.isdigit():
                    raise PublishError(_("Choisissez le salon de publication."))
                flash(request, await module.publish(tpl, channel_id, mentions))
            elif action.startswith("update:"):
                post = await repo().get_post(int(action.split(":", 1)[1])) if action[7:].isdigit() else None
                if not post:
                    raise PublishError(_("Publication introuvable."))
                flash(request, await module.update_message(tpl, post["channel_id"], post["message_id"], mentions))
            elif action == "link":
                parsed = logic.parse_message_link(str(form.get("message_link") or ""))
                if not parsed:
                    raise PublishError(_("Lien de message invalide : copiez-le via « Copier le lien du message » dans Discord."))
                guild_id, channel_id, message_id = parsed
                if guild_id != module.core.settings.guild_id:
                    raise PublishError(_("Ce message n'appartient pas au serveur géré par le bot."))
                flash(request, await module.update_message(tpl, channel_id, message_id, mentions))
        except PublishError as exc:
            flash(request, str(exc), "error")
        return redirect(f"{BASE}/{tpl_id}/edit")

    @router.post("/import-message")
    async def import_message(request: Request):
        """Crée un modèle à partir d'un message existant du bot (lien Discord), lié à ce message."""
        form = await request.form()
        parsed = logic.parse_message_link(str(form.get("message_link") or ""))
        if not parsed:
            flash(request, _("Lien de message invalide : copiez-le via « Copier le lien du message » dans Discord."), "error")
            return redirect(BASE)
        guild_id, channel_id, message_id = parsed
        if guild_id != module.core.settings.guild_id:
            flash(request, _("Ce message n'appartient pas au serveur géré par le bot."), "error")
            return redirect(BASE)
        try:
            payload = await module.import_message(channel_id, message_id)
        except PublishError as exc:
            flash(request, str(exc), "error")
            return redirect(BASE)
        if logic.validate_payload(payload):
            payload = {"content": payload.get("content", ""), "embeds": payload.get("embeds", [])}
        name = _("Message importé %(id)s", id=message_id)[:logic.MAX_NAME]
        tpl_id = await repo().create_template(name, payload)
        post = await repo().find_post(channel_id, message_id)
        if post:
            await repo().touch_post(post["id"], tpl_id)
        else:
            await repo().add_post(tpl_id, channel_id, message_id)
        await module.core.db.audit("embeds_import_message", f"{channel_id}/{message_id} -> {tpl_id}")
        flash(request, _("Message importé : modifiez-le puis cliquez sur « Mettre à jour » pour l'appliquer."))
        return redirect(f"{BASE}/{tpl_id}/edit")

    @router.post("/{template_id}/duplicate")
    async def duplicate(request: Request, template_id: int):
        tpl = await repo().get_template(template_id)
        if not tpl:
            flash(request, _("Modèle introuvable."), "error")
            return redirect(BASE)
        name = _("%(name)s (copie)", name=tpl["name"])[:logic.MAX_NAME]
        new_id = await repo().create_template(name, tpl["payload"])
        await module.core.db.audit("embeds_template_duplicate", f"{template_id} -> {new_id}")
        flash(request, _("Copie « %(name)s » créée.", name=name))
        return redirect(f"{BASE}/{new_id}/edit")

    @router.post("/{template_id}/delete")
    async def delete(request: Request, template_id: int):
        tpl = await repo().get_template(template_id)
        if not tpl:
            flash(request, _("Modèle introuvable."), "error")
            return redirect(BASE)
        await repo().delete_template(template_id)
        await module.core.db.audit("embeds_template_delete", f"{template_id} {tpl['name']}")
        flash(request, _("Modèle « %(name)s » supprimé (les messages publiés restent sur Discord).", name=tpl["name"]))
        return redirect(BASE)

    @router.post("/posts/{post_id}/forget")
    async def forget_post(request: Request, post_id: int):
        post = await repo().get_post(post_id)
        if not post:
            flash(request, _("Publication introuvable."), "error")
            return redirect(BASE)
        await repo().delete_post(post_id)
        flash(request, _("Publication retirée de l'historique (le message reste sur Discord)."))
        form = await request.form()
        if form.get("back") == "editor" and post["template_id"]:
            return redirect(f"{BASE}/{post['template_id']}/edit")
        return redirect(BASE + "#publications")

    return router
