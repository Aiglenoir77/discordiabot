"""Infobulles riches (objets, runes, sorts d'invocateur) à partir de Data Dragon en français.

Données réduites en cache disque (data/ddragon/tips_fr.json), rafraîchies une fois par jour en tâche de fond :
jamais d'appel Riot, jamais bloquant. Les descriptions Data Dragon contiennent un pseudo-HTML : il est converti par
liste blanche (``safe_html``) ; tout le reste est échappé, aucun HTML brut n'est jamais injecté.
"""
from __future__ import annotations

import asyncio
import html
import json
import logging
import re
import time
from pathlib import Path
from typing import Any
from discordiabot.i18n import _, lazy_gettext, localize_number

log = logging.getLogger(__name__)

TIPS_FILE = "tips_fr.json"
TIPS_SCHEMA = 2
CHAMPS_FILE = "champions_tips_fr.json"
REFRESH = 24 * 3600
RETRY = 900
DESC_MAX = 2500
# balise Data Dragon (minuscules) → classe CSS du <span> ; jamais de violet
TAGS: dict[str, str] = {
    "stats": "tp-st", "attention": "tp-at", "passive": "tp-pa", "active": "tp-ac", "status": "tp-sx",
    "keyword": "tp-kw", "keywordmajor": "tp-kw", "keywordstealth": "tp-kw", "rules": "tp-ru", "flavortext": "tp-fl",
    "maintext": "", "li": "tp-li", "ul": "", "ol": "", "i": "tp-fl", "b": "tp-at", "em": "tp-fl", "strong": "tp-at",
    "physicaldamage": "tp-ad", "magicdamage": "tp-ap", "truedamage": "tp-tr", "healing": "tp-he", "shield": "tp-sh",
    "speed": "tp-sp", "scalead": "tp-ad", "scaleap": "tp-ap", "scalehealth": "tp-he", "scalemana": "tp-ma",
    "scalearmor": "tp-ar", "scalemr": "tp-ar", "onhit": "tp-oh", "lifesteal": "tp-he", "omnivamp": "tp-he",
    "gold": "tp-go", "rarityLegendary".lower(): "tp-go", "raritymythic": "tp-go", "raritygeneric": "",
    "buffname": "tp-at", "spellname": "tp-at", "font": "",
}
VOID = {"br": "<br>", "hr": "<br>"}
_TAG = re.compile(r"<\s*(/?)\s*([A-Za-z][A-Za-z0-9]*)\b[^>]*?(/?)\s*>")
_PLACEHOLDER = re.compile(r"\{\{[^}]{0,60}\}\}")
STAT_LABELS: dict[str, tuple[str, str]] = {
    "FlatPhysicalDamageMod": (lazy_gettext("Dégâts d'attaque"), ""), "FlatMagicDamageMod": (lazy_gettext("Puissance"), ""),
    "FlatHPPoolMod": (lazy_gettext("Points de vie"), ""), "FlatMPPoolMod": ("Mana", ""), "FlatArmorMod": (lazy_gettext("Armure"), ""),
    "FlatSpellBlockMod": (lazy_gettext("Résistance magique"), ""), "FlatMovementSpeedMod": (lazy_gettext("Vitesse de déplacement"), ""),
    "PercentMovementSpeedMod": (lazy_gettext("Vitesse de déplacement"), " %"), "PercentAttackSpeedMod": (lazy_gettext("Vitesse d'attaque"), " %"),
    "FlatCritChanceMod": (lazy_gettext("Chances de coup critique"), " %"), "PercentLifeStealMod": (lazy_gettext("Vol de vie"), " %"),
    "FlatHPRegenMod": (lazy_gettext("Régénération de PV"), ""), "FlatMPRegenMod": (lazy_gettext("Régénération de mana"), ""),
    "PercentHPRegenMod": (lazy_gettext("Régénération de PV de base"), " %"), "FlatEnergyPoolMod": (lazy_gettext("Énergie"), ""),
}


def safe_html(text: Any, limit: int = DESC_MAX) -> str:
    """Convertit le pseudo-HTML Data Dragon en HTML sûr : balises en liste blanche (<br>, <span class>), tout le reste
    est échappé. Les balises inconnues sont retirées (leur texte reste, échappé) ; les balises ouvertes sont refermées."""
    s = _PLACEHOLDER.sub("", str(text or ""))[:limit * 2]
    out: list[str] = []
    stack: list[bool] = []  # True si la balise ouverte a produit un <span>
    pos = 0
    for mt in _TAG.finditer(s):
        out.append(html.escape(html.unescape(s[pos:mt.start()]), quote=True))
        pos = mt.end()
        closing, name = bool(mt.group(1)), mt.group(2).lower()
        if name in VOID:
            if not closing:
                out.append(VOID[name])
            continue
        if name not in TAGS:
            continue
        if closing:
            if stack and stack.pop():
                out.append("</span>")
            continue
        if mt.group(3):  # auto-fermante : rien à afficher
            continue
        cls = TAGS[name]
        stack.append(bool(cls))
        if cls:
            out.append(f'<span class="{cls}">')
    out.append(html.escape(html.unescape(s[pos:]), quote=True))
    out.extend("</span>" for opened in reversed(stack) if opened)
    res = "".join(out)
    if len(res) > limit * 2:  # plafond dur : on retombe sur du texte pur
        res = html.escape(re.sub(r"<[^>]*>", " ", html.unescape(s))[:limit], quote=True)
    return res


def plain(text: Any, limit: int = 400) -> str:
    """Texte brut (balises retirées, entités décodées), non échappé : à échapper à l'affichage."""
    s = _PLACEHOLDER.sub("", str(text or ""))
    s = re.sub(r"<\s*br\s*/?>", " ", s, flags=re.I)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]*>", "", s))).strip()[:limit]


def _int(x: Any) -> int:
    try:
        return int(x or 0)
    except (TypeError, ValueError):
        return 0


# --- réduction des fichiers Data Dragon ---------------------------------------------------------------
def parse_items(raw: Any) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for iid, it in ((raw or {}).get("data") or {}).items():
        if not isinstance(it, dict) or not str(iid).isdigit() or not it.get("name"):
            continue
        g = it.get("gold") if isinstance(it.get("gold"), dict) else {}
        stats = {k: v for k, v in (it.get("stats") or {}).items() if k in STAT_LABELS and isinstance(v, (int, float)) and v}
        raw_maps = it.get("maps")
        maps = sorted(k for k, v in raw_maps.items() if v and k in ("11", "12")) if isinstance(raw_maps, dict) else ["11", "12"]
        out[str(iid)] = {
            "n": str(it["name"])[:80], "d": str(it.get("description") or "")[:DESC_MAX],
            "t": plain(it.get("plaintext"), 200), "c": _int(g.get("total")), "b": _int(g.get("base")),
            "s": _int(g.get("sell")), "f": [str(x) for x in (it.get("from") or []) if str(x).isdigit()][:6],
            "i": [str(x) for x in (it.get("into") or []) if str(x).isdigit()][:16],
            "tg": [str(x)[:30] for x in (it.get("tags") or []) if isinstance(x, str)][:8],
            "m": maps, "buy": bool(g.get("purchasable", True) and it.get("inStore", True)),
            "dp": _int(it.get("depth")) or 1, "rq": str(it.get("requiredChampion") or "")[:40],
            "sp": bool(it.get("specialRecipe")), "st": stats,
        }
    return out


def parse_runes(raw: Any) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for tree in raw if isinstance(raw, list) else []:
        if not isinstance(tree, dict) or "id" not in tree:
            continue
        tid = str(tree["id"])
        slots: list[list[str]] = []
        for s_idx, slot in enumerate(tree.get("slots") or []):
            ids: list[str] = []
            for r in (slot.get("runes") or []) if isinstance(slot, dict) else []:
                if isinstance(r, dict) and "id" in r:
                    rid = str(r["id"])
                    ids.append(rid)
                    out[rid] = {"n": str(r.get("name") or "")[:60], "sh": str(r.get("shortDesc") or "")[:600],
                                "lg": str(r.get("longDesc") or "")[:DESC_MAX], "tr": str(tree.get("name") or "")[:60],
                                "tr_id": tid, "sl": s_idx}
            if ids:
                slots.append(ids)
        out[tid] = {"n": str(tree.get("name") or "")[:60], "tree": True,
                    "key": str(tree.get("key") or "")[:40], "slots": slots}
    return out


def parse_spells(raw: Any) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for s in ((raw or {}).get("data") or {}).values():
        if isinstance(s, dict) and s.get("key") and s.get("name"):
            cd = s.get("cooldownBurn") or ""
            out[str(s["key"])] = {"n": str(s["name"])[:60], "d": str(s.get("description") or "")[:800],
                                  "cd": str(cd)[:20]}
    return out


TAG_FR = {"Fighter": lazy_gettext("Combattant"), "Tank": "Tank", "Mage": "Mage", "Assassin": "Assassin", "Marksman": lazy_gettext("Tireur"),
          "Support": "Support"}
BLURB_MAX = 170


def short(text: Any, limit: int = BLURB_MAX) -> str:
    """Texte brut coupé proprement (à un mot, avec « … »)."""
    s = plain(text, 2000)
    if len(s) <= limit:
        return s
    cut = s[:limit].rsplit(" ", 1)[0].rstrip(" ,;:.-")
    return (cut or s[:limit]) + "…"


def parse_champions(raw: Any) -> dict[str, dict[str, Any]]:
    """champion.json (fr_FR) → {clé numérique : {i: id, n: nom, t: titre, g: classes, b: résumé court}}."""
    out: dict[str, dict[str, Any]] = {}
    for c in ((raw or {}).get("data") or {}).values():
        if not isinstance(c, dict) or not c.get("key") or not c.get("name"):
            continue
        tags = [str(t)[:20] for t in (c.get("tags") or []) if isinstance(t, str)][:3]
        out[str(c["key"])] = {"i": str(c.get("id") or "")[:40], "n": str(c["name"])[:60],
                              "t": plain(c.get("title"), 80), "g": tags, "b": short(c.get("blurb"))}
    return out


class TipData:
    """Données d'infobulles d'une instance Data Dragon (``dd``) : chargement disque, rafraîchissement quotidien."""

    def __init__(self, dd: Any, clock: Any = time.time):
        self.dd = dd
        self.clock = clock
        self.items: dict[str, dict[str, Any]] = {}
        self.runes: dict[str, dict[str, Any]] = {}
        self.spells: dict[str, dict[str, Any]] = {}
        self.version = ""
        self.fetched_at = 0.0
        self.schema = 0
        self.tried_at = -1e12
        self.task: asyncio.Task | None = None
        self.loaded = False

    @property
    def path(self) -> Path | None:
        d = getattr(self.dd, "directory", None)
        return Path(d) / TIPS_FILE if d is not None else None

    def load_disk(self) -> bool:
        self.loaded = True
        try:
            data = json.loads(self.path.read_text("utf-8"))  # type: ignore[union-attr]
            self.items, self.runes, self.spells = (data.get(k) or {} for k in ("items", "runes", "spells"))
            self.version, self.fetched_at = str(data.get("v") or ""), float(data.get("at") or 0)
            self.schema = int(data.get("schema") or 1)
            return bool(self.items)
        except (OSError, ValueError, AttributeError, TypeError):
            return False

    def ensure(self) -> None:
        if not self.loaded:
            self.load_disk()

    @property
    def stale(self) -> bool:
        return not self.items or self.schema < TIPS_SCHEMA or self.clock() - self.fetched_at >= REFRESH

    @property
    def loading(self) -> bool:
        return bool(self.task and not self.task.done())

    def save(self) -> None:
        p = self.path
        if p is None:
            return
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps({"schema": TIPS_SCHEMA, "v": self.version, "at": self.fetched_at,
                                       "items": self.items, "runes": self.runes, "spells": self.spells},
                                      ensure_ascii=False, separators=(",", ":")), "utf-8")
            tmp.replace(p)
        except OSError:
            log.warning("lol : écriture du cache d'infobulles impossible")

    async def refresh(self, force: bool = False) -> bool:
        """Télécharge item/runesReforged/summoner (fr_FR). Ne lève jamais ; True si des données sont prêtes."""
        self.ensure()
        if not force and not self.stale:
            return True
        version = str(getattr(self.dd, "version", "") or "")
        if not version or getattr(self.dd, "http", None) is None:
            return bool(self.items)
        self.tried_at = self.clock()
        base = f"{_ddragon()}/cdn/{version}/data/fr_FR"
        try:
            items = parse_items(await self.dd._json(f"{base}/item.json"))
            runes = parse_runes(await self.dd._json(f"{base}/runesReforged.json"))
            spells = parse_spells(await self.dd._json(f"{base}/summoner.json"))
            if not items:
                raise ValueError("item.json vide")
            self.items, self.runes, self.spells = items, runes, spells
            self.version, self.fetched_at, self.schema = version, self.clock(), TIPS_SCHEMA
            self.save()
            return True
        except Exception as exc:  # noqa: BLE001 — hors ligne : on garde le cache disque
            log.info("lol : infobulles Data Dragon indisponibles (%s)", exc)
            return bool(self.items)

    def schedule_refresh(self) -> bool:
        """Rafraîchit en tâche de fond si les données sont absentes ou vieilles ; jamais bloquant."""
        try:
            champs_of(self.dd).schedule_refresh()
        except Exception:  # noqa: BLE001
            pass
        self.ensure()
        if not self.stale or self.clock() - self.tried_at < RETRY or (self.task and not self.task.done()):
            return False
        try:
            self.tried_at = self.clock()
            self.task = asyncio.get_running_loop().create_task(self.refresh())
        except RuntimeError:
            return False
        return True


class ChampData:
    """Champions Data Dragon (fr_FR) réduits : cache disque (champions_tips_fr.json), rafraîchi chaque jour en fond."""

    def __init__(self, dd: Any, clock: Any = time.time):
        self.dd = dd
        self.clock = clock
        self.champs: dict[str, dict[str, Any]] = {}
        self.version = ""
        self.fetched_at = 0.0
        self.tried_at = -1e12
        self.task: asyncio.Task | None = None
        self.loaded = False

    @property
    def path(self) -> Path | None:
        d = getattr(self.dd, "directory", None)
        return Path(d) / CHAMPS_FILE if d is not None else None

    def load_disk(self) -> bool:
        self.loaded = True
        try:
            data = json.loads(self.path.read_text("utf-8"))  # type: ignore[union-attr]
            self.champs = data.get("champs") or {}
            self.version, self.fetched_at = str(data.get("v") or ""), float(data.get("at") or 0)
            return bool(self.champs)
        except (OSError, ValueError, AttributeError, TypeError):
            return False

    def ensure(self) -> None:
        if not self.loaded:
            self.load_disk()

    @property
    def stale(self) -> bool:
        return not self.champs or self.clock() - self.fetched_at >= REFRESH

    def save(self) -> None:
        p = self.path
        if p is None:
            return
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps({"v": self.version, "at": self.fetched_at, "champs": self.champs},
                                      ensure_ascii=False, separators=(",", ":")), "utf-8")
            tmp.replace(p)
        except OSError:
            log.warning("lol : écriture du cache des champions impossible")

    async def refresh(self, force: bool = False) -> bool:
        """Télécharge champion.json (fr_FR). Ne lève jamais ; True si des données sont prêtes."""
        self.ensure()
        if not force and not self.stale:
            return True
        version = str(getattr(self.dd, "version", "") or "")
        if not version or getattr(self.dd, "http", None) is None:
            return bool(self.champs)
        self.tried_at = self.clock()
        try:
            champs = parse_champions(await self.dd._json(f"{_ddragon()}/cdn/{version}/data/fr_FR/champion.json"))
            if not champs:
                raise ValueError("champion.json vide")
            self.champs, self.version, self.fetched_at = champs, version, self.clock()
            self.save()
            return True
        except Exception as exc:  # noqa: BLE001 — hors ligne : on garde le cache disque
            log.info("lol : champions Data Dragon indisponibles (%s)", exc)
            return bool(self.champs)

    def schedule_refresh(self) -> bool:
        self.ensure()
        if not self.stale or self.clock() - self.tried_at < RETRY or (self.task and not self.task.done()):
            return False
        try:
            self.tried_at = self.clock()
            self.task = asyncio.get_running_loop().create_task(self.refresh())
        except RuntimeError:
            return False
        return True


def champs_of(dd: Any) -> ChampData:
    """Instance unique par DataDragon (attachée à l'objet), données disque chargées."""
    cd = getattr(dd, "_champdata", None)
    if cd is None:
        cd = ChampData(dd)
        try:
            dd._champdata = cd
        except AttributeError:
            pass
    cd.ensure()
    return cd


def _ddragon() -> str:
    from .riot import DDRAGON
    return DDRAGON


def of(dd: Any) -> TipData:
    """Instance unique par DataDragon (attachée à l'objet)."""
    td = getattr(dd, "_tipdata", None)
    if td is None:
        td = TipData(dd)
        try:
            dd._tipdata = td
        except AttributeError:
            pass
    td.ensure()
    return td


# --- rendu HTML -------------------------------------------------------------------------------------
def _e(x: Any) -> str:
    return html.escape(str(x), quote=True)


def _gold(n: int) -> str:
    return localize_number(f"{n:,}")


def _head(icon: str | None, name: str, sub: str = "") -> str:
    img = f'<img src="{_e(icon)}" alt="" width="36" height="36">' if icon else ""
    return f'<div class="tp-h">{img}<div><b>{_e(name)}</b>{sub}</div></div>'


def item_name(td: TipData | None, iid: Any) -> str:
    """Nom français d'un objet (Data Dragon) ; « Objet inconnu » si absent ; chaîne vide pour une case vide."""
    if not iid or str(iid) in ("0", ""):
        return ""
    it = (td.items if td is not None else {}).get(str(iid))
    return (it or {}).get("n") or _("Objet inconnu")


def item_stats(it: dict[str, Any]) -> list[tuple[Any, str]]:
    """Statistiques formatées d'un objet : ``[(libellé, valeur_formatée), ...]``."""
    return [(STAT_LABELS[k][0], _fmt_stat(v, STAT_LABELS[k][1]))
            for k, v in (it.get("st") or {}).items() if k in STAT_LABELS]


def item_tip(td: TipData, iid: Any, icon_of: Any) -> str:
    """HTML de l'infobulle d'un objet, ou '' si inconnu. ``icon_of(kind, name)`` renvoie l'URL locale d'icône."""
    it = td.items.get(str(iid))
    if not it:
        return ""
    cost = ""
    if it.get("c"):
        cost = (f'<span class="tp-gold"><i class="coin"></i>{_gold(it["c"])}</span>'
                + (f' <span class="tp-sell">vente {_gold(it["s"])}</span>' if it.get("s") else ""))
    parts = [_head(icon_of("item", iid), it["n"], cost)]
    if it.get("t"):
        parts.append(f'<p class="tp-sub">{_e(it["t"])}</p>')
    stats = [f'<li><b>+{_e(val)}</b> {_e(lbl)}</li>' for lbl, val in item_stats(it)]
    if stats and "<stats" not in str(it.get("d") or "").lower():  # sinon la description les liste déjà
        parts.append(f'<ul class="tp-stats">{"".join(stats)}</ul>')
    if it.get("d"):
        parts.append(f'<div class="tp-d">{safe_html(it["d"])}</div>')
    comps = [(c, (td.items.get(c) or {})) for c in it.get("f") or []]
    comps = [(c, x) for c, x in comps if x.get("n")]
    if comps:
        rows = "".join(f'<li>{_comp_icon(icon_of("item", c), x["n"])}<span>{_e(x["n"])}</span>'
                       f'<em>{_gold(x["c"]) if x.get("c") else ""}</em></li>' for c, x in comps)
        parts.append(f'<div class="tp-from"><span>{_e(_("Se construit à partir de"))}</span><ul>{rows}</ul></div>')
    return "".join(parts)


def _comp_icon(url: str | None, name: str) -> str:
    return f'<img src="{_e(url)}" alt="" width="20" height="20">' if url else f'<i class="tp-ph">{_e(name[:1])}</i>'


def _fmt_stat(v: Any, suffix: str) -> str:
    if suffix.strip() == "%":
        v = round(float(v) * 100, 1) if abs(float(v)) <= 5 else v
    s = f"{v:g}" if isinstance(v, float) else str(v)
    return localize_number(s) + suffix


def rune_tip(td: TipData, rid: Any, icon_of: Any, also: list[Any] | None = None) -> str:
    """Infobulle de rune (description longue, sinon courte). ``also`` : autres runes du même arbre, en liste de noms."""
    r = td.runes.get(str(rid))
    if not r or not r.get("n"):
        return ""
    sub = f'<span class="tp-sell">{_e(r["tr"])}</span>' if r.get("tr") else ""
    parts = [_head(icon_of("rune", rid), r["n"], sub)]
    desc = r.get("lg") or r.get("sh")
    if desc:
        parts.append(f'<div class="tp-d">{safe_html(desc)}</div>')
    names = [(td.runes.get(str(x)) or {}).get("n") for x in also or []]
    names = [n for n in names if n]
    if names:
        parts.append(f'<p class="tp-sub">{_e(_("Aussi : %(names)s", names=", ".join(names)))}</p>')
    return "".join(parts)


def tree_tip(td: TipData, tree_id: Any, rune_ids: list[Any], icon_of: Any) -> str:
    """Arbre secondaire : nom de l'arbre et description courte de chaque rune choisie."""
    t = td.runes.get(str(tree_id))
    if not t or not t.get("n"):
        return ""
    parts = [_head(icon_of("rune", tree_id), t["n"], f'<span class="tp-sell">{_e(_("Arbre secondaire"))}</span>')]
    for x in rune_ids:
        r = td.runes.get(str(x))
        if r and r.get("n"):
            parts.append(f'<div class="tp-d"><b>{_e(r["n"])}</b> : {safe_html(r.get("sh") or r.get("lg") or "")}</div>')
    return "".join(parts)


def spell_tip(td: TipData, key: Any, icon: str | None) -> str:
    s = td.spells.get(str(key))
    if not s:
        return ""
    cd = f'<span class="tp-sell">{_e(_("Délai de récupération : %(cd)s s", cd=s["cd"].replace("/", " / ")))}</span>' if s.get("cd") else ""
    parts = [_head(icon, s["n"], cd)]
    if s.get("d"):
        parts.append(f'<div class="tp-d">{safe_html(s["d"])}</div>')
    return "".join(parts)


# --- champions et objectifs ---------------------------------------------------------------------------
def champion_tip(td: TipData | None, key: Any, name: str, icon: str | None, *, role: str = "", level: Any = None,
                 kda: tuple[int, int, int] | None = None) -> str:
    """Infobulle d'un champion : nom, titre, classes, résumé, puis (si connus) poste, niveau et KDA de la partie.
    Champion absent des données : seul le nom (et ce qui est connu de la partie) est affiché ; '' sans aucun nom."""
    c = ((td.champs if td is not None else {}) or {}).get(str(key)) or {}
    name = c.get("n") or name
    if not name:
        return ""
    sub = f'<span class="tp-sell">{_e(c["t"])}</span>' if c.get("t") else ""
    parts = [_head(icon, name, sub)]
    tags = [TAG_FR.get(t, t) for t in c.get("g") or []]
    if tags:
        parts.append('<div class="tp-tags">' + "".join(f"<span>{_e(t)}</span>" for t in tags) + "</div>")
    if c.get("b"):
        parts.append(f'<p class="tp-sub">{_e(c["b"])}</p>')
    rows = []
    if role:
        rows.append(f"<li>{_e(_("Poste"))} <b>{_e(role)}</b></li>")
    if level:
        rows.append(f"<li>{_e(_("Niveau atteint"))} <b>{_e(level)}</b></li>")
    if kda is not None:
        k, d, a = kda
        ratio = _("parfait") if d == 0 and (k + a) else localize_number(f"{(k + a) / max(d, 1):.2f}")
        rows.append(f"<li>{_e(_("KDA de la partie"))} <b>{k} / {d} / {a}</b> <span class=\"tp-sell\">({_e(ratio)})</span></li>")
    if rows:
        parts.append(f'<ul class="tp-kv">{"".join(rows)}</ul>')
    return "".join(parts)


#: type d'objectif → (libellé pluriel, libellé singulier, « premier », description)
OBJ_INFO: dict[str, tuple[str, str, str, str]] = {
    "tower": (lazy_gettext("Tours"), lazy_gettext("tour"), lazy_gettext("Première tour"), lazy_gettext("Tourelles ennemies détruites.")),
    "inhibitor": (lazy_gettext("Inhibiteurs"), lazy_gettext("inhibiteur"), lazy_gettext("Premier inhibiteur"), lazy_gettext("Inhibiteurs ennemis détruits : les sbires alliés deviennent plus puissants.")),
    "dragon": ("Dragons", "dragon", lazy_gettext("Premier dragon"), lazy_gettext("Dragons élémentaires et ancestraux abattus : chacun donne un bonus à toute l'équipe.")),
    "baron": ("Barons", "baron", lazy_gettext("Premier baron"), lazy_gettext("Barons Nashor abattus : puissant bonus d'équipe et sbires renforcés.")),
    "riftHerald": (lazy_gettext("Hérauts"), lazy_gettext("héraut"), lazy_gettext("Premier héraut"), lazy_gettext("Hérauts de la Faille abattus, utiles pour faire tomber les tours.")),
    "horde": (lazy_gettext("Larves du Néant"), lazy_gettext("larves"), lazy_gettext("Premières larves"), lazy_gettext("Larves du Néant abattues : elles renforcent la pression sur les tours.")),
    "atakhan": ("Atakhan", "Atakhan", lazy_gettext("Premier Atakhan"), lazy_gettext("Atakhan abattu.")),
}


def objective_text(kind: str, team: str, n: int, other: str | None = None, other_n: int | None = None,
                   first: bool = False, types: list[str] | None = None) -> str:
    """Texte brut (aria-label) décrivant un objectif d'une équipe."""
    label, _ignore, first_label, _ignore = OBJ_INFO.get(kind, (kind, kind, _("Premier"), ""))
    txt = _("%(label)s de %(team)s : %(n)s", label=label, team=team, n=n)
    if other is not None and other_n is not None:
        txt += _(" (contre %(other_n)s pour %(other)s)", other_n=other_n, other=other)
    if types:
        txt += _(". Types : %(types)s", types=", ".join(str(t) for t in types))
    if first:
        txt += _(". %(first_label)s pour %(team)s", first_label=first_label, team=team)
    return txt


def objective_tip(kind: str, team: str, n: int, other: str | None = None, other_n: int | None = None,
                  first: bool = False, types: list[str] | None = None, cls: str = "") -> str:
    """Infobulle d'un objectif : libellé complet, nombre, détail par équipe, types de dragons, « premier »."""
    if kind not in OBJ_INFO:
        return ""
    label, _ignore, first_label, desc = OBJ_INFO[kind]
    parts = [f'<div class="tp-h"><div><b>{_e(label)}</b><span class="tp-sell">{_e(team)}</span></div></div>',
             f'<ul class="tp-kv"><li>{_e(team)} <b class="tp-big">{int(n)}</b></li>']
    if other is not None and other_n is not None:
        parts.append(f'<li>{_e(other)} <b>{int(other_n)}</b></li>')
    parts.append("</ul>")
    if types:
        parts.append('<p class="tp-d"><b>Types</b> : ' + _e(", ".join(types)) + "</p>")
    elif kind == "dragon" and n:
        parts.append('<p class="tp-sub">' + _e(_("Types de dragons indisponibles pour cette partie.")) + '</p>')
    if first:
        parts.append(f'<p class="tp-first">★ {_e(first_label)} : {_e(team)}</p>')
    parts.append(f'<p class="tp-sub">{_e(desc)}</p>')
    return "".join(parts)
