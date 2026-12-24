"""Annuaire des joueurs (/joueurs) : un enregistrement par membre lié et visible.

Tout vient de ``Site`` (membres et comptes masqués déjà exclus, parties des membres visibles, cache du suivi en direct)
et du cache disque d'images : aucun appel Riot, aucun téléchargement. Les filtres et le tri sont validés ici et rendus
côté serveur (liens classiques) ; le gabarit ajoute un filtrage client qui reprend les mêmes règles.
Aucun puuid n'en sort : les joueurs sont désignés par leur slug.
"""
from __future__ import annotations

import unicodedata
import re
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode

from discordiabot.i18n import _, lazy_gettext

from . import community, logic

if TYPE_CHECKING:
    from .public import Site

SEARCH_MAX = 40
PAGE_SIZE = 60
DAY = 86400
#: tiers regroupés pour les puces et l'histogramme : (clé, libellé, abréviation, couleur de l'histogramme, paliers Riot)
TIER_GROUPS = (
    ("fer", lazy_gettext("Fer"), "F", "#8d8a84", ("IRON",)),
    ("bronze", lazy_gettext("Bronze"), "B", "#b8804f", ("BRONZE",)),
    ("argent", lazy_gettext("Argent"), "A", "#a9b8c4", ("SILVER",)),
    ("or", lazy_gettext("Or"), "O", "#d9b45a", ("GOLD",)),
    ("platine", lazy_gettext("Platine"), "P", "#4fb3a9", ("PLATINUM",)),
    ("emeraude", lazy_gettext("Émeraude"), lazy_gettext("É"), "#3fbf7f", ("EMERALD",)),
    ("diamant", lazy_gettext("Diamant"), "D", "#5b8fe0", ("DIAMOND",)),
    ("maitre", lazy_gettext("Maître et +"), "M", "#e0742c", ("MASTER", "GRANDMASTER", "CHALLENGER")),
)
TIER_KEY = {t: g[0] for g in TIER_GROUPS for t in g[4]}
RANKS = {g[0]: g[1] for g in TIER_GROUPS}
RANKS["nc"] = lazy_gettext("Non classé")
POSTES = (("haut", lazy_gettext("Haut")), ("jungle", lazy_gettext("Jungle")), ("milieu", lazy_gettext("Milieu")),
          ("tireur", lazy_gettext("Tireur")), ("support", lazy_gettext("Support")))
#: les postes sont enregistrés en français dans les statistiques : table d'association fixe
POSTE_KEY = {"Haut": "haut", "Jungle": "jungle", "Milieu": "milieu", "Tireur": "tireur", "Support": "support"}  # i18n: ok (données stockées)
STATUTS = (("live", lazy_gettext("En partie maintenant")), ("actif", lazy_gettext("Actif cette semaine")),
           ("inactif", lazy_gettext("Inactif depuis 30 jours")))
#: clé de tri → (libellé, sens par défaut : True = décroissant)
SORTS = {"rang": (lazy_gettext("Rang"), True), "lp": (lazy_gettext("LP"), True), "winrate": (lazy_gettext("Winrate"), True),
         "parties": (lazy_gettext("Parties suivies"), True), "activite": (lazy_gettext("Dernière activité"), True),
         "niveau": (lazy_gettext("Niveau"), True), "nom": (lazy_gettext("Nom"), False)}
VUES = ("grille", "tableau")
DEFAULTS = {"q": "", "rang": "", "poste": "", "statut": "", "tri": "rang", "ordre": "", "vue": "grille", "page": "1"}
ORDER = ("q", "rang", "poste", "statut", "tri", "ordre", "vue", "page")


def norm(s: Any) -> str:
    """Minuscules, sans accents, lettres et chiffres seulement (« Jôueur_1 » = « joueur1 »)."""
    t = unicodedata.normalize("NFD", str(s or "").lower())
    return re.sub(r"[^a-z0-9]", "", "".join(ch for ch in t if not unicodedata.combining(ch)))


def parse(params: Any) -> dict[str, str]:
    """Paramètres d'URL → état validé (toute valeur inconnue retombe sur la valeur par défaut)."""
    g = lambda k: str((params.get(k) if hasattr(params, "get") else "") or "").strip()  # noqa: E731
    st = dict(DEFAULTS)
    st["q"] = " ".join(g("q").split())[:SEARCH_MAX]
    st["rang"] = g("rang") if g("rang") in RANKS else ""
    st["poste"] = g("poste") if g("poste") in dict(POSTES) else ""
    st["statut"] = g("statut") if g("statut") in dict(STATUTS) else ""
    t = g("tri")
    st["tri"] = t if t in SORTS else "rang"
    o = g("ordre")
    st["ordre"] = o if o in ("asc", "desc") and o != ("desc" if SORTS[st["tri"]][1] else "asc") else ""
    v = g("vue")
    st["vue"] = v if v in VUES else "grille"
    p = g("page")
    st["page"] = p if p.isdigit() and 1 < int(p) < 10000 else "1"
    return st


def qs(state: dict[str, str], **change: str) -> str:
    """Chaîne de requête : seules les valeurs non par défaut sont écrites ; changer un filtre ou le tri revient à la page 1."""
    st = dict(state, **change)
    if "page" not in change:
        st["page"] = "1"
    if "tri" in change and "ordre" not in change:
        st["ordre"] = ""
    pairs = [(k, st[k]) for k in ORDER if st.get(k) and st[k] != DEFAULTS[k]]
    return "?" + urlencode(pairs) if pairs else "?"


def direction(state: dict[str, str]) -> bool:
    """True = décroissant."""
    if state["ordre"]:
        return state["ordre"] == "desc"
    return SORTS[state["tri"]][1]


def _season_start(now: float) -> float:
    y = datetime.fromtimestamp(now, timezone.utc).year
    return datetime(y, 1, 1, tzinfo=timezone.utc).timestamp()


def _rank(r: dict[str, Any], queue: str) -> dict[str, Any]:
    tier = (r.get(f"{queue}_tier") or "").upper()
    pts = logic.rank_points(tier, r.get(f"{queue}_division"), r.get(f"{queue}_lp"))
    return {"tier": tier if pts is not None else "", "label": logic.format_rank(tier, r.get(f"{queue}_division")),
            "lp": r.get(f"{queue}_lp") if pts is not None else None, "pts": pts, "ranked": pts is not None,
            "key": TIER_KEY.get(tier, "nc") if pts is not None else "nc"}


def _champ(site: "Site", s: dict[str, Any]) -> dict[str, Any]:
    """Champion affichable SANS mise en file d'image (aucun téléchargement à l'affichage)."""
    name = site.module.dd.champion_name(s.get("champion_id"), s.get("champion"))
    cid = site.champ_id(s)
    from .public import BASE, ICON_NAME  # import tardif : public importe ce module
    ok = bool(ICON_NAME.match(cid or "")) and site.dd_has_champion(cid)
    return {"name": name, "icon": site.icon_cached("champion", cid), "letter": name[:1].upper(),
            "url": f"{BASE}/champion/{cid}" if ok else None, "tip": None}


def build(site: "Site", live_uids: set[str]) -> list[dict[str, Any]]:
    """Une ligne par membre visible (compte affiché : celui du classement, selon ``leaderboard_source``)."""
    from .public import BASE
    now = site.now
    season = _season_start(now)
    members = logic.member_rows(site.visible_accounts, str(site.cfg.get("leaderboard_source") or "main"))
    out = []
    for r in members:
        uid = r["user_id"]
        accs = site.groups.get(uid) or []
        games = site.per_user.get(uid, [])
        counted = [g for g in games if not g["s"].get("remake")]
        sg = [g for g in counted if (g["s"].get("end_ts") or 0) >= season]
        tot = community.totals(sg)
        champs = community.by_champion(counted)
        top = [_champ(site, {"champion_id": c["champion_id"], "champion": c["champion"]}) for c in champs[:3]]
        for t, c in zip(top, champs[:3]):
            t["games"] = c["games"]
        pos: dict[str, int] = {}
        for g in counted:
            if g["s"].get("position"):
                pos[g["s"]["position"]] = pos.get(g["s"]["position"], 0) + 1
        poste = max(pos, key=lambda k: (pos[k], k)) if pos else ""
        last = max((g["s"].get("end_ts") or 0 for g in counted), default=0) or None
        name = r.get("display_name") or r.get("game_name") or _("Joueur")
        icon = site.icon_cached("profileicon", r.get("profile_icon")) if r.get("profile_icon") is not None else None
        slug = site.slugs.get(uid)
        url = f"{BASE}/joueur/{slug}" if site.profiles and slug else None
        solo, flex = _rank(r, "solo"), _rank(r, "flex")
        linked = [a.get("linked_at") or 0 for a in accs if a.get("linked_at")]
        recent = [g for g in counted if (g["s"].get("end_ts") or 0) >= now - 7 * DAY]
        out.append({
            "uid": uid, "name": name, "riot_id": logic.format_riot_id(r.get("game_name"), r.get("tag_line")),
            "url": url, "analysis": f"{url}/analyse" if url else None, "icon": icon, "letter": name[:1].upper(),
            "level": r.get("summoner_level") or None, "solo": solo, "flex": flex,
            "wr": tot["winrate"], "season_games": tot["games"], "games": len(counted),
            "champs": top, "poste": logic.position_name(poste), "poste_key": POSTE_KEY.get(poste, ""), "last": last,
            "ago": logic.ago(last, now) if last else None, "live": uid in live_uids,
            "form": community.recent_form(counted, 5),
            "others": [logic.account_label(a) for a in accs if a["puuid"] != r["puuid"]] if len(accs) > 1 else [],
            "n_accounts": len(accs), "week_games": len(recent), "linked": min(linked) if linked else None,
            "nrm": norm(" ".join([name, r.get("game_name") or "", r.get("tag_line") or ""] +
                                 [str(a.get("game_name") or "") for a in accs])),
        })
    return out


def live_members(site: "Site") -> set[str]:
    """Membres visibles présents dans une partie du cache du suivi (lecture seule, aucun appel Riot)."""
    owner = {r["puuid"]: r["user_id"] for r in site.visible_accounts if r["user_id"] in site.by_uid}
    try:
        games = site.module.live_cache.active(site.now)
    except Exception:  # noqa: BLE001
        return set()
    return {owner[p["u"]] for g in games for p in (g.get("pl") or []) if p.get("u") in owner}


def matches(r: dict[str, Any], st: dict[str, str], now: float) -> bool:
    q = norm(st["q"])
    if q and q not in r["nrm"]:
        return False
    if st["rang"] and r["solo"]["key"] != st["rang"]:
        return False
    if st["poste"] and r["poste_key"] != st["poste"]:
        return False
    s = st["statut"]
    if s == "live" and not r["live"]:
        return False
    if s == "actif" and not (r["last"] and now - r["last"] <= 7 * DAY):
        return False
    if s == "inactif" and r["last"] and now - r["last"] <= 30 * DAY:
        return False
    return True


def sort_value(r: dict[str, Any], key: str) -> Any:
    return {"rang": r["solo"]["pts"], "lp": r["solo"]["lp"] if r["solo"]["ranked"] else None, "winrate": r["wr"],
            "parties": r["games"], "activite": r["last"], "niveau": r["level"], "nom": r["nrm"]}[key]


def order(rows: list[dict[str, Any]], st: dict[str, str]) -> list[dict[str, Any]]:
    """Tri validé : les valeurs inconnues restent en fin de liste quel que soit le sens ; égalités par nom."""
    desc = direction(st)
    key = st["tri"]
    known = [r for r in rows if sort_value(r, key) is not None]
    unknown = [r for r in rows if sort_value(r, key) is None]
    by_name = sorted(known, key=lambda r: r["nrm"])  # égalités : par nom (tri stable)
    known = sorted(by_name, key=lambda r: sort_value(r, key), reverse=desc)
    return known + sorted(unknown, key=lambda r: r["nrm"])


def histogram(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Répartition des rangs solo (membres visibles) : barres calculées côté serveur, SVG sans script."""
    bars = [(g[0], str(g[1]), g[2], g[3]) for g in TIER_GROUPS] + [("nc", _("Non classé"), "–", "#4a5b78")]
    counts = {k: 0 for k, *_ in bars}
    for r in rows:
        counts[r["solo"]["key"]] += 1
    peak = max(counts.values()) if rows else 0
    w, h, top, bw, gap = 288, 112, 18, 26, 6
    parts = []
    for i, (k, label, ab, color) in enumerate(bars):
        n = counts[k]
        bh = round((h - top - 18) * n / peak) if peak else 0
        x = 4 + i * (bw + gap)
        base = h - 18
        if n:
            parts.append(f'<rect x="{x}" y="{base - bh}" width="{bw}" height="{bh}" rx="4" fill="{color}"/>'
                         f'<text x="{x + bw / 2}" y="{base - bh - 4}" text-anchor="middle" font-size="11" font-weight="700" fill="#e6ecf6">{n}</text>')
        else:
            parts.append(f'<rect x="{x}" y="{base - 2}" width="{bw}" height="2" rx="1" fill="#2b3b58"/>')
        parts.append(f'<text x="{x + bw / 2}" y="{h - 4}" text-anchor="middle" font-size="11" fill="#b4bfd0">{ab}</text>')
    desc = ", ".join(f"{label} {counts[k]}" for k, label, *_ in bars)
    svg = (f'<svg class="dr-histo" viewBox="0 0 {w} {h}" role="img" aria-label="{_("Répartition des rangs solo : %(desc)s", desc=desc)}" '
           f'xmlns="http://www.w3.org/2000/svg">{"".join(parts)}</svg>')
    return {"svg": svg, "counts": counts, "bars": [(k, label, counts[k]) for k, label, *_ in bars]}
