"""Pages web du module scheduler (monté sous /modules/scheduler)."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Request

from discordiabot.i18n import _
from discordiabot.web.deps import flash, redirect, render

from . import logic, status_label

if TYPE_CHECKING:
    from . import SchedulerModule

BASE = "/modules/scheduler"


def _status_kind(status: str | None) -> str:
    s = status or ""
    if s.startswith("envoyé"):  # i18n: ok
        return "ok"
    if s.startswith("manqué"):  # i18n: ok
        return "info"
    if s.startswith("erreur"):  # i18n: ok
        return "error"
    return ""


def _form_values(msg: dict[str, Any]) -> dict[str, Any]:
    """Ligne de la table (ou données validées) → valeurs du formulaire."""
    v = dict(msg)
    mention = (v.get("mention") or "").strip()
    v["mention_kind"] = mention if mention in ("everyone", "here") else ("role" if mention else "")
    v["mention_role"] = mention if mention.isdigit() else ""
    v["weekdays_list"] = logic.parse_weekdays(v.get("weekdays"))
    return v


def build_router(module: "SchedulerModule") -> APIRouter:
    router = APIRouter()
    repo = lambda: module.repo  # noqa: E731

    def channel_name(channels: list[dict], cid: str) -> str:
        for c in channels:
            if c["id"] == str(cid):
                return "#" + c["name"]
        return f"#{cid}"

    async def render_form(request: Request, values: dict[str, Any], errors: list[str] | None = None, status=200):
        core = module.core
        resp = render(
            request, "scheduler/form.html",
            module=module, enabled=await module.is_enabled(), v=_form_values(values), errors=errors or [],
            channels=core.text_channels(), roles=core.roles(),
            schedule_types=logic.SCHEDULE_TYPES, weekdays=logic.WEEKDAYS, min_interval=logic.MIN_INTERVAL,
        )
        resp.status_code = status
        return resp

    @router.get("")
    async def index(request: Request):
        core = module.core
        tz = module.tz
        channels = core.text_channels()
        rows = []
        for m in await repo().list():
            rows.append({
                **m,
                "schedule_text": logic.describe_schedule(m),
                "next_text": logic.format_local(m["next_run_utc"], tz, "—") if m["enabled"] else "—",
                "last_text": logic.format_local(m["last_run_utc"], tz, _("jamais")),
                "last_status_text": status_label(m["last_status"]),
                "status_kind": _status_kind(m["last_status"]),
                "channel_text": channel_name(channels, m["channel_id"]),
            })
        runs = [
            {**r, "ts_text": logic.format_local(r["ts"], tz), "status_kind": _status_kind(r["status"]),
             "status_text": status_label(r["status"])}
            for r in await repo().runs(50)
        ]
        return render(
            request, "scheduler/index.html",
            module=module, enabled=await module.is_enabled(), messages=rows, runs=runs,
            config=await module.get_config(), channels=channels,
        )

    @router.get("/new")
    async def new(request: Request):
        cfg = await module.get_config()
        values = {
            "id": None, "title": "", "channel_id": cfg.get("default_channel_id") or "", "content": "",
            "embed_enabled": 0, "embed_title": "", "embed_description": "", "embed_color": logic.DEFAULT_COLOR,
            "embed_image_url": "", "embed_footer": "", "mention": "", "schedule_type": "once", "run_at": "",
            "time_of_day": "09:00", "weekdays": "", "day_of_month": 1, "interval_minutes": 60, "enabled": 1,
        }
        return await render_form(request, values)

    @router.get("/{message_id}/edit")
    async def edit(request: Request, message_id: int):
        msg = await repo().get(message_id)
        if not msg:
            flash(request, _("Message introuvable."), "error")
            return redirect(BASE)
        return await render_form(request, msg)

    @router.post("/save")
    async def save(request: Request):
        form = await request.form()
        message_id = (form.get("id") or "").strip()
        data, errors = logic.validate_message(form, module.tz, module.now())
        if message_id and not message_id.isdigit():
            errors.append(_("Identifiant de message invalide."))
        if errors:
            return await render_form(request, {**data, "id": message_id or None}, errors, status=422)
        nxt = module.next_run_iso(data)
        if message_id:
            if not await repo().get(int(message_id)):
                flash(request, _("Message introuvable."), "error")
                return redirect(BASE)
            await repo().update(int(message_id), data, nxt)
            await module.core.db.audit("scheduler_update", f"{message_id} {data['title']}")
            flash(request, _("« %(title)s » enregistré.", title=data["title"]))
        else:
            new_id = await repo().create(data, nxt)
            await module.core.db.audit("scheduler_create", f"{new_id} {data['title']}")
            flash(request, _("« %(title)s » créé.", title=data["title"]))
        if data["enabled"] and nxt is None:
            flash(request, _("Aucune échéance à venir pour ce message."), "info")
        return redirect(BASE)

    @router.post("/{message_id}/delete")
    async def delete(request: Request, message_id: int):
        msg = await repo().get(message_id)
        if msg:
            await repo().delete(message_id)
            await module.core.db.audit("scheduler_delete", f"{message_id} {msg['title']}")
            flash(request, _("« %(title)s » supprimé.", title=msg["title"]))
        else:
            flash(request, _("Message introuvable."), "error")
        return redirect(BASE)

    @router.post("/{message_id}/duplicate")
    async def duplicate(request: Request, message_id: int):
        msg = await repo().get(message_id)
        if not msg:
            flash(request, _("Message introuvable."), "error")
            return redirect(BASE)
        data = {k: msg[k] for k in msg if k not in ("id",)}
        data["title"] = _("%(title)s (copie)", title=msg["title"])[:100]
        data["enabled"] = 0  # la copie démarre désactivée : à relire avant activation
        new_id = await repo().create(data, None)
        await module.core.db.audit("scheduler_duplicate", f"{message_id} -> {new_id}")
        flash(request, _("Copie créée (désactivée). Relisez-la puis activez-la."))
        return redirect(f"{BASE}/{new_id}/edit")

    @router.post("/{message_id}/toggle")
    async def toggle(request: Request, message_id: int):
        msg = await repo().get(message_id)
        if not msg:
            flash(request, _("Message introuvable."), "error")
            return redirect(BASE)
        enable = not msg["enabled"]
        nxt = module.next_run_iso({**msg, "enabled": 1}) if enable else None
        if enable and nxt is None:
            flash(request, _("Impossible d'activer : aucune échéance à venir (date passée ?). Modifiez le message."), "error")
            return redirect(BASE)
        await repo().set_enabled(message_id, enable, nxt)
        flash(request, (_("« %(title)s » activé.", title=msg["title"]) if enable
                        else _("« %(title)s » désactivé.", title=msg["title"])))
        return redirect(BASE)

    @router.post("/{message_id}/send")
    async def send(request: Request, message_id: int):
        ok, text = await module.send_now(message_id)
        flash(request, text, "ok" if ok else "error")
        return redirect(BASE)

    @router.post("/config")
    async def save_config(request: Request):
        form = await request.form()
        data, errors = logic.validate_config(form)
        if errors:
            for e in errors:
                flash(request, e, "error")
            return redirect(f"{BASE}#reglages")
        await module.update_config(**data)
        flash(request, _("Réglages enregistrés."))
        return redirect(f"{BASE}#reglages")

    return router
