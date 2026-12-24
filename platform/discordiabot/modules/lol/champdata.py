"""Fiches champions Riot (Data Dragon championFull.json, fr_FR) : couche de données de la fiche champion.

Une seule requête statique (jamais d'appel Riot API), mise en cache disque (data/ddragon/champs_full_fr.json, écriture
atomique, structure validée) et rafraîchie à chaque nouvelle version Data Dragon par une tâche de fond. Rien n'est
jamais téléchargé pendant l'affichage d'une page : si le cache manque, le chargement est lancé en fond et la page
affiche un état « en cours ».

Tous les textes sont extraits en TEXTE BRUT (balises retirées, variables {{ e1 }} remplacées par les valeurs
d'effet quand elles existent, sinon retirées) : le gabarit les échappe, aucun HTML brut Riot n'est jamais injecté.
Les fonctions de ce module sont pures (testées sur une fixture réduite) ; seules ``ChampFull`` lit/écrit le disque.
"""
from __future__ import annotations

import asyncio
import html
import json
import logging
import math
import re
import time
from pathlib import Path
from typing import Any
from discordiabot.i18n import _, lazy_gettext, localize_number

log = logging.getLogger(__name__)

FILE = "champs_full_fr.json"
SCHEMA = 1
RETRY = 900
LORE_MAX = 6000
TEXT_MAX = 1500
STAT_KEYS = ("hp", "hpperlevel", "mp", "mpperlevel", "movespeed", "armor", "armorperlevel", "spellblock",
             "spellblockperlevel", "attackrange", "hpregen", "hpregenperlevel", "mpregen", "mpregenperlevel", "crit",
             "critperlevel", "attackdamage", "attackdamageperlevel", "attackspeedperlevel", "attackspeed")
INFO_KEYS = ("attack", "defense", "magic", "difficulty")
SLOTS = ("Q", "W", "E", "R")
_ID = re.compile(r"^[A-Za-z0-9_]{1,40}$")
_VAR = re.compile(r"\{\{\s*([A-Za-z]+)(\d*)\s*\}\}")
_OLD_VAR = re.compile(r"@[A-Za-z0-9_.*+-]{1,60}@")
_BREAK = re.compile(r"<\s*(?:br|/p|/li|/div|/h\d)\b[^>]*>", re.I)
_TAG = re.compile(r"<[^>]*>")
_EMPTY_PAREN = re.compile(r"\(\s*(?:[+\-/,]\s*)*\)")


def _num(x: Any, default: float = 0) -> float:
    try:
        v = float(x)
        return v if v == v and abs(v) < 1e9 else default
    except (TypeError, ValueError):
        return default


def _fmt(x: float) -> float | int:
    return int(x) if float(x).is_integer() else round(x, 3)


def clean_text(text: Any, effects: list[Any] | None = None, limit: int = TEXT_MAX, extra: dict[str, str] | None = None) -> str:
    """Texte Riot → texte brut sûr. ``effects`` = effectBurn (l'indice N de ``{{ eN }}`` y est lu quand il existe) ;
    ``extra`` = valeurs nommées (``cooldown``, ``cost``…). Les variables inconnues sont retirées, jamais affichées.
    Les sauts (<br>, fin de paragraphe) deviennent des retours à la ligne ; toute autre balise disparaît."""
    s = str(text or "")[:limit * 4]
    eff = effects or []
    named = extra or {}

    def var(m: re.Match[str]) -> str:
        name, idx = m.group(1).lower(), m.group(2)
        if name == "e" and idx:
            i = int(idx)
            v = eff[i] if i < len(eff) else None
            v = str(v).strip() if v not in (None, "", "0", 0) else ""
            return v[:40]
        return str(named.get(name + idx, ""))[:40] if name in named or (name + idx) in named else ""

    s = _VAR.sub(var, s)
    s = re.sub(r"\{\{[^}]{0,80}\}\}", "", s)
    s = _OLD_VAR.sub("", s)
    s = _BREAK.sub("\n", s)
    s = _TAG.sub("", s)
    s = html.unescape(s).replace("\r", "")
    s = _EMPTY_PAREN.sub("", s)
    lines = [re.sub(r"[ \t ]+", " ", ln).strip() for ln in s.split("\n")]
    s = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    s = re.sub(r"[ \t]+([,.)])", r"\1", s)
    s = re.sub(r"\(\s+", "(", s)
    if len(s) > limit:
        cut = s[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-")
        s = (cut or s[:limit]) + "…"
    return s


def unresolved(text: Any, effects: list[Any] | None = None, extra: dict[str, str] | None = None) -> bool:
    """Vrai si ``text`` contient une variable ``{{ x }}`` que ``clean_text`` ne sait pas remplacer (le texte nettoyé
    a alors des trous : l'appelant préfère la description courte)."""
    eff, named = effects or [], extra or {}
    for m in _VAR.finditer(str(text or "")):
        name, idx = m.group(1).lower(), m.group(2)
        if name == "e" and idx:
            i = int(idx)
            if i < len(eff) and eff[i] not in (None, "", "0", 0):
                continue
        elif named.get(name + idx):
            continue
        return True
    return bool(re.search(r"\{\{(?!\s*[A-Za-z]+\d*\s*\}\})[^}]{0,80}\}\}", str(text or "")))


def paragraphs(text: str) -> list[str]:
    """Paragraphes non vides d'un texte nettoyé (pour le gabarit)."""
    return [p.strip() for p in re.split(r"\n+", text or "") if p.strip()]


def _img(node: Any) -> str:
    """Nom de fichier d'image (sans extension) : lettres, chiffres et _ seulement, sinon vide."""
    full = (node or {}).get("full") if isinstance(node, dict) else ""
    stem = str(full or "").rsplit(".", 1)[0]
    return stem if _ID.match(stem) else ""


def _spell(raw: dict[str, Any], slot: str) -> dict[str, Any]:
    eff = raw.get("effectBurn") if isinstance(raw.get("effectBurn"), list) else []
    named = {"cooldown": str(raw.get("cooldownBurn") or ""), "cost": str(raw.get("costBurn") or "")}
    return {
        "slot": slot,
        "id": str(raw.get("id") or "")[:60],
        "name": clean_text(raw.get("name"), limit=80),
        "desc": clean_text(raw.get("description"), eff, extra=named),
        "tip": clean_text(raw.get("tooltip"), eff, extra=named),
        "tip_ok": not unresolved(raw.get("tooltip"), eff, named),
        "cooldown": str(raw.get("cooldownBurn") or "")[:60],
        "cost": str(raw.get("costBurn") or "")[:60],
        "range": str(raw.get("rangeBurn") or "")[:60],
        "maxrank": int(_num(raw.get("maxrank"), 5)),
        "resource": clean_text(raw.get("resource"), eff, limit=120),
        "cost_type": clean_text(raw.get("costType"), limit=40),
        "img": _img(raw.get("image")),
    }


def normalize(raw: Any) -> dict[str, Any] | None:
    """Un champion championFull → dict compact. None si la structure est inutilisable."""
    if not isinstance(raw, dict) or not _ID.match(str(raw.get("id") or "")) or not raw.get("name"):
        return None
    info = raw.get("info") if isinstance(raw.get("info"), dict) else {}
    stats_raw = raw.get("stats") if isinstance(raw.get("stats"), dict) else {}
    stats = {k: _fmt(_num(stats_raw.get(k))) for k in STAT_KEYS}
    if not stats["hp"]:
        return None
    spells_raw = [s for s in (raw.get("spells") or []) if isinstance(s, dict)][:4]
    passive = raw.get("passive") if isinstance(raw.get("passive"), dict) else {}
    cid = str(raw["id"])
    name = clean_text(raw["name"], limit=60)
    skins = []
    for sk in raw.get("skins") or []:
        if not isinstance(sk, dict):
            continue
        n = int(_num(sk.get("num"), -1))
        if n < 0 or n > 999:
            continue
        sname = clean_text(sk.get("name"), limit=80)
        if n == 0 or sname.lower() == "default":
            sname = _("Apparence de base")
        chromas = sk.get("chromas")
        skins.append({"num": n, "name": sname, "chromas": len(chromas) if isinstance(chromas, list) else int(bool(chromas))})
    lore = clean_text(raw.get("lore"), limit=LORE_MAX)
    return {
        "id": cid, "key": str(raw.get("key") or ""), "name": name, "title": clean_text(raw.get("title"), limit=80),
        "blurb": clean_text(raw.get("blurb"), limit=600), "lore": lore,
        "tags": [str(t)[:20] for t in (raw.get("tags") or []) if isinstance(t, str)][:3],
        "partype": clean_text(raw.get("partype"), limit=40),
        "info": {k: int(max(0, min(10, _num((info or {}).get(k))))) for k in INFO_KEYS},
        "stats": stats,
        "passive": {"name": clean_text(passive.get("name"), limit=80), "desc": clean_text(passive.get("description")),
                    "img": _img(passive.get("image"))},
        "spells": [_spell(s, SLOTS[i]) for i, s in enumerate(spells_raw)],
        "skins": sorted(skins, key=lambda s: s["num"])[:60],
        "ally": [clean_text(t, limit=400) for t in (raw.get("allytips") or []) if isinstance(t, str)][:8],
        "enemy": [clean_text(t, limit=400) for t in (raw.get("enemytips") or []) if isinstance(t, str)][:8],
    }


def parse_full(raw: Any) -> dict[str, dict[str, Any]]:
    """championFull.json → {id: fiche compacte}. Les entrées invalides sont ignorées (jamais d'exception)."""
    out: dict[str, dict[str, Any]] = {}
    data = (raw or {}).get("data") if isinstance(raw, dict) else None
    for c in (data.values() if isinstance(data, dict) else []):
        try:
            n = normalize(c)
        except Exception:  # noqa: BLE001 — une fiche malformée ne doit pas casser les autres
            n = None
        if n:
            out[n["id"]] = n
    return out


def valid_cache(data: Any) -> bool:
    """Structure du fichier cache : schéma, version, et au moins une fiche exploitable."""
    if not isinstance(data, dict) or data.get("schema") != SCHEMA or not isinstance(data.get("champs"), dict):
        return False
    champs = data["champs"]
    if not champs or not str(data.get("v") or ""):
        return False
    sample = next(iter(champs.values()))
    return isinstance(sample, dict) and bool(sample.get("id")) and isinstance(sample.get("spells"), list)


# --- formules officielles de croissance par niveau (fonctions pures, testées) ----------------------------------------
LEVELS = 18


def growth(n: float) -> float:
    """Facteur de croissance officiel au niveau ``n`` : (n − 1) × (0,7025 + 0,0175 × (n − 1)). Niveau 1 → 0."""
    k = max(1.0, min(float(LEVELS), float(n))) - 1
    return k * (0.7025 + 0.0175 * k)


def stat_at(base: float, per: float, n: float) -> float:
    """stat = base + croissance × (n − 1) × (0,7025 + 0,0175 × (n − 1))."""
    return base + per * growth(n)


def attackspeed_at(base: float, bonus_pct: float, n: float) -> float:
    """vitesse d'attaque = base × (1 + bonus_par_niveau × (n − 1) × (0,7025 + 0,0175 × (n − 1)) / 100) ; le bonus est en %."""
    return base * (1 + bonus_pct * growth(n) / 100)


def round_half_up(x: float, dec: int = 0) -> float:
    """Arrondi « classique » (0,5 vers le haut), identique à celui du calculateur JavaScript."""
    f = 10 ** dec
    return math.floor(x * f + 0.5 + 1e-9) / f


def fr_num(x: float, dec: int = 0) -> str:
    """Nombre dans la langue courante, zéros inutiles retirés : 2,5 (2.5 en anglais) ; 590 ; 0,668."""
    s = f"{round_half_up(x, dec):.{dec}f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return localize_number("0" if s in ("-0", "") else s)


# clé, libellé, complément du nom (« plus de PV »), champ de base, champ de croissance, mode, décimales, unité
STAT_DEFS: tuple[tuple[str, str, str, str, str, str, int, str], ...] = (
    ("hp", lazy_gettext("Points de vie"), lazy_gettext("de PV"), "hp", "hpperlevel", "lin", 0, ""),
    ("mp", lazy_gettext("Ressource"), lazy_gettext("de ressource"), "mp", "mpperlevel", "lin", 0, ""),
    ("armor", lazy_gettext("Armure"), lazy_gettext("d'armure"), "armor", "armorperlevel", "lin", 0, ""),
    ("spellblock", lazy_gettext("Résistance magique"), lazy_gettext("de résistance magique"), "spellblock", "spellblockperlevel", "lin", 0, ""),
    ("attackdamage", lazy_gettext("Dégâts d'attaque"), lazy_gettext("de dégâts d'attaque"), "attackdamage", "attackdamageperlevel", "lin", 0, ""),
    ("attackspeed", lazy_gettext("Vitesse d'attaque"), lazy_gettext("de vitesse d'attaque"), "attackspeed", "attackspeedperlevel", "as", 3, ""),
    ("attackrange", lazy_gettext("Portée"), lazy_gettext("de portée"), "attackrange", "", "flat", 0, ""),
    ("movespeed", lazy_gettext("Vitesse de déplacement"), lazy_gettext("de vitesse de déplacement"), "movespeed", "", "flat", 0, ""),
    ("hpregen", lazy_gettext("Régénération des PV par 5 s"), lazy_gettext("de régénération de PV"), "hpregen", "hpregenperlevel", "lin", 1, ""),
    ("mpregen", lazy_gettext("Régénération de ressource par 5 s"), lazy_gettext("de régénération de ressource"), "mpregen", "mpregenperlevel", "lin", 1, ""),
    ("crit", lazy_gettext("Coup critique"), lazy_gettext("de coup critique"), "crit", "critperlevel", "lin", 0, " %"),
)
POP_NEEDS = {"mp": "mp", "mpregen": "mp"}  # comparés seulement aux champions qui ont une ressource
RES_MAX = 5000  # au-delà (Viego : 10000), la « ressource » est factice et fausserait toute comparaison


def has_resource(stats: dict[str, Any]) -> bool:
    """Vrai si le champion a une vraie réserve de ressource (mana, énergie…) comparable aux autres."""
    return 0 < _num((stats or {}).get("mp")) < RES_MAX


def stat_value(stats: dict[str, Any], d: tuple[str, str, str, str, str, str, int, str], n: float) -> float:
    base = _num(stats.get(d[3]))
    per = _num(stats.get(d[4])) if d[4] else 0.0
    if d[5] == "as":
        return attackspeed_at(base, per, n)
    return base if d[5] == "flat" else stat_at(base, per, n)


def resource_labels(partype: str) -> tuple[str, str]:
    """(libellé, complément) de la ressource : « Mana » / « Énergie » ; autre ressource : libellé générique."""
    p = (partype or "").strip()
    if p.lower() == "mana":
        return "Mana", _("de mana")
    if p.lower() in ("énergie", "energie"):  # i18n: ok (saisie)
        return _("Énergie"), _("d'énergie")
    return _("Ressource"), _("de ressource")


def population(champs: dict[str, dict[str, Any]]) -> dict[str, list[tuple[float, float]]]:
    """Par statistique, (base, croissance) de tous les champions (mp/mpregen : ceux qui ont une ressource)."""
    out: dict[str, list[tuple[float, float]]] = {d[0]: [] for d in STAT_DEFS}
    for c in champs.values():
        st = c.get("stats") or {}
        for d in STAT_DEFS:
            if d[0] in POP_NEEDS and not has_resource(st):
                continue
            out[d[0]].append((_num(st.get(d[3])), _num(st.get(d[4])) if d[4] else 0.0))
    return out


def pop_values(pop: list[tuple[float, float]], d: tuple[str, str, str, str, str, str, int, str], n: float) -> list[float]:
    """Valeurs de la population au niveau ``n`` (même formule que ``stat_value``)."""
    if d[5] == "as":
        return [attackspeed_at(b, p, n) for b, p in pop]
    if d[5] == "flat":
        return [b for b, _ in pop]
    return [stat_at(b, p, n) for b, p in pop]


def compare(values: list[float], v: float, dec: int = 0) -> dict[str, Any]:
    """Position de ``v`` parmi ``values`` (à l'arrondi d'affichage près) : parts strictement en dessous / au-dessus,
    moyenne et maximum. Une valeur égale à celle d'autres champions n'est ni « plus » ni « moins »."""
    n = len(values)
    if not n:
        return {"n": 0, "lower": 0, "higher": 0, "mean": 0.0, "max": 0.0}
    r = [round_half_up(x, dec) for x in values]
    rv = round_half_up(v, dec)
    lower = sum(1 for x in r if x < rv)
    higher = sum(1 for x in r if x > rv)
    return {"n": n, "lower": round_half_up(100 * lower / n), "higher": round_half_up(100 * higher / n),
            "mean": sum(values) / n, "max": max(values)}


def compare_text(noun: str, cmp: dict[str, Any]) -> str:
    """« Plus de PV que 80 % des champions » / « Moins de PV que 12 % » / « Dans la moyenne… »."""
    if not cmp["n"]:
        return ""
    lo, hi = int(cmp["lower"]), int(cmp["higher"])
    if lo == 0 and hi == 0:
        return _("Identique pour tous les champions")
    if lo >= hi:
        return _("Plus %(noun)s que %(lo)s %% des champions", noun=noun, lo=lo)
    return _("Moins %(noun)s que %(hi)s %% des champions", noun=noun, hi=hi)


# --- tableaux par rang des compétences (cooldownBurn / costBurn / rangeBurn : « 7/6/5 ») -------------------------
_BURN_OK = re.compile(r"^[0-9A-Za-zÀ-ÿ.,%+\- ]{1,20}$")  # i18n: ok (motif, clé ou journal)


def split_burn(raw: Any, n: int) -> list[str]:
    """« 7/6/5 » → ['7', '6', '5'] sur ``n`` rangs. Une seule valeur vaut pour tous les rangs ; une liste trop courte est
    complétée de vides (jamais inventée) ; une valeur étrange est ignorée. Aucune exception."""
    n = max(1, min(int(n or 1), 7))
    parts = [p.strip() for p in str(raw or "")[:120].split("/")]
    parts = [p if _BURN_OK.match(p) else "" for p in parts if p != ""]
    if not parts:
        return [""] * n
    if len(parts) == 1:
        return parts * n
    return (parts + [""] * n)[:n]


def _burn_cell(v: str, kind: str) -> str:
    v = (v or "").strip()
    if not v:
        return "—"
    low = v.lower()
    if kind == "range":
        if low == "self":
            return _("Personnelle")
        try:
            f = float(v.replace(",", "."))
        except ValueError:
            return localize_number(v)
        return _("Globale") if f >= 10000 else ("—" if f == 0 else fr_num(f, 3))
    try:
        f = float(v.replace(",", "."))
    except ValueError:
        return localize_number(v)
    return "—" if f == 0 else fr_num(f, 3)


def rank_table(spell: dict[str, Any]) -> dict[str, Any]:
    """Lignes par rang (délai, coût, portée) d'une compétence normalisée ; ``cols`` = colonnes qui ont au moins une
    valeur (un passif ou un sort sans coût n'affiche pas de colonne vide)."""
    n = max(1, min(int(spell.get("maxrank") or 5), 7))
    cols = {"cooldown": split_burn(spell.get("cooldown"), n), "cost": split_burn(spell.get("cost"), n),
            "range": split_burn(spell.get("range"), n)}
    cells = {k: [_burn_cell(v, k) for v in vals] for k, vals in cols.items()}
    rows = [{"rank": i + 1, **{k: cells[k][i] for k in cells}} for i in range(n)]
    return {"rows": rows, "cols": {k: any(c != "—" for c in v) for k, v in cells.items()}, "maxrank": n}


def image_keys(champ: dict[str, Any], max_skins: int = 20) -> list[tuple[str, str]]:
    """Images d'UN champion (passif, compétences, apparences) à précharger à l'ouverture de sa fiche.
    Plafond : ``max_skins`` apparences par appel (les splash de base sont déjà préchargés par ailleurs)."""
    keys: list[tuple[str, str]] = []
    p = (champ.get("passive") or {}).get("img")
    if p:
        keys.append(("passive", p))
    keys += [("spell", s["img"]) for s in champ.get("spells") or [] if s.get("img")]
    cid = champ.get("id") or ""
    skins = [s for s in champ.get("skins") or [] if s.get("num")]
    keys += [("skin", f"{cid}_{s['num']}") for s in skins[:max_skins]]
    return keys


class ChampFull:
    """Fiches Riot de tous les champions : cache disque, rafraîchissement en tâche de fond, jamais bloquant."""

    def __init__(self, dd: Any, clock: Any = time.time):
        self.dd = dd
        self.clock = clock
        self.champs: dict[str, dict[str, Any]] = {}
        self.version = ""
        self.tried_at = -1e12
        self.task: asyncio.Task | None = None
        self.loaded = False
        self.error = ""

    @property
    def path(self) -> Path | None:
        d = getattr(self.dd, "directory", None)
        return Path(d) / FILE if d is not None else None

    def load_disk(self) -> bool:
        self.loaded = True
        try:
            data = json.loads(self.path.read_text("utf-8"))  # type: ignore[union-attr]
        except (OSError, ValueError, AttributeError, TypeError):
            return False
        if not valid_cache(data):
            return False
        self.champs, self.version = data["champs"], str(data["v"])
        return True

    def ensure(self) -> None:
        if not self.loaded:
            self.load_disk()

    def save(self) -> bool:
        p = self.path
        if p is None:
            return False
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps({"schema": SCHEMA, "v": self.version, "champs": self.champs},
                                      ensure_ascii=False, separators=(",", ":")), "utf-8")
            tmp.replace(p)
            return True
        except OSError:
            log.warning("lol : écriture du cache des fiches champions impossible")
            return False

    @property
    def ready(self) -> bool:
        self.ensure()
        return bool(self.champs)

    @property
    def stale(self) -> bool:
        """Absent, ou d'une autre version que Data Dragon (une nouvelle version = nouveau rafraîchissement)."""
        self.ensure()
        cur = str(getattr(self.dd, "version", "") or "")
        return not self.champs or (bool(cur) and cur != self.version)

    @property
    def loading(self) -> bool:
        return bool(self.task and not self.task.done())

    def get(self, cid: str) -> dict[str, Any] | None:
        """Fiche d'un champion par id Data Dragon (« Ahri », « MonkeyKing »), ou None."""
        self.ensure()
        return self.champs.get(cid)

    async def refresh(self, force: bool = False) -> bool:
        """Télécharge championFull.json (fr_FR). Ne lève jamais ; True si des données sont prêtes."""
        self.ensure()
        if not force and not self.stale:
            return True
        version = str(getattr(self.dd, "version", "") or "")
        if not version or getattr(self.dd, "http", None) is None:
            return bool(self.champs)
        self.tried_at = self.clock()
        try:
            from .riot import DDRAGON
            raw = await self.dd._json(f"{DDRAGON}/cdn/{version}/data/fr_FR/championFull.json")
            champs = await asyncio.to_thread(parse_full, raw)  # ~0,2 s de CPU : hors de la boucle d'événements
            if not champs:
                raise ValueError(_("championFull.json vide ou invalide"))
            self.champs, self.version, self.error = champs, version, ""
            self.save()
            return True
        except Exception as exc:  # noqa: BLE001 — hors ligne : on garde le cache disque
            self.error = str(exc)[:120] or exc.__class__.__name__
            log.info("lol : championFull indisponible (%s)", self.error)
            return bool(self.champs)

    def schedule_refresh(self) -> bool:
        """Lance le chargement en fond si nécessaire (absent ou nouvelle version) ; jamais bloquant, espacé."""
        if not self.stale or self.clock() - self.tried_at < RETRY or self.loading:
            return False
        if not getattr(self.dd, "version", "") or getattr(self.dd, "http", None) is None:
            return False
        try:
            self.tried_at = self.clock()
            self.task = asyncio.get_running_loop().create_task(self.refresh())
        except RuntimeError:
            return False
        return True


def of(dd: Any) -> ChampFull:
    """Instance unique par DataDragon (attachée à l'objet)."""
    cf = getattr(dd, "_champfull", None)
    if cf is None:
        cf = ChampFull(dd)
        try:
            dd._champfull = cf
        except AttributeError:
            pass
    return cf
