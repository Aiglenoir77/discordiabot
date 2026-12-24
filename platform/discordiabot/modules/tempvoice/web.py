"""Pages web du module Vocaux temporaires."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

import discord
from fastapi import APIRouter, Request

from discordiabot.i18n import _
from discordiabot.web.deps import flash, form_bool, redirect, render

from . import logic
from .module import TempVoiceError, humans

if TYPE_CHECKING:
    from .module import TempVoiceModule

BASE = "/modules/tempvoice"


def build_router(module: "TempVoiceModule") -> APIRouter:
    router = APIRouter()
    core = module.core

    def categories() -> list[dict[str, Any]]:
        guild = core.guild()
        if guild is None:
            return []
        return [{"id": str(c.id), "name": c.name} for c in sorted(guild.categories, key=lambda c: c.position)]

    def voice_channels() -> list[dict[str, Any]]:
        return [c for c in core.all_channels() if c["type"] == "voice"]

    def member_name(guild: Any, uid: Any) -> str:
        m = guild.get_member(int(uid)) if guild is not None and str(uid).isdigit() else None
        return m.display_name if m is not None else str(uid)

    @router.get("")
    async def index(request: Request):
        connected = core.connected
        guild = core.guild()
        cats = {c["id"]: c["name"] for c in categories()}
        hubs = await module.repo.list_hubs()
        for h in hubs:
            ch = module._get_channel(h["hub_channel_id"]) if connected else None
            h["exists"] = (ch is not None) if connected else None
            h["channel_name"] = getattr(ch, "name", "")
            h["category_name"] = cats.get(h["category_id"] or "", "") if h["category_id"] else ""
        temps = await module.repo.list_channels()
        for t in temps:
            ch = module._get_channel(t["channel_id"]) if connected else None
            t["exists"] = (ch is not None) if connected else None
            t["name"] = getattr(ch, "name", "")
            t["owner_name"] = member_name(guild, t["owner_id"])
            t["members"] = [m.display_name for m in humans(ch)] if ch is not None else []
        return render(
            request, "tempvoice/index.html",
            module=module, enabled=await module.is_enabled(), cfg=await module.get_config(),
            hubs=hubs, temps=temps, categories=categories(), voice_channels=voice_channels(),
            connected=connected, default_hub_name=logic.DEFAULT_HUB_NAME,
            default_template=logic.DEFAULT_TEMPLATE,
        )

    @router.post("/settings")
    async def save_settings(request: Request):
        form = await request.form()
        await module.update_config(
            delete_delay=logic.parse_int(form.get("delete_delay"), 0, 0, 3600),
            auto_transfer=form_bool(form, "auto_transfer"),
            create_cooldown=logic.parse_int(form.get("create_cooldown"), 30, 0, 3600),
            max_owned=logic.parse_int(form.get("max_owned"), 1, 0, 10),
            max_channels=logic.parse_int(form.get("max_channels"), 15, 0, 200),
            send_panel=form_bool(form, "send_panel"),
        )
        await core.db.audit("tempvoice_settings", "réglages généraux")
        flash(request, _("Réglages enregistrés."))
        return redirect(BASE + "#reglages")

    @router.post("/hubs/create")
    async def create_hub(request: Request):
        form = await request.form()
        try:
            hub_id = await module.create_hub(form.get("category_id"), str(form.get("name") or ""))
        except TempVoiceError as e:
            flash(request, str(e), "error")
            return redirect(BASE)
        except discord.DiscordException:
            flash(request, _("Discord a refusé la création du salon."), "error")
            return redirect(BASE)
        await core.db.audit("tempvoice_hub_create", f"hub n° {hub_id}")
        flash(request, _("Hub créé : rejoignez-le pour créer un vocal temporaire."))
        return redirect(BASE)

    @router.post("/hubs/link")
    async def link_hub(request: Request):
        form = await request.form()
        try:
            hub_id = await module.link_hub(form.get("channel_id"))
        except TempVoiceError as e:
            flash(request, str(e), "error")
            return redirect(BASE)
        await core.db.audit("tempvoice_hub_link", f"hub n° {hub_id}")
        flash(request, _("Salon associé comme hub."))
        return redirect(BASE)

    @router.post("/hubs/{hub_id}")
    async def edit_hub(request: Request, hub_id: int):
        if not await module.repo.get_hub(hub_id):
            flash(request, _("Hub introuvable."), "error")
            return redirect(BASE)
        form = await request.form()
        cat = str(form.get("category_id") or "").strip()
        template = logic.clean_text(form.get("name_template"), 200) or logic.DEFAULT_TEMPLATE
        await module.repo.update_hub(
            hub_id, category_id=cat if cat.isdigit() else None, name_template=template,
            user_limit=logic.clamp_user_limit(form.get("user_limit")),
            bitrate=logic.clamp_bitrate_kbps(form.get("bitrate")),
        )
        await core.db.audit("tempvoice_hub_edit", f"hub n° {hub_id}")
        flash(request, _("Hub enregistré."))
        return redirect(BASE)

    @router.post("/hubs/{hub_id}/delete")
    async def delete_hub(request: Request, hub_id: int):
        form = await request.form()
        delete_channel = form_bool(form, "delete_channel")
        try:
            await module.delete_hub(hub_id, delete_channel=delete_channel)
        except TempVoiceError as e:
            flash(request, str(e), "error")
            return redirect(BASE)
        await core.db.audit("tempvoice_hub_delete", f"hub n° {hub_id}{' + salon' if delete_channel else ''}")
        flash(request, _("Hub supprimé (salon Discord supprimé).") if delete_channel else _("Hub supprimé."))
        return redirect(BASE)

    @router.post("/channels/{channel_id}/close")
    async def close_channel(request: Request, channel_id: int):
        try:
            await module.close_channel(channel_id)
        except TempVoiceError as e:
            flash(request, str(e), "error")
            return redirect(BASE)
        except discord.DiscordException:
            flash(request, _("Discord a refusé la suppression du salon."), "error")
            return redirect(BASE)
        await core.db.audit("tempvoice_close", str(channel_id))
        flash(request, _("Salon temporaire fermé."))
        return redirect(BASE + "#salons")

    return router
