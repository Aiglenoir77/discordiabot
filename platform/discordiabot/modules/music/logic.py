"""Logique pure du module Musique & radios : validation, permissions, départ automatique, autocomplétion."""
from __future__ import annotations

import time
import unicodedata
from typing import Any, Callable, Iterable
from urllib.parse import urlparse

from discordiabot.i18n import _, lazy_gettext

CATEGORIES: tuple[str, ...] = (  # i18n: ok (catégories enregistrées avec les stations)
    "Hits FR", "Rap / Urbain", "Électro", "Rock", "Lo-fi / chill", "Jeux vidéo / OST", "Info", "Jazz / Classique",  # i18n: ok (données enregistrées)
)
DEFAULT_CATEGORY = "Divers"  # i18n: ok (valeur enregistrée)

VOLUME_MIN, VOLUME_MAX, VOLUME_STEP = 0, 150, 10
NAME_MAX, CATEGORY_MAX, URL_MAX = 80, 40, 500

#: Types de contenu acceptés pour un flux audio (en plus de audio/*).
STREAM_TYPES = (
    "application/vnd.apple.mpegurl", "application/x-mpegurl", "application/ogg", "audio/x-mpegurl",
)

# Radios préremplies, vérifiées le 2026-12-01 (HTTP 200 + type audio). Clé : (nom, catégorie, flux, site).
DEFAULT_STATIONS: list[tuple[str, str, str, str]] = [  # i18n: ok (noms de stations, données enregistrées)
    ("NRJ", "Hits FR", "https://scdn.nrjaudio.fm/adwz2/fr/30001/mp3_128.mp3", "https://www.nrj.fr"),
    ("Fun Radio", "Hits FR", "https://icecast.funradio.fr/fun-1-44-128", "https://www.funradio.fr"),
    ("Europe 2", "Hits FR", "https://europe2.lmn.fm/europe2.mp3", "https://www.europe2.fr"),
    ("RFM", "Hits FR", "https://rfm.lmn.fm/rfm.mp3", "https://www.rfm.fr"),
    ("Skyrock", "Rap / Urbain", "https://icecast.skyrock.net/s/natio_mp3_128k", "https://skyrock.fm"),
    ("Mouv'", "Rap / Urbain", "https://icecast.radiofrance.fr/mouv-midfi.mp3", "https://www.radiofrance.fr/mouv"),
    ("Générations", "Rap / Urbain", "https://generationfm.ice.infomaniak.ch/generationfm-high.mp3",  # i18n: ok (données enregistrées)
     "https://generations.fr"),
    ("FIP Hip-Hop", "Rap / Urbain", "https://icecast.radiofrance.fr/fiphiphop-midfi.mp3",
     "https://www.radiofrance.fr/fip"),
    ("FIP Électro", "Électro", "https://icecast.radiofrance.fr/fipelectro-midfi.mp3", "https://www.radiofrance.fr/fip"),  # i18n: ok (données enregistrées)
    ("SomaFM Beat Blender", "Électro", "https://ice2.somafm.com/beatblender-128-mp3", "https://somafm.com/beatblender/"),  # i18n: ok (données enregistrées)
    ("FIP Rock", "Rock", "https://icecast.radiofrance.fr/fiprock-midfi.mp3", "https://www.radiofrance.fr/fip"),
    ("OÜI FM", "Rock", "https://ouifm.ice.infomaniak.ch/ouifm-high.mp3", "https://www.ouifm.fr"),  # i18n: ok (données enregistrées)
    ("RTL2", "Rock", "https://icecast.rtl2.fr/rtl2-1-44-128", "https://www.rtl2.fr"),
    ("Lofi (laut.fm)", "Lo-fi / chill", "https://lofi.stream.laut.fm/lofi", "https://laut.fm/lofi"),
    ("Chillhop (FluxFM)", "Lo-fi / chill", "https://streams.fluxfm.de/Chillhop/mp3-128/streams.fluxfm.de/",
     "https://www.fluxfm.de"),
    ("SomaFM Groove Salad", "Lo-fi / chill", "https://ice2.somafm.com/groovesalad-128-mp3",
     "https://somafm.com/groovesalad/"),
    ("Rainwave (toutes)", "Jeux vidéo / OST", "https://relay.rainwave.cc/all.mp3", "https://rainwave.cc"),  # i18n: ok (données enregistrées)
    ("Rainwave OC ReMix", "Jeux vidéo / OST", "https://relay.rainwave.cc/ocremix.mp3", "https://rainwave.cc/ocremix/"),  # i18n: ok (données enregistrées)
    ("Gensokyo Radio", "Jeux vidéo / OST", "https://stream.gensokyoradio.net/1/", "https://gensokyoradio.net"),  # i18n: ok (données enregistrées)
    ("franceinfo", "Info", "https://icecast.radiofrance.fr/franceinfo-midfi.mp3", "https://www.francetvinfo.fr"),
    ("France Inter", "Info", "https://icecast.radiofrance.fr/franceinter-midfi.mp3",
     "https://www.radiofrance.fr/franceinter"),
    ("FIP", "Jazz / Classique", "https://icecast.radiofrance.fr/fip-midfi.mp3", "https://www.radiofrance.fr/fip"),
    ("FIP Jazz", "Jazz / Classique", "https://icecast.radiofrance.fr/fipjazz-midfi.mp3", "https://www.radiofrance.fr/fip"),
    ("TSF Jazz", "Jazz / Classique", "https://tsfjazz.ice.infomaniak.ch/tsfjazz-high.mp3", "https://www.tsfjazz.com"),
    ("Radio Classique", "Jazz / Classique", "https://radioclassique.ice.infomaniak.ch/radioclassique-high.mp3",
     "https://www.radioclassique.fr"),
]


class ValidationError(ValueError):
    """Saisie invalide ; le message est affichable tel quel."""


def clean_text(value: Any, limit: int) -> str:
    text = " ".join(str(value or "").split())
    return text[:limit]


def parse_int(value: Any, default: int, lo: int, hi: int) -> int:
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, n))


def clamp_volume(value: Any, default: int = 50) -> int:
    return parse_int(value, default, VOLUME_MIN, VOLUME_MAX)


def is_http_url(value: str) -> bool:
    try:
        p = urlparse(value)
    except ValueError:
        return False
    return p.scheme in ("http", "https") and bool(p.netloc) and " " not in value


def validate_station(name: Any, category: Any, stream_url: Any, homepage: Any = "",
                     logo_url: Any = "") -> dict[str, str]:
    """Nettoie et valide une station ; lève ValidationError avec un message en français."""
    name_s = clean_text(name, NAME_MAX)
    if not name_s:
        raise ValidationError(_("Le nom de la station est obligatoire."))
    category_s = clean_text(category, CATEGORY_MAX) or DEFAULT_CATEGORY
    url = str(stream_url or "").strip()
    if not url:
        raise ValidationError(_("L'adresse du flux est obligatoire."))
    if len(url) > URL_MAX or not is_http_url(url):
        raise ValidationError(_("L'adresse du flux doit commencer par http:// ou https://."))
    out = {"name": name_s, "category": category_s, "stream_url": url}
    for key, raw in (("homepage", homepage), ("logo_url", logo_url)):
        v = str(raw or "").strip()
        if v and (len(v) > URL_MAX or not is_http_url(v)):
            if key == "homepage":
                raise ValidationError(_("L'adresse du site doit commencer par http:// ou https://."))
            raise ValidationError(_("L'adresse du logo doit commencer par http:// ou https://."))
        out[key] = v
    return out


def is_stream_content_type(content_type: str | None) -> bool:
    ct = (content_type or "").split(";")[0].strip().lower()
    return ct.startswith("audio/") or ct in STREAM_TYPES


# --- permissions -------------------------------------------------------------------------------
MOD_PERMS = ("administrator", "manage_guild", "manage_channels", "move_members")


def is_moderator(perms: Any) -> bool:
    if perms is None:
        return False
    if isinstance(perms, dict):
        return any(perms.get(p) for p in MOD_PERMS)
    return any(bool(getattr(perms, p, False)) for p in MOD_PERMS)


def has_dj(role_ids: Iterable[Any], dj_role_id: Any) -> bool:
    dj = str(dj_role_id or "").strip()
    return bool(dj) and dj in {str(r) for r in role_ids}


def can_start(role_ids: Iterable[Any], perms: Any, cfg: dict[str, Any]) -> bool:
    """Lancer une radio : tout le monde, sauf si le rôle DJ est exigé (DJ ou modérateur)."""
    if not cfg.get("dj_only") or not str(cfg.get("dj_role_id") or "").strip():
        return True
    return has_dj(role_ids, cfg.get("dj_role_id")) or is_moderator(perms)


def can_control(user_id: Any, role_ids: Iterable[Any], perms: Any, cfg: dict[str, Any],
                started_by: Any, other_listeners: int) -> bool:
    """Arrêter, changer de station ou de volume.

    Seul dans le salon (ou personne n'écoute) : quiconque peut lancer une radio. Sinon : le lanceur,
    le rôle DJ ou un modérateur."""
    role_ids = list(role_ids)
    if not can_start(role_ids, perms, cfg):
        return False
    if other_listeners <= 0:
        return True
    if started_by is not None and str(user_id) == str(started_by):
        return True
    return has_dj(role_ids, cfg.get("dj_role_id")) or is_moderator(perms)


# --- départ automatique ------------------------------------------------------------------------
class EmptyTracker:
    """Mémorise depuis quand le salon du bot est vide ; dit quand partir (horloge injectable)."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self.empty_since: float | None = None

    def reset(self) -> None:
        self.empty_since = None

    def update(self, listeners: int, delay_minutes: float) -> bool:
        """Renvoie True s'il faut quitter le salon."""
        if listeners > 0:
            self.empty_since = None
            return False
        now = self.clock()
        if self.empty_since is None:
            self.empty_since = now
        return now - self.empty_since >= max(0.0, float(delay_minutes)) * 60

    def remaining(self, delay_minutes: float) -> float | None:
        if self.empty_since is None:
            return None
        return max(0.0, float(delay_minutes) * 60 - (self.clock() - self.empty_since))


# --- autocomplétion ----------------------------------------------------------------------------
def fold(text: Any) -> str:
    """Minuscules sans accents, pour comparer « electro » et « Électro »."""
    norm = unicodedata.normalize("NFKD", str(text or "").lower())
    return "".join(c for c in norm if not unicodedata.combining(c))


def match_stations(stations: list[dict[str, Any]], query: Any, limit: int = 25) -> list[dict[str, Any]]:
    """Stations actives dont le nom ou la catégorie contient la saisie ; noms commençant par la saisie d'abord."""
    q = fold(query).strip()
    active = [s for s in stations if s.get("enabled", 1)]
    if not q:
        return active[:limit]
    starts, contains = [], []
    for s in active:
        name, cat = fold(s.get("name")), fold(s.get("category"))
        if name.startswith(q):
            starts.append(s)
        elif q in name or q in cat or all(w in f"{name} {cat}" for w in q.split()):
            contains.append(s)
    return (starts + contains)[:limit]


def choice_label(station: dict[str, Any]) -> str:
    return f"{station.get('name', '')} · {station.get('category', '')}"[:100]


def group_by_category(stations: list[dict[str, Any]]) -> list[tuple[str, list[dict[str, Any]]]]:
    """Regroupe par catégorie, catégories connues d'abord (ordre fixe), puis les autres."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for s in stations:
        groups.setdefault(s.get("category") or DEFAULT_CATEGORY, []).append(s)
    order = [c for c in CATEGORIES if c in groups] + sorted(c for c in groups if c not in CATEGORIES)
    return [(c, groups[c]) for c in order]


def format_duration(seconds: float) -> str:
    s = int(max(0, seconds))
    h, rem = divmod(s, 3600)
    m = rem // 60
    if h:
        return f"{h} h {m:02d}"
    if m:
        return f"{m} min"
    return _("moins d'une minute")


# --- liens libres ----------------------------------------------------------------------------
FREE_URL_MODES = {"all": lazy_gettext("Tout le monde"), "dj": lazy_gettext("Rôle DJ et modérateurs"),
                  "mods": lazy_gettext("Modérateurs uniquement")}


def can_use_url(role_ids: Iterable[Any], perms: Any, cfg: dict[str, Any]) -> bool:
    """Jouer un lien de flux libre : selon le réglage free_urls (défaut : DJ et modérateurs)."""
    mode = cfg.get("free_urls") or "dj"
    if is_moderator(perms):
        return True
    if mode == "all":
        return can_start(role_ids, perms, cfg)
    if mode == "dj":
        return has_dj(role_ids, cfg.get("dj_role_id"))
    return False


# --- file d'attente --------------------------------------------------------------------------
LOOP_MODES = ("off", "track", "queue")
LOOP_LABELS = {"off": lazy_gettext("Sans répétition"), "track": lazy_gettext("Répéter le titre"),
               "queue": lazy_gettext("Répéter la file")}
QUEUE_MAX = 500


class Queue:
    """File d'attente : liste d'éléments, position courante et mode de répétition."""

    def __init__(self) -> None:
        self.items: list[Any] = []
        self.index: int = -1
        self.loop: str = "off"

    def __len__(self) -> int:
        return len(self.items)

    @property
    def current(self) -> Any:
        return self.items[self.index] if 0 <= self.index < len(self.items) else None

    @property
    def upcoming(self) -> list[Any]:
        return self.items[self.index + 1:] if self.index >= 0 else list(self.items)

    def clear(self) -> None:
        self.items, self.index = [], -1

    def reset(self, items: Iterable[Any]) -> Any:
        """Remplace la file et se place sur le premier élément (renvoyé)."""
        self.items = list(items)[:QUEUE_MAX]
        self.index = 0 if self.items else -1
        return self.current

    def add(self, items: Iterable[Any]) -> int:
        room = QUEUE_MAX - len(self.items)
        new = list(items)[:max(0, room)]
        self.items.extend(new)
        if self.index < 0 and self.items:
            self.index = 0
        return len(new)

    def remove(self, pos: int) -> Any:
        """Retire l'élément à la position absolue pos (pas l'élément en cours). None si impossible."""
        if not 0 <= pos < len(self.items) or pos == self.index:
            return None
        item = self.items.pop(pos)
        if pos < self.index:
            self.index -= 1
        return item

    def move(self, pos: int, new_pos: int) -> bool:
        """Déplace un élément ; l'élément en cours reste l'élément en cours."""
        n = len(self.items)
        if not (0 <= pos < n and 0 <= new_pos < n) or pos == new_pos:
            return False
        current = self.current
        item = self.items.pop(pos)
        self.items.insert(new_pos, item)
        if current is not None:
            self.index = next(i for i, x in enumerate(self.items) if x is current)
        return True

    def shuffle(self, rng: Any = None) -> None:
        """Mélange les titres à venir (le titre en cours ne bouge pas)."""
        import random

        rng = rng or random.Random()
        start = self.index + 1 if self.index >= 0 else 0
        rest = self.items[start:]
        rng.shuffle(rest)
        self.items[start:] = rest

    def cycle_loop(self) -> str:
        self.loop = LOOP_MODES[(LOOP_MODES.index(self.loop) + 1) % len(LOOP_MODES)]
        return self.loop

    def advance(self, manual: bool = False) -> Any:
        """Passe à l'élément suivant selon la répétition. None = fin de la file."""
        if not self.items:
            return None
        if self.loop == "track" and not manual and self.current is not None:
            return self.current
        nxt = self.index + 1
        if nxt >= len(self.items):
            if self.loop in ("queue", "track"):
                nxt = 0
            else:
                self.index = len(self.items)
                return None
        self.index = nxt
        return self.current


def parse_library_ref(value: Any) -> tuple[str, int] | None:
    """« t:12 » (titre) ou « p:3 » (liste de lecture)."""
    s = str(value or "").strip()
    if len(s) > 2 and s[0] in "tp" and s[1] == ":" and s[2:].isdigit():
        return ("track" if s[0] == "t" else "playlist", int(s[2:]))
    return None
