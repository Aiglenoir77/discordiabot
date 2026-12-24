"""Pages web du module alerts (monté sous /modules/alerts)."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Request

from discordiabot.i18n import _, lazy_gettext
from discordiabot.web.deps import flash, form_bool, redirect, render

from . import logic
from .fetch import FetchError

if TYPE_CHECKING:
    from . import AlertsModule

BASE = "/modules/alerts"

SOURCE_HINTS = {
    "youtube": lazy_gettext("Identifiant de chaîne (UC…), @nom ou URL de la chaîne (youtube.com/@nom)."),
    "twitch": lazy_gettext("Nom de la chaîne Twitch (ex. « zerator ») ou son URL."),
    "rss": lazy_gettext("URL du flux RSS ou Atom (https://…)."),
}


def _form_values(feed: dict[str, Any]) -> dict[str, Any]:
    v = dict(feed)
    mention = (v.get("mention") or "").strip()
    v["mention_kind"] = mention if mention in ("everyone", "here") else ("role" if mention else "")
    v["mention_role"] = mention if mention.isdigit() else ""
    return v


def _status(feed: dict[str, Any], has_twitch: bool) -> tuple[str, str]:
    """(texte, classe du badge) pour la colonne Statut."""
    if not feed["enabled"]:
        return _("inactif"), ""
    if feed["type"] == "twitch" and not has_twitch:
        return _("identifiants Twitch manquants"), "error"
    if feed["last_error"]:
        n = feed["error_count"]
        return (_("erreur (%(n)s×) : %(err)s", n=n, err=feed["last_error"]) if n else feed["last_error"]), "error"
    if not feed["last_check"]:
        return _("en attente du premier contrôle"), "info"
    if feed["type"] == "twitch" and feed["live_stream_id"]:
        return _("en live"), "ok"
    return "OK", "ok"


def build_router(module: "AlertsModule") -> APIRouter:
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
            request, "alerts/form.html",
            module=module, enabled=await module.is_enabled(), v=_form_values(values), errors=errors or [],
            channels=core.text_channels(), roles=core.roles(), types=logic.TYPES, hints=SOURCE_HINTS,
            default_templates=logic.DEFAULT_TEMPLATES, has_twitch=bool(await module.twitch_credentials()),
        )
        resp.status_code = status
        return resp

    @router.get("")
    async def index(request: Request):
        core = module.core
        channels = core.text_channels()
        has_twitch = bool(await module.twitch_credentials())
        feeds = []
        for f in await repo().list():
            text, kind = _status(f, has_twitch)
            feeds.append({**f, "type_label": logic.TYPES.get(f["type"], f["type"]),
                          "channel_text": channel_name(channels, f["channel_id"]),
                          "status_text": text, "status_kind": kind})
        cfg = await module.get_config()
        return render(
            request, "alerts/index.html",
            module=module, enabled=await module.is_enabled(), feeds=feeds,
            posts=[{**p, "status_label": logic.status_label(p["status"])} for p in await repo().posts(50)],
            config=cfg, has_twitch=has_twitch, has_twitch_id=bool(cfg.get("twitch_client_id")),
            has_twitch_secret=bool(cfg.get("twitch_client_secret")), types=logic.TYPES,
            min_interval=logic.MIN_INTERVAL, twitch_feeds=any(f["type"] == "twitch" for f in feeds),
        )

    @router.get("/new")
    async def new(request: Request, type: str = "youtube"):
        ftype = type if type in logic.TYPES else "youtube"
        values = {"id": None, "type": ftype, "source": "", "name": "", "channel_id": "", "mention": "",
                  "template": "", "embed_enabled": 1, "ignore_shorts": 1, "edit_on_end": 1, "enabled": 1}
        return await render_form(request, values)

    @router.get("/{feed_id}/edit")
    async def edit(request: Request, feed_id: int):
        feed = await repo().get(feed_id)
        if not feed:
            flash(request, _("Abonnement introuvable."), "error")
            return redirect(BASE)
        return await render_form(request, feed)

    @router.post("/save")
    async def save(request: Request):
        form = await request.form()
        feed_id = (form.get("id") or "").strip()
        data, errors, kind = logic.validate_feed(form)
        if feed_id and not feed_id.isdigit():
            errors.append(_("Identifiant d'abonnement invalide."))
        if not errors and data["type"] == "youtube" and kind != "id":
            try:
                channel_id = await module.resolve_youtube(data["source"], kind)
            except FetchError as exc:
                errors.append(_("Impossible de trouver la chaîne YouTube « %(src)s » : %(err)s.", src=data["source"], err=exc))
            else:
                if data["name"] == data["source"]:
                    data["name"] = data["source"].lstrip("@")[:100]
                data["source"] = channel_id
        if errors:
            return await render_form(request, {**data, "id": feed_id or None}, errors, status=422)
        if feed_id:
            old = await repo().get(int(feed_id))
            if not old:
                flash(request, _("Abonnement introuvable."), "error")
                return redirect(BASE)
            reset = old["type"] != data["type"] or old["source"] != data["source"]
            await repo().update(int(feed_id), data, reset=reset)
            await module.core.db.audit("alerts_update", f"{feed_id} {data['type']} {data['source']}")
            flash(request, _("« %(name)s » enregistré.", name=data["name"]))
        else:
            new_id = await repo().create(data)
            await module.core.db.audit("alerts_create", f"{new_id} {data['type']} {data['source']}")
            flash(request, _("« %(name)s » ajouté. Au premier contrôle, les éléments existants sont "
                             "marqués comme déjà vus : seules les nouveautés seront annoncées.", name=data["name"]))
        if data["type"] == "twitch" and not await module.twitch_credentials():
            flash(request, _("Renseignez les identifiants Twitch dans les réglages : sans eux, les alertes Twitch "
                             "restent inactives."), "info")
        return redirect(BASE)

    @router.post("/{feed_id}/delete")
    async def delete(request: Request, feed_id: int):
        feed = await repo().get(feed_id)
        if feed:
            await repo().delete(feed_id)
            await module.core.db.audit("alerts_delete", f"{feed_id} {feed['type']} {feed['source']}")
            flash(request, _("« %(name)s » supprimé.", name=feed["name"]))
        else:
            flash(request, _("Abonnement introuvable."), "error")
        return redirect(BASE)

    @router.post("/{feed_id}/toggle")
    async def toggle(request: Request, feed_id: int):
        feed = await repo().get(feed_id)
        if not feed:
            flash(request, _("Abonnement introuvable."), "error")
            return redirect(BASE)
        await repo().set_enabled(feed_id, not feed["enabled"])
        flash(request, (_("« %(name)s » désactivé.", name=feed["name"]) if feed["enabled"]
                        else _("« %(name)s » activé.", name=feed["name"])))
        return redirect(BASE)

    @router.post("/{feed_id}/test")
    async def test(request: Request, feed_id: int):
        feed = await repo().get(feed_id)
        if not feed:
            flash(request, _("Abonnement introuvable."), "error")
            return redirect(BASE)
        items, error, preview = [], "", None
        try:
            items = await module.fetch_preview(feed, limit=3)
        except FetchError as exc:
            error = str(exc)
        except Exception as exc:  # noqa: BLE001
            error = _("erreur inattendue : %(err)s", err=exc.__class__.__name__)
        if items:
            content, embed, _allowed = logic.render_alert(feed, items[0])
            preview = {"content": content or "", "embed": embed.to_dict() if embed else None}
        return render(
            request, "alerts/test.html",
            module=module, enabled=await module.is_enabled(), feed=feed, items=items, error=error,
            preview=preview, type_label=logic.TYPES.get(feed["type"], feed["type"]),
            color="#%06x" % logic.COLORS.get(feed["type"], 0),
        )

    @router.post("/{feed_id}/publish")
    async def publish(request: Request, feed_id: int):
        ok, text = await module.publish_latest(feed_id)
        flash(request, text, "ok" if ok else "error")
        return redirect(BASE)

    @router.post("/config")
    async def save_config(request: Request):
        form = await request.form()
        cfg = await module.get_config()
        interval, err = logic.validate_interval(form.get("interval_minutes"))
        if err:
            flash(request, err, "error")
            return redirect(BASE + "#reglages")
        changes: dict[str, Any] = {"interval_minutes": interval}
        if form_bool(form, "twitch_clear"):
            changes.update(twitch_client_id="", twitch_client_secret="")
        else:
            # champs mot de passe : laissés vides = valeur enregistrée conservée
            cid = (form.get("twitch_client_id") or "").strip()
            secret = (form.get("twitch_client_secret") or "").strip()
            if cid:
                changes["twitch_client_id"] = cid[:100]
            if secret:
                changes["twitch_client_secret"] = secret[:100]
        if (changes.get("twitch_client_id", cfg["twitch_client_id"]),
                changes.get("twitch_client_secret", cfg["twitch_client_secret"])) != (
                cfg["twitch_client_id"], cfg["twitch_client_secret"]):
            module.twitch.invalidate()
            await module.core.db.audit("alerts_twitch_credentials", "modifiés")
        await module.update_config(**changes)
        flash(request, _("Réglages enregistrés."))
        return redirect(BASE + "#reglages")

    return router
