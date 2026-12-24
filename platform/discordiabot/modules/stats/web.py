"""Pages web du module stats (monté sous /modules/stats)."""
from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi import APIRouter, Request
from fastapi.responses import Response
from markupsafe import Markup

from discordiabot.i18n import _
from discordiabot.web.deps import flash, form_int, redirect, render

from . import logic, svg

if TYPE_CHECKING:
    from . import StatsModule

BASE = "/modules/stats"


def build_router(module: "StatsModule") -> APIRouter:
    router = APIRouter()

    @router.get("")
    async def index(request: Request, period: str | None = None):
        days = logic.parse_period(period)
        data = await module.period_data(days)
        label = str(logic.PERIODS[days])
        top_channels = [{"label": module.channel_label(cid), "value": n} for cid, n in data["top_channels"]]
        top_members = [{**module.member_info(uid), "value": n} for uid, n in data["top_members"]]
        top_voice = [{**module.member_info(uid), "value": n} for uid, n in data["top_voice"]]
        # Largeurs = place réelle des cartes (pleine largeur ≈ 840, demi-largeur ≈ 480) : texte lisible à l'échelle 1
        charts = {
            "members": svg.svg_line_chart(data["members"], _("Membres (%(period)s)", period=label), unit=_("membres"), width=840, height=260),
            "messages": svg.svg_bar_chart(data["messages"], _("Messages par jour (%(period)s)", period=label), unit=_("messages"),
                                          width=480, height=240),
            "voice": svg.svg_bar_chart(data["voice"], _("Minutes de vocal par jour (%(period)s)", period=label), unit=_("min"),
                                       color=svg.GREEN, width=480, height=240),
            "heatmap": svg.svg_heatmap(data["heatmap"], _("Messages par jour de la semaine et par heure (%(period)s)", period=label),
                                       unit=_("messages"),
                                       width=840, height=250),
            "top_channels": svg.svg_hbar_chart(top_channels, _("Top 10 des salons"), unit=_("messages"), width=840),
            "top_members": svg.svg_hbar_chart(top_members, _("Top 10 des membres"), unit=_("messages"), width=480),
            "top_voice": svg.svg_hbar_chart(top_voice, _("Top 10 en vocal"), unit=_("min"), color=svg.GREEN, width=480),
        }
        counters = []
        for c in await module.repo.counters():
            ch = module.core.channel(c["channel_id"]) if module.core.bot else None
            counters.append({**c, "channel_name": getattr(ch, "name", None) or c["last_name"] or c["channel_id"]})
        guild = module.core.guild()
        tracked = {c["channel_id"] for c in counters}
        return render(
            request, "stats/index.html",
            module=module, enabled=await module.is_enabled(), d=data, days=days, periods=logic.PERIODS,
            charts={k: Markup(v) for k, v in charts.items()}, fmt=logic.format_int, fmt_min=logic.format_minutes,
            fmt_delta=logic.format_delta, config=await module.get_config(), counters=counters,
            voice_choices=[c for c in module.voice_choices() if c["id"] not in tracked],
            categories=module.category_choices(), counter_vars=logic.COUNTER_VARS,
            default_template=logic.DEFAULT_COUNTER_TEMPLATE, pending=module.pending_messages,
            preview=logic.render_counter_name(logic.DEFAULT_COUNTER_TEMPLATE, module.guild_counts(guild))
            if guild is not None else None,
        )

    @router.get("/export.csv")
    async def export(period: str | None = None):
        days = logic.parse_period(period)
        data = await module.period_data(days)
        body = logic.build_csv(data["rows"])
        filename = f"statistiques_{data['start'].isoformat()}_{data['end'].isoformat()}.csv"
        return Response(body.encode("utf-8"), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{filename}"'})

    @router.post("/config")
    async def save_config(request: Request):
        form = await request.form()
        retention = form_int(form, "retention_days")
        interval = form_int(form, "counter_interval_minutes", logic.MIN_COUNTER_INTERVAL)
        if retention is None or not logic.RETENTION_MIN <= retention <= logic.RETENTION_MAX:
            flash(request, _("Rétention invalide : entre %(min)s et %(max)s jours.",
                             min=logic.RETENTION_MIN, max=logic.RETENTION_MAX), "error")
            return redirect(BASE + "#reglages")
        if interval is None or interval < logic.MIN_COUNTER_INTERVAL or interval > 1440:
            flash(request, _("Intervalle des compteurs : entre %(min)s et 1440 minutes (limite Discord des renommages).",
                             min=logic.MIN_COUNTER_INTERVAL), "error")
            return redirect(BASE + "#reglages")
        await module.update_config(retention_days=retention, counter_interval_minutes=interval)
        await module.core.db.audit("stats_config", f"retention={retention} interval={interval}")
        flash(request, _("Réglages enregistrés."))
        return redirect(BASE + "#reglages")

    @router.post("/counters/add")
    async def add_counter(request: Request):
        form = await request.form()
        channel_id = str(form.get("channel_id") or "").strip()
        template, error = logic.validate_template(form.get("template"))
        allowed = {c["id"] for c in module.voice_choices()}
        if error:
            flash(request, error, "error")
        elif not allowed:
            flash(request, _("Le bot est hors ligne : liste des salons vocaux indisponible."), "error")
        elif channel_id not in allowed:
            flash(request, _("Choisissez un salon vocal existant (hors catégorie Stats)."), "error")
        elif await module.repo.counter_by_channel(channel_id):
            flash(request, _("Ce salon est déjà un compteur."), "error")
        else:
            await module.repo.add_counter(channel_id, template, created=False)
            await module.core.db.audit("stats_counter_add", f"{channel_id} {template}")
            flash(request, _("Compteur ajouté : le salon sera renommé à la prochaine mise à jour."))
        return redirect(BASE + "#compteurs")

    @router.post("/counters/create")
    async def create_counter(request: Request):
        form = await request.form()
        template, error = logic.validate_template(form.get("template"))
        if error:
            flash(request, error, "error")
            return redirect(BASE + "#compteurs")
        category_id = str(form.get("category_id") or "").strip()
        ok, text = await module.create_counter_channel(category_id, template)
        if ok:
            await module.update_config(counter_category_id=category_id)
            await module.core.db.audit("stats_counter_create", f"{category_id} {template}")
        flash(request, text, "ok" if ok else "error")
        return redirect(BASE + "#compteurs")

    @router.post("/counters/{counter_id}/template")
    async def update_template(request: Request, counter_id: int):
        form = await request.form()
        template, error = logic.validate_template(form.get("template"))
        if not await module.repo.counter(counter_id):
            flash(request, _("Compteur introuvable."), "error")
        elif error:
            flash(request, error, "error")
        else:
            await module.repo.set_template(counter_id, template)
            flash(request, _("Modèle enregistré."))
        return redirect(BASE + "#compteurs")

    @router.post("/counters/{counter_id}/remove")
    async def remove_counter(request: Request, counter_id: int):
        """Arrête le suivi (le salon Discord n'est pas touché)."""
        c = await module.repo.counter(counter_id)
        if c:
            await module.repo.delete_counter(counter_id)
            await module.core.db.audit("stats_counter_remove", c["channel_id"])
            flash(request, _("Compteur retiré (le salon Discord est conservé)."))
        else:
            flash(request, _("Compteur introuvable."), "error")
        return redirect(BASE + "#compteurs")

    @router.post("/counters/{counter_id}/delete-channel")
    async def delete_channel(request: Request, counter_id: int):
        ok, text = await module.delete_counter_channel(counter_id)
        if ok:
            await module.core.db.audit("stats_counter_delete_channel", str(counter_id))
        flash(request, text, "ok" if ok else "error")
        return redirect(BASE + "#compteurs")

    return router
