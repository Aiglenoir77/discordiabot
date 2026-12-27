"""Aperçus de liens (Open Graph, Twitter, canonique) du site public, robots.txt et sitemap.xml.

Règles : adresses absolues seulement si ``public_url`` est configurée (jamais l'IP du réseau local) ; aucune balise sur
les pages 404 (``noindex``) ni sur /live ; textes rédigés par règles à partir de données déjà calculées par le site
(membres et comptes masqués déjà exclus), jamais de puuid ni d'identifiant Discord.
"""
from __future__ import annotations

import hashlib
import json
import time
from typing import TYPE_CHECKING, Any
from xml.sax.saxutils import escape as xml_escape

from discordiabot import i18n
from discordiabot.i18n import _, ngettext
from . import logic
from .module import clean_public_url

if TYPE_CHECKING:
    from fastapi import Request

    from .public import Site

BASE = "/public/lol"
MAX_DESC = 200
IMG_W, IMG_H = 1200, 630
SITE_IMAGE = f"{BASE}/carte.png"
CACHE_TTL = 600.0
CACHE_MAX = 40
#: cache des images d'aperçu : clés = contenu de la carte (déjà filtré par la visibilité de la requête)
_cache: dict[Any, tuple[float, bytes]] = {}
HEADERS = {"Cache-Control": "public, max-age=600"}


def clip(text: Any, limit: int = MAX_DESC) -> str:
    """Texte sur une ligne, au plus ``limit`` caractères (coupé proprement avec une ellipse)."""
    t = " ".join(str(text or "").split())
    return t if len(t) <= limit else t[:limit - 1].rstrip(" ,;:·-—") + "…"


def og_locale() -> str:
    """Valeur og:locale (fr_FR, en_US…) de la langue de la requête."""
    code = i18n.current_locale()
    return {"fr": "fr_FR", "en": "en_US"}.get(code, code.replace("-", "_"))  # i18n: ok


def site_description(guild: str) -> str:
    return clip(_("Classement, analyses, soirées et statistiques de champions de %(guild)s sur League of Legends.", guild=guild))


def finish(site: "Site", request: "Request", og: Any, status: int, guild: str) -> dict[str, Any]:
    """Valeurs finales passées au gabarit (variable ``seo``). ``og`` : None (valeurs par défaut), False (aucun aperçu)
    ou dictionnaire {title, description, image, type, card}. ``image`` est un chemin du site (``/public/lol/...``)."""
    if status == 404 or og is False or request.method != "GET":
        return {"on": False, "noindex": True, "absolute": False}
    og = og or {}
    base = clean_public_url(site.cfg.get("public_url"))
    out: dict[str, Any] = {
        "on": True, "noindex": bool(og.get("noindex")), "absolute": bool(base), "title": og.get("title"),
        "description": clip(og.get("description") or site_description(guild)), "type": og.get("type") or "website",
        "site_name": guild, "locale": og_locale(), "url": None, "image": None, "image_w": None, "image_h": None,
        "card": "summary",
    }
    if base:
        out["url"] = base + request.url.path
        image = og.get("image") or SITE_IMAGE
        out["image"] = base + image if image.startswith("/") else None
        if out["image"]:
            out["card"] = "summary_large_image"
            if og.get("image") is None or og.get("card"):  # cartes dessinées par le site : dimensions connues
                out["image_w"], out["image_h"] = IMG_W, IMG_H
    return out


def noindex_only() -> dict[str, Any]:
    return {"on": False, "noindex": True, "absolute": False}


# --- descriptions rédigées par règles ----------------------------------------------------------------------------
def _pct(v: Any) -> str:
    return f"{int(round(v))} %" if v is not None else ""


def player_text(name: str, solo: dict[str, Any], stats: dict[str, Any], extra: str) -> str:
    parts = [name]
    if solo.get("label") and solo["label"] != _("Non classé"):
        parts.append(solo["label"])
    if stats.get("games"):
        parts.append(_("%(wr)s de victoires sur %(n)s parties", wr=_pct(stats["winrate"]), n=stats["games"]))
    head = " · ".join(parts)
    return clip(f"{head} — {extra}" if extra else head)


def match_text(site: "Site", mid: str) -> tuple[str, str] | None:
    """(titre, description) d'une partie à partir de son premier membre visible ; None si aucun."""
    grp = site.group_of.get(mid)
    if not grp or not grp["members"]:
        return None
    first = grp["members"][0]
    s = first["s"]
    who = site.player(first["user_id"])["name"]
    champ = site.module.dd.champion_name(s.get("champion_id"), s.get("champion"))
    kda = f"{s['kills']}/{s['deaths']}/{s['assists']}"
    mins = max(1, round((s.get("duration") or 0) / 60))
    if s["remake"]:
        head = _("Remake")
    else:
        blue = 100
        winner = s["team_id"] if s["win"] else (200 if s["team_id"] == blue else blue)
        head = _("Victoire de l'équipe bleue") if winner == blue else _("Victoire de l'équipe rouge")
    others = len(grp["members"]) - 1
    tail = " · " + ngettext("avec %(n)s ami", "avec %(n)s amis", others) if others > 0 else ""
    desc = f"{head} · {s.get('queue') or _('Partie')} · {_('%(n)s min', n=mins)} · {champ} {kda}{tail}"
    outcome = _("Remake") if s["remake"] else (_("Victoire") if s["win"] else _("Défaite"))
    title = _("%(who)s sur %(champ)s %(kda)s · %(outcome)s", who=who, champ=champ, kda=kda, outcome=outcome)
    return clip(title, 90), clip(desc)


def evening_text(c: dict[str, Any]) -> str:
    names = [m["name"] for m in c["members"]][:5]
    who = ", ".join(names) if names else _("la communauté")
    wr = " (" + _("%(wr)s %% de victoires", wr=c["winrate"]) + ")" if c.get("winrate") is not None else ""
    return clip(f"{c['title']} · {c['date']} · " + _("%(w)s V / %(l)s D sur %(n)s parties", w=c["wins"], l=c["losses"], n=c["n"])
                + wr + " " + _("avec %(who)s", who=who))


def week_text(v: dict[str, Any]) -> str:
    """Description d'aperçu de la semaine (par règles) : titre, période, bilan, MVP éventuel."""
    wr = " (" + _("%(wr)s %% de victoires", wr=v["winrate"]) + ")" if v.get("winrate") is not None else ""
    mvp = " · " + _("MVP %(name)s", name=v["mvp"]["p"]["name"]) if v.get("mvp") else ""
    ev = " · " + ngettext("%(n)s soirée", "%(n)s soirées", v["evenings_n"]) if v.get("evenings_n") else ""
    return clip(f"{v['title']} · {v['label']} · " + _("%(w)s V / %(l)s D sur %(n)s parties", w=v["wins"], l=v["losses"], n=v["n"])
                + f"{wr}{ev}{mvp}")


# --- cartes ---------------------------------------------------------------------------------------------------------
def memo(key: Any) -> bytes | None:
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < CACHE_TTL:
        return hit[1]
    return None


def remember(key: Any, png: bytes) -> bytes:
    if len(_cache) >= CACHE_MAX:
        _cache.clear()
    _cache[key] = (time.monotonic(), png)
    return png


def digest(obj: Any) -> str:
    return hashlib.sha1(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def evening_card_data(site: "Site", ev: dict[str, Any], card_view: dict[str, Any]) -> dict[str, Any]:
    """Données de ``card.render_evening_card`` : noms et avatars en cache (membres visibles seulement), sans identifiant."""
    from . import assets
    players = []
    for uid in ev["members"][:6]:
        row = site.by_uid.get(uid)
        if not row:
            continue
        icon = None
        pid = row.get("profile_icon")
        if pid is not None:
            path = assets.asset_file(site.dir, "profileicon", str(pid))
            if path:
                try:
                    icon = path.read_bytes()
                except OSError:
                    icon = None
        players.append({"name": site.player(uid)["name"], "icon": icon})
    when = card_view["date"] + (f" · {card_view['span_text']}" if card_view.get("span_text") else "")
    return {"title": card_view["title"], "when": when, "wins": card_view["wins"], "losses": card_view["losses"],
            "n": card_view["n"], "winrate": card_view.get("winrate"), "results": list(ev.get("results") or []), "players": players}


def week_card_data(site: "Site", W: dict[str, Any], v: dict[str, Any]) -> dict[str, Any]:
    """Données de ``card.render_week_card`` : noms et avatars en cache des membres visibles les plus actifs, sans identifiant."""
    from . import assets
    players = []
    for uid in W["members"][:6]:
        row = site.by_uid.get(uid)
        if not row:
            continue
        icon = None
        pid = row.get("profile_icon")
        if pid is not None:
            path = assets.asset_file(site.dir, "profileicon", str(pid))
            if path:
                try:
                    icon = path.read_bytes()
                except OSError:
                    icon = None
        players.append({"name": site.player(uid)["name"], "icon": icon})
    c = v.get("cmp")
    cmp = None
    if c:
        cmp = _("%(n_arrow)s %(n_txt)s parties", n_arrow=c['n_arrow'], n_txt=c['n_txt'])
    return {"title": v["title"], "when": _("Semaine %(number)s · %(label)s", number=v['number'], label=v['label']), "wins": v["wins"], "losses": v["losses"], "n": v["n"],
            "winrate": v.get("winrate"), "play": v["play_text"], "evenings": v["evenings_n"],
            "mvp": v["mvp"]["p"]["name"] if v.get("mvp") else None, "cmp": cmp, "players": players}


def week_key_of(data: dict[str, Any]) -> str:
    slim = dict(data, players=[{"name": p["name"], "icon": bool(p["icon"])} for p in data["players"]])
    return "wk:" + digest(slim)


def evening_key(data: dict[str, Any]) -> str:
    slim = dict(data, players=[{"name": p["name"], "icon": bool(p["icon"])} for p in data["players"]])
    return "ev:" + digest(slim)


# --- robots.txt et sitemap.xml ------------------------------------------------------------------------------------
_PREVIEW_BOTS = ("Discordbot", "Twitterbot", "Slackbot", "facebookexternalhit", "TelegramBot", "WhatsApp")
_HEAVY = (f"{BASE}/live/fragment", f"{BASE}/*/etat", f"{BASE}/*/resume-ia", f"{BASE}/*/charger", f"{BASE}/*/chronologie",
          f"{BASE}/*/analyse/coach", f"{BASE}/semaine/bilan-ia", f"{BASE}/recherche")


def robots_text(public_url: str = "") -> str:
    """Les routes lourdes (images, états, fragments) sont interdites aux robots d'indexation ; les robots d'aperçu de
    liens (Discord, Twitter, Slack…) gardent le droit de lire les images de carte, qui sont l'aperçu lui-même."""
    base = clean_public_url(public_url)
    lines = []
    for bot in _PREVIEW_BOTS:
        lines.append(f"User-agent: {bot}")
    lines += ["Disallow: " + p for p in _HEAVY] + ["Allow: /", ""]
    lines += ["User-agent: *", f"Disallow: {BASE}/live", f"Disallow: {BASE}/*carte.png"]
    lines += ["Disallow: " + p for p in _HEAVY] + ["Allow: /", ""]
    if base:
        lines.append(f"Sitemap: {base}{BASE}/sitemap.xml")
    return "\n".join(lines) + "\n"


def sitemap_xml(base: str, site: "Site") -> str:
    """Accueil, joueurs visibles, champions, ligue, stats, soirées : membres et comptes masqués exclus (déjà filtrés)."""
    paths = ["", "/joueurs", "/champions", "/objets", "/runes", "/ligue", "/stats", "/soirees", "/semaine", "/defis", "/rotation", "/patch", "/badges", "/nouveautes"]
    if site.profiles:
        paths += [f"/joueur/{site.slugs[u]}" for u in sorted(site.by_uid, key=lambda u: site.slugs[u])]
    body = "".join(f"<url><loc>{xml_escape(base + BASE + p)}</loc></url>" for p in paths)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            + body + "</urlset>\n")
