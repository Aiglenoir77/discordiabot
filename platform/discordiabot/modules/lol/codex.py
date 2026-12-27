"""Pages publiques Objets (/objets, /objet/{id}) et Runes (/runes, /rune/{id}) : modèles purs.

Toutes les données viennent de ``TipData`` (cache disque Data Dragon fr_FR), de ``DataDragon.runes`` et des
``rows`` de parties visibles fournies par ``Site.rows()``. Aucun appel réseau, aucune écriture disque, aucune
exposition de membre masqué ni de ``puuid``.
"""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from typing import Any
from urllib.parse import urlencode

from discordiabot.i18n import _, lazy_gettext, lazy_pgettext, localize_number

from . import analytics, logic, matchview, tips

SEARCH_MAX = 40
ICON_PRELOAD_CAP = 36

#: Catégories d'objets (ordre d'affichage des puces) → tags Data Dragon associés.
ITEM_CATS: tuple[tuple[str, Any, tuple[str, ...]], ...] = (
    ("ad", lazy_gettext("Dégâts d'attaque"), ("Damage", "LifeSteal", "ArmorPenetration")),
    ("ap", lazy_gettext("Puissance"), ("SpellDamage", "MagicPenetration", "Mana", "ManaRegen")),
    ("as_crit", lazy_gettext("Vitesse d'attaque & Critique"), ("AttackSpeed", "CriticalStrike", "OnHit")),
    ("def", lazy_gettext("PV & Résistances"), ("Health", "Armor", "SpellBlock", "HealthRegen", "Tenacity")),
    ("ah", lazy_gettext("Mobilité & Accélération"), ("AbilityHaste", "CooldownReduction", "NonbootsMovement", "Boots")),
    ("util", lazy_gettext("Support, Vision & Départ"), ("GoldPer", "Vision", "Jungle", "Lane", "Consumable", "Trinket")),
)
_CAT_BY_KEY = {k: tags for k, _lbl, tags in ITEM_CATS}

ITEM_TAG_FR: dict[str, Any] = {
    "Damage": lazy_gettext("Dégâts d'attaque"),
    "LifeSteal": lazy_gettext("Vol de vie"),
    "ArmorPenetration": lazy_gettext("Pénétration d'armure"),
    "SpellDamage": lazy_gettext("Puissance"),
    "MagicPenetration": lazy_gettext("Pénétration magique"),
    "Mana": "Mana",
    "ManaRegen": lazy_gettext("Régénération de mana"),
    "AttackSpeed": lazy_gettext("Vitesse d'attaque"),
    "CriticalStrike": lazy_gettext("Coup critique"),
    "OnHit": lazy_gettext("Effet à l'impact"),
    "Health": lazy_gettext("Points de vie"),
    "Armor": lazy_gettext("Armure"),
    "SpellBlock": lazy_gettext("Résistance magique"),
    "HealthRegen": lazy_gettext("Régénération de PV"),
    "Tenacity": lazy_gettext("Ténacité"),
    "AbilityHaste": lazy_gettext("Accélération"),
    "CooldownReduction": lazy_gettext("Accélération"),
    "NonbootsMovement": lazy_gettext("Vitesse de déplacement"),
    "Boots": lazy_gettext("Bottes"),
    "GoldPer": "Support",
    "Vision": "Vision",
    "Jungle": "Jungle",
    "Lane": lazy_pgettext("lol", "Départ"),
    "Consumable": lazy_gettext("Consommable"),
    "Trinket": lazy_gettext("Relique"),
    "Active": lazy_gettext("Actif"),
    "Aura": "Aura",
    "Slow": lazy_gettext("Ralentissement"),
    "SpellVamp": lazy_gettext("Omnivampirisme"),
}

ITEM_MAPS: tuple[tuple[str, Any], ...] = (
    ("11", lazy_gettext("Faille de l'invocateur")),
    ("12", "ARAM"),
    ("tous", lazy_gettext("Toutes les cartes")),
)
ITEM_SORTS: dict[str, tuple[Any, bool]] = {
    "popularite": (lazy_gettext("Popularité"), True),
    "winrate": ("Winrate", True),
    "prix": (lazy_pgettext("lol", "Prix"), True),
    "nom": (lazy_gettext("Nom"), False),
}
ITEM_DEFAULTS: dict[str, str] = {"q": "", "cat": "", "carte": "11", "filtre": "", "tri": "popularite", "ordre": ""}

#: Ordre officiel des 5 arbres de runes et accent Hextech sobre (jamais de violet).
TREE_ORDER: tuple[str, ...] = ("8000", "8100", "8200", "8400", "8300")
TREE_THEME: dict[str, str] = {
    "8000": "precision",   # or Hextech
    "8100": "domination",  # rouge brique
    "8200": "sorcery",     # bleu arcanique
    "8400": "resolve",     # vert émeraude
    "8300": "inspiration", # cyan
}
SLOT_LABELS: tuple[Any, ...] = (
    lazy_gettext("Rune fondamentale"),
    lazy_gettext("Palier 1"),
    lazy_gettext("Palier 2"),
    lazy_gettext("Palier 3"),
)


def _norm(text: str) -> str:
    s = unicodedata.normalize("NFD", (text or "").lower())
    return re.sub(r"\s+", " ", "".join(c for c in s if unicodedata.category(c) != "Mn")).strip()


def _gold(n: int) -> str:
    return localize_number(f"{int(n):,}")


def _base_url(site: Any) -> str:
    return "/public/lol" if site is None else getattr(site, "base", "/public/lol")


def _safe_id(raw: Any) -> str:
    s = str(raw or "").strip()
    return s if s.isdigit() and len(s) <= 10 else ""


def _tag_label(tag: str) -> str:
    v = ITEM_TAG_FR.get(tag)
    return str(v) if v is not None else tag


def _item_cats(it: dict[str, Any]) -> list[str]:
    tags = set(it.get("tg") or ())
    st = it.get("st") or {}
    cats = [k for k, _lbl, wanted in ITEM_CATS if tags & set(wanted)]
    if not cats and st:
        if "FlatPhysicalDamageMod" in st or "PercentLifeStealMod" in st:
            cats.append("ad")
        if "FlatMagicDamageMod" in st or "FlatMPPoolMod" in st:
            cats.append("ap")
        if "PercentAttackSpeedMod" in st or "FlatCritChanceMod" in st:
            cats.append("as_crit")
        if any(k in st for k in ("FlatHPPoolMod", "FlatArmorMod", "FlatSpellBlockMod", "FlatHPRegenMod")):
            cats.append("def")
        if "FlatMovementSpeedMod" in st or "PercentMovementSpeedMod" in st:
            cats.append("ah")
    return cats


def into_map(items: dict[str, dict[str, Any]]) -> dict[str, list[str]]:
    """Index ``objet_id -> [améliorations]`` (fusionne ``into`` explicite et l'inversion de ``from``)."""
    merged: dict[str, list[str]] = {iid: [x for x in (it.get("i") or []) if x in items] for iid, it in items.items()}
    seen = {iid: set(lst) for iid, lst in merged.items()}
    for iid, it in items.items():
        for src in it.get("f") or []:
            if src in items and iid not in seen.setdefault(src, set()):
                seen[src].add(iid)
                merged.setdefault(src, []).append(iid)
    for lst in merged.values():
        lst.sort(key=lambda x: (items[x].get("c") or 0, items[x].get("n") or ""))
    return merged


# --- statistiques communautaires : objets --------------------------------------------------------------
def item_community_stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Agrège les achats finaux des membres visibles (sans membre masqué ni remake)."""
    total = len(rows)
    counts: dict[str, list[bool]] = defaultdict(list)
    by_champ: dict[str, dict[tuple[str, str], list[bool]]] = defaultdict(lambda: defaultdict(list))
    recent: dict[str, list[dict[str, Any]]] = defaultdict(list)
    ordered = sorted(rows, key=lambda r: -(r.get("end_ts") or 0))
    for r in ordered:
        seen = []
        for x in (*(r.get("items") or ()), r.get("trinket") or 0):
            ix = analytics._i(x)
            if ix > 0:
                sx = str(ix)
                if sx not in seen:
                    seen.append(sx)
        if not seen:
            continue
        win = bool(r.get("win"))
        ckey = str(r.get("champion_id") or "")
        cname = str(r.get("champion") or "?")
        for sx in seen:
            counts[sx].append(win)
            if cname and cname != "?":
                by_champ[sx][(ckey, cname)].append(win)
            if len(recent[sx]) < 8 and r.get("mid"):
                recent[sx].append({
                    "mid": r["mid"], "uid": r.get("uid"), "champion_id": ckey, "champion": cname,
                    "win": win, "end_ts": r.get("end_ts") or 0,
                    "k": r.get("k") or 0, "d": r.get("d") or 0, "a": r.get("a") or 0,
                })
    by_item: dict[str, dict[str, Any]] = {}
    for sx, wins_list in counts.items():
        n = len(wins_list)
        w = sum(wins_list)
        champs = []
        for (ckey, cname), cw in by_champ[sx].items():
            cn = len(cw)
            cwin = sum(cw)
            champs.append({"champion_id": ckey, "champion": cname, "games": cn, "wins": cwin,
                           "winrate": analytics.pct(cwin, cn)})
        champs.sort(key=lambda x: (-x["games"], -(x["winrate"] or 0), x["champion"]))
        by_item[sx] = {
            "games": n, "wins": w, "winrate": analytics.pct(w, n), "pick": analytics.pct(n, total),
            "champs": champs[:8], "recent": recent[sx],
        }
    return {"total": total, "by_item": by_item}


def parse_item_query(params: Any) -> dict[str, str]:
    g = lambda k: str(params.get(k, "") if params else "").strip()  # noqa: E731
    st = dict(ITEM_DEFAULTS)
    st["q"] = re.sub(r"\s+", " ", g("q"))[:SEARCH_MAX]
    cat = g("cat")
    st["cat"] = cat if cat in _CAT_BY_KEY else ""
    carte = g("carte")
    st["carte"] = carte if carte in {"11", "12", "tous"} else "11"
    st["filtre"] = "tous" if g("filtre") == "tous" else ""
    tri = g("tri")
    st["tri"] = tri if tri in ITEM_SORTS else "popularite"
    ordre = g("ordre")
    st["ordre"] = ordre if ordre in ("asc", "desc") and ordre != ("desc" if ITEM_SORTS[st["tri"]][1] else "asc") else ""
    return st


def item_qs(state: dict[str, str], **change: str) -> str:
    st = dict(state, **change)
    if "tri" in change and "ordre" not in change:
        st["ordre"] = ""
    pairs = [(k, st[k]) for k in ("q", "cat", "carte", "filtre", "tri", "ordre")
             if st.get(k) and st[k] != ITEM_DEFAULTS[k]]
    return "?" + urlencode(pairs) if pairs else "?"


def build_items_tips(td: Any, icon_fn: Any) -> dict[str, str]:
    """Dictionnaire {i<id>: html} des infobulles d'objets pour chargement paresseux."""
    items = getattr(td, "items", None) or {}
    out: dict[str, str] = {}
    for iid in items:
        if not iid.isdigit():
            continue
        tip_html = tips.item_tip(td, iid, icon_fn)
        if tip_html:
            out[f"i{iid}"] = tip_html
    return out


def build_items_catalog(td: Any, rows: list[dict[str, Any]], site: Any, params: Any,
                        bank: dict[str, str] | None = None, *, include_tips: bool = True) -> dict[str, Any]:
    """Catalogue d'objets filtrable et triable, avec statistiques communautaires."""
    st = parse_item_query(params)
    items = getattr(td, "items", None) or {}
    stats = item_community_stats(rows)
    by_item = stats["by_item"]
    nq = _norm(st["q"])
    base = _base_url(site)
    bank = bank if bank is not None else {}

    cat_counts: dict[str, int] = defaultdict(int)
    rows_out: list[dict[str, Any]] = []
    missing_icons: list[tuple[str, str]] = []

    for iid, it in items.items():
        if not iid.isdigit():
            continue
        maps = it.get("m")
        if maps is None:
            maps = ["11", "12"]
        if st["carte"] != "tous" and maps and st["carte"] not in maps:
            continue
        buy = it.get("buy", True)
        req = bool(it.get("rq"))
        sp = bool(it.get("sp"))
        if st["filtre"] != "tous" and not nq and (not buy or req or sp):
            continue
        cats = _item_cats(it)
        for ck in cats:
            cat_counts[ck] += 1
        if st["cat"] and st["cat"] not in cats:
            continue
        hay = _norm(f"{it.get('n', '')} {it.get('t', '')}")
        if nq and nq not in hay:
            continue
        cm = by_item.get(iid) or {}
        g_cnt = cm.get("games") or 0
        icon = site.icon_cached("item", iid) if site is not None else None
        if icon is None and site is not None and len(missing_icons) < ICON_PRELOAD_CAP:
            missing_icons.append(("item", iid))
        if include_tips:
            tip = matchview._item_tip(site, bank, td, iid) if (site is not None and td is not None) else ""
        else:
            tip = f"i{iid}" if td is not None else ""
        stat_chips = [f"+{val} {lbl}" for lbl, val in tips.item_stats(it)[:3]]
        rows_out.append({
            "id": iid,
            "name": it.get("n") or iid,
            "short": it.get("t") or "",
            "cost": int(it.get("c") or 0),
            "cost_txt": _gold(it.get("c") or 0) if it.get("c") else _("Gratuit"),
            "depth": int(it.get("dp") or 1),
            "cats": cats,
            "tags": [_tag_label(t) for t in (it.get("tg") or [])[:3]],
            "stats": stat_chips,
            "games": g_cnt,
            "wins": cm.get("wins") or 0,
            "winrate": cm.get("winrate"),
            "pick": cm.get("pick"),
            "icon": icon,
            "tip": tip,
            "url": f"{base}/objet/{iid}",
            "buy": buy,
        })

    if missing_icons and site is not None and getattr(site.module, "images", None) is not None:
        site.module.images.schedule_capped(missing_icons, cap=ICON_PRELOAD_CAP)

    desc = st["ordre"] == "desc" if st["ordre"] else ITEM_SORTS[st["tri"]][1]
    if st["tri"] == "popularite":
        rows_out.sort(key=lambda r: (-r["games"] if desc else r["games"],
                                     -(r["winrate"] if r["winrate"] is not None else -1) if desc else (r["winrate"] or 999),
                                     -r["cost"] if desc else r["cost"], r["name"]))
    elif st["tri"] == "winrate":
        rows_out.sort(key=lambda r: (0 if r["games"] >= 3 else (1 if r["games"] > 0 else 2),
                                     -(r["winrate"] if r["winrate"] is not None else -1) if desc else (r["winrate"] if r["winrate"] is not None else 999),
                                     -r["games"], r["name"]))
    elif st["tri"] == "prix":
        rows_out.sort(key=lambda r: (-r["cost"] if desc else r["cost"], -r["games"], r["name"]))
    else:
        rows_out.sort(key=lambda r: _norm(r["name"]), reverse=desc)

    cats_ui = [{"key": k, "label": str(lbl), "count": cat_counts.get(k, 0),
                "active": st["cat"] == k, "href": item_qs(st, cat="" if st["cat"] == k else k)}
               for k, lbl, _w in ITEM_CATS]
    maps_ui = [{"key": k, "label": str(lbl), "active": st["carte"] == k, "href": item_qs(st, carte=k)}
               for k, lbl in ITEM_MAPS]
    sorts_ui = [{"key": k, "label": str(lbl), "active": st["tri"] == k, "href": item_qs(st, tri=k)}
                for k, (lbl, _d) in ITEM_SORTS.items()]

    return {
        "items": rows_out,
        "count": len(rows_out),
        "total_catalog": len(items),
        "total_games": stats["total"],
        "st": st,
        "desc": desc,
        "cats": cats_ui,
        "maps": maps_ui,
        "sorts": sorts_ui,
        "has_filters": any(st[k] != ITEM_DEFAULTS[k] for k in ("q", "cat", "carte", "filtre")),
        "all_href": item_qs(st, filtre="" if st["filtre"] == "tous" else "tous"),
        "reset_href": "?",
        "loading": bool(getattr(td, "loading", False)),
        "ready": bool(items),
        "bank": bank,
    }


def item_detail_view(td: Any, iid: str, rows: list[dict[str, Any]], site: Any,
                     bank: dict[str, str] | None = None) -> dict[str, Any] | None:
    """Fiche complète d'un objet : recette, améliorations, stats Data Dragon et usage communautaire."""
    sid = _safe_id(iid)
    items = getattr(td, "items", None) or {}
    it = items.get(sid)
    if not sid or not it:
        return None
    bank = bank if bank is not None else {}
    base = _base_url(site)
    imap = into_map(items)
    stats = item_community_stats(rows)
    cm = stats["by_item"].get(sid) or {"games": 0, "wins": 0, "winrate": None, "pick": None, "champs": [], "recent": []}

    def ref_item(other_id: str) -> dict[str, Any]:
        o = items.get(other_id) or {}
        return {
            "id": other_id,
            "name": o.get("n") or other_id,
            "cost": int(o.get("c") or 0),
            "cost_txt": _gold(o.get("c") or 0) if o.get("c") else _("Gratuit"),
            "icon": site.icon("item", other_id) if site is not None else None,
            "tip": matchview._item_tip(site, bank, td, other_id) if site is not None else "",
            "url": f"{base}/objet/{other_id}",
        }

    from_items = [ref_item(c) for c in (it.get("f") or []) if c in items]
    into_items = [ref_item(t) for t in imap.get(sid, []) if t in items]

    champs = []
    for ch in cm["champs"]:
        cinfo = site.champ({"champion_id": ch["champion_id"], "champion": ch["champion"]}, bank=bank) if site is not None else {
            "name": ch["champion"], "url": f"{base}/champion/{ch['champion']}"
        }
        champs.append({**ch, "champ": cinfo})

    recent = []
    for rec in cm["recent"]:
        p = site.player(rec["uid"]) if (site is not None and rec.get("uid")) else None
        cinfo = site.champ({"champion_id": rec["champion_id"], "champion": rec["champion"]}, bank=bank) if site is not None else {
            "name": rec["champion"], "url": f"{base}/champion/{rec['champion']}"
        }
        recent.append({
            **rec,
            "player": p,
            "champ": cinfo,
            "url": f"{base}/partie/{rec['mid']}",
            "ago": logic.ago(rec["end_ts"], site.now) if (site is not None and rec["end_ts"]) else "",
        })

    cats = _item_cats(it)
    related: list[dict[str, Any]] = []
    if cats:
        main_cat = cats[0]
        cands = [(oid, o) for oid, o in items.items()
                 if oid != sid and o.get("buy", True) and not o.get("rq") and main_cat in _item_cats(o)]
        cands.sort(key=lambda pair: (-((stats["by_item"].get(pair[0]) or {}).get("games") or 0),
                                     -(pair[1].get("c") or 0), pair[1].get("n") or ""))
        related = [ref_item(oid) for oid, _o in cands[:8]]

    maps = it.get("m")
    if maps is None:
        maps = ["11", "12"]
    map_labels = [_("Faille de l'invocateur") if m == "11" else "ARAM" for m in maps if m in ("11", "12")]
    combine = max(0, int(it.get("c") or 0) - sum(c["cost"] for c in from_items)) if from_items else int(it.get("b") or 0)

    return {
        "id": sid,
        "name": it.get("n") or sid,
        "short": it.get("t") or "",
        "desc_html": tips.safe_html(it.get("d") or ""),
        "icon": site.icon("item", sid) if site is not None else None,
        "cost": int(it.get("c") or 0),
        "cost_txt": _gold(it.get("c") or 0) if it.get("c") else _("Gratuit"),
        "combine": combine,
        "combine_txt": _gold(combine) if combine else "",
        "sell": int(it.get("s") or 0),
        "sell_txt": _gold(it.get("s") or 0) if it.get("s") else "",
        "stats_list": [{"label": str(lbl), "val": val} for lbl, val in tips.item_stats(it)],
        "tags": [_tag_label(t) for t in (it.get("tg") or [])],
        "maps": map_labels,
        "buy": it.get("buy", True),
        "required_champ": it.get("rq") or "",
        "from_items": from_items,
        "into_items": into_items,
        "community": {
            "games": cm["games"], "wins": cm["wins"], "winrate": cm["winrate"],
            "pick": cm["pick"], "total": stats["total"],
        },
        "champs": champs,
        "recent": recent,
        "related": related,
        "bank": bank,
    }


# --- statistiques communautaires : runes ---------------------------------------------------------------
def rune_community_stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Agrège l'usage communautaire des runes et des arbres (sur les parties détaillées disponibles)."""
    total = len(rows)
    with_perks = 0
    rune_wl: dict[str, list[bool]] = defaultdict(list)
    tree_main: dict[str, list[bool]] = defaultdict(list)
    tree_sub: dict[str, list[bool]] = defaultdict(list)
    by_champ: dict[str, dict[tuple[str, str], list[bool]]] = defaultdict(lambda: defaultdict(list))
    recent: dict[str, list[dict[str, Any]]] = defaultdict(list)

    ordered = sorted(rows, key=lambda r: -(r.get("end_ts") or 0))
    for r in ordered:
        pd = r.get("perks_detail")
        pk = r.get("perks")
        if not pd and not pk:
            continue
        with_perks += 1
        win = bool(r.get("win"))
        if pd:
            main_t, sub_t, rids = str(pd[0]), str(pd[1]), [str(x) for x in pd[2]]
        else:
            main_t, rids, sub_t = str(pk[0]), [str(pk[1])], str(pk[2])
        if main_t and main_t != "0":
            tree_main[main_t].append(win)
        if sub_t and sub_t != "0":
            tree_sub[sub_t].append(win)
        ckey = str(r.get("champion_id") or "")
        cname = str(r.get("champion") or "?")
        for rid in rids:
            if not rid or rid == "0":
                continue
            rune_wl[rid].append(win)
            if cname and cname != "?":
                by_champ[rid][(ckey, cname)].append(win)
            if len(recent[rid]) < 8 and r.get("mid"):
                recent[rid].append({
                    "mid": r["mid"], "uid": r.get("uid"), "champion_id": ckey, "champion": cname,
                    "win": win, "end_ts": r.get("end_ts") or 0,
                    "k": r.get("k") or 0, "d": r.get("d") or 0, "a": r.get("a") or 0,
                })

    def pack(d: dict[str, list[bool]]) -> dict[str, dict[str, Any]]:
        out = {}
        for k, wl in d.items():
            n, w = len(wl), sum(wl)
            out[k] = {"games": n, "wins": w, "winrate": analytics.pct(w, n), "pick": analytics.pct(n, with_perks)}
        return out

    by_rune = pack(rune_wl)
    for rid, info in by_rune.items():
        champs = []
        for (ckey, cname), cw in by_champ[rid].items():
            cn, cwin = len(cw), sum(cw)
            champs.append({"champion_id": ckey, "champion": cname, "games": cn, "wins": cwin,
                           "winrate": analytics.pct(cwin, cn)})
        champs.sort(key=lambda x: (-x["games"], -(x["winrate"] or 0), x["champion"]))
        info["champs"] = champs[:8]
        info["recent"] = recent[rid]

    return {
        "total": total, "with_perks": with_perks,
        "by_rune": by_rune, "tree_main": pack(tree_main), "tree_sub": pack(tree_sub),
    }


def _ordered_trees(runes: dict[str, dict[str, Any]]) -> list[str]:
    present = [k for k, v in runes.items() if v.get("tree")]
    ordered = [t for t in TREE_ORDER if t in present]
    rest = sorted(t for t in present if t not in ordered)
    return ordered + rest


def build_runes_view(td: Any, dd: Any, rows: list[dict[str, Any]], site: Any, active_tree: str = "",
                     bank: dict[str, str] | None = None) -> dict[str, Any]:
    """Vue complète des arbres de runes et statistiques communautaires."""
    runes = getattr(td, "runes", None) or {}
    stats = rune_community_stats(rows)
    base = _base_url(site)
    bank = bank if bank is not None else {}
    tree_ids = _ordered_trees(runes)
    sel = active_tree if active_tree in tree_ids else ""

    trees: list[dict[str, Any]] = []
    keystones_rank: list[dict[str, Any]] = []

    for tid in tree_ids:
        tr = runes[tid]
        slots_raw: list[list[str]] = list(tr.get("slots") or [])
        if not slots_raw:
            members = sorted((rid for rid, rv in runes.items()
                              if not rv.get("tree") and (rv.get("tr_id") == tid or rv.get("tr") == tr.get("n"))),
                             key=lambda x: int(x) if x.isdigit() else 0)
            if members:
                slots_raw = [members]

        slots_ui: list[dict[str, Any]] = []
        for idx, rids in enumerate(slots_raw):
            r_items = []
            for rid in rids:
                rv = runes.get(rid) or {}
                cm = stats["by_rune"].get(rid) or {}
                icon = site.icon("rune", rid) if site is not None else None
                tip_html = tips.rune_tip(td, rid, site.icon) if (site is not None and td is not None) else ""
                tip = matchview._reg(bank, f"r{rid}", tip_html) if (site is not None and tip_html) else ""
                entry = {
                    "id": rid,
                    "name": rv.get("n") or (dd.rune_name(rid) if dd is not None else None) or rid,
                    "short_html": tips.safe_html(rv.get("sh") or rv.get("lg") or ""),
                    "icon": icon,
                    "tip": tip,
                    "url": f"{base}/rune/{rid}",
                    "games": cm.get("games") or 0,
                    "wins": cm.get("wins") or 0,
                    "winrate": cm.get("winrate"),
                    "pick": cm.get("pick"),
                    "is_keystone": idx == 0,
                    "tree_id": tid,
                    "tree_name": tr.get("n") or tid,
                    "theme": TREE_THEME.get(tid, "precision"),
                }
                r_items.append(entry)
                if idx == 0 and entry["games"] > 0:
                    keystones_rank.append(entry)
            label = str(SLOT_LABELS[idx]) if idx < len(SLOT_LABELS) else _("Palier %(n)s", n=idx)
            slots_ui.append({"idx": idx, "label": label, "is_keystone": idx == 0, "runes": r_items})

        tm = stats["tree_main"].get(tid) or {}
        ts = stats["tree_sub"].get(tid) or {}
        trees.append({
            "id": tid,
            "name": tr.get("n") or tid,
            "theme": TREE_THEME.get(tid, "precision"),
            "icon": site.icon("rune", tid) if site is not None else None,
            "slots": slots_ui,
            "main_games": tm.get("games") or 0,
            "main_winrate": tm.get("winrate"),
            "main_pick": tm.get("pick"),
            "sub_games": ts.get("games") or 0,
            "sub_winrate": ts.get("winrate"),
            "sub_pick": ts.get("pick"),
            "active": not sel or sel == tid,
            "href": f"?arbre={tid}" if sel != tid else "?",
        })

    keystones_rank.sort(key=lambda x: (-x["games"], -(x["winrate"] or 0), x["name"]))
    return {
        "trees": trees,
        "selected": sel,
        "keystones_rank": keystones_rank[:8],
        "with_perks": stats["with_perks"],
        "total_games": stats["total"],
        "ready": bool(trees),
        "loading": bool(getattr(td, "loading", False)),
        "bank": bank,
    }


def rune_detail_view(td: Any, dd: Any, rid: str, rows: list[dict[str, Any]], site: Any,
                     bank: dict[str, str] | None = None) -> dict[str, Any] | None:
    """Fiche complète d'une rune : description, arbre et palier, alternatives, usage communautaire."""
    sid = _safe_id(rid)
    runes = getattr(td, "runes", None) or {}
    rv = runes.get(sid)
    if not sid or not rv or rv.get("tree"):
        return None
    bank = bank if bank is not None else {}
    base = _base_url(site)
    stats = rune_community_stats(rows)
    cm = stats["by_rune"].get(sid) or {"games": 0, "wins": 0, "winrate": None, "pick": None, "champs": [], "recent": []}

    tree_id = str(rv.get("tr_id") or "")
    if not tree_id and rv.get("tr"):
        tree_id = next((k for k, v in runes.items() if v.get("tree") and v.get("n") == rv.get("tr")), "")
    tree = runes.get(tree_id) or {}
    slot_idx = rv.get("sl")
    peers: list[dict[str, Any]] = []
    if tree and isinstance(slot_idx, int) and 0 <= slot_idx < len(tree.get("slots") or []):
        for pid in tree["slots"][slot_idx]:
            pv = runes.get(pid) or {}
            pcm = stats["by_rune"].get(pid) or {}
            peers.append({
                "id": pid,
                "name": pv.get("n") or pid,
                "icon": site.icon("rune", pid) if site is not None else None,
                "url": f"{base}/rune/{pid}",
                "active": pid == sid,
                "games": pcm.get("games") or 0,
                "winrate": pcm.get("winrate"),
            })

    champs = []
    for ch in cm["champs"]:
        cinfo = site.champ({"champion_id": ch["champion_id"], "champion": ch["champion"]}, bank=bank) if site is not None else {
            "name": ch["champion"], "url": f"{base}/champion/{ch['champion']}"
        }
        champs.append({**ch, "champ": cinfo})

    recent = []
    for rec in cm["recent"]:
        p = site.player(rec["uid"]) if (site is not None and rec.get("uid")) else None
        cinfo = site.champ({"champion_id": rec["champion_id"], "champion": rec["champion"]}, bank=bank) if site is not None else {
            "name": rec["champion"], "url": f"{base}/champion/{rec['champion']}"
        }
        recent.append({
            **rec,
            "player": p,
            "champ": cinfo,
            "url": f"{base}/partie/{rec['mid']}",
            "ago": logic.ago(rec["end_ts"], site.now) if (site is not None and rec["end_ts"]) else "",
        })

    slot_label = str(SLOT_LABELS[slot_idx]) if isinstance(slot_idx, int) and 0 <= slot_idx < len(SLOT_LABELS) else ""
    return {
        "id": sid,
        "name": rv.get("n") or (dd.rune_name(sid) if dd is not None else None) or sid,
        "icon": site.icon("rune", sid) if site is not None else None,
        "short_html": tips.safe_html(rv.get("sh") or ""),
        "long_html": tips.safe_html(rv.get("lg") or rv.get("sh") or ""),
        "tree_id": tree_id,
        "tree_name": rv.get("tr") or tree.get("n") or "",
        "tree_icon": site.icon("rune", tree_id) if (site is not None and tree_id) else None,
        "tree_url": f"{base}/runes?arbre={tree_id}" if tree_id else f"{base}/runes",
        "theme": TREE_THEME.get(tree_id, "precision"),
        "slot_label": slot_label,
        "is_keystone": slot_idx == 0,
        "peers": peers,
        "community": {
            "games": cm["games"], "wins": cm["wins"], "winrate": cm["winrate"],
            "pick": cm["pick"], "of": stats["with_perks"],
        },
        "champs": champs,
        "recent": recent,
        "bank": bank,
    }
