"""Pages web du module Économie : tableau de bord à onglets (connexion requise) et classement public."""
from __future__ import annotations

import time
from datetime import datetime
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

from babel.dates import format_datetime
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from discordiabot.i18n import _, current_locale, ngettext, pgettext
from discordiabot.web.deps import flash, form_bool, form_int, redirect, render

from . import logic

if TYPE_CHECKING:
    from .module import EconomyModule

BASE = "/modules/economy"
PUBLIC_BASE = "/public/economy"
PER_PAGE = 25
MAX_QUESTIONS = 200


def ago(ts: float, now: float) -> str:
    """Durée relative traduite : « à l'instant », « il y a 5 min »…"""
    s = max(0, int(now - float(ts)))
    if s < 60:
        return _("à l'instant")
    if s < 3600:
        return _("il y a %(n)s min", n=s // 60)
    if s < 86400:
        return _("il y a %(n)s h", n=s // 3600)
    return _("il y a %(n)s j", n=s // 86400)


def fmt_dt(ts: float, tz: Any, short: bool = False) -> str:
    """Horodatage dans la langue courante : « 30/11/2026 21:05 » (ou « 30/11 à 21:05 » si ``short``)."""
    d = datetime.fromtimestamp(float(ts), tz)
    pattern = (pgettext("motif de date Babel", "dd/MM 'à' HH:mm") if short
               else pgettext("motif de date Babel", "dd/MM/yyyy HH:mm"))
    try:
        return format_datetime(d, pattern, locale=current_locale().replace("-", "_"))
    except Exception:
        return d.strftime("%d/%m/%Y %H:%M")


def _initial(name: str | None) -> str:
    return (name or "?")[:1].upper()


def _decorate_tx(rows: list[dict[str, Any]], module: "EconomyModule", now: float) -> list[dict[str, Any]]:
    for t in rows:
        t["label"] = logic.reason_label(t["reason"])
        t["when"] = ago(t["ts"], now)
        t["date"] = fmt_dt(t["ts"], module.tz)
        t["initial"] = _initial(t.get("username"))
    return rows


def _stub(uid: str, name: str = "") -> SimpleNamespace:
    return SimpleNamespace(id=int(uid), bot=False, display_name=name or uid, name=name or uid, mention=f"<@{uid}>",
                           roles=[], guild=None, display_avatar=SimpleNamespace(url=None))


def _member_for(module: "EconomyModule", uid: str, name: str = "") -> Any:
    guild = module.core.guild()
    member = guild.get_member(int(uid)) if guild is not None else None
    return member or _stub(uid, name)


async def _index_context(module: "EconomyModule", q: str = "", page: int = 1, member: str = "") -> dict[str, Any]:
    core = module.core
    cfg = await module.get_config()
    now = time.time()
    repo = module.repo
    roles = core.roles()
    role_names = {r["id"]: r["name"] for r in roles}
    items = await repo.items()
    sales = await repo.sales()
    levels_present = "levels" in core.modules
    levels_on = await module.levels_module() is not None
    for it in items:
        it["sold"] = sales.get(int(it["id"]), 0)
        it["role_name"] = role_names.get(str(it["role_id"]), str(it["role_id"]) or "")
        it["required_name"] = role_names.get(str(it["required_role"]), str(it["required_role"]) or "")
        it["kind_label"] = str(logic.ITEM_KINDS.get(it["kind"], it["kind"]))
        it["mult_label"] = logic.fmt_decimal(it["xp_multiplier"])
    search = (q or "").strip()[:100]
    total = await repo.count(search)
    pages = max(1, -(-total // PER_PAGE))
    page = min(max(1, page), pages)
    rows = await repo.top(PER_PAGE, (page - 1) * PER_PAGE, search)
    for i, r in enumerate(rows, start=(page - 1) * PER_PAGE + 1):
        r["rank"] = i if not search else await repo.rank(r["user_id"])
        r["initial"] = _initial(r.get("username"))
    top10 = await repo.top(10)
    for i, r in enumerate(top10, start=1):
        r["rank"], r["initial"] = i, _initial(r.get("username"))
    selected = None
    if member and member.isdigit():
        w = await repo.wallet(member)
        selected = {"user_id": member, "wallet": w, "rank": await repo.rank(member),
                    "history": _decorate_tx(await repo.transactions(50, member), module, now),
                    "inventory": [dict(p, expires_label=fmt_dt(p["expires_at"], module.tz, short=True)
                                       if p["expires_at"] else "")
                                  for p in await repo.inventory(member)],
                    "name": (w or {}).get("username") or member, "initial": _initial((w or {}).get("username"))}
    questions = logic.normalize_questions(cfg["quiz"].get("questions"))
    custom_bank = bool(questions)
    if not questions:
        questions = logic.builtin_questions()
    today = await module.quiz_today(now=now)
    flows = await repo.earned_by_reason(now - 7 * 86400)
    for f in flows:
        f["label"] = logic.reason_label(f["reason"])
    return dict(
        module=module, enabled=await module.is_enabled(), cfg=cfg, roles=roles, channels=core.text_channels(),
        connected=core.connected, items=items, kinds={k: str(v) for k, v in logic.ITEM_KINDS.items()}, games={k: str(v) for k, v in logic.GAMES.items()},
        levels_present=levels_present, levels_on=levels_on,
        stats=await repo.stats(now - 7 * 86400), top10=top10,
        recent=_decorate_tx(await repo.transactions(15), module, now), flows=flows,
        sim=logic.simulate_day(cfg), paytable=[(c, logic.fmt_mult2(m)) for c, m in logic.slot_paytable(logic.edge_fraction(cfg["games"]))],
        rows=rows, total=total, page=page, pages=pages, q=search, selected=selected,
        questions=questions, custom_bank=custom_bank, today_index=today[1] if today else None,
        public_base=PUBLIC_BASE, channel_names={c["id"]: c["name"] for c in core.text_channels()},
        bot_commands=logic.BOT_COMMANDS_CHANNEL,
    )


def _clamp(form: Any, key: str, lo: int, hi: int, default: int) -> int:
    return logic.clamp_int(form.get(key), lo, hi, default)


def item_from_form(form: Any) -> tuple[dict[str, Any] | None, str]:
    """Valide un article de boutique. Renvoie (données, erreur)."""
    name = str(form.get("name") or "").strip()[:80]
    kind = str(form.get("kind") or "role")
    if not name:
        return None, _("Donnez un nom à l'article.")
    if kind not in logic.ITEM_KINDS:
        return None, _("Type d'article inconnu.")
    role_id = (logic.parse_id_list([form.get("role_id") or ""]) or [""])[0]
    if kind in ("role", "temp_role", "color") and not role_id:
        return None, _("Choisissez le rôle donné par cet article.")
    stock_raw = str(form.get("stock") or "").strip()
    stock = logic.clamp_int(stock_raw, 0, 1_000_000, 0) if stock_raw else None
    mult = 1.5
    try:
        mult = max(1.1, min(5.0, float(str(form.get("xp_multiplier") or "1.5").replace(",", "."))))
    except ValueError:
        pass
    data = {
        "name": name,
        "description": str(form.get("description") or "").strip()[:300],
        "kind": kind,
        "price": _clamp(form, "price", 0, logic.MAX_AMOUNT, 0),
        "role_id": role_id if kind in ("role", "temp_role", "color") else "",
        "duration_days": _clamp(form, "duration_days", 1, 365, 7),
        "duration_hours": _clamp(form, "duration_hours", 1, 720, 24),
        "xp_multiplier": round(mult, 2),
        "stock": stock,
        "per_member_limit": _clamp(form, "per_member_limit", 0, 1000, 0),
        "required_role": (logic.parse_id_list([form.get("required_role") or ""]) or [""])[0],
        "enabled": 1 if form_bool(form, "enabled") else 0,
        "position": _clamp(form, "position", 0, 1000, 0),
        "emoji": str(form.get("emoji") or "").strip()[:32],
    }
    return data, ""


def questions_from_form(form: Any) -> list[dict[str, Any]]:
    texts = form.getlist("q_text")
    cols = [form.getlist(f"q_c{i}") for i in range(4)]
    answers = form.getlist("q_answer")
    raw = []
    for i, text in enumerate(texts[:MAX_QUESTIONS]):
        choices = [cols[c][i] if i < len(cols[c]) else "" for c in range(4)]
        ans = logic.clamp_int(answers[i] if i < len(answers) else 0, 0, 3, 0)
        # l'index de réponse pointe vers les colonnes remplies : on le recale si des colonnes vides précèdent
        filled = [(j, c.strip()) for j, c in enumerate(choices) if c.strip()]
        idx = next((k for k, (j, _) in enumerate(filled) if j == ans), -1)
        raw.append({"q": text, "choices": [c for _, c in filled], "answer": idx})
    return logic.normalize_questions(raw)


def _apply_quiz(form: Any, cfg: dict[str, Any]) -> str:
    """Reporte le défi du jour du formulaire dans ``cfg``. Renvoie un message d'erreur, ou une chaîne vide."""
    quiz = dict(cfg["quiz"])
    quiz.update(enabled=form_bool(form, "quiz_enabled"), reward=_clamp(form, "quiz_reward", 0, 1_000_000, 150),
                mode="all" if form.get("quiz_mode") == "all" else "first")
    questions = questions_from_form(form)
    if not questions:
        return _("Il faut au moins une question complète (texte, deux choix et la bonne réponse).")
    # une banque affichée telle quelle reste la banque intégrée : elle suivra ses mises à jour
    if quiz.get("questions") or questions != logic.builtin_questions():
        quiz["questions"] = questions
    cfg["quiz"] = quiz
    return ""


def build_router(module: "EconomyModule") -> APIRouter:
    router = APIRouter()

    @router.get("")
    async def index(request: Request, q: str = "", page: int = 1, member: str = ""):
        ctx = await _index_context(module, q, page, member)
        return render(request, "economy/index.html", **ctx)

    @router.post("/settings/gains")
    async def save_gains(request: Request):
        form = await request.form()
        cfg = await module.get_config()
        lo, hi = _clamp(form, "msg_min", 0, 1000, 1), _clamp(form, "msg_max", 0, 1000, 3)
        wlo, whi = _clamp(form, "work_min", 0, 100_000, 60), _clamp(form, "work_max", 0, 100_000, 140)
        cfg.update(
            currency_name=str(form.get("currency_name") or "").strip()[:32] or "Pièces",  # i18n: ok (valeur par défaut enregistrée)
            currency_symbol=str(form.get("currency_symbol") or "").strip()[:16] or "🪙",
            message={"enabled": form_bool(form, "msg_enabled"), "min": min(lo, hi), "max": max(lo, hi),
                     "cooldown": _clamp(form, "msg_cooldown", 0, 86_400, 60),
                     "excluded_channels": logic.parse_id_list(form.getlist("msg_excluded"))},
            voice={"enabled": form_bool(form, "voice_enabled"), "per_minute": _clamp(form, "voice_per_minute", 0, 1000, 1)},
            daily={"enabled": form_bool(form, "daily_enabled"), "base": _clamp(form, "daily_base", 0, 1_000_000, 100),
                   "streak_step": _clamp(form, "daily_step", 0, 100_000, 20),
                   "streak_max_days": _clamp(form, "daily_max", 1, 365, 7)},
            work={"enabled": form_bool(form, "work_enabled"), "min": min(wlo, whi), "max": max(wlo, whi),
                  "cooldown_hours": _clamp(form, "work_cooldown", 1, 168, 4)},
            levelup={"enabled": form_bool(form, "levelup_enabled"),
                     "per_level": _clamp(form, "levelup_per_level", 0, 1_000_000, 50)},
            pay={"enabled": form_bool(form, "pay_enabled"), "tax_percent": _clamp(form, "pay_tax", 0, 50, 0),
                 "min_account_days": _clamp(form, "pay_min_days", 0, 3650, 7),
                 "daily_cap": _clamp(form, "pay_cap", 0, logic.MAX_AMOUNT, 5000)},
            staff_channel=(logic.parse_id_list([form.get("staff_channel") or ""]) or [""])[0],
            big_win=_clamp(form, "big_win", 0, logic.MAX_AMOUNT, 1000),
            public_enabled=form_bool(form, "public_enabled"),
            transactions_retention_days=_clamp(form, "tx_retention", 0, 3650, 0),
        )
        await module.set_config(cfg)
        await module.core.db.audit("economy_settings", "gains")
        flash(request, _("Réglages des gains enregistrés."))
        return redirect(BASE + "#gains")

    @router.post("/settings/games")
    async def save_games(request: Request):
        form = await request.form()
        cfg = await module.get_config()
        games = dict(cfg["games"])
        games["house_edge"] = _clamp(form, "house_edge", 0, 20, 3)
        games["channels"] = logic.parse_id_list(form.getlist("game_channels"))
        for key in logic.GAMES:
            lo = _clamp(form, f"{key}_min", 1, logic.MAX_AMOUNT, 10)
            hi = _clamp(form, f"{key}_max", 1, logic.MAX_AMOUNT, 500)
            games[key] = {"enabled": form_bool(form, f"{key}_enabled"), "min_bet": min(lo, hi), "max_bet": max(lo, hi),
                          "cooldown": _clamp(form, f"{key}_cooldown", 0, 86_400, 10)}
        cfg["games"] = games
        if form.get("quiz_form"):  # défi du jour enregistré avec les mini-jeux
            error = _apply_quiz(form, cfg)
            if error:
                flash(request, error, "error")
                return redirect(BASE + "#questions")
        await module.set_config(cfg)
        await module.core.db.audit("economy_settings", "games")
        flash(request, _("Jeux et défis enregistrés.") if form.get("quiz_form") else _("Réglages des mini-jeux enregistrés."))
        return redirect(BASE + "#jeux")

    @router.post("/shop/save")
    async def save_item(request: Request):
        form = await request.form()
        data, error = item_from_form(form)
        if data is None:
            flash(request, error, "error")
            return redirect(BASE + "#boutique")
        item_id = form_int(form, "item_id", 0) or None
        if item_id and await module.repo.item(item_id) is None:
            flash(request, _("Article introuvable."), "error")
            return redirect(BASE + "#boutique")
        saved = await module.repo.save_item(data, item_id)
        await module.core.db.audit("economy_shop", f"{'edit' if item_id else 'add'} {saved} {data['name']}")
        flash(request, (_("Article « %(name)s » modifié.", name=data["name"]) if item_id
                        else _("Article « %(name)s » ajouté.", name=data["name"])))
        return redirect(BASE + "#boutique")

    @router.post("/shop/{item_id}/toggle")
    async def toggle_item(request: Request, item_id: int):
        item = await module.repo.item(item_id)
        if item:
            await module.repo.save_item({"enabled": 0 if item["enabled"] else 1}, item_id)
            flash(request, (_("« %(name)s » retiré de la vente.", name=item["name"]) if item["enabled"]
                            else _("« %(name)s » remis en vente.", name=item["name"])))
        return redirect(BASE + "#boutique")

    @router.post("/shop/{item_id}/delete")
    async def delete_item(request: Request, item_id: int):
        item = await module.repo.item(item_id)
        if item:
            await module.repo.delete_item(item_id)
            await module.core.db.audit("economy_shop", f"delete {item_id} {item['name']}")
            flash(request, _("Article « %(name)s » supprimé. Les achats déjà faits restent valables.", name=item["name"]))
        return redirect(BASE + "#boutique")

    @router.post("/quiz")
    async def save_quiz(request: Request):
        form = await request.form()
        cfg = await module.get_config()
        if form.get("restore") == "1":
            cfg["quiz"] = dict(cfg["quiz"], questions=[])
            msg = _("Banque de questions intégrée restaurée.")
        else:
            error = _apply_quiz(form, cfg)
            if error:
                flash(request, error, "error")
                return redirect(BASE + "#questions")
            n = len(logic.normalize_questions(cfg["quiz"]["questions"]) or logic.builtin_questions())
            msg = ngettext("Défis enregistrés : %(n)s question.", "Défis enregistrés : %(n)s questions.", n)
        await module.set_config(cfg)
        flash(request, msg)
        return redirect(BASE + "#questions")

    @router.post("/member/{user_id}/adjust")
    async def adjust(request: Request, user_id: str):
        form = await request.form()
        if not user_id.isdigit():
            flash(request, _("Identifiant de membre invalide."), "error")
            return redirect(BASE + "#membres")
        action = str(form.get("action") or "")
        if action not in ("donner", "retirer", "definir"):
            flash(request, _("Action inconnue."), "error")
            return redirect(BASE + f"?member={user_id}#membres")
        amount = _clamp(form, "amount", 0, logic.MAX_AMOUNT, 0)
        w = await module.repo.wallet(user_id)
        member = _member_for(module, user_id, (w or {}).get("username") or "")
        old, new = await module.admin_adjust(action, member, amount)
        await module.core.db.audit("economy_adjust", f"{user_id} {action} {amount}")
        cfg = await module.get_config()
        flash(request, _("Solde de %(name)s : %(old)s → %(new)s.", name=(w or {}).get("username") or user_id,
                         old=logic.money(old, cfg), new=logic.money(new, cfg)))
        return redirect(BASE + f"?member={user_id}#membres")

    return router


def build_public_router(module: "EconomyModule") -> APIRouter:
    router = APIRouter()

    @router.get("")
    async def public_board(request: Request):
        cfg = await module.get_config()
        if not cfg.get("public_enabled"):
            return HTMLResponse("<!doctype html><meta charset=utf-8><title>%s</title><p>%s</p>"
                                % (_("Introuvable"), _("Page indisponible.")), status_code=404)
        rows = [r for r in await module.repo.top(50) if int(r["balance"]) > 0]
        for i, r in enumerate(rows, start=1):
            r["rank"], r["initial"] = i, _initial(r.get("username"))
        stats = await module.repo.stats(time.time() - 7 * 86400)
        return render(request, "economy/public.html", module=module, cfg=cfg, rows=rows, stats=stats,
                      enabled=await module.is_enabled(), guild_name=module.core.community_name)

    return router
