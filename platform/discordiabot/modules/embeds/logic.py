"""Logique pure du constructeur d'embeds : validation, normalisation, conversion vers discord.py.

Format des données (compatible webhooks Discord / Discohook) ::

    {
      "content": "texte",
      "embeds": [{"author": {"name", "url", "icon_url"}, "title", "url", "description", "color": 5793266,
                  "fields": [{"name", "value", "inline"}], "image": {"url"}, "thumbnail": {"url"},
                  "footer": {"text", "icon_url"}, "timestamp": "now" | "2026-11-30T12:00:00+00:00"}],
      "components": [{"type": 1, "components": [{"type": 2, "style": 5, "label", "url"}]}]
    }

``timestamp: "now"`` est une extension : l'heure est fixée au moment de l'envoi. Aucune dépendance à la base
ni au bot connecté.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

import discord

from discordiabot.i18n import _

UTC = timezone.utc

# Limites Discord
MAX_CONTENT = 2000
MAX_EMBEDS = 10
MAX_TITLE = 256
MAX_DESCRIPTION = 4096
MAX_FIELDS = 25
MAX_FIELD_NAME = 256
MAX_FIELD_VALUE = 1024
MAX_FOOTER = 2048
MAX_AUTHOR = 256
MAX_TOTAL = 6000
MAX_BUTTONS = 5
MAX_BUTTON_LABEL = 80
MAX_NAME = 100  # nom interne d'un modèle

DEFAULT_COLOR = 0x5865F2

_URL_RE = re.compile(r"^https?://[^\s<>\"]+$", re.I)
_HTTPS_RE = re.compile(r"^https://[^\s<>\"]+$", re.I)
_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")
_LINK_RE = re.compile(
    r"^https?://(?:(?:www|ptb|canary)\.)?discord(?:app)?\.com/channels/(\d{15,22})/(\d{15,22})/(\d{15,22})/?(?:[?#].*)?$"
)


class PayloadError(ValueError):
    """Erreur de lecture d'un JSON importé (message en français)."""


# --- petits utilitaires -------------------------------------------------------------------------
def _str(v: Any) -> str:
    if v is None:
        return ""
    return v if isinstance(v, str) else str(v)


def _has(v: Any) -> bool:
    return bool(_str(v).strip())


def is_url(v: Any) -> bool:
    return bool(_URL_RE.match(_str(v).strip()))


def parse_color(v: Any) -> int | None:
    """Couleur Discord : entier 0..0xFFFFFF ou chaîne « #5865f2 » / « 5865f2 ». None si vide ; ValueError si invalide."""
    if v is None or v == "":
        return None
    if isinstance(v, bool):
        raise ValueError(v)
    if isinstance(v, int):
        if 0 <= v <= 0xFFFFFF:
            return v
        raise ValueError(v)
    s = _str(v).strip()
    if not s:
        return None
    m = _HEX_RE.match(s)
    if m:
        return int(m.group(1), 16)
    if s.isdigit() and int(s) <= 0xFFFFFF:
        return int(s)
    raise ValueError(v)


def color_hex(v: int | None) -> str:
    return f"#{v:06x}" if isinstance(v, int) else ""


def parse_timestamp(v: Any) -> datetime | None:
    """ISO 8601 → datetime UTC aware. ValueError si invalide."""
    s = _str(v).strip().replace("Z", "+00:00")
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _sub(embed: dict, key: str) -> dict:
    v = embed.get(key)
    return v if isinstance(v, dict) else {}


# --- longueur totale ------------------------------------------------------------------------------
def embed_length(embed: dict) -> int:
    """Caractères comptés par Discord pour un embed (titre, description, champs, pied, auteur)."""
    if not isinstance(embed, dict):
        return 0
    n = len(_str(embed.get("title"))) + len(_str(embed.get("description")))
    n += len(_str(_sub(embed, "author").get("name"))) + len(_str(_sub(embed, "footer").get("text")))
    fields = embed.get("fields") if isinstance(embed.get("fields"), list) else []
    for f in fields:
        if isinstance(f, dict):
            n += len(_str(f.get("name"))) + len(_str(f.get("value")))
    return n


def total_length(payload: dict) -> int:
    """Total des caractères des embeds d'un message (limite Discord : 6000, le texte du message est à part)."""
    embeds = payload.get("embeds") if isinstance(payload, dict) else None
    return sum(embed_length(e) for e in embeds) if isinstance(embeds, list) else 0


def buttons_of(payload: dict) -> list[dict]:
    """Boutons-liens d'un message (aplatis depuis les rangées « components »)."""
    out: list[dict] = []
    comps = payload.get("components") if isinstance(payload, dict) else None
    if not isinstance(comps, list):
        return out
    for row in comps:
        if not isinstance(row, dict):
            continue
        children = row.get("components") if row.get("type") == 1 else [row]
        for b in children if isinstance(children, list) else []:
            if isinstance(b, dict):
                out.append(b)
    return out


# --- validation -----------------------------------------------------------------------------------
def _embed_is_empty(e: dict) -> bool:
    return not (
        _has(e.get("title")) or _has(e.get("description")) or e.get("fields")
        or _has(_sub(e, "author").get("name")) or _has(_sub(e, "footer").get("text"))
        or _has(_sub(e, "image").get("url")) or _has(_sub(e, "thumbnail").get("url"))
    )


def _check_len(errors: list[str], prefix: str, label: str, value: Any, limit: int) -> None:
    n = len(_str(value))
    if n > limit:
        errors.append(_("%(prefix)s%(label)s ne doit pas dépasser %(limit)s caractères (%(n)s actuellement).",
                       prefix=prefix, label=label, limit=limit, n=n))


def _check_url(errors: list[str], prefix: str, label: str, value: Any) -> None:
    if _has(value) and not is_url(value):
        errors.append(_("%(prefix)s%(label)s doit être une adresse commençant par http:// ou https://.", prefix=prefix, label=label))


def validate_payload(payload: Any) -> list[str]:
    """Liste des erreurs (en français) ; vide si le message peut être envoyé tel quel."""
    if not isinstance(payload, dict):
        return [_("Le message doit être un objet JSON du type {\"content\": …, \"embeds\": […]}.")]
    errors: list[str] = []
    content = payload.get("content")
    if content is not None and not isinstance(content, str):
        errors.append(_("Le texte du message (content) doit être une chaîne de caractères."))
    _check_len(errors, "", _("Le texte du message"), content, MAX_CONTENT)

    embeds = payload.get("embeds", [])
    if embeds is None:
        embeds = []
    if not isinstance(embeds, list):
        errors.append(_("« embeds » doit être une liste."))
        embeds = []
    if len(embeds) > MAX_EMBEDS:
        errors.append(_("Un message ne peut pas contenir plus de %(max)s embeds (%(n)s actuellement).", max=MAX_EMBEDS, n=len(embeds)))

    for i, e in enumerate(embeds, 1):
        p = _("Embed %(i)s :", i=i) + " "
        if not isinstance(e, dict):
            errors.append(p + _("doit être un objet JSON."))
            continue
        if _embed_is_empty(e):
            errors.append(p + _("il est vide (ajoutez au moins un titre, une description, un champ, une image…)."))
        for key in ("author", "footer", "image", "thumbnail"):
            if e.get(key) is not None and not isinstance(e.get(key), dict):
                errors.append(p + _("« %(key)s » doit être un objet JSON.", key=key))
        author = _sub(e, "author")
        _check_len(errors, p, _("le nom de l'auteur"), author.get("name"), MAX_AUTHOR)
        if (_has(author.get("url")) or _has(author.get("icon_url"))) and not _has(author.get("name")):
            errors.append(p + _("l'auteur doit avoir un nom si un lien ou une icône est indiqué."))
        _check_url(errors, p, _("le lien de l'auteur"), author.get("url"))
        _check_url(errors, p, _("l'icône de l'auteur"), author.get("icon_url"))
        _check_len(errors, p, _("le titre"), e.get("title"), MAX_TITLE)
        _check_url(errors, p, _("le lien du titre"), e.get("url"))
        _check_len(errors, p, _("la description"), e.get("description"), MAX_DESCRIPTION)
        try:
            parse_color(e.get("color"))
        except ValueError:
            errors.append(p + _("la couleur doit être au format #RRGGBB (ex. #5865f2) ou un entier entre 0 et 16777215."))
        fields = e.get("fields", [])
        if fields is None:
            fields = []
        if not isinstance(fields, list):
            errors.append(p + _("« fields » doit être une liste."))
            fields = []
        if len(fields) > MAX_FIELDS:
            errors.append(p + _("pas plus de %(max)s champs (%(n)s actuellement).", max=MAX_FIELDS, n=len(fields)))
        for j, f in enumerate(fields, 1):
            fp = _("Embed %(i)s, champ %(j)s :", i=i, j=j) + " "
            if not isinstance(f, dict):
                errors.append(fp + _("doit être un objet JSON."))
                continue
            if not _has(f.get("name")):
                errors.append(fp + _("le nom est obligatoire."))
            if not _has(f.get("value")):
                errors.append(fp + _("la valeur est obligatoire."))
            _check_len(errors, fp, _("le nom"), f.get("name"), MAX_FIELD_NAME)
            _check_len(errors, fp, _("la valeur"), f.get("value"), MAX_FIELD_VALUE)
        _check_url(errors, p, _("l'image"), _sub(e, "image").get("url"))
        _check_url(errors, p, _("la vignette"), _sub(e, "thumbnail").get("url"))
        footer = _sub(e, "footer")
        _check_len(errors, p, _("le pied de page"), footer.get("text"), MAX_FOOTER)
        if _has(footer.get("icon_url")) and not _has(footer.get("text")):
            errors.append(p + _("l'icône du pied de page nécessite un texte de pied de page."))
        _check_url(errors, p, _("l'icône du pied de page"), footer.get("icon_url"))
        ts = e.get("timestamp")
        if _has(ts) and _str(ts).strip() != "now":
            try:
                parse_timestamp(ts)
            except (ValueError, TypeError):
                errors.append(p + _("l'horodatage doit être « now » ou une date ISO 8601."))

    total = total_length(payload)
    if total > MAX_TOTAL:
        errors.append(_("Les embeds dépassent la limite de %(max)s caractères au total (%(n)s actuellement).", max=MAX_TOTAL, n=total))

    comps = payload.get("components")
    if comps is not None and not isinstance(comps, list):
        errors.append(_("« components » doit être une liste."))
    buttons = buttons_of(payload)
    if len(buttons) > MAX_BUTTONS:
        errors.append(_("Pas plus de %(max)s boutons-liens (%(n)s actuellement).", max=MAX_BUTTONS, n=len(buttons)))
    for k, b in enumerate(buttons, 1):
        bp = _("Bouton %(k)s :", k=k) + " "
        if b.get("type", 2) != 2 or b.get("style", 5) != 5:
            errors.append(bp + _("seuls les boutons-liens (style 5, avec une URL) sont pris en charge."))
            continue
        if not _has(b.get("label")):
            errors.append(bp + _("le libellé est obligatoire."))
        _check_len(errors, bp, _("le libellé"), b.get("label"), MAX_BUTTON_LABEL)
        if not _HTTPS_RE.match(_str(b.get("url")).strip()):
            errors.append(bp + _("l'URL doit commencer par https://."))

    if not _has(content) and not embeds:
        errors.append(_("Le message est vide : saisissez un texte ou ajoutez un embed."))
    return errors


# --- normalisation ------------------------------------------------------------------------------
def _clean_obj(d: dict, keys: tuple[str, ...]) -> dict:
    return {k: _str(d.get(k)).strip() for k in keys if _has(d.get(k))}


def normalize_embed(e: dict) -> dict:
    """Embed nettoyé : clés connues seulement, vides retirés, couleur en entier (suppose un embed valide)."""
    out: dict[str, Any] = {}
    author = _clean_obj(_sub(e, "author"), ("name", "url", "icon_url"))
    if author:
        out["author"] = author
    if _has(e.get("title")):
        out["title"] = _str(e["title"]).strip()
    if _has(e.get("url")):
        out["url"] = _str(e["url"]).strip()
    if _has(e.get("description")):
        out["description"] = _str(e["description"]).replace("\r\n", "\n").rstrip()
    try:
        color = parse_color(e.get("color"))
    except ValueError:
        color = None
    if color is not None:
        out["color"] = color
    fields = []
    for f in e.get("fields") or []:
        if isinstance(f, dict) and (_has(f.get("name")) or _has(f.get("value"))):
            fields.append({
                "name": _str(f.get("name")).strip(),
                "value": _str(f.get("value")).replace("\r\n", "\n").rstrip(),
                "inline": bool(f.get("inline")),
            })
    if fields:
        out["fields"] = fields
    for key in ("image", "thumbnail"):
        url = _str(_sub(e, key).get("url")).strip()
        if url:
            out[key] = {"url": url}
    footer = _clean_obj(_sub(e, "footer"), ("text", "icon_url"))
    if footer:
        out["footer"] = footer
    if _has(e.get("timestamp")):
        out["timestamp"] = _str(e["timestamp"]).strip()
    return out


def normalize_payload(payload: dict) -> dict:
    """Message nettoyé au format Discord (à appeler sur un message valide)."""
    out: dict[str, Any] = {}
    content = _str(payload.get("content")).replace("\r\n", "\n").rstrip()
    if content.strip():
        out["content"] = content
    out["embeds"] = [normalize_embed(e) for e in payload.get("embeds") or [] if isinstance(e, dict)]
    buttons = [
        {"type": 2, "style": 5, "label": _str(b.get("label")).strip(), "url": _str(b.get("url")).strip()}
        for b in buttons_of(payload)
    ]
    if buttons:
        out["components"] = [{"type": 1, "components": buttons}]
    return out


def parse_json_text(text: str) -> tuple[dict | None, list[str]]:
    """Import : texte JSON → (message normalisé, erreurs).

    Accepte {content, embeds}, un embed seul, une liste d'embeds ou le format Discohook {"messages":[{"data":…}]}.
    """
    text = (text or "").strip()
    if not text:
        return None, [_("Collez un JSON à importer.")]
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return None, [_("JSON invalide (ligne %(line)s, colonne %(col)s) : %(msg)s.", line=exc.lineno, col=exc.colno, msg=exc.msg)]
    if isinstance(data, dict) and isinstance(data.get("messages"), list):  # Discohook
        if not data["messages"]:
            return None, [_("Le JSON Discohook ne contient aucun message.")]
        first = data["messages"][0]
        data = first.get("data", first) if isinstance(first, dict) else first
    if isinstance(data, list):
        data = {"embeds": data}
    elif isinstance(data, dict) and "content" not in data and "embeds" not in data and (
        {"title", "description", "fields", "author", "footer", "image"} & set(data)
    ):
        data = {"embeds": [data]}
    errors = validate_payload(data)
    if errors:
        return None, errors
    return normalize_payload(data), []


def export_json(payload: dict) -> str:
    """Export lisible (indenté) du message normalisé."""
    return json.dumps(normalize_payload(payload), ensure_ascii=False, indent=2)


# --- conversion vers discord.py ---------------------------------------------------------------
def build_embed(e: dict, now: datetime | None = None) -> discord.Embed:
    e = normalize_embed(e)
    ts = e.get("timestamp")
    timestamp = None
    if ts == "now":
        timestamp = now or datetime.now(UTC)
    elif ts:
        timestamp = parse_timestamp(ts)
    embed = discord.Embed(
        title=e.get("title"), url=e.get("url"), description=e.get("description"),
        color=e.get("color"), timestamp=timestamp,
    )
    if "author" in e:
        a = e["author"]
        embed.set_author(name=a.get("name", ""), url=a.get("url"), icon_url=a.get("icon_url"))
    for f in e.get("fields", []):
        embed.add_field(name=f["name"], value=f["value"], inline=f["inline"])
    if "image" in e:
        embed.set_image(url=e["image"]["url"])
    if "thumbnail" in e:
        embed.set_thumbnail(url=e["thumbnail"]["url"])
    if "footer" in e:
        embed.set_footer(text=e["footer"].get("text"), icon_url=e["footer"].get("icon_url"))
    return embed


def build_view(payload: dict) -> discord.ui.View | None:
    buttons = buttons_of(payload)
    if not buttons:
        return None
    view = discord.ui.View(timeout=None)
    for b in buttons:
        view.add_item(discord.ui.Button(style=discord.ButtonStyle.link, label=_str(b.get("label")).strip(),
                                        url=_str(b.get("url")).strip()))
    return view


def payload_to_discord(payload: dict, now: datetime | None = None) -> tuple[str | None, list[discord.Embed], discord.ui.View | None]:
    """(contenu ou None, embeds discord.py, vue de boutons-liens ou None). Suppose un message valide."""
    p = normalize_payload(payload)
    return p.get("content"), [build_embed(e, now) for e in p["embeds"]], build_view(p)


def allowed_mentions(everyone: bool = False, roles: bool = False, users: bool = False) -> discord.AllowedMentions:
    """Mentions désactivées par défaut ; options pour autoriser @everyone/@here, les rôles, les membres."""
    if not (everyone or roles or users):
        return discord.AllowedMentions.none()
    return discord.AllowedMentions(everyone=everyone, roles=roles, users=users, replied_user=False)


def message_to_payload(message: Any) -> dict:
    """Message Discord existant → message au format de l'éditeur (contenu, embeds, boutons-liens)."""
    raw: dict[str, Any] = {"content": message.content or "", "embeds": []}
    for e in message.embeds:
        d = e.to_dict()
        if d.get("type", "rich") == "rich":
            raw["embeds"].append(d)
    buttons = []
    for row in getattr(message, "components", []) or []:
        for child in getattr(row, "children", []) or []:
            url = getattr(child, "url", None)
            if url:
                buttons.append({"type": 2, "style": 5, "label": child.label or "", "url": url})
    if buttons:
        raw["components"] = [{"type": 1, "components": buttons}]
    return normalize_payload(raw)


# --- liens de message ---------------------------------------------------------------------------
def parse_message_link(url: str | None) -> tuple[int, int, int] | None:
    """https://discord.com/channels/<serveur>/<salon>/<message> → (serveur, salon, message), sinon None."""
    m = _LINK_RE.match(_str(url).strip())
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def message_link(guild_id: int | str, channel_id: int | str, message_id: int | str) -> str:
    return f"https://discord.com/channels/{guild_id}/{channel_id}/{message_id}"


def validate_name(name: str) -> list[str]:
    name = (name or "").strip()
    if not name:
        return [_("Le nom du modèle est obligatoire.")]
    if len(name) > MAX_NAME:
        return [_("Le nom du modèle ne doit pas dépasser %(max)s caractères.", max=MAX_NAME)]
    return []


def summary(payload: dict) -> str:
    """Résumé court pour la liste des modèles."""
    p = payload if isinstance(payload, dict) else {}
    for e in p.get("embeds") or []:
        if isinstance(e, dict):
            for k in ("title", "description"):
                if _has(e.get(k)):
                    return _str(e[k]).strip().splitlines()[0][:80]
    return _str(p.get("content")).strip().splitlines()[0][:80] if _has(p.get("content")) else ""
