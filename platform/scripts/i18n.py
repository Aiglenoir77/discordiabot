#!/usr/bin/env python3
"""Outil de traduction : extrait les textes, met à jour les catalogues et les contrôle (CI).

Usage (depuis ``platform/``) :
    python scripts/i18n.py extract            réécrit les modèles ``.pot`` (un par domaine)
    python scripts/i18n.py update [--init xx] fusionne les modèles dans les ``.po`` (crée ``xx`` avec --init)
    python scripts/i18n.py check [--require en]   contrôle : modèles à jour, catalogues complets et cohérents
    python scripts/i18n.py lint               repère le texte français écrit hors de _() dans les modules traduits

Domaines : ``core`` (``discordiabot/``, hors modules) et un domaine par module ayant un dossier ``locales/``
(``discordiabot/modules/<nom>/locales``). Les msgids sont le texte français du code ; le français n'a pas de catalogue.
Le ``.pot`` est déterministe (pas de date, pas de numéros de ligne) pour que ``check`` puisse le comparer.
"""
from __future__ import annotations

import argparse
import ast
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

PLATFORM = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLATFORM))

from babel.messages.catalog import Catalog  # noqa: E402
from babel.messages.extract import extract_from_dir  # noqa: E402
from babel.messages.pofile import read_po, write_po  # noqa: E402

from jinja2 import Environment, nodes  # noqa: E402

import discordiabot  # noqa: E402

METHODS = [("**.py", "python"), ("**/templates/**.html", "jinja2")]
OPTIONS = {"**/templates/**.html": {"extensions": "jinja2.ext.i18n", "trimmed": "true", "newstyle_gettext": "true"}}
KEYWORDS = {"_": None, "gettext": None, "ngettext": (1, 2), "pgettext": ((1, "c"), 2), "npgettext": ((1, "c"), 2, 3),
            "lazy_gettext": None, "lazy_pgettext": ((1, "c"), 2), "locale_str": None}
FIXED_DATE = datetime(2026, 1, 1, tzinfo=timezone.utc)
HEADER = "# Catalogue de traduction DiscordiaBot (domaine {domain}), licence AGPL-3.0.\n# Les msgids sont le texte français du code."
BUGS = "https://github.com/Aiglenoir77/discordiabot/issues"
TEAM = "DiscordiaBot contributors"
_PLACEHOLDER = re.compile(r"%\((\w+)\)[sd]")


def domains() -> dict[str, tuple[Path, Path]]:
    """domaine -> (dossier des sources, dossier des catalogues)."""
    found = {"core": (PLATFORM / "discordiabot", PLATFORM / "discordiabot" / "locales")}
    modules = PLATFORM / "discordiabot" / "modules"
    for loc in sorted(modules.glob("*/locales")):
        found[loc.parent.name] = (loc.parent, loc)
    return found


def _skip(domain: str, root: Path):
    def keep(dirname: str) -> bool:
        base = Path(dirname).name
        if base in {"__pycache__", "static", "locales"}:
            return False
        return not (domain == "core" and base == "modules" and Path(dirname).parent == root)
    return keep


def extract(domain: str) -> Catalog:
    root, _loc = domains()[domain]
    catalog = Catalog(project="DiscordiaBot" if domain == "core" else domain, version=discordiabot.__version__,
                      creation_date=FIXED_DATE, revision_date=FIXED_DATE, charset="utf-8", fuzzy=False,
                      header_comment=HEADER.format(domain=domain), msgid_bugs_address=BUGS,
                      last_translator=TEAM, language_team=TEAM)
    for filename, lineno, message, comments, context in extract_from_dir(
            str(root), method_map=METHODS, options_map=OPTIONS, keywords=KEYWORDS, directory_filter=_skip(domain, root)):
        catalog.add(message, None, [(str(Path(filename).as_posix()), lineno)], auto_comments=comments, context=context)
    return catalog


def _write(catalog: Catalog, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as fh:
        write_po(fh, catalog, width=110, no_location=True, omit_header=False, sort_output=True)


def pot_path(domain: str) -> Path:
    return domains()[domain][1] / f"{domain}.pot"


def po_path(domain: str, lang: str) -> Path:
    return domains()[domain][1] / lang / "LC_MESSAGES" / f"{domain}.po"


def languages(domain: str) -> list[str]:
    loc = domains()[domain][1]
    return sorted(p.parent.parent.name for p in loc.glob(f"*/LC_MESSAGES/{domain}.po"))


def _msgids(catalog: Catalog) -> set:
    return {(m.id if isinstance(m.id, str) else tuple(m.id), m.context) for m in catalog if m.id}


def cmd_extract() -> int:
    for domain in domains():
        _write(extract(domain), pot_path(domain))
        print(f"{pot_path(domain).relative_to(PLATFORM)} écrit")
    return 0


def cmd_update(init: str | None) -> int:
    for domain in domains():
        template = extract(domain)
        _write(template, pot_path(domain))
        langs = set(languages(domain)) | ({init} if init else set())
        for lang in sorted(langs):
            path = po_path(domain, lang)
            if path.is_file():
                with path.open("rb") as fh:
                    current = read_po(fh, locale=lang)
            else:
                current = Catalog(locale=lang, project=template.project, version=template.version,
                                  creation_date=FIXED_DATE, revision_date=FIXED_DATE, charset="utf-8", fuzzy=False,
                                  header_comment=HEADER.format(domain=domain), msgid_bugs_address=BUGS,
                                  last_translator=TEAM, language_team=TEAM)
            current.update(template, no_fuzzy_matching=True)  # jamais de traduction « devinée »
            current.creation_date = current.revision_date = FIXED_DATE
            current.obsolete.clear()
            _write(current, path)
            print(f"{path.relative_to(PLATFORM)} mis à jour")
    return 0


def _placeholders(text: str) -> set[str]:
    return set(_PLACEHOLDER.findall(text))


def conflicts() -> list[str]:
    """Même msgid (et contexte) traduit différemment par deux domaines : ils sont fusionnés, l'un masquerait l'autre."""
    problems: list[str] = []
    seen: dict[tuple, tuple[str, tuple]] = {}
    for domain in domains():
        for lang in languages(domain):
            with po_path(domain, lang).open("rb") as fh:
                cat = read_po(fh, locale=lang)
            for message in cat:
                strings = (message.string,) if isinstance(message.string, str) else tuple(message.string)
                if not message.id or message.fuzzy or not any(strings):
                    continue
                msgid = message.id if isinstance(message.id, str) else message.id[0]
                other, previous = seen.setdefault((lang, message.context, msgid), (domain, strings))
                if previous[0] != strings[0]:
                    problems.append(f"{lang}: « {msgid[:60]} » vaut « {previous[0]} » dans {other} et « {strings[0]} » dans "
                                    f"{domain} : distinguer les sens avec pgettext / lazy_pgettext")
    return problems


def cmd_check(require: list[str]) -> int:
    problems: list[str] = conflicts()
    for domain in domains():
        template = extract(domain)
        pot = pot_path(domain)
        if not pot.is_file():
            problems.append(f"{domain}: {pot.name} absent (lancer « python scripts/i18n.py extract »)")
        else:
            with pot.open("rb") as fh:
                committed = read_po(fh)
            missing = _msgids(template) - _msgids(committed)
            stale = _msgids(committed) - _msgids(template)
            if missing or stale:
                problems.append(f"{domain}: {pot.name} n'est pas à jour ({len(missing)} texte(s) à ajouter, "
                                f"{len(stale)} à retirer) : lancer « python scripts/i18n.py update »")
        for ident in template:
            if not ident.id:
                continue
            for text in ([ident.id] if isinstance(ident.id, str) else ident.id):
                if "%" in re.sub(r"%\(\w+\)[sd]|%%", "", text):
                    problems.append(f"{domain}: « {text[:60]} » contient un % isolé : le doubler (%%)")
        for lang in languages(domain):
            with po_path(domain, lang).open("rb") as fh:
                cat = read_po(fh, locale=lang)
            for message in cat:
                if not message.id:
                    continue
                msgid = message.id if isinstance(message.id, str) else message.id[0]
                strings = [message.string] if isinstance(message.string, str) else list(message.string)
                if lang in require:
                    if message.fuzzy:
                        problems.append(f"{domain}/{lang}: « {msgid[:60]} » est marqué fuzzy")
                    elif not any(strings):
                        problems.append(f"{domain}/{lang}: « {msgid[:60]} » n'est pas traduit")
                if any(strings) and not message.fuzzy:
                    ids = message.id if isinstance(message.id, tuple) else (message.id,)
                    wanted = set().union(*(_placeholders(i) for i in ids))
                    if any(_placeholders(t) - {"n"} != wanted - {"n"} for t in strings if t):
                        problems.append(f"{domain}/{lang}: variables différentes pour « {msgid[:60]} »")
            known = _msgids(template)
            for message in cat:
                if message.id and (message.id if isinstance(message.id, str) else tuple(message.id), message.context) not in known:
                    problems.append(f"{domain}/{lang}: « {str(message.id)[:60]} » n'existe plus dans le code")
        for lang in require:
            if lang not in languages(domain) and _msgids(template):
                problems.append(f"{domain}: catalogue « {lang} » absent")
    for p in problems:
        print(p)
    print(f"{len(problems)} problème(s)" if problems else "catalogues OK")
    return 1 if problems else 0


# --- lint : texte français oublié --------------------------------------------------------------
_TRANSLATORS = {"_", "gettext", "ngettext", "pgettext", "npgettext", "lazy_gettext", "lazy_pgettext", "locale_str"}
_LOGGERS = {"log", "logger", "logging"}
_ACCENT = re.compile("[àâäçéèêëîïôöûùüÿœ]", re.IGNORECASE)
_FR_WORDS = {"le", "la", "les", "des", "du", "une", "est", "pas", "sur", "avec", "pour", "dans", "que", "qui",
             "vous", "tu", "ton", "ta", "nous", "aucun", "aucune", "impossible", "introuvable", "erreur",
             "de", "en", "et", "un", "au", "aux", "ce", "cette", "il", "elle", "je", "ia"}
#: mots français sans accent, sans sens en anglais : un seul suffit à reconnaître un libellé court (« Plus de kills », « Lundi »)
_FR_STRONG = set("""
    aucun aucune avant avec contre dans depuis derniers derniere dont entre leur leurs moins nos notre nous par pendant
    plus pour puis quand ses sous sur tous toutes tout votre vos vous une des les est
    lundi mardi mercredi jeudi vendredi samedi dimanche janvier mars avril mai juin juillet septembre octobre novembre
    jour jours semaine semaines mois heure heures matin nuit soir hier demain
    partie parties victoire victoires mort morts duels joueur joueurs joueuse membre membres salon salons serveur niveau niveaux
    perdu perdus perdue gagner gagnant perdant vainqueur gain gains paris pari parier solde mise montant
    meilleur meilleure meilleurs meilleures pire haut bas milieu tireur combattant facile moyen moyenne hausse baisse
    bannissement fiche saison jouer joue terminer finir remporter atteindre monter obtenir choisir choisis enregistrer envoyer publier supprimer ajouter
    modifier annuler valider fermer ouvrir voir lancer suivre suivant difficile critique analyse analyses inhibiteur inhibiteurs ancestral ensemble nom abattu bleu rouge fort
    immobilisations compte comptes attente
    sbires sbire tours tour balise balises tourelle tourelles boucliers soins primes monstres
    armure puissance ressource vitesse attaque magie magiques physiques purs vie survie polyvalent polyvalence finisseur
    chasseur fer lance montagne chimtech argent platine diamant bilan comparaison profil cartes statistiques statistique
    objectifs chronologie confrontations joueurs parfait parfaite premier premiers seul seule facteur nouveau nouvelle nouveaux
    nouvelles gratuit gratuite gratuits jeu jeux classement classements moment poste postes adverse adverses
    arbre sort sorts apparence appels appel rattrapage chargement chargements inconnu inconnue invalide invalides
    indisponible insuffisant insuffisante obligatoire manquant manquante interrompu personnelle globale normale normales
    aveugle rapide courte longue autre autres propres pacifiste survivant assidu gladiateur mot passe jamais toujours aussi
""".split())
_KEY = re.compile(r"[a-z0-9_./:#?=&%{}*-]*")  # clé, adresse, identifiant : jamais un texte affiché
_NOT_TEXT = re.compile(r"^\s*(?:SELECT|UPDATE|INSERT|DELETE|CREATE|ALTER|DROP|BEGIN|ORDER BY|AND|FROM|WHERE)\b|https?://|^Europe/|\\[bdsSw]|^rbot:"
                       r"|\{[\w-]+:")  # SQL, adresses, fuseaux, expressions régulières, CSS
_TAGS = re.compile(r"<[^>]*>")
_PRAGMA = "i18n: ok"


def _looks_french(text: str) -> bool:
    if not text.strip():
        return False
    if _ACCENT.search(text):
        return True
    if _KEY.fullmatch(text) or _NOT_TEXT.search(text):
        return False
    words = [w.split("'")[-1] for w in re.findall(r"[a-zA-Z']+", _TAGS.sub(" ", text).lower())]
    if len(words) >= 2 and any(w in _FR_WORDS for w in words):
        return True
    return any(w in _FR_STRONG for w in words)


def _is_translator(call: ast.Call) -> bool:
    f = call.func
    name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
    if name in _TRANSLATORS:
        return True
    if name == "audit":  # journal d'audit du tableau de bord : technique, laissé en français
        return True
    return isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id in _LOGGERS


def lint_python(path: Path) -> list[str]:
    source = path.read_text(encoding="utf-8")
    lines = source.splitlines()
    tree = ast.parse(source)
    found: list[str] = []

    def visit(node: ast.AST) -> None:
        if isinstance(node, ast.Call) and _is_translator(node):
            return
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant):
                for child in body[1:]:
                    visit(child)
                for extra in (*getattr(node, "decorator_list", []), *getattr(getattr(node, "args", None), "defaults", []),
                              *(d for d in getattr(getattr(node, "args", None), "kw_defaults", []) if d is not None)):
                    visit(extra)
                return
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and _looks_french(node.value):
            ends = {node.lineno, node.end_lineno or node.lineno}  # texte sur plusieurs lignes : première ou dernière
            if not any(_PRAGMA in lines[n - 1] for n in ends if n <= len(lines)):
                found.append(f"{path}:{node.lineno}: texte français hors de _() : {node.value[:60]!r}")
            return
        for child in ast.iter_child_nodes(node):
            visit(child)

    visit(tree)
    return found


_TPL_STRIP = [
    re.compile(r"\{#.*?#\}", re.S), re.compile(r"\{%\s*trans\b.*?\{%\s*endtrans\s*%\}", re.S),
    re.compile(r"\{\{.*?\}\}", re.S), re.compile(r"\{%.*?%\}", re.S),
    re.compile(r"<script\b.*?</script>", re.S | re.I), re.compile(r"<style\b.*?</style>", re.S | re.I),
    re.compile(r"<!--.*?-->", re.S),
]
_TPL_ATTR = re.compile(r"""\b(?:placeholder|title|aria-label|alt|data-confirm)\s*=\s*(?:"([^"]*)"|'([^']*)')""")


def _jinja_literals(source: str) -> list[tuple[int, str]]:
    """Textes écrits dans les expressions Jinja (``{{ 'victoire' if … }}``), hors appels à ``_()`` et clés de comparaison."""
    env = Environment(extensions=["jinja2.ext.i18n", "jinja2.ext.do", "jinja2.ext.loopcontrols"])
    found: list[tuple[int, str]] = []

    def visit(node: nodes.Node, shown: bool) -> None:
        if isinstance(node, nodes.Const):
            if isinstance(node.value, str) and (_looks_french(node.value) or (shown and node.value.strip() in _FR_STRONG)):
                found.append((node.lineno, node.value))
            return
        if isinstance(node, nodes.Call) and isinstance(node.node, nodes.Name) and node.node.name in _TRANSLATORS:
            for child in (*node.args, *node.kwargs):
                if not isinstance(child, nodes.Const):
                    visit(child, False)
            return
        if isinstance(node, (nodes.Compare, nodes.Getitem)):  # clés et valeurs comparées : jamais affichées
            return
        if isinstance(node, nodes.Pair):
            visit(node.value, False)
            return
        if isinstance(node, nodes.CondExpr):
            for child in (node.expr1, node.expr2):
                if child is not None:
                    visit(child, shown)
            return
        for child in node.iter_child_nodes():
            visit(child, isinstance(node, (nodes.Output, nodes.Concat)))

    visit(env.parse(source), False)
    return found


def lint_template(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    found = [f"{path}:{n}: texte français hors de _() : {value[:60]!r}" for n, value in _jinja_literals(text)
             if _PRAGMA not in lines[n - 1]]
    for i, line in enumerate(text.splitlines(), start=1):
        for m in _TPL_ATTR.finditer(line):
            value = re.sub(r"\{\{.*?\}\}|\{%.*?%\}", "", m.group(1) or m.group(2) or "")
            if _looks_french(value):
                found.append(f"{path}:{i}: attribut français hors de _() : {value[:60]!r}")
    stripped = text
    for rx in _TPL_STRIP:
        stripped = rx.sub(lambda m: "\n" * m.group(0).count("\n"), stripped)
    for i, line in enumerate(stripped.splitlines(), start=1):
        visible = re.sub(r"<[^>]*>", " ", line)
        if _looks_french(visible):
            found.append(f"{path}:{i}: texte français hors de _() : {visible.strip()[:60]!r}")
    found.sort(key=lambda msg: int(msg[len(str(path)) + 1:].split(":", 1)[0]))  # par numéro de ligne
    return found


def cmd_lint() -> int:
    problems: list[str] = []
    for domain, (root, _loc) in domains().items():
        if domain == "core":
            continue
        for py in sorted(root.rglob("*.py")):
            if "__pycache__" not in py.parts:
                problems += lint_python(py)
        for html in sorted((root / "templates").rglob("*.html")) if (root / "templates").is_dir() else []:
            problems += lint_template(html)
    for p in problems:
        print(p)
    print(f"{len(problems)} texte(s) non traduit(s)" if problems else "lint i18n OK")
    return 1 if problems else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("extract")
    up = sub.add_parser("update")
    up.add_argument("--init", help="crée le catalogue de cette langue (ex. es)")
    sub.add_parser("lint")
    ck = sub.add_parser("check")
    ck.add_argument("--require", action="append", default=["en"], help="langue qui doit être complète (défaut : en)")
    args = parser.parse_args(argv)
    if args.cmd == "extract":
        return cmd_extract()
    if args.cmd == "update":
        return cmd_update(args.init)
    if args.cmd == "lint":
        return cmd_lint()
    return cmd_check(sorted(set(args.require)))


if __name__ == "__main__":
    raise SystemExit(main())
