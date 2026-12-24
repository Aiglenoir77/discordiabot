"""Pages web du module polls (monté sous /modules/polls)."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Request

from discordiabot.modules.giveaways.logic import parse_end
from discordiabot.i18n import _
from discordiabot.web.deps import flash, form_bool, redirect, render

from . import logic
from .module import PollError

if TYPE_CHECKING:
    from .module import PollsModule

BASE = "/modules/polls"


def build_router(module: "PollsModule") -> APIRouter:
    router = APIRouter()

    def member_name(user_id: Any) -> str:
        guild = module.core.guild()
        member = guild.get_member(int(user_id)) if guild and str(user_id).isdigit() else None
        return member.display_name if member else _("Utilisateur %(id)s", id=user_id)

    def channel_name(channels: list[dict], cid: str) -> str:
        for c in channels:
            if c["id"] == str(cid):
                return "#" + c["name"]
        return f"#{cid}"

    async def render_index(request: Request, values: dict[str, Any] | None = None,
                           errors: list[str] | None = None, status: int = 200):
        core = module.core
        channels = core.text_channels()
        cfg = await module.get_config()
        polls = [{**p, "status_text": logic.STATUS_LABELS.get(p["status"], p["status"]),
                  "channel_text": channel_name(channels, p["channel_id"]),
                  "n_options": len(logic.load_options(p["options"]))} for p in await module.repo.list()]
        v = values or {"channel_id": cfg.get("default_channel_id") or "", "question": "", "options_text": "",
                       "duration": "", "multiple": False, "anonymous": True, "live_results": True,
                       "required_role_id": ""}
        resp = render(request, "polls/index.html", module=module, enabled=await module.is_enabled(), polls=polls,
                      channels=channels, roles=core.roles(), v=v, errors=errors or [], config=cfg)
        resp.status_code = status
        return resp

    @router.get("")
    async def index(request: Request):
        return await render_index(request)

    @router.post("/create")
    async def create(request: Request):
        form = await request.form()
        values = {
            "channel_id": str(form.get("channel_id") or "").strip(),
            "question": str(form.get("question") or "").strip(),
            "options_text": str(form.get("options_text") or ""),
            "duration": str(form.get("duration") or "").strip(),
            "ends_at": str(form.get("ends_at") or "").strip(),
            "multiple": form_bool(form, "multiple"), "anonymous": form_bool(form, "anonymous"),
            "live_results": form_bool(form, "live_results"),
            "required_role_id": str(form.get("required_role_id") or "").strip(),
        }
        options = logic.parse_options_text(values["options_text"])
        errors = logic.validate_poll(values["question"], options)
        if not values["channel_id"].isdigit():
            errors.append(_("Choisis un salon."))
        if values["required_role_id"] and not values["required_role_id"].isdigit():
            errors.append(_("Rôle requis invalide."))
        ends = None
        if values["duration"] or values["ends_at"]:
            try:
                ends = parse_end(values["duration"], values["ends_at"], module.now(),
                                 module.core.settings.timezone, logic.MAX_DURATION_SECONDS)
            except logic.DurationError as exc:
                errors.append(str(exc))
        if errors:
            return await render_index(request, values, errors, status=422)
        try:
            poll = await module.create(
                channel_id=values["channel_id"], question=values["question"], options=options,
                multiple=values["multiple"], anonymous=values["anonymous"], live_results=values["live_results"],
                ends_at=ends, required_role_id=values["required_role_id"])
        except PollError as exc:
            return await render_index(request, values, [str(exc)], status=422)
        await module.core.db.audit("polls_create", f"{poll['id']} {poll['question']}")
        flash(request, _("Sondage « %(question)s » publié.", question=poll["question"]))
        return redirect(BASE)

    @router.get("/{pid}")
    async def detail(request: Request, pid: int):
        poll = await module.repo.get(pid)
        if not poll:
            flash(request, _("Sondage introuvable."), "error")
            return redirect(BASE)
        options = logic.load_options(poll["options"])
        votes = await module.repo.votes(pid)
        counts, voters = logic.tally(votes, len(options))
        pcts = logic.percentages(counts)
        top = max(counts) if counts and sum(counts) else None
        rows = []
        for i, opt in enumerate(options):
            names = [member_name(v["user_id"]) for v in votes if v["option_index"] == i] \
                if not poll["anonymous"] else []
            rows.append({"text": logic.option_text(opt, i), "count": counts[i], "pct": pcts[i],
                         "pct_text": logic.format_pct(pcts[i]), "bar": logic.progress_bar(pcts[i] / 100),
                         "top": top is not None and counts[i] == top, "voters": names})
        return render(request, "polls/detail.html", module=module, enabled=await module.is_enabled(),
                      p={**poll, "status_text": logic.STATUS_LABELS.get(poll["status"], poll["status"]),
                         "channel_text": channel_name(module.core.text_channels(), poll["channel_id"])},
                      rows=rows, voters=voters, total_votes=sum(counts))

    @router.post("/{pid}/end")
    async def end(request: Request, pid: int):
        ok, text = await module.end(pid)
        if ok:
            await module.core.db.audit("polls_end", str(pid))
        flash(request, text, "ok" if ok else "error")
        return redirect(f"{BASE}/{pid}")

    @router.post("/{pid}/delete")
    async def delete(request: Request, pid: int):
        ok, text = await module.delete(pid)
        if ok:
            await module.core.db.audit("polls_delete", str(pid))
        flash(request, text, "ok" if ok else "error")
        return redirect(BASE)

    @router.post("/config")
    async def save_config(request: Request):
        form = await request.form()
        cid = str(form.get("default_channel_id") or "").strip()
        if cid and not cid.isdigit():
            flash(request, _("Salon invalide."), "error")
            return redirect(BASE + "#reglages")
        await module.update_config(allow_everyone=form_bool(form, "allow_everyone"), default_channel_id=cid)
        flash(request, _("Réglages enregistrés."))
        return redirect(BASE + "#reglages")

    return router
