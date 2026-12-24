"""Pages web du module AutoMod : vue d'ensemble et préréglages, filtres et exemptions, mots interdits, testeur, journal et synchronisation avec l'AutoMod natif de Discord."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request

from discordiabot.i18n import _, available_locales, ngettext, raw_gettext, using
from discordiabot.web.deps import flash, form_bool, redirect, render

from . import dictionaries as dico
from . import engine
from .repo import TS_FORMAT

if TYPE_CHECKING:
    from .module import AutomodModule

BASE = "/modules/automod"
TEST_MAX_REPEAT = 20
TABS = ("vue", "filtres", "mots", "testeur", "journal")


def _local_ts(ts: str, tz: str, fmt: str = "%d/%m/%Y %H:%M") -> str:
    try:
        dt = datetime.strptime(ts, TS_FORMAT).replace(tzinfo=timezone.utc)
        return dt.astimezone(ZoneInfo(tz)).strftime(fmt)
    except (ValueError, KeyError, TypeError):
        return ts or ""


def _edited_suffixes() -> tuple[str, ...]:
    """Suffixe « (message modifié) » écrit dans le journal, dans chaque langue disponible."""
    out = []
    for code in available_locales():
        with using(code):
            out.append(raw_gettext("%(detail)s (message modifié)").replace("%(detail)s", "").strip())  # i18n: ok (même msgid que module.py)
    return tuple(x for x in out if x)


def _clamp(value: Any, default: int, lo: int | None, hi: int | None) -> int:
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    if lo is not None:
        n = max(lo, n)
    if hi is not None:
        n = min(hi, n)
    return n


def run_test(cfg: dict[str, Any], content: str, attachments: int = 0, repeat: int = 1,
             own_codes: set[str] | None = None) -> list[engine.Violation]:
    """Teste un message hors Discord (sans exemptions). ``repeat`` simule des envois rapprochés (0,5 s)."""
    state = engine.AutomodState()
    found: dict[str, engine.Violation] = {}
    for i in range(max(1, repeat)):
        for v in engine.check_message(content, attachments, None, "test", i * 0.5, state, cfg,
                                      own_invite_codes=own_codes or (), message_id=str(i), channel_id="0"):
            found.setdefault(v.filter, v)
    return [found[f] for f in engine.FILTER_IDS if f in found]


def _check_duration(text: str) -> str | None:
    """Message d'erreur si la durée est invalide, sinon None."""
    from discordiabot.modules.moderation.logic import DurationError, parse_duration

    try:
        parse_duration(text)
    except DurationError as e:
        return str(e)
    return None


def source_label(filter_id: str, category: str) -> tuple[str, str]:
    """(icône, libellé) d'une détection : la catégorie de dictionnaire pour les mots, sinon le filtre."""
    meta = engine.FILTERS.get(filter_id, {})
    if category and filter_id == "words":
        cat = dico.load_categories().get(category)
        return (cat.icon if cat else "✍️"), dico.category_title(category)
    return meta.get("icon", ""), str(meta.get("title", filter_id))


def build_router(module: "AutomodModule") -> APIRouter:
    router = APIRouter()
    core = module.core

    def names_map() -> dict[str, str]:
        out = dict(engine.KNOWN_NAMES)
        out.update({r["id"]: r["name"] for r in core.roles()})
        out.update({c["id"]: c["name"] for c in core.all_channels() or core.text_channels()})
        return out

    async def save(request: Request, cfg: dict[str, Any], audit: str, message: str, tab: str):
        await module.set_config(cfg)
        await module.precompile(cfg)
        await core.db.audit("automod_" + audit, message)
        flash(request, message)
        return redirect(f"{BASE}#{tab}")

    async def page(request: Request, *, test: dict[str, Any] | None = None, tab: str = ""):
        cfg = await module.settings()
        q = request.query_params
        tz = core.settings.timezone
        names = names_map()
        # Journal
        jfilter = q.get("filter", "") if q.get("filter", "") in engine.FILTERS else ""
        jcat = q.get("category", "")
        jcat = jcat if jcat in dico.load_categories() or jcat == dico.CUSTOM else ""
        juser = q.get("user", "") if (q.get("user", "") or "").isdigit() else ""
        edited_suffixes = _edited_suffixes()
        rows = await module.repo.recent(100, jfilter or None, juser or None, jcat or None)
        for r in rows:
            r["ts_local"] = _local_ts(r["ts"], tz)
            r["icon"], r["label"] = source_label(r["filter"], r.get("category") or "")
            r["channel_name"] = names.get(r["channel_id"], r["channel_id"])
            r["edited"] = (r.get("detail") or "").rstrip().endswith(edited_suffixes)
        # Vue d'ensemble
        summary = await module.repo.summary(days=7)
        top_sources = []
        for s in await module.repo.top_sources(days=7, limit=6):
            icon, label = source_label(s["filter"], s.get("category") or "")
            top_sources.append({"icon": icon, "label": label, "n": s["n"], "filter": s["filter"],
                                "category": s.get("category") or ""})
        top_users = await module.repo.top_users(days=7, limit=5)
        for u in top_users:
            u["last_local"] = _local_ts(u["last_ts"], tz, "%d/%m %H:%M")
        current, last = engine.preset_state(cfg)
        presets = engine.presets()
        preview = None
        pid = q.get("apercu", "")
        if pid in presets:
            preview = {"id": pid, "preset": presets[pid], "diff": engine.preset_diff(cfg, pid)}
            tab = tab or "vue"
        # Dictionnaires
        cats = dico.load_categories()
        disabled = set(cfg.get("disabled_entries") or [])
        words = cfg["filters"]["words"]
        cat_stats = {}
        for cid, cat in cats.items():
            on = [e for e in cat.entries if e.key not in disabled]
            cat_stats[cid] = {"total": len(cat.entries), "on": len(on),
                              "forms": sum(len(e.forms) for e in cat.entries)}
        active_cats = [c for c in dico.word_categories() if (words.get("categories") or {}).get(c)]
        native = cfg["native"]
        native_keywords = dico.native_keywords(words, disabled)
        # Exemptions : libellés des puces d'ids
        protection = [fid for fid in engine.FILTER_IDS if cfg["filters"][fid].get("enabled")]
        return render(
            request, "automod/index.html",
            module=module, enabled=await module.is_enabled(), cfg=cfg, tab=tab if tab in TABS else "",
            filters_meta=engine.FILTERS, filter_options=engine.FILTER_OPTIONS, card_filters=engine.CARD_FILTERS,
            actions=engine.ACTIONS, actions_short=engine.ACTIONS_SHORT, severity_labels=engine.SEVERITY_LABELS,
            roles=core.roles(), channels=core.text_channels(), names=names,
            rows=rows, current_filter=jfilter, current_category=jcat, current_user=juser,
            current_user_name=next((r["user_name"] for r in rows if r["user_name"]), juser),
            summary=summary, top_sources=top_sources, top_users=top_users,
            recent=rows[:5] if not (jfilter or jcat or juser) else (await module.repo.recent(5)),
            presets=presets, preset_current=current, preset_last=last, preview=preview,
            categories=cats, word_categories=dico.word_categories(), cat_stats=cat_stats, disabled=disabled,
            active_cats=active_cats, modes=dico.MODES, mask=dico.mask,
            custom_words=dico.custom_words(words), gaming_domains=engine.GAMING_DOMAINS,
            clips_channel=engine.CLIPS_CHANNEL_ID, moderator_role=engine.MODERATOR_ROLE_ID,
            native=native, native_count=len(native_keywords), native_synced=_local_ts(native.get("synced_at"), tz),
            connected=core.connected, protection=protection, test=test,
            moderation_active=await module._moderation_active(), default_notify=str(engine.DEFAULT_NOTIFY_TEMPLATE),
        )

    @router.get("")
    async def index(request: Request):
        return await page(request)

    # --- préréglages ---------------------------------------------------------------------
    @router.post("/preset/{pid}")
    async def apply_preset(request: Request, pid: str):
        presets = engine.presets()
        if pid not in presets:
            flash(request, _("Préréglage inconnu."), "error")
            return redirect(BASE)
        cfg = engine.apply_preset(await module.settings(), pid)
        return await save(request, cfg, "preset", _("Préréglage « %(title)s » appliqué.", title=str(presets[pid]["title"])), "vue")

    # --- dictionnaires -------------------------------------------------------------------
    def _apply_dictionaries(form: Any, cfg: dict[str, Any]) -> str | None:
        """Réglages du filtre des mots et entrées des dictionnaires. Renvoie un message d'erreur, sinon None."""
        w = cfg["filters"]["words"]
        w["enabled"] = form_bool(form, "words_enabled")
        w["categories"] = {c: form_bool(form, f"cat_{c}") for c in dico.word_categories()}
        w["min_severity"] = _clamp(form.get("min_severity"), 1, 1, 3)
        w["detect_bypass"] = form_bool(form, "detect_bypass")
        for s in engine.SEVERITY_LEVELS:
            acts = [a for a in engine.ACTIONS if form_bool(form, f"sev{s}_action_{a}")]
            dur = str(form.get(f"sev{s}_timeout") or "").strip() or engine.DEFAULT_TIMEOUT
            if "timeout" in acts and (err := _check_duration(dur)):
                return f"{engine.SEVERITY_LABELS[s]} : {err}"
            w["severity_actions"][s] = {"actions": acts, "timeout_duration": dur[:20]}
        if form.get("entries_present"):
            on = set(form.getlist("entry_on"))
            all_keys = [e.key for c in dico.load_categories().values() for e in c.entries]
            cfg["disabled_entries"] = [k for k in all_keys if k not in on]
        return None

    @router.post("/dictionaries")
    async def save_dictionaries(request: Request):
        """Dictionnaires seuls (compatibilité) ; la page passe par /words."""
        form = await request.form()
        cfg = await module.settings()
        if err := _apply_dictionaries(form, cfg):
            flash(request, err, "error")
            return redirect(f"{BASE}#gravite")
        return await save(request, cfg, "dictionaries", _("Dictionnaires enregistrés."), "dictionnaires")

    # --- filtres -------------------------------------------------------------------------
    def _apply_filter_form(form: Any, fcfg: dict[str, Any], fid: str, prefix: str) -> str | None:
        duration = str(form.get(f"{prefix}timeout_duration") or "").strip() or engine.DEFAULT_TIMEOUT
        actions = [a for a in engine.ACTIONS if form_bool(form, f"{prefix}action_{a}")]
        if "timeout" in actions and (err := _check_duration(duration)):
            return f"{engine.FILTERS[fid]['title']} : {err}"
        fcfg.update(enabled=form_bool(form, f"{prefix}enabled"), actions=actions, timeout_duration=duration[:20])
        for key, kind, _label, _hint, lo, hi in engine.FILTER_OPTIONS[fid]:
            default = fcfg.get(key, engine.DEFAULT_CONFIG["filters"][fid][key])
            if kind == "bool":
                fcfg[key] = form_bool(form, f"{prefix}{key}")
            elif kind == "int":
                fcfg[key] = _clamp(form.get(f"{prefix}{key}"), default, lo, hi)
            elif kind == "lines":
                values = form.getlist(f"{prefix}{key}")
                fcfg[key] = (engine.parse_domains(values) if key == "allowed_domains"
                             else engine.parse_lines("\n".join(values)))
        return None

    def _apply_exemptions(form: Any, cfg: dict[str, Any], marker: str) -> None:
        """Exemptions par filtre, pour les filtres présents dans le formulaire (champ ``<filtre>__<marker>``)."""
        for fid in engine.FILTER_IDS:
            if form.get(f"{fid}__{marker}"):
                cfg["filters"][fid].update(
                    exempt_roles=engine.parse_id_list(form.getlist(f"{fid}__exempt_roles")),
                    exempt_channels=engine.parse_id_list(form.getlist(f"{fid}__exempt_channels")))

    def _apply_global_exemptions(form: Any, cfg: dict[str, Any]) -> None:
        cfg.update(exempt_roles=engine.parse_id_list(form.getlist("exempt_roles")),
                   exempt_channels=engine.parse_id_list(form.getlist("exempt_channels")),
                   exempt_manage_messages=form_bool(form, "exempt_manage_messages"))

    @router.post("/filters")
    async def save_filters(request: Request):
        form = await request.form()
        cfg = await module.settings()
        for fid in engine.CARD_FILTERS:
            if not form.get(f"{fid}__present"):
                continue
            err = _apply_filter_form(form, cfg["filters"][fid], fid, f"{fid}__")
            if err:
                flash(request, err, "error")
                return redirect(f"{BASE}#reglages-{fid}")
        _apply_exemptions(form, cfg, "exempt_present")
        if form.get("exemptions_form"):
            _apply_global_exemptions(form, cfg)
        if "notify_template" in form:
            cfg["notify_template"] = str(form.get("notify_template") or "").strip()[:500]  # vide = message par défaut
        return await save(request, cfg, "filters", _("Filtres enregistrés."), "filtres")

    @router.post("/filters/{fid}")
    async def save_filter(request: Request, fid: str):
        """Enregistrement d'un seul filtre (champs sans préfixe ; compatibilité)."""
        if fid not in engine.FILTERS or fid == "words":
            flash(request, _("Filtre inconnu."), "error")
            return redirect(BASE)
        form = await request.form()
        cfg = await module.settings()
        fcfg = cfg["filters"][fid]
        err = _apply_filter_form(form, fcfg, fid, "")
        if err:
            flash(request, err, "error")
            return redirect(f"{BASE}#filtres")
        if "exempt_roles" in form or "exempt_channels" in form:
            fcfg.update(exempt_roles=engine.parse_id_list(form.getlist("exempt_roles")),
                        exempt_channels=engine.parse_id_list(form.getlist("exempt_channels")))
        return await save(request, cfg, "filter", _("Filtre « %(title)s » enregistré.", title=str(engine.FILTERS[fid]["title"])),
                          "filtres")

    @router.post("/domains/gaming")
    async def add_gaming_domains(request: Request):
        cfg = await module.settings()
        links = cfg["filters"]["links"]
        links["allowed_domains"] = engine.parse_domains(list(links.get("allowed_domains") or [])
                                                        + engine.GAMING_DOMAINS)
        return await save(request, cfg, "domains", _("Préréglage « gaming » ajouté aux domaines autorisés."), "filtres")

    # --- mots personnalisés --------------------------------------------------------------
    @router.post("/words")
    async def save_words(request: Request):
        form = await request.form()
        cfg = await module.settings()
        full = bool(form.get("dictionaries_form"))  # page actuelle : dictionnaires et exemptions dans le même formulaire
        if full:
            if err := _apply_dictionaries(form, cfg):
                flash(request, err, "error")
                return redirect(f"{BASE}#gravite")
            _apply_exemptions(form, cfg, "exempt_present")
        w = cfg["filters"]["words"]
        items: list[Any] = []
        for raw in form.getlist("custom_word"):
            term, _sep, rest = str(raw).partition("|")
            sev, _sep, mode = rest.partition("|")
            items.append({"terme": term, "gravite": sev or 2, "mode": mode or "mot"})
        bulk_sev = _clamp(form.get("bulk_severity"), 2, 1, 3)
        bulk = [line for line in str(form.get("bulk_words") or "").splitlines() if line.strip()]
        for line in bulk:
            item = dico.parse_custom_word(line, bulk_sev)
            if item:
                items.append(item)
        w["custom_words"] = dico.custom_words({"custom_words": items})
        w.pop("words", None)
        wl: list[str] = []
        for raw in form.getlist("whitelist") + str(form.get("bulk_whitelist") or "").splitlines():
            raw = raw.strip()[:60]
            if dico.canonical(raw.strip("*")) and raw.lower() not in (x.lower() for x in wl):
                wl.append(raw)
        w["whitelist"] = wl[:500]
        counts = {"words": ngettext("%(n)s mot", "%(n)s mots", len(w["custom_words"])),
                  "allowed": ngettext("%(n)s autorisé", "%(n)s autorisés", len(wl))}
        msg = (_("Filtre des mots enregistré (%(words)s, %(allowed)s).", **counts) if full
               else _("Mots personnalisés enregistrés (%(words)s, %(allowed)s).", **counts))
        if bulk:
            msg += " " + ngettext("Import : %(n)s ligne traitée.", "Import : %(n)s lignes traitées.", len(bulk))
        return await save(request, cfg, "words", msg, "mots")

    # --- exemptions ----------------------------------------------------------------------
    @router.post("/exemptions")
    async def save_exemptions(request: Request):
        form = await request.form()
        cfg = await module.settings()
        _apply_global_exemptions(form, cfg)
        _apply_exemptions(form, cfg, "present")
        return await save(request, cfg, "exemptions", _("Exemptions enregistrées."), "exemptions")

    @router.post("/settings")
    async def save_settings(request: Request):
        """Réglages généraux (compatibilité) : exemptions globales et message d'avertissement."""
        form = await request.form()
        cfg = await module.settings()
        template = str(form.get("notify_template") or "").strip()  # vide = message par défaut
        cfg.update(
            exempt_roles=engine.parse_id_list(form.getlist("exempt_roles")),
            exempt_channels=engine.parse_id_list(form.getlist("exempt_channels")),
            exempt_manage_messages=form_bool(form, "exempt_manage_messages"),
            notify_template=template[:500],
        )
        return await save(request, cfg, "settings", _("Réglages généraux de l'AutoMod enregistrés."), "exemptions")

    @router.post("/exempt-clips")
    async def exempt_clips(request: Request):
        cfg = await module.settings()
        form = await request.form()
        cid = str(form.get("channel_id") or engine.CLIPS_CHANNEL_ID or "").strip()
        ex = cfg["filters"]["links"].setdefault("exempt_channels", [])
        if cid and cid not in ex:
            ex.append(cid)
        return await save(request, cfg, "exemptions",
                          _("Salon #%(channel)s exempté du filtre des liens.", channel=names_map().get(cid, cid)), "filtres")

    # --- testeur -------------------------------------------------------------------------
    @router.post("/test")
    async def test(request: Request):
        form = await request.form()
        content = str(form.get("content") or "")[:4000]
        attachments = _clamp(form.get("attachments"), 0, 0, 10)
        repeat = _clamp(form.get("repeat"), 1, 1, TEST_MAX_REPEAT)
        cfg = await module.settings()
        own: set[str] = set()
        guild = core.guild()
        codes = engine.extract_invite_codes(content)
        if guild is not None and codes and cfg["filters"]["invites"].get("allow_own", True):
            own = await module.own_invite_codes(guild, codes)
        violations = run_test(cfg, content, attachments, repeat, own)
        results = [{"v": v, "meta": engine.FILTERS[v.filter], "actions": engine.describe_actions(v, cfg)}
                   for v in violations]
        return await page(request, tab="testeur", test={
            "content": content, "attachments": attachments, "repeat": repeat, "violations": violations,
            "results": results})

    # --- AutoMod natif de Discord --------------------------------------------------------
    async def _native(request: Request, action: str):
        guild = core.guild()
        if guild is None:
            flash(request, _("Le bot est hors ligne : impossible de joindre Discord."), "error")
            return redirect(f"{BASE}#natif")
        if action == "sync":
            ok, msg = await module.native_sync(guild)
        elif action == "enable":
            ok, msg = await module.native_set_enabled(guild, True)
        elif action == "disable":
            ok, msg = await module.native_set_enabled(guild, False)
        else:
            ok, msg = await module.native_delete(guild)
        await core.db.audit("automod_native", f"{action} -> {'ok' if ok else 'échec'}")
        flash(request, msg, "ok" if ok else "error")
        return redirect(f"{BASE}#natif")

    @router.post("/native/sync")
    async def native_sync(request: Request):
        form = await request.form()
        cfg = await module.settings()
        cfg["native"].update(mention_enabled=form_bool(form, "mention_enabled"),
                             mention_limit=_clamp(form.get("mention_limit"), 8, 1, 50))
        await module.set_config(cfg)
        return await _native(request, "sync")

    @router.post("/native/{action}")
    async def native_action(request: Request, action: str):
        if action not in ("enable", "disable", "delete"):
            flash(request, _("Action inconnue."), "error")
            return redirect(f"{BASE}#natif")
        return await _native(request, action)

    return router
