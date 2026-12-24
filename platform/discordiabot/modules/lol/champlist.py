"""Liste des champions (/champions) et comparateur (/champions/comparer) : modèles d'affichage purs.

Tout vient de données déjà en mémoire ou en cache disque (Data Dragon championFull, rotation et patch en base,
parties des membres VISIBLES) : aucun appel Riot, aucun téléchargement. Les filtres et le tri sont validés ici et
rendus côté serveur ; le gabarit ajoute par-dessus un filtrage client qui reprend EXACTEMENT les mêmes règles
(mêmes paramètres d'URL), de sorte que la page fonctionne entièrement en liens classiques sans JavaScript.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any
from urllib.parse import urlencode

from discordiabot.i18n import _, lazy_gettext

from . import champdata

SEARCH_MAX = 40
#: classes Riot → libellé (l'ordre est celui des puces)
CLASSES = (("Fighter", lazy_gettext("Combattant")), ("Tank", lazy_gettext("Tank")), ("Mage", lazy_gettext("Mage")),
           ("Assassin", lazy_gettext("Assassin")), ("Marksman", lazy_gettext("Tireur")), ("Support", lazy_gettext("Support")))
CLASS_FR = dict(CLASSES)
#: tranches de difficulté (notes Riot /10)
DIFFS = (("1-3", "1-3", lazy_gettext("Facile")), ("4-7", "4-7", lazy_gettext("Moyenne")),
         ("8-10", "8-10", lazy_gettext("Difficile")))
FILTERS = (("jamais", lazy_gettext("Jamais joué")), ("joue", lazy_gettext("Joué par la communauté")),
           ("gratuit", lazy_gettext("Gratuit cette semaine")), ("patch", lazy_gettext("Modifié au dernier patch")))
#: clé de tri → (libellé, sens par défaut : True = décroissant)
SORTS = {"nom": (lazy_gettext("Nom"), False), "parties": (lazy_gettext("Parties jouées"), True),
         "winrate": (lazy_gettext("Winrate"), True), "difficulte": (lazy_gettext("Difficulté"), False),
         "pv": (lazy_gettext("PV niveau 1"), True), "degats": (lazy_gettext("Dégâts d'attaque"), True),
         "vitesse": (lazy_gettext("Vitesse de déplacement"), True), "portee": (lazy_gettext("Portée"), True),
         "classe": (lazy_gettext("Classe"), False)}
VUES = ("grille", "tableau")
DEFAULTS = {"classe": "", "ressource": "", "difficulte": "", "filtre": "", "q": "", "tri": "nom", "ordre": "", "vue": "grille"}


def norm(s: Any) -> str:
    """Minuscules, sans accents, lettres et chiffres seulement (« Kai'Sa » = « kaisa », « Renata » = « renata »)."""
    t = unicodedata.normalize("NFD", str(s or "").lower())
    return re.sub(r"[^a-z0-9]", "", "".join(ch for ch in t if not unicodedata.combining(ch)))


def parse(params: Any, resources: set[str] | None = None) -> dict[str, str]:
    """Paramètres d'URL → état validé (toute valeur inconnue retombe sur la valeur par défaut)."""
    g = lambda k: str((params.get(k) if hasattr(params, "get") else "") or "").strip()  # noqa: E731
    st = dict(DEFAULTS)
    cl = g("classe")
    st["classe"] = cl if cl in CLASS_FR else ""
    res = norm(g("ressource"))
    st["ressource"] = res if res and (resources is None or res in resources) else ""
    d = g("difficulte")
    st["difficulte"] = d if d in {x[0] for x in DIFFS} else ""
    f = g("filtre")
    st["filtre"] = f if f in dict(FILTERS) else ""
    st["q"] = " ".join(g("q").split())[:SEARCH_MAX]
    t = g("tri")
    st["tri"] = t if t in SORTS else "nom"
    o = g("ordre")
    st["ordre"] = o if o in ("asc", "desc") and o != ("desc" if SORTS[st["tri"]][1] else "asc") else ""
    v = g("vue")
    st["vue"] = v if v in VUES else "grille"
    return st


def qs(state: dict[str, str], **change: str) -> str:
    """Chaîne de requête (« ?classe=Mage&tri=parties ») : seules les valeurs non par défaut sont écrites."""
    st = dict(state, **change)
    if "tri" in change and "ordre" not in change:
        st["ordre"] = ""
    pairs = [(k, st[k]) for k in ("q", "classe", "ressource", "difficulte", "filtre", "tri", "ordre", "vue") if st.get(k) and st[k] != DEFAULTS[k]]
    return "?" + urlencode(pairs) if pairs else "?"


def direction(state: dict[str, str]) -> bool:
    """True = décroissant."""
    return state["ordre"] == "desc" if state["ordre"] else SORTS[state["tri"]][1]


def build_rows(dd_champs: dict[str, Any], full: dict[str, dict[str, Any]], tipchamps: dict[str, dict[str, Any]],
               played: dict[str, dict[str, Any]], free: set[str], patched: dict[str, int], new_names: set[str],
               icon: Any, base: str, valid_id: Any) -> list[dict[str, Any]]:
    """Une ligne par champion Data Dragon. ``played`` : nom → statistiques communautaires ; ``free`` : clés numériques en
    rotation ; ``patched`` : clé → nombre de modifications ; ``icon(cid)`` : URL d'icône locale (ou None)."""
    rows = []
    for key, c in dd_champs.items():
        cid = str(c.get("id") or "")
        if not cid or not valid_id(cid):
            continue
        name = str(c.get("name") or cid)
        f = full.get(cid) or {}
        tip = tipchamps.get(str(key)) or {}
        tags = [t for t in (f.get("tags") or tip.get("g") or []) if t in CLASS_FR]
        st = f.get("stats") or {}
        info = f.get("info") or {}
        part = str(f.get("partype") or "")
        pl = played.get(name) or {}
        diff = int(info.get("difficulty") or 0) or None
        has = bool(st.get("hp"))
        res_key = norm(part) or ("aucune" if has else "")
        if part.strip().lower() in ("aucun", "aucune", "none", "sans ressource"):  # i18n: ok (données Riot)
            res_key = "aucune"
        rows.append({
            "id": cid, "key": str(key), "name": name, "nrm": norm(name), "tnrm": norm(f.get("title") or tip.get("t") or ""), "url": f"{base}/champion/{cid}", "icon": icon(cid),
            "title": str(f.get("title") or tip.get("t") or ""), "tags": [str(CLASS_FR[t]) for t in tags], "tag_ids": tags,
            "partype": part if res_key != "aucune" else _("Aucune"), "res": res_key, "diff": diff,
            "diff_lvl": 0 if not diff else (1 if diff <= 3 else (2 if diff <= 7 else 3)),
            "hp": champdata._num(st.get("hp")) or None if has else None,
            "ad": champdata._num(st.get("attackdamage")) or None if has else None,
            "ms": champdata._num(st.get("movespeed")) or None if has else None,
            "range": champdata._num(st.get("attackrange")) or None if has else None,
            "games": int(pl.get("games") or 0), "wins": int(pl.get("wins") or 0),
            "winrate": pl.get("winrate") if pl.get("games") else None, "kda": pl.get("kda_txt") or "",
            "free": str(key) in free, "patched": str(key) in patched or name in new_names,
            "patch_new": name in new_names and str(key) not in patched, "patch_n": patched.get(str(key), 0)})
    return rows


def resources(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ressources présentes (clé, libellé, effectif), les plus courantes d'abord."""
    seen: dict[str, dict[str, Any]] = {}
    for r in rows:
        if r["res"]:
            e = seen.setdefault(r["res"], {"key": r["res"], "label": r["partype"] or _("Aucune"), "n": 0})
            e["n"] += 1
    return sorted(seen.values(), key=lambda e: (-e["n"], e["label"].lower()))


def matches(r: dict[str, Any], st: dict[str, str]) -> bool:
    q = norm(st["q"])
    if q and q not in r["nrm"] and q not in r["tnrm"]:
        return False
    if st["classe"] and st["classe"] not in r["tag_ids"]:
        return False
    if st["ressource"] and r["res"] != st["ressource"]:
        return False
    if st["difficulte"]:
        lo, hi = (int(x) for x in st["difficulte"].split("-"))
        if not r["diff"] or not lo <= r["diff"] <= hi:
            return False
    f = st["filtre"]
    if f == "jamais" and r["games"]:
        return False
    if f == "joue" and not r["games"]:
        return False
    if f == "gratuit" and not r["free"]:
        return False
    if f == "patch" and not r["patched"]:
        return False
    return True


_SORT_VAL = {"nom": lambda r: r["nrm"], "parties": lambda r: r["games"] or None, "winrate": lambda r: r["winrate"],
             "difficulte": lambda r: r["diff"], "pv": lambda r: r["hp"], "degats": lambda r: r["ad"],
             "vitesse": lambda r: r["ms"], "portee": lambda r: r["range"], "classe": lambda r: (r["tags"] or [""])[0].lower() or None}


def order(rows: list[dict[str, Any]], st: dict[str, str]) -> list[dict[str, Any]]:
    """Tri validé : valeurs absentes toujours en fin de liste, nom croissant en second critère."""
    f, desc = _SORT_VAL[st["tri"]], direction(st)
    have = [r for r in rows if f(r) is not None]
    miss = [r for r in rows if f(r) is None]
    have.sort(key=lambda r: r["nrm"])
    have.sort(key=f, reverse=desc)
    miss.sort(key=lambda r: r["nrm"])
    return have + miss


# --- comparateur -----------------------------------------------------------------------------------------------
LEVELS = champdata.LEVELS


def level_of(raw: Any, default: int = LEVELS) -> int:
    try:
        n = int(str(raw).strip())
    except (TypeError, ValueError):
        return default
    return max(1, min(LEVELS, n))


def compare_stats(a: dict[str, Any], b: dict[str, Any], level: int) -> list[dict[str, Any]]:
    """Statistiques des deux champions au niveau ``level`` (mêmes formules et arrondis que la fiche : ``champdata``).
    ``best`` = « a », « b » ou « » (égalité, ressource incomparable ou valeur absente) ; ``pct`` = écart du meilleur en %."""
    out = []
    sa, sb = a.get("stats") or {}, b.get("stats") or {}
    ra, rb = champdata.has_resource(sa), champdata.has_resource(sb)
    same_res = (a.get("partype") or "").lower() == (b.get("partype") or "").lower()
    for d in champdata.STAT_DEFS:
        key, label, _noun, _bk, pk, mode, dec, unit = d
        res = key in champdata.POP_NEEDS
        if res and not (ra or rb):
            continue
        va = None if res and not ra else champdata.stat_value(sa, d, level)
        vb = None if res and not rb else champdata.stat_value(sb, d, level)
        if key == "mp":
            label = _("Ressource")
        elif key == "mpregen":
            label = _("Régénération de ressource par 5 s")
        ta = champdata.fr_num(va, dec) + unit if va is not None else "—"
        tb = champdata.fr_num(vb, dec) + unit if vb is not None else "—"
        best, pc = "", ""
        if va is not None and vb is not None and (not res or same_res):
            ra_, rb_ = champdata.round_half_up(va, dec), champdata.round_half_up(vb, dec)
            if ra_ != rb_:
                best = "a" if ra_ > rb_ else "b"
                lo = min(ra_, rb_)
                pc = f"{int(champdata.round_half_up(100 * abs(ra_ - rb_) / lo))} %" if lo > 0 else ""
        out.append({"k": key, "label": label, "a": ta, "b": tb, "best": best, "pct": pc, "dec": dec, "unit": unit, "mode": mode,
                    "res": res, "pa": champdata._num(sa.get(d[4])) if pk else 0.0, "pb": champdata._num(sb.get(d[4])) if pk else 0.0,
                    "ba": champdata._num(sa.get(d[3])), "bb": champdata._num(sb.get(d[3])), "ha": va is not None, "hb": vb is not None,
                    "cmp": (not res) or same_res})
    return out


def calc_config(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Configuration JSON du comparateur en direct (même schéma que ``champdata.STAT_DEFS`` et le calculateur de la fiche)."""
    return [{"k": r["k"], "m": r["mode"], "d": r["dec"], "u": r["unit"], "cmp": r["cmp"],
             "a": [r["ba"], r["pa"]] if r["ha"] else None, "b": [r["bb"], r["pb"]] if r["hb"] else None} for r in rows]


def max_rank(skill: dict[str, Any]) -> dict[str, str]:
    """Délai, coût et portée au rang maximal d'une compétence (``skills_view``) : dernière valeur connue de chaque colonne
    (une liste incomplète n'est jamais complétée)."""
    rows = (skill.get("table") or {}).get("rows") or []
    out = {}
    for k in ("cooldown", "cost", "range"):
        known = [r.get(k) for r in rows if r.get(k) not in (None, "", "—")]
        out[k] = known[-1] if known else "—"
    return out
