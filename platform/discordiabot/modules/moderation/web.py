"""Pages web du module Modération."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request

from discordiabot.i18n import _, format_datetime
from discordiabot.web.deps import flash, form_bool, redirect, render

from . import logic
from .repo import TS_FORMAT

if TYPE_CHECKING:
    from .module import ModerationModule

PER_PAGE = 25
BASE = "/modules/moderation"


def _local_ts(ts: str, tz: str) -> str:
    try:
        dt = datetime.strptime(ts, TS_FORMAT).replace(tzinfo=timezone.utc)
        return format_datetime(dt, ZoneInfo(tz))
    except (ValueError, KeyError):
        return ts


def build_router(module: "ModerationModule") -> APIRouter:
    router = APIRouter()
    core = module.core

    @router.get("")
    async def index(request: Request, user: str = "", action: str = "", page: int = 1):
        repo = module.repo
        action = action if action in logic.ACTION_LABELS else ""
        total = await repo.count(user=user or None, action=action or None)
        pages = max(1, -(-total // PER_PAGE))
        page = min(max(1, page), pages)
        rows = await repo.list(user=user or None, action=action or None, limit=PER_PAGE,
                               offset=(page - 1) * PER_PAGE)
        tz = core.settings.timezone
        for r in rows:
            r["ts_local"] = _local_ts(r["ts"], tz)
            r["action_label"] = logic.ACTION_LABELS.get(r["action"], r["action"])
            r["source_label"] = logic.SOURCE_LABELS.get(r["source"], r["source"])
            r["duration_label"] = logic.format_duration(r["duration_seconds"]) if r["duration_seconds"] else ""

        def page_url(n: int) -> str:
            q = {k: v for k, v in (("user", user), ("action", action)) if v}
            q["page"] = n
            return f"{BASE}?{urlencode(q)}"

        cfg = await module.get_config()
        stats = await repo.stats(days=30)
        steps = logic.safe_steps(cfg.get("escalation"))
        warned, warned_total = await repo.warned_members(core.settings.guild_id)
        for w in warned:
            w["ts_local"] = _local_ts(w["ts"], tz)
            step = logic.upcoming_step(w["n"], steps)
            w["next"] = step and {"warns": step["warns"], "label": logic.ACTION_LABELS[step["action"]],
                                  "duration": logic.format_duration(step["duration_seconds"]) if step["duration_seconds"] else ""}
        return render(
            request, "moderation/index.html",
            module=module, enabled=await module.is_enabled(), cfg=cfg,
            steps=steps, warned=warned, warned_total=warned_total,
            escalation_actions=logic.ESCALATION_ACTIONS, action_labels=logic.ACTION_LABELS,
            roles=core.roles(), rows=rows, total=total, page=page, pages=pages, page_url=page_url,
            filters={"user": user, "action": action},
            stats=[(logic.ACTION_LABELS.get(a, a), n) for a, n in stats.items()],
            stats_total=sum(stats.values()),
        )

    @router.post("/settings")
    async def save_settings(request: Request):
        form = await request.form()
        raw_steps = []
        for w, a, d in zip(form.getlist("step_warns"), form.getlist("step_action"), form.getlist("step_duration")):
            if not str(w).strip():
                continue  # ligne vide ou palier supprimé
            raw_steps.append({"warns": str(w).strip(), "action": a, "duration": str(d).strip()})
        try:
            steps = logic.normalize_steps(raw_steps)
        except ValueError as e:
            flash(request, _("Paliers non enregistrés : %(error)s", error=e), "error")
            return redirect(BASE)
        template = str(form.get("dm_template") or "").strip() or str(logic.DEFAULT_DM_TEMPLATE)
        await module.update_config(
            dm_enabled=form_bool(form, "dm_enabled"),
            dm_template=template[:1500],
            escalation=[{"warns": s["warns"], "action": s["action"], "duration": s["duration"]} for s in steps],
            exempt_roles=logic.parse_id_list(form.getlist("exempt_roles")),
        )
        await core.db.audit("moderation_settings", f"{len(steps)} palier(s)")
        flash(request, _("Réglages de modération enregistrés."))
        return redirect(BASE)

    @router.post("/{infraction_id}/revoke")
    async def revoke(request: Request, infraction_id: int):
        row = await module.repo.get(infraction_id)
        if not row:
            flash(request, _("Entrée introuvable."), "error")
        elif row["action"] not in ("warn", "note"):
            flash(request, _("Seuls les avertissements et les notes peuvent être révoqués."), "error")
        elif not await module.repo.revoke(infraction_id):
            flash(request, _("Cette entrée est déjà révoquée."), "info")
        else:
            await core.db.audit("moderation_revoke", f"n° {infraction_id} ({row['user_name']})")
            flash(request, _("%(action)s n° %(id)s révoqué.", action=logic.ACTION_LABELS[row["action"]], id=infraction_id))
        return redirect(request.headers.get("referer") or BASE)

    @router.post("/add")
    async def add(request: Request):
        form = await request.form()
        uid = str(form.get("user_id") or "").strip().strip("<@!>")
        kind = str(form.get("kind") or "warn")
        reason = str(form.get("reason") or "").strip()[:400]
        if not uid.isdigit():
            flash(request, _("Identifiant du membre invalide (nombre attendu)."), "error")
            return redirect(BASE)
        if kind not in ("warn", "note"):
            flash(request, _("Type d'entrée invalide."), "error")
            return redirect(BASE)
        if not reason:
            flash(request, _("Indiquez une raison."), "error")
            return redirect(BASE)
        name = str(form.get("user_name") or "").strip()
        guild = core.guild()
        member = None
        if guild is not None:
            member = guild.get_member(int(uid))
            if member is not None and not name:
                name = str(member)
        with module.server_locale():
            dashboard = _("Tableau de bord")
        iid = await module.repo.add(
            guild_id=core.settings.guild_id, user_id=uid, user_name=name or uid,
            moderator_id="", moderator_name=dashboard, action=kind, reason=reason, source="web",
        )
        await core.db.audit("moderation_add", f"{kind} n° {iid} -> {uid}")
        msg = _("%(action)s n° %(id)s enregistré.", action=logic.ACTION_LABELS[kind], id=iid)
        if kind == "warn" and member is not None and form_bool(form, "send_dm"):
            sent = await module.send_dm(member, server=guild.name, action="warn", reason=reason, force=True)
            msg += " " + (_("MP envoyé.") if sent else _("MP impossible (messages privés fermés ?)."))
        if kind == "warn" and core.connected:
            from .embeds import log_embed

            with module.server_locale():
                embed = log_embed(action="warn", target=f"<@{uid}> ({name or uid})",
                                  moderator=dashboard, reason=reason, infraction_id=iid, source="web")
            await core.emit_log(embed, "moderation")
        flash(request, msg)
        return redirect(f"{BASE}#historique")

    return router
