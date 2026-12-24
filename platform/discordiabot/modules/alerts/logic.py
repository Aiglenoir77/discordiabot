"""Logique pure du module alerts : lecture des flux, sélection des nouveautés, rendu, validation.

Aucune dépendance au réseau, à la base ou au bot connecté : tout est testable directement.

Un *élément* (item) est un dict : ``id``, ``title``, ``url``, ``published`` (datetime UTC aware ou None),
``thumbnail``, ``author``, ``summary``, ``is_short`` (YouTube), ``game`` (Twitch).
"""
from __future__ import annotations

import html
import re
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Iterable, Mapping
from urllib.parse import urlparse

import discord
from defusedxml import ElementTree as ET

from discordiabot.i18n import _, lazy_gettext

UTC = timezone.utc

TYPES = {"youtube": "YouTube", "twitch": "Twitch", "rss": "RSS / Atom"}
COLORS = {"youtube": 0xFF0000, "twitch": 0x9146FF, "rss": 0xF26522}
ICONS = {"youtube": "▶️", "twitch": "🟣", "rss": "📰"}

DEFAULT_TEMPLATES = {
    "youtube": lazy_gettext("{mention} **{name}** a publié une nouvelle vidéo : **{title}**\n{url}"),
    "twitch": lazy_gettext("{mention} **{name}** est en live sur Twitch : **{title}** ({game})\n{url}"),
    "rss": lazy_gettext("{mention} Nouvel article sur **{name}** : **{title}**\n{url}"),
}

#: statuts de l'historique : valeurs stockées en base (ne pas traduire), affichées via STATUS_LABELS
STATUS_POSTED = "publié"  # i18n: ok
STATUS_TEST = "publié (test)"  # i18n: ok
STATUS_ERROR = "erreur"  # i18n: ok
STATUS_ENDED = "live terminé"  # i18n: ok
STATUS_LABELS = {
    STATUS_POSTED: lazy_gettext("publié"),
    STATUS_TEST: lazy_gettext("publié (test)"),
    STATUS_ERROR: lazy_gettext("erreur"),
    STATUS_ENDED: lazy_gettext("live terminé"),
}


def status_label(status: str) -> str:
    """Libellé affichable d'un statut de l'historique (les valeurs inconnues restent telles quelles)."""
    label = STATUS_LABELS.get(status)
    return str(label) if label is not None else status
VARIABLES = ("{name}", "{title}", "{url}", "{game}", "{mention}")

YOUTUBE_MAX_AGE = timedelta(hours=24)
MAX_PER_PASS = 5
MIN_INTERVAL = 2
MAX_INTERVAL = 24 * 60
DEFAULT_INTERVAL = 5
MAX_TEMPLATE = 1500

NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "yt": "http://www.youtube.com/xml/schemas/2015",
    "media": "http://search.yahoo.com/mrss/",
}

_CHANNEL_ID = r"UC[0-9A-Za-z_-]{22}"
_CHANNEL_ID_RE = re.compile(rf"^{_CHANNEL_ID}$")
_HANDLE_RE = re.compile(r"^@[\w.\-·]{3,100}$", re.UNICODE)
_TWITCH_LOGIN_RE = re.compile(r"^[a-z0-9_]{1,25}$")
_SNOWFLAKE_RE = re.compile(r"^\d{15,22}$")
_TAG_RE = re.compile(r"<[^>]+>")


# --- outils -------------------------------------------------------------------------------------
def now_utc() -> datetime:
    return datetime.now(UTC)


def to_iso(dt: datetime | None) -> str | None:
    return dt.astimezone(UTC).isoformat() if dt else None


def parse_date(value: str | None) -> datetime | None:
    """Date ISO 8601 (Atom) ou RFC 822 (RSS) → datetime UTC aware ; None si illisible."""
    v = (value or "").strip()
    if not v:
        return None
    dt: datetime | None = None
    try:
        dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        try:
            dt = parsedate_to_datetime(v)
        except (TypeError, ValueError, IndexError):
            return None
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def strip_html(text: str | None, limit: int = 300) -> str:
    t = html.unescape(_TAG_RE.sub(" ", text or ""))
    t = re.sub(r"\s+", " ", t).strip()
    return t if len(t) <= limit else t[: limit - 1].rstrip() + "…"


def _local(tag: Any) -> str:
    """Nom de balise sans espace de noms ("{ns}entry" → "entry")."""
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _child(el, name: str):
    for c in el:
        if _local(c.tag) == name:
            return c
    return None


def _children(el, name: str) -> list:
    return [c for c in el if _local(c.tag) == name]


def _text(el, name: str) -> str:
    c = _child(el, name)
    return (c.text or "").strip() if c is not None and c.text else ""


def _parse_xml(xml: str | bytes):
    if isinstance(xml, str):
        # une déclaration d'encodage dans une chaîne Unicode fait échouer le parseur
        xml = xml.encode("utf-8") if not xml.lstrip().startswith("<?xml") else re.sub(
            r"^\s*<\?xml[^>]*\?>", "", xml, count=1).encode("utf-8")
    try:
        return ET.fromstring(xml)
    except ET.ParseError as exc:
        raise ValueError(_("XML illisible : %(err)s", err=exc)) from exc
    except Exception as exc:  # defusedxml : entités interdites, etc.
        raise ValueError(_("flux refusé : %(err)s", err=exc.__class__.__name__)) from exc


# --- YouTube ------------------------------------------------------------------------------------
def youtube_feed_url(channel_id: str) -> str:
    return f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"


def parse_youtube_feed(xml: str | bytes) -> list[dict[str, Any]]:
    """Flux Atom d'une chaîne YouTube → éléments (du plus récent au plus ancien, comme le flux)."""
    root = _parse_xml(xml)
    items = []
    for entry in root.findall("atom:entry", NS):
        vid = (entry.findtext("yt:videoId", default="", namespaces=NS) or "").strip()
        if not vid:
            raw_id = (entry.findtext("atom:id", default="", namespaces=NS) or "").strip()
            vid = raw_id.rsplit(":", 1)[-1] if raw_id else ""
        if not vid:
            continue
        url = ""
        for link in entry.findall("atom:link", NS):
            if link.get("rel", "alternate") == "alternate" and link.get("href"):
                url = link.get("href")
                break
        url = url or f"https://www.youtube.com/watch?v={vid}"
        thumb = ""
        t = entry.find("media:group/media:thumbnail", NS)
        if t is not None:
            thumb = t.get("url") or ""
        desc = entry.findtext("media:group/media:description", default="", namespaces=NS)
        items.append({
            "id": vid,
            "title": (entry.findtext("atom:title", default="", namespaces=NS) or "").strip() or _("(sans titre)"),
            "url": url,
            "published": parse_date(entry.findtext("atom:published", default="", namespaces=NS)),
            "thumbnail": thumb or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
            "author": (entry.findtext("atom:author/atom:name", default="", namespaces=NS) or "").strip(),
            "summary": strip_html(desc, 200),
            "is_short": "/shorts/" in url,
            "game": "",
        })
    return items


def resolve_youtube_handle(page_html: str) -> str | None:
    """Page HTML d'une chaîne (youtube.com/@handle) → identifiant UC… de la chaîne, ou None.

    Ordre de confiance : "externalId" (métadonnées de la chaîne), lien canonique, balise meta, puis le
    premier "channelId" (moins fiable : la page cite aussi d'autres chaînes)."""
    patterns = (
        rf'"externalId"\s*:\s*"({_CHANNEL_ID})"',
        rf'<link rel="canonical" href="https?://www\.youtube\.com/channel/({_CHANNEL_ID})"',
        rf'<meta itemprop="(?:channelId|identifier)" content="({_CHANNEL_ID})"',
        rf'"browseId"\s*:\s*"({_CHANNEL_ID})"',
        rf'"channelId"\s*:\s*"({_CHANNEL_ID})"',
    )
    for p in patterns:
        m = re.search(p, page_html or "")
        if m:
            return m.group(1)
    return None


def shorts_url(video_id: str) -> str:
    return f"https://www.youtube.com/shorts/{video_id}"


# --- RSS / Atom génériques ----------------------------------------------------------------------
def _thumbnail(el) -> str:
    for c in el.iter():
        name = _local(c.tag)
        if name == "thumbnail" and c.get("url"):
            return c.get("url")
        if name in ("content", "enclosure") and c.get("url") and (
            (c.get("type") or "").startswith("image") or c.get("medium") == "image"
            or re.search(r"\.(?:jpe?g|png|gif|webp)(?:\?|$)", c.get("url"), re.I)
        ):
            return c.get("url")
    return ""


def parse_rss(xml: str | bytes) -> list[dict[str, Any]]:
    """Flux RSS 2.0, RSS 1.0 (RDF) ou Atom → éléments dans l'ordre du flux.

    Identifiant : guid / id, sinon le lien, sinon le titre."""
    root = _parse_xml(xml)
    kind = _local(root.tag)
    items: list[dict[str, Any]] = []
    if kind == "feed":  # Atom
        for entry in _children(root, "entry"):
            link = ""
            for l in _children(entry, "link"):
                if l.get("rel", "alternate") == "alternate" and l.get("href"):
                    link = l.get("href")
                    break
            if not link:
                l = _child(entry, "link")
                link = (l.get("href") if l is not None else "") or ""
            author = _child(entry, "author")
            ident = _text(entry, "id") or link or _text(entry, "title")
            if not ident:
                continue
            items.append({
                "id": ident, "title": strip_html(_text(entry, "title"), 256) or _("(sans titre)"), "url": link,
                "published": parse_date(_text(entry, "published") or _text(entry, "updated")),
                "thumbnail": _thumbnail(entry), "author": _text(author, "name") if author is not None else "",
                "summary": strip_html(_text(entry, "summary") or _text(entry, "content")),
                "is_short": False, "game": "",
            })
        return items
    if kind == "rss":
        channel = _child(root, "channel")
        entries = _children(channel, "item") if channel is not None else []
    elif kind == "RDF":
        entries = [c for c in root.iter() if _local(c.tag) == "item"]
    else:
        raise ValueError(_("ce document n'est ni un flux RSS ni un flux Atom"))
    for it in entries:
        link = _text(it, "link")
        ident = _text(it, "guid") or link or _text(it, "title")
        if not ident:
            continue
        items.append({
            "id": ident, "title": strip_html(_text(it, "title"), 256) or _("(sans titre)"), "url": link,
            "published": parse_date(_text(it, "pubDate") or _text(it, "date") or _text(it, "published")),
            "thumbnail": _thumbnail(it), "author": _text(it, "creator") or _text(it, "author"),
            "summary": strip_html(_text(it, "description") or _text(it, "encoded")),
            "is_short": False, "game": "",
        })
    return items


# --- Twitch -------------------------------------------------------------------------------------
def parse_twitch_streams(payload: Mapping[str, Any] | None) -> dict[str, dict[str, Any]]:
    """Réponse Helix /streams → {login en minuscules: élément du live en cours}."""
    out: dict[str, dict[str, Any]] = {}
    for s in (payload or {}).get("data") or []:
        if s.get("type", "live") != "live" or not s.get("id"):
            continue
        login = (s.get("user_login") or "").lower()
        thumb = (s.get("thumbnail_url") or "").replace("{width}", "1280").replace("{height}", "720")
        if thumb:
            thumb += f"?t={s['id']}"  # évite le cache de Discord d'un live à l'autre
        out[login] = {
            "id": str(s["id"]), "title": (s.get("title") or "").strip() or _("(sans titre)"),
            "url": f"https://www.twitch.tv/{login}", "published": parse_date(s.get("started_at")),
            "thumbnail": thumb, "author": s.get("user_name") or login, "summary": "",
            "is_short": False, "game": s.get("game_name") or "",
        }
    return out


# --- sélection ----------------------------------------------------------------------------------
def select_new_items(
    items: Iterable[Mapping[str, Any]], seen_ids: Iterable[str], now: datetime,
    max_age: timedelta | None = None, limit: int | None = MAX_PER_PASS,
) -> list[dict[str, Any]]:
    """Éléments à publier : jamais vus, pas plus vieux que ``max_age`` (si la date est connue).

    Renvoie au plus ``limit`` éléments (les plus récents), dans l'ordre chronologique (le plus ancien
    d'abord). Le premier ajout d'un flux est géré par l'appelant (tout est marqué vu, rien n'est publié)."""
    seen = set(seen_ids)
    fresh: list[dict[str, Any]] = []
    done: set[str] = set()
    for pos, it in enumerate(items):
        iid = it.get("id")
        if not iid or iid in seen or iid in done:
            continue
        done.add(iid)
        pub = it.get("published")
        if max_age is not None and pub is not None and now - pub > max_age:
            continue
        fresh.append({**it, "_pos": pos})
    # tri : date croissante si connue, sinon ordre du flux inversé (les flux listent le plus récent d'abord)
    fresh.sort(key=lambda it: (it["published"] or datetime.min.replace(tzinfo=UTC), -it["_pos"]))
    if limit is not None and len(fresh) > limit:
        fresh = fresh[-limit:]
    for it in fresh:
        it.pop("_pos", None)
    return fresh


def latest_item(items: list[Mapping[str, Any]]) -> dict[str, Any] | None:
    """Élément le plus récent (date connue, sinon le premier du flux)."""
    if not items:
        return None
    dated = [it for it in items if it.get("published")]
    if dated:
        return dict(max(dated, key=lambda it: it["published"]))
    return dict(items[0])


# --- rendu --------------------------------------------------------------------------------------
def mention_text(mention: str | None) -> str:
    m = (mention or "").strip()
    if m in ("everyone", "here"):
        return f"@{m}"
    if m.isdigit():
        return f"<@&{m}>"
    return ""


def allowed_mentions_for(mention: str | None) -> discord.AllowedMentions:
    m = (mention or "").strip()
    return discord.AllowedMentions(
        everyone=m in ("everyone", "here"),
        users=False,
        roles=[discord.Object(id=int(m))] if m.isdigit() else False,
        replied_user=False,
    )


def render_template(template: str, values: Mapping[str, str]) -> str:
    """Remplace les variables connues ; les autres accolades sont laissées telles quelles."""
    out = template
    for key in ("name", "title", "url", "game", "mention"):
        out = out.replace("{" + key + "}", values.get(key, ""))
    return out


def render_alert(feed: Mapping[str, Any], item: Mapping[str, Any]) -> tuple[str | None, discord.Embed | None, discord.AllowedMentions]:
    """(contenu, embed ou None, mentions autorisées) pour un nouvel élément d'un abonnement."""
    ftype = feed.get("type") or "rss"
    mention = mention_text(feed.get("mention"))
    template = (feed.get("template") or "").strip() or str(DEFAULT_TEMPLATES.get(ftype, DEFAULT_TEMPLATES["rss"]))
    values = {
        "name": feed.get("name") or feed.get("source") or "",
        "title": item.get("title") or "",
        "url": item.get("url") or "",
        "game": item.get("game") or "",
        "mention": mention,
    }
    content = render_template(template, values)
    if mention and "{mention}" not in template:
        content = f"{mention} {content}"
    content = re.sub(r"\(\s*\)", "", content)  # « () » si {game} est vide
    content = "\n".join(line.strip() for line in content.splitlines()).strip()[:2000] or None

    embed = None
    if feed.get("embed_enabled"):
        embed = discord.Embed(
            title=(item.get("title") or "")[:256] or None,
            url=item.get("url") or None,
            color=COLORS.get(ftype, COLORS["rss"]),
            timestamp=item.get("published") or None,
        )
        embed.set_author(name=(f"{ICONS.get(ftype, '')} {values['name']}").strip()[:256])
        if ftype == "twitch":
            if item.get("game"):
                embed.add_field(name=_("Jeu"), value=item["game"][:1024])
        elif item.get("summary"):
            embed.description = item["summary"][:500]
        if item.get("thumbnail"):
            if ftype == "rss":
                embed.set_thumbnail(url=item["thumbnail"])
            else:
                embed.set_image(url=item["thumbnail"])
        embed.set_footer(text=TYPES.get(ftype, ""))
    return content, embed, allowed_mentions_for(feed.get("mention"))


def render_live_ended(feed: Mapping[str, Any], title: str | None) -> tuple[str, discord.Embed | None]:
    """Contenu de remplacement du message d'annonce quand le live Twitch est terminé."""
    name = feed.get("name") or feed.get("source") or ""
    url = f"https://www.twitch.tv/{feed.get('source', '')}"
    content = _("📴 Le live est terminé — **%(name)s**", name=name) + (f" : {title}" if title else "") + f"\n<{url}>"
    embed = None
    if feed.get("embed_enabled"):
        embed = discord.Embed(title=_("Le live est terminé"), url=url, description=title or None, color=0x747F8D)
        embed.set_author(name=f"{ICONS['twitch']} {name}"[:256])
        embed.set_footer(text="Twitch")
    return content, embed


# --- validation ---------------------------------------------------------------------------------
def normalize_source(ftype: str, raw: str | None) -> tuple[str, str, str | None]:
    """Saisie de l'utilisateur → (valeur, nature, erreur).

    Nature : "id" (YouTube UC…), "handle" (YouTube @nom, à résoudre), "page" (YouTube /c/ ou /user/,
    à résoudre), "login" (Twitch), "url" (RSS)."""
    v = (raw or "").strip()
    if not v:
        return "", "", _("La source est obligatoire.")
    if ftype == "youtube":
        if _CHANNEL_ID_RE.match(v):
            return v, "id", None
        m = re.search(rf"(?:/channel/|channel_id=)({_CHANNEL_ID})", v)
        if m:
            return m.group(1), "id", None
        if _HANDLE_RE.match(v):
            return v, "handle", None
        m = re.match(r"^(?:https?://)?(?:www\.|m\.)?youtube\.com/(@[^/?#]+)", v)
        if m:
            return m.group(1), "handle", None
        m = re.match(r"^(?:https?://)?(?:www\.|m\.)?youtube\.com/((?:c|user)/[^/?#]+)", v)
        if m:
            return f"https://www.youtube.com/{m.group(1)}", "page", None
        return "", "", _("Source YouTube invalide : indiquez un identifiant de chaîne (UC…), un @nom ou l'URL de la chaîne.")
    if ftype == "twitch":
        m = re.match(r"^(?:https?://)?(?:www\.|m\.)?twitch\.tv/([^/?#]+)", v, re.I)
        login = (m.group(1) if m else v).lower()
        if not _TWITCH_LOGIN_RE.match(login):
            return "", "", _("Nom de chaîne Twitch invalide (lettres, chiffres et _ uniquement).")
        return login, "login", None
    if ftype == "rss":
        p = urlparse(v)
        if p.scheme not in ("http", "https") or not p.netloc:
            return "", "", _("L'URL du flux doit commencer par http:// ou https://.")
        return v, "url", None
    return "", "", _("Type d'abonnement inconnu.")


def handle_url(handle: str) -> str:
    return f"https://www.youtube.com/{handle}"


def _s(form: Mapping[str, Any], key: str) -> str:
    v = form.get(key)
    return "" if v is None else str(v).strip()


def _b(form: Mapping[str, Any], key: str) -> int:
    return int(_s(form, key) in ("on", "true", "1", "yes"))


def validate_feed(form: Mapping[str, Any]) -> tuple[dict[str, Any], list[str], str]:
    """Formulaire web → (données normalisées, erreurs, nature de la source).

    La résolution d'un @nom YouTube (réseau) est faite ensuite par l'appelant."""
    errors: list[str] = []
    ftype = _s(form, "type")
    if ftype not in TYPES:
        errors.append(_("Type d'abonnement inconnu."))
        ftype = "rss"
    source, kind, err = normalize_source(ftype, _s(form, "source"))
    if err:
        errors.append(err)
        source = _s(form, "source")
    name = _s(form, "name")[:100]
    channel_id = _s(form, "channel_id")
    if not channel_id:
        errors.append(_("Choisissez le salon où publier les alertes."))
    elif not _SNOWFLAKE_RE.match(channel_id):
        errors.append(_("L'identifiant du salon est invalide."))
    mention_kind = _s(form, "mention_kind")
    mention = ""
    if mention_kind in ("everyone", "here"):
        mention = mention_kind
    elif mention_kind == "role":
        mention = _s(form, "mention_role")
        if not _SNOWFLAKE_RE.match(mention):
            errors.append(_("Choisissez le rôle à mentionner."))
    template = _s(form, "template").replace("\r\n", "\n")
    if len(template) > MAX_TEMPLATE:
        errors.append(_("Le modèle de message dépasse %(max)s caractères.", max=MAX_TEMPLATE))
    data = {
        "type": ftype, "source": source, "name": name or source, "channel_id": channel_id, "mention": mention,
        "template": template, "embed_enabled": _b(form, "embed_enabled"),
        "ignore_shorts": _b(form, "ignore_shorts") if ftype == "youtube" else 0,
        "edit_on_end": _b(form, "edit_on_end") if ftype == "twitch" else 0,
        "enabled": _b(form, "enabled"),
    }
    return data, errors, kind


def validate_interval(value: Any) -> tuple[int | None, str | None]:
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        return None, _("L'intervalle doit être un nombre entier de minutes.")
    if n < MIN_INTERVAL or n > MAX_INTERVAL:
        return None, _("L'intervalle doit être compris entre %(min)s et %(max)s minutes.", min=MIN_INTERVAL, max=MAX_INTERVAL)
    return n, None
