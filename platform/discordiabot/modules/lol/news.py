"""Actus League of Legends : rotation gratuite hebdomadaire, notes de patch et Clash (mélangé à LolModule : NewsMixin).

Partie pure (sans réseau ni base) : semaine de rotation, URL des notes de patch, instantanés et différences Data
Dragon, tournois Clash, embeds (limites Discord respectées). Partie mixin : tables, requêtes « fond » (jamais
bloquantes, jamais d'erreur visible), anti-doublon persistant, annonces, données des commandes et des pages.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import discord

from . import evenings, logic
from . import status as riot_status
from .clock import NAME as TZ
from discordiabot.instance import instance_id
from discordiabot.i18n import _, current_locale, lazy_gettext, localize_number

log = logging.getLogger("discordiabot.lol")

NEWS_CHANNEL = instance_id("LOL_NEWS_CHANNEL")
STATUS_CHANNEL = instance_id("LOL_STATUS_CHANNEL")
DDRAGON = "https://ddragon.leagueoflegends.com"
NOTES_URL = "https://www.leagueoflegends.com/fr-fr/news/game-updates/patch-{x}-{y}-notes/"
PATCH_LIST_URL = "https://www.leagueoflegends.com/fr-fr/news/tags/patch-notes/"

NEWS_DEFAULTS: dict[str, Any] = {
    "news_channel": NEWS_CHANNEL,
    "rotation_enabled": True,
    "patch_enabled": True,
    "clash_enabled": True,
    "rotation_hour": 10,
    "patch_version": "",
    "status_alerts_enabled": False,
    "status_channel": STATUS_CHANNEL,
    "status_initialized": False,
}

NEWS_SCHEMA = """
CREATE TABLE IF NOT EXISTS lol_news_events (
    key  TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    at   REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS lol_rotation_weeks (
    week         TEXT PRIMARY KEY,
    start_ts     REAL NOT NULL,
    regular      TEXT NOT NULL,
    newbies      TEXT NOT NULL,
    level        INTEGER NOT NULL DEFAULT 0,
    published_at REAL,
    fetched_at   REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS lol_patches (
    version      TEXT PRIMARY KEY,
    url          TEXT,
    summary      TEXT,
    detected_at  REAL NOT NULL,
    announced_at REAL
);
CREATE TABLE IF NOT EXISTS lol_clash_weekends (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    key          TEXT NOT NULL UNIQUE,
    name         TEXT NOT NULL,
    days         TEXT NOT NULL,
    reg_ts       REAL NOT NULL,
    start_ts     REAL NOT NULL,
    last_ts      REAL NOT NULL,
    announced_at REAL,
    updated_at   REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS lol_clash_teams (
    weekend    TEXT NOT NULL,
    user_id    TEXT NOT NULL,
    team_id    TEXT NOT NULL,
    team_name  TEXT NOT NULL DEFAULT '',
    abbr       TEXT NOT NULL DEFAULT '',
    tier       INTEGER,
    position   TEXT NOT NULL DEFAULT '',
    role       TEXT NOT NULL DEFAULT '',
    checked_at REAL NOT NULL,
    PRIMARY KEY (weekend, user_id)
);
"""

#: intervalles (secondes)
PATCH_EVERY = 1800.0
STATUS_EVERY = 300.0
CLASH_TOURNAMENTS_EVERY = 6 * 3600.0
CLASH_TEAMS_EVERY = 2 * 3600.0
CLASH_TEAMS_WINDOW = 3 * 86400.0
RETRY = 600.0
#: un événement manqué (redémarrage) est encore publié dans ce délai
CATCH_UP = 24 * 3600.0
COMMUNITY_MIN_GAMES = 3
COMMUNITY_TTL = 300.0

COLOR_ROTATION = 0x3FB950
COLOR_PATCH = 0x0AC8B9
COLOR_CLASH = 0xE0A030
FOOTER = "League of Legends · DiscordiaBot"

KINDS = {"rotation": lazy_gettext("Rotation gratuite"), "patch": lazy_gettext("Notes de patch"), "clash": "Clash", "status": lazy_gettext("État des serveurs Riot")}


class NewsError(Exception):
    """Action d'actus impossible (message prêt à afficher)."""


# --- outils de texte et de limites Discord ----------------------------------------------------------------
def clip(text: Any, limit: int) -> str:
    """Tronque proprement (sur un espace si possible) avec « … »."""
    s = str(text or "")
    if len(s) <= limit:
        return s
    cut = s[:max(0, limit - 1)]
    sp = cut.rfind(" ")
    if sp > limit * 0.6:
        cut = cut[:sp]
    return cut.rstrip(" ,;:·-") + "…"


def fit_lines(lines: list[str], limit: int, more: str | None = None) -> str:
    """Joint des lignes sans dépasser `limit` : les lignes en trop sont résumées (« … et 3 autres »)."""
    more = more or _("… et {n} autre{s}")
    out: list[str] = []
    used = 0
    for i, line in enumerate(lines):
        line = clip(line, limit)
        left = len(lines) - i - 1
        tail = len(more.format(n=left, s="s" if left > 1 else "")) + 1 if left else 0
        if used + len(line) + (1 if out else 0) + tail > limit and out:
            n = len(lines) - i
            out.append(more.format(n=n, s="s" if n > 1 else ""))
            break
        used += len(line) + (1 if out else 0)
        out.append(line)
    return "\n".join(out)


def enforce_limits(e: discord.Embed) -> discord.Embed:
    """Titre 256, description 4096, 25 champs (nom 256, valeur 1024), pied 2048, total 6000 : tronque ce qu'il faut."""
    e.title = clip(e.title, 256) or None
    if e.description:
        e.description = clip(e.description, 4096)
    fields = [(clip(f.name, 256) or "​", clip(f.value, 1024) or "​", f.inline) for f in e.fields][:25]
    e.clear_fields()
    for name, value, inline in fields:
        e.add_field(name=name, value=value, inline=inline)
    if e.footer and e.footer.text:
        e.set_footer(text=clip(e.footer.text, 2048))

    def total() -> int:
        return (len(e.title or "") + len(e.description or "") + sum(len(f.name) + len(f.value) for f in e.fields)
                + len(e.footer.text or "" if e.footer else ""))

    while total() > 5900 and e.fields:
        e.remove_field(len(e.fields) - 1)
    if total() > 5900 and e.description:
        e.description = clip(e.description, max(200, 4096 - (total() - 5900)))
    return e


def when(ts: float, tz: str = TZ) -> str:
    """« mardi 9 déc. à 10:00 » (fuseau de l'instance), pour le web."""
    try:
        zone = ZoneInfo(tz)
    except Exception:  # noqa: BLE001
        zone = ZoneInfo(TZ)
    d = datetime.fromtimestamp(ts, zone)
    return _("%(v)s %(day)s %(v_2)s à %(d)s", v=evenings.DAYS[d.weekday()], day=d.day, v_2=evenings.MONTHS_SHORT[d.month - 1], d=format(d, "%H:%M"))


def ts_full(ts: float) -> str:
    return f"<t:{int(ts)}:F> (<t:{int(ts)}:R>)"


# --- rotation gratuite --------------------------------------------------------------------------------------
def rotation_week(now: float, hour: int = 10, tz: str = TZ) -> dict[str, Any]:
    """Rotation en vigueur à `now` : démarre le dernier mardi ; clé = semaine ISO de ce mardi ; `due` = mardi à `hour`
    (fuseau de l'instance) ; la publication est due de `due` à `due` + 24 h (rattrapage après redémarrage)."""
    try:
        zone = ZoneInfo(tz)
    except Exception:  # noqa: BLE001
        zone = ZoneInfo(TZ)
    local = datetime.fromtimestamp(now, zone)
    tuesday = local.date() - timedelta(days=(local.weekday() - 1) % 7)
    hour = max(0, min(int(hour), 23))
    due = datetime(tuesday.year, tuesday.month, tuesday.day, hour, tzinfo=zone).timestamp()
    nxt = tuesday + timedelta(days=7)
    next_due = datetime(nxt.year, nxt.month, nxt.day, hour, tzinfo=zone).timestamp()
    iso = tuesday.isocalendar()
    return {"key": f"{iso[0]}-W{iso[1]:02d}", "tuesday": tuesday.isoformat(), "due": due, "next_due": next_due,
            "is_due": due <= now < due + CATCH_UP}


def rotation_label(key: str) -> str:
    """« mardi 2 déc. » pour une clé « 2026-W49 »."""
    try:
        y, w = key.split("-W")
        d = date.fromisocalendar(int(y), int(w), 2)
    except (ValueError, TypeError):
        return key
    return _("mardi %(day)s %(v)s", day=d.day, v=evenings.MONTHS_SHORT[d.month - 1])


def parse_rotation(raw: Any) -> dict[str, Any] | None:
    """Réponse champion-v3 → {"regular": [ids], "newbies": [ids], "level": int}, ou None si inutilisable."""
    if not isinstance(raw, dict):
        return None

    def ids(key: str) -> list[int]:
        return [int(x) for x in raw.get(key) or [] if isinstance(x, (int, str)) and str(x).isdigit()]

    # Riot a renommé les clés (« sr » / « newplayer ») : on accepte l'ancien et le nouveau format.
    regular = ids("freeChampionIds") or ids("sr")
    if not regular:
        return None
    try:
        level = int(raw.get("maxNewPlayerLevel") or raw.get("newPlayerLevel") or 0)
    except (TypeError, ValueError):
        level = 0
    return {"regular": regular, "newbies": ids("freeChampionIdsForNewPlayers") or ids("newplayer"), "level": level}


def played_text(names: list[str]) -> str:
    """« X le joue souvent » / « X et Y le jouent souvent » / « X, Y et 2 autres le jouent souvent »."""
    names = [n for n in names if n]
    if not names:
        return ""
    if len(names) == 1:
        return _("%(v)s le joue souvent", v=names[0])
    if len(names) == 2:
        return _("%(v)s et %(v_2)s le jouent souvent", v=names[0], v_2=names[1])
    return _("%(v)s, %(v_2)s et %(v_3)s autre%(v_4)s le jouent souvent", v=names[0], v_2=names[1], v_3=len(names) - 2, v_4='s' if len(names) > 3 else '')


def rotation_view(rot: dict[str, Any], dd: Any, played: dict[str, list[dict[str, Any]]] | None = None) -> dict[str, Any]:
    """Champions nommés (FR) avec icône officielle et membres qui les jouent souvent (noms seulement)."""
    played = played or {}

    def one(cid: int) -> dict[str, Any]:
        who = [p["name"] for p in played.get(str(cid), [])]
        return {"id": cid, "name": dd.champion_name(cid), "icon": dd.champion_icon(cid), "who": who,
                "played": played_text(who)}

    def group(ids: list[int]) -> list[dict[str, Any]]:
        return sorted((one(c) for c in ids), key=lambda c: c["name"].lower())

    return {"regular": group(rot.get("regular") or []), "newbies": group(rot.get("newbies") or []),
            "level": int(rot.get("level") or 0)}


def rotation_embed(view: dict[str, Any], key: str, valid_until: float | None = None, url: str | None = None) -> discord.Embed:
    e = discord.Embed(title=_("🆓 Champions gratuits de la semaine"), color=COLOR_ROTATION,
                      description=_("Rotation du %(label)s, jusqu'au <t:%(until)s:F>.", label=rotation_label(key), until=int(valid_until)) if valid_until
                      else _("Rotation du %(label)s.", label=rotation_label(key)))

    def names(items: list[dict[str, Any]]) -> str:
        return ", ".join(f"⭐ **{c['name']}**" if c["who"] else c["name"] for c in items)

    reg, new = view["regular"], view["newbies"]
    e.add_field(name=_("Rotation générale (%(len)s)", len=len(reg)), value=clip(names(reg), 1024) or _("Indisponible"), inline=False)
    if new:
        lvl = _(" · niveau %(level)s et moins", level=view['level']) if view.get("level") else ""
        e.add_field(name=_("Nouveaux joueurs (%(n)s)%(lvl)s", n=len(new), lvl=lvl)[:256], value=clip(names(new), 1024), inline=False)
    loved = [c for c in reg + new if c["who"]]
    if loved:
        lines = [f"⭐ **{c['name']}** : {c['played']}" for c in loved]
        e.add_field(name=_("Joués par la communauté"), value=fit_lines(lines, 1024), inline=False)
    first = next((c for c in loved + reg if c.get("icon")), None)
    if first:
        e.set_thumbnail(url=first["icon"])
    if url:
        e.url = url
    e.set_footer(text=FOOTER)
    return enforce_limits(e)


# --- notes de patch -----------------------------------------------------------------------------------------
def version_tuple(version: Any) -> tuple[int, ...] | None:
    m = re.match(r"^(\d+)\.(\d+)(?:\.(\d+))?", str(version or "").strip())
    return tuple(int(x) for x in m.groups() if x is not None) if m else None


def patch_short(version: Any) -> str | None:
    """« 16.23.1 » → « 16.23 » ; None si la version est illisible."""
    t = version_tuple(version)
    return f"{t[0]}.{t[1]}" if t else None


def patch_notes_url(version: Any) -> str | None:
    """URL française des notes officielles (« patch-16-23-notes »), None si la version est illisible."""
    t = version_tuple(version)
    return NOTES_URL.format(x=t[0], y=t[1]) if t else None


def newer_version(latest: Any, seen: Any) -> bool:
    a, b = version_tuple(latest), version_tuple(seen)
    return bool(a and b and a > b)


STAT_FR = {
    "hp": lazy_gettext("PV"), "hpperlevel": lazy_gettext("PV/niveau"), "mp": "Mana", "mpperlevel": lazy_gettext("Mana/niveau"), "movespeed": lazy_gettext("Vitesse de déplacement"),
    "armor": lazy_gettext("Armure"), "armorperlevel": lazy_gettext("Armure/niveau"), "spellblock": lazy_gettext("Résistance magique"),
    "spellblockperlevel": lazy_gettext("RM/niveau"), "attackrange": lazy_gettext("Portée d'attaque"), "hpregen": lazy_gettext("Régén. PV"),
    "hpregenperlevel": lazy_gettext("Régén. PV/niveau"), "mpregen": lazy_gettext("Régén. mana"), "mpregenperlevel": lazy_gettext("Régén. mana/niveau"),
    "crit": lazy_gettext("Critique"), "critperlevel": lazy_gettext("Critique/niveau"), "attackdamage": lazy_gettext("Dégâts d'attaque"),
    "attackdamageperlevel": lazy_gettext("DA/niveau"), "attackspeedperlevel": lazy_gettext("Vitesse d'attaque/niveau"), "attackspeed": lazy_gettext("Vitesse d'attaque"),
}
ITEM_STAT_FR = {
    "FlatPhysicalDamageMod": lazy_gettext("Dégâts d'attaque"), "FlatMagicDamageMod": lazy_gettext("Puissance"), "FlatHPPoolMod": lazy_gettext("PV"),
    "FlatMPPoolMod": "Mana", "FlatArmorMod": lazy_gettext("Armure"), "FlatSpellBlockMod": lazy_gettext("Résistance magique"),
    "FlatMovementSpeedMod": lazy_gettext("Vitesse de déplacement"), "PercentMovementSpeedMod": lazy_gettext("Vitesse de déplacement %(u)s", u="%"),
    "PercentAttackSpeedMod": lazy_gettext("Vitesse d'attaque %(u)s", u="%"), "FlatCritChanceMod": lazy_gettext("Critique"), "PercentLifeStealMod": lazy_gettext("Vol de vie"),
    "FlatHPRegenMod": lazy_gettext("Régén. PV"), "FlatMPRegenMod": lazy_gettext("Régén. mana"), "PercentHPRegenMod": lazy_gettext("Régén. PV %(u)s", u="%"),
}
SPELL_KEYS = "QWER"


def _num(v: Any) -> str:
    if isinstance(v, float):
        v = round(v, 3)
        return localize_number(f"{v:g}")
    return localize_number(v)


def snapshot_champions(raw: Any) -> dict[str, dict[str, Any]]:
    """championFull.json → {clé numérique : {n, st (stats de base), sp (4 sorts : recharge, coût, portée, effets)}}."""
    out: dict[str, dict[str, Any]] = {}
    for c in ((raw or {}).get("data") or {}).values():
        if not isinstance(c, dict) or not c.get("key") or not c.get("name"):
            continue
        spells = []
        for s in (c.get("spells") or [])[:4]:
            eff = [str(x) for x in (s.get("effectBurn") or []) if x is not None]
            spells.append({"n": str(s.get("name") or ""), "cd": str(s.get("cooldownBurn") or ""),
                           "co": str(s.get("costBurn") or ""), "ra": str(s.get("rangeBurn") or ""),
                           "ef": "|".join(eff)})
        stats = {k: v for k, v in (c.get("stats") or {}).items() if k in STAT_FR}
        out[str(c["key"])] = {"n": str(c["name"]), "st": stats, "sp": spells}
    return out


def snapshot_items(raw: Any) -> dict[str, dict[str, Any]]:
    """item.json → objets achetables en Faille : {id : {n, c (coût total), st (statistiques)}}."""
    out: dict[str, dict[str, Any]] = {}
    for iid, it in ((raw or {}).get("data") or {}).items():
        if not isinstance(it, dict) or not it.get("name"):
            continue
        gold = it.get("gold") or {}
        if not gold.get("purchasable") or not (it.get("maps") or {}).get("11"):
            continue
        out[str(iid)] = {"n": str(it["name"]), "c": int(gold.get("total") or 0),
                         "st": {k: v for k, v in (it.get("stats") or {}).items() if k in ITEM_STAT_FR}}
    return out


def diff_champions(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """Nouveaux champions et champions dont les statistiques de base ou les valeurs de sorts ont changé."""
    news = sorted((v["n"] for k, v in new.items() if k not in old), key=str.lower)
    changed = []
    for key, n in new.items():
        o = old.get(key)
        if not o:
            continue
        stats, spells = [], []
        for k in STAT_FR:
            a, b = (o.get("st") or {}).get(k), (n.get("st") or {}).get(k)
            if a != b and (a is not None or b is not None):
                stats.append(f"{STAT_FR[k]} {_num(a if a is not None else 0)} → {_num(b if b is not None else 0)}")
        for i, (so, sn) in enumerate(zip(o.get("sp") or [], n.get("sp") or [])):
            letter = SPELL_KEYS[i] if i < 4 else "?"
            for fld, label in (("cd", "recharge"), ("co", _("coût")), ("ra", _("portée")), ("ef", "valeurs")):
                if so.get(fld) != sn.get(fld):
                    if fld == "ef":
                        spells.append(_("%(letter)s : valeurs modifiées", letter=letter))
                    else:
                        spells.append(f"{letter} {label} {so.get(fld) or '—'} → {sn.get(fld) or '—'}")
        if stats or spells:
            changed.append({"key": key, "name": n["n"], "stats": stats, "spells": spells})
    changed.sort(key=lambda c: (-(len(c["stats"]) + len(c["spells"])), c["name"].lower()))
    return {"new": news, "changed": changed}


def diff_items(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """Nouveaux objets et objets dont le coût ou les statistiques ont changé."""
    news = sorted((v["n"] for k, v in new.items() if k not in old), key=str.lower)
    changed = []
    for iid, n in new.items():
        o = old.get(iid)
        if not o:
            continue
        lines = []
        if o.get("c") != n.get("c"):
            lines.append(_("Coût %(get)s → %(get_2)s po", get=o.get('c'), get_2=n.get('c')))
        for k, label in ITEM_STAT_FR.items():
            a, b = (o.get("st") or {}).get(k), (n.get("st") or {}).get(k)
            if a != b:
                lines.append(f"{label} {_num(a if a is not None else 0)} → {_num(b if b is not None else 0)}")
        if lines:
            changed.append({"id": iid, "name": n["n"], "lines": lines})
    changed.sort(key=lambda c: c["name"].lower())
    return {"new": news, "changed": changed}


def build_summary(old_v: str, new_v: str, old_c: dict, new_c: dict, old_i: dict, new_i: dict) -> dict[str, Any]:
    return {"old": old_v, "new": new_v, "champions": diff_champions(old_c, new_c), "items": diff_items(old_i, new_i)}


def community_changes(summary: dict[str, Any] | None, community: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Changements de champions que des membres jouent souvent (≥ 3 parties) : [{..., who: [noms]}]."""
    out = []
    for c in ((summary or {}).get("champions") or {}).get("changed") or []:
        who = [p["name"] for p in community.get(str(c.get("key")), [])]
        if who:
            out.append({**c, "who": who})
    return out


def _change_line(c: dict[str, Any], n: int = 3) -> str:
    bits = (c.get("stats") or []) + (c.get("spells") or [])
    more = f" (+{len(bits) - n})" if len(bits) > n else ""
    return f"**{c['name']}** : " + ", ".join(bits[:n]) + more


def patch_embed(version: str, url: str, summary: dict[str, Any] | None, yours: list[dict[str, Any]],
                notes_ok: bool = True) -> discord.Embed:
    short = patch_short(version) or str(version)
    e = discord.Embed(title=f"🛠️ Patch {short}", color=COLOR_PATCH, url=url or None,
                      description=(_("Le patch **%(short)s** est disponible. ", short=short)
                                   + (_("[Lire les notes officielles](%(url)s)", url=url) if notes_ok and url
                                      else _("Notes officielles : [liste des patchs](%(url)s)", url=url) if url else "")).strip())
    if summary:
        ch, it = summary.get("champions") or {}, summary.get("items") or {}
        if yours:
            e.add_field(name=_("⭐ Vos champions (%(len)s)", len=len(yours)),
                        value=fit_lines([f"{_change_line(c, 2)} · {played_text(c['who'])}" for c in yours], 1024),
                        inline=False)
        if ch.get("new"):
            e.add_field(name=_("🆕 Nouveaux champions (%(len)s)", len=len(ch['new'])), value=fit_lines(
                [", ".join(ch["new"])], 1024), inline=False)
        changed = [c for c in ch.get("changed") or [] if c["name"] not in {y["name"] for y in yours}]
        if changed:
            e.add_field(name=_("⚔️ Champions modifiés (%(len)s)", len=len(ch.get('changed') or [])),
                        value=fit_lines([_change_line(c) for c in changed], 1024), inline=False)
        if it.get("new"):
            e.add_field(name=_("🆕 Nouveaux objets (%(len)s)", len=len(it['new'])), value=fit_lines([", ".join(it["new"])], 1024),
                        inline=False)
        if it.get("changed"):
            e.add_field(name=_("🛒 Objets modifiés (%(len)s)", len=len(it['changed'])), value=fit_lines(
                [f"**{c['name']}** : {', '.join(c['lines'][:2])}" for c in it["changed"]], 1024), inline=False)
        if not (e.fields):
            e.add_field(name=_("Résumé"), value=_("Aucun changement de statistiques détecté dans Data Dragon."), inline=False)
        e.set_footer(text=_("Résumé calculé depuis Data Dragon (%(get)s → %(get_2)s) · %(FOOTER)s", get=summary.get('old'), get_2=summary.get('new'), FOOTER=FOOTER))
    else:
        e.add_field(name=_("Résumé"), value=_("Résumé détaillé indisponible pour le moment : consulte les notes officielles."),
                    inline=False)
        e.set_footer(text=FOOTER)
    return enforce_limits(e)


# --- Clash --------------------------------------------------------------------------------------------------
def _ms(v: Any) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return 0.0
    return x / 1000.0 if x > 1e11 else x


def clash_title(name_key: Any) -> str:
    s = str(name_key or "").replace("_", " ").strip()
    return f"Clash {s.title()}" if s else "Clash"


def parse_tournaments(raw: Any) -> list[dict[str, Any]]:
    """Réponse clash-v1/tournaments → week-ends : {key, name, days: [{n, reg_ts, start_ts}], reg_ts, start_ts, last_ts}.

    Un tournoi par thème ; ses jours (schedule) non annulés forment le week-end. Deux tournois de même thème
    séparés de plus de 5 jours sont deux week-ends. reg_ts = fin des inscriptions du premier jour."""
    days: list[dict[str, Any]] = []
    for t in raw if isinstance(raw, list) else []:
        if not isinstance(t, dict):
            continue
        name_key = str(t.get("nameKey") or t.get("themeId") or "")
        sec = str(t.get("nameKeySecondary") or "")
        mday = re.search(r"(\d+)", sec)
        for i, s in enumerate(t.get("schedule") or []):
            if not isinstance(s, dict) or s.get("cancelled"):
                continue
            start, reg = _ms(s.get("startTime")), _ms(s.get("registrationTime"))
            if start <= 0:
                continue
            days.append({"theme": name_key, "n": int(mday.group(1)) if mday else i + 1, "reg_ts": reg or start,
                         "start_ts": start, "tid": str(t.get("id") or "")})
    days.sort(key=lambda d: (d["theme"], d["start_ts"]))
    groups: list[list[dict[str, Any]]] = []
    for d in days:
        if groups and groups[-1][0]["theme"] == d["theme"] and d["start_ts"] - groups[-1][-1]["start_ts"] <= 5 * 86400:
            groups[-1].append(d)
        else:
            groups.append([d])
    out = []
    for g in groups:
        g.sort(key=lambda d: d["start_ts"])
        first = datetime.fromtimestamp(g[0]["start_ts"], ZoneInfo("UTC")).strftime("%Y%m%d")
        theme = re.sub(r"[^a-z0-9]+", "-", g[0]["theme"].lower()).strip("-") or "clash"
        out.append({"key": f"{theme}-{first}", "name": clash_title(g[0]["theme"]),
                    "days": [{"n": d["n"], "reg_ts": d["reg_ts"], "start_ts": d["start_ts"]} for d in g],
                    "reg_ts": min(d["reg_ts"] for d in g), "start_ts": g[0]["start_ts"],
                    "last_ts": g[-1]["start_ts"]})
    out.sort(key=lambda w: w["start_ts"])
    return out


def clash_window(w: dict[str, Any], now: float) -> bool:
    """Contrôle des équipes seulement dans les 3 jours précédant le premier match, jusqu'au dernier jour."""
    return w["start_ts"] - CLASH_TEAMS_WINDOW <= now <= w["last_ts"] + 6 * 3600


def clash_embed(w: dict[str, Any], *, kind: str = "new", teams: list[dict[str, Any]] | None = None,
                missing: list[str] | None = None, url: str | None = None, checked: bool = True) -> discord.Embed:
    head = {"new": _("🏆 Nouveau week-end Clash"), "reg24": _("⏰ Clash : inscriptions dans 24 h"),
            "reg1": _("⏰ Clash : dernière heure d'inscription"), "start1": _("🚀 Clash : premier match dans 1 h"),
            "info": "🏆 Prochain Clash"}[kind]
    e = discord.Embed(title=f"{head} · {w['name']}"[:256], color=COLOR_CLASH)
    lines = [_("Fin des inscriptions : %(ts_full)s", ts_full=ts_full(w['reg_ts'])), _("Premier match : %(ts)s", ts=ts_full(w['start_ts']))]
    e.description = "\n".join(lines)
    day_lines = [_("Jour %(n)s : début <t:%(start)s:F> · inscriptions jusqu'à <t:%(reg)s:t>", n=d['n'], start=int(d['start_ts']), reg=int(d['reg_ts']))
                 for d in w.get("days") or []]
    if day_lines:
        e.add_field(name=_("Jours"), value=fit_lines(day_lines, 1024), inline=False)
    if teams is not None:
        if teams:
            tl = [f"**{t['name'] or _("Équipe")}**" + (f" [{t['abbr']}]" if t.get("abbr") else "") + " : "
                  + ", ".join(f"{m['name']} ({m['role']})" if m.get("role") else m["name"] for m in t["members"])
                  for t in teams]
            e.add_field(name=_("✅ Déjà inscrits (%(sum)s)", sum=sum((len(t['members']) for t in teams))), value=fit_lines(tl, 1024),
                        inline=False)
        elif checked:
            e.add_field(name=_("✅ Déjà inscrits"), value=_("Personne de la communauté pour l'instant."), inline=False)
        if missing:
            e.add_field(name=_("🔎 Pas encore inscrits (%(len)s)", len=len(missing)),
                        value=fit_lines([", ".join(missing)], 1024), inline=False)
        elif not checked:
            e.add_field(name=_("Équipes"), value=_("Les inscriptions des membres seront vérifiées dans les 3 jours précédant le tournoi."), inline=False)
    if url:
        e.url = url
    e.set_footer(text=FOOTER)
    return enforce_limits(e)


# --- mixin --------------------------------------------------------------------------------------------------
class NewsMixin:
    _news_task: asyncio.Task | None = None
    _news_next: dict[str, float] | None = None
    _comm_cache: tuple[float, dict[str, list[dict[str, Any]]]] | None = None

    # -- infrastructure réseau (remplaçable en test) -------------------------------------------------------
    async def _news_json(self, url: str) -> Any:
        status, _, body = await self.riot.http.get(url, {"Accept": "application/json"})
        if status != 200:
            raise RuntimeError(f"HTTP {status}")
        return json.loads(body)

    async def _news_head(self, url: str) -> int:
        """Code HTTP d'une requête HEAD (0 si échec) : jamais d'exception."""
        try:
            import aiohttp
            async with self.riot.http.session().head(url, allow_redirects=True,
                                                     timeout=aiohttp.ClientTimeout(total=10)) as resp:
                return int(resp.status)
        except Exception:  # noqa: BLE001
            return 0

    def _news_state(self) -> dict[str, float]:
        if self._news_next is None:
            self._news_next = {}
        return self._news_next

    def _news_dir(self) -> Path:
        return Path(self.DDRAGON_DIR)

    @staticmethod
    def news_channel_id(cfg: dict[str, Any]) -> str:
        return str(cfg.get("news_channel") or NEWS_CHANNEL)

    @staticmethod
    def status_channel_id(cfg: dict[str, Any]) -> str:
        return str(cfg.get("status_channel") or STATUS_CHANNEL or cfg.get("news_channel") or NEWS_CHANNEL)

    async def news_claim(self, key: str, kind: str, now: float) -> bool:
        """Anti-doublon persistant : True une seule fois par clé."""
        conn = self.core.db.conn
        cur = await conn.execute("INSERT OR IGNORE INTO lol_news_events(key, kind, at) VALUES (?,?,?)", (key, kind, now))
        await conn.commit()
        return cur.rowcount == 1

    async def news_release(self, key: str) -> None:
        await self.core.db.execute("DELETE FROM lol_news_events WHERE key = ?", (key,))

    async def news_seen(self, key: str) -> bool:
        return bool(await self.core.db.fetchone("SELECT 1 AS x FROM lol_news_events WHERE key = ?", (key,)))

    async def _news_send(self, cfg: dict[str, Any], embed: discord.Embed, view: Any = None) -> None:
        kw: dict[str, Any] = {"embed": embed}
        if view is not None:
            kw["view"] = view
        await self._send(cfg, channel_id=self.news_channel_id(cfg), **kw)

    async def news_links(self, cfg: dict[str, Any], page: str) -> str | None:
        links = await self.public_links(cfg)
        return f"{links.base}/public/lol/{page}" if links.base else None

    # -- communauté ----------------------------------------------------------------------------------------
    async def community_champions(self, min_games: int = COMMUNITY_MIN_GAMES, *, fresh: bool = False,
                                  now: float | None = None) -> dict[str, list[dict[str, Any]]]:
        """Champion (id numérique) → membres visibles qui l'ont joué au moins `min_games` fois : [{name, games}].
        Membres et comptes masqués exclus ; aucun identifiant exposé."""
        now = now if now is not None else logic.now_ts()
        if not fresh and self._comm_cache and now - self._comm_cache[0] < COMMUNITY_TTL:
            return self._comm_cache[1]
        hidden_users = await self.repo.hidden_ids()
        hidden_accounts = await self.repo.hidden_puuids()
        names: dict[str, str] = {}
        for r in await self.repo.all():
            if r["user_id"] in hidden_users or r["puuid"] in hidden_accounts:
                continue
            if r.get("is_main") or r["user_id"] not in names:
                names[r["user_id"]] = r.get("display_name") or r.get("game_name") or _("Un membre")
        counts: dict[tuple[str, str], set[str]] = {}
        for row in await self.repo.all_games():
            uid = row["user_id"]
            if uid not in names or row["puuid"] in hidden_accounts:
                continue
            try:
                s = logic.summarize(json.loads(row["data"]), row["puuid"])
            except ValueError:
                s = None
            if not s or s.get("remake") or not s.get("champion_id"):
                continue
            counts.setdefault((str(s["champion_id"]), uid), set()).add(row["match_id"])
        out: dict[str, list[dict[str, Any]]] = {}
        for (cid, uid), ids in counts.items():
            if len(ids) >= min_games:
                out.setdefault(cid, []).append({"name": names[uid], "games": len(ids)})
        for lst in out.values():
            lst.sort(key=lambda p: (-p["games"], p["name"].lower()))
        self._comm_cache = (now, out)
        return out

    # -- boucle --------------------------------------------------------------------------------------------
    def news_tick(self, now: float) -> bool:
        """Appelé par la boucle (toutes les 20 s) : lance le travail en tâche de fond, jamais bloquant, jamais d'erreur."""
        try:
            if self._news_task and not self._news_task.done():
                return False
            if self.core.bot is None or not self.core.connected:
                return False
            self._news_task = asyncio.get_running_loop().create_task(self.news_run(now))
            return True
        except Exception:  # noqa: BLE001
            return False

    async def news_run(self, now: float | None = None) -> dict[str, Any]:
        """Un passage complet (rotation, patch, Clash). Ne lève jamais ; renvoie ce qui a été fait (pour les tests)."""
        now = now if now is not None else logic.now_ts()
        done: dict[str, Any] = {}
        try:
            cfg = await self.get_config()
        except Exception:  # noqa: BLE001
            return done
        for name, fn in (("rotation", self.rotation_tick), ("patch", self.patch_tick), ("clash", self.clash_tick), ("status", self.status_tick)):
            try:
                done[name] = await fn(now, cfg)
            except Exception as exc:  # noqa: BLE001 — jamais d'erreur visible
                log.warning("lol : actus %s (%s : %s)", name, exc.__class__.__name__, exc)
                done[name] = None
        return done

    # -- état des serveurs Riot ----------------------------------------------------------------------------
    async def _fetch_status_raw(self, plat: str, *, background: bool = True) -> dict[str, Any] | None:
        raw = await self.riot.platform_status_cached(plat, background=background, fresh=True)
        if isinstance(raw, dict):
            riot_status.loader(self).cache[plat] = (logic.now_ts(), raw)
            return raw
        return None

    async def status_tick(self, now: float, cfg: dict[str, Any]) -> str:
        """Contrôle l'état Riot (toutes les 5 min si activé). Premier passage : mémorise l'existant en silence."""
        if not cfg.get("status_alerts_enabled", False):
            return "off"
        st = self._news_state()
        if st.get("status", 0) > now:
            return "wait"
        st["status"] = now + STATUS_EVERY
        plat = logic.normalize_platform(cfg.get("platform"))
        try:
            raw = await self._fetch_status_raw(plat, background=True)
        except Exception:  # noqa: BLE001
            return "unavailable"
        if raw is None:
            return "unavailable"
        lang = current_locale()
        notices = riot_status.extract_notices(raw, lang, plat, limit=None)
        if not cfg.get("status_initialized", False):
            for n in notices:
                await self.news_claim(n["key"], "status", now)
            await self.update_config(status_initialized=True)
            return "init"
        ch_id = self.status_channel_id(cfg)
        sent = 0
        for n in notices:
            if not await self.news_claim(n["key"], "status", now):
                continue
            try:
                await self._send(cfg, channel_id=ch_id, embed=riot_status.status_embed(n, plat, lang))
                sent += 1
            except Exception as exc:  # noqa: BLE001
                log.info("lol : alerte statut non publiée (%s)", exc.__class__.__name__)
                await self.news_release(n["key"])
                return "failed"
        return "announced" if sent else "same"

    # -- rotation ------------------------------------------------------------------------------------------
    async def fetch_rotation(self, cfg: dict[str, Any], *, fresh: bool = False,
                             background: bool = True) -> dict[str, Any] | None:
        raw = await self.riot.champion_rotations(cfg.get("platform"), background=background, fresh=fresh)
        return parse_rotation(raw)

    async def _store_rotation(self, key: str, rw: dict[str, Any], rot: dict[str, Any], now: float,
                              published: bool) -> None:
        await self.core.db.execute(
            "INSERT INTO lol_rotation_weeks(week, start_ts, regular, newbies, level, published_at, fetched_at) "
            "VALUES (?,?,?,?,?,?,?) ON CONFLICT(week) DO UPDATE SET regular = excluded.regular, "
            "newbies = excluded.newbies, level = excluded.level, fetched_at = excluded.fetched_at, "
            "published_at = COALESCE(excluded.published_at, lol_rotation_weeks.published_at)",
            (key, rw["due"], json.dumps(rot["regular"], default=str), json.dumps(rot["newbies"], default=str), rot["level"],
             now if published else None, now))

    async def rotation_embed_for(self, cfg: dict[str, Any], rot: dict[str, Any], key: str, valid_until: float | None):
        view = rotation_view(rot, self.dd, await self.community_champions())
        return rotation_embed(view, key, valid_until, await self.news_links(cfg, "rotation"))

    async def rotation_tick(self, now: float, cfg: dict[str, Any]) -> str:
        """Publie la rotation du mardi (une fois par semaine ISO, rattrapage 24 h). Renvoie un statut."""
        if not cfg.get("rotation_enabled", True):
            return "off"
        rw = rotation_week(now, int(cfg.get("rotation_hour") or 10), self.challenge_tz())
        st = self._news_state()
        if not rw["is_due"]:
            await self._rotation_backfill(rw, cfg, now, st)  # le site doit afficher la rotation en cours même hors fenêtre
            return "not-due"
        if st.get("rotation", 0) > now or await self.news_seen(f"rotation:{rw['key']}"):
            return "wait" if st.get("rotation", 0) > now else "done"
        try:
            rot = await self.fetch_rotation(cfg)
        except Exception:  # noqa: BLE001 — clé absente, limite atteinte, hors ligne : on réessaiera
            st["rotation"] = now + RETRY
            return "unavailable"
        if not rot:
            st["rotation"] = now + RETRY
            return "unavailable"
        if not await self.news_claim(f"rotation:{rw['key']}", "rotation", now):
            return "done"
        await self._store_rotation(rw["key"], rw, rot, now, published=True)
        try:
            await self._news_send(cfg, await self.rotation_embed_for(cfg, rot, rw["key"], rw["next_due"]))
        except Exception as exc:  # noqa: BLE001
            log.info("lol : rotation non publiée (%s)", exc.__class__.__name__)
            await self.news_release(f"rotation:{rw['key']}")
            await self.core.db.execute("UPDATE lol_rotation_weeks SET published_at = NULL WHERE week = ?", (rw["key"],))
            st["rotation"] = now + RETRY
            return "failed"
        return "published"

    async def _rotation_backfill(self, rw: dict[str, Any], cfg: dict[str, Any], now: float, st: dict[str, float]) -> None:
        """Enregistre sans l'annoncer la rotation de la semaine si elle manque (démarrage, publication ratée)."""
        if now < st.get("rotation_fill", 0) or now < rw["due"]:
            return
        st["rotation_fill"] = now + RETRY
        try:
            if await self.core.db.fetchone("SELECT 1 FROM lol_rotation_weeks WHERE week = ?", (rw["key"],)):
                st["rotation_fill"] = now + 3600
                return
            rot = await self.fetch_rotation(cfg)
            if rot:
                await self._store_rotation(rw["key"], rw, rot, now, published=False)
            else:
                log.warning("lol : rotation vide ou illisible (Riot)")
        except Exception as exc:  # noqa: BLE001 — clé absente, hors ligne : on réessaiera
            log.warning("lol : rotation non rattrapée (%s : %s)", exc.__class__.__name__, exc)

    async def rotation_history(self, limit: int = 12) -> list[dict[str, Any]]:
        out = []
        for r in await self.core.db.fetchall("SELECT * FROM lol_rotation_weeks ORDER BY start_ts DESC LIMIT ?", (limit,)):
            try:
                reg, new = json.loads(r["regular"]), json.loads(r["newbies"])
            except ValueError:
                continue
            out.append({"week": r["week"], "label": rotation_label(r["week"]), "start_ts": r["start_ts"],
                        "level": r["level"], "regular": reg, "newbies": new, "published_at": r["published_at"]})
        return out

    async def rotation_now(self, cfg: dict[str, Any] | None = None, now: float | None = None, *,
                           background: bool = False) -> tuple[dict[str, Any], dict[str, Any]]:
        """(rotation, semaine) pour /lol rotation et le web : requête (cache 1 h), sinon dernière rotation connue.
        Lève NewsError si rien n'est disponible."""
        cfg = cfg or await self.get_config()
        now = now if now is not None else logic.now_ts()
        rw = rotation_week(now, int(cfg.get("rotation_hour") or 10), self.challenge_tz())
        rot = None
        try:
            rot = await self.fetch_rotation(cfg, background=background)
        except Exception:  # noqa: BLE001
            rot = None
        if rot:
            await self._store_rotation(rw["key"], rw, rot, now, published=False)
            return rot, rw
        hist = await self.rotation_history(1)
        if hist:
            return {"regular": hist[0]["regular"], "newbies": hist[0]["newbies"], "level": hist[0]["level"]}, \
                {**rw, "key": hist[0]["week"]}
        raise NewsError(_("La rotation gratuite n'est pas disponible pour l'instant."))

    # -- patch ---------------------------------------------------------------------------------------------
    async def patch_url(self, version: str) -> tuple[str, bool]:
        """(URL des notes, vérifiée) : les notes françaises si la page répond 200, sinon la liste des patchs."""
        url = patch_notes_url(version)
        if url and await self._news_head(url) == 200:
            return url, True
        return PATCH_LIST_URL, False

    def _snap_path(self, version: str) -> Path:
        return self._news_dir() / f"patch_{re.sub(r'[^0-9.]', '', version)}.json"

    async def patch_snapshot(self, version: str) -> tuple[dict, dict]:
        """(champions, objets) réduits d'une version : cache disque (data/ddragon), sinon téléchargement."""
        path = self._snap_path(version)
        try:
            d = json.loads(path.read_text("utf-8"))
            if d.get("champs") and d.get("items"):
                return d["champs"], d["items"]
        except (OSError, ValueError, AttributeError):
            pass
        base = f"{DDRAGON}/cdn/{version}/data/fr_FR"
        champs = snapshot_champions(await self._news_json(f"{base}/championFull.json"))
        items = snapshot_items(await self._news_json(f"{base}/item.json"))
        if not champs or not items:
            raise NewsError(_("Données Data Dragon incomplètes."))
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"v": version, "champs": champs, "items": items}, ensure_ascii=False,
                                       separators=(",", ":")), "utf-8")
            old = sorted(path.parent.glob("patch_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[3:]
            for p in old:
                p.unlink(missing_ok=True)
        except OSError:
            log.info("lol : cache des notes de patch non écrit")
        return champs, items

    async def patch_summary(self, old_v: str, new_v: str) -> dict[str, Any] | None:
        try:
            oc, oi = await self.patch_snapshot(old_v)
            nc, ni = await self.patch_snapshot(new_v)
            return build_summary(old_v, new_v, oc, nc, oi, ni)
        except Exception as exc:  # noqa: BLE001
            log.info("lol : résumé du patch indisponible (%s)", exc.__class__.__name__)
            return None

    async def _store_patch(self, version: str, url: str, summary: dict | None, now: float,
                           announced: float | None = None) -> None:
        await self.core.db.execute(
            "INSERT INTO lol_patches(version, url, summary, detected_at, announced_at) VALUES (?,?,?,?,?) "
            "ON CONFLICT(version) DO UPDATE SET url = excluded.url, summary = COALESCE(excluded.summary, "
            "lol_patches.summary), announced_at = COALESCE(excluded.announced_at, lol_patches.announced_at)",
            (version, url, json.dumps(summary, ensure_ascii=False, default=str) if summary else None, now, announced))

    async def patch_embed_for(self, cfg: dict[str, Any], version: str, url: str, notes_ok: bool,
                              summary: dict | None) -> discord.Embed:
        yours = community_changes(summary, await self.community_champions())
        return patch_embed(version, url, summary, yours, notes_ok)

    async def patch_tick(self, now: float, cfg: dict[str, Any]) -> str:
        """Un seul appel léger toutes les 30 min (versions.json). Première exécution : version courante mémorisée en
        silence. Nouvelle version : une annonce (anti-doublon par version)."""
        st = self._news_state()
        if st.get("patch", 0) > now:
            return "wait"
        st["patch"] = now + PATCH_EVERY
        try:
            versions = await self._news_json(f"{DDRAGON}/api/versions.json")
            latest = str(versions[0])
        except Exception:  # noqa: BLE001
            return "unavailable"
        if not version_tuple(latest):
            return "unavailable"
        seen = str(cfg.get("patch_version") or "")
        if not seen:  # premier démarrage : aucune annonce
            await self.update_config(patch_version=latest)
            url, _ok = await self.patch_url(latest)
            prev = str(versions[1]) if len(versions) > 1 else ""
            summary = await self.patch_summary(prev, latest) if prev else None
            await self._store_patch(latest, url, summary, now)
            return "init"
        if not newer_version(latest, seen):
            return "same"
        await self.update_config(patch_version=latest)  # d'abord : jamais deux annonces pour une version
        old = seen if seen in [str(v) for v in versions] else (str(versions[1]) if len(versions) > 1 else seen)
        url, ok = await self.patch_url(latest)
        summary = await self.patch_summary(old, latest)
        await self._store_patch(latest, url, summary, now)
        if not cfg.get("patch_enabled", True) or not await self.news_claim(f"patch:{latest}", "patch", now):
            return "silent"
        try:
            await self._news_send(cfg, await self.patch_embed_for(cfg, latest, url, ok, summary))
        except Exception as exc:  # noqa: BLE001
            log.info("lol : patch non annoncé (%s)", exc.__class__.__name__)
            await self.news_release(f"patch:{latest}")
            return "failed"
        await self.core.db.execute("UPDATE lol_patches SET announced_at = ? WHERE version = ?", (now, latest))
        return "announced"

    async def patch_latest(self) -> dict[str, Any] | None:
        row = await self.core.db.fetchone("SELECT * FROM lol_patches ORDER BY detected_at DESC, version DESC LIMIT 1")
        if not row:
            return None
        try:
            summary = json.loads(row["summary"]) if row["summary"] else None
        except ValueError:
            summary = None
        return {**row, "summary": summary, "short": patch_short(row["version"]) or row["version"]}

    async def patch_view(self, now: float | None = None, *, compute: bool = False) -> dict[str, Any] | None:
        """Dernier patch connu avec « vos champions ». `compute` (commande) : calcule le résumé manquant."""
        p = await self.patch_latest()
        if p is None and compute:
            try:
                versions = await self._news_json(f"{DDRAGON}/api/versions.json")
                latest = str(versions[0])
                url, _ = await self.patch_url(latest)
                summary = await self.patch_summary(str(versions[1]), latest) if len(versions) > 1 else None
                await self._store_patch(latest, url, summary, now if now is not None else logic.now_ts())
                p = await self.patch_latest()
            except Exception:  # noqa: BLE001
                p = None
        if p is None:
            return None
        if p["summary"] is None and compute:
            try:
                versions = [str(v) for v in await self._news_json(f"{DDRAGON}/api/versions.json")]
                i = versions.index(p["version"]) if p["version"] in versions else -1
                if 0 <= i < len(versions) - 1:
                    s = await self.patch_summary(versions[i + 1], p["version"])
                    if s:
                        await self._store_patch(p["version"], p["url"], s, p["detected_at"])
                        p = await self.patch_latest()
            except Exception:  # noqa: BLE001
                pass
        p["notes_ok"] = p.get("url") != PATCH_LIST_URL
        p["yours"] = community_changes(p["summary"], await self.community_champions())
        return p

    # -- Clash ---------------------------------------------------------------------------------------------
    async def clash_weekends(self, now: float | None = None, *, upcoming: bool = True) -> list[dict[str, Any]]:
        now = now if now is not None else logic.now_ts()
        rows = await self.core.db.fetchall("SELECT * FROM lol_clash_weekends ORDER BY start_ts")
        out = []
        for r in rows:
            if upcoming and r["last_ts"] + 6 * 3600 < now:
                continue
            try:
                days = json.loads(r["days"])
            except ValueError:
                days = []
            out.append({**r, "days": days})
        return out

    async def clash_weekends_stale(self, now: float) -> bool:
        """Vrai si la liste des tournois n'a pas été rafraîchie depuis plus de 6 h."""
        row = await self.core.db.fetchone("SELECT MAX(updated_at) AS t FROM lol_clash_weekends")
        return not row or not row["t"] or now - float(row["t"]) > CLASH_TOURNAMENTS_EVERY

    async def clash_refresh(self, now: float, cfg: dict[str, Any], *, fresh: bool = False,
                            background: bool = True) -> list[dict[str, Any]]:
        raw = await self.riot.clash_tournaments(cfg.get("platform"), background=background, fresh=fresh)
        weekends = parse_tournaments(raw)
        for w in weekends:
            await self.core.db.execute(
                "INSERT INTO lol_clash_weekends(key, name, days, reg_ts, start_ts, last_ts, updated_at) "
                "VALUES (?,?,?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET name = excluded.name, days = excluded.days, "
                "reg_ts = excluded.reg_ts, start_ts = excluded.start_ts, last_ts = excluded.last_ts, "
                "updated_at = excluded.updated_at",
                (w["key"], w["name"], json.dumps(w["days"], default=str), w["reg_ts"], w["start_ts"], w["last_ts"], now))
        return weekends

    async def clash_members(self, weekend_key: str) -> tuple[list[dict[str, Any]], list[str], bool]:
        """(équipes de la communauté, noms des membres non inscrits, vérifié ?) — membres masqués exclus, sans id."""
        hidden = await self.repo.hidden_ids()
        mains = {r["user_id"]: r.get("display_name") or r.get("game_name") or "?"
                 for r in await self.repo.mains() if r["user_id"] not in hidden}
        rows = await self.core.db.fetchall("SELECT * FROM lol_clash_teams WHERE weekend = ?", (weekend_key,))
        teams: dict[str, dict[str, Any]] = {}
        registered: set[str] = set()
        for r in rows:
            if r["user_id"] not in mains or not r["team_id"]:
                continue
            registered.add(r["user_id"])
            t = teams.setdefault(r["team_id"], {"name": r["team_name"], "abbr": r["abbr"], "tier": r["tier"],
                                                "members": []})
            t["members"].append({"name": mains[r["user_id"]], "role": logic.position_name(r["position"]),
                                 "captain": r["role"] == "CAPTAIN"})
        out = sorted(teams.values(), key=lambda t: (t["name"] or "").lower())
        for t in out:
            t["members"].sort(key=lambda m: (not m["captain"], m["name"].lower()))
        checked = bool(rows)
        missing = sorted((n for u, n in mains.items() if u not in registered), key=str.lower)
        return out, missing, checked

    async def clash_check_teams(self, w: dict[str, Any], now: float, cfg: dict[str, Any]) -> int:
        """Équipes des membres : un appel par compte (+ une équipe) ; budget limité par la fenêtre de 3 jours et
        l'intervalle de 2 h. Renvoie le nombre de membres inscrits."""
        from .riot import KeyMissing, KeyRejected, RateLimited
        hidden = await self.repo.hidden_ids()
        hidden_accounts = await self.repo.hidden_puuids()
        by_user: dict[str, list[dict[str, Any]]] = {}
        for r in await self.repo.all():
            if r["user_id"] in hidden or r["puuid"] in hidden_accounts:
                continue
            by_user.setdefault(r["user_id"], []).append(r)
        found = 0
        for uid, accs in by_user.items():
            hit = None
            for a in accs:
                try:
                    players = await self.riot.clash_player(a["puuid"], a.get("platform") or cfg.get("platform"),
                                                           background=True)
                    p = next((x for x in players if isinstance(x, dict) and x.get("teamId")), None)
                    if p:
                        team = await self.riot.clash_team(p["teamId"], a.get("platform") or cfg.get("platform"),
                                                          background=True) or {}
                        hit = (p, team)
                        break
                except (KeyMissing, KeyRejected, RateLimited):
                    raise
                except Exception:  # noqa: BLE001 — un compte en échec ne bloque pas les autres
                    continue
            await self.core.db.execute("DELETE FROM lol_clash_teams WHERE weekend = ? AND user_id = ?", (w["key"], uid))
            if hit:
                p, team = hit
                found += 1
                await self.core.db.execute(
                    "INSERT INTO lol_clash_teams(weekend, user_id, team_id, team_name, abbr, tier, position, role, "
                    "checked_at) VALUES (?,?,?,?,?,?,?,?,?)",
                    (w["key"], uid, str(p["teamId"]), str(team.get("name") or "")[:60],
                     str(team.get("abbreviation") or "")[:10], team.get("tier"), str(p.get("position") or ""),
                     str(p.get("role") or ""), now))
            else:  # marqueur « vérifié, non inscrit »
                await self.core.db.execute(
                    "INSERT INTO lol_clash_teams(weekend, user_id, team_id, checked_at) VALUES (?,?,?,?)",
                    (w["key"], uid, "", now))
        return found

    def clash_view(self, w: dict[str, Any]):
        from .views import clash_view
        return clash_view(w["id"])

    async def clash_message(self, cfg: dict[str, Any], w: dict[str, Any], kind: str):
        teams, missing, checked = await self.clash_members(w["key"])
        e = clash_embed(w, kind=kind, teams=teams, missing=missing, checked=checked,
                        url=await self.news_links(cfg, "clash"))
        return e, self.clash_view(w)

    async def clash_tick(self, now: float, cfg: dict[str, Any]) -> dict[str, Any]:
        from .riot import KeyMissing, KeyRejected, RateLimited
        out: dict[str, Any] = {"announced": 0, "reminders": []}
        if not cfg.get("clash_enabled", True):
            return {**out, "off": True}
        st = self._news_state()
        if st.get("clash_t", 0) <= now:
            st["clash_t"] = now + CLASH_TOURNAMENTS_EVERY
            try:
                await self.clash_refresh(now, cfg)
            except (KeyMissing, KeyRejected, RateLimited):
                st["clash_t"] = now + RETRY
            except Exception:  # noqa: BLE001
                st["clash_t"] = now + RETRY
        weekends = await self.clash_weekends(now)
        # équipes des membres : seulement dans les 3 jours précédant un tournoi
        current = next((w for w in weekends if clash_window(w, now)), None)
        if current and st.get("clash_m", 0) <= now:
            st["clash_m"] = now + CLASH_TEAMS_EVERY
            try:
                out["registered"] = await self.clash_check_teams(current, now, cfg)
            except Exception:  # noqa: BLE001
                st["clash_m"] = now + RETRY
        for w in weekends:
            if w["reg_ts"] > now and not w["announced_at"] and await self.news_claim(f"clash:new:{w['key']}",
                                                                                      "clash", now):
                if await self._clash_send(cfg, w, "new", f"clash:new:{w['key']}"):
                    await self.core.db.execute("UPDATE lol_clash_weekends SET announced_at = ? WHERE id = ?",
                                               (now, w["id"]))
                    out["announced"] += 1
            for kind, target, delta in (("reg24", w["reg_ts"], 86400.0), ("reg1", w["reg_ts"], 3600.0),
                                        ("start1", w["start_ts"], 3600.0)):
                if not (target - delta <= now < target):
                    continue
                if kind == "reg24" and now >= w["reg_ts"] - 3600:  # la dernière heure prime : un seul rappel
                    continue
                key = f"clash:{kind}:{w['key']}"
                if await self.news_claim(key, "clash", now) and await self._clash_send(cfg, w, kind, key):
                    out["reminders"].append(kind)
        return out

    async def _clash_send(self, cfg: dict[str, Any], w: dict[str, Any], kind: str, claim: str) -> bool:
        try:
            e, view = await self.clash_message(cfg, w, kind)
            await self._news_send(cfg, e, view)
            return True
        except Exception as exc:  # noqa: BLE001
            log.info("lol : annonce Clash non envoyée (%s)", exc.__class__.__name__)
            await self.news_release(claim)
            self._news_state()["clash_t"] = 0.0
            return False

    async def clash_lft(self, user_id: Any, weekend_id: Any, role: str) -> str:
        """« Je cherche une équipe » : demande publiée dans le salon de discussion (mécanisme /lol duo)."""
        from .views import DuoAcceptButton
        w = await self.core.db.fetchone("SELECT * FROM lol_clash_weekends WHERE id = ?", (int(weekend_id),))
        if not w:
            raise NewsError(_("Ce week-end Clash est introuvable."))
        if not await self.repo.get(user_id):
            raise NewsError(_("Lie d'abord ton compte Riot depuis `/lol profil`."))
        cfg = await self.get_config()
        req, sugg, ping = await self.create_duo(user_id, role, f"{w['name']} · <t:{int(w['start_ts'])}:f>", "clash")
        channel = await self._channel(cfg.get("duo_channel"))
        if channel is None:
            raise NewsError(_("Salon de discussion introuvable."))
        view = discord.ui.View(timeout=None)
        view.add_item(DuoAcceptButton(req["id"]))
        msg = await channel.send(self.duo_text(req, sugg, ping), view=view,
                                 allowed_mentions=discord.AllowedMentions(
                                     users=[discord.Object(int(u)) for u in ping]))
        chan_id = getattr(getattr(msg, "channel", None), "id", None)
        await self.core.db.execute("UPDATE lol_duo_requests SET channel_id = ?, message_id = ? WHERE id = ?",
                                   (str(chan_id or ""), str(getattr(msg, "id", "")), req["id"]))
        return getattr(msg, "jump_url", "") or ""

    # -- publication manuelle (tableau de bord) ----------------------------------------------------------------
    async def publish_now(self, kind: str, now: float | None = None) -> str:
        """Test : publie maintenant, sans toucher à l'anti-doublon. Renvoie un message ; lève NewsError."""
        now = now if now is not None else logic.now_ts()
        cfg = await self.get_config()
        if kind == "rotation":
            rot, rw = await self.rotation_now(cfg, now, background=False)
            await self._news_send(cfg, await self.rotation_embed_for(cfg, rot, rw["key"], rw.get("next_due")))
            return _("Rotation gratuite publiée.")
        if kind == "patch":
            p = await self.patch_view(now, compute=True)
            if not p:
                raise NewsError(_("Aucun patch connu pour l'instant."))
            await self._news_send(cfg, await self.patch_embed_for(cfg, p["version"], p["url"], p["notes_ok"], p["summary"]))
            return _("Patch %(short)s publié.", short=p['short'])
        if kind == "clash":
            try:
                await self.clash_refresh(now, cfg, background=False)
            except Exception:  # noqa: BLE001
                pass
            ws = await self.clash_weekends(now)
            if not ws:
                raise NewsError(_("Aucun tournoi Clash à venir."))
            e, view = await self.clash_message(cfg, ws[0], "info")
            await self._news_send(cfg, e, view)
            return _("Clash « %(name)s » publié.", name=ws[0]['name'])
        if kind == "status":
            plat = logic.normalize_platform(cfg.get("platform"))
            lang = current_locale()
            try:
                raw = await self._fetch_status_raw(plat, background=False)
            except Exception as exc:  # noqa: BLE001
                raise NewsError(_("État des serveurs Riot indisponible.")) from exc
            notices = riot_status.extract_notices(raw, lang, plat, limit=1)
            if not notices:
                raise NewsError(_("Aucun incident ni maintenance Riot en cours."))
            await self._send(cfg, channel_id=self.status_channel_id(cfg), embed=riot_status.status_embed(notices[0], plat, lang))
            return _("Alerte statut Riot publiée.")
        raise NewsError(_("Type d'actu inconnu."))

    # -- données du tableau de bord ------------------------------------------------------------------------------
    async def news_dashboard(self, now: float | None = None) -> dict[str, Any]:
        now = now if now is not None else logic.now_ts()
        cfg = await self.get_config()
        tz = self.challenge_tz()
        rw = rotation_week(now, int(cfg.get("rotation_hour") or 10), tz)
        published = await self.news_seen(f"rotation:{rw['key']}")
        nxt = rw["next_due"] if (published or now >= rw["due"] + CATCH_UP) else rw["due"]
        patch = await self.patch_latest()
        weekends = await self.clash_weekends(now)
        w = weekends[0] if weekends else None
        nxt_clash = None
        if w:
            cands = [(t, lbl) for t, lbl in ((w["reg_ts"] - 86400, _("rappel 24 h avant la fin des inscriptions")),
                                             (w["reg_ts"] - 3600, _("rappel 1 h avant la fin des inscriptions")),
                                             (w["start_ts"] - 3600, _("rappel 1 h avant le premier match"))) if t > now]
            nxt_clash = {"name": w["name"], "start": when(w["start_ts"], tz), "reg": when(w["reg_ts"], tz),
                         "next": f"{when(cands[0][0], tz)} ({cands[0][1]})" if cands else _("tournoi en cours ou terminé")}
        plat = logic.normalize_platform(cfg.get("platform"))
        lang = current_locale()
        status_notices = riot_status.loader(self).notices(plat, lang, spawn=False)
        return {"cfg": {k: cfg.get(k) for k in NEWS_DEFAULTS}, "channel": self.news_channel_id(cfg),
                "status_channel": self.status_channel_id(cfg), "status_url": riot_status.status_url(plat, lang),
                "status_notices": status_notices,
                "rotation": {"week": rw["key"], "published": published, "next": when(nxt, tz)},
                "patch": ({"version": patch["version"], "short": patch["short"], "url": patch["url"],
                           "announced": bool(patch["announced_at"])} if patch else None),
                "seen": cfg.get("patch_version") or "", "clash": nxt_clash, "kinds": KINDS,
                "connected": self.core.connected}
