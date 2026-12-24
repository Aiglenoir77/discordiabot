"""Pages web du module giveaways (monté sous /modules/giveaways)."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Request

from discordiabot.i18n import _
from discordiabot.web.deps import flash, form_int, redirect, render

from . import logic
from .module import GiveawayError

if TYPE_CHECKING:
    from .module import GiveawaysModule

BASE = "/modules/giveaways"


def build_router(module: "GiveawaysModule") -> APIRouter:
    router = APIRouter()

    def member_name(user_id: Any) -> str:
        guild = module.core.guild()
        member = guild.get_member(int(user_id)) if guild and str(user_id).isdigit() else None
        return member.display_name if member else _("Utilisateur %(id)s", id=user_id)

    def role_name(roles: list[dict], rid: str) -> str:
        for r in roles:
            if r["id"] == str(rid):
                return "@" + r["name"]
        return f"@{rid}"

    def channel_name(channels: list[dict], cid: str) -> str:
        for c in channels:
            if c["id"] == str(cid):
                return "#" + c["name"]
        return f"#{cid}"

    def decorate(g: dict[str, Any], channels, roles) -> dict[str, Any]:
        winners = logic.load_ids(g.get("winners"))
        return {
            **g,
            "status_text": str(logic.STATUS_LABELS.get(g["status"], g["status"])),
            "channel_text": channel_name(channels, g["channel_id"]),
            "winner_names": [member_name(w) for w in winners],
            "bonus_names": [role_name(roles, r) for r in logic.load_ids(g.get("bonus_role_ids"))],
            "required_name": role_name(roles, g["required_role_id"]) if g.get("required_role_id") else "",
        }

    async def render_index(request: Request, values: dict[str, Any] | None = None,
                           errors: list[str] | None = None, status: int = 200):
        core = module.core
        channels, roles = core.text_channels(), core.roles()
        cfg = await module.get_config()
        rows = [decorate(g, channels, roles) for g in await module.repo.list()]
        v = values or {"channel_id": cfg.get("default_channel_id") or "", "winners_count": 1, "duration": "1d",
                       "min_level": 0, "min_account_age_days": 0, "bonus_role_ids": []}
        resp = render(
            request, "giveaways/index.html", module=module, enabled=await module.is_enabled(),
            running=[g for g in rows if g["status"] == "running"],
            finished=[g for g in rows if g["status"] != "running"],
            channels=channels, roles=roles, v=v, errors=errors or [], config=cfg,
            levels_available=module.levels_available(),
        )
        resp.status_code = status
        return resp

    @router.get("")
    async def index(request: Request):
        return await render_index(request)

    @router.post("/create")
    async def create(request: Request):
        form = await request.form()
        data, errors = logic.validate_form(form)
        values = {**data, "duration": str(form.get("duration") or ""), "ends_at": str(form.get("ends_at") or "")}
        ends = None
        try:
            ends = logic.parse_end(values["duration"], values["ends_at"], module.now(),
                                   module.core.settings.timezone)
        except logic.DurationError as exc:
            errors.append(str(exc))
        if errors:
            return await render_index(request, values, errors, status=422)
        try:
            gw = await module.start(data, ends)
        except GiveawayError as exc:
            return await render_index(request, values, [str(exc)], status=422)
        await module.core.db.audit("giveaways_create", f"{gw['id']} {gw['prize']}")
        flash(request, _("Giveaway « %(prize)s » lancé.", prize=gw["prize"]))
        return redirect(BASE)

    @router.get("/{gid}")
    async def detail(request: Request, gid: int):
        gw = await module.repo.get(gid)
        if not gw:
            flash(request, _("Giveaway introuvable."), "error")
            return redirect(BASE)
        core = module.core
        entries = await module.repo.entries(gid)
        winners = set(logic.load_ids(gw.get("winners")))
        participants = [{**e, "name": member_name(e["user_id"]), "winner": e["user_id"] in winners} for e in entries]
        total_weight = sum(int(e["weight"]) for e in entries) or 1
        for p in participants:
            p["chance"] = round(100 * min(1.0, int(p["weight"]) * int(gw["winners_count"] or 1) / total_weight), 1)
        return render(
            request, "giveaways/detail.html", module=module, enabled=await module.is_enabled(),
            g=decorate(gw, core.text_channels(), core.roles()), participants=participants,
            levels_available=module.levels_available(),
        )

    @router.post("/{gid}/end")
    async def end(request: Request, gid: int):
        ok, text = await module.end(gid)
        if ok:
            await module.core.db.audit("giveaways_end", str(gid))
        flash(request, text, "ok" if ok else "error")
        return redirect(f"{BASE}/{gid}")

    @router.post("/{gid}/reroll")
    async def reroll(request: Request, gid: int):
        form = await request.form()
        count = form_int(form, "count", 1) or 1
        ok, text, new = await module.reroll(gid, count)
        if ok:
            await module.core.db.audit("giveaways_reroll", f"{gid} {','.join(new)}")
            text = _("Nouveau tirage : %(winners)s.", winners=", ".join(member_name(w) for w in new))
        flash(request, text, "ok" if ok else "error")
        return redirect(f"{BASE}/{gid}")

    @router.post("/{gid}/cancel")
    async def cancel(request: Request, gid: int):
        ok, text = await module.cancel(gid)
        if ok:
            await module.core.db.audit("giveaways_cancel", str(gid))
        flash(request, text, "ok" if ok else "error")
        return redirect(BASE)

    @router.post("/{gid}/delete")
    async def delete(request: Request, gid: int):
        gw = await module.repo.get(gid)
        if not gw:
            flash(request, _("Giveaway introuvable."), "error")
        elif gw["status"] == "running":
            flash(request, _("Termine ou annule d'abord ce giveaway avant de le supprimer de l'historique."), "error")
        else:
            await module.repo.delete(gid)
            await module.core.db.audit("giveaways_delete", f"{gid} {gw['prize']}")
            flash(request, _("« %(prize)s » supprimé de l'historique.", prize=gw["prize"]))
        return redirect(BASE + "#historique")

    @router.post("/config")
    async def save_config(request: Request):
        form = await request.form()
        cid = str(form.get("default_channel_id") or "").strip()
        if cid and not cid.isdigit():
            flash(request, _("Salon invalide."), "error")
            return redirect(BASE + "#reglages")
        await module.update_config(default_channel_id=cid)
        flash(request, _("Réglages enregistrés."))
        return redirect(BASE + "#reglages")

    return router
