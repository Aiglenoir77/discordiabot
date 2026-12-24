"""Progression du rang (historique quotidien, courbe SVG) et badges / succès. Fonctions pures, sans réseau."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from html import escape
from typing import Any, Iterable

from . import logic
from discordiabot.i18n import _, lazy_gettext

QUEUES = {"solo": "RANKED_SOLO_5x5", "flex": "RANKED_FLEX_SR"}
TIER_STEP = 400


# --- valeur numérique et historique ----------------------------------------------------------------
def rank_value(tier: str | None, division: str | None = None, lp: int | None = 0) -> int | None:
    """Valeur continue d'un rang : palier × 400 + division × 100 + LP (Fer IV 0 LP = 0). None si non classé."""
    return logic.rank_points(tier, division, lp)


def history_points(fields: dict[str, Any]) -> list[dict[str, Any]]:
    """Champs de rang (logic.rank_fields) → points à enregistrer (une entrée par file classée)."""
    out = []
    for q in QUEUES:
        tier = fields.get(f"{q}_tier")
        if not tier:
            continue
        out.append({"queue": q, "tier": tier, "division": fields.get(f"{q}_division"), "lp": fields.get(f"{q}_lp"),
                    "wins": fields.get(f"{q}_wins"), "losses": fields.get(f"{q}_losses")})
    return out


def point_value(p: dict[str, Any]) -> int | None:
    return rank_value(p.get("tier"), p.get("division"), p.get("lp"))


def season_start(today: str) -> str:
    """Début de la saison classée (approximation : 1er janvier de l'année en cours)."""
    return f"{today[:4]}-01-01"


def progressions(history: Iterable[dict[str, Any]], today: str, days: int = 7,
                 queue: str = "solo") -> list[dict[str, Any]]:
    """Plus grosses progressions sur `days` jours : dernier point − point de référence (dernier avant la
    fenêtre, sinon premier de la fenêtre). Trié par gain décroissant, gains > 0 seulement."""
    cutoff = (date.fromisoformat(today) - timedelta(days=days)).isoformat()
    per: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for p in history:
        if p.get("queue") == queue and point_value(p) is not None:
            per[str(p["user_id"])].append(p)
    out = []
    for uid, pts in per.items():
        pts.sort(key=lambda p: p["date"])
        before = [p for p in pts if p["date"] <= cutoff]
        inside = [p for p in pts if p["date"] > cutoff]
        if not inside:
            continue
        ref = before[-1] if before else inside[0]
        last = inside[-1]
        if ref is last:
            continue
        gain = point_value(last) - point_value(ref)
        if gain > 0:
            out.append({"user_id": uid, "gain": gain, "from": ref, "to": last})
    out.sort(key=lambda d: (-d["gain"], d["user_id"]))
    return out


# --- courbe SVG ------------------------------------------------------------------------------------
GOLD, GOLD_DIM, GOLD_HI, BLUE, MUTED = "#c8aa6e", "#785a28", "#f0e6d2", "#0ac8b9", "#a09b8c"


def rank_curve_svg(points: list[dict[str, Any]], width: int = 640, height: int = 220) -> str:
    """Courbe de rang (points {date, tier, division, lp}) en SVG autonome, style Hextech, paliers en repères.
    Chaîne vide s'il n'y a aucun point classé."""
    pts = sorted((p for p in points if point_value(p) is not None), key=lambda p: p["date"])
    if not pts:
        return ""
    vals = [point_value(p) for p in pts]
    lo = (min(vals) // TIER_STEP) * TIER_STEP
    hi = max(lo + TIER_STEP, -(-max(vals) // TIER_STEP) * TIER_STEP)
    if hi == max(vals) and hi - lo < 2 * TIER_STEP:
        hi += TIER_STEP
    pad_l, pad_r, pad_t, pad_b = 70, 14, 12, 24
    iw, ih = width - pad_l - pad_r, height - pad_t - pad_b
    d0 = date.fromisoformat(pts[0]["date"]).toordinal()
    span = max(1, date.fromisoformat(pts[-1]["date"]).toordinal() - d0)

    def x(p):
        if len(pts) == 1:
            return pad_l + iw / 2
        return pad_l + iw * (date.fromisoformat(p["date"]).toordinal() - d0) / span

    def y(v):
        return pad_t + ih * (1 - (v - lo) / (hi - lo))

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" class="rank-curve" '
             f'role="img" aria-label="{escape(_("Évolution du rang en solo/duo sur la saison"))}">',
             '<defs><linearGradient id="rc-fill" x1="0" y1="0" x2="0" y2="1">'
             f'<stop offset="0" stop-color="{BLUE}" stop-opacity=".35"/>'
             f'<stop offset="1" stop-color="{BLUE}" stop-opacity="0"/></linearGradient></defs>']
    for v in range(int(lo), int(hi) + 1, TIER_STEP):
        idx = v // TIER_STEP
        if idx >= len(logic.TIERS) or (idx > logic.TIERS.index("MASTER")):
            continue
        yy = y(v)
        parts.append(f'<line x1="{pad_l}" x2="{width - pad_r}" y1="{yy:.1f}" y2="{yy:.1f}" stroke="{GOLD_DIM}" '
                     f'stroke-width="1" stroke-dasharray="3 5"/>')
        label = escape(logic.tier_name(logic.TIERS[idx]))
        parts.append(f'<text x="{pad_l - 8}" y="{yy + 4:.1f}" text-anchor="end" font-size="11" fill="{GOLD}" '
                     f'font-family="Cinzel, serif">{label}</text>')
    coords = [(x(p), y(point_value(p))) for p in pts]
    line = " ".join(f"{cx:.1f},{cy:.1f}" for cx, cy in coords)
    if len(coords) > 1:
        base = pad_t + ih
        parts.append(f'<polygon points="{coords[0][0]:.1f},{base:.1f} {line} {coords[-1][0]:.1f},{base:.1f}" '
                     'fill="url(#rc-fill)"/>')
        parts.append(f'<polyline points="{line}" fill="none" stroke="{GOLD}" stroke-width="2.5" '
                     'stroke-linejoin="round" stroke-linecap="round"/>')
    cx, cy = coords[-1]
    parts.append(f'<rect x="{cx - 5:.1f}" y="{cy - 5:.1f}" width="10" height="10" fill="{BLUE}" stroke="{GOLD_HI}" '
                 f'stroke-width="1.5" transform="rotate(45 {cx:.1f} {cy:.1f})"/>')
    parts.append(f'<text x="{pad_l}" y="{height - 6}" font-size="11" fill="{MUTED}">{escape(pts[0]["date"])}</text>')
    parts.append(f'<text x="{width - pad_r}" y="{height - 6}" text-anchor="end" font-size="11" fill="{MUTED}">'
                 f'{escape(pts[-1]["date"])}</text>')
    parts.append("</svg>")
    return "".join(parts)


def sparkline_svg(values: list[float], width: int = 96, height: int = 30, label: str = "") -> str:
    """Mini-courbe SVG autonome (sans texte) : couleur héritée (currentColor), point final marqué.
    Chaîne vide s'il y a moins de deux valeurs."""
    vals = [float(v) for v in values]
    if len(vals) < 2:
        return ""
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1.0
    pad = 3.0
    iw, ih = width - 2 * pad, height - 2 * pad
    pts = [(pad + iw * i / (len(vals) - 1), pad + ih * (1 - (v - lo) / span if hi != lo else .5)) for i, v in enumerate(vals)]
    line = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    base = height - pad
    ex, ey = pts[-1]
    aria = f'role="img" aria-label="{escape(label)}"' if label else 'aria-hidden="true"'
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" class="spark" {aria} focusable="false">'
            f'<polygon points="{pts[0][0]:.1f},{base:.1f} {line} {ex:.1f},{base:.1f}" fill="currentColor" opacity=".14"/>'
            f'<polyline points="{line}" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>'
            f'<circle cx="{ex:.1f}" cy="{ey:.1f}" r="2.8" fill="currentColor"/></svg>')


# --- badges ---------------------------------------------------------------------------------------
TIER_NAMES = ("bronze", "argent", "or")
TIER_LABEL = {"bronze": "Bronze", "argent": lazy_gettext("Argent"), "or": "Or", "": ""}
FAMILIES = {"exploits": "Exploits", "assiduite": lazy_gettext("Assiduité"), "maitrise": lazy_gettext("Maîtrise"), "progression": "Progression",
            "ligue": lazy_gettext("Ligue interne"), "defis": lazy_gettext("Défis"), "fun": lazy_gettext("Pour le fun")}


def _b(key, family, emoji, name, desc, stat, steps=(1,)):
    return {"key": key, "family": family, "emoji": emoji, "name": name, "desc": desc, "stat": stat,
            "steps": tuple(steps)}


#: catalogue : `stat` = clé des statistiques ; `steps` = seuils (3 seuils → bronze/argent/or, 1 seuil → unique)
CATALOG: list[dict[str, Any]] = [
    _b("pentakiller", "exploits", "🏆", "Pentakiller", lazy_gettext("Réussir des pentakills (1 · 3 · 5)"), "penta", (1, 3, 5)),
    _b("quadra", "exploits", "🔥", "Quadra", lazy_gettext("Réussir des quadrakills (1 · 5 · 10)"), "quadra", (1, 5, 10)),
    _b("perfect", "exploits", "✨", lazy_gettext("Partie parfaite"), lazy_gettext("Finir sans mourir avec 10+ kills/assists (1 · 5 · 15)"),
       "perfect", (1, 5, 15)),
    _b("godlike", "exploits", "💀", "Godlike", lazy_gettext("Série de 10 éliminations sans mourir (1 · 5 · 10)"), "godlike",
       (1, 5, 10)),
    _b("unstoppable", "exploits", "🚀", lazy_gettext("Inarrêtable"), lazy_gettext("10 victoires d'affilée"), "best_streak", (10,)),
    _b("first_blood", "exploits", "🩸", lazy_gettext("Premier sang"), lazy_gettext("Prendre le premier sang (5 · 15 · 30)"), "first_blood",
       (5, 15, 30)),
    _b("farmer", "exploits", "🌾", lazy_gettext("Fermier d'élite"), lazy_gettext("Parties à 10 CS/min (1 · 5 · 15)"), "cs10", (1, 5, 15)),
    _b("comeback", "exploits", "🧗", "Remontada", lazy_gettext("Gagner en classée après 3 défaites (1 · 3 · 5)"), "lp_comeback",
       (1, 3, 5)),
    _b("regular", "assiduite", "🎮", lazy_gettext("Assidu"), lazy_gettext("Parties suivies par le bot (25 · 100 · 250)"), "games", (25, 100, 250)),
    _b("days", "assiduite", "📅", lazy_gettext("Habitué"), lazy_gettext("Jours différents avec au moins une partie (10 · 30 · 60)"), "days",
       (10, 30, 60)),
    _b("busy_week", "assiduite", "⏱️", lazy_gettext("Semaine chargée"), lazy_gettext("20 parties en 7 jours glissants"), "best_week", (20,)),
    _b("main", "maitrise", "🎯", "Main", lazy_gettext("Parties sur un même champion (20 · 50 · 100)"), "main_games", (20, 50, 100)),
    _b("pool", "maitrise", "🃏", lazy_gettext("Touche-à-tout"), lazy_gettext("Champions différents joués (10 · 20 · 40)"), "champions",
       (10, 20, 40)),
    _b("specialist", "maitrise", "🧠", lazy_gettext("Spécialiste"), lazy_gettext("%(p)s de victoires sur 15 parties d'un champion", p="60 %"), "specialist"),
    _b("first_promo", "progression", "⬆️", lazy_gettext("Première promotion"), lazy_gettext("Monter de palier en solo/duo"), "promotions"),
    _b("reach_gold", "progression", "🥇", lazy_gettext("Doré"), lazy_gettext("Atteindre Or en solo/duo"), "reach_GOLD"),
    _b("reach_plat", "progression", "💠", lazy_gettext("Platine"), lazy_gettext("Atteindre Platine en solo/duo"), "reach_PLATINUM"),
    _b("reach_emerald", "progression", "💚", lazy_gettext("Émeraude"), lazy_gettext("Atteindre Émeraude en solo/duo"), "reach_EMERALD"),
    _b("reach_diamond", "progression", "💎", lazy_gettext("Diamant"), lazy_gettext("Atteindre Diamant en solo/duo"), "reach_DIAMOND"),
    _b("reach_master", "progression", "🏅", lazy_gettext("Maître"), lazy_gettext("Atteindre Maître ou plus en solo/duo"), "reach_MASTER"),
    _b("rocket", "progression", "📈", lazy_gettext("Fusée"), lazy_gettext("Gagner 300 points de rang en 7 jours"), "best_climb", (300,)),
    _b("league_champion", "ligue", "👑", lazy_gettext("Champion de saison"), lazy_gettext("Finir premier d'une saison de ligue (1 · 2 · 3)"),
       "league_titles", (1, 2, 3)),
    _b("league_wins", "ligue", "🏟️", lazy_gettext("Gladiateur"), lazy_gettext("Victoires en ligue interne (10 · 25 · 50)"), "league_wins",
       (10, 25, 50)),
    _b("league_games", "ligue", "🤝", lazy_gettext("Pilier des customs"), lazy_gettext("Parties de ligue interne (10 · 30 · 60)"),
       "league_games", (10, 30, 60)),
    _b("challenger", "defis", "🎯", lazy_gettext("Relève-défis"), lazy_gettext("Défis hebdomadaires complétés (5 · 15 · 40)"),
       "challenge_done", (5, 15, 40)),
    _b("perfect_week", "defis", "🌟", lazy_gettext("Semaine parfaite"), lazy_gettext("Compléter les 3 défis d'une même semaine (1 · 3 · 6)"),
       "challenge_weeks", (1, 3, 6)),
    _b("survivor", "fun", "🫖", lazy_gettext("Survivant"), lazy_gettext("Gagner après 5 défaites d'affilée"), "tilt_survived"),
    _b("pacifist", "fun", "🕊️", lazy_gettext("Pacifiste"), lazy_gettext("Gagner une partie sans le moindre kill"), "pacifist"),
    _b("feeder", "fun", "🪦", lazy_gettext("Mort-vivant"), lazy_gettext("Mourir 15 fois ou plus dans une partie (et rester positif)"),
       "feeder"),
]
BY_KEY = {b["key"]: b for b in CATALOG}


def tiers_for(badge: dict[str, Any]) -> tuple[str, ...]:
    return TIER_NAMES if len(badge["steps"]) == 3 else ("",)


def badge_stats(games: list[dict[str, Any]], feat_counts: dict[str, int], history: list[dict[str, Any]],
                current_tier: str | None = None, league: dict[str, int] | None = None,
                other_tiers: Iterable[str] = (), challenges: dict[str, int] | None = None) -> dict[str, Any]:
    """Statistiques utiles aux règles. games : résumés logic.summarize du membre ; history : points de rang."""
    gs = sorted((s for s in games if s and not s.get("remake")), key=lambda s: s.get("end_ts") or 0)
    st: dict[str, Any] = {k: int(feat_counts.get(k, 0)) for k in
                          ("penta", "quadra", "perfect", "godlike", "first_blood", "cs10", "lp_comeback")}
    st["games"] = len(gs)
    st["days"] = len({date.fromtimestamp(s.get("end_ts") or 0).isoformat() for s in gs})
    ts = [s.get("end_ts") or 0 for s in gs]
    best_week, j = 0, 0
    for i, t in enumerate(ts):
        while ts[j] < t - 7 * 86400:
            j += 1
        best_week = max(best_week, i - j + 1)
    st["best_week"] = best_week
    best = cur = losses = 0
    survived = 0
    for s in gs:
        if s["win"]:
            if losses >= logic.TILT_LOSSES:
                survived = 1
            cur, losses = cur + 1, 0
        else:
            cur, losses = 0, losses + 1
        best = max(best, cur)
    st["best_streak"], st["tilt_survived"] = best, survived
    champs: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for s in gs:
        champs[str(s.get("champion_id") or s.get("champion"))].append(s)
    st["champions"] = len(champs)
    top = max(champs.values(), key=len, default=[])
    st["main_games"] = len(top)
    st["main_champion"] = top[0].get("champion") if top else ""
    st["specialist"] = int(any(len(c) >= 15 and sum(s["win"] for s in c) / len(c) >= 0.6 for c in champs.values()))
    st["pacifist"] = int(any(s["win"] and s["kills"] == 0 for s in gs))
    st["feeder"] = int(any(s["deaths"] >= 15 for s in gs))
    solo = sorted((p for p in history if p.get("queue") == "solo" and p.get("tier") in logic.TIERS),
                  key=lambda p: p["date"])
    tiers = [logic.TIERS.index(p["tier"]) for p in solo]
    if current_tier in logic.TIERS:
        tiers.append(logic.TIERS.index(current_tier))
    tiers.extend(logic.TIERS.index(t) for t in other_tiers if t in logic.TIERS)  # autres comptes du membre
    hist = tiers[:len(solo)]
    st["promotions"] = int(any(b > a for a, b in zip(hist, hist[1:])))
    top_tier = max(tiers, default=-1)
    for t in ("GOLD", "PLATINUM", "EMERALD", "DIAMOND", "MASTER"):
        st[f"reach_{t}"] = int(top_tier >= logic.TIERS.index(t))
    climb = 0
    for i, p in enumerate(solo):
        start = date.fromisoformat(p["date"])
        for q in solo[i + 1:]:
            if (date.fromisoformat(q["date"]) - start).days > 7:
                break
            climb = max(climb, point_value(q) - point_value(p))
    st["best_climb"] = climb
    league = league or {}
    for k in ("league_titles", "league_wins", "league_games"):
        st[k] = int(league.get(k, 0))
    for k in ("challenge_done", "challenge_weeks"):
        st[k] = int((challenges or {}).get(k, 0))
    return st


def evaluate(stats: dict[str, Any]) -> dict[str, list[str]]:
    """Badges obtenus : clé → paliers débloqués (["bronze", "argent"], ou [""] pour un badge unique)."""
    out: dict[str, list[str]] = {}
    for b in CATALOG:
        v = stats.get(b["stat"], 0) or 0
        names = tiers_for(b)
        got = [names[i] for i, step in enumerate(b["steps"]) if v >= step]
        if got:
            out[b["key"]] = got
    return out


def best_tier(tiers: Iterable[str]) -> str | None:
    tiers = list(tiers)
    if not tiers:
        return None
    if "" in tiers:
        return ""
    return max(tiers, key=TIER_NAMES.index)


def badge_label(key: str, tier: str = "", detail: str = "") -> str:
    b = BY_KEY.get(key)
    if not b:
        return key
    name = b["name"] + (f" {detail}" if detail else "")
    return f"{b['emoji']} {name}" + (f" ({TIER_LABEL[tier]})" if tier else "")


def showcase(owned: dict[str, str | None]) -> list[dict[str, Any]]:
    """Vitrine : tout le catalogue, avec le meilleur palier obtenu (None = verrouillé)."""
    return [{**b, "family_label": FAMILIES[b["family"]], "tier": owned.get(b["key"]),
             "tier_label": TIER_LABEL.get(owned.get(b["key"]) or "", ""),
             "locked": owned.get(b["key"]) is None} for b in CATALOG]
