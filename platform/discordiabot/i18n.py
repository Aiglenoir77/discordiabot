"""Internationalisation : gettext (catalogues ``.po`` lus avec Babel), langue courante par contexte.

Principes
- Les **msgids sont le texte français** actuel (langue source) : un texte sans traduction s'affiche tel quel, donc un
  module non migré continue de fonctionner. Le français n'a pas de catalogue ; ``en`` est le catalogue de référence.
- Un domaine par composant : ``core`` (``discordiabot/locales``) et un domaine par module (``<dossier du module>/locales``,
  domaine = nom du module). Les domaines sont fusionnés par langue : ``_("texte")`` n'a pas à connaître son domaine.
- Catalogues : ``<racine>/<langue>/LC_MESSAGES/<domaine>.po`` (``.pot`` à la racine). Ils sont lus directement (pas
  d'étape ``compile`` ni de fichier binaire) et mis en cache ; ``scripts/i18n.py`` extrait, met à jour et contrôle.
- La langue courante est un ``ContextVar`` : une requête web ou une interaction Discord a la sienne, sans état global.

Dans Python : ``from discordiabot.i18n import _, ngettext`` puis ``_("Bonjour %(nom)s", nom=x)``.
Dans Jinja : ``{{ _("Texte") }}`` ou ``{% trans %}…{% endtrans %}`` (variables en ``%(nom)s``, ``%`` littéral doublé).
"""
from __future__ import annotations

import io
import logging
import re
from contextlib import contextmanager
from contextvars import ContextVar, Token
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from babel import Locale, UnknownLocaleError
from babel.dates import format_date as _babel_date, format_datetime as _babel_datetime, format_time, format_timedelta
from babel.messages.mofile import write_mo
from babel.messages.pofile import read_po
from babel.numbers import format_decimal as _babel_decimal
from babel.numbers import get_decimal_symbol, get_group_symbol
from babel.support import NullTranslations, Translations

log = logging.getLogger("discordiabot.i18n")

#: langue source des msgids (le français actuel) : jamais de catalogue, toujours disponible
SOURCE_LOCALE = "fr"
LOCALES_ROOT = Path(__file__).resolve().parent / "locales"
#: cookie de préférence de langue du tableau de bord et des sites publics
LANG_COOKIE = "discordiabot_lang"

_LOCALE_RE = re.compile(r"^[A-Za-z]{2,3}(?:[-_][A-Za-z0-9]{2,8})*$")

_current: ContextVar[str | None] = ContextVar("discordiabot_locale", default=None)
_default_locale = SOURCE_LOCALE
_domains: dict[str, Path] = {"core": LOCALES_ROOT}
_cache: dict[str, Translations | NullTranslations] = {}


# --- domaines et catalogues ---------------------------------------------------------------
def register_domain(domain: str, root: Path | str) -> None:
    """Déclare le dossier de catalogues d'un domaine (``root/<langue>/LC_MESSAGES/<domaine>.po``)."""
    path = Path(root)
    if _domains.get(domain) != path:
        _domains[domain] = path
        _cache.clear()


def unregister_domain(domain: str) -> None:
    if domain != "core" and _domains.pop(domain, None) is not None:
        _cache.clear()


def reset() -> None:
    """Remet les domaines et la langue par défaut à l'état initial (tests)."""
    global _default_locale
    _domains.clear()
    _domains["core"] = LOCALES_ROOT
    _cache.clear()
    _default_locale = SOURCE_LOCALE


def available_locales() -> list[str]:
    """Langues proposées : la langue source, puis celles qui ont au moins un catalogue ``.po`` (ordre alphabétique)."""
    found: set[str] = set()
    for domain, root in _domains.items():
        if root.is_dir():
            for child in root.iterdir():
                if child.is_dir() and (child / "LC_MESSAGES" / f"{domain}.po").is_file() and _LOCALE_RE.match(child.name):
                    found.add(child.name.replace("_", "-"))
    found.discard(SOURCE_LOCALE)
    return [SOURCE_LOCALE, *sorted(found)]


def normalize(code: str | None) -> str | None:
    """Code de langue (``en``, ``en-US``, ``fr_FR``…) -> code de catalogue disponible, ou None."""
    if not code or not isinstance(code, str):
        return None
    code = code.strip().replace("_", "-")
    if not _LOCALE_RE.match(code):
        return None
    available = {c.lower(): c for c in available_locales()}
    if code.lower() in available:
        return available[code.lower()]
    return available.get(code.split("-")[0].lower())


def pick_locale(accept_language: str | None) -> str | None:
    """Meilleure langue disponible d'un en-tête ``Accept-Language`` (poids ``q`` respectés), ou None."""
    if not accept_language or len(accept_language) > 500:
        return None
    ranked: list[tuple[float, int, str]] = []
    for pos, part in enumerate(accept_language.split(",")):
        tag, _, params = part.strip().partition(";")
        weight = 1.0
        m = re.search(r"q\s*=\s*([0-9.]+)", params)
        if m:
            try:
                weight = float(m.group(1))
            except ValueError:
                weight = 0.0
        if tag and tag != "*" and weight > 0:
            ranked.append((-weight, pos, tag))
    for _w, _p, tag in sorted(ranked):
        found = normalize(tag)
        if found:
            return found
    return None


def _load(locale: str) -> Translations | NullTranslations:
    cached = _cache.get(locale)
    if cached is not None:
        return cached
    merged: Translations | None = None
    if locale != SOURCE_LOCALE:
        for domain, root in _domains.items():
            po = root / locale / "LC_MESSAGES" / f"{domain}.po"
            if not po.is_file():
                continue
            try:
                with po.open("rb") as fh:
                    catalog = read_po(fh, locale=locale.replace("-", "_"))
                buf = io.BytesIO()
                write_mo(buf, catalog)  # messages « fuzzy » et sans traduction exclus
                buf.seek(0)
                translations = Translations(buf, domain=domain)
            except Exception:
                log.exception("Catalogue illisible ignoré : %s", po)
                continue
            if merged is None:
                merged = translations
            else:
                merged.merge(translations)
    result: Translations | NullTranslations = merged if merged is not None else NullTranslations()
    _cache[locale] = result
    return result


# --- langue courante ---------------------------------------------------------------------
def default_locale() -> str:
    return _default_locale


def set_default_locale(code: str | None) -> str:
    """Langue par défaut de l'instance (utilisée quand ni le visiteur ni le membre n'en choisit une)."""
    global _default_locale
    _default_locale = normalize(code) or SOURCE_LOCALE
    return _default_locale


def current_locale() -> str:
    """Langue du contexte (requête, interaction) ; à défaut celle de l'instance (événements, tâches de fond)."""
    return _current.get() or _default_locale


def set_locale(code: str | None) -> Token:
    """Fixe la langue du contexte courant (requête, interaction) ; renvoie le jeton pour ``reset_locale``."""
    return _current.set(normalize(code) or _default_locale)


def reset_locale(token: Token) -> None:
    _current.reset(token)


@contextmanager
def using(code: str | None) -> Iterator[str]:
    """``with using("en"): …`` : exécute un bloc dans une autre langue (ex. réponse éphémère au membre)."""
    token = set_locale(code)
    try:
        yield current_locale()
    finally:
        reset_locale(token)


def locale_from_discord(code: str | None) -> str | None:
    """Locale Discord (``en-US``, ``fr``, ``es-ES``…) -> langue disponible, ou None."""
    return normalize(code)


# --- traduction ---------------------------------------------------------------------------
def _translations() -> Translations | NullTranslations:
    return _load(current_locale())


def raw_gettext(message: str) -> str:
    return _translations().gettext(message)


def raw_ngettext(singular: str, plural: str, n: int) -> str:
    return _translations().ngettext(singular, plural, n)


def raw_pgettext(context: str, message: str) -> str:
    return _translations().pgettext(context, message)


def raw_npgettext(context: str, singular: str, plural: str, n: int) -> str:
    return _translations().npgettext(context, singular, plural, n)


def gettext(message: str, **variables: Any) -> str:
    """Texte traduit dans la langue courante ; ``%(nom)s`` remplacé par ``variables`` s'il y en a."""
    text = raw_gettext(message)
    return text % variables if variables else text


def ngettext(singular: str, plural: str, n: int, **variables: Any) -> str:
    """Pluriel : ``%(n)s`` est fourni automatiquement."""
    variables.setdefault("n", n)
    return raw_ngettext(singular, plural, n) % variables


def pgettext(context: str, message: str, **variables: Any) -> str:
    text = raw_pgettext(context, message)
    return text % variables if variables else text


_ = gettext


class LazyString(str):
    """Texte traduit au moment de l'affichage (constantes de module évaluées avant la requête).

    C'est un ``str`` (le texte français d'origine) : il passe partout où le code attend une chaîne (JSON, ``join``,
    dessin d'image). ``str(x)``, le formatage et les opérations courantes renvoient le texte dans la langue courante."""

    def __new__(cls, message: str, **variables: Any):
        obj = super().__new__(cls, message)
        obj._variables = variables
        obj._context = None
        return obj

    def __str__(self) -> str:
        if self._context is not None:
            return pgettext(self._context, str.__str__(self), **self._variables)
        return gettext(str.__str__(self), **self._variables)

    @property
    def message(self) -> str:
        """Le msgid d'origine (texte français du code)."""
        return str.__str__(self)

    def __repr__(self) -> str:
        return f"LazyString({self.message!r})"

    def __html__(self) -> str:  # utilisable tel quel dans un gabarit Jinja (échappé comme une chaîne)
        from markupsafe import escape
        return str(escape(str(self)))

    def __add__(self, other: object) -> str:
        return str(self) + str(other)

    def __radd__(self, other: object) -> str:
        return str(other) + str(self)

    def __mod__(self, other: Any) -> str:
        return str(self) % other

    def __len__(self) -> int:
        return len(str(self))

    def __contains__(self, item: object) -> bool:
        return str(item) in str(self)

    def __iter__(self):
        return iter(str(self))

    def __getitem__(self, key: Any) -> str:
        return str(self)[key]

    def __format__(self, spec: str) -> str:
        return format(str(self), spec)

    def __eq__(self, other: object) -> bool:
        return str(self) == str(other)

    def __ne__(self, other: object) -> bool:
        return str(self) != str(other)

    def __hash__(self) -> int:
        return hash(self.message)

    def __lt__(self, other: object) -> bool:  # tri par titre (filtre Jinja ``sort``)
        return str(self) < str(other)

    def __gt__(self, other: object) -> bool:
        return str(self) > str(other)

    def __le__(self, other: object) -> bool:
        return str(self) <= str(other)

    def __ge__(self, other: object) -> bool:
        return str(self) >= str(other)


def _translated_method(name: str):
    def method(self, *args: Any, **kwargs: Any) -> Any:
        return getattr(str(self), name)(*args, **kwargs)
    method.__name__ = name
    return method


for _name in ("lower", "upper", "title", "capitalize", "casefold", "strip", "lstrip", "rstrip", "replace", "split", "rsplit",
              "splitlines", "startswith", "endswith", "find", "rfind", "index", "count", "format", "ljust", "rjust",
              "center", "partition", "rpartition", "swapcase", "zfill", "encode", "removeprefix", "removesuffix"):
    setattr(LazyString, _name, _translated_method(_name))
del _name


def lazy_gettext(message: str, **variables: Any) -> LazyString:
    return LazyString(message, **variables)


def lazy_pgettext(context: str, message: str, **variables: Any) -> LazyString:
    """``lazy_gettext`` avec contexte : même texte français, sens différents (« Jeu » : jeudi ou jeu vidéo)."""
    lazy = LazyString(message, **variables)
    lazy._context = context
    return lazy


# --- noms, nombres, dates ---------------------------------------------------------------------
def locale_name(code: str) -> str:
    """Nom de la langue dans cette langue (``English``, ``Français``)."""
    try:
        return Locale.parse(code.replace("-", "_")).get_display_name(code.replace("-", "_")).capitalize()
    except (UnknownLocaleError, ValueError):
        return code


def format_number(value: Any, locale: str | None = None) -> str:
    """Nombre avec les séparateurs de la langue (``12 345`` en français, ``12,345`` en anglais)."""
    try:
        return _babel_decimal(value, locale=(locale or current_locale()).replace("-", "_"))
    except (UnknownLocaleError, ValueError, TypeError):
        return str(value)


def decimal_symbol() -> str:
    """Séparateur décimal de la langue courante (``,`` en français, ``.`` en anglais)."""
    try:
        return get_decimal_symbol(current_locale().replace("-", "_"))
    except (UnknownLocaleError, ValueError):
        return "."


def group_symbol() -> str:
    """Séparateur des milliers de la langue courante (espace fine insécable en français, ``,`` en anglais)."""
    try:
        return get_group_symbol(current_locale().replace("-", "_"))
    except (UnknownLocaleError, ValueError):
        return ","


def localize_number(value: Any, space: str | None = None) -> str:
    """Nombre déjà mis en forme par Python (``1,234.5``) -> séparateurs de la langue courante (``1 234,5``).

    L'arrondi et le nombre de décimales restent ceux de l'appelant. ``space`` remplace l'espace des milliers quand la
    langue en utilise une (police d'image sans espace fine, par exemple)."""
    group = group_symbol()
    if space is not None and group.isspace():
        group = space
    return str(value).translate({ord(","): group, ord("."): decimal_symbol()})


def ordinal(n: int) -> str:
    """Rang court : ``1er``, ``2e`` en français ; ``1st``, ``2nd``, ``11th`` en anglais ; le nombre seul sinon."""
    language = current_locale().split("-")[0]
    if language == "fr":
        return "1er" if n == 1 else f"{n}e"
    if language == "en":
        return f"{n}{'th' if n % 100 in (11, 12, 13) else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"
    return str(n)


#: format de date/heure par défaut du français (historique du tableau de bord) ; les autres langues suivent Babel
_FR_DATETIME = "dd/MM/yyyy HH:mm"


def format_datetime(value: datetime, tz: Any, locale: str | None = None) -> str:
    """Date et heure courtes dans le fuseau ``tz`` et la langue (``30/11/2026 20:08`` en français)."""
    code = locale or current_locale()
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    value = value.astimezone(tz)
    try:
        if code == SOURCE_LOCALE:
            return _babel_datetime(value, _FR_DATETIME, locale="fr")
        return _babel_datetime(value, "short", locale=code.replace("-", "_"))
    except (UnknownLocaleError, ValueError):
        return value.strftime("%Y-%m-%d %H:%M")


def _aware(value: datetime | str) -> datetime:
    """``datetime`` avec fuseau ; une valeur naïve ou une chaîne SQLite est en UTC."""
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _babel_locale(locale: str | None = None) -> str:
    return (locale or current_locale()).replace("-", "_")


def format_ago(value: datetime | str, now: datetime | None = None) -> str:
    """Temps écoulé dans la langue courante : « il y a 3 heures »."""
    seconds = min(0, int((_aware(value) - (now or datetime.now(timezone.utc))).total_seconds()))
    return format_timedelta(seconds or -1, granularity="minute", add_direction=True, locale=_babel_locale())


def format_day(value: datetime) -> str:
    """Jour en toutes lettres, avec majuscule : « Samedi 26 décembre »."""
    locale = Locale.parse(_babel_locale())
    # le motif « jour abrégé, date » de la langue, avec le nom du jour en entier
    pattern = locale.datetime_skeletons["MMMMEd"].pattern.replace("E", "EEEE")
    text = _babel_date(value, pattern, locale=locale)
    return text[:1].upper() + text[1:]


def format_clock(value: datetime | str, tz: Any) -> str:
    """Heure seule : « 21:00 » en français, « 9:00 PM » en anglais."""
    return format_time(_aware(value).astimezone(tz), "short", locale=_babel_locale())


# --- Jinja ---------------------------------------------------------------------------------------
def install_jinja(env: Any) -> None:
    """Active ``{{ _() }}`` / ``{% trans %}`` dans un environnement Jinja, avec la langue courante."""
    env.add_extension("jinja2.ext.i18n")
    env.policies["ext.i18n.trimmed"] = True  # espaces et retours à la ligne normalisés dans les blocs trans
    env.install_gettext_callables(raw_gettext, raw_ngettext, newstyle=True,
                                  pgettext=raw_pgettext, npgettext=raw_npgettext)
    env.globals["current_locale"] = current_locale
    env.globals["locale_choices"] = lambda: [(c, locale_name(c)) for c in available_locales()]
    env.globals["decimal_symbol"] = decimal_symbol
    env.filters["number"] = format_number
    env.filters["localnum"] = localize_number
    env.filters["ordinal"] = ordinal
    env.filters["ago"] = format_ago


# --- commandes slash ----------------------------------------------------------------------------
_SLASH_NAME_RE = re.compile(r"^[-_\w]{1,32}$")
#: emplacements dont Discord impose la forme (minuscules, sans espace, 1 à 32 caractères)
_STRICT_NAMES = frozenset({"command_name", "group_name", "parameter_name"})


def make_command_translator():
    """``app_commands.Translator`` qui traduit noms et descriptions des commandes d'après les catalogues.

    Le texte français du code est le msgid ; Discord affiche la traduction selon la langue du client. Un nom traduit
    invalide (majuscule, espace, plus de 32 caractères) est ignoré plutôt que de faire échouer la synchronisation."""
    from discord import Locale as DiscordLocale
    from discord import app_commands

    class CommandTranslator(app_commands.Translator):
        async def translate(self, string, locale: DiscordLocale, context) -> str | None:
            code = normalize(str(locale.value))
            if not code or code == SOURCE_LOCALE:
                return None
            text = str(string)
            with using(code):
                translated = raw_gettext(text)
            if translated == text:
                return None
            kind = getattr(getattr(context, "location", None), "name", "")
            if kind in _STRICT_NAMES and not (_SLASH_NAME_RE.match(translated) and translated == translated.lower()):
                log.warning("Nom de commande traduit invalide ignoré (%s) : %r", code, translated)
                return None
            return translated[:100]

    return CommandTranslator()
