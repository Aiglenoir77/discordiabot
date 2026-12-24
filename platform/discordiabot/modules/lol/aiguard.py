"""Validation d'un texte généré par l'IA, phrase par phrase (fonctions pures, aucun accès réseau ni base).

Une phrase est retirée (le reste du bloc est conservé) quand elle :
- contient un nombre absent des faits (tolérance d'arrondi : voir ``coach.foreign_numbers``) ;
- cite une compétence avec la mauvaise touche (« W — Assaut spirituel » alors que c'est la touche R) ;
- cite un nom de compétence absent de la liste blanche, ou un nom entre guillemets absent des faits ;
- cite un champion ou un sort d'un autre champion que ceux des faits (``universe`` : noms connus par ailleurs) ;
- recopie les consignes (« règles », « je dois », « les faits », « consigne »…) ;
- emploie une formule vague connue (conseil non rattaché à un fait).
La liste blanche vient des faits eux-mêmes : ``competences`` = [{"touche", "nom", ...}] et toutes leurs chaînes.
"""
from __future__ import annotations

import re
from typing import Any, Iterable
from discordiabot.i18n import _, lazy_gettext

KEYS = ("Q", "W", "E", "R", "PASSIF")
_APOS = str.maketrans({"’": "'", "‘": "'", " ": " ", " ": " "})
#: consignes recopiées dans la réponse
INSTRUCTION = re.compile(r"\b(?:règles?|regles?|consignes?|je\s+dois|je\s+ne\s+dois|les\s+faits|faits\s+fournis|"  # i18n: ok (motif, clé ou journal)
                         r"exemple\s+de\s+style|données\s+fictives|json)\b", re.I)
#: formules vagues, sans lien avec un fait (observées en production)
VAGUE = re.compile(r"(?:champion\s+différent\s+par\s+semaine|déplacements?\s+(?:plus\s+)?prévisibles?|"  # i18n: ok (motif, clé ou journal)
                   r"continu(?:ez|e)\s+(?:ainsi|comme\s+ça)|restez?\s+(?:motivés?|positifs?)|"
                   r"avec\s+de\s+la\s+pratique|n'abandonnez\s+jamais|croyez\s+en\s+vous)", re.I)
_SENT = re.compile(r"(?<=[.!?…])\s+(?=[A-ZÀ-ÖØ-Þ«\"“(\d])")  # i18n: ok (motif, clé ou journal)
_LABEL_MAX = 18


def norm(s: Any) -> str:
    """Forme comparable : apostrophes unifiées, espaces réduits, casse ignorée."""
    return re.sub(r"\s+", " ", str(s or "").translate(_APOS)).strip().casefold()


def key_of(raw: Any) -> str:
    """Touche normalisée : Q, W, E, R ou PASSIF ('' si inconnue)."""
    k = str(raw or "").strip().upper()
    if k.startswith("PASS") or k == "P":
        return "PASSIF"
    return k if k in KEYS else ""


def skills_of(facts: Any) -> dict[str, str]:
    """{nom normalisé: touche} des compétences présentes dans les faits (liste ``competences``)."""
    out: dict[str, str] = {}
    comp = facts.get("competences") if isinstance(facts, dict) else None
    for c in comp if isinstance(comp, list) else []:
        if isinstance(c, dict) and c.get("nom") and key_of(c.get("touche")):
            out[norm(c["nom"])] = key_of(c["touche"])
    return out


def fact_text(facts: Any) -> str:
    """Toutes les chaînes des faits, normalisées et jointes (pour retrouver un nom cité)."""
    parts: list[str] = []

    def walk(v: Any) -> None:
        if isinstance(v, str):
            parts.append(norm(v))
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, (list, tuple)):
            for x in v:
                walk(x)
    walk(facts)
    return " | ".join(parts)


def universe_of(champs: Iterable[dict[str, Any]]) -> set[str]:
    """Noms qu'un texte ne doit pas citer s'ils sont absents des faits : champions et sorts de plus d'un mot (les noms
    d'un seul mot, souvent des mots courants, sont laissés de côté). Casse d'origine conservée."""
    out: set[str] = set()
    for c in champs:
        if not isinstance(c, dict):
            continue
        if len(str(c.get("name") or "")) >= 4:
            out.add(str(c["name"]))
        for sp in [c.get("passive") or {}] + list(c.get("spells") or []):
            n = str((sp or {}).get("name") or "")
            if len(n.split()) >= 2 and len(n) >= 8:
                out.add(n)
    return out


_KEY_BEFORE = re.compile(r"(?:^|[\s(«\"“'])(Q|W|E|R|Passif|passif)\s*(?:[—–\-:]\s*|\(\s*)?[«\"“]?\s*$")
_KEY_AFTER = re.compile(r"^\s*[»\"”]?\s*\(\s*(Q|W|E|R|Passif|passif)\s*\)")
_AFTER_KEY = re.compile(r"\b(Q|W|E|R|Passif)\b\s*(?:—|–|-|:|\()\s*[«\"“]?\s*(?P<name>[A-ZÀ-ÖØ-Þ][^.,;:()»\"”\n]{2,45})")  # i18n: ok (motif, clé ou journal)
#: premiers mots qui ouvrent une phrase ordinaire et non un nom de compétence
_NOT_NAMES = frozenset(norm(w) for w in (
    "Il", "Elle", "Ce", "Cet", "Cette", "Le", "La", "Les", "Un", "Une", "Son", "Sa", "Ses", "Permet", "Donne", "Fait", "Lance",  # i18n: ok
    "Envoie", "Applique", "Inflige", "Si", "Quand", "Lorsque", "Pour", "Avec", "Sans", "En", "Au", "Aux", "Utilisez", "Utilise",  # i18n: ok
    lazy_gettext("Dès"), "Puis", "Ensuite", "Contre", "Sur", "Dans", "Cible", "Rend", "Soigne", "Gagne", "Octroie", lazy_gettext("Crée")))  # i18n: ok
_NAME_BEFORE_KEY = re.compile(r"((?:[\wÀ-ÿ'’-]+ ){0,3}[\wÀ-ÿ'’-]+)\s*\(\s*(?:Q|W|E|R|Passif)\s*\)")  # i18n: ok (motif, clé ou journal)
_QUOTED = re.compile(r"[«\"“]\s*([A-ZÀ-ÖØ-Þ][^»\"”\n]{2,50}?)\s*[»\"”]")  # i18n: ok (motif, clé ou journal)


def skill_problems(sentence: str, skills: dict[str, str]) -> list[str]:
    """Problèmes de noms de compétences dans la phrase : mauvaise touche ou nom absent de la liste blanche."""
    if not skills:
        return []
    out: list[str] = []
    low = norm(sentence)
    seen: set[str] = set()
    # 1. noms connus : la touche accolée (avant ou après) doit être la leur
    for name, key in skills.items():
        start = 0
        while True:
            i = low.find(name, start)
            if i < 0:
                break
            start = i + len(name)
            before, after = sentence_slice(sentence, low, i, len(name))
            m = _KEY_BEFORE.search(before) or _KEY_AFTER.search(after)
            if m and key_of(m.group(1)) != key:
                out.append(_("« %(name)s » est %(pretty)s (et non %(pretty_2)s)", name=name, pretty=_pretty(key), pretty_2=_pretty(key_of(m.group(1)))))
                seen.add(name)
    # 2. « touche — Nom » : le nom doit commencer comme une compétence de cette touche
    for m in _AFTER_KEY.finditer(sentence):
        key, raw = key_of(m.group(1)), norm(m.group("name"))
        good = [n for n, k in skills.items() if k == key]
        if any(raw.startswith(n) for n in good):
            continue
        other = [n for n in skills if raw.startswith(n)]
        if other:
            if other[0] not in seen:
                out.append(_("« %(v)s » est %(pretty)s (et non %(pretty_2)s)", v=other[0], pretty=_pretty(skills[other[0]]), pretty_2=_pretty(key)))
            continue
        shown = m.group("name").strip()
        words = shown.split()
        if len(words) > 4 or norm(words[0]) in _NOT_NAMES:
            continue  # début d'une phrase ordinaire (« Q — Inflige… »), pas un nom
        out.append(_("nom de compétence « %(shown)s » absent des faits", shown=shown))
    # 3. « Nom (touche) » : le dernier mot du groupe nominal, s'il est capitalisé, doit finir par un nom connu
    for m in _NAME_BEFORE_KEY.finditer(sentence):
        cand = norm(m.group(1))
        words = m.group(1).split()
        if not words or not words[-1][:1].isupper() or any(cand.endswith(n) for n in skills):
            continue
        if any(norm(w) in skills for w in words):
            continue
        out.append(_("nom de compétence « %(strip)s » absent des faits", strip=m.group(1).strip()))
    return list(dict.fromkeys(out))


def sentence_slice(sentence: str, low: str, i: int, n: int) -> tuple[str, str]:
    """Texte avant et après l'occurrence trouvée dans la forme normalisée (mêmes longueurs que l'original sauf espaces)."""
    s = re.sub(r"\s+", " ", sentence.translate(_APOS)).strip()
    return s[max(0, i - 16):i], s[i + n:i + n + 10]


def _pretty(key: str) -> str:
    return _("le passif") if key == "PASSIF" else _("la compétence %(key)s", key=key)


def name_problems(sentence: str, facts: Any, universe: Iterable[str] = (), *, facts_text: str | None = None) -> list[str]:
    """Noms invalides : compétences (touche/liste blanche), noms entre guillemets absents des faits, champions ou sorts
    d'un autre champion (``universe`` moins ce que disent les faits)."""
    skills = skills_of(facts)
    ft = fact_text(facts) if facts_text is None else facts_text
    out = skill_problems(sentence, skills)
    for m in _QUOTED.finditer(sentence):
        q = norm(m.group(1))
        if q and q not in ft and not any(q.startswith(n) for n in skills):
            out.append(_("nom « %(strip)s » absent des faits", strip=m.group(1).strip()))
    for name in universe:
        n = norm(name)
        if n in ft:
            continue
        if re.search(r"(?<![\wÀ-ÿ])" + re.escape(name) + r"(?![\wÀ-ÿ])", sentence):  # i18n: ok (motif, clé ou journal)
            out.append(_("« %(name)s » ne figure pas dans les faits", name=name))
    return list(dict.fromkeys(out))


def split_label(line: str) -> tuple[str, str]:
    """(étiquette, reste) : « Forces : … » → ("Forces", "…") ; sans étiquette courte → ("", ligne)."""
    lb, sep, rest = line.partition(":")
    if sep and 0 < len(lb.strip()) < _LABEL_MAX and rest.strip():
        return lb.strip(), rest.strip()
    return "", line.strip()


def sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENT.split(text.strip()) if s.strip()]


def sentence_problems(sentence: str, facts: Any, universe: Iterable[str] = (), *, facts_text: str | None = None) -> list[str]:
    """Raisons (courtes, en français) pour lesquelles la phrase doit être retirée ; liste vide = phrase valide."""
    from . import coach  # import tardif : coach importe ce module
    out: list[str] = []
    if INSTRUCTION.search(sentence):
        out.append(_("consigne recopiée"))
    if VAGUE.search(sentence):
        out.append(_("formule vague sans lien avec un fait"))
    bad = coach.foreign_numbers(sentence, facts)
    if bad:
        out.append(_("nombre absent des faits : ") + ", ".join(str(int(x) if x == int(x) else x) for x in bad[:3]))
    out += name_problems(sentence, facts, universe, facts_text=facts_text)
    return out


def clean(text: str, facts: Any, universe: Iterable[str] = ()) -> tuple[str, list[tuple[str, str]]]:
    """(texte nettoyé, [(phrase retirée, raison)]). Seules les phrases fautives disparaissent ; une ligne dont toutes les
    phrases sont retirées disparaît aussi (une étiquette seule n'a aucun sens). Les lignes « Règles… » / « Consigne… »
    sont retirées entières."""
    universe = list(universe)
    ft = fact_text(facts)
    lines_out: list[str] = []
    removed: list[tuple[str, str]] = []
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line:
            lines_out.append("")
            continue
        label, rest = split_label(line)
        if label and INSTRUCTION.search(label):
            removed.append((line[:120], _("consigne recopiée")))
            continue
        kept = []
        for sent in sentences(rest):
            why = sentence_problems(sent, facts, universe, facts_text=ft)
            if why:
                removed.append((sent[:160], "; ".join(why)))
            else:
                kept.append(sent)
        if kept:
            lines_out.append((f"{label} : " if label else "") + " ".join(kept))
    out = re.sub(r"\n{3,}", "\n\n", "\n".join(lines_out)).strip()
    return out, removed


def correction(removed: list[tuple[str, str]], limit: int = 4) -> str:
    """Consigne de correction citant précisément ce qui était faux (pour la régénération)."""
    items = [f"« {s[:90]} » ({why[:140]})" for s, why in removed[:limit]]
    return (_("Correction : ta réponse précédente contenait des éléments faux ou interdits : ") + " ; ".join(items) +
            _(". Reprends uniquement les nombres et les noms des faits, avec la touche exacte de chaque compétence, sans calculer ni inventer."))
