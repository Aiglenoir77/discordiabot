"""Dictionnaires intégrés de l'AutoMod et compilation des motifs (module PUR, sans Discord ni base).

Les données vivent dans ``dictionaries/*.json`` (versionnées). Chaque entrée :
``{"terme": str, "gravite": 1|2|3, "mode": "mot"|"préfixe"|"sous-chaîne"|"domaine", "variantes": [...]}``.

Les motifs sont compilés UNE fois par configuration (cache par signature) : :func:`get_matcher`.
Le texte d'un message est normalisé en plusieurs variantes (accents/casse, l33t, séparateurs retirés). Un
pré-filtre littéral (formes compactes, simples tests d'inclusion) élimine les messages sains ; seuls les motifs des
termes candidats sont ensuite évalués.
"""
from __future__ import annotations

import json
import re
import unicodedata
from collections import OrderedDict
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

from discordiabot.i18n import _, lazy_gettext

DATA_DIR = Path(__file__).resolve().parent / "dictionaries"

MODES = {  # clé technique (stockée) → libellé affiché
    "mot": lazy_gettext("Mot entier"),
    "préfixe": lazy_gettext("Début de mot"),  # i18n: ok (clé technique)
    "sous-chaîne": lazy_gettext("N'importe où"),  # i18n: ok (clé technique)
    "domaine": lazy_gettext("Domaine de lien"),
}
SEVERITIES = {1: lazy_gettext("Légère"), 2: lazy_gettext("Moyenne"), 3: lazy_gettext("Grave")}
CUSTOM = "custom"
CUSTOM_TITLE = lazy_gettext("Mots personnalisés")
CUSTOM_RULE = lazy_gettext("ce message contient un mot interdit")

# --------------------------------------------------------------------------------------
# Normalisation
# --------------------------------------------------------------------------------------
LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"})
MENTION_RE = re.compile(r"<(?:@[!&]?|#)\d+>")
CUSTOM_EMOJI_RE = re.compile(r"<a?:\w{1,32}:\d+>")
SCHEME_URL_RE = re.compile(r"(?i)\b(?:https?|ftp)://[^\s<>\"'`|)\]]+")
_INNER_SEP_RE = re.compile(r"(?<=[^\W_])(?:[^\w\s]|_)+(?=[^\W_])")
_SPACED_RE = re.compile(r"(?<!\S)[^\W_](?: [^\W_]){2,}(?!\S)")
_WORD_SPLIT_RE = re.compile(r"[\W_]+")


def strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def normalize_text(text: str, leet: bool = True) -> str:
    """Minuscules, sans accents (NFKD), l33t basique traduit. « Ça Pu3 » → « ca pue »."""
    text = strip_accents(text or "").casefold()
    text = text.replace("ß", "ss").replace("œ", "oe").replace("æ", "ae")  # i18n: ok (valeur technique)
    return text.translate(LEET) if leet else text


def join_spaced_letters(text: str) -> str:
    """« c o n n a r d » → « connard » (suites d'au moins 3 lettres isolées séparées par des espaces)."""
    return _SPACED_RE.sub(lambda m: m.group(0).replace(" ", ""), text)


def remove_inner_separators(text: str) -> str:
    """« c.o.n-n_a*r*d » → « connard » (séparateurs entre deux lettres retirés, espaces conservés)."""
    return _INNER_SEP_RE.sub("", text)


def collapse_repeats(text: str) -> str:
    """« fuuuuck » → « fuck » (toute lettre répétée réduite à une seule)."""
    return re.sub(r"(.)\1+", r"\1", text)


def text_variants(content: str, bypass: bool = True) -> list[str]:
    """Formes du message confrontées aux motifs (sans doublons). Mentions, emojis et URL complètes retirés."""
    base = SCHEME_URL_RE.sub(" ", content or "")
    base = CUSTOM_EMOJI_RE.sub(" ", MENTION_RE.sub(" ", base))
    out = [normalize_text(base, leet=False)]
    if bypass:
        leet = normalize_text(base, leet=True)
        out += [leet, join_spaced_letters(remove_inner_separators(leet)),
                join_spaced_letters(remove_inner_separators(out[0]))]
    seen: list[str] = []
    for t in out:
        if t not in seen:
            seen.append(t)
    return seen


def term_words(term: str) -> list[str]:
    return [w for w in _WORD_SPLIT_RE.split(normalize_text(term, leet=False)) if w]


def canonical(term: str) -> str:
    """Forme de comparaison d'un terme (« Lèche-cul » → « leche cul »)."""
    return " ".join(term_words(term))


def term_regex(term: str, mode: str, bypass: bool = True) -> str | None:
    """Expression régulière (texte) d'un terme. Lettres répétables si ``bypass`` ; espaces souples."""
    words = term_words(term)
    if not words:
        return None
    rep = "+" if bypass else ""
    body = (r"[\W_]*" if bypass else r"[\W_]+").join("".join(re.escape(c) + rep for c in w) for w in words)
    if mode == "mot":
        return rf"(?<![^\W_]){body}(?![^\W_])"
    if mode == "préfixe":  # i18n: ok (valeur technique)
        return rf"(?<![^\W_]){body}[^\W_]*"
    return body  # sous-chaîne


_STRIP_RE = re.compile(r"[\W_]+")
_RUNS_RE = re.compile(r"(.)\1+")


def skeleton_text(text: str) -> str:
    """Forme compacte pour le pré-filtre : sans séparateurs ni espaces, lettres répétées réduites."""
    return _RUNS_RE.sub(r"\1", _STRIP_RE.sub("", text))


def mask(term: str) -> str:
    """« connard » → « c*****d » ; chaque mot masqué séparément."""
    def one(w: str) -> str:
        if len(w) <= 2:
            return w[:1] + "*" * (len(w) - 1)
        return w[0] + "*" * (len(w) - 2) + w[-1]
    return " ".join(one(w) for w in (term or "").split(" "))


def parse_custom_word(raw: str, severity: Any = 2, mode: str | None = None) -> dict[str, Any] | None:
    """Mot personnalisé depuis une saisie. Accepte l'ancienne syntaxe « pute* » (préfixe), « *x* » (n'importe où)
    et « terme;gravité »."""
    raw = (raw or "").strip()
    if ";" in raw:
        raw, _, sev = raw.partition(";")
        severity = sev.strip() or severity
    raw = raw.strip()
    try:
        sev = min(3, max(1, int(severity)))
    except (TypeError, ValueError):
        sev = 2
    if mode not in ("mot", "préfixe", "sous-chaîne"):  # i18n: ok (valeur technique)
        mode = "mot"
        if raw.startswith("*") and raw.endswith("*") and len(raw) > 2:
            mode = "sous-chaîne"  # i18n: ok (valeur technique)
        elif raw.endswith("*"):
            mode = "préfixe"  # i18n: ok (valeur technique)
        elif raw.startswith("*"):
            mode = "sous-chaîne"  # i18n: ok (valeur technique)
    term = raw.strip("*").strip()[:60]
    if not term_words(term):
        return None
    return {"terme": term, "gravite": sev, "mode": mode}


# --------------------------------------------------------------------------------------
# Chargement des dictionnaires
# --------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Entry:
    category: str
    term: str
    severity: int
    mode: str
    variants: tuple[str, ...] = ()

    @property
    def key(self) -> str:
        return f"{self.category}:{canonical(self.term)}"

    @property
    def forms(self) -> tuple[str, ...]:
        return (self.term, *self.variants)

    @property
    def masked(self) -> str:
        return mask(self.term)


#: textes affichés des catégories (titre, description, règle) : les JSON restent la source des données.
_CATEGORY_TEXTS = {
    'harassment': (
        lazy_gettext('Harcèlement & incitation'),
        lazy_gettext('Incitations au suicide ou à se faire du mal, souhaits de mort, menaces personnelles et menaces de divulgation (doxx). « Je vais te tuer » en jeu reste toléré.'),
        lazy_gettext('le harcèlement et les incitations à se faire du mal sont interdits'),
    ),
    'hate_en': (
        lazy_gettext('Hate speech & slurs'),
        lazy_gettext('Injures racistes, antisémites, homophobes, transphobes et sexistes anglaises, slogans haineux.'),
        lazy_gettext('les propos haineux ou discriminatoires sont interdits'),
    ),
    'hate_fr': (
        lazy_gettext('Propos haineux & discriminatoires'),
        lazy_gettext('Injures racistes, antisémites, homophobes, transphobes, sexistes et validistes, apologie du nazisme.'),
        lazy_gettext('les propos haineux ou discriminatoires sont interdits'),
    ),
    'insults_en': (
        lazy_gettext('Insults & profanity'),
        lazy_gettext("Insultes anglaises adressées à quelqu'un. « fuck », « shit », « damn » employés seuls comme exclamation sont tolérés ; les formes dirigées (« fuck you ») ne le sont pas."),
        lazy_gettext('les insultes ne sont pas tolérées ici'),
    ),
    'insults_fr': (
        lazy_gettext('Insultes & grossièretés'),
        lazy_gettext("Insultes adressées à quelqu'un. Les jurons d'exclamation (putain, merde, bordel) et l'argot de jeu (tuer, défoncer, niquer une partie) sont volontairement tolérés."),
        lazy_gettext('les insultes ne sont pas tolérées ici'),
    ),
    'scam': (
        lazy_gettext('Arnaques & hameçonnage'),
        lazy_gettext('Phrases typiques des arnaques (Nitro gratuit, cadeaux Steam, airdrops, faux signalements) et domaines sosies de Discord et Steam. Utilisé par le filtre « Arnaques & hameçonnage ».'),
        lazy_gettext("message d'arnaque détecté : ne clique sur aucun lien"),
    ),
    'sexual_en': (
        lazy_gettext('Explicit sexual content'),
        lazy_gettext('Propos sexuels explicites anglais, sollicitations et sites pornographiques connus.'),
        lazy_gettext('le contenu sexuel explicite est interdit ici'),
    ),
    'sexual_fr': (
        lazy_gettext('Contenu sexuel explicite'),
        lazy_gettext('Propos sexuels explicites, sollicitations et liens vers du contenu pornographique.'),
        lazy_gettext('le contenu sexuel explicite est interdit ici'),
    ),
}


@dataclass(frozen=True)
class Category:
    id: str
    raw_title: str
    lang: str
    icon: str
    order: int
    raw_description: str
    raw_rule: str
    entries: tuple[Entry, ...]
    extra: dict[str, Any] = field(default_factory=dict, hash=False, compare=False)

    def _text(self, index: int, raw: str) -> str:
        texts = _CATEGORY_TEXTS.get(self.id)
        return str(texts[index]) if texts else raw

    @property
    def title(self) -> str:
        return self._text(0, self.raw_title)

    @property
    def description(self) -> str:
        return self._text(1, self.raw_description)

    @property
    def rule(self) -> str:
        return self._text(2, self.raw_rule)

    @property
    def label(self) -> str:
        return f"{self.title} · {self.lang.upper()}"

    @property
    def severities(self) -> str:
        sev = sorted({e.severity for e in self.entries})
        return "–".join(str(s) for s in (sev[0], sev[-1])) if len(sev) > 1 else str(sev[0]) if sev else "—"


@lru_cache(maxsize=1)
def load_categories() -> "OrderedDict[str, Category]":
    cats: list[Category] = []
    for path in sorted(DATA_DIR.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if "entrees" not in data:
            continue
        cid = data["id"]
        entries = tuple(
            Entry(cid, e["terme"], int(e.get("gravite", 2)), e.get("mode", "mot"), tuple(e.get("variantes") or ()))
            for e in data["entrees"]
        )
        extra = {k: v for k, v in data.items() if k not in ("id", "titre", "langue", "icone", "ordre",
                                                              "description", "regle", "entrees")}
        cats.append(Category(cid, data["titre"], data.get("langue", ""), data.get("icone", ""),
                             int(data.get("ordre", 99)), data.get("description", ""), data.get("regle", ""),
                             entries, extra))
    cats.sort(key=lambda c: c.order)
    return OrderedDict((c.id, c) for c in cats)


@lru_cache(maxsize=1)
def builtin_whitelist() -> tuple[str, ...]:
    data = json.loads((DATA_DIR / "whitelist.json").read_text(encoding="utf-8"))
    return tuple(data.get("mots") or ())


def word_categories() -> list[str]:
    """Catégories gérées par le filtre « Mots interdits » (tout sauf les arnaques)."""
    return [c for c in load_categories() if c != "scam"]


def category_title(cid: str) -> str:
    if cid == CUSTOM:
        return str(CUSTOM_TITLE)
    cat = load_categories().get(cid)
    return cat.label if cat else cid


def category_rule(cid: str) -> str:
    cat = load_categories().get(cid)
    return cat.rule if cat else str(CUSTOM_RULE)


def all_entries() -> dict[str, Entry]:
    return {e.key: e for c in load_categories().values() for e in c.entries}


# --------------------------------------------------------------------------------------
# Domaines d'hameçonnage
# --------------------------------------------------------------------------------------
_CONFUSABLES = (("rn", "m"), ("vv", "w"), ("cl", "d"), ("1", "i"), ("l", "i"), ("|", "i"), ("!", "i"),
                ("0", "o"), ("3", "e"), ("4", "a"), ("5", "s"), ("7", "t"))


def skeleton(label: str) -> str:
    s = label.lower().replace("-", "").replace(".", "")
    for a, b in _CONFUSABLES:
        s = s.replace(a, b)
    return s


def _is_official(host: str, officials: Iterable[str]) -> bool:
    return any(host == d or host.endswith("." + d) for d in officials)


# --------------------------------------------------------------------------------------
# Correspondances
# --------------------------------------------------------------------------------------
@dataclass
class Hit:
    category: str
    term: str
    severity: int
    matched: str
    mode: str
    key: str = ""

    @property
    def source(self) -> str:
        return _("personnalisé") if self.category == CUSTOM else _("dictionnaire")

    @property
    def category_title(self) -> str:
        return category_title(self.category)

    @property
    def masked(self) -> str:
        return mask(self.term)


class Matcher:
    """Motifs pré-compilés pour un ensemble d'entrées (dictionnaires actifs + mots personnalisés)."""

    def __init__(self, entries: Iterable[Entry], *, bypass: bool = True, whitelist: Iterable[str] = (),
                 custom_whitelist: Iterable[str] = (), domain_entries: Iterable[Entry] = (),
                 scam_meta: dict[str, Any] | None = None, detect_domains: bool = True):
        self.bypass = bypass
        wl_exact = {canonical(w.strip("*")) for w in custom_whitelist if w.strip("* ")}
        self.items: list[tuple[Entry, re.Pattern[str]]] = []
        alts: list[str] = []
        for e in entries:
            parts: list[str] = []
            for form in e.forms:
                if canonical(form) in wl_exact:
                    continue
                rx = term_regex(form, e.mode, bypass)
                if rx:
                    parts.append(rx)
            if not parts:
                continue
            pat = "|".join(f"(?:{p})" for p in parts)
            self.items.append((e, re.compile(pat)))
            alts.append(pat)
        self.any = bool(alts)
        # Pré-filtre littéral : si le motif d'un terme touche une variante, la forme compacte du terme est
        # forcément contenue dans la forme compacte de cette variante.
        self.quick: list[tuple[str, int]] = sorted(
            {(skeleton_text(canonical(f)), i) for i, (e, _) in enumerate(self.items) for f in e.forms})
        # Liste blanche : intégrée (suffixe libre) + personnalisée (mot exact, « * » final = suffixe libre).
        wl_parts = [re.escape(canonical(w)).replace(r"\ ", r"[\W_]+") + r"[^\W_]*" for w in whitelist if canonical(w)]
        for w in custom_whitelist:
            c = canonical(w.strip("*"))
            if c:
                wl_parts.append(re.escape(c).replace(r"\ ", r"[\W_]+") + (r"[^\W_]*" if w.endswith("*") else r"(?![^\W_])"))
        self.whitelist = re.compile(r"(?<![^\W_])(?:" + "|".join(wl_parts) + ")") if wl_parts else None
        # Domaines
        self.domain_entries = [e for e in domain_entries] if detect_domains else []
        meta = scam_meta or {}
        self.brands = tuple(meta.get("marques") or ()) if detect_domains else ()
        self.baits = tuple(meta.get("appats") or ())
        self.officials = tuple(meta.get("officiels") or ())

    def scan(self, content: str) -> list[Hit]:
        """Toutes les entrées touchées (une par entrée), de la plus grave à la moins grave."""
        if not self.any or not content:
            return []
        variants = text_variants(content, self.bypass)
        if self.whitelist is not None:
            variants = [self.whitelist.sub(" ", v) for v in variants]
        compact = "\x00".join(skeleton_text(v) for v in variants)
        candidates = sorted({i for sk, i in self.quick if sk in compact})
        if not candidates:
            return []
        hits: list[Hit] = []
        for e, pat in (self.items[i] for i in candidates):
            for v in variants:
                m = pat.search(v)
                if m:
                    hits.append(Hit(e.category, e.term, e.severity, m.group(0).strip(), e.mode, e.key))
                    break
        hits.sort(key=lambda h: -h.severity)
        return hits

    def scan_hosts(self, hosts: Iterable[str]) -> list[Hit]:
        """Domaines d'hameçonnage : liste connue + sosies de marques + marque accompagnée d'un appât."""
        hits: list[Hit] = []
        for host in hosts:
            host = (host or "").lower()
            if not host or _is_official(host, self.officials):
                continue
            labels = host.split(".")
            raw = "-".join(labels[:-1]) if len(labels) > 1 else host
            hit: Hit | None = None
            for e in self.domain_entries:
                for form in e.forms:
                    if form.lower() in raw:
                        hit = Hit("scam", e.term, e.severity, host, "domaine", e.key)
                        break
                if hit:
                    break
            if hit is None:
                compact = raw.replace("-", "")
                skel = skeleton(raw)
                for brand in self.brands:
                    if any(f"{brand}.{tld}." in host + "." for tld in ("com", "net", "gg")) and \
                            not _is_official(host, self.officials):
                        hit = Hit("scam", _("faux domaine %(brand)s", brand=brand), 3, host, "domaine", "scam:motif")
                    elif brand in skel and brand not in compact:
                        hit = Hit("scam", _("sosie de %(brand)s", brand=brand), 3, host, "domaine", "scam:motif")
                    elif brand in compact and any(b in compact.replace(brand, " ") for b in self.baits):
                        hit = Hit("scam", _("%(brand)s + appât", brand=brand), 3, host, "domaine", "scam:motif")
                    if hit:
                        break
            if hit and all(h.matched != host for h in hits):
                hits.append(hit)
        return hits


#: cache signature → Matcher (les configurations changent rarement)
_CACHE: "OrderedDict[str, Matcher]" = OrderedDict()
_CACHE_MAX = 8


def matcher_signature(words_cfg: dict[str, Any], scam_cfg: dict[str, Any], disabled: Iterable[str]) -> str:
    keys = ("categories", "min_severity", "detect_bypass", "custom_words", "whitelist", "words", "whole_word")
    return json.dumps({"w": {k: words_cfg.get(k) for k in keys},
                       "s": {k: scam_cfg.get(k) for k in ("enabled", "phrases", "domains")},
                       "d": sorted(disabled or [])}, sort_keys=True, ensure_ascii=False, default=str)


def build_matcher(words_cfg: dict[str, Any], scam_cfg: dict[str, Any], disabled: Iterable[str] = ()) -> Matcher:
    cats = load_categories()
    disabled = set(disabled or ())
    active = words_cfg.get("categories") or {}
    try:
        min_sev = int(words_cfg.get("min_severity", 1))
    except (TypeError, ValueError):
        min_sev = 1
    entries: list[Entry] = []
    for cid, cat in cats.items():
        if cid == "scam":
            continue
        if not active.get(cid):
            continue
        entries += [e for e in cat.entries if e.severity >= min_sev and e.key not in disabled]
    scam = cats.get("scam")
    domain_entries: list[Entry] = []
    if scam is not None:
        if scam_cfg.get("phrases", True):
            entries += [e for e in scam.entries if e.mode != "domaine" and e.key not in disabled]
        domain_entries = [e for e in scam.entries if e.mode == "domaine" and e.key not in disabled]
    for w in custom_words(words_cfg):
        entries.append(Entry(CUSTOM, w["terme"], int(w["gravite"]), w["mode"]))
    return Matcher(entries, bypass=bool(words_cfg.get("detect_bypass", True)), whitelist=builtin_whitelist(),
                   custom_whitelist=words_cfg.get("whitelist") or [], domain_entries=domain_entries,
                   scam_meta=scam.extra if scam else None, detect_domains=bool(scam_cfg.get("domains", True)))


def custom_words(words_cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """Mots personnalisés normalisés (+ ancienne liste « words » de chaînes, si présente)."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    legacy_mode = None if words_cfg.get("whole_word", True) else "sous-chaîne"  # i18n: ok (valeur technique)
    raw: list[Any] = list(words_cfg.get("custom_words") or []) + list(words_cfg.get("words") or [])
    for w in raw:
        if isinstance(w, dict):
            item = parse_custom_word(str(w.get("terme", "")), w.get("gravite", 2), w.get("mode"))
        else:
            item = parse_custom_word(str(w), 2, legacy_mode if not str(w).endswith("*") else None)
        if item and canonical(item["terme"]) not in seen:
            seen.add(canonical(item["terme"]))
            out.append(item)
    return out[:1000]


def get_matcher(words_cfg: dict[str, Any], scam_cfg: dict[str, Any], disabled: Iterable[str] = ()) -> Matcher:
    sig = matcher_signature(words_cfg, scam_cfg, disabled)
    m = _CACHE.get(sig)
    if m is None:
        m = build_matcher(words_cfg, scam_cfg, disabled)
        _CACHE[sig] = m
        while len(_CACHE) > _CACHE_MAX:
            _CACHE.popitem(last=False)
    else:
        _CACHE.move_to_end(sig)
    return m


# --------------------------------------------------------------------------------------
# AutoMod natif de Discord : mots-clés
# --------------------------------------------------------------------------------------
NATIVE_MAX_KEYWORDS = 1000
NATIVE_MAX_LEN = 60
NATIVE_MAX_ALLOW = 100


def native_keyword(form: str, mode: str) -> str | None:
    """Syntaxe Discord : « mot » = mot entier, « mot* » = préfixe, « *mot* » = n'importe où."""
    words = term_words(form)
    if not words:
        return None
    kw = " ".join(words)
    if mode == "préfixe":  # i18n: ok (valeur technique)
        kw += "*"
    elif mode == "sous-chaîne":  # i18n: ok (valeur technique)
        kw = f"*{kw}*"
    return kw if len(kw) <= NATIVE_MAX_LEN else None


def native_keywords(words_cfg: dict[str, Any], disabled: Iterable[str] = ()) -> list[str]:
    """Termes de gravité 3 des catégories actives (hors arnaques/domaines) + mots personnalisés, ≤ 1000."""
    disabled = set(disabled or ())
    active = words_cfg.get("categories") or {}
    wl = {canonical(w.strip("*")) for w in words_cfg.get("whitelist") or []}
    out: list[str] = []

    def add(form: str, mode: str) -> None:
        if canonical(form) in wl:
            return
        kw = native_keyword(form, mode)
        if kw and kw not in out:
            out.append(kw)

    for w in custom_words(words_cfg):
        add(w["terme"], w["mode"])
    for cid, cat in load_categories().items():
        if cid == "scam" or not active.get(cid):
            continue
        for e in cat.entries:
            if e.severity >= 3 and e.key not in disabled and e.mode != "domaine":
                for form in e.forms:
                    add(form, e.mode)
    return out[:NATIVE_MAX_KEYWORDS]


def native_allow_list(words_cfg: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for w in words_cfg.get("whitelist") or []:
        c = canonical(w.strip("*"))
        if c and len(c) <= NATIVE_MAX_LEN and c not in out:
            out.append(c)
    return out[:NATIVE_MAX_ALLOW]
