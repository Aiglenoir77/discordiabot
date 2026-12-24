"""Moteur PUR de l'auto-modération : aucune dépendance à Discord ni à la base.

Point d'entrée : :func:`check_message` → liste de :class:`Violation`.
L'état anti-spam (fenêtres glissantes par membre) vit dans :class:`AutomodState`.
Les dictionnaires intégrés et la compilation des motifs sont dans :mod:`.dictionaries`.
"""
from __future__ import annotations

import copy
import re
import unicodedata
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterable
from urllib.parse import urlsplit

from discordiabot.i18n import _, lazy_gettext, ngettext
from discordiabot.instance import instance_id
from . import dictionaries as dico
from .dictionaries import (  # réexportés (compatibilité)
    collapse_repeats, join_spaced_letters, mask, normalize_text, strip_accents,
)

# --------------------------------------------------------------------------------------
# Métadonnées des filtres
# --------------------------------------------------------------------------------------
ACTIONS: dict[str, str] = {
    "delete": lazy_gettext("Supprimer le message"),
    "notify": lazy_gettext("Avertir dans le salon (5 s)"),
    "warn": lazy_gettext("Avertissement enregistré (module Modération)"),
    "timeout": lazy_gettext("Exclusion temporaire"),
    "kick": lazy_gettext("Expulsion"),
}
#: libellés courts (puces, tableaux)
ACTIONS_SHORT: dict[str, str] = {
    "delete": lazy_gettext("Supprimer"), "notify": lazy_gettext("Avertir dans le salon"), "warn": lazy_gettext("Avertissement"),
    "timeout": lazy_gettext("Exclusion"), "kick": lazy_gettext("Expulsion"),
}

#: id → (icône, titre, règle affichée au membre, description)
FILTERS: dict[str, dict[str, str]] = {
    "words": {"icon": "🤬", "title": lazy_gettext("Mots interdits"),
              "rule": lazy_gettext("ce message contient un mot interdit"),
              "description": lazy_gettext("Dictionnaires intégrés (insultes, haine, contenu sexuel, harcèlement) et mots "
                             "personnalisés, avec détection des contournements.")},
    "scam": {"icon": "🎣", "title": lazy_gettext("Arnaques & hameçonnage"),
             "rule": lazy_gettext("message d'arnaque détecté : ne clique sur aucun lien"),
             "description": lazy_gettext("Faux Nitro, cadeaux Steam, airdrops, faux signalements et domaines sosies de "
                            "Discord ou Steam.")},
    "links": {"icon": "🔗", "title": lazy_gettext("Liens"),
              "rule": lazy_gettext("les liens ne sont pas autorisés ici"),
              "description": lazy_gettext("Bloque tout lien sauf vers les domaines autorisés.")},
    "invites": {"icon": "📨", "title": lazy_gettext("Invitations Discord"),
                "rule": lazy_gettext("les invitations vers d'autres serveurs sont interdites"),
                "description": lazy_gettext("Bloque discord.gg/…, discord.com/invite/…")},
    "caps": {"icon": "🔠", "title": lazy_gettext("Majuscules"),
             "rule": lazy_gettext("merci de ne pas abuser des majuscules"),
             "description": lazy_gettext("Messages écrits majoritairement en majuscules.")},
    "mentions": {"icon": "📣", "title": lazy_gettext("Mentions de masse"),
                 "rule": lazy_gettext("trop de mentions dans un seul message"),
                 "description": lazy_gettext("Trop de mentions de membres/rôles, ou @everyone/@here non autorisé.")},
    "spam": {"icon": "🌊", "title": lazy_gettext("Spam / flood"),
             "rule": lazy_gettext("merci de ne pas spammer"),
             "description": lazy_gettext("Trop de messages en peu de temps, ou le même message répété.")},
    "emojis": {"icon": "😵", "title": lazy_gettext("Emojis en masse / zalgo"),
               "rule": lazy_gettext("trop d'emojis ou de caractères parasites"),
               "description": lazy_gettext("Trop d'emojis dans un message, ou texte « zalgo » (accents empilés).")},
    "attachments": {"icon": "📎", "title": lazy_gettext("Pièces jointes / spoilers en masse"),
                    "rule": lazy_gettext("trop de pièces jointes ou de spoilers dans un seul message"),
                    "description": lazy_gettext("Trop de fichiers joints ou de balises spoiler ||…|| dans un message.")},
}
FILTER_IDS = tuple(FILTERS)
#: filtres affichés sous forme de cartes génériques (onglet Filtres)
CARD_FILTERS = ("scam", "links", "invites", "caps", "mentions", "spam", "emojis", "attachments")

#: Préréglage « gaming » des domaines autorisés
GAMING_DOMAINS = [
    "youtube.com", "youtu.be", "twitch.tv", "clips.twitch.tv", "tenor.com", "giphy.com", "medal.tv",
    "outplayed.tv", "store.steampowered.com", "steamcommunity.com", "epicgames.com", "xbox.com",
    "playstation.com", "nintendo.com", "discord.com/channels", "imgur.com", "reddit.com", "x.com",
    "twitter.com", "instagram.com", "tiktok.com", "spotify.com", "wikipedia.org", "fandom.com",
    "op.gg", "tracker.gg", "mobalytics.gg", "ea.com", "ubisoft.com", "riotgames.com", "battle.net",
    "gog.com", "humblebundle.com", "instant-gaming.com",
]
DEFAULT_ALLOWED_DOMAINS = list(GAMING_DOMAINS)
LEGACY_ALLOWED_DOMAINS = ["youtube.com", "youtu.be", "twitch.tv", "tenor.com", "giphy.com", "discord.com/channels"]

MODERATOR_ROLE_ID = instance_id("MODERATOR_ROLE_ID")
CLIPS_CHANNEL_ID = instance_id("CLIPS_CHANNEL_ID")
#: noms connus pour l'affichage hors ligne (facultatif)
KNOWN_NAMES: dict[str, str] = {}
DEFAULT_NOTIFY_TEMPLATE = lazy_gettext("⚠️ {user}, ton message a été retiré : {rule}. Merci de respecter le règlement 🙏")
LEGACY_NOTIFY_TEMPLATE = "⚠️ {user}, {rule}."
DEFAULT_TIMEOUT = "10m"
SEVERITY_LEVELS = ("1", "2", "3")
SEVERITY_LABELS = {"1": lazy_gettext("Gravité 1 · légère"), "2": lazy_gettext("Gravité 2 · moyenne"), "3": lazy_gettext("Gravité 3 · grave")}

#: Options propres à chaque filtre : (clé, type, libellé, aide, min, max). Types : bool, int, lines.
FILTER_OPTIONS: dict[str, list[tuple[str, str, str, str, int | None, int | None]]] = {
    "words": [],
    "scam": [
        ("phrases", "bool", lazy_gettext("Phrases d'arnaque"), lazy_gettext("« Nitro gratuit », « free steam gift », faux signalements…"), None, None),
        ("domains", "bool", lazy_gettext("Domaines sosies"), lazy_gettext("dlscord, discorcl, steamcommunlty… et marque + appât (discord-nitro.xyz)."), None, None),
    ],
    "links": [
        ("allowed_domains", "lines", lazy_gettext("Domaines autorisés"), lazy_gettext("Les sous-domaines sont inclus. Un chemin est possible (discord.com/channels)."), None, None),
    ],
    "invites": [
        ("allow_own", "bool", lazy_gettext("Autoriser les invitations vers ce serveur"), lazy_gettext("Les codes sont vérifiés auprès de Discord puis mis en cache."), None, None),
    ],
    "caps": [
        ("percent", "int", lazy_gettext("Pourcentage de majuscules"), lazy_gettext("Parmi les lettres du message."), 1, 100),
        ("min_length", "int", lazy_gettext("Longueur minimale (lettres)"), lazy_gettext("Les messages plus courts sont ignorés."), 1, 2000),
    ],
    "mentions": [
        ("max_mentions", "int", lazy_gettext("Nombre de mentions"), lazy_gettext("Mentions de membres et de rôles (répétitions comprises)."), 1, 100),
        ("block_everyone", "bool", lazy_gettext("Bloquer @everyone / @here"), lazy_gettext("Pour les membres non exemptés."), None, None),
    ],
    "spam": [
        ("max_messages", "int", lazy_gettext("Messages maximum"), lazy_gettext("Nombre de messages déclenchant le filtre…"), 2, 50),
        ("interval", "int", lazy_gettext("…en secondes"), lazy_gettext("Fenêtre glissante."), 1, 120),
        ("duplicates", "bool", lazy_gettext("Détecter les messages dupliqués"), lazy_gettext("Même contenu répété."), None, None),
        ("max_duplicates", "int", lazy_gettext("Doublons maximum"), lazy_gettext("Même contenu répété ce nombre de fois…"), 2, 20),
        ("duplicate_interval", "int", lazy_gettext("…en secondes"), lazy_gettext("Fenêtre des doublons."), 1, 600),
    ],
    "emojis": [
        ("max_emojis", "int", lazy_gettext("Nombre d'emojis"), lazy_gettext("Emojis Unicode et personnalisés."), 1, 200),
        ("zalgo", "bool", lazy_gettext("Détecter le texte zalgo"), lazy_gettext("Caractères surchargés d'accents empilés."), None, None),
        ("zalgo_marks", "int", lazy_gettext("Accents empilés (zalgo)"), lazy_gettext("Signes combinés sur un même caractère."), 2, 50),
    ],
    "attachments": [
        ("max_attachments", "int", lazy_gettext("Pièces jointes"), lazy_gettext("Nombre de fichiers joints."), 1, 10),
        ("max_spoilers", "int", lazy_gettext("Balises spoiler"), lazy_gettext("Nombre de ||spoilers|| (0 = ignorer)."), 0, 100),
    ],
}


def _filter(enabled: bool, actions: list[str], **options: Any) -> dict[str, Any]:
    return {"enabled": enabled, "actions": list(actions), "timeout_duration": DEFAULT_TIMEOUT,
            "exempt_roles": [], "exempt_channels": [], **options}


def _sev(actions: list[str], duration: str = DEFAULT_TIMEOUT) -> dict[str, Any]:
    return {"actions": list(actions), "timeout_duration": duration}


# --------------------------------------------------------------------------------------
# Préréglages
# --------------------------------------------------------------------------------------
def _cats(*ids: str) -> dict[str, bool]:
    return {c: (c in ids) for c in dico.word_categories()}


def _presets() -> dict[str, dict[str, Any]]:
    all_cats = tuple(dico.word_categories())
    soft = tuple(c for c in all_cats if not c.startswith("insults"))
    return {
        "gentle": {
            "title": _("Bienveillant"), "icon": "🌱",
            "summary": _("Bloque le pire (haine, harcèlement, contenu sexuel, arnaques). Les grossièretés passent."),
            "words": {"enabled": True, "categories": _cats(*soft), "min_severity": 2,
                      "severity_actions": {"1": _sev(["notify"]), "2": _sev(["delete", "notify"]),
                                           "3": _sev(["delete", "notify", "warn"])}},
            "filters": {
                "scam": {"enabled": True, "actions": ["delete", "notify", "timeout"], "timeout_duration": "1h"},
                "links": {"enabled": False},
                "invites": {"enabled": True, "actions": ["delete", "notify"]},
                "caps": {"enabled": False},
                "mentions": {"enabled": True, "actions": ["delete", "notify"], "max_mentions": 8},
                "spam": {"enabled": True, "actions": ["delete", "notify"], "max_messages": 6, "interval": 5},
                "emojis": {"enabled": False},
                "attachments": {"enabled": False},
            },
        },
        "standard": {
            "title": _("Standard"), "icon": "🛡️", "recommended": True,
            "summary": _("Tous les dictionnaires. Sanctions graduées selon la gravité, arnaques sanctionnées 1 jour."),
            "words": {"enabled": True, "categories": _cats(*all_cats), "min_severity": 1,
                      "severity_actions": {"1": _sev(["delete", "notify"]), "2": _sev(["delete", "warn"]),
                                           "3": _sev(["delete", "warn", "timeout"], "1h")}},
            "filters": {
                "scam": {"enabled": True, "actions": ["delete", "timeout"], "timeout_duration": "1d"},
                "links": {"enabled": False},
                "invites": {"enabled": True, "actions": ["delete", "notify", "warn"]},
                "caps": {"enabled": True, "actions": ["delete", "notify"], "percent": 70, "min_length": 12},
                "mentions": {"enabled": True, "actions": ["delete", "warn"], "max_mentions": 6},
                "spam": {"enabled": True, "actions": ["delete", "timeout"], "timeout_duration": "5m",
                         "max_messages": 5, "interval": 5},
                "emojis": {"enabled": True, "actions": ["delete", "notify"], "max_emojis": 12},
                "attachments": {"enabled": False},
            },
        },
        "strict": {
            "title": _("Strict"), "icon": "🔒",
            "summary": _("Tolérance zéro : liens filtrés, sanctions dès la gravité 1, expulsion des arnaqueurs."),
            "words": {"enabled": True, "categories": _cats(*all_cats), "min_severity": 1,
                      "severity_actions": {"1": _sev(["delete", "notify", "warn"]),
                                           "2": _sev(["delete", "warn", "timeout"], "1h"),
                                           "3": _sev(["delete", "warn", "timeout"], "1d")}},
            "filters": {
                "scam": {"enabled": True, "actions": ["delete", "kick"], "timeout_duration": "1d"},
                "links": {"enabled": True, "actions": ["delete", "notify"]},
                "invites": {"enabled": True, "actions": ["delete", "warn", "timeout"], "timeout_duration": "1h"},
                "caps": {"enabled": True, "actions": ["delete", "notify"], "percent": 60, "min_length": 10},
                "mentions": {"enabled": True, "actions": ["delete", "warn", "timeout"], "timeout_duration": "10m",
                             "max_mentions": 5},
                "spam": {"enabled": True, "actions": ["delete", "warn", "timeout"], "timeout_duration": "10m",
                         "max_messages": 5, "interval": 5},
                "emojis": {"enabled": True, "actions": ["delete", "notify"], "max_emojis": 8},
                "attachments": {"enabled": True, "actions": ["delete", "notify"], "max_attachments": 5,
                                "max_spoilers": 6},
            },
        },
    }


PRESET_IDS = ("gentle", "standard", "strict")


def presets() -> dict[str, dict[str, Any]]:
    return _presets()


def apply_preset(cfg: dict[str, Any], preset_id: str) -> dict[str, Any]:
    """Copie de ``cfg`` avec le préréglage appliqué (mots personnalisés, listes et exemptions conservés)."""
    p = _presets()[preset_id]
    out = copy.deepcopy(cfg)
    w = out["filters"]["words"]
    w.update(enabled=p["words"]["enabled"], categories=dict(p["words"]["categories"]),
             min_severity=p["words"]["min_severity"],
             severity_actions=copy.deepcopy(p["words"]["severity_actions"]))
    for fid, changes in p["filters"].items():
        out["filters"][fid].update(copy.deepcopy(changes))
    if not out["filters"]["links"].get("allowed_domains"):
        out["filters"]["links"]["allowed_domains"] = list(GAMING_DOMAINS)
    out["preset"] = preset_id
    return out


def _ordered(actions: list[str]) -> list[str]:
    return [a for a in ACTIONS if a in actions]


def _controlled(cfg: dict[str, Any], preset_id: str) -> dict[str, Any]:
    """Valeurs que pilote le préréglage, aplaties (chemin → valeur)."""
    p = _presets()[preset_id]
    flat: dict[str, Any] = {}
    w = cfg["filters"]["words"]
    flat["words.enabled"] = bool(w.get("enabled"))
    for c in dico.word_categories():
        flat[f"cat.{c}"] = bool((w.get("categories") or {}).get(c))
    flat["words.min_severity"] = int(w.get("min_severity", 1))
    for s in SEVERITY_LEVELS:
        sa = (w.get("severity_actions") or {}).get(s) or {}
        flat[f"sev.{s}.actions"] = _ordered(sa.get("actions") or [])
        if "timeout" in (sa.get("actions") or []):
            flat[f"sev.{s}.timeout_duration"] = sa.get("timeout_duration")
    for fid, changes in p["filters"].items():
        f = cfg["filters"][fid]
        for k in changes:
            if k == "timeout_duration" and "timeout" not in (f.get("actions") or []):
                continue
            v = f.get(k)
            flat[f"{fid}.{k}"] = _ordered(v) if isinstance(v, list) else v
        flat[f"{fid}.enabled"] = bool(f.get("enabled"))
    return flat


def preset_state(cfg: dict[str, Any]) -> tuple[str, str]:
    """(id du préréglage correspondant ou « custom », id du dernier préréglage appliqué ou « »)."""
    for pid in PRESET_IDS:
        if _controlled(cfg, pid) == _controlled(apply_preset(cfg, pid), pid):
            return pid, cfg.get("preset") or ""
    return "custom", cfg.get("preset") or ""


def _fmt(key: str, value: Any) -> str:
    if isinstance(value, bool):
        return _("actif") if value else _("inactif")
    if isinstance(value, list):
        return ", ".join(str(ACTIONS_SHORT.get(a, a)) for a in value) or _("aucune action")
    if value is None or value == "":
        return "—"
    return str(value)


def _label(key: str) -> str:
    parts = key.split(".")
    if parts[0] == "cat":
        return _("Dictionnaire « %(title)s »", title=dico.category_title(parts[1]))
    if parts[0] == "sev":
        what = _("actions") if parts[2] == "actions" else _("durée d'exclusion")
        return _("%(sev)s : %(what)s", sev=str(SEVERITY_LABELS[parts[1]]), what=what)
    if key == "words.enabled":
        return _("Filtre « Mots interdits »")
    if key == "words.min_severity":
        return _("Seuil de gravité des dictionnaires")
    fid, opt = parts[0], parts[1]
    title = str(FILTERS.get(fid, {}).get("title", fid))
    if opt == "enabled":
        return _("Filtre « %(title)s »", title=title)
    if opt == "actions":
        return _("%(title)s : actions", title=title)
    if opt == "timeout_duration":
        return _("%(title)s : durée d'exclusion", title=title)
    label = next((str(lbl) for k, _t, lbl, *_rest in FILTER_OPTIONS.get(fid, []) if k == opt), opt)
    return _("%(title)s : %(label)s", title=title, label=label.lower())


def preset_diff(cfg: dict[str, Any], preset_id: str) -> list[dict[str, str]]:
    """Changements qu'apporterait le préréglage : [{label, before, after}]."""
    before = _controlled(cfg, preset_id)
    after = _controlled(apply_preset(cfg, preset_id), preset_id)
    out = []
    for k in after:
        if before.get(k) != after[k]:
            out.append({"key": k, "label": _label(k), "before": _fmt(k, before.get(k)), "after": _fmt(k, after[k])})
    return out


# --------------------------------------------------------------------------------------
# Configuration par défaut et migration douce
# --------------------------------------------------------------------------------------
def _base_config() -> dict[str, Any]:
    return {
        "preset": "",
        "exempt_roles": [MODERATOR_ROLE_ID] if MODERATOR_ROLE_ID else [],
        "exempt_channels": [],
        "exempt_manage_messages": True,
        "notify_template": "",  # vide : message par défaut, dans la langue du serveur
        "disabled_entries": [],
        "native": {"keyword_rule_id": "", "mention_rule_id": "", "mention_enabled": False, "mention_limit": 8,
                   "synced_at": "", "keyword_count": 0, "enabled": True, "last_error": ""},
        "filters": {
            "words": _filter(True, ["delete", "notify"], categories=_cats(*dico.word_categories()),
                             min_severity=1, detect_bypass=True, custom_words=[], whitelist=[],
                             severity_actions={"1": _sev(["delete", "notify"]), "2": _sev(["delete", "warn"]),
                                               "3": _sev(["delete", "warn", "timeout"], "1h")}),
            "scam": _filter(True, ["delete", "timeout"], phrases=True, domains=True, timeout_duration="1d"),
            "links": _filter(False, ["delete", "notify"], allowed_domains=list(DEFAULT_ALLOWED_DOMAINS),
                             exempt_channels=[CLIPS_CHANNEL_ID] if CLIPS_CHANNEL_ID else []),
            "invites": _filter(True, ["delete", "notify", "warn"], allow_own=True),
            "caps": _filter(False, ["delete", "notify"], percent=70, min_length=10),
            "mentions": _filter(True, ["delete", "warn"], max_mentions=5, block_everyone=True),
            "spam": _filter(True, ["delete", "timeout"], max_messages=5, interval=5, duplicates=True,
                            max_duplicates=3, duplicate_interval=30, timeout_duration="5m"),
            "emojis": _filter(False, ["delete", "notify"], max_emojis=10, zalgo=True, zalgo_marks=3),
            "attachments": _filter(False, ["delete"], max_attachments=5, max_spoilers=0),
        },
    }


def default_config() -> dict[str, Any]:
    """Configuration d'une nouvelle installation : préréglage « Standard »."""
    return apply_preset(_base_config(), "standard")


DEFAULT_CONFIG: dict[str, Any] = default_config()

_NESTED = ("categories", "severity_actions")


def merge_config(stored: dict[str, Any] | None) -> dict[str, Any]:
    """Fusion profonde de la config stockée avec les valeurs par défaut.

    Migration douce : une config antérieure aux dictionnaires (pas de clé « preset ») garde exactement son
    comportement : dictionnaires intégrés désactivés, anciens mots → mots personnalisés, actions des anciens mots
    recopiées pour chaque gravité, filtre « Arnaques » inactif.
    """
    stored = stored or {}
    legacy = bool(stored) and "preset" not in stored
    cfg = _base_config() if legacy else default_config()
    if legacy:
        cfg["preset"] = ""
        cfg["notify_template"] = LEGACY_NOTIFY_TEMPLATE
        cfg["filters"]["scam"]["enabled"] = False
        cfg["filters"]["links"]["exempt_channels"] = []
        w = cfg["filters"]["words"]
        w["categories"] = {c: False for c in w["categories"]}
        old = (stored.get("filters") or {}).get("words") or {}
        acts = [a for a in old.get("actions", ["delete", "notify"]) if a in ACTIONS]
        dur = old.get("timeout_duration") or DEFAULT_TIMEOUT
        w["severity_actions"] = {s: _sev(acts, dur) for s in SEVERITY_LEVELS}
    for key, value in stored.items():
        if key == "filters" and isinstance(value, dict):
            for fid, fcfg in value.items():
                if fid in cfg["filters"] and isinstance(fcfg, dict):
                    target = cfg["filters"][fid]
                    for k, v in fcfg.items():
                        if k in _NESTED and isinstance(v, dict) and isinstance(target.get(k), dict):
                            if k == "severity_actions":
                                for s, sv in v.items():
                                    if s in target[k] and isinstance(sv, dict):
                                        target[k][s] = {**target[k][s], **sv}
                            else:
                                target[k].update({c: bool(b) for c, b in v.items() if c in target[k]})
                        else:
                            target[k] = v
        elif key == "native" and isinstance(value, dict):
            cfg["native"].update(value)
        elif key in cfg:
            cfg[key] = value
    w = cfg["filters"]["words"]
    if "words" in w:  # ancienne liste de chaînes → mots personnalisés
        w["custom_words"] = dico.custom_words(w)
        w.pop("words", None)
        w.pop("whole_word", None)
    for fcfg in cfg["filters"].values():
        fcfg["actions"] = [a for a in fcfg.get("actions") or [] if a in ACTIONS]
    for sa in w["severity_actions"].values():
        sa["actions"] = [a for a in sa.get("actions") or [] if a in ACTIONS]
    return cfg


def _complete(config: dict[str, Any]) -> bool:
    f = config.get("filters")
    return isinstance(f, dict) and all(k in f for k in FILTER_IDS) and "severity_actions" in f["words"]


def parse_id_list(values: Iterable[str] | str | None) -> list[str]:
    """Ids Discord depuis un formulaire (valeurs multiples et/ou séparées par virgules/espaces)."""
    if values is None:
        return []
    if isinstance(values, str):
        values = [values]
    out: list[str] = []
    for v in values:
        for part in re.split(r"[\s,;]+", str(v)):
            part = part.strip("<#@&!>")
            if part.isdigit() and part not in out:
                out.append(part)
    return out


def parse_lines(text: str | None, limit: int = 500) -> list[str]:
    out: list[str] = []
    for line in re.split(r"[\r\n]+", text or ""):
        line = line.strip()
        if line and line.lower() not in (o.lower() for o in out):
            out.append(line[:100])
    return out[:limit]


def parse_domains(values: Iterable[str]) -> list[str]:
    """Domaines autorisés : schéma et « www. » retirés, minuscules, sans doublons."""
    out: list[str] = []
    for v in values:
        for part in re.split(r"[\s,;]+", str(v or "")):
            d = re.sub(r"^[a-z]+://", "", part.strip().lower()).removeprefix("www.").rstrip("/")
            if d and re.fullmatch(r"[a-z0-9.\-]+\.[a-z]{2,24}(?:/[\w\-./]*)?", d) and d not in out:
                out.append(d[:100])
    return out[:300]


# --------------------------------------------------------------------------------------
# Normalisation (compatibilité) et motifs partagés
# --------------------------------------------------------------------------------------
LEET = dico.LEET
_MENTION_RE = dico.MENTION_RE
_CUSTOM_EMOJI_RE = dico.CUSTOM_EMOJI_RE


def find_banned_word(content: str, words: Iterable[str], whole_word: bool = True,
                     bypass: bool = True) -> str | None:
    """Premier mot personnalisé trouvé (ancienne syntaxe : « pute* », « *x* »), ou None. Utilitaire de test."""
    entries = []
    for w in words:
        item = dico.parse_custom_word(w, 2, None if (whole_word or w.endswith("*")) else "sous-chaîne")  # i18n: ok (valeur technique)
        if item:
            entries.append((w, dico.Entry(dico.CUSTOM, item["terme"], 2, item["mode"])))
    if not entries:
        return None
    m = dico.Matcher([e for _, e in entries], bypass=bypass)
    hits = m.scan(content)
    if not hits:
        return None
    by_term = {e.term: w for w, e in entries}
    for w, e in entries:  # ordre de la liste
        if any(h.term == e.term for h in hits):
            return by_term[e.term]
    return None


# --------------------------------------------------------------------------------------
# URL, domaines et invitations
# --------------------------------------------------------------------------------------
COMMON_TLDS = frozenset("""
com net org fr be ch ca io gg tv me co uk de es it nl eu ru cn jp info biz xyz top site online club
app dev link live store shop pro ly to cc ws gl sh ai so us su ga ml tk cf gq pw icu vip fun lol
gift click rest cfd sbs monster quest buzz today news art
""".split())  # i18n: ok

_SCHEME_URL_RE = dico.SCHEME_URL_RE
_BARE_URL_RE = re.compile(
    r"(?i)(?<![\w@.\-/])((?:www\.)?(?:[a-z0-9](?:[a-z0-9\-]{0,61}[a-z0-9])?\.)+([a-z]{2,24}))"
    r"(?![\w\-]|\.\w)((?:[/?#][^\s<>\"'`|)\]]*)?)"
)
INVITE_RE = re.compile(
    r"(?i)(?:https?://)?(?:www\.|ptb\.|canary\.)?"
    r"(?:discord(?:app)?\s*\.\s*(?:gg|io|me|li)|discord(?:app)?\s*\.\s*com\s*/\s*invite|dsc\s*\.\s*gg|invite\s*\.\s*gg)"
    r"\s*/\s*([a-z0-9\-]{2,32})"
)


@dataclass(frozen=True)
class Url:
    raw: str
    host: str
    path: str


def _clean_host(host: str) -> str:
    host = host.lower().strip().rstrip(".")
    if "@" in host:
        host = host.rsplit("@", 1)[1]
    host = host.split(":", 1)[0]
    if host.startswith("www."):
        host = host[4:]
    return host


def extract_urls(content: str) -> list[Url]:
    """Liens avec schéma (http/https) et domaines nus à TLD connu (« exemple.fr/page »)."""
    out: list[Url] = []
    text = content or ""
    spans: list[tuple[int, int]] = []
    for m in _SCHEME_URL_RE.finditer(text):
        raw = m.group(0).rstrip(".,;:!?")
        try:
            parts = urlsplit(raw)
        except ValueError:
            continue
        host = _clean_host(parts.netloc)
        if host:
            out.append(Url(raw, host, parts.path or "/"))
            spans.append(m.span())
    for m in _BARE_URL_RE.finditer(text):
        if any(a <= m.start() < b for a, b in spans):
            continue
        if m.group(2).lower() not in COMMON_TLDS:
            continue
        raw = (m.group(1) + (m.group(3) or "")).rstrip(".,;:!?")
        path = urlsplit("http://" + raw).path or "/"
        out.append(Url(raw, _clean_host(m.group(1)), path))
    return out


def domain_allowed(url: Url, allowed: Iterable[str]) -> bool:
    for entry in allowed:
        entry = (entry or "").strip().lower()
        entry = re.sub(r"^[a-z]+://", "", entry)
        if not entry:
            continue
        dom, _, path = entry.partition("/")
        dom = _clean_host(dom)
        if url.host == dom or url.host.endswith("." + dom):
            if not path or url.path.lower().lstrip("/").startswith(path.rstrip("/")):
                return True
    return False


def extract_invite_codes(content: str) -> list[str]:
    codes: list[str] = []
    for m in INVITE_RE.finditer(content or ""):
        if m.group(1) not in codes:
            codes.append(m.group(1))
    return codes


def is_invite_url(url: Url) -> bool:
    return bool(INVITE_RE.search(url.raw))


# --------------------------------------------------------------------------------------
# Majuscules, mentions, emojis, zalgo, spoilers
# --------------------------------------------------------------------------------------
_EVERYONE_RE = re.compile(r"@(everyone|here)\b")
_USER_ROLE_MENTION_RE = re.compile(r"<@[!&]?\d+>")
_EMOJI_CORE = (r"[\U0001F300-\U0001F5FF\U0001F600-\U0001F64F\U0001F680-\U0001F6FF\U0001F700-\U0001F77F"
               r"\U0001F780-\U0001F7FF\U0001F800-\U0001F8FF\U0001F900-\U0001F9FF\U0001FA00-\U0001FAFF"
               r"\U0001F004\U0001F0CF\U0001F18E\U0001F191-\U0001F19A☀-➿⬀-⯿⌀-⏿"
               r"←-⇿〰〽㊗㊙©®‼⁉™ℹ]")
_EMOJI_MOD = r"[️\U0001F3FB-\U0001F3FF⃣]*"
EMOJI_RE = re.compile(
    r"<a?:\w{1,32}:\d+>"
    r"|[\U0001F1E6-\U0001F1FF]{2}"
    r"|[0-9#*]️?⃣"
    + "|" + _EMOJI_CORE + _EMOJI_MOD + r"(?:‍" + _EMOJI_CORE + _EMOJI_MOD + r")*"
)
_SPOILER_RE = re.compile(r"\|\|(?:(?!\|\|).)+?\|\|", re.S)


def caps_ratio(content: str) -> tuple[int, float]:
    """(nombre de lettres, proportion de majuscules), hors mentions, emojis et liens."""
    text = _SCHEME_URL_RE.sub(" ", content or "")
    text = _CUSTOM_EMOJI_RE.sub(" ", _MENTION_RE.sub(" ", text))
    text = _EVERYONE_RE.sub(" ", text)
    letters = [c for c in text if c.isalpha() and (c.isupper() or c.islower())]
    if not letters:
        return 0, 0.0
    return len(letters), sum(1 for c in letters if c.isupper()) / len(letters)


def count_mentions(content: str, known: int | None = None) -> int:
    """Mentions de membres/rôles : max entre le décompte Discord (``known``) et le texte (répétitions comprises)."""
    return max(int(known or 0), len(_USER_ROLE_MENTION_RE.findall(content or "")))


def has_everyone(content: str) -> bool:
    return bool(_EVERYONE_RE.search(content or ""))


def count_emojis(content: str) -> int:
    return len(EMOJI_RE.findall(content or ""))


def max_stacked_marks(content: str) -> int:
    """Plus grand nombre de signes combinés consécutifs (texte « zalgo »)."""
    best = run = 0
    for c in unicodedata.normalize("NFD", content or ""):
        if unicodedata.combining(c) or unicodedata.category(c) in ("Mn", "Me"):
            run += 1
            best = max(best, run)
        else:
            run = 0
    return best


def count_spoilers(content: str) -> int:
    return len(_SPOILER_RE.findall(content or ""))


# --------------------------------------------------------------------------------------
# État anti-spam et exemptions
# --------------------------------------------------------------------------------------
@dataclass
class _Entry:
    ts: float
    key: str
    channel_id: str | None
    message_id: str | None
    flagged: bool = False


class AutomodState:
    """Historique récent par membre (deques bornées). Une instance par module."""

    MAX_PER_USER = 100

    def __init__(self) -> None:
        self.messages: dict[str, deque[_Entry]] = defaultdict(lambda: deque(maxlen=self.MAX_PER_USER))
        self.sanctions: dict[tuple[str, str], float] = {}
        self._calls = 0

    def record(self, user: str, entry: _Entry, keep: float) -> deque[_Entry]:
        dq = self.messages[user]
        dq.append(entry)
        while dq and entry.ts - dq[0].ts > keep:
            dq.popleft()
        self._calls += 1
        if self._calls % 500 == 0:
            self.cleanup(entry.ts, keep)
        return dq

    def cleanup(self, now: float, keep: float = 600) -> None:
        for user in list(self.messages):
            dq = self.messages[user]
            if not dq or now - dq[-1].ts > keep:
                del self.messages[user]
        for k, ts in list(self.sanctions.items()):
            if now - ts > 3600:
                del self.sanctions[k]

    def sanction_allowed(self, user: str, filter_id: str, now: float, cooldown: float = 30) -> bool:
        """Évite d'empiler les sanctions pour une même rafale (une sanction par filtre et par membre / cooldown)."""
        last = self.sanctions.get((user, filter_id))
        if last is not None and now - last < cooldown:
            return False
        self.sanctions[(user, filter_id)] = now
        return True

    def reset(self, user: str | None = None) -> None:
        if user is None:
            self.messages.clear()
            self.sanctions.clear()
        else:
            self.messages.pop(str(user), None)


def exempt_filters(config: dict[str, Any], role_ids: Iterable[Any] = (), channel_ids: Iterable[Any] = (),
                   can_manage: bool = False) -> set[str]:
    """Ensemble des filtres auxquels ce membre / salon échappe."""
    roles = {str(r) for r in role_ids}
    channels = {str(c) for c in channel_ids if c}
    if can_manage and config.get("exempt_manage_messages", True):
        return set(FILTER_IDS)
    if roles & {str(r) for r in config.get("exempt_roles") or []}:
        return set(FILTER_IDS)
    if channels & {str(c) for c in config.get("exempt_channels") or []}:
        return set(FILTER_IDS)
    out: set[str] = set()
    for fid, fcfg in (config.get("filters") or {}).items():
        if roles & {str(r) for r in fcfg.get("exempt_roles") or []}:
            out.add(fid)
        elif channels & {str(c) for c in fcfg.get("exempt_channels") or []}:
            out.add(fid)
    return out



# --------------------------------------------------------------------------------------
# Point d'entrée
# --------------------------------------------------------------------------------------
@dataclass
class Violation:
    filter: str
    detail: str
    #: autres messages à supprimer (flood) : (channel_id, message_id)
    related: list[tuple[str, str]] = field(default_factory=list)
    #: dictionnaires : catégorie, gravité, terme du dictionnaire, forme normalisée qui a matché
    category: str = ""
    severity: int = 0
    term: str = ""
    matched: str = ""
    hits: list[dico.Hit] = field(default_factory=list)

    @property
    def title(self) -> str:
        return str(FILTERS[self.filter]["title"])

    @property
    def rule(self) -> str:
        if self.category and self.category != dico.CUSTOM:
            return dico.category_rule(self.category) or str(FILTERS[self.filter]["rule"])
        return str(FILTERS[self.filter]["rule"])

    @property
    def category_title(self) -> str:
        return dico.category_title(self.category) if self.category else ""


def _ts(now: float | datetime) -> float:
    return now.timestamp() if isinstance(now, datetime) else float(now)


def _int(fcfg: dict[str, Any], key: str, default: int) -> int:
    try:
        return int(fcfg.get(key, default))
    except (TypeError, ValueError):
        return default


def matcher_for(config: dict[str, Any]) -> dico.Matcher:
    """Motifs compilés pour cette configuration (cache : recompilés seulement si la config change)."""
    return dico.get_matcher(config["filters"]["words"], config["filters"]["scam"], config.get("disabled_entries"))


def _hit_detail(h: dico.Hit) -> str:
    return _("%(cat)s · gravité %(sev)s : « %(term)s »", cat=h.category_title, sev=h.severity, term=h.term)


def check_message(
    content: str,
    attachments_count: int,
    mentions: int | None,
    author_id: Any,
    now: float | datetime,
    state: AutomodState | None,
    config: dict[str, Any],
    *,
    role_ids: Iterable[Any] = (),
    channel_id: Any = None,
    parent_id: Any = None,
    can_manage: bool = False,
    own_invite_codes: Iterable[str] = (),
    message_id: Any = None,
    track: bool = True,
) -> list[Violation]:
    """Analyse un message et renvoie les filtres déclenchés (dans l'ordre des filtres).

    ``mentions`` : nombre de mentions membres+rôles connu de Discord (None → déduit du texte).
    ``track`` : False pour un message modifié (ne compte pas pour le flood).
    """
    config = config if _complete(config) else merge_config(config)
    content = content or ""
    filters = config["filters"]
    skip = exempt_filters(config, role_ids, (channel_id, parent_id), can_manage)
    active = {fid for fid, f in filters.items() if f.get("enabled") and fid not in skip}
    out: list[Violation] = []
    t = _ts(now)
    user = str(author_id)
    urls: list[Url] | None = None

    if active & {"words", "scam"} and content:
        matcher = matcher_for(config)
        hits = matcher.scan(content)
        if "words" in active:
            wh = [h for h in hits if h.category != "scam"]
            if wh:
                top = wh[0]
                out.append(Violation("words", _hit_detail(top), category=top.category, severity=top.severity,
                                     term=top.term, matched=top.matched, hits=wh))
        if "scam" in active:
            sh = [h for h in hits if h.category == "scam"]
            if filters["scam"].get("domains", True):
                urls = extract_urls(content)
                sh += matcher.scan_hosts(u.host for u in urls)
            if sh:
                top = sh[0]
                detail = (_("Domaine suspect : %(host)s (%(term)s)", host=top.matched, term=top.term)
                          if top.mode == "domaine" else _("Phrase d'arnaque : « %(term)s »", term=top.term))
                out.append(Violation("scam", detail, category="scam", severity=3, term=top.term,
                                     matched=top.matched, hits=sh))

    if "links" in active:
        f = filters["links"]
        allowed = f.get("allowed_domains") or []
        for url in urls if urls is not None else extract_urls(content):
            if "invites" in active and is_invite_url(url):
                continue  # géré par le filtre des invitations
            if not domain_allowed(url, allowed):
                out.append(Violation("links", _("Lien non autorisé : %(host)s", host=url.host)))
                break

    if "invites" in active:
        f = filters["invites"]
        own = {c.lower() for c in own_invite_codes} if f.get("allow_own", True) else set()
        foreign = [c for c in extract_invite_codes(content) if c.lower() not in own]
        if foreign:
            out.append(Violation("invites", _("Invitation : %(codes)s", codes=", ".join(f"discord.gg/{c}" for c in foreign[:5]))))

    if "caps" in active:
        f = filters["caps"]
        n, ratio = caps_ratio(content)
        if n >= _int(f, "min_length", 10) and ratio * 100 >= _int(f, "percent", 70):
            out.append(Violation("caps", _("%(pct)s %% de majuscules (%(n)s lettres)", pct=round(ratio * 100), n=n)))

    if "mentions" in active:
        f = filters["mentions"]
        n = count_mentions(content, mentions)
        if n >= _int(f, "max_mentions", 5):
            out.append(Violation("mentions", ngettext("%(n)s mention", "%(n)s mentions", n)))
        elif f.get("block_everyone", True) and has_everyone(content):
            out.append(Violation("mentions", _("Mention @everyone / @here")))

    if "spam" in active and state is not None and track:
        f = filters["spam"]
        max_msg, interval = _int(f, "max_messages", 5), _int(f, "interval", 5)
        max_dup, dup_interval = _int(f, "max_duplicates", 3), _int(f, "duplicate_interval", 30)
        key = re.sub(r"\s+", " ", content.strip().casefold())
        entry = _Entry(t, key, str(channel_id) if channel_id is not None else None,
                       str(message_id) if message_id is not None else None)
        dq = state.record(user, entry, keep=max(interval, dup_interval if f.get("duplicates", True) else 0))
        recent = [e for e in dq if t - e.ts <= interval]
        detail = None
        window: list[_Entry] = []
        if len(recent) >= max_msg:
            detail = _("%(n)s messages en %(s)s s", n=len(recent), s=interval)
            window = recent
        elif f.get("duplicates", True) and key:
            dups = [e for e in dq if e.key == key and t - e.ts <= dup_interval]
            if len(dups) >= max_dup:
                detail = _("Message répété %(n)s fois en %(s)s s", n=len(dups), s=dup_interval)
                window = dups
        if detail:
            related = [(e.channel_id, e.message_id) for e in window
                       if e is not entry and not e.flagged and e.channel_id and e.message_id]
            for e in window:
                e.flagged = True
            out.append(Violation("spam", detail, related))

    if "emojis" in active:
        f = filters["emojis"]
        n = count_emojis(content)
        if n >= _int(f, "max_emojis", 10):
            out.append(Violation("emojis", ngettext("%(n)s emoji", "%(n)s emojis", n)))
        elif f.get("zalgo", True) and (marks := max_stacked_marks(content)) >= _int(f, "zalgo_marks", 3):
            out.append(Violation("emojis", _("Texte zalgo (%(n)s accents empilés)", n=marks)))

    if "attachments" in active:
        f = filters["attachments"]
        max_sp = _int(f, "max_spoilers", 0)
        if attachments_count >= _int(f, "max_attachments", 5):
            out.append(Violation("attachments", ngettext("%(n)s pièce jointe", "%(n)s pièces jointes", attachments_count)))
        elif max_sp > 0 and (n := count_spoilers(content)) >= max_sp:
            out.append(Violation("attachments", ngettext("%(n)s spoiler", "%(n)s spoilers", n)))

    return out


# --------------------------------------------------------------------------------------
# Plan d'actions
# --------------------------------------------------------------------------------------
@dataclass
class ActionPlan:
    delete: bool = False
    notify_rules: list[str] = field(default_factory=list)
    warn: list[Violation] = field(default_factory=list)
    timeout: int | None = None
    timeout_filter: str | None = None
    kick: Violation | None = None
    related: list[tuple[str, str]] = field(default_factory=list)


def actions_for(v: Violation, config: dict[str, Any]) -> tuple[list[str], str]:
    """(actions, durée d'exclusion) d'une détection : par gravité pour les mots, sinon celles du filtre."""
    f = config["filters"].get(v.filter, {})
    if v.filter == "words" and v.severity:
        sa = (f.get("severity_actions") or {}).get(str(v.severity)) or {}
        return list(sa.get("actions") or []), sa.get("timeout_duration") or DEFAULT_TIMEOUT
    return list(f.get("actions") or []), f.get("timeout_duration") or DEFAULT_TIMEOUT


def describe_actions(v: Violation, config: dict[str, Any]) -> list[str]:
    """Libellés lisibles des actions qui seraient appliquées (testeur)."""
    acts, dur = actions_for(v, config)
    out = []
    for a in ACTIONS:
        if a in acts:
            out.append(str(ACTIONS_SHORT[a]) + (f" {dur}" if a == "timeout" else ""))
    return out


def plan_actions(violations: list[Violation], config: dict[str, Any], parse_duration=None,
                 state: AutomodState | None = None, user: Any = None, now: float | datetime = 0,
                 cooldown: float = 30) -> ActionPlan:
    """Combine les actions des filtres déclenchés. Les sanctions (warn/timeout/kick) d'un même filtre ne sont
    appliquées qu'une fois par ``cooldown`` secondes et par membre si un ``state`` est fourni."""
    plan = ActionPlan()
    t = _ts(now)
    for v in violations:
        acts_list, duration = actions_for(v, config)
        acts = set(acts_list)
        if "delete" in acts:
            plan.delete = True
            plan.related += v.related
        if "notify" in acts and v.rule not in plan.notify_rules:
            plan.notify_rules.append(v.rule)
        if not acts & {"warn", "timeout", "kick"}:
            continue
        if state is not None and not state.sanction_allowed(str(user), v.filter, t, cooldown):
            continue
        if "warn" in acts:
            plan.warn.append(v)
        if "kick" in acts:
            plan.kick = plan.kick or v
        if "timeout" in acts:
            seconds = 600
            if parse_duration is not None:
                try:
                    seconds = parse_duration(duration)
                except ValueError:
                    seconds = 600
            if plan.timeout is None or seconds > plan.timeout:
                plan.timeout, plan.timeout_filter = seconds, v.filter
    return plan


def render_notify(template: str | None, user_mention: str, rules: list[str]) -> str:
    text = template or str(DEFAULT_NOTIFY_TEMPLATE)
    return text.replace("{user}", user_mention).replace("{rule}", " ; ".join(rules))[:1900]
