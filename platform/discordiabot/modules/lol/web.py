"""Pages web du module League of Legends : tableau de bord à onglets et classement public."""
from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from discordiabot.web.auth import _safe_next
from discordiabot.web.deps import flash, form_bool, form_int, redirect, render

from . import elo, logic, ollama
from .clips import clamp_clips_max_mb, format_import_summary
from .module import MAX_INTERVAL_SECONDS, MIN_INTERVAL_SECONDS
from .challenges import ChallengeError
from .module import clean_public_url, error_text
from discordiabot.i18n import _

if TYPE_CHECKING:
    from .module import LolModule

BASE = "/modules/lol"


def _back(target: Any, default: str = BASE + "#membres") -> str:
    val = str(target or "").strip()
    return val if val.startswith(BASE) and _safe_next(val) else default


def _decorate_account(r: dict[str, Any], dd: Any, now: float) -> dict[str, Any]:
    r = dict(r)
    r["riot_id"] = logic.format_riot_id(r.get("game_name"), r.get("tag_line"))
    r["solo_label"] = logic.format_rank(r.get("solo_tier"), r.get("solo_division"))
    r["solo_record"] = logic.format_record(r.get("solo_wins"), r.get("solo_losses"))
    r["flex_label"] = logic.format_rank(r.get("flex_tier"), r.get("flex_division"))
    r["platform_label"] = logic.PLATFORMS.get(r.get("platform") or "", r.get("platform") or "")
    r["checked"] = logic.ago(r.get("last_checked_at"), now) if r.get("notify") else ""
    r["rank_ago"] = logic.ago(r.get("rank_updated_at"), now)
    r["icon_url"] = dd.profile_icon(r.get("profile_icon"))
    r["roles_label"] = ", ".join(logic.position_name(x) for x in (r.get("roles_pref") or "").split(",") if x)
    r["apex"] = (r.get("solo_tier") or "") in logic.APEX or r.get("solo_tier") == "DIAMOND"
    r["name"] = r.get("display_name") or r.get("game_name") or r["user_id"]
    r["acct"] = logic.account_label(r)
    return r


def _avatar_url(module: "LolModule", user_id: Any) -> str | None:
    """Avatar Discord du membre (64 px, png) via le bot connecté ; None → pastille avec l'initiale."""
    try:
        guild = module.core.guild()
        member = guild.get_member(int(user_id)) if guild else None
        asset = getattr(member, "display_avatar", None)
        return str(asset.replace(size=64, format="png").url) if asset is not None else None
    except Exception:  # noqa: BLE001 — jamais bloquant pour la page
        return None


async def _recent(module: "LolModule", now: float, limit: int = 8) -> list[dict[str, Any]]:
    out = []
    for row in await module.repo.recent_tracked(limit):
        try:
            s = logic.summarize(json.loads(row["data"]), row["puuid"])
        except ValueError:
            s = None
        if not s:
            continue
        s["who"] = row.get("display_name") or row.get("game_name") or row["user_id"]
        if row.get("label") or not row.get("is_main"):  # compte joué si ce n'est pas le principal
            s["who"] += f" · {logic.account_label(row)}"
        s["champ"] = module.dd.champion_name(s["champion_id"], s["champion"])
        s["champ_icon"] = module.dd.champion_icon(s["champion_id"], s["champion"])
        s["when"] = logic.ago(s["end_ts"], now)
        s["cs_txt"] = logic.fmt_num(s["cs_per_min"], 1)
        status = row.get("post_status")
        s["posted"] = _("publié") if status == "ok" else (status or "")
        out.append(s)
    return out


async def _feats(module: "LolModule", now: float, limit: int = 8) -> list[dict[str, Any]]:
    out = []
    for r in await module.repo.recent_feats(None, limit):
        emoji, label, legendary = logic.FEATS.get(r["feat"], ("•", r["feat"], False))
        out.append({"who": r.get("display_name") or r.get("game_name") or r["user_id"], "emoji": emoji,
                    "label": label, "legendary": legendary, "detail": r.get("detail") or "",
                    "when": logic.ago(r["ts"], now)})
    return out


async def _league(module: "LolModule", now: float) -> dict[str, Any]:
    season = await module.active_season()

    def deco(m: dict[str, Any]) -> dict[str, Any]:
        m = dict(m)
        m["when"] = logic.ago(m.get("decided_at") or m.get("created_at"), now)
        return m

    return {"season": season, "label": elo.season_label(season),
            "standings": await _standings(module, season),
            "pending": [deco(m) for m in await module.pending_matches()],
            "recent": [deco(m) for m in await module.recent_custom_matches(20)],
            "seasons": await module.seasons()}


async def _standings(module: "LolModule", season: str) -> list[dict[str, Any]]:
    rows = await module.league_standings(season)
    for r in rows:
        r["avatar"] = _avatar_url(module, r.get("user_id"))
    return rows


def _guild_members(module: "LolModule") -> list[dict[str, str]]:
    guild = module.core.guild()
    if guild is None:
        return []
    return sorted(({"id": str(m.id), "name": m.display_name} for m in guild.members if not m.bot),
                  key=lambda m: m["name"].lower())


async def _context(module: "LolModule", **extra: Any) -> dict[str, Any]:
    core = module.core
    cfg = await module.get_config()
    now = logic.now_ts()
    module.dd._ensure_loaded()
    every = [_decorate_account(r, module.dd, now) for r in await module.repo.all()]
    groups = logic.group_accounts(every)
    accounts = []  # un membre = une ligne (son principal) + tous ses comptes
    for uid, accs in groups.items():
        accounts.append(dict(accs[0], accounts_list=accs, avatar=_avatar_url(module, uid)))
    accounts.sort(key=lambda a: a["name"].lower())
    hidden_users = await module.repo.hidden_ids()
    hidden_members = []  # masqués du site public (/lol prive) : membre entier et/ou comptes isolés
    for a in accounts:
        hid = [c for c in a["accounts_list"] if c.get("hidden")]
        if str(a["user_id"]) in hidden_users or hid:
            hidden_members.append({"user_id": a["user_id"], "name": a["name"], "avatar": a.get("avatar"),
                                   "member_hidden": str(a["user_id"]) in hidden_users, "accounts": hid,
                                   "total": len(a["accounts_list"])})
    ranked, unranked = logic.leaderboard(logic.member_rows(every, str(cfg.get("leaderboard_source") or "main")))
    role_map = logic.normalize_role_map(cfg.get("rank_roles"))
    key = await module.key_status()
    key["ok_ago"] = logic.ago(key["last_ok"], now)
    pred_line, ai_line = await _measures(module)
    voice = [c for c in core.all_channels() if c["type"] in ("voice", "stage_voice")]
    return dict(
        module=module, enabled=await module.is_enabled(), cfg=cfg, key=key,
        platforms=logic.PLATFORMS, accounts=accounts, hidden_members=hidden_members, ranked=ranked, unranked=unranked,
        notify_count=sum(1 for a in accounts if a.get("notify")), account_total=len(every),
        reload=await module.reload_progress(), imp=module.import_progress(),
        matches_7d=await module.repo.count_matches_since(now - 7 * 86400), live_now=await _live_now(module, now),
        interval_choices=sorted({30, 60, 120, 180, 300, 600, 1800, int(cfg.get("member_interval_seconds") or 30)}),
        recent=await _recent(module, now), feats=await _feats(module, now), feat_types=logic.FEATS,
        feat_kinds=logic.feat_kinds(cfg), economy_active=await module.economy() is not None,
        text_channels=core.text_channels(), voice_channels=voice,
        roles=core.roles(), role_map=role_map, tiers=[(t, logic.tier_name(t)) for t in logic.TIERS],
        interval=await module.effective_interval(cfg), interval_s=round(await module.effective_interval(cfg) * 60), members=_guild_members(module), connected=core.connected,
        dd_version=module.dd.version, league=await _league(module, now), positions={k: logic.position_name(k) for k in logic.POSITIONS}, challenges=await module.challenges_dashboard(now), news=await module.news_dashboard(now), clips=await module.recent_clips(20, now=now), backfill=await module.backfill_dashboard(), last_tick_error=module.last_tick_error, pred_line=pred_line, ai_line=ai_line, weekly_line=await _weekly_line(module, cfg, now),
        **{"balance": None, **extra},
    )


async def _live_now(module: "LolModule", now: float) -> int:
    """Parties en cours vues par le suivi (mémoire du bot, aucun appel à Riot)."""
    await module.live_cache.load(module.repo, now)
    return len(module.live_cache.active(now))


async def _measures(module: "LolModule") -> tuple[str, str]:
    """Lignes d'état du tableau de bord : prédictions enregistrées/jugées/précision et qualité des textes IA (lecture seule)."""
    from . import predictions
    try:
        pred = predictions.status_line(predictions.accuracy(await module.repo.pred_rows()))
    except Exception:  # noqa: BLE001 — un indicateur ne doit jamais casser le tableau de bord
        pred = "indisponible"
    try:
        q = await module.repo.ai_quality()
        ai = (_("aucun texte conservé") if not q["n"] else
              _("%(n)s dernier%(v)s texte%(v)s : %(clean)s sans correction, %(removed)s phrase%(v_2)s retirée%(v_2)s, %(regens)s régénération%(v_3)s", n=q['n'], v='s' if q['n'] > 1 else '', clean=q['clean'], removed=q['removed'], v_2='s' if q['removed'] > 1 else '', regens=q['regens'], v_3='s' if q['regens'] > 1 else ''))
    except Exception:  # noqa: BLE001
        ai = "indisponible"
    return pred, ai


async def _weekly_line(module: "LolModule", cfg: dict[str, Any], now: float) -> str:
    """État du résumé hebdomadaire Discord (lecture seule) : réglage, prochaine échéance, dernière publication."""
    from . import evenings, weekly
    try:
        last = await module.core.db.fetchone("SELECT key, at FROM lol_news_events WHERE kind = 'weekly' ORDER BY at DESC LIMIT 1")
        done = _(" · dernière semaine traitée : %(v)s (%(ago)s)", v=last['key'].split(':', 1)[1], ago=logic.ago(last['at'], now)) if last else _(" · aucune publication pour l'instant")
        if not cfg.get("weekly_recap_enabled", False):
            return _("désactivé (réglage « Résumé hebdomadaire »)") + done
        hour = max(0, min(int(cfg.get("weekly_recap_hour", 10)), 23))
        cur = weekly.week_key(now)
        due = evenings.local(weekly.week_bounds(cur)[0]).replace(hour=hour).timestamp()
        if now >= due + 24 * 3600:
            due = evenings.local(weekly.week_bounds(weekly.shift_key(cur, 1))[0]).replace(hour=hour).timestamp()
        return _("activé · prochaine publication le %(date_label)s à %(hour)s h", date_label=evenings.date_label(due), hour=hour) + done
    except Exception:  # noqa: BLE001 — un indicateur ne doit jamais casser le tableau de bord
        return _("indisponible")


def _interval_seconds(form: Any) -> int:
    """Secondes entre deux contrôles d'un membre, dans les bornes permises."""
    return max(MIN_INTERVAL_SECONDS, min(form_int(form, "member_interval_seconds", 0) or 30, MAX_INTERVAL_SECONDS))


def build_router(module: "LolModule") -> APIRouter:
    router = APIRouter()
    core = module.core

    @router.get("")
    async def index(request: Request):
        return render(request, "lol/index.html", **await _context(module))

    @router.get("/member/{user_id}")
    async def member_detail(request: Request, user_id: str):
        rows = await module.repo.accounts(user_id)
        if not rows:
            flash(request, _("Membre introuvable."), "error")
            return redirect(BASE + "#membres")
        now = logic.now_ts()
        module.dd._ensure_loaded()
        accs = [_decorate_account(r, module.dd, now) for r in rows]
        accs.sort(key=lambda r: (0 if r.get("is_main") else 1, str(r.get("riot_id") or "").lower()))
        hidden_users = await module.repo.hidden_ids()
        member = dict(accs[0], accounts_list=accs, avatar=_avatar_url(module, user_id),
                      member_hidden=str(user_id) in hidden_users)
        return render(request, "lol/member.html", module=module, enabled=await module.is_enabled(),
                      cfg=await module.get_config(), member=member, next_url=f"{BASE}/member/{user_id}")

    # --- réglages ---------------------------------------------------------------------------------
    @router.post("/settings")
    async def save_settings(request: Request):
        form = await request.form()
        changes: dict[str, Any] = dict(
            platform=logic.normalize_platform(form.get("platform")))
        if "public_url" in form:
            raw_url = str(form.get("public_url") or "").strip()
            changes["public_url"] = clean_public_url(raw_url)
            if raw_url and not changes["public_url"]:
                flash(request, _("Adresse du site invalide (http:// ou https:// attendu)."), "error")
                return redirect(BASE + "#reglages")
        for key, default in (("full_loads_per_hour", 20), ("timeline_loads_per_hour", 10), ("rank_loads_per_hour", 60),
                             ("backfill_full_per_hour", 30), ("backfill_timeline_per_hour", 15)):
            if key in form:
                changes[key] = max(0, min(form_int(form, key, default) or 0, 200))
        new_key = str(form.get("api_key") or "").strip()
        msg = _("Réglages enregistrés.")
        if "ai_form" in form:  # section « Coach IA » présente dans le formulaire
            url, err = ollama.validate_url(form.get("ollama_url"))
            if err:
                flash(request, _("Réglages non enregistrés, adresse Ollama refusée : %(err)s", err=err), "error")
                return redirect(BASE + "#coach-ia")
            models = {}
            for k in ("ollama_model", "ollama_fallback_model"):
                v = str(form.get(k) or "").strip()
                if v and not ollama.MODEL_OK.match(v):
                    flash(request, _("Nom de modèle invalide (lettres, chiffres, . _ : / @ -)."), "error")
                    return redirect(BASE + "#coach-ia")
                models[k] = v
            try:
                temp = max(0.0, min(float(str(form.get("ai_temperature") or "0.3").replace(",", ".")), 1.0))
            except ValueError:
                temp = 0.3
            changes.update(ai_enabled=form_bool(form, "ai_enabled"), ollama_url=url, **models, ai_temperature=temp,
                           ai_timeout_s=max(5, min(form_int(form, "ai_timeout_s", 90) or 90, 300)),
                           ai_cache_hours=max(1, min(form_int(form, "ai_cache_hours", 6) or 6, 168)),
                           ai_max_per_hour=max(1, min(form_int(form, "ai_max_per_hour", 20) or 20, 500)),
                           ai_max_tokens=max(100, min(form_int(form, "ai_max_tokens", 600) or 600, 2000)))
        if form_bool(form, "clear_key"):
            changes["api_key"] = ""
            module.riot.reset_key_state()
            msg = _("Réglages enregistrés, clé du tableau de bord effacée.")
        elif new_key:
            if not new_key.startswith("RGAPI-") or len(new_key) > 100:
                flash(request, _("Clé invalide : une clé Riot commence par RGAPI-."), "error")
                return redirect(BASE + "#reglages")
            changes["api_key"] = new_key
            module.riot.reset_key_state()
            msg = _("Réglages et clé API enregistrés.")
        await module.update_config(**changes)
        await core.db.audit("lol_settings", f"plateforme {changes['platform']}"
                                            + (_(", clé modifiée") if "api_key" in changes else ""))
        flash(request, msg)
        return redirect(BASE + "#reglages")

    @router.post("/images")
    async def preload_images(request: Request):
        n = await module.preload_images()
        flash(request, _("Préchargement lancé en arrière-plan : %(n)s image(s) à télécharger.", n=n) if n
              else _("Images déjà en cache (ou Data Dragon indisponible)."))
        return redirect(BASE + "#maintenance")

    @router.post("/test-key")
    async def test_key(request: Request):
        ok, msg = await module.test_key()
        flash(request, msg, "ok" if ok else "error")
        return redirect(BASE + "#apercu")

    @router.post("/test-ollama")
    async def test_ollama(request: Request):
        """Lecture seule : GET /api/tags sur l'adresse saisie (ou, à défaut, l'adresse enregistrée). Rien n'est écrit."""
        form = await request.form()
        raw = form.get("ollama_url") if "ollama_url" in form else (await module.get_config()).get("ollama_url")
        res = await ollama.tags(raw)
        if res.status == "ok":
            cfg = await module.get_config()
            want = [str(form.get("ollama_model") or cfg.get("ollama_model") or ""),
                    str(form.get("ollama_fallback_model") or cfg.get("ollama_fallback_model") or "")]
            missing = [m for m in want if m and m not in res.models]
            shown = ", ".join(res.models[:12]) + (" …" if len(res.models) > 12 else "")
            msg = _("Serveur Ollama joignable : %(len)s modèle(s) (%(v)s).", len=len(res.models), v=shown or 'aucun')
            if missing:
                msg += _(" Modèle(s) absent(s) du serveur : ") + ", ".join(missing) + "."
            flash(request, msg, "error" if missing else "ok")
        else:
            flash(request, ollama.STATUS_TEXT.get(res.status, _("Échec du test.")) + (f" {res.detail}" if res.detail else ""), "error")
        return redirect(BASE + "#coach-ia")

    @router.post("/tracking")
    async def save_tracking(request: Request):
        form = await request.form()
        channel = str(form.get("recap_channel") or "").strip()
        live_channel = str(form.get("live_channel") or "").strip()
        if (channel and not channel.isdigit()) or (live_channel and not live_channel.isdigit()):
            flash(request, _("Salon invalide."), "error")
            return redirect(BASE + "#suivi")
        changes: dict[str, Any] = {}
        if "member_interval_seconds" in form:
            changes["member_interval_seconds"] = _interval_seconds(form)
        if "news_form" in form:  # actus : rotation, patch, Clash, alertes statut Riot
            from .news import NEWS_CHANNEL
            news_channel = str(form.get("news_channel") or "").strip()
            status_channel = str(form.get("status_channel") or "").strip()
            clips_channel = str(form.get("clips_channel") or "").strip()
            if (news_channel and not news_channel.isdigit()) or (status_channel and not status_channel.isdigit()) or (clips_channel and not clips_channel.isdigit()):
                flash(request, _("Salon invalide."), "error")
                return redirect(BASE + "#suivi")
            changes.update(
                news_channel=news_channel or NEWS_CHANNEL, rotation_enabled=form_bool(form, "rotation_enabled"),
                patch_enabled=form_bool(form, "patch_enabled"), clash_enabled=form_bool(form, "clash_enabled"),
                status_alerts_enabled=form_bool(form, "status_alerts_enabled"),
                status_channel=status_channel,
                clips_enabled=form_bool(form, "clips_enabled"),
                clips_channel=clips_channel,
                clips_max_mb=clamp_clips_max_mb(form.get("clips_max_mb")),
                clips_auto_attach=form_bool(form, "clips_auto_attach"),
                rotation_hour=max(0, min(form_int(form, "rotation_hour", 10) or 0, 23)))
        sync_roles = False
        if "roles_form" in form:  # rôles de rang
            mapping = logic.normalize_role_map({t: form.get(f"role_{t}") for t in logic.TIERS})
            if len(set(mapping.values())) != len(mapping):
                flash(request, _("Un même rôle est associé à plusieurs paliers : choisis un rôle différent par palier."),
                      "error")
                return redirect(BASE + "#roles")
            before = await module.get_config()
            changes.update(rank_roles=mapping, rank_roles_enabled=form_bool(form, "rank_roles_enabled"))
            sync_roles = changes["rank_roles_enabled"] and (
                not before.get("rank_roles_enabled") or logic.normalize_role_map(before.get("rank_roles")) != mapping)
        await module.update_config(
            **changes, recap_channel=channel, live_channel=live_channel, recaps_enabled=form_bool(form, "recaps_enabled"),
            live_enabled=form_bool(form, "live_enabled"), rank_changes_enabled=form_bool(form, "rank_changes_enabled"),
            weekly_enabled=form_bool(form, "weekly_enabled"),
            evening_recap_enabled=form_bool(form, "evening_recap_enabled"),
            weekly_recap_enabled=form_bool(form, "weekly_recap_enabled"),
            weekly_recap_hour=max(0, min(form_int(form, "weekly_recap_hour", 10) or 0, 23)),
            weekly_hour=max(0, min(form_int(form, "weekly_hour", 18) or 0, 23)),
            feats_enabled=form_bool(form, "feats_enabled"),
            feat_kinds={k: form_bool(form, f"feat_{k}") for k in logic.FEATS},
            bets_enabled=form_bool(form, "bets_enabled"),
            bets_window_minutes=max(1, min(form_int(form, "bets_window_minutes", 5) or 5, 60)),
            bets_min=max(1, form_int(form, "bets_min", 10) or 10),
            bets_max=max(max(1, form_int(form, "bets_min", 10) or 10), form_int(form, "bets_max", 500) or 500),
            bets_block_players=form_bool(form, "bets_block_players"),
            bets_odds_mode="ranks" if form.get("bets_odds_mode") == "ranks" else "fixed",
            bets_odds=_odds(form.get("bets_odds")),
            duo_channel=str(form.get("duo_channel") or "").strip() if str(form.get("duo_channel") or "").strip().isdigit() else "",
        )
        await core.db.audit("lol_tracking", f"salon {channel or '—'}")
        n = await module.sync_all_roles() if sync_roles and core.connected else 0
        flash(request, _("Suivi et annonces enregistrés.") + (_(" %(n)s membre(s) mis à jour.", n=n) if n else ""))
        return redirect(BASE + "#suivi")

    # --- membres ----------------------------------------------------------------------------------
    @router.post("/link")
    async def link(request: Request):
        form = await request.form()
        uid = str(form.get("user_id") or "").strip().strip("<@!>")
        riot_id = str(form.get("riot_id") or "")
        dest = _back(form.get("next"))
        if not uid.isdigit():
            flash(request, _("Choisis un membre (ou saisis son identifiant Discord)."), "error")
            return redirect(dest)
        guild = core.guild()
        member = guild.get_member(int(uid)) if guild else None
        try:
            row = await module.link(uid, riot_id, member=member, display_name=str(form.get("display_name") or ""),
                                    by=_("tableau de bord"), label=str(form.get("label") or "") or None)
        except Exception as exc:  # noqa: BLE001
            flash(request, _("Liaison impossible : %(error_text)s", error_text=error_text(exc)), "error")
            return redirect(dest)
        await core.db.audit("lol_link", f"{uid} → {row['game_name']}#{row['tag_line']}")
        flash(request, _("Compte %(game_name)s#%(tag_line)s lié.", game_name=row['game_name'], tag_line=row['tag_line']))
        return redirect(dest)

    @router.post("/member/{user_id}/unlink")
    async def unlink(request: Request, user_id: str):
        guild = core.guild()
        member = guild.get_member(int(user_id)) if guild and user_id.isdigit() else None
        n = await module.repo.count_accounts(user_id)
        if await module.unlink(user_id, member=member, by=_("tableau de bord")):
            await core.db.audit("lol_unlink", user_id)
            flash(request, _("Compte délié.") if n == 1 else _("Les %(n)s comptes du membre sont déliés.", n=n))
        else:
            flash(request, _("Membre introuvable."), "error")
        return redirect(BASE + "#membres")

    async def _own(puuid: str):
        return await module.repo.by_puuid(puuid)

    @router.post("/account/{puuid}/unlink")
    async def unlink_account(request: Request, puuid: str):
        form = await request.form()
        row = await _own(puuid)
        if not row:
            flash(request, _("Compte introuvable."), "error")
            return redirect(_back(form.get("next")))
        guild = core.guild()
        member = guild.get_member(int(row["user_id"])) if guild and str(row["user_id"]).isdigit() else None
        await module.unlink(row["user_id"], member=member, by=_("tableau de bord"), puuid=puuid)
        await core.db.audit("lol_unlink", f"{row['user_id']} → {row['game_name']}#{row['tag_line']}")
        flash(request, _("Compte %(game_name)s#%(tag_line)s délié.", game_name=row['game_name'], tag_line=row['tag_line']))
        if await module.repo.count_accounts(row["user_id"]) == 0:
            return redirect(BASE + "#membres")
        return redirect(_back(form.get("next")))

    @router.post("/account/{puuid}/main")
    async def main_account(request: Request, puuid: str):
        form = await request.form()
        row = await _own(puuid)
        if not row:
            flash(request, _("Compte introuvable."), "error")
        else:
            await module.set_main(row["user_id"], puuid)
            await core.db.audit("lol_main", f"{row['user_id']} → {row['game_name']}#{row['tag_line']}")
            flash(request, _("%(game_name)s#%(tag_line)s est le compte principal.", game_name=row['game_name'], tag_line=row['tag_line']))
        return redirect(_back(form.get("next")))

    @router.post("/member/{user_id}/unhide")
    async def unhide_member(request: Request, user_id: str):
        """Démasque un membre du site public (action explicite, jamais une bascule)."""
        form = await request.form()
        if not any(str(r["user_id"]) == user_id for r in await module.repo.all()):
            flash(request, _("Membre introuvable."), "error")
        elif user_id not in await module.repo.hidden_ids():
            flash(request, _("Ce membre n'est pas masqué."), "info")
        else:
            await module.repo.set_hidden(user_id, False)
            await core.db.audit("lol_unhide", user_id)
            flash(request, _("Membre de nouveau visible sur le site public."))
        return redirect(_back(form.get("next")))

    @router.post("/account/{puuid}/hide")
    async def hide_account(request: Request, puuid: str):
        form = await request.form()
        row = await _own(puuid)
        if not row:
            flash(request, _("Compte introuvable."), "error")
        else:
            hidden = await module.toggle_private(row["user_id"], puuid)
            flash(request, f"{row['game_name']}#{row['tag_line']} : "
                           f"{_("masqué du") if hidden else _("visible sur le")} site public.")
        return redirect(_back(form.get("next")))

    @router.post("/account/{puuid}/label")
    async def label_account(request: Request, puuid: str):
        form = await request.form()
        row = await _own(puuid)
        if not row or not await module.set_label(row["user_id"], puuid, str(form.get("label") or "")):
            flash(request, _("Compte introuvable."), "error")
        else:
            flash(request, _("Étiquette enregistrée."))
        return redirect(_back(form.get("next")))

    @router.post("/account/{puuid}/refresh")
    async def refresh_account(request: Request, puuid: str):
        form = await request.form()
        dest = _back(form.get("next"))
        row = await _own(puuid)
        if not row:
            flash(request, _("Compte introuvable."), "error")
            return redirect(dest)
        try:
            summ = await module.riot.summoner(row["puuid"], row["platform"])
            if summ:
                await module.repo.update_account(puuid, summoner_level=summ.get("summonerLevel"),
                                                 profile_icon=summ.get("profileIconId"))
            await module.refresh_rank(row)
            await module.sync_member_roles(row)
        except Exception as exc:  # noqa: BLE001
            flash(request, _("Mise à jour impossible : %(error_text)s", error_text=error_text(exc)), "error")
            return redirect(dest)
        new = await module.repo.by_puuid(puuid)
        flash(request, f"{new['game_name']}#{new['tag_line']} : "
                       f"{logic.format_rank(new.get('solo_tier'), new.get('solo_division'), new.get('solo_lp'))}.")
        return redirect(dest)

    @router.post("/account/{puuid}/repair")
    async def repair_account(request: Request, puuid: str):
        form = await request.form()
        dest = _back(form.get("next"))
        row = await _own(puuid)
        if not row:
            flash(request, _("Compte introuvable."), "error")
            return redirect(dest)
        new = await module.repair_account(row, force=True)
        cur = await module.repo.by_puuid(new or puuid)
        if new:
            flash(request, _("%(game_name)s#%(tag_line)s réparé : nouvel identifiant migré, aucune donnée perdue.", game_name=cur['game_name'], tag_line=cur['tag_line']))
        elif cur and cur.get("relink"):
            flash(request, _("%(game_name)s#%(tag_line)s : Riot ID introuvable, le membre doit re-lier le compte.", game_name=cur['game_name'], tag_line=cur['tag_line']),
                  "error")
        else:
            flash(request, _("Aucune réparation nécessaire (ou Riot indisponible : réessayez plus tard)."))
        return redirect(dest)

    @router.post("/backfill/toggle")
    async def backfill_toggle(request: Request):
        cfg = await module.get_config()
        on = not bool(cfg.get("backfill_enabled", True))
        await module.update_config(backfill_enabled=on)
        await core.db.audit("lol_settings", "rattrapage des parties " + ("repris" if on else "mis en pause"))
        flash(request, _("Rattrapage des parties repris.") if on else _("Rattrapage des parties mis en pause."))
        return redirect(BASE + "#maintenance")

    @router.post("/verify")
    async def verify_accounts(request: Request):
        res = await module.verify_all(manual=True)
        flash(request, _("Vérification : %(checked)s/%(total)s compte(s) testé(s), %(repaired)s réparé(s), %(relink)s à re-lier (%(status)s).", checked=res['checked'], total=res['total'], repaired=res['repaired'], relink=res['relink'], status=res['status']),
              "error" if res["relink"] else "info")
        return redirect(BASE + "#membres")

    @router.post("/member/{user_id}/refresh")
    async def refresh(request: Request, user_id: str):
        form = await request.form()
        dest = _back(form.get("next"))
        rows = await module.repo.accounts(user_id)
        if not rows:
            flash(request, _("Membre introuvable."), "error")
            return redirect(dest)
        try:
            for row in rows:
                summ = await module.riot.summoner(row["puuid"], row["platform"])
                if summ:
                    await module.repo.update_account(row["puuid"], summoner_level=summ.get("summonerLevel"),
                                                     profile_icon=summ.get("profileIconId"))
                await module.refresh_rank(row)
            await module.sync_member_roles(rows[0])
        except Exception as exc:  # noqa: BLE001
            flash(request, _("Mise à jour impossible : %(error_text)s", error_text=error_text(exc)), "error")
            return redirect(dest)
        new = await module.repo.get(user_id)
        flash(request, f"{new.get('display_name') or new['game_name']} : "
                       f"{logic.format_rank(new.get('solo_tier'), new.get('solo_division'), new.get('solo_lp'))}.")
        return redirect(dest)

    @router.post("/member/{user_id}/notify")
    async def notify(request: Request, user_id: str):
        form = await request.form()
        row = await module.repo.get(user_id)
        if not row:
            flash(request, _("Membre introuvable."), "error")
        else:
            await module.set_notify(user_id, not row.get("notify"))
            who = row.get("display_name") or row["game_name"]
            flash(request, _("Récaps coupés pour %(name)s.", name=who) if row.get("notify") else _("Récaps activés pour %(name)s.", name=who))
        return redirect(_back(form.get("next")))

    @router.post("/accounts/settings")
    async def accounts_settings(request: Request):
        form = await request.form()
        await module.update_config(
            max_accounts=max(1, min(form_int(form, "max_accounts", 5) or 5, 10)),
            announce_all_accounts=form_bool(form, "announce_all_accounts"),
            aggregate_accounts=form_bool(form, "aggregate_accounts"),
            rank_role_source="best" if form.get("rank_role_source") == "best" else "main",
            leaderboard_source="best" if form.get("leaderboard_source") == "best" else "main")
        await core.db.audit("lol_accounts_settings", "options des comptes multiples")
        n = await module.sync_all_roles() if core.connected else 0
        flash(request, _("Options des comptes enregistrées.") + (_(" %(n)s membre(s) mis à jour.", n=n) if n else ""))
        return redirect(BASE + "#membres")

    # --- rechargement de l'historique ------------------------------------------------------------
    @router.post("/reload")
    async def reload_start(request: Request):
        form = await request.form()
        uid = str(form.get("user_id") or "").strip()
        uid = uid if uid.isdigit() else None
        if module.start_reload(uid, fresh=form_bool(form, "fresh")):
            await core.db.audit("lol_reload", uid or "tous les membres")
            flash(request, _("Rechargement de l'historique lancé : aucune annonce ne sera publiée."))
        else:
            flash(request, _("Un rechargement est déjà en cours."), "error")
        return redirect(_back(form.get("next"), BASE + "#historique"))

    @router.post("/reload/stop")
    async def reload_stop(request: Request):
        flash(request, _("Arrêt demandé : le rechargement s'arrête après la partie en cours, reprise possible.")
              if module.stop_reload() else _("Aucun rechargement en cours."))
        return redirect(BASE + "#historique")

    @router.post("/import")
    async def import_start(request: Request):
        form = await request.form()
        uid = str(form.get("user_id") or "").strip()
        uid = uid if uid.isdigit() else None
        n = module.clamp_import(form.get("count") or module.IMPORT_DEFAULT)
        if module.start_import(uid, n):
            await core.db.audit("lol_import", f"{uid or 'tous les membres'} ({n} parties)")
            flash(request, _("Importation de l'historique lancée : aucune annonce ne sera publiée."))
        else:
            flash(request, _("Une importation est déjà en cours."), "error")
        return redirect(_back(form.get("next"), BASE + "#historique"))

    @router.post("/import/stop")
    async def import_stop(request: Request):
        flash(request, _("Arrêt demandé : l'importation s'arrête après la partie en cours, reprise possible.")
              if module.stop_import() else _("Aucune importation en cours."))
        return redirect(BASE + "#historique")

    @router.get("/import/status")
    async def import_status(request: Request):
        return JSONResponse(module.import_progress())

    @router.get("/reload/status")
    async def reload_status(request: Request):
        return JSONResponse(await module.reload_progress())

    # --- équilibreur ------------------------------------------------------------------------------
    @router.get("/balance")
    async def balance_get(request: Request):
        return redirect(BASE + "#equilibreur")

    @router.post("/balance")
    async def balance(request: Request):
        form = await request.form()
        cfg = await module.get_config()
        selected = [u for u in form.getlist("players") if str(u).isdigit()]
        names = {r["user_id"]: r.get("display_name") or r["game_name"] for r in await module.repo.mains()}
        players = await module.team_players([(u, names.get(u, u)) for u in selected])
        extra_text = str(form.get("extra") or "")[:2000]
        extra, errors = logic.parse_extra_players(extra_text, int(cfg.get("unranked_value") or 1200))
        players += extra
        variant = max(0, form_int(form, "variant", 0) or 0)
        result: dict[str, Any] = {"selected": selected, "extra": extra_text, "errors": errors, "count": len(players)}
        try:
            sols = await module.balance(players)
            variant %= len(sols)
            sol = sols[variant]
            for team in ("blue", "red"):
                for p in sol[team]:
                    p.setdefault("label", logic.value_to_rank_label(p["value"]))
            result.update(solution=sol, variant=variant, total=len(sols),
                          blue_label=logic.value_to_rank_label(sol["blue_avg"]),
                          red_label=logic.value_to_rank_label(sol["red_avg"]))
        except logic.BalanceError as exc:
            result["error"] = str(exc)
        return render(request, "lol/index.html", **await _context(module, balance=result))

    # --- ligue interne -----------------------------------------------------------------------------
    @router.post("/league/settings")
    async def league_settings(request: Request):
        form = await request.form()
        channel = str(form.get("league_channel") or "").strip()
        role = str(form.get("league_champion_role") or "").strip()
        if (channel and not channel.isdigit()) or (role and not role.isdigit()):
            flash(request, _("Salon ou rôle invalide."), "error")
            return redirect(BASE + "#ligue")
        try:
            factor = max(0.0, min(1.0, float(str(form.get("league_reset_factor") or "0.5").replace(",", "."))))
        except ValueError:
            factor = elo.DEFAULT_RESET_FACTOR
        changes: dict[str, Any] = {}
        if "balance_form" in form:  # réglages de l'équilibreur, dans le même formulaire
            changes = dict(
                unranked_value=max(0, min(form_int(form, "unranked_value", logic.DEFAULT_UNRANKED_VALUE)
                                          or logic.DEFAULT_UNRANKED_VALUE, 4000)),
                use_roles=form_bool(form, "use_roles"),
                role_weight=max(0, min(form_int(form, "role_weight", 150) or 0, 1000)),
                team_voice_blue=str(form.get("team_voice_blue") or "").strip()[:25],
                team_voice_red=str(form.get("team_voice_red") or "").strip()[:25])
        await module.update_config(
            **changes,
            league_enabled=form_bool(form, "league_enabled"),
            league_start="rank" if form.get("league_start") == "rank" else "fixed",
            league_k=max(1, min(form_int(form, "league_k", elo.DEFAULT_K) or elo.DEFAULT_K, 200)),
            league_k_new=max(1, min(form_int(form, "league_k_new", elo.DEFAULT_K_NEW) or elo.DEFAULT_K_NEW, 200)),
            league_provisional=max(0, min(form_int(form, "league_provisional", 5) or 0, 50)),
            league_reset_factor=factor, league_balance=form_bool(form, "league_balance"),
            league_min_games=max(0, min(form_int(form, "league_min_games", 3) or 0, 50)),
            league_channel=channel, league_champion_role=role,
        )
        await core.db.audit("lol_league", "réglages de la ligue interne")
        flash(request, _("Réglages de la ligue enregistrés."))
        return redirect(BASE + "#ligue-reglages")

    @router.post("/league/{match_id}/result")
    async def league_result(request: Request, match_id: int):
        form = await request.form()
        winner = str(form.get("winner") or "")
        try:
            m = await module.record_result(match_id, winner, by=_("tableau de bord"), source="web")
        except Exception as exc:  # noqa: BLE001
            flash(request, _("Résultat impossible : %(error_text)s", error_text=error_text(exc)), "error")
            return redirect(BASE + "#ligue")
        await core.db.audit("lol_league_result", f"partie {match_id} : {winner}")
        if winner != "cancel" and core.connected:
            await module.announce_result(m)
        flash(request, _("Partie annulée.") if winner == "cancel" else _("Résultat de la partie n° %(match_id)s enregistré.", match_id=match_id))
        return redirect(BASE + "#ligue")

    @router.post("/league/{match_id}/cancel")
    async def league_cancel(request: Request, match_id: int):
        try:
            await module.cancel_result(match_id, by=_("tableau de bord"))
        except Exception as exc:  # noqa: BLE001
            flash(request, _("Annulation impossible : %(error_text)s", error_text=error_text(exc)), "error")
            return redirect(BASE + "#ligue")
        await core.db.audit("lol_league_cancel", f"partie {match_id}")
        flash(request, _("Match n° %(match_id)s annulé, classement recalculé.", match_id=match_id))
        return redirect(BASE + "#ligue")

    # --- défis hebdomadaires -------------------------------------------------------------------------------
    @router.post("/challenges/settings")
    async def challenges_settings(request: Request):
        form = await request.form()
        channel = str(form.get("challenge_channel") or "").strip()
        if channel and not channel.isdigit():
            flash(request, _("Salon invalide."), "error")
            return redirect(BASE + "#defis")
        mode = str(form.get("challenges_enabled") or "auto")
        changes: dict[str, Any] = dict(
            challenges_enabled={"on": True, "off": False}.get(mode),
            challenge_channel=channel, challenges_announce=form_bool(form, "challenges_announce"))
        for key, default in (("challenge_reward_easy", 50), ("challenge_reward_medium", 100),
                             ("challenge_reward_hard", 200), ("challenge_bonus", 150)):
            changes[key] = max(0, min(form_int(form, key, default) or 0, 100000))
        await module.update_config(**changes)
        await core.db.audit("lol_challenges", "réglages des défis hebdomadaires")
        flash(request, _("Réglages des défis enregistrés (les récompenses s'appliquent aux prochains tirages)."))
        return redirect(BASE + "#defis-reglages")

    async def _draw(request: Request, redraw: bool):
        try:
            week = await module.draw_week(redraw=redraw)
        except ChallengeError as exc:
            flash(request, str(exc), "error")
            return redirect(BASE + "#defis")
        await core.db.audit("lol_challenges", "relance du tirage" if redraw else "tirage forcé")
        if core.connected and await module.challenges_on():
            await module.announce_launch(week)
        flash(request, _("Défis de la semaine relancés.") if redraw else _("Défis de la semaine tirés."))
        return redirect(BASE + "#defis")

    @router.post("/challenges/draw")
    async def challenges_draw(request: Request):
        return await _draw(request, False)

    @router.post("/challenges/redraw")
    async def challenges_redraw(request: Request):
        return await _draw(request, True)

    # --- actus : rotation, patch, Clash ---------------------------------------------------------------------
    @router.post("/clips/import")
    async def import_clips(request: Request):
        if not core.connected:
            flash(request, _("Le bot n'est pas connecté à Discord."), "error")
            return redirect(BASE + "#clips-admin")
        form = await request.form()
        ref = str(form.get("message_ref") or "").strip()
        try:
            res = await module.import_clips_history(message_ref=ref)
        except Exception as exc:  # noqa: BLE001
            flash(request, _("Import impossible : %(error_text)s", error_text=error_text(exc)), "error")
            return redirect(BASE + "#clips-admin")
        msg, level = format_import_summary(res)
        await core.db.audit(
            "lol_clip",
            f"import {res['imported']}/{res['scanned']}"
            f" (auto={res.get('auto_attached', 0)}, trop_gros={res['too_large']}, non_lies={res['unlinked']}, deja={res['already_saved']}, echecs={res['failed']})",
        )
        flash(request, msg, level)
        return redirect(BASE + "#clips-admin")

    @router.post("/clips/{clip_id}/attach")
    async def attach_clip(request: Request, clip_id: int):
        form = await request.form()
        match_id = str(form.get("match_id") or "").strip()
        clip = await module.clip_get(clip_id)
        if not clip:
            flash(request, _("Clip introuvable."), "error")
            return redirect(BASE + "#clips-admin")
        if not match_id or not await core.db.fetchone("SELECT 1 AS x FROM lol_matches WHERE match_id = ?", (match_id,)):
            flash(request, _("Partie introuvable."), "error")
            return redirect(BASE + "#clips-admin")
        await module.clip_attach(clip_id, match_id)
        await core.db.audit("lol_clip", f"association #{clip_id} -> {match_id}")
        flash(request, _("Clip associé à la partie."))
        return redirect(BASE + "#clips-admin")

    @router.post("/clips/{clip_id}/delete")
    async def delete_clip(request: Request, clip_id: int):
        if await module.clip_delete(clip_id):
            await core.db.audit("lol_clip", f"suppression #{clip_id}")
            flash(request, _("Clip supprimé."))
        else:
            flash(request, _("Clip introuvable."), "error")
        return redirect(BASE + "#clips-admin")

    @router.post("/news/publish/{kind}")
    async def news_publish(request: Request, kind: str):
        from .news import KINDS, NewsError
        if kind not in KINDS:
            flash(request, _("Type d'actu inconnu."), "error")
            return redirect(BASE + "#actus")
        if not core.connected:
            flash(request, _("Le bot n'est pas connecté à Discord."), "error")
            return redirect(BASE + "#actus")
        try:
            msg = await module.publish_now(kind)
        except NewsError as exc:
            flash(request, str(exc), "error")
            return redirect(BASE + "#actus")
        except Exception as exc:  # noqa: BLE001
            flash(request, _("Publication impossible : %(error_text)s", error_text=error_text(exc)), "error")
            return redirect(BASE + "#actus")
        await core.db.audit("lol_news", f"publication de test : {kind}")
        flash(request, msg)
        return redirect(BASE + "#actus")

    return router


def _odds(value) -> float:
    try:
        return round(min(10.0, max(1.01, float(str(value or "1.9").replace(",", ".")))), 2)
    except ValueError:
        return 1.9
