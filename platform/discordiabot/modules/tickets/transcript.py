"""Transcription HTML autonome d'un ticket (thème sombre façon Discord).

Tout texte venant de Discord est échappé (html.escape) ; seules les URL http(s) sont reprises dans des
attributs ; une politique CSP intégrée interdit tout script et toute ressource autre que les images https."""
from __future__ import annotations

import html
import re
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from discordiabot.i18n import _, current_locale, ngettext

CSP = ("default-src 'none'; img-src https: data:; style-src 'unsafe-inline'; base-uri 'none'; "
       "form-action 'none'")
GROUP_SECONDS = 7 * 60

_URL_RE = re.compile(r"https?://[^\s<>\"']+")

STYLE = """
*{box-sizing:border-box}
body{margin:0;background:#313338;color:#dbdee1;font:15px/1.4 "gg sans","Segoe UI",system-ui,sans-serif}
header{background:#2b2d31;padding:18px 24px;border-bottom:1px solid #1e1f22}
header h1{margin:0 0 6px;font-size:20px;color:#f2f3f5}
header dl{display:grid;grid-template-columns:max-content 1fr;gap:2px 14px;margin:0;font-size:13px}
header dt{color:#949ba4} header dd{margin:0}
main{padding:12px 0 32px}
.msg{display:flex;gap:14px;padding:2px 24px}
.msg:hover{background:#2e3035}
.msg.first{margin-top:14px}
.av{width:40px;height:40px;border-radius:50%;flex:none;background:#5865f2}
.gutter{width:40px;flex:none;font-size:10px;color:#949ba4;text-align:right;padding-top:4px;visibility:hidden}
.msg:hover .gutter{visibility:visible}
.body{min-width:0;flex:1}
.head{display:flex;gap:8px;align-items:baseline}
.name{font-weight:600;color:#f2f3f5}
.tag{background:#5865f2;color:#fff;border-radius:3px;font-size:10px;padding:1px 4px;font-weight:600}
.time{font-size:12px;color:#949ba4}
.content{white-space:pre-wrap;word-wrap:break-word}
.edited{font-size:10px;color:#949ba4}
.att{margin:4px 0;padding:8px 10px;background:#2b2d31;border:1px solid #1e1f22;border-radius:6px;display:inline-block}
.embed{margin:4px 0;max-width:520px;background:#2b2d31;border-left:4px solid #1e1f22;border-radius:4px;padding:8px 12px}
.embed .et{font-weight:600;color:#f2f3f5}
.embed .ed{white-space:pre-wrap;font-size:14px}
.embed .ef{font-size:13px;margin-top:4px}
.embed .ef b{color:#f2f3f5}
a{color:#00a8fc}
footer{color:#949ba4;font-size:12px;padding:0 24px 24px}
.empty{padding:24px;color:#949ba4}
"""


def _esc(value: Any) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def safe_url(value: Any) -> str:
    """URL utilisable dans un attribut : uniquement http(s), sans caractères de rupture ; sinon ''."""
    text = str(value or "").strip()
    if not re.fullmatch(r"https?://[^\s<>\"'`\\]+", text, flags=re.IGNORECASE):
        return ""
    return text


def _linkify(text: str) -> str:
    """Échappe le texte et transforme les URL http(s) en liens (échappés eux aussi)."""
    out, pos = [], 0
    for m in _URL_RE.finditer(text):
        out.append(_esc(text[pos:m.start()]))
        url = m.group(0)
        out.append(f'<a href="{_esc(url)}" rel="noopener noreferrer nofollow" target="_blank">{_esc(url)}</a>')
        pos = m.end()
    out.append(_esc(text[pos:]))
    return "".join(out)


def _time(value: Any, tz: ZoneInfo) -> datetime | None:
    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.fromisoformat(str(value or "").replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(tz)


def _color(value: Any) -> str:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return "#1e1f22"
    return f"#{max(0, min(number, 0xFFFFFF)):06x}"


def _size(value: Any) -> str:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return ""
    units = (_("o"), _("Ko"), _("Mo"))
    for unit in units:
        if n < 1024:
            return f"{n} {unit}"
        n //= 1024
    return f"{n} {_('Go')}"


def message_to_dict(message: Any) -> dict[str, Any]:
    """discord.Message (ou objet factice) → dictionnaire attendu par render_transcript_html."""
    author = getattr(message, "author", None)
    avatar = getattr(getattr(author, "display_avatar", None), "url", "") or ""
    created = getattr(message, "created_at", None)
    content = getattr(message, "clean_content", None)
    if not isinstance(content, str):
        content = getattr(message, "content", "") or ""
    embeds = []
    for e in getattr(message, "embeds", None) or []:
        colour = getattr(e, "colour", None) or getattr(e, "color", None)
        embeds.append({
            "title": getattr(e, "title", None) or "",
            "description": getattr(e, "description", None) or "",
            "color": getattr(colour, "value", colour) if colour is not None else None,
            "fields": [{"name": getattr(f, "name", "") or "", "value": getattr(f, "value", "") or ""}
                       for f in (getattr(e, "fields", None) or [])],
        })
    return {
        "id": str(getattr(message, "id", "")),
        "author": str(getattr(author, "display_name", None) or getattr(author, "name", None) or _("Inconnu")),
        "author_tag": str(author) if author is not None else "",
        "author_id": str(getattr(author, "id", "")),
        "bot": bool(getattr(author, "bot", False)),
        "avatar": str(avatar),
        "content": content,
        "created_at": created.isoformat() if isinstance(created, datetime) else str(created or ""),
        "edited": bool(getattr(message, "edited_at", None)),
        "attachments": [
            {"filename": getattr(a, "filename", "") or _("fichier"), "url": getattr(a, "url", "") or "",
             "size": getattr(a, "size", None)}
            for a in (getattr(message, "attachments", None) or [])
        ],
        "embeds": embeds,
    }


def _render_embed(e: dict[str, Any]) -> str:
    parts = [f'<div class="embed" style="border-left-color:{_color(e.get("color"))}">']
    if e.get("title"):
        parts.append(f'<div class="et">{_esc(e["title"])}</div>')
    if e.get("description"):
        desc = str(e["description"])
        if len(desc) > 1500:
            desc = desc[:1500] + "…"
        parts.append(f'<div class="ed">{_linkify(desc)}</div>')
    for f in (e.get("fields") or [])[:25]:
        parts.append(f'<div class="ef"><b>{_esc(f.get("name"))}</b><br>{_linkify(str(f.get("value") or ""))}</div>')
    parts.append("</div>")
    return "".join(parts)


def render_transcript_html(messages: list[dict[str, Any]], *, info: dict[str, Any] | None = None,
                           tz: str = "Europe/Paris") -> str:
    """Page HTML autonome : en-tête (infos du ticket) + messages dans l'ordre chronologique."""
    zone = ZoneInfo(tz)
    info = info or {}
    title = str(info.get("title") or _("Transcription du ticket"))
    rows: list[str] = []
    prev_author, prev_time = None, None
    for m in messages:
        when = _time(m.get("created_at"), zone)
        author_key = (m.get("author_id"), m.get("author"))
        first = (author_key != prev_author or when is None or prev_time is None
                 or (when - prev_time).total_seconds() > GROUP_SECONDS)
        prev_author, prev_time = author_key, when
        stamp = when.strftime("%d/%m/%Y %H:%M") if when else ""
        body = []
        if first:
            tag = '<span class="tag">BOT</span>' if m.get("bot") else ""
            body.append(f'<div class="head"><span class="name" title="{_esc(m.get("author_tag"))}">'
                        f'{_esc(m.get("author"))}</span>{tag}<span class="time">{_esc(stamp)}</span></div>')
        if m.get("content"):
            edited = f' <span class="edited">{_esc(_("(modifié)"))}</span>' if m.get("edited") else ""
            body.append(f'<div class="content">{_linkify(str(m["content"]))}{edited}</div>')
        for a in m.get("attachments") or []:
            url = safe_url(a.get("url"))
            name = _esc(a.get("filename") or _("fichier"))
            size = _size(a.get("size"))
            label = f"📎 {name}" + (f" ({_esc(size)})" if size else "")
            if url:
                body.append(f'<div><a class="att" href="{_esc(url)}" rel="noopener noreferrer nofollow" '
                            f'target="_blank">{label}</a></div>')
            else:
                body.append(f'<div class="att">{label}</div>')
        for e in m.get("embeds") or []:
            body.append(_render_embed(e))
        if first:
            avatar = safe_url(m.get("avatar"))
            left = (f'<img class="av" src="{_esc(avatar)}" alt="" loading="lazy" referrerpolicy="no-referrer">'
                    if avatar else '<div class="av"></div>')
        else:
            left = f'<div class="gutter">{_esc(when.strftime("%H:%M") if when else "")}</div>'
        rows.append(f'<div class="msg{" first" if first else ""}" id="m{_esc(m.get("id"))}">{left}'
                    f'<div class="body">{"".join(body)}</div></div>')

    meta = "".join(f"<dt>{_esc(k)}</dt><dd>{_esc(v)}</dd>"
                   for k, v in (info.get("fields") or {}).items() if v not in (None, ""))
    generated = datetime.now(timezone.utc).astimezone(zone).strftime("%d/%m/%Y %H:%M")
    content = "".join(rows) or f'<p class="empty">{_esc(_("Aucun message."))}</p>'
    footer = ngettext("%(n)s message · transcription générée le %(date)s par DiscordiaBot",
                      "%(n)s messages · transcription générée le %(date)s par DiscordiaBot",
                      len(messages), date=generated)
    return (
        f"<!doctype html>\n<html lang=\"{_esc(current_locale())}\">\n<head>\n<meta charset=\"utf-8\">\n"
        f'<meta http-equiv="Content-Security-Policy" content="{_esc(CSP)}">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        '<meta name="referrer" content="no-referrer">\n'
        f"<title>{_esc(title)}</title>\n<style>{STYLE}</style>\n</head>\n<body>\n"
        f"<header><h1>{_esc(title)}</h1><dl>{meta}</dl></header>\n"
        f"<main>{content}</main>\n"
        f"<footer>{_esc(footer)}</footer>\n"
        "</body>\n</html>\n"
    )
