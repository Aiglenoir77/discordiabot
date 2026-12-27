"""Site communautaire public (/public/lol) : accueil, fiches joueurs, champions, icônes locales.

Aucun appel Riot : uniquement la base et le cache disque Data Dragon (data/ddragon/img/).
Jamais d'identifiant Discord ni de puuid dans les pages : les joueurs sont désignés par un slug de pseudo Riot.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime, timedelta
from urllib.parse import quote_plus
import re
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse, FileResponse, RedirectResponse, Response

from discordiabot import changelog
from discordiabot.web.deps import render

from discordiabot import i18n
from discordiabot.i18n import _, current_locale, lazy_gettext
from .module import clean_public_url

from . import analysis, analytics, assets, card, og, champai, champdata, champlist, champstats, coach, codex, builds as bl, community, detail, directory, elo, evenings, fine, heat, insights, lane, live, logic, mastery as mast, matchview, predictions, profile as prof, progress, radar, ranks, riot_challenges as rchal, season, soirees, statsview, status as riot_status, tips, weekly

if TYPE_CHECKING:
    from .module import LolModule

log = logging.getLogger("discordiabot.lol")
BASE = "/public/lol"
ICON_REV = "2"  # à incrémenter pour forcer les navigateurs à recharger les images (cache de 24 h) : v2 = images Ahri corrigées
ICON_KINDS = set(assets.KINDS)
ICON_NAME = assets.NAME
STATIC = Path(__file__).resolve().parent / "static"
STATIC_FILES = {"Cinzel.woff2": "font/woff2", "OFL-Cinzel.txt": "text/plain; charset=utf-8", "public.css": "text/css; charset=utf-8"}
TIER_CLASS = {"IRON": "iron", "BRONZE": "bronze", "SILVER": "silver", "GOLD": "gold", "PLATINUM": "plat",
              "EMERALD": "emerald", "DIAMOND": "diamond", "MASTER": "master", "GRANDMASTER": "gm",
              "CHALLENGER": "chall"}
ITEM_KEYS = tuple(f"item{i}" for i in range(7))
#: durée du cache mémoire des lignes d'analyse (secondes) ; la clé change dès que l'ensemble des parties visibles change
ANALYTICS_TTL = 60.0


def icon_file(directory: Any, kind: str, name: str) -> Path | None:
    """Chemin de l'image en cache, ou None (type/nom refusé, hors du dossier, absente)."""
    return assets.asset_file(directory, kind, name)


class Site:
    """Données d'une requête : membres visibles, slugs, parties résumées."""

    def __init__(self, module: "LolModule"):
        self.module = module
        self.dir = getattr(module.dd, "directory", None)

    async def load(self) -> "Site":
        m = self.module
        m.dd._ensure_loaded()
        self.now = logic.now_ts()
        self.cfg = await m.get_config()
        self.profiles = bool(self.cfg.get("public_profiles", True))
        hidden_users = await m.repo.hidden_ids()
        self.hidden_ids = hidden_users
        hidden_accounts = await m.repo.hidden_puuids()
        everyone = await m.repo.all()
        #: comptes masqués (membre masqué ou compte masqué) : n'apparaissent nulle part
        self.hidden_puuids = {r["puuid"] for r in everyone
                              if r["user_id"] in hidden_users or r["puuid"] in hidden_accounts}
        self.visible_accounts = [r for r in everyone if r["puuid"] not in self.hidden_puuids]
        #: membre → comptes visibles, principal d'abord ; la fiche suit le premier (le principal s'il est visible)
        self.groups = logic.group_accounts(self.visible_accounts)
        self.accounts = [accs[0] for accs in self.groups.values()]
        self.by_uid = {r["user_id"]: r for r in self.accounts}
        self.slugs = community.assign_slugs(self.accounts)
        self.uid_by_slug = {v: k for k, v in self.slugs.items()}
        self.games: list[dict[str, Any]] = []
        self._data: dict[str, dict[str, Any]] = {}
        for row in await m.repo.all_games():
            if row["user_id"] not in self.by_uid or row["puuid"] in self.hidden_puuids:
                continue
            try:
                parsed = json.loads(row["data"])
                s = logic.summarize(parsed, row["puuid"])
            except ValueError:
                s = None
            if s:
                self._data.setdefault(row["match_id"], parsed)
                part = logic.participant(parsed, row["puuid"]) or {}
                s["items"] = [str(part[k]) for k in ITEM_KEYS[:6] if part.get(k)]
                s["trinket"] = str(part["item6"]) if part.get("item6") else None
                self.games.append({"user_id": row["user_id"], "match_id": row["match_id"], "s": s,
                                   "puuid": row["puuid"]})
        self.per_user: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for g in self.games:
            self.per_user[g["user_id"]].append(g)
        self._load_match_groups()
        self.wanted: list[tuple[str, str]] = []
        #: banque d'infobulles de champions de la page ; ``use_bank`` l'active pour tous les ``champ()`` de la requête
        self.bank: dict[str, str] = {}
        self.use_bank = False
        self.live_count = 0
        try:  # pastille « En direct » de la navigation : parties du cache avec au moins un membre visible
            cache = m.live_cache
            await cache.load(m.repo, self.now)
            mine = {r["puuid"] for r in self.visible_accounts}
            self.live_count = sum(1 for g in cache.active(self.now) if any(p.get("u") in mine for p in g.get("pl") or []))
        except Exception:  # noqa: BLE001
            self.live_count = 0
        return self

    def _load_match_groups(self) -> None:
        """Parties regroupées : tous les membres visibles présents (puuid des participants en base), un par membre."""
        owner = {r["puuid"]: r["user_id"] for r in self.visible_accounts if r["user_id"] in self.by_uid}
        entries: list[dict[str, Any]] = list(self.games)
        have = {(g["match_id"], g["puuid"]) for g in self.games}
        for mid, data in self._data.items():
            for p in (data.get("info") or {}).get("participants") or []:
                pz = p.get("puuid")
                if pz in owner and (mid, pz) not in have:
                    s = logic.summarize(data, pz)
                    if s:
                        entries.append({"user_id": owner[pz], "match_id": mid, "s": s, "puuid": pz})
        self.match_groups = community.group_matches(entries, profiles=self.profiles)
        self.group_of = {g["match_id"]: g for g in self.match_groups}

    def warm(self) -> None:
        """Programme en fond les images manquantes demandées par la page (jamais bloquant)."""
        images = getattr(self.module, "images", None)
        if images is not None and self.wanted:
            images.schedule(self.wanted)

    def dd_ids(self) -> set[str]:
        ids = getattr(self, "_dd_ids", None)
        if ids is None:
            ids = self._dd_ids = {str(c.get("id")) for c in (getattr(self.module.dd, "champions", None) or {}).values() if c.get("id")}
        return ids

    def dd_has_champion(self, cid: str) -> bool:
        """Le champion existe dans Data Dragon (id exact, ex. « MonkeyKing ») : sa fiche existe, même jamais jouée."""
        return bool(cid) and bool(ICON_NAME.match(cid)) and cid in self.dd_ids()

    def icon_cached(self, kind: str, name: Any) -> str | None:
        """Comme ``icon`` mais sans mise en file : l'appelant plafonne lui-même le préchargement."""
        name = str(name or "")
        if name and icon_file(self.dir, kind, name):
            return f"{BASE}/icone/{kind}/{name}.{assets.KINDS[kind]}?v={ICON_REV}"
        return None

    def champ_id(self, s: dict[str, Any]) -> str:
        c = (getattr(self.module.dd, "champions", None) or {}).get(str(s.get("champion_id")))
        return (c or {}).get("id") or str(s.get("champion") or "")

    def art(self, kind: str, s: dict[str, Any]) -> str | None:
        """Splash ou illustration « loading » d'un champion joué (téléchargée à la demande)."""
        return self.icon(kind, self.champ_id(s))

    # --- présentation ------------------------------------------------------------------------------
    def icon(self, kind: str, name: Any) -> str | None:
        name = str(name or "")
        if not name:
            return None
        if icon_file(self.dir, kind, name):
            return f"{BASE}/icone/{kind}/{name}.{assets.KINDS[kind]}?v={ICON_REV}"
        self.wanted.append((kind, name))
        return None

    def champ(self, s: dict[str, Any], bank: dict[str, str] | None = None, key: str | None = None, **extra: Any) -> dict[str, Any]:
        """Champion affichable. Avec ``bank`` : l'infobulle (nom FR, titre, classes ; ``extra`` = role, level, kda)
        est rangée dans la banque de la page et sa clé renvoyée dans ``tip``."""
        s = dict(s)
        if not s.get("champion_id") and s.get("champion"):  # rangée sans identifiant numérique (ex. builds) : le retrouver par le nom
            wanted = str(s["champion"]).lower()
            for k, c in (getattr(self.module.dd, "champions", None) or {}).items():
                if wanted in (str(c.get("id", "")).lower(), str(c.get("name", "")).lower()):
                    s["champion_id"] = k
                    break
        name = self.module.dd.champion_name(s.get("champion_id"), s.get("champion"))
        cid = self.champ_id(s)
        known = getattr(self, "page_champs", None)  # fiches avec données communautaires ; toute fiche Data Dragon existe aussi ; None = inconnu
        out = {"name": name, "icon": self.icon("champion", cid), "letter": name[:1].upper(),
               "url": f"{BASE}/champion/{cid}" if ICON_NAME.match(cid or "") and (known is None or cid in known or self.dd_has_champion(cid)) else None, "tip": None}
        if bank is None and getattr(self, "use_bank", False):
            bank = self.bank
        if bank is not None:
            try:
                html = tips.champion_tip(tips.champs_of(self.module.dd), s.get("champion_id"), name, out["icon"], **extra)
            except Exception:  # noqa: BLE001 — une infobulle ne doit jamais casser la page
                html = ""
            if html:
                k = key or (f"c{s['champion_id']}" if s.get("champion_id") else f"cn{cid}" if ICON_NAME.match(cid or "") else f"cn{len(bank)}")
                bank.setdefault(k, html)
                out["tip"] = k
        return out

    async def rows(self) -> list[dict[str, Any]]:
        """Lignes d'analyse (membres visibles seulement, remakes exclus), avec cache mémoire court.

        Les parties détaillées déjà stockées enrichissent les lignes (runes, objectifs) ; aucun chargement Riot."""
        m = self.module
        key = (current_locale(), hash(frozenset((g["puuid"], g["match_id"]) for g in self.games)))
        cached = getattr(m, "_analytics_cache", None)
        if cached and cached[0] == key and time.monotonic() - cached[1] < ANALYTICS_TTL:
            return cached[2]
        wanted = {g["puuid"] for g in self.games}
        full: dict[str, dict[str, Any]] = {}
        for d in await m.repo.full_many(list(self._data)):
            mid = (d.get("metadata") or {}).get("matchId")
            slim = analytics.slim_full(d, wanted)
            if mid and slim and mid in self._data:
                full[mid] = slim
        rows = analytics.build_rows(self.games, self._data, full)
        m._analytics_cache = (key, time.monotonic(), rows)
        return rows

    def player(self, uid: str) -> dict[str, Any]:
        r = self.by_uid[uid]
        name = r.get("display_name") or r.get("game_name") or _("Joueur")
        return {"name": name, "riot_id": logic.format_riot_id(r.get("game_name"), r.get("tag_line")),
                "url": f"{BASE}/joueur/{self.slugs[uid]}" if self.profiles else None,
                "icon": self.icon("profileicon", r.get("profile_icon")) if r.get("profile_icon") is not None else None,
                "letter": name[:1].upper(), "level": r.get("summoner_level") or None}

    def _spells_runes(self, g: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int | None]:
        """Sorts d'invocateur, runes (clé + arbre secondaire) et niveau du champion pour une partie résumée."""
        part = logic.participant(self._data.get(g.get("match_id")) or {}, g.get("puuid")) or {}
        try:
            spells = [{"name": x["name"], "icon": x["icon"]} for x in matchview._spells(self, part)]
            runes = [{"name": x["name"], "icon": x["icon"], "title": x["title"]} for x in matchview._runes(self, part)]
        except Exception:  # noqa: BLE001 — donnée ancienne ou incomplète : on n'affiche simplement pas les sorts
            spells, runes = [], []
        return spells, runes, part.get("champLevel") or None

    def _tips(self) -> Any:
        try:
            td = tips.of(self.module.dd)
            return td if td.items else None
        except Exception:  # noqa: BLE001
            return None

    def game(self, g: dict[str, Any]) -> dict[str, Any]:
        s = g["s"]
        spells, runes, level = self._spells_runes(g)
        return {**s, "spells": spells, "runes": runes, "level": level, "champ": self.champ(s), "when": logic.ago(s["end_ts"], self.now),
                "cs_txt": logic.fmt_num(s["cs_per_min"], 1), "kda_txt": _("KDA parfait") if s["kda"] is None else f"{logic.fmt_num(s['kda'], 2)} KDA",
                "state": "remake" if s["remake"] else ("win" if s["win"] else "loss"),
                "item_icons": [self.icon("item", i) for i in s.get("items") or []],
                "item_names": [tips.item_name(self._tips(), i) for i in s.get("items") or []],
                "trinket_icon": self.icon("item", s["trinket"]) if s.get("trinket") else None}

    def fmt(self, t: dict[str, Any]) -> dict[str, Any]:
        t = dict(t)
        t["kda_txt"] = logic.fmt_num(t["kda"], 2) if t.get("kda") is not None else "—"
        t["cs_txt"] = logic.fmt_num(t["cs_per_min"], 1) if t.get("cs_per_min") is not None else "—"
        return t


async def _feats(site: Site, uid: str | None, limit: int, puuid: str | None = None) -> list[dict[str, Any]]:
    out = []
    for r in await site.module.repo.recent_feats(uid, limit * 3 + 20, puuid=puuid):
        if r["user_id"] not in site.by_uid or r.get("puuid") in site.hidden_puuids:
            continue
        emoji, label, legendary = logic.FEATS.get(r["feat"], ("•", r["feat"], False))
        out.append({"who": site.player(r["user_id"]), "emoji": emoji, "label": label, "legendary": legendary,
                    "detail": r.get("detail") or "", "when": logic.ago(r["ts"], site.now)})
        if len(out) >= limit:
            break
    return out


def _leaderboard(site: Site) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    ranked, unranked = logic.leaderboard(logic.member_rows(site.visible_accounts,
                                                           str(site.cfg.get("leaderboard_source") or "main")))
    for r in ranked + unranked:
        r["p"] = site.player(r["user_id"])
        r["form"] = community.recent_form(site.per_user.get(r["user_id"], []))
        r["apex"] = (r.get("solo_tier") or "") in logic.APEX
    return ranked, unranked


def _trends(site: Site, history: list[dict[str, Any]], ranked: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Tendance de chaque joueur classé : courbe de LP (historique en base) sinon courbe des derniers résultats.
    Aucune donnée nouvelle : tout vient de la base locale."""
    per: dict[str, dict[str, float]] = {}
    for p in history:
        v = progress.point_value(p)
        if p.get("queue") == "solo" and v is not None:
            per.setdefault(str(p["user_id"]), {})[p["date"]] = v
    out = {}
    for r in ranked:
        uid = r["user_id"]
        pts = [v for _, v in sorted(per.get(str(uid), {}).items())]
        kind, label = "lp", _("Évolution des LP sur 30 jours")
        if len(pts) < 2:
            walk, tot = [0], 0
            for w in r.get("form") or []:
                tot += 1 if w else -1
                walk.append(tot)
            pts, kind, label = walk, "form", _("Tendance des derniers résultats")
        delta = pts[-1] - pts[0] if len(pts) > 1 else 0
        out[uid] = {"svg": progress.sparkline_svg(pts, 104, 32, label), "delta": round(delta), "kind": kind,
                    "dir": "up" if delta > 0 else ("dn" if delta < 0 else "flat")}
    return out


def _community_stats(site: Site) -> dict[str, Any]:
    """Chiffres clés de la communauté (parties suivies, hors remakes)."""
    gs = [g for g in site.games if not g["s"].get("remake")]
    if not gs:
        return {}
    wins = sum(1 for g in gs if g["s"].get("win"))
    k = sum(g["s"].get("kills") or 0 for g in gs)
    d = sum(g["s"].get("deaths") or 0 for g in gs)
    a = sum(g["s"].get("assists") or 0 for g in gs)
    return {"winrate": round(100 * wins / len(gs)), "kills": k, "kda": logic.fmt_num((k + a) / d, 2) if d else _("parfait"),
            "games": len(gs)}


def _records(site: Site) -> list[dict[str, Any]]:
    rec = community.records(site.games)
    spec = [("kda", _("Plus gros KDA"), "⚔️", lambda v: logic.fmt_num(v, 2)),
            ("kills", _("Plus de kills"), "🗡️", lambda v: str(v)),
            ("streak", _("Plus longue série"), "📈", lambda v: _("%(v)s victoire%(v_2)s", v=v, v_2='s' if v > 1 else '')),
            ("pentas", _("Plus de pentas"), "🏆", lambda v: str(v))]
    out = []
    for key, title, emoji, f in spec:
        r = rec.get(key)
        item = {"title": title, "emoji": emoji, "value": None}
        if r:
            item.update(value=f(r["value"]), who=site.player(r["user_id"]))
            if r["game"]:
                s = r["game"]["s"]
                item["champ"] = site.champ(s)
                item["detail"] = (f"{site.champ(s)['name']} · {s['kills']}/{s['deaths']}/{s['assists']} · "
                                  f"{logic.ago(s['end_ts'], site.now)}")
        out.append(item)
    return out


def _champions(site: Site, games: list[dict[str, Any]], top: int = 3) -> list[dict[str, Any]]:
    out = []
    for c in community.by_champion(games):
        c = site.fmt(c)
        s = {"champion_id": c["champion_id"], "champion": c["champion"]}
        c["champ"] = site.champ(s)
        c["best"] = [{**site.fmt(p), "p": site.player(p["user_id"])} for p in c["players"][:top]]
        out.append(c)
    return out


async def _league(site: Site) -> dict[str, Any]:
    """Ligue interne pour la page publique : membres masqués exclus, jamais d'identifiant Discord."""
    m = site.module
    hidden = await m.repo.hidden_ids()

    def person(uid: str, name: str) -> dict[str, Any]:
        if uid in site.by_uid:
            return site.player(uid)
        name = name or _("Joueur")
        return {"name": name, "url": None, "icon": None, "letter": name[:1].upper()}

    rows = [dict(r, p=person(r["user_id"], r["name"])) for r in await m.league_standings()
            if r["user_id"] not in hidden]
    for i, r in enumerate(rows, start=1):
        r["pos"] = i
    matches = []
    for x in await m.recent_custom_matches(12):
        if x["status"] != "done":
            continue
        teams = {t: [{"p": person(p["user_id"], p["name"]), "delta": None if p.get("delta") is None else round(p["delta"])}
                     for p in x[t] if p["user_id"] not in hidden] for t in elo.TEAMS}
        matches.append({"id": x["id"], "winner": x["winner"], "when": logic.ago(x.get("decided_at"), site.now),
                        **teams})
    seasons = []
    for s in await m.seasons():
        top = [dict(r, p=person(r["user_id"], r.get("name", ""))) for r in s["standings"]
               if r["user_id"] not in hidden][:3]
        seasons.append({"label": s["label"], "top": top})
    season = await m.active_season()
    return {"standings": rows, "matches": matches, "seasons": seasons, "label": elo.season_label(season)}


async def _progressions(site: Site, limit: int = 5) -> list[dict[str, Any]]:
    """Plus grosses progressions solo/duo des 7 derniers jours (membres visibles)."""
    today = site.module.today(site.now)
    since = (datetime.fromisoformat(today) - timedelta(days=30)).date().isoformat()
    out = []
    front = {r["puuid"] for r in site.accounts}
    history = [p for p in await site.module.repo.rank_history(None, since, all_accounts=True)
               if p.get("puuid") in front]
    for d in progress.progressions(history, today):
        if d["user_id"] not in site.by_uid:
            continue
        t = d["to"]
        out.append({"p": site.player(d["user_id"]), "gain": d["gain"], "tier": t["tier"],
                    "label": logic.format_rank(t["tier"], t.get("division")), "lp": t.get("lp") or 0})
        if len(out) >= limit:
            break
    return out


async def _badge_catalog(site: Site) -> list[dict[str, Any]]:
    """Catalogue des badges et détenteurs visibles (meilleur palier par membre)."""
    per: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for r in await site.module.repo.badges():
        if r["user_id"] in site.by_uid and r["badge"] in progress.BY_KEY:
            per[r["badge"]][r["user_id"]].append(r["tier"])
    out = []
    for b in progress.showcase({}):
        holders = [{"p": site.player(uid), "tier": progress.best_tier(t),
                    "tier_label": progress.TIER_LABEL[progress.best_tier(t) or ""]}
                   for uid, t in per.get(b["key"], {}).items()]
        holders.sort(key=lambda h: (-(progress.TIER_NAMES.index(h["tier"]) if h["tier"] else 0), h["p"]["name"].lower()))
        out.append({**b, "holders": holders})
    return out


FEED_PAGE = 10
MODES = {"all": lazy_gettext("Tous les modes"), "solo": lazy_gettext("Classée solo/duo"), "flex": lazy_gettext("Classée flexible"), "normal": lazy_gettext("Normales"),
         "aram": "ARAM", "other": lazy_gettext("Autres")}
RESULTS = {"all": lazy_gettext("Tous"), "win": lazy_gettext("Victoires"), "loss": lazy_gettext("Défaites")}
CHAMP_OK = re.compile(r"^[A-Za-z0-9' .&_-]{1,40}$")


def mode_of(queue_id: Any) -> str:
    q = queue_id if isinstance(queue_id, int) else -1
    if q == 420:
        return "solo"
    if q == 440:
        return "flex"
    if q in (400, 430, 490):
        return "normal"
    if q in (450, 2400):
        return "aram"
    return "other"


def filter_games(games: list[dict[str, Any]], mode: str, champ: str, result: str) -> list[dict[str, Any]]:
    out = []
    for g in games:
        s = g["s"]
        if mode != "all" and mode_of(s.get("queue_id")) != mode:
            continue
        if champ and str(s.get("champion")) != champ:
            continue
        if result == "win" and not (s["win"] and not s["remake"]):
            continue
        if result == "loss" and (s["win"] or s["remake"]):
            continue
        out.append(g)
    return out


def _member_line(site: Site, e: dict[str, Any]) -> dict[str, Any]:
    s = e["s"]
    return {"p": site.player(e["user_id"]), "champ": site.champ(s), "kills": s["kills"], "deaths": s["deaths"],
            "assists": s["assists"], "kda_txt": _("KDA parfait") if s["kda"] is None else f"{logic.fmt_num(s['kda'], 2)} KDA",
            "cs": s["cs"], "kp": s.get("kill_participation"), "cs_txt": logic.fmt_num(s["cs_per_min"], 1),
            "state": "remake" if s["remake"] else ("win" if s["win"] else "loss"), "result": s["result"],
            **{k: v for k, v in site.game(e).items() if k in ("spells", "runes", "level", "item_icons", "item_names", "trinket_icon")}}


def _feed(site: Site, page: int) -> tuple[list[dict[str, Any]], int]:
    """Parties récentes des membres visibles : UNE carte par partie, tous les membres présents listés."""
    rows = site.match_groups
    pages = max(1, -(-len(rows) // FEED_PAGE))
    page = min(max(page, 1), pages)
    out = []
    for grp in rows[(page - 1) * FEED_PAGE:page * FEED_PAGE]:
        lead = grp["members"][0]
        g = site.game(lead)
        g["p"] = site.player(lead["user_id"])
        g["others"] = [site.player(x["user_id"]) for x in grp["members"][1:]]
        g["members"] = [_member_line(site, x) for x in grp["members"]]
        g["kind"] = grp["kind"]
        g["badge"] = {"allies": _("Partie entre amis"), "duel": _("Duel entre amis")}.get(grp["kind"])
        g["match_id"] = lead["match_id"]
        g["url"] = f"{BASE}/partie/{lead['match_id']}"
        out.append(g)
    return out, pages


async def _last_evening(site: Site) -> dict[str, Any] | None:
    """Dernière soirée de la communauté (carte résumée) ; jamais d'erreur visible sur l'accueil."""
    try:
        built = await soirees.load(site)
        return soirees.card(site, built[0]) if built else None
    except Exception:  # noqa: BLE001
        log.exception("lol : dernière soirée")
        return None


async def _week_brief(site: Site) -> dict[str, Any] | None:
    """Bloc « Cette semaine » de l'accueil (semaine courante, sinon la dernière avec parties) ; jamais d'erreur visible."""
    try:
        res = await weekly.load(site)
        W = res["W"]
        if W is None:
            return None
        v = weekly.view(site, W)
        return {"key": v["key"], "label": v["label"], "title": v["title"], "n": v["n"], "wins": v["wins"], "losses": v["losses"],
                "winrate": v["winrate"], "mvp": v["mvp"]["p"]["name"] if v["mvp"] else None, "url": v["url"], "play": v["play_text"],
                "cmp": v["cmp"]}
    except Exception:  # noqa: BLE001
        log.exception("lol : bloc de la semaine")
        return None


def _evening_qs(member: str, period: str, page: int) -> str:
    q = [f"{k}={v}" for k, v in (("m", member), ("p", period), ("page", page if page > 1 else "")) if v]
    return f"{BASE}/soirees" + (("?" + "&".join(q)) if q else "")


def _mates_of(site: Site, uid: str, match_id: str) -> list[str]:
    """Noms des autres membres présents dans la partie (pour « avec X, Y » sur la fiche)."""
    grp = getattr(site, "group_of", {}).get(match_id)
    if not grp:
        return []
    return [site.player(x["user_id"])["name"] for x in grp["members"] if x["user_id"] != uid]


def _guild_name(module: "LolModule") -> str:
    return module.core.community_name


CHAMP_SORTS = {"parties": lazy_gettext("Parties"), "winrate": "Winrate", "kda": "KDA", "nom": "Champion"}
SEARCH_MAX = 40


def sort_champions(champs: list[dict[str, Any]], tri: str) -> list[dict[str, Any]]:
    """Tri validé du tableau des champions (parties, winrate, kda décroissants ; nom croissant)."""
    keys = {"parties": lambda c: (-c["games"], -(c["winrate"] or 0), c["champ"]["name"].lower()),
            "winrate": lambda c: (-(c["winrate"] or 0), -c["games"], c["champ"]["name"].lower()),
            "kda": lambda c: (-(c["kda"] or 0), -c["games"], c["champ"]["name"].lower()),
            "nom": lambda c: (c["champ"]["name"].lower(), -c["games"])}
    return sorted(champs, key=keys.get(tri, keys["parties"]))


def find_players(site: Site, q: str) -> dict[str, Any]:
    """Recherche de joueur parmi les membres visibles : slug exact (ou pseudo exact unique) → fiche, sinon suggestions."""
    out: dict[str, Any] = {"exact": None, "partial": []}
    low = q.lower()
    if not low or not site.profiles:
        return out
    wanted = community.slugify(q)
    exact, partial = [], []
    for uid, slug in site.slugs.items():
        r = site.by_uid[uid]
        names = {str(x).lower() for x in (r.get("display_name"), r.get("game_name"),
                                          logic.format_riot_id(r.get("game_name"), r.get("tag_line"))) if x}
        if slug == wanted or low in names:
            exact.append(uid)
        elif any(low in n for n in names):
            partial.append(uid)
    if len(exact) == 1:
        out["exact"] = site.slugs[exact[0]]
        return out
    out["partial"] = [site.player(u) for u in (exact + partial)[:12]]
    return out


async def _rotation(site: Site) -> dict[str, Any]:
    """Rotation gratuite : dernière rotation connue et historique (base seulement, aucun appel Riot)."""
    from . import news
    m = site.module
    hist = await m.rotation_history(12)
    comm = await m.community_champions()
    cur = None
    if hist:
        h = hist[0]
        cur = {"label": h["label"], "key": h["week"],
               "view": news.rotation_view({"regular": h["regular"], "newbies": h["newbies"], "level": h["level"]},
                                          m.dd, comm)}
    past = [{"label": h["label"], "view": news.rotation_view(h, m.dd)} for h in hist[1:]]
    return {"on": bool(site.cfg.get("rotation_enabled", True)), "current": cur, "history": past}


_NUM = re.compile(r"-?\d+(?:[.,]\d+)?")
_LOWER_BETTER = re.compile(r"recharge|co[uû]t", re.I)  # i18n: ok (motif, clé ou journal)


def diff_line(text: Any) -> dict[str, Any]:
    """« PV 600 → 620 » → libellé, valeurs et sens pour l'affichage : buff (up), nerf (dn) ou neutre (flat).

    Pure présentation : une recharge ou un coût qui baisse est un buff. Une ligne sans flèche reste neutre."""
    raw = str(text)
    left, sep, right = raw.partition(" → ")
    if not sep:
        return {"text": raw, "label": raw, "old": "", "new": "", "dir": "flat"}
    label, _, old = left.rpartition(" ")
    new, _, unit = right.partition(" ")
    a, b = _NUM.search(old), _NUM.search(new)
    way = "flat"
    if a and b:
        x, y = float(a.group().replace(",", ".")), float(b.group().replace(",", "."))
        if x != y:
            way = "up" if (y < x) == bool(_LOWER_BETTER.search(label)) else "dn"
    return {"text": raw, "label": label or raw, "old": old, "new": new, "unit": unit, "dir": way}


def _with_diffs(c: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    return dict(c, diffs=[diff_line(x) for k in keys for x in (c.get(k) or [])])


async def _patch(site: Site) -> dict[str, Any]:
    p = await site.module.patch_view(site.now)
    if p:  # lignes lisibles (buff / nerf) ajoutées pour l'affichage ; les données d'origine restent intactes
        p = dict(p)
        p["yours"] = [_with_diffs(c, ("stats", "spells")) for c in p.get("yours") or []]
        dch = getattr(site.module.dd, "champions", None) or {}
        by_key = {str(k): str(c.get("id") or "") for k, c in dch.items()}
        by_name = {str(c.get("name") or ""): str(c.get("id") or "") for c in dch.values()}

        def link(c: dict[str, Any]) -> dict[str, Any]:  # lien vers la fiche du champion (clé numérique, sinon nom)
            cid = by_key.get(str(c.get("key"))) or by_name.get(str(c.get("name"))) or ""
            return dict(c, url=f"{BASE}/champion/{cid}" if ICON_NAME.match(cid) else None)
        p["yours"] = [link(c) for c in p["yours"]]
        sm = p.get("summary")
        if sm:
            ch, it = sm.get("champions") or {}, sm.get("items") or {}
            p["summary"] = dict(sm, champions=dict(ch, changed=[link(_with_diffs(c, ("stats", "spells"))) for c in ch.get("changed") or []]),
                                items=dict(it, changed=[_with_diffs(c, ("lines",)) for c in it.get("changed") or []]))
    return {"on": bool(site.cfg.get("patch_enabled", True)), "patch": p}


async def _champ_flags(site: Site, champ: dict[str, Any], cid: str) -> dict[str, Any]:
    """Badges de la fiche : « En rotation gratuite » (dernière rotation en base, moins de 9 jours) et « Modifié au dernier
    patch » (résumé du dernier patch déjà enregistré). Base seulement : aucun appel Riot, aucun téléchargement."""
    m = site.module
    key = next((str(k) for k, c in (getattr(m.dd, "champions", None) or {}).items() if c.get("id") == cid), "")
    out: dict[str, Any] = {"rotation": None, "patch": None}
    if not key:
        return out
    if site.cfg.get("rotation_enabled", True):
        hist = await m.rotation_history(1)
        if hist:
            h = hist[0]
            reg, new = {str(x) for x in h["regular"]}, {str(x) for x in h["newbies"]}
            if key in reg | new and site.now - float(h.get("start_ts") or 0) < 9 * 86400:
                out["rotation"] = {"label": h["label"], "newbies": key in new and key not in reg}
    if site.cfg.get("patch_enabled", True):
        p = await m.patch_latest()
        ch = ((p or {}).get("summary") or {}).get("champions") or {}
        short = (p or {}).get("short") or ""
        hit = next((c for c in ch.get("changed") or [] if str(c.get("key")) == key), None)
        if hit:
            hit = _with_diffs(hit, ("stats", "spells"))
            ds = hit["diffs"]
            ns = len(hit.get("stats") or [])
            groups = [{"title": t, "diffs": g} for t, g in ((_("Statistiques"), ds[:ns]), (_("Compétences"), ds[ns:])) if g]
            out["patch"] = {"version": short, "diffs": ds[:4], "more": max(0, len(ds) - 4), "new": False, "groups": groups,
                            "total": len(ds)}
        elif champ.get("name") in (ch.get("new") or []):
            out["patch"] = {"version": short, "diffs": [], "more": 0, "new": True, "groups": [], "total": 0}
    return out


async def _week_flags(site: Site) -> tuple[set[str], dict[str, int], set[str], str]:
    """(clés en rotation gratuite cette semaine, clé → nb de modifications du dernier patch, nouveaux champions, patch).
    Base seulement (mêmes règles que la fiche) : aucun appel Riot, aucun téléchargement ; jamais bloquant."""
    m = site.module
    free: set[str] = set()
    patched: dict[str, int] = {}
    new: set[str] = set()
    short = ""
    try:
        if site.cfg.get("rotation_enabled", True):
            hist = await m.rotation_history(1)
            if hist and site.now - float(hist[0].get("start_ts") or 0) < 9 * 86400:
                free = {str(x) for x in list(hist[0]["regular"]) + list(hist[0]["newbies"])}
        if site.cfg.get("patch_enabled", True):
            p = await m.patch_latest()
            ch = ((p or {}).get("summary") or {}).get("champions") or {}
            short = (p or {}).get("short") or ""
            patched = {str(c.get("key")): len(c.get("stats") or []) + len(c.get("spells") or []) for c in ch.get("changed") or []}
            new = {str(n) for n in ch.get("new") or []}
    except Exception:  # noqa: BLE001 — badges facultatifs
        logging.getLogger("discordiabot.lol").warning(  # i18n: ok
                "lol : badges de la liste des champions indisponibles", exc_info=True)  # i18n: ok  # i18n: ok (motif, clé ou journal)
    return free, patched, new, short


def _dd_data(site: Site) -> tuple[dict[str, Any], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """(champions Data Dragon, fiches Riot en cache, données d'infobulle) : cache disque seulement."""
    dd = site.module.dd
    full = champdata.of(dd)
    try:
        full.schedule_refresh()  # tâche de fond, jamais bloquant
    except Exception:  # noqa: BLE001
        pass
    full.ensure()
    tp = tips.champs_of(dd)
    tp.ensure()
    return getattr(dd, "champions", None) or {}, full.champs, tp.champs


async def _champ_list(site: Site, params: Any) -> dict[str, Any]:
    """Liste des champions : une ligne par champion Data Dragon, filtres/tri validés (voir ``champlist``)."""
    dd_champs, full, tp = _dd_data(site)
    stats = _champions(site, site.games, top=1)
    played = {c["champ"]["name"]: c for c in stats}
    free, patched, new, short = await _week_flags(site)
    rows = champlist.build_rows(dd_champs, full, tp, played, free, patched, new, lambda cid: site.icon("champion", cid), BASE,
                                lambda cid: bool(ICON_NAME.match(cid)))
    res_opts = champlist.resources(rows)
    st = champlist.parse(params, {r["key"] for r in res_opts})
    ordered = champlist.order(rows, st)
    for r in ordered:
        r["on"] = champlist.matches(r, st)
    most = sorted(stats, key=lambda c: (-c["games"], -(c["winrate"] or 0), c["champ"]["name"].lower()))
    for c in most[:1]:
        c["art"] = site.art("loading", c)
    return {"rows": ordered, "n": sum(1 for r in ordered if r["on"]), "total": len(ordered), "st": st, "res": res_opts,
            "classes": champlist.CLASSES, "diffs": champlist.DIFFS, "filters": champlist.FILTERS, "sorts": champlist.SORTS,
            "desc": champlist.direction(st), "href": lambda **kw: champlist.qs(st, **kw), "most": most[:5],
            "free": [r for r in sorted(rows, key=lambda r: r["nrm"]) if r["free"]],
            "patched": [r for r in sorted(rows, key=lambda r: r["nrm"]) if r["patched"]], "patch_short": short,
            "games_total": len({g["match_id"] for g in site.games}), "played_n": len(stats), "art": most[0].get("art") if most else None,
            "has_stats": any(r["hp"] for r in rows), "active": any(st[k] != champlist.DEFAULTS[k] for k in ("classe", "ressource", "difficulte", "filtre", "q"))}


def _resolve_champ(site: Site, raw: str) -> tuple[str | None, str]:
    """Champion Data Dragon demandé (id exact, id sans casse ou nom, insensible aux accents) → (id, texte saisi)."""
    raw = " ".join((raw or "").split())[:champlist.SEARCH_MAX]
    if not raw:
        return None, ""
    want = champlist.norm(raw)
    for c in (getattr(site.module.dd, "champions", None) or {}).values():
        cid = str(c.get("id") or "")
        if ICON_NAME.match(cid) and (raw == cid or want in (champlist.norm(cid), champlist.norm(c.get("name")))):
            return cid, raw
    return None, raw


async def _compare(site: Site, a_raw: str, b_raw: str, niveau: Any) -> dict[str, Any]:
    """Comparateur de deux champions : en-têtes, statistiques au niveau choisi (formules de ``champdata``, comme la fiche),
    compétences au rang maximal, comparaison communautaire et duel direct (effectif minimal ``analytics.MIN_DUEL``).
    Base et cache disque seulement : aucun appel Riot, aucun téléchargement à l'affichage."""
    dd = site.module.dd
    level = champlist.level_of(niveau)
    names = sorted(((str(c.get("id")), str(c.get("name") or c.get("id"))) for c in (getattr(dd, "champions", None) or {}).values()
                    if ICON_NAME.match(str(c.get("id") or ""))), key=lambda x: champlist.norm(x[1]))
    out: dict[str, Any] = {"level": level, "names": names, "sides": [], "unknown": [], "ready": False, "raw": [a_raw, b_raw],
                           "stats": [], "conf": [], "skills": [], "comm": None, "duel": None, "missing_riot": False, "suggest": []}
    ids = []
    for raw in (a_raw, b_raw):
        cid, text = _resolve_champ(site, raw)
        if text and not cid:
            out["unknown"].append(text)
        ids.append(cid)
    rows = await site.rows() if all(ids) else []
    views, wanted = [], []
    for cid in ids:
        if not cid:
            views.append(None)
            continue
        champ = site.champ({"champion": cid})
        riot = statsview.riot_view(site, cid, champ["name"])
        wanted += riot.get("missing") or []
        views.append({"cid": cid, "champ": champ, "splash": site.icon("splash", cid), "riot": riot,
                      "c": riot.get("c") if riot.get("state") == "ready" else None,
                      "tags": riot.get("tags") or [], "mine": statsview.champion_rows(site, rows, cid) if rows else []})
    out["sides"] = views
    if not any(ids):  # comparaisons suggérées : les champions les plus joués par la communauté, deux à deux
        top = [c["champ"] for c in sorted(_champions(site, site.games, top=0), key=lambda c: -c["games"])[:4] if c["champ"].get("url")]
        cid_of = lambda c: c["url"].rsplit("/", 1)[-1]  # noqa: E731
        out["suggest"] = [(cid_of(x), cid_of(y), x["name"], y["name"]) for x, y in zip(top[0::2], top[1::2])]
    images = getattr(site.module, "images", None)
    if wanted and images is not None:
        images.schedule_capped(wanted[:statsview.IMG_CAP * 2], statsview.IMG_CAP)
    if not all(views):
        return out
    va, vb = views
    if not (va["c"] and vb["c"]):
        out["missing_riot"] = True
        return out
    out["ready"] = True
    out["stats"] = champlist.compare_stats(va["c"], vb["c"], level)
    out["conf"] = champlist.calc_config(out["stats"])
    sa, sb = statsview.skills_view(va["riot"]), statsview.skills_view(vb["riot"])
    for x, y in zip(sa, sb):
        out["skills"].append({"slot": x["slot"], "a": dict(x, **champlist.max_rank(x)), "b": dict(y, **champlist.max_rank(y))})
    for v in views:
        v["sum"] = statsview._fmt(analytics.summary(v["mine"]))
    if va["sum"]["games"] and vb["sum"]["games"]:
        lines = []
        for lab, key, dec in ((_("Parties"), "games", 0), ("Winrate", "winrate", 0), ("KDA", "kda", 2), ("CS/min", "cs_min", 1)):
            xa, xb = va["sum"].get(key), vb["sum"].get(key)
            best = "" if xa is None or xb is None or xa == xb else ("a" if xa > xb else "b")
            ta = {"games": str(xa), "winrate": f"{xa} %", "kda": va["sum"]["kda_txt"], "cs_min": va["sum"]["cs_txt"]}[key]
            tb = {"games": str(xb), "winrate": f"{xb} %", "kda": vb["sum"]["kda_txt"], "cs_min": vb["sum"]["cs_txt"]}[key]
            lines.append({"label": lab, "a": ta, "b": tb, "best": best if key != "games" else ""})
        out["comm"] = {"lines": lines, "low": min(va["sum"]["games"], vb["sum"]["games"]) < 10}
        key_of = lambda cid: next((str(k) for k, c in (getattr(dd, "champions", None) or {}).items() if c.get("id") == cid), "")  # noqa: E731
        ka, kb = key_of(va["cid"]), key_of(vb["cid"])
        face = lambda mine, k, nm: [r for r in mine if r.get("opp") and (str(r["opp"][0]) == k or r["opp"][1] == nm)]  # noqa: E731
        fa, fb = face(va["mine"], kb, vb["champ"]["name"]), face(vb["mine"], ka, va["champ"]["name"])
        wa, wb = analytics.wl(fa), analytics.wl(fb)
        total = wa["games"] + wb["games"]
        a_wins = wa["wins"] + (wb["games"] - wb["wins"])
        out["duel"] = {"n": total, "min": analytics.MIN_DUEL, "ok": total >= analytics.MIN_DUEL, "a_wins": a_wins, "b_wins": total - a_wins,
                       "a_pct": analytics.pct(a_wins, total) if total else None, "b_pct": analytics.pct(total - a_wins, total) if total else None}
    return out


def _countdown(ts: float, now: float) -> dict[str, Any]:
    """Temps restant décomposé (jours, heures, minutes) pour le compte à rebours affiché ; `past` si déjà passé."""
    s = max(int(ts - now), 0)
    d, rest = divmod(s, 86400)
    h, rest = divmod(rest, 3600)
    return {"d": d, "h": h, "m": rest // 60, "past": ts <= now}


async def _clash(site: Site) -> dict[str, Any]:
    from . import news
    m = site.module
    weekends = await m.clash_weekends(site.now)
    out: list[dict[str, Any]] = []
    for i, w in enumerate(weekends[:3]):
        item = {"name": w["name"], "reg_ts": w["reg_ts"], "start_ts": w["start_ts"],
                "reg": news.when(w["reg_ts"]), "start": news.when(w["start_ts"]),
                "start_in": _countdown(w["start_ts"], site.now), "reg_in": _countdown(w["reg_ts"], site.now),
                "days": [{"n": d["n"], "start": news.when(d["start_ts"]), "reg": news.when(d["reg_ts"]),
                          "start_in": _countdown(d["start_ts"], site.now)} for d in w["days"]], "teams": [], "missing": [], "checked": False}
        if i == 0:
            item["teams"], item["missing"], item["checked"] = await m.clash_members(w["key"])
        out.append(item)
    return {"on": bool(site.cfg.get("clash_enabled", True)), "weekends": out}


async def _challenges(site: Site) -> dict[str, Any]:
    """Défis pour la page publique : lignes persistées, membres masqués exclus, jamais d'identifiant Discord."""
    from .challenges import TIER_EMOJI, TIER_LABEL, remaining_text
    m = site.module
    out: dict[str, Any] = {"on": await m.challenges_on(site.cfg), "week": None, "hall": [], "history": []}
    if not out["on"]:
        return out
    money = await m.economy() is not None
    week = await m.current_week(site.now)
    if week:
        board = await m.challenge_board(week)
        defs = []
        for d in week["defs"]:
            rows = [dict(r, p=site.player(r["user_id"])) for r in board["per_slot"].get(d["slot"], [])
                    if r["user_id"] in site.by_uid]
            defs.append({**d, "tier_label": TIER_LABEL[d["tier"]], "tier_emoji": TIER_EMOJI[d["tier"]],
                         "reward": d["reward"] if money and d["reward"] else 0,
                         "done_n": sum(1 for r in rows if r["done"]),
                         "active_n": sum(1 for r in rows if r["value"] > 0), "leaders": rows[:5]})
        per: dict[str, int] = {}
        for lst in board["per_slot"].values():
            for r in lst:
                if r["done"] and r["user_id"] in site.by_uid:
                    per[r["user_id"]] = per.get(r["user_id"], 0) + 1
        done = sorted(per.items(), key=lambda x: (-x[1], site.player(x[0])["name"].lower()))
        out["week"] = {"label": week["label"], "remaining": remaining_text(week["end_ts"], site.now), "defs": defs,
                       "bonus": week["bonus"] if money and week["bonus"] else 0, "total": len(defs),
                       "done": [{"p": site.player(u), "n": n, "all": n >= len(defs)} for u, n in done]}
    out["hall"] = [dict(h, p=site.player(h["user_id"])) for h in await m.challenge_hall(site.now)
                   if h["user_id"] in site.by_uid][:10]
    out["history"] = [{"label": w["label"], "defs": [{"title": d["title"], "tier": d["tier"], "tier_emoji": TIER_EMOJI[d["tier"]],
                                                      "done": w["done"].get(d["slot"], 0)} for d in w["defs"]],
                       "perfect": w["perfect"]} for w in await m.challenge_history(7)]
    return out


def _season_n(site: Site, uid: str, sel_puuid: str | None = None) -> int:
    """Parties (remakes exclus) de la saison actuelle : compteur de l'onglet « Saison »."""
    lo, hi = season.bounds(season.local(site.now).year)
    return sum(1 for g in site.per_user.get(uid, []) if (not sel_puuid or g["puuid"] == sel_puuid)
               and not g["s"].get("remake") and lo <= (g["s"].get("end_ts") or 0) < hi)


def build_public_router(module: "LolModule") -> APIRouter:
    router = APIRouter()

    def page(request: Request, site: Site, template: str, active: str, **ctx: Any):
        site.warm()
        if site.use_bank:
            try:
                tips.champs_of(module.dd).schedule_refresh()  # données de champions : fond, jamais bloquant
            except Exception:  # noqa: BLE001
                pass
            ctx.setdefault("v", {"bank": site.bank})  # lu par public_tipjs.html
        guild = _guild_name(module)
        seo = og.finish(site, request, ctx.pop("og", None), ctx.get("status_code", 200), guild)
        return render(request, template, guild_name=guild, active=active, seo=seo,
                      profiles=site.profiles, base=BASE, tier_class=TIER_CLASS,
                      live_count=getattr(site, "live_count", 0), **ctx)

    @router.get("")
    async def home(request: Request, p: str = "1"):
        site = await Site(module).load()
        site.use_bank = True  # infobulles de champions (aucun appel réseau : cache disque Data Dragon)
        num = int(p) if p.isdigit() and len(p) < 6 else 1
        feed, feed_pages = _feed(site, num)
        clip_counts = await module.match_clip_counts([g.get("match_id") for g in feed], hidden_uids=site.hidden_ids)
        for g in feed:
            g["clips"] = clip_counts.get(g.get("match_id") or "", 0)
        ranked, unranked = _leaderboard(site)
        champs = _champions(site, site.games)
        hero = site.art("splash", champs[0]) if champs else None
        for c in champs[:8]:
            c["art"] = site.art("splash", c)
        since = (datetime.fromisoformat(module.today(site.now)) - timedelta(days=30)).date().isoformat()
        front = {r["puuid"] for r in site.accounts}
        history = [h for h in await module.repo.rank_history(None, since, all_accounts=True) if h.get("puuid") in front]
        trends = _trends(site, history, ranked)
        last_evening = await _last_evening(site)
        guild = _guild_name(module)
        games_n = len({g["match_id"] for g in site.games})
        home_desc = (_("%(len)s joueurs suivis, %(games_n)s parties analysées : classement, soirées et statistiques de %(guild)s sur League of Legends.", len=len(site.accounts), games_n=games_n, guild=guild)
                     if site.accounts else og.site_description(guild))
        plat = logic.normalize_platform(site.cfg.get("platform"))
        riot_notices = riot_status.loader(module).notices(plat, current_locale())
        apex_cuts = ranks.apex_loader(module).cutoffs(plat)
        return page(request, site, "lol/public.html", "home", og={"title": f"{guild} · League of Legends", "description": home_desc}, trends=trends, last_evening=last_evening, week_brief=await _week_brief(site), comm=_community_stats(site), hero=hero, hero_champ=champs[0]["champ"] if champs else None, enabled=await module.is_enabled(), riot_notices=riot_notices, apex_cutoffs=apex_cuts,
                    total=len(site.accounts), games_total=len({g["match_id"] for g in site.games}),
                    games_7d=len({g["match_id"] for g in site.games if g["s"]["end_ts"] >= site.now - 7 * 86400}),
                    ranked=ranked, unranked=unranked, records=_records(site), feats=await _feats(site, None, 6),
                    champions=champs[:8], climbs=await _progressions(site),
                    feed=feed, feed_pages=feed_pages, feed_page=min(max(num, 1), feed_pages))

    @router.get("/soirees")
    async def evenings_page(request: Request, m: str = "", p: str = "", pg: str = Query("1", alias="page")):
        site = await Site(module).load()
        site.use_bank = False
        built = await soirees.load(site)
        member = m if community.SLUG_OK.match(m or "") and m in site.uid_by_slug else ""
        period = p if p in ("7", "30", "90") else ""
        shown = soirees.filter_evenings(site, built, member, period)
        pages = max(1, -(-len(shown) // soirees.PAGE_SIZE))
        num = min(max(int(pg) if pg.isdigit() and len(pg) < 5 else 1, 1), pages)
        cards = [soirees.card(site, e) for e in shown[(num - 1) * soirees.PAGE_SIZE:num * soirees.PAGE_SIZE]]
        everyone = sorted(({"slug": site.slugs[u], "name": site.player(u)["name"], "n": sum(1 for e in built if u in e["members"])}
                           for u in site.by_uid), key=lambda x: (-x["n"], x["name"].lower()))
        sd = {"cards": cards, "n": len(shown), "total": len(built), "member": member, "period": period, "page": num, "pages": pages,
              "members": [x for x in everyone if x["n"]], "periods": soirees.PERIODS,
              "games": sum(e["n"] for e in built), "wins": sum(e["wins"] for e in built), "losses": sum(e["losses"] for e in built),
              "last": soirees.card(site, built[0]) if built else None,
              "active": bool(member or period), "pages_href": lambda n: _evening_qs(member, period, n),
              "href": lambda **kw: _evening_qs(kw.get("m", member), kw.get("p", period), 1)}
        return page(request, site, "lol/public_evenings.html", "soirees", sd=sd,
                    og={"title": _("Soirées · %(guild_name)s", guild_name=_guild_name(module)),
                        "description": _("%(len)s soirées League of Legends entre amis : bilan victoires/défaites, participants et temps forts.", len=len(built))
                                       if built else _("Soirées League of Legends entre amis : bilan, participants et temps forts.")})

    async def _week_ai(site: Site, W: dict[str, Any]) -> dict[str, Any]:
        """État affichable de la carte « Bilan rédigé par le coach IA » de la semaine (lecture seule, aucun appel à Ollama)."""
        facts, scope, key, spec = await weekly.ai_context(site, W)
        v = await coach.of(module).view(site.cfg, key, scope, insufficient=not W["enough"])
        v["key"] = key
        return v

    @router.get("/semaine")
    async def week_page(request: Request, s: str = ""):
        site = await Site(module).load()
        site.use_bank = False
        if s and not weekly.valid_key(s):
            return page(request, site, "lol/public_404.html", "", status_code=404)
        res = await weekly.load(site, s or None)
        W = res["W"]
        guild = _guild_name(module)
        if W is None:
            if s:
                return page(request, site, "lol/public_404.html", "", status_code=404)
            return page(request, site, "lol/public_week.html", "semaine", w=None, ai=None,
                        og={"title": _("Semaine · %(guild)s", guild=guild), "description": _("Résumé hebdomadaire de la communauté League of Legends : bilan, MVP, progressions et soirées.")})
        v = weekly.view(site, W)
        return page(request, site, "lol/public_week.html", "semaine", w=v, ai=await _week_ai(site, W), is_current=W["key"] == res["cur"],
                    og={"title": f"{v['title']} · {v['label']} · {guild}", "description": og.week_text(v),
                        "image": f"{BASE}/semaine/carte.png?s={W['key']}", "card": True})

    @router.post("/semaine/bilan-ia")
    async def week_ai_generate(request: Request, s: str = ""):
        """Bouton « Générer le bilan IA » : génération en tâche de fond (jamais dans la requête), même verrou, même limite
        horaire et même cache que le coach du joueur. Semaine invalide ou sans parties : 404."""
        site = await Site(module).load()
        if not _same_origin(request, site):
            return Response(_("Requête refusée (origine inattendue)."), status_code=403)
        res = await weekly.load(site, s) if weekly.valid_key(s) else {"W": None}
        W = res["W"]
        if W is None:
            return page(request, site, "lol/public_404.html", "", status_code=404)
        facts, scope, key, spec = await weekly.ai_context(site, W)
        back = RedirectResponse(f"{BASE}/semaine?s={W['key']}#bilan-ia", status_code=303)
        svc = coach.of(module)
        v = await svc.view(site.cfg, key, scope, insufficient=not W["enough"])
        if v["state"] in ("off", "nourl", "pending", "few"):
            return back
        form = await request.form()
        force = str(form.get("force") or "") == "1"
        if v["state"] == "ready" and not (force and v.get("can_regen")):
            return back
        st = coach.ollama.settings(site.cfg)
        if svc.lock.locked():
            svc.last[key] = ("busy", _("Un autre bilan est en cours de génération : réessayez dans un instant."), logic.now_ts())
        elif svc.used_last_hour(logic.now_ts()) >= st["max_per_hour"]:
            svc.last[key] = ("limit", _("Limite de %(max_per_hour)s bilans par heure atteinte : réessayez plus tard.", max_per_hour=st['max_per_hour']), logic.now_ts())
        else:
            svc.spawn(key, scope, facts, force=force, spec=spec)
        return back

    @router.get("/semaine/bilan-ia/etat")
    async def week_ai_state(s: str = "", k: str = ""):
        """Sondage léger de la carte (JSON) : relit l'état, ne génère rien, n'appelle jamais le serveur d'IA."""
        mt = weekly.AI_KEY_RE.match(k or "")
        if not mt or mt.group(1) != s or not weekly.valid_key(s):
            return Response(status_code=404)
        site = await Site(module).load()
        if (await weekly.load(site, s))["W"] is None:
            return Response(status_code=404)
        v = await coach.of(module).view(site.cfg, k, weekly.ai_scope(s), insufficient=False)
        return Response(json.dumps(coach.poll_payload(v), default=str), media_type="application/json", headers={"Cache-Control": "no-store"})

    @router.get("/soiree/{eid}")
    async def evening_page(request: Request, eid: str):
        site = await Site(module).load()
        site.use_bank = False
        ev = soirees.by_id(await soirees.load(site), eid) if evenings.valid_id(eid) else None
        if ev is None:
            return page(request, site, "lol/public_404.html", "", status_code=404)
        c = soirees.card(site, ev, games=True)
        return page(request, site, "lol/public_evening.html", "soirees", e=c,
                    og={"title": f"{c['title']} · {c['date']} · {_guild_name(module)}", "description": og.evening_text(c),
                        "image": f"{BASE}/soiree/{eid}/carte.png", "card": True}, ev_raw={"n_played": ev["n_played"]}, ranks=soirees.rankings(site, ev),
                    lp=soirees.lp_lines(site, ev), notes=ev["notes"], curve=evenings.form_svg(ev["form"], ev["results"]),
                    tiles={"kda": ev["kda_txt"], "k": ev["k"], "d": ev["d"], "a": ev["a"], "span": ev["span_text"], "play": ev["play_text"],
                           "streak_w": ev["streaks"]["win"], "streak_l": ev["streaks"]["loss"], "friends": ev["friends_games"],
                           "duels": ev["duels"], "remakes": ev["remakes"]},
                    champs=[{"champ": site.champ({"champion": x["champion"], "champion_id": x["champion_id"]}), "n": x["n"], "wins": x["wins"]} for x in ev["champions"]],
                    queues=ev["queues"], tilt=ev["tilt"])

    @router.get("/live")
    async def live_page(request: Request):
        site = await Site(module).load()
        data = await live.build(site, module.live_cache, site.now)
        try:
            tips.of(module.dd).schedule_refresh()  # infobulles de champions : tâche de fond, jamais bloquant
        except Exception:  # noqa: BLE001
            pass
        plat = logic.normalize_platform(site.cfg.get("platform"))
        riot_notices = riot_status.loader(module).notices(plat, current_locale())
        return page(request, site, "lol/public_live.html", "live", live=data, riot_notices=riot_notices, og=False)

    @router.get("/live/fragment")
    async def live_fragment(request: Request):
        site = await Site(module).load()
        data = await live.build(site, module.live_cache, site.now)
        resp = page(request, site, "lol/public_live_fragment.html", "live", live=data, og=False)
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @router.get("/ligue")
    async def league(request: Request):
        site = await Site(module).load()
        lg = await _league(site)
        top = lg["standings"][0]["p"]["name"] if lg["standings"] else None
        desc = (_("Ligue interne %(label)s : %(len)s joueurs, en tête %(top)s. Classement Elo et dernières parties personnalisées.", label=lg['label'], len=len(lg['standings']), top=top)
                if top else _("Ligue interne : classement Elo et parties personnalisées de la communauté."))
        return page(request, site, "lol/public_league.html", "ligue", og={"description": desc}, **lg)

    @router.get("/defis")
    async def challenges(request: Request):
        site = await Site(module).load()
        return page(request, site, "lol/public_challenges.html", "defis", ch=await _challenges(site))

    @router.get("/rotation")
    async def rotation(request: Request):
        site = await Site(module).load()
        return page(request, site, "lol/public_rotation.html", "rotation", rot=await _rotation(site))

    @router.get("/patch")
    async def patch(request: Request):
        site = await Site(module).load()
        return page(request, site, "lol/public_patch.html", "patch", pt=await _patch(site))

    @router.get("/nouveautes")
    async def nouveautes(request: Request, vue: str = "lol", type: str = ""):
        site = await Site(module).load()
        kind = type if type in changelog.KINDS else None
        mode = "all" if vue == "all" else "lol"
        cl = changelog.releases_view(current_locale(), kind=kind, public_lol_only=(mode != "all"))
        desc = _("Nouveautés et historique des versions majeures, mineures et sous-mineures du site et du bot.")
        return page(request, site, "lol/public_nouveautes.html", "nouveautes", og={"description": desc},
                    cl=cl, vue=mode, kind=kind or "")

    @router.get("/changelog")
    async def changelog_redirect():
        return RedirectResponse(f"{BASE}/nouveautes", status_code=302)

    @router.get("/clash")
    async def clash(request: Request):
        site = await Site(module).load()
        return page(request, site, "lol/public_clash.html", "clash", cl=await _clash(site))

    @router.get("/badges")
    async def badges(request: Request):
        site = await Site(module).load()
        cat = await _badge_catalog(site)
        families = [(label, [b for b in cat if b["family"] == fam]) for fam, label in progress.FAMILIES.items()]
        return page(request, site, "lol/public_badges.html", "badges", families=families)

    @router.get("/champions")
    async def champions(request: Request):
        site = await Site(module).load()
        cl = await _champ_list(site, request.query_params)
        most = cl["most"][0]["champ"]["name"] if cl["most"] else None
        desc = (_("%(total)s champions de League of Legends : taux de victoire, KDA et parties de la communauté", total=cl['total'])
                + (_(", le plus joué est %(most)s.", most=most) if most else "."))
        return page(request, site, "lol/public_champions.html", "champions", og={"description": desc}, cl=cl,
                    tri=champlist.parse(request.query_params)["tri"], sorts=CHAMP_SORTS)

    @router.get("/champions/comparer")
    async def compare_page(request: Request, a: str = "", b: str = "", niveau: str = ""):
        site = await Site(module).load()
        site.use_bank = False
        view = await _compare(site, a, b, niveau)
        return page(request, site, "lol/public_compare.html", "champions", cp=view, status_code=404 if view["unknown"] else 200)

    SKILL_TTL, SKILL_WAIT = 600.0, 0.25
    skill_cache: dict[tuple, tuple[float, dict[str, Any]]] = {}
    skill_tasks: dict[tuple, Any] = {}

    async def _skill_order(site: "Site", cid: str) -> dict[str, Any]:
        """Ordre de montée le plus joué par la communauté (chronologies en cache). Résultat gardé 10 min ; au premier
        calcul, la page n'attend que 250 ms : sinon elle s'affiche avec « calcul en cours » et le calcul se termine en fond."""
        key = (current_locale(), cid, tuple(sorted(site.hidden_puuids)))
        hit = skill_cache.get(key)
        if hit and site.now - hit[0] < SKILL_TTL:
            return hit[1]

        async def work() -> dict[str, Any]:
            games = await module.repo.community_skill_games(cid)
            res = bl.community_order(games, cid)
            skill_cache[key] = (site.now, res)
            if len(skill_cache) > 200:
                skill_cache.pop(next(iter(skill_cache)))
            return res
        task = skill_tasks.get(key)
        if task is None or task.done():
            task = skill_tasks[key] = asyncio.ensure_future(work())

            def _done(t: Any, key: tuple = key) -> None:
                skill_tasks.pop(key, None)
                if not t.cancelled():
                    t.exception()  # lue ici : jamais d'« exception jamais récupérée »
            task.add_done_callback(_done)
        try:
            return await asyncio.wait_for(asyncio.shield(task), SKILL_WAIT)
        except asyncio.TimeoutError:
            return {"pending": True, "seq": "", "games": 0, "with_data": 0, "priority": None, "opening": None, "seq_games": 0}
        except Exception:  # noqa: BLE001 — l'ordre est facultatif : jamais bloquant
            logging.getLogger("discordiabot.lol").warning("lol : ordre de montée communautaire indisponible", exc_info=True)  # i18n: ok  # i18n: ok (motif, clé ou journal)
            return {"seq": "", "games": 0, "with_data": 0, "priority": None, "opening": None, "seq_games": 0}

    CHAMP_TTL, CHAMP_WAIT = 600.0, 0.25
    champ_cache: dict[tuple, tuple[float, dict[str, Any]]] = {}
    champ_tasks: dict[tuple, Any] = {}

    async def _patch_sources(site: "Site") -> tuple[list[tuple[float, str]], list[dict[str, Any]]]:
        """(fenêtres de détection des patchs, résumés de patch) : table ``lol_patches`` puis snapshots déjà en cache disque.
        Aucun téléchargement."""
        from . import news
        rows = await module.core.db.fetchall("SELECT version, summary, detected_at FROM lol_patches ORDER BY detected_at")
        windows, summaries = [], []
        for r in rows:
            short = analytics.patch_short(r["version"])
            if short:
                windows.append((float(r["detected_at"] or 0), short))
            try:
                sm = json.loads(r["summary"]) if r["summary"] else None
            except ValueError:
                sm = None
            if sm:
                summaries.append(sm)

        def read_snaps() -> dict[str, Any]:
            out: dict[str, Any] = {}
            try:
                for f in sorted(module._news_dir().glob("patch_*.json"))[-4:]:
                    d = json.loads(f.read_text("utf-8"))
                    if isinstance(d, dict) and d.get("champs") and d.get("v"):
                        out[str(d["v"])] = d["champs"]
            except (OSError, ValueError, AttributeError):
                pass
            return out
        snaps = await asyncio.to_thread(read_snaps)
        have = {analytics.patch_short(sm.get("new")) for sm in summaries}
        summaries += [sm for sm in champstats.snapshot_summaries(snaps) if analytics.patch_short(sm["new"]) not in have]
        return windows, summaries

    async def _champ_heavy(site: "Site", cid: str, mine: list[dict[str, Any]]) -> dict[str, Any]:
        """Calculs lourds de l'onglet Analyse : chronologies en cache (avance d'or, objectifs, pics de puissance) et patchs.
        Mémo 10 min par champion ; au premier calcul la page n'attend que 250 ms puis affiche « calcul en cours »."""
        key = (current_locale(), cid, hash(frozenset((r["mid"], r["uid"]) for r in mine)), tuple(sorted(site.hidden_puuids)))
        hit = champ_cache.get(key)
        if hit and site.now - hit[0] < CHAMP_TTL:
            return hit[1]

        async def work() -> dict[str, Any]:
            td = statsview._td(site)
            complete = None
            if td is not None:
                skip = analytics.CONSUMABLES | analytics.TRINKETS | analytics.STARTERS
                complete = lambda iid: (iid not in skip and ((td.items.get(str(iid)) or {}).get("c") or 0) >= champstats.COMPLETE_COST  # noqa: E731
                                        and "1001" not in ((td.items.get(str(iid)) or {}).get("f") or []))
            tls = await module.repo.timelines_many(sorted({r["mid"] for r in mine}))
            tl = champstats.timeline_stats(champstats.timeline_items(mine, site._data, tls), complete)
            ckey = next((str(k) for k, c in (getattr(module.dd, "champions", None) or {}).items() if c.get("id") == cid), "")
            windows, summaries = await _patch_sources(site)
            changes = [dict(c, items=[diff_line(x) for x in c["lines"]]) for c in champstats.changes_for(ckey, summaries)] if ckey else []
            res = {"tl": tl, "patch": statsview.patch_view(mine, windows, changes)}
            champ_cache[key] = (site.now, res)
            if len(champ_cache) > 100:
                champ_cache.pop(next(iter(champ_cache)))
            return res
        task = champ_tasks.get(key)
        if task is None or task.done():
            task = champ_tasks[key] = asyncio.ensure_future(work())

            def _done(t: Any, key: tuple = key) -> None:
                champ_tasks.pop(key, None)
                if not t.cancelled():
                    t.exception()
            task.add_done_callback(_done)
        try:
            return await asyncio.wait_for(asyncio.shield(task), CHAMP_WAIT)
        except asyncio.TimeoutError:
            return {"pending": True}
        except Exception:  # noqa: BLE001 — analyse facultative : jamais bloquante
            logging.getLogger("discordiabot.lol").warning("lol : analyse de champion indisponible", exc_info=True)  # i18n: ok
            return {"error": True}

    @router.get("/champion/{cid}")
    async def champion_page(request: Request, cid: str, onglet: str = "vue", tri: str = "winrate"):
        site = await Site(module).load()
        all_rows = await site.rows()
        view = statsview.champion_view(site, all_rows, cid, onglet, tri) if ICON_NAME.match(cid or "") else None
        if view is None:  # 404 seulement pour un id inconnu de Data Dragon (et sans partie suivie)
            return page(request, site, "lol/public_404.html", "", status_code=404)
        riot = view.get("riot") or {}
        if riot.get("missing"):  # images de CE champion seulement, plafonnées, en fond (jamais en bloc)
            images = getattr(module, "images", None)
            if images is not None:
                images.schedule_capped(riot["missing"], statsview.IMG_CAP)
        if view.get("tab") == "competences" and view.get("riot", {}).get("state") == "ready":
            view["order"] = await _skill_order(site, cid)
        if view.get("tab") == "analyse" and view.get("an"):
            view["heavy"] = await _champ_heavy(site, cid, statsview.champion_rows(site, all_rows, cid))
        try:
            view["flags"] = await _champ_flags(site, view["champ"], cid)
        except Exception:  # noqa: BLE001 — badges facultatifs : jamais bloquants
            logging.getLogger("discordiabot.lol").warning("lol : badges de champion indisponibles", exc_info=True)  # i18n: ok
            view["flags"] = {"rotation": None, "patch": None}
        if view.get("tab") == "vue" and view.get("riot", {}).get("state") == "ready":
            try:  # résumé IA : état de la carte en LECTURE SEULE (aucun appel au serveur d'IA à l'affichage)
                ctx = await _champ_ai_ctx(site, cid, all_rows)
                if ctx:
                    view["ai"] = await coach.of(module).view(site.cfg, ctx[2], ctx[1], insufficient=False)
            except Exception:  # noqa: BLE001 — la carte IA ne doit jamais casser la fiche
                logging.getLogger("discordiabot.lol").warning("lol : carte résumé IA indisponible", exc_info=True)  # i18n: ok  # i18n: ok (motif, clé ou journal)
        cn = view["champ"]["name"]
        sm = view.get("sum") or {}
        desc = (_("%(cn)s · %(int)s %% de victoires sur %(games)s parties de la communauté — builds, runes, compétences et statistiques.", cn=cn, int=int(round(sm['winrate'])), games=sm['games'])
                if view.get("community") and sm.get("games") and sm.get("winrate") is not None
                else _("%(cn)s : compétences, statistiques et fiche du champion, avec les parties de la communauté.", cn=cn))
        return page(request, site, "lol/public_champion.html", "champions", v=view,
                    og={"title": _("%(cn)s · champion · %(guild)s", cn=cn, guild=_guild_name(module)), "description": desc,
                        "image": (view.get("splash") or "").split("?")[0] or None, "card": False})

    async def _champ_ai_ctx(site: "Site", cid: str, all_rows: list[dict[str, Any]] | None = None):
        """(faits, portée, clé) du résumé IA d'un champion ; None si fiche Riot absente. Les parties sont celles des
        membres visibles (``site.rows``) : jamais de membre masqué dans les faits."""
        if not ICON_NAME.match(cid or ""):
            return None
        c = champdata.of(module.dd).get(cid)
        if not c:
            return None
        rows = all_rows if all_rows is not None else await site.rows()
        facts = champai.build_facts(c, [statsview.TAG_FR.get(t, t) for t in c["tags"]], statsview.champion_rows(site, rows, cid))
        return facts, champai.scope_of(cid), champai.key_of(cid, facts)

    @router.post("/champion/{cid}/resume-ia")
    async def champion_ai_generate(request: Request, cid: str):
        """Bouton « Générer le résumé IA » : lance la génération en tâche de fond (jamais dans la requête), puis revient
        sur la carte. Même verrou, même limite horaire et même cache que le coach du joueur."""
        site = await Site(module).load()
        if not _same_origin(request, site):
            return Response(_("Requête refusée (origine inattendue)."), status_code=403)
        ctx = await _champ_ai_ctx(site, cid)
        if ctx is None:
            return page(request, site, "lol/public_404.html", "", status_code=404)
        facts, scope, key = ctx
        back = RedirectResponse(f"{BASE}/champion/{cid}?onglet=vue#resume-ia", status_code=303)
        svc = coach.of(module)
        v = await svc.view(site.cfg, key, scope, insufficient=False)
        if v["state"] in ("off", "nourl", "pending"):
            return back
        form = await request.form()
        force = str(form.get("force") or "") == "1"
        if v["state"] == "ready" and not (force and v.get("can_regen")):
            return back
        s = coach.ollama.settings(site.cfg)
        if svc.lock.locked():
            svc.last[key] = ("busy", _("Une autre génération est en cours : réessayez dans un instant."), logic.now_ts())
        elif svc.used_last_hour(logic.now_ts()) >= s["max_per_hour"]:
            svc.last[key] = ("limit", _("Limite de %(max_per_hour)s générations par heure atteinte : réessayez plus tard.", max_per_hour=s['max_per_hour']), logic.now_ts())
        else:
            svc.spawn(key, scope, facts, force=force, spec=champai.spec_for(champdata.of(module.dd).champs))
        return back

    @router.get("/champion/{cid}/resume-ia/etat")
    async def champion_ai_state(cid: str, k: str = ""):
        """Sondage léger de la carte Résumé IA (JSON) : relit l'état, ne génère rien, n'appelle jamais le serveur d'IA."""
        m = champai.KEY_RE.match(k or "")
        if not m or m.group(1) != cid or not ICON_NAME.match(cid or "") or not champdata.of(module.dd).get(cid):
            return Response(status_code=404)
        v = await coach.of(module).view(await module.get_config(), k, champai.scope_of(cid), insufficient=False)
        return Response(json.dumps(coach.poll_payload(v), default=str), media_type="application/json", headers={"Cache-Control": "no-store"})


    @router.get("/objets/tips.json")
    async def items_tips_json():
        td = tips.of(module.dd)
        ver = getattr(module.dd, "version", "") or "1"
        loc = i18n.current_locale()
        cache = getattr(module, "_items_tips_cache", None)
        key = (ver, loc, len(getattr(td, "items", None) or {}))
        if cache and cache[0] == key:
            payload = cache[1]
        else:
            payload = codex.build_items_tips(td, lambda kind, name: f"{BASE}/icone/{kind}/{name}.{assets.KINDS.get(kind, "png")}?v={ICON_REV}")
            module._items_tips_cache = (key, payload)
        return JSONResponse(payload, headers={"Cache-Control": "public, max-age=86400"})

    @router.get("/objets")
    async def items_page(request: Request):
        site = await Site(module).load()
        td = tips.of(module.dd)
        try:
            td.schedule_refresh()
        except Exception:  # noqa: BLE001
            pass
        rows = await site.rows()
        view = codex.build_items_catalog(td, rows, site, request.query_params, include_tips=False)
        ver = getattr(module.dd, "version", "") or "1"
        view["tip_src"] = f"{BASE}/objets/tips.json?v={ver}-{i18n.current_locale()}"
        guild = _guild_name(module)
        desc = _("%(n)s objets de League of Legends : statistiques, recettes et taux de victoire de %(guild)s.",
                 n=view["total_catalog"] or len(view["items"]), guild=guild)
        return page(request, site, "lol/public_items.html", "objets", v=view,
                    og={"title": _("Objets · %(guild)s", guild=guild), "description": desc})

    @router.get("/objet/{iid}")
    async def item_detail_page(request: Request, iid: str):
        site = await Site(module).load()
        td = tips.of(module.dd)
        try:
            td.schedule_refresh()
        except Exception:  # noqa: BLE001
            pass
        rows = await site.rows()
        view = codex.item_detail_view(td, iid, rows, site)
        if view is None:
            return page(request, site, "lol/public_404.html", "", status_code=404)
        guild = _guild_name(module)
        desc = view["short"] or _("%(name)s : recette, améliorations et statistiques de la communauté.", name=view["name"])
        return page(request, site, "lol/public_item.html", "objets", v=view,
                    og={"title": _("%(name)s · Objets · %(guild)s", name=view["name"], guild=guild),
                        "description": desc, "image": view["icon"].split("?")[0] if view.get("icon") else None})

    @router.get("/runes")
    async def runes_page(request: Request, arbre: str = ""):
        site = await Site(module).load()
        td = tips.of(module.dd)
        try:
            td.schedule_refresh()
        except Exception:  # noqa: BLE001
            pass
        rows = await site.rows()
        view = codex.build_runes_view(td, module.dd, rows, site, active_tree=arbre)
        guild = _guild_name(module)
        desc = _("Arbres de runes de League of Legends et choix les plus joués par %(guild)s.", guild=guild)
        return page(request, site, "lol/public_runes.html", "runes", v=view,
                    og={"title": _("Runes · %(guild)s", guild=guild), "description": desc})

    @router.get("/rune/{rid}")
    async def rune_detail_page(request: Request, rid: str):
        site = await Site(module).load()
        td = tips.of(module.dd)
        try:
            td.schedule_refresh()
        except Exception:  # noqa: BLE001
            pass
        if rid.isdigit() and (td.runes.get(rid) or {}).get("tree"):
            return RedirectResponse(f"{BASE}/runes?arbre={rid}", status_code=302)
        rows = await site.rows()
        view = codex.rune_detail_view(td, module.dd, rid, rows, site)
        if view is None:
            return page(request, site, "lol/public_404.html", "", status_code=404)
        guild = _guild_name(module)
        desc = _("%(name)s (%(tree)s) : effet et taux de victoire dans %(guild)s.",
                 name=view["name"], tree=view["tree_name"] or "Runes", guild=guild)
        return page(request, site, "lol/public_rune.html", "runes", v=view,
                    og={"title": _("%(name)s · Runes · %(guild)s", name=view["name"], guild=guild),
                        "description": desc, "image": view["icon"].split("?")[0] if view.get("icon") else None})

    @router.get("/stats")
    async def stats_page(request: Request):
        site = await Site(module).load()
        return page(request, site, "lol/public_stats.html", "stats", og={"description": _("Statistiques de la communauté sur %(len)s parties : rôles, heures de jeu, records, duos et champions.", len=len({g['match_id'] for g in site.games}))}, st=statsview.stats_view(site, await site.rows()),
                    pred=await predictions.report(module.repo, site.now), games_total=len({g["match_id"] for g in site.games}))

    @router.get("/recherche")
    async def search(request: Request, q: str = ""):
        site = await Site(module).load()
        q = " ".join((q or "").split())[:SEARCH_MAX]
        found = find_players(site, q)
        if found["exact"] is not None:
            return RedirectResponse(f"{BASE}/joueur/{found['exact']}", status_code=303)
        return page(request, site, "lol/public_search.html", "", q=q, results=found["partial"], og={"noindex": True})

    @router.get("/joueurs")
    async def directory_page(request: Request):
        site = await Site(module).load()
        site.use_bank = False
        rows = directory.build(site, directory.live_members(site))
        st = directory.parse(request.query_params)
        ordered = directory.order(rows, st)
        for r in ordered:
            r["on"] = directory.matches(r, st, site.now)
        total = len(ordered)
        client = total <= directory.PAGE_SIZE  # tout est rendu, le filtrage client masque les lignes
        hits = [r for r in ordered if r["on"]]
        pages = max(1, -(-len(hits) // directory.PAGE_SIZE))
        num = min(int(st["page"]), pages)
        shown = ordered if client else hits[(num - 1) * directory.PAGE_SIZE:num * directory.PAGE_SIZE]
        live = sorted((r for r in rows if r["live"]), key=lambda r: r["nrm"])
        week = sorted((r for r in rows if r["week_games"]), key=lambda r: (-r["week_games"], r["nrm"]))[:5]
        newest = sorted((r for r in rows if r["linked"]), key=lambda r: -r["linked"])[:4]
        for r in newest:
            r["since"] = logic.ago(r["linked"], site.now)
        dr = {"rows": shown, "n": len(hits), "total": total, "st": st, "desc": directory.direction(st), "client": client,
              "sorts": directory.SORTS, "ranks": directory.TIER_GROUPS, "postes": directory.POSTES,
              "statuts": directory.STATUTS, "href": lambda **kw: directory.qs(st, **kw), "page": num, "pages": pages,
              "live": live, "week": week, "newest": newest, "histo": directory.histogram(rows), "now": int(site.now),
              "ranked_n": sum(1 for r in rows if r["solo"]["ranked"]), "live_n": len(live),
              "games_total": sum(r["games"] for r in rows),
              "active": any(st[k] != directory.DEFAULTS[k] for k in ("q", "rang", "poste", "statut"))}
        return page(request, site, "lol/public_players.html", "joueurs", dr=dr,
                    og={"description": _("Annuaire de %(total)s joueurs suivis : rang, forme récente, champions et statut en direct.", total=total)})

    def _account_slugs(accs: list[dict[str, Any]]) -> dict[str, str]:
        """puuid → slug de compte, unique dans la fiche du membre."""
        out, used = {}, set()
        for r in accs:
            base = community.slugify(r.get("game_name"), r.get("tag_line"))
            slug, n = base, 2
            while slug in used:
                slug, n = f"{base}-{n}", n + 1
            used.add(slug)
            out[r["puuid"]] = slug
        return out

    @router.get("/joueur/{slug}")
    async def player(request: Request, slug: str, mode: str = "all", champ: str = "", result: str = "all",
                     compte: str = "", atri: str = "parties"):
        site = await Site(module).load()
        site.use_bank = True  # infobulles de champions de l'historique
        ok = bool(community.SLUG_OK.match(slug or ""))
        uid = site.uid_by_slug.get(slug) if ok else None
        if site.profiles and uid is None and ok:  # ancienne adresse d'un principal qui a changé
            alias = await module.repo.slug_alias(slug)
            if alias and alias["user_id"] in site.by_uid and alias["puuid"] not in site.hidden_puuids:
                return RedirectResponse(f"{BASE}/joueur/{site.slugs[alias['user_id']]}", status_code=301)
        if not site.profiles or uid is None:
            return page(request, site, "lol/public_404.html", "", status_code=404)
        accs = site.groups[uid]
        aslugs = _account_slugs(accs)
        by_slug = {v: k for k, v in aslugs.items()}
        if compte and compte not in by_slug:
            compte = ""
        aggregate = bool(site.cfg.get("aggregate_accounts", True))
        selected = compte or ("" if aggregate or len(accs) == 1 else aslugs[accs[0]["puuid"]])
        sel_puuid = by_slug.get(selected)
        r = next((a for a in accs if a["puuid"] == sel_puuid), accs[0])
        games = [g for g in site.per_user.get(uid, []) if not sel_puuid or g["puuid"] == sel_puuid]
        ranked, _unranked = _leaderboard(site)
        pos = next((x["rank"] for x in ranked if x["user_id"] == uid), None)
        recent = sorted(games, key=lambda g: g["s"].get("end_ts") or 0, reverse=True)[:20]
        recent_stats = site.fmt(community.totals(recent))
        recent_champs = _champions(site, recent, top=0)[:5]
        fav = _champions(site, games, top=0)[:6]
        mode = mode if mode in MODES else "all"
        result = result if result in RESULTS else "all"
        known = sorted({g["s"]["champion"] for g in games})
        champ = champ if CHAMP_OK.match(champ or "") and champ in known else ""
        shown = filter_games(sorted(games, key=lambda g: g["s"].get("end_ts") or 0, reverse=True), mode, champ, result)
        mates = []
        for d in community.teammates(uid, site.games)[:6]:
            mates.append({**d, "p": site.player(d["user_id"])})
        who = site.player(uid)
        if sel_puuid:
            who = dict(who, riot_id=logic.format_riot_id(r.get("game_name"), r.get("tag_line")),
                       icon=site.icon("profileicon", r.get("profile_icon")) if r.get("profile_icon") is not None
                       else who["icon"])
        history_puuid = sel_puuid or r["puuid"]
        try:
            evs = soirees.recent_for(site, await soirees.load(site), uid, 3)
        except Exception:  # noqa: BLE001
            log.exception("lol : soirées du joueur")
            evs = []
        all_rows = await site.rows()
        analysis = statsview.player_analysis(
            site, [x for x in all_rows if x["uid"] == uid and (not sel_puuid or x["acct"] == sel_puuid)], all_rows, atri)
        _solo = {"label": logic.format_rank(r.get("solo_tier"), r.get("solo_division"))}
        return page(
            request, site, "lol/public_player.html", "",
            og={"title": f"{who['name']} · {_solo['label']} · {_guild_name(module)}",
                "description": og.player_text(who["name"], _solo, recent_stats, _("analyse, radar et coach IA")),
                "image": f"{BASE}/joueur/{slug}/analyse/carte.png" if games else None, "card": True, "type": "profile"},
            p=who, evenings=evs, level=r.get("summoner_level"), position=pos, total=len(site.accounts),
            accounts=[{"slug": aslugs[a["puuid"]], "riot_id": logic.format_riot_id(a.get("game_name"), a.get("tag_line")),
                       "label": a.get("label") or "", "main": bool(a.get("is_main"))} for a in accs],
            selected=selected, an=analysis, season_n=_season_n(site, uid, sel_puuid),
            solo={"label": logic.format_rank(r.get("solo_tier"), r.get("solo_division")), "lp": r.get("solo_lp"),
                  "record": _("%(wins)s V · %(losses)s D", wins=r.get("solo_wins") or 0, losses=r.get("solo_losses") or 0),
                  "winrate": logic.winrate(r.get("solo_wins"), r.get("solo_losses")), "tier": r.get("solo_tier"),
                  "apex": ranks.apex_progress(
                      r.get("solo_tier"), r.get("solo_division"), r.get("solo_lp"),
                      ranks.apex_loader(module).cutoffs(r.get("platform") or site.cfg.get("platform"),
                                                        spawn=str(r.get("solo_tier") or "").upper() in ("MASTER", "GRANDMASTER"))
                  )},
            flex={"label": logic.format_rank(r.get("flex_tier"), r.get("flex_division")), "lp": r.get("flex_lp"),
                  "record": _("%(wins)s V · %(losses)s D", wins=r.get("flex_wins") or 0, losses=r.get("flex_losses") or 0),
                  "winrate": logic.winrate(r.get("flex_wins"), r.get("flex_losses")), "tier": r.get("flex_tier")},
            stats=site.fmt(community.totals(games)), form=community.recent_form(games, 10),
            recent=recent_stats, recent_form=community.recent_form(recent, 20), recent_champs=recent_champs,
            champions=fav, hero=site.art("splash", fav[0]) if fav else None, history=[{**site.game(g), "url": f"{BASE}/partie/{g['match_id']}",
                                                      "with_names": _mates_of(site, uid, g["match_id"])} for g in shown[:20]],
            filt={"mode": mode, "champ": champ, "result": result, "modes": MODES, "results": RESULTS, "champs": known,
                  "active": (mode, champ, result) != ("all", "", "all"), "count": len(shown)},
            feats=await _feats(site, uid, 6, sel_puuid), mates=mates,
            curve=progress.rank_curve_svg([p for p in await module.repo.rank_history(
                uid, progress.season_start(module.today(site.now)), puuid=history_puuid) if p["queue"] == "solo"]),
            badges=progress.showcase(await module.owned_badges(uid)))

    def _build_cards(site: Site, agg: dict[str, dict[str, Any]], champions: list[str], bank: dict[str, str]) -> list[dict[str, Any]]:
        """Compétences et objets les plus fréquents des champions principaux (chronologies en cache seulement)."""
        td = site._tips()
        out = []
        for champ in champions[:3]:
            a = agg.get(champ)
            if not a:
                continue

            def item(iid: int) -> dict[str, Any]:
                return {"name": tips.item_name(td, iid) or _("Objet inconnu"), "icon": site.icon("item", iid),
                        "tip": matchview._item_tip(site, bank, td, iid)}
            it = a["items"]
            out.append({"champion": champ, "champ": site.champ({"champion": champ}, bank), "games": a["games"],
                        "with_data": a["with_data"], "priority": a["priority"], "opening": a["opening"],
                        "gear": dict(it, core=[item(i) for i in it["key"]], rest=[item(i) for i in it["full"][len(it["key"]):]])
                        if it else None})
        return out

    async def _mastery_view(site: Site, acc: dict[str, Any], bank: dict[str, str]) -> dict[str, Any]:
        """Maîtrise (cache en base) ; si absente ou périmée, chargement en tâche de fond (jamais d'appel dans la requête)."""
        puuid = acc["puuid"]
        cached = await module.repo.mastery(puuid)
        ld = mast.loader(module)
        if (cached is None or mast.is_stale(cached["fetched_at"], logic.now_ts())) and ld.can_try(puuid, logic.now_ts()):
            ld.spawn(puuid)
        rows = []
        for r in (cached or {}).get("rows") or []:
            champ = site.champ({"champion_id": r["cid"], "champion": ""}, bank)
            nxt = r.get("next")
            rows.append({"champ": champ, "level": r["lvl"], "points": logic.fmt_num(r["pts"]).replace(",", " "),
                         "next_pts": logic.fmt_num(nxt).replace(",", " ") if nxt else None,
                         "last": logic.ago(r["last"], site.now) if r.get("last") else "n/d"})
        score = (cached or {}).get("score")
        total_pts = (cached or {}).get("total_pts")
        total_champs = (cached or {}).get("total_champs")
        return {
            "rows": rows, "loaded": cached is not None,
            "score": logic.fmt_num(score).replace(",", " ") if score is not None else None,
            "total_pts": logic.fmt_num(total_pts).replace(",", " ") if total_pts is not None else None,
            "total_champs": total_champs,
        }

    def _analysis_target(site: Site, slug: str, compte: str):
        """(uid, compte, slugs des comptes, compte choisi) ou None : membre inconnu, masqué ou fiches coupées."""
        ok = bool(community.SLUG_OK.match(slug or ""))
        uid = site.uid_by_slug.get(slug) if ok else None
        if not site.profiles or uid is None:
            return None
        accs = site.groups[uid]
        aslugs = _account_slugs(accs)
        by_slug = {v: k for k, v in aslugs.items()}
        selected = compte if compte in by_slug else ""
        acc = next((a for a in accs if a["puuid"] == by_slug.get(selected)), accs[0])
        return uid, accs, aslugs, selected, acc

    async def _analysis_ctx(site: Site, slug: str, n: str, ref: str, compte: str, file: str, champion: str, vs: str):
        """Contexte de la page Analyse (dictionnaire) ou None (membre inconnu, masqué ou fiches coupées). Partagé par
        l'affichage, le sondage et le déclenchement du coach IA ; ne lance jamais de génération."""
        tgt = _analysis_target(site, slug, compte)
        if tgt is None:
            return None
        uid, accs, aslugs, selected, acc = tgt
        count, queue = prof.parse_period(n), prof.parse_queue(file)
        # lignes d'analyse (mémo de 60 s) : observations, duels et liste des champions du filtre
        try:
            all_rows = await site.rows()
            mine_all = [r for r in all_rows if r["uid"] == uid and (not selected or r["acct"] == acc["puuid"])]
        except Exception:  # noqa: BLE001
            all_rows, mine_all = [], []
        site.page_champs = {site.champ_id(statsview._s(r)) for r in all_rows}
        cc: dict[str, int] = defaultdict(int)
        for r in mine_all:
            cc[r["champion"]] += 1
        known = sorted(cc, key=lambda k: (-cc[k], k))[:24]
        champion = champion if CHAMP_OK.match(champion or "") and champion in cc else ""
        data = await module.repo.analysis_data(acc["puuid"], count, queue, champion)
        if data is None:  # compte masqué ou inconnu : même réponse que les autres pages
            return None
        profile, evo = data["profile"], data["evolution"]
        use_comm = ref == "communaute" and bool(profile.get("community"))

        def url(**kw: Any) -> str:
            cur = {"n": count, "file": queue, "champion": champion, "vs": vs_slug, "ref": "communaute" if use_comm else "",
                   "compte": selected}
            cur.update(kw)
            default = {"file": "all"}
            parts = [f"{k}={quote_plus(str(v))}" for k, v in cur.items() if v not in ("", None) and default.get(k) != v]
            return "?" + "&".join(parts)
        # comparaison avec un autre membre visible (jamais un membre masqué : absent de site.uid_by_slug)
        vs_uid = site.uid_by_slug.get(vs) if community.SLUG_OK.match(vs or "") else None
        vs_uid = vs_uid if vs_uid and vs_uid != uid and vs_uid in site.groups else None
        vs_slug = site.slugs.get(vs_uid) if vs_uid else ""
        cmp_view = None
        vs_note = bool(vs) and vs_uid is None and vs != site.slugs.get(uid)
        if vs_uid:
            vs_pf = await module.repo.light_profile(site.groups[vs_uid][0]["puuid"], count, queue)
            if vs_pf and not vs_pf["insufficient"] and not profile["insufficient"]:
                cmp_view = dict(prof.compare_axes(profile["radar"]["axes"], vs_pf["radar"]["axes"]), pf=vs_pf,
                                who=site.player(vs_uid), svg=radar.radar_svg(
                                    profile["radar"]["axes"], _("Radar de comparaison entre deux joueurs"), _("Référence"),
                                    overlay=vs_pf["radar"]["axes"], overlay_label=site.player(vs_uid)["name"],
                                    overlay_kind="vs", uid="rd-cmp"))
            elif vs_pf:
                cmp_view = {"short": True, "pf": vs_pf, "who": site.player(vs_uid)}
            else:
                vs_note = True
        rd = profile["community"] if use_comm else profile["radar"]
        radar_svg = evo_svg = mini_radar = ""
        recent_form: list[bool] = []
        trends: dict[str, str] = {}
        lane_agg = None
        if not profile["insufficient"]:
            label = _("la communauté") if use_comm else _("les adversaires")
            radar_svg = radar.radar_svg(rd["axes"], _("Radar du joueur face à la communauté") if use_comm
                                        else _("Radar du joueur face aux adversaires"), _("Référence : %(label)s", label=label))
            mini_radar = radar.mini_svg(rd["axes"], _("Radar du joueur face à la communauté") if use_comm else _("Radar du joueur face aux adversaires"))
            ser = next((a["series"] for a in rd["axes"] if a.get("series")), None) or []
            recent_form = [bool(x["win"]) for x in ser][-10:]  # forme récente : de la plus ancienne à la plus récente
            lane_agg = lane.aggregate(data["lane_rows"])
            trends = {a["key"]: radar.trend_svg(a["series"] or [], _("Évolution de l'axe %(label)s", label=a['label']),
                                                lambda mid: f"{BASE}/partie/{mid}" if detail.MATCH_OK.match(mid or "") else None)
                      for a in rd["axes"]}
            if evo["available"]:
                evo_svg = radar.radar_svg(profile["radar"]["axes"], _("Radar de la période actuelle et de la précédente"),
                                          _("Référence : adversaires"), overlay=evo["prev_axes"],
                                          overlay_label=_("Période précédente"), overlay_kind="prev", uid="rd-evo")
        heat_view = None
        try:  # cartes de chaleur : chronologies déjà en cache, aucun appel Riot ; une erreur ne casse pas l'onglet
            heat_view = heat.view(data["heat"], site.icon("map", "map11"))
        except Exception:  # noqa: BLE001
            heat_view = None
        bank = site.bank
        banner = dict(profile["banner"])
        banner["champions"] = [dict(c, champ=site.champ({"champion": c["champion"]}, bank)) for c in banner["champions"]]
        who = dict(site.player(uid), riot_id=logic.format_riot_id(acc.get("game_name"), acc.get("tag_line")))
        rank = banner.get("rank") or {}
        names = [c["champion"] for c in banner["champions"]]
        bagg = {c: bl.aggregate(data["build_games"], c) for c in names[:3]}
        build_cards = _build_cards(site, bagg, names, bank)
        mastery_view = await _mastery_view(site, acc, bank)
        # observations et duels : lignes déjà en base, filtrées par file et champion (pas par période : plus d'effectif)
        ids = prof.QUEUE_IDS.get(queue)
        mine = [r for r in mine_all if (not ids or r.get("queue_id") in ids) and (not champion or r["champion"] == champion)]
        try:
            lane_map: dict[str, dict[str, Any]] = {}
            recent = sorted(mine, key=lambda r: r["end_ts"] or 0, reverse=True)[:100]
            for a in ([acc] if selected else accs):
                mids = [r["mid"] for r in recent if r["acct"] == a["puuid"]]
                ms = [site._data[i] for i in mids if i in site._data]
                tls = await module.repo.timelines_many(mids)
                for lr in analytics.build_lane_rows(a["puuid"], ms, tls, 100):
                    if lr.get("match_id") and lane.usable(lr):
                        lane_map[lr["match_id"]] = lr
            ins = statsview.player_insights(site, uid, mine, all_rows, lane_map)
        except Exception:  # noqa: BLE001
            ins = statsview.player_insights(site, "", [], [])
        obs_items = ((ins.get("obs") or {}).get("items") or []) if (ins.get("obs") or {}).get("enough") else []
        tl = analysis.tldr(who["name"], profile, evo, queue, champion, obs_items)
        games = profile["games"]
        obj_games = (profile["radar"] or {}).get("objective_games", 0)
        explain = analysis.reasons(lane_games=profile["lane_games"], games=games, obj_games=obj_games,
                                   heat_games=(heat_view or {}).get("games", 0), heat_recent=(heat_view or {}).get("recent", 0),
                                   backfilling=(getattr(module, "backfill_state", None) or {}).get("status") == "en cours",  # i18n: ok
                                   fine_games=(profile["radar"] or {}).get("fine_games"))
        try:  # statistiques fines : moyennes, tendance, records, observations (parties déjà en cache, aucun appel Riot)
            fines = fine.analysis_view(data["games"], data["prev_games"],
                                       lambda mid: f"{BASE}/partie/{mid}" if detail.MATCH_OK.match(mid or "") else None)
            fines["obs"] = insights.fine_observations(data["games"]) if fines["ok"] else []
        except Exception:  # noqa: BLE001
            fines = {"ok": False, "games": 0, "total": 0, "min": fine.MIN_FINE, "groups": [], "tiles": [], "records": [], "obs": []}
        smp = {"resume": analysis.sample(games, _("%(lane_games)s avec chronologie", lane_games=profile['lane_games'])),
               "evolution": analysis.sample(min(evo["cur_games"], evo["prev_games"]),
                                            _("%(cur_games)s actuelles · %(prev_games)s précédentes", cur_games=evo['cur_games'], prev_games=evo['prev_games'])),
               "radar": analysis.sample(games, _("%(lane_games)s avec chronologie", lane_games=profile['lane_games'])),
               "fines": analysis.sample(fines["games"], _("sur %(games)s", games=games)),
               "observations": analysis.sample((ins.get("obs") or {}).get("games", 0)),
               "lane": analysis.sample((lane_agg or {}).get("analyzed", 0), _("sur %(get)s", get=(lane_agg or {}).get('games', 0))),
               "chaleur": analysis.sample((heat_view or {}).get("games", 0), _("sur %(get)s", get=(heat_view or {}).get('recent', 0))),
               "builds": analysis.sample(sum(b["with_data"] for b in build_cards), _("avec chronologie")),
               "duels": analysis.sample(len(mine))}
        others = [{"slug": site.slugs[o["user_id"]], "name": site.player(o["user_id"])["name"]}
                  for o in site.accounts if o["user_id"] != uid and o["user_id"] in site.slugs][:16]
        # --- coach IA : faits calculés ci-dessus, état de la carte (lecture seule, aucun appel au serveur d'IA) ---
        c_facts = ask_facts = None
        c_scope = coach.scope_of(acc["puuid"], count, queue, champion)
        ask_scope = coach.ask_scope_of(acc["puuid"], count, queue, champion)
        c_key = c_scope + ":none"
        if not profile["insufficient"]:
            try:
                sc_txt = analysis.scope_text(count, queue, champion)
                c_facts = coach.build_facts(name=who["name"], scope_text=sc_txt, profile=profile,
                                            evo=evo, obs_items=obs_items, lane=lane_agg, builds=build_cards, duels=ins.get("duels"))
                c_key = coach.key_of(c_scope, coach.fingerprint(c_facts))
                ask_facts = coach.build_ask_facts(name=who["name"], scope_text=sc_txt, profile=profile,
                                                  evo=evo, obs_items=obs_items, lane=lane_agg, builds=build_cards,
                                                  duels=ins.get("duels"), fines=fines)
            except Exception:  # noqa: BLE001 — le coach ne doit jamais casser la page
                c_facts = ask_facts = None
        coach_view = await coach.of(module).view(site.cfg, c_key, c_scope, insufficient=c_facts is None)
        ask_view = {"state": coach_view["state"], "max": coach_view["max"], "used": coach_view["used"],
                    "limit": coach_view.get("limit", False), "question": ""}
        return dict(_coach=(c_facts, c_scope, c_key), _ask=(ask_facts, ask_scope), coach=coach_view, ask=ask_view,
                    p=who, ins=ins, level=acc.get("summoner_level"), pf=profile, rd=rd,
                    build_cards=build_cards, mastery=mastery_view, heat=heat_view, trends=trends, fines=fines, evo=evo, evo_svg=evo_svg,
                    cmp=cmp_view, vs_slug=vs_slug, vs_note=vs_note, others=others, tl=tl, smp=smp, explain=explain, u=url,
                    toc=analysis.toc(cmp_view is not None), fnum=analysis.num, queues=prof.QUEUES, periods=prof.PERIODS,
                    queue=queue, champion=champion, champs=known, low=0 < games < prof.LOW_SAMPLE,
                    scope=analysis.scope_text(count, queue, champion), obs_n=len(mine),
                    chal_on=bool(await module.challenges_on(site.cfg)), banner=banner, radar_svg=radar_svg, mini_radar=mini_radar, recent_form=recent_form, icons=radar.ICONS,
                    lane=lane_agg, count=count, use_comm=use_comm, selected=selected, slug=slug, rank_tier=rank.get("tier"),
                    season_n=_season_n(site, uid, acc["puuid"] if selected else None),
                    accounts=[{"slug": aslugs[a["puuid"]], "riot_id": logic.format_riot_id(a.get("game_name"), a.get("tag_line"))}
                              for a in accs])

    @router.get("/joueur/{slug}/analyse")
    async def player_analysis_page(request: Request, slug: str, n: str = "10", ref: str = "adversaires", compte: str = "",
                                   file: str = "all", champion: str = "", vs: str = "", ask: str = "", q: str = ""):
        """Onglet « Analyse » : résumé, évolution, radar, axes, observations, lane, cartes, builds (cache seul, aucun
        appel Riot, aucun appel au serveur d'IA). Filtres et comparaison par paramètres d'URL."""
        site = await Site(module).load()
        site.use_bank = True
        ctx = await _analysis_ctx(site, slug, n, ref, compte, file, champion, vs)
        if ctx is None:
            return page(request, site, "lol/public_404.html", "", status_code=404)
        ctx.pop("_coach", None)
        ask_facts, ask_scope = ctx.pop("_ask", (None, ""))
        if ask and re.fullmatch(r"[0-9a-f]{24}:[0-9a-f]{24}", ask) and ask.startswith(ask_scope + ":"):
            v = await coach.of(module).view(site.cfg, ask, ask_scope, insufficient=ask_facts is None)
            v["question"] = coach.clean_question(q)
            ctx["ask"] = v
        pf, rk = ctx.get("pf") or {}, ctx.get("rank_tier")
        ban = (pf.get("banner") or {}) if isinstance(pf, dict) else {}
        label = ((ban.get("rank") or {}).get("text")) or _("Non classé")
        nm = ctx["p"]["name"]
        bits = [nm] + ([label] if label != _("Non classé") else [])
        if ban.get("games"):
            bits.append(_("%(int)s %% de victoires sur %(games)s parties", int=int(round(ban['winrate'])), games=ban['games']) if ban.get("winrate") is not None else _("%(games)s parties", games=ban['games']))
        desc = " · ".join(bits) + _(" — radar des huit axes, points forts, builds et coach IA")
        img = f"{BASE}/joueur/{slug}/analyse/carte.png" if ctx.get("count") or ban.get("games") else None
        return page(request, site, "lol/public_analysis.html", "", og={"title": _("Analyse de %(nm)s · %(guild_name)s", nm=nm, guild_name=_guild_name(module)),
                    "description": desc, "image": img, "card": True}, **ctx)

    SEASON_TTL, SEASON_WAIT = 60.0, 0.25
    season_cache: dict[tuple, tuple[float, dict[str, Any]]] = {}
    season_tasks: dict[tuple, Any] = {}

    async def _season_data(site: Site, uid: str, sel_puuid: str | None, hist_puuid: str, key: str, year: int | None) -> dict[str, Any] | None:
        """Calcul de la page Saison, gardé 60 s (clé : membre, compte, saison, comptes masqués). Le calcul tourne dans un fil ;
        la page n'attend que 250 ms : au-delà elle s'affiche en « calcul en cours » et le calcul se termine en fond (None)."""
        ck = (current_locale(), uid, sel_puuid or "", hist_puuid, key, hash(frozenset(site.hidden_puuids)), len(site.games))
        hit = season_cache.get(ck)
        if hit and time.monotonic() - hit[0] < SEASON_TTL:
            return hit[1]

        async def work() -> dict[str, Any]:
            inp = await season.collect(site, uid, sel_puuid, hist_puuid, year, "volume")
            res = await asyncio.to_thread(season.compute, inp)
            season_cache[ck] = (time.monotonic(), res)
            if len(season_cache) > 60:
                season_cache.pop(next(iter(season_cache)))
            return res
        task = season_tasks.get(ck)
        if task is None or task.done():
            task = season_tasks[ck] = asyncio.ensure_future(work())

            def _done(t: Any, ck: tuple = ck) -> None:
                season_tasks.pop(ck, None)
                if not t.cancelled() and t.exception():
                    log.warning("lol : page saison indisponible", exc_info=t.exception())
            task.add_done_callback(_done)
        try:
            return await asyncio.wait_for(asyncio.shield(task), SEASON_WAIT)
        except asyncio.TimeoutError:
            return None

    @router.get("/joueur/{slug}/saison")
    async def player_season_page(request: Request, slug: str, compte: str = "", saison: str = "", cal: str = "volume"):
        """Onglet « Saison » : courbe de rang, calendrier, bilan mensuel, meilleures périodes, champions, records, soirées et
        récompenses (base seule, aucun appel Riot). Membre ou compte masqué : 404, comme l'analyse."""
        site = await Site(module).load()
        site.use_bank = True
        site.page_champs = set()  # lien de fiche seulement si le champion existe dans Data Dragon
        tgt = _analysis_target(site, slug, compte)
        if tgt is None:
            return page(request, site, "lol/public_404.html", "", status_code=404)
        uid, accs, aslugs, selected, acc = tgt
        key, year = season.parse_season(saison, site.now)
        cal = cal if cal in ("volume", "winrate") else "volume"
        sel_puuid = acc["puuid"] if selected else None
        res = await _season_data(site, uid, sel_puuid, acc["puuid"], key, year)
        cur = season.local(site.now).year
        years = sorted({season.local(g["s"]["end_ts"]).year for g in site.per_user.get(uid, []) if g["s"].get("end_ts")} | {cur}, reverse=True)

        def url(**kw: Any) -> str:
            q = {"compte": selected, "saison": "" if key == "actuelle" else key, "cal": "" if cal == "volume" else cal}
            q.update(kw)
            return "?" + "&".join(f"{k}={quote_plus(str(v))}" for k, v in q.items() if v not in ("", None))
        who = dict(site.player(uid), riot_id=logic.format_riot_id(acc.get("game_name"), acc.get("tag_line")))
        label = _("Saison %(n)s", n=cur) if key == "actuelle" else (_("Saison %(n)s", n=year) if year else _("Depuis le début du suivi"))
        view = season.present(site, res, cal) if res is not None else None
        return page(request, site, "lol/public_season.html", "", og={"title": _("%(label)s de %(name)s · %(guild)s", label=label, name=who["name"], guild=_guild_name(module)),
                    "description": _("%(label)s de %(name)s", label=label, name=who["name"]) + (f" · {rank_now_label}" if (rank_now_label := logic.format_rank(acc.get("solo_tier"), acc.get("solo_division"))) != _("Non classé") else "")
                                   + _(" — courbe de rang, calendrier, bilan mensuel, records et récompenses."),
                    "image": f"{BASE}/joueur/{slug}/analyse/carte.png" if site.per_user.get(uid) else None, "card": True}, p=who, level=acc.get("summoner_level"), selected=selected,
                    accounts=[{"slug": aslugs[a["puuid"]], "riot_id": logic.format_riot_id(a.get("game_name"), a.get("tag_line"))} for a in accs],
                    key=key, year=year, years=years, cur_year=cur, label=label, cal=cal, u=url, v=view, pending=res is None,
                    rank_now={"label": logic.format_rank(acc.get("solo_tier"), acc.get("solo_division")), "tier": acc.get("solo_tier"),
                              "lp": acc.get("solo_lp")},
                    rank_acc=logic.format_riot_id(acc.get("game_name"), acc.get("tag_line")),
                    season_n=_season_n(site, uid, sel_puuid), MONTHS=season.MONTHS_SHORT,
                    vol_colors=season.VOLUME_COLORS, wr_colors=season.WR_COLORS, empty_cell=season.EMPTY_CELL)

    @router.get("/joueur/{slug}/collection")
    async def player_collection_page(request: Request, slug: str, compte: str = "", cat: str = "", tier: str = "", q: str = ""):
        """Onglet « Collection » : défis Riot par joueur (lol-challenges-v1) et maîtrise des champions (cache seul,
        chargement en tâche de fond si absent/périmé). Compte ou membre masqué : 404."""
        site = await Site(module).load()
        site.use_bank = True
        tgt = _analysis_target(site, slug, compte)
        if tgt is None:
            return page(request, site, "lol/public_404.html", "", status_code=404)
        uid, accs, aslugs, selected, acc = tgt
        puuid = acc["puuid"]
        plat = logic.normalize_platform(acc.get("platform") or "")
        cached = await module.repo.riot_challenges(puuid)
        ld = rchal.loader(module)
        if (cached is None or rchal.is_stale(cached["fetched_at"], logic.now_ts())) and ld.can_try(puuid, logic.now_ts()):
            ld.spawn(puuid)
        cfgs = await module.repo.riot_challenge_configs(plat)
        col = rchal.view_model(cached, cfgs, lang=current_locale(), cat=cat, tier=tier, q=q, now=site.now)
        mastery_view = await _mastery_view(site, acc, site.bank)
        sel_puuid = acc["puuid"] if selected else None

        def url(**kw: Any) -> str:
            cur = {"compte": selected, "cat": col["cat"], "tier": col["tier"], "q": col["q"]}
            cur.update(kw)
            return "?" + "&".join(f"{k}={quote_plus(str(v))}" for k, v in cur.items() if v not in ("", None))

        who = dict(site.player(uid), riot_id=logic.format_riot_id(acc.get("game_name"), acc.get("tag_line")))
        cat_options = [(c, rchal.CAT_LABELS[c]) for c in rchal.CATS]
        tier_options = [(t, rchal.TIER_LABELS[t]) for t in reversed(rchal.TIERS[1:])]
        desc = (_("Collection de %(name)s : %(pts)s points de défis Riot", name=who["name"], pts=col["total"]["cur_txt"])
                if col["loaded"] and col["total"] else _("Collection et défis Riot de %(name)s", name=who["name"]))
        return page(
            request, site, "lol/public_collection.html", "",
            og={"title": _("Collection de %(name)s · %(guild)s", name=who["name"], guild=_guild_name(module)),
                "description": desc, "image": f"{BASE}/joueur/{slug}/analyse/carte.png" if site.per_user.get(uid) else None, "card": True},
            p=who, level=acc.get("summoner_level"), selected=selected,
            accounts=[{"slug": aslugs[a["puuid"]], "riot_id": logic.format_riot_id(a.get("game_name"), a.get("tag_line"))} for a in accs],
            season_n=_season_n(site, uid, sel_puuid), col=col, mastery=mastery_view,
            cat_options=cat_options, tier_options=tier_options, u=url,
        )

    def _same_origin(request: Request, site: Site) -> bool:
        from urllib.parse import urlparse
        from discordiabot.web.security import _origin_ok
        allowed = {request.headers.get("host", "").lower(), urlparse(str(site.cfg.get("public_url") or "")).netloc.lower()} - {""}
        return _origin_ok({k: v for k, v in request.scope.get("headers", [])}, allowed)

    @router.post("/joueur/{slug}/analyse/coach")
    async def player_analysis_coach(request: Request, slug: str, n: str = "10", ref: str = "adversaires", compte: str = "",
                                    file: str = "all", champion: str = "", vs: str = ""):
        """Bouton « Générer le bilan IA » : lance la génération en tâche de fond (jamais dans la requête) puis revient sur
        la carte. Route « lourde » (limite de débit dédiée, comme tout POST public). Compte ou membre masqué : 404."""
        site = await Site(module).load()
        if not _same_origin(request, site):
            return Response(_("Requête refusée (origine inattendue)."), status_code=403)
        site.use_bank = True
        ctx = await _analysis_ctx(site, slug, n, ref, compte, file, champion, vs)
        if ctx is None:
            return page(request, site, "lol/public_404.html", "", status_code=404)
        facts, scope, key = ctx["_coach"]
        back = RedirectResponse(f"{BASE}/joueur/{slug}/analyse{ctx['u']()}#coach", status_code=303)
        v = ctx["coach"]
        if facts is None or v["state"] in ("off", "nourl", "few", "pending"):
            return back
        form = await request.form()
        force = str(form.get("force") or "") == "1"
        if v["state"] == "ready" and not (force and v.get("can_regen")):
            return back
        svc = coach.of(module)
        s = coach.ollama.settings(site.cfg)
        if svc.lock.locked():
            svc.last[key] = ("busy", _("Un autre bilan est en cours de génération : réessayez dans un instant."), logic.now_ts())
        elif svc.used_last_hour(logic.now_ts()) >= s["max_per_hour"]:
            svc.last[key] = ("limit", _("Limite de %(max_per_hour)s bilans par heure atteinte : réessayez plus tard.", max_per_hour=s['max_per_hour']), logic.now_ts())
        else:
            svc.spawn(key, scope, facts, force=force, spec={"universe": champai.universe(champdata.of(module.dd).champs)})
        return back

    @router.get("/joueur/{slug}/analyse/coach/etat")
    async def player_analysis_coach_state(slug: str, k: str = "", n: str = "10", file: str = "all", champion: str = "",
                                          compte: str = ""):
        """Sondage léger de la carte Coach IA (JSON) : relit l'état, ne génère rien, n'appelle jamais le serveur d'IA."""
        site = await Site(module).load()
        tgt = _analysis_target(site, slug, compte)
        if tgt is None or not re.fullmatch(r"[0-9a-f]{24}:[0-9a-f]{24}", k or ""):
            return Response(status_code=404)
        count, queue = prof.parse_period(n), prof.parse_queue(file)
        champion = champion if CHAMP_OK.match(champion or "") else ""
        scope = coach.scope_of(tgt[4]["puuid"], count, queue, champion)
        if not k.startswith(scope + ":"):
            return Response(status_code=404)
        v = await coach.of(module).view(site.cfg, k, scope, insufficient=False)
        return Response(json.dumps(coach.poll_payload(v), default=str), media_type="application/json", headers={"Cache-Control": "no-store"})

    @router.post("/joueur/{slug}/analyse/coach/question")
    async def player_analysis_coach_question(request: Request, slug: str, n: str = "10", ref: str = "adversaires",
                                             compte: str = "", file: str = "all", champion: str = "", vs: str = ""):
        """« Demandez à vos statistiques » : question libre sur les faits calculés de la page Analyse."""
        site = await Site(module).load()
        if not _same_origin(request, site):
            return Response(_("Requête refusée (origine inattendue)."), status_code=403)
        site.use_bank = True
        ctx = await _analysis_ctx(site, slug, n, ref, compte, file, champion, vs)
        if ctx is None:
            return page(request, site, "lol/public_404.html", "", status_code=404)
        ask_facts, ask_scope = ctx["_ask"]
        wants_json = "application/json" in (request.headers.get("accept") or "").lower()
        form = await request.form()
        q = coach.clean_question(form.get("q"))
        back = RedirectResponse(f"{BASE}/joueur/{slug}/analyse{ctx['u']()}#coach-ask", status_code=303)
        if not q:
            if wants_json:
                return Response(json.dumps({"state": "error", "code": "empty_question",
                                            "msg": _("Posez une question courte sur vos statistiques (entre 3 et 180 caractères).")}),
                                status_code=400, media_type="application/json", headers={"Cache-Control": "no-store"})
            return back
        if ask_facts is None:
            v = ctx["ask"]
            if wants_json:
                return Response(json.dumps(coach.poll_payload(v), default=str), media_type="application/json",
                                headers={"Cache-Control": "no-store"})
            return back
        ask_key = coach.key_of(ask_scope, coach.ask_fingerprint(ask_facts, coach.normalize_question(q)))
        svc = coach.of(module)
        v = await svc.view(site.cfg, ask_key, ask_scope, insufficient=False)
        if v["state"] not in ("off", "nourl", "few", "pending", "ready"):
            s = coach.ollama.settings(site.cfg)
            if svc.lock.locked():
                svc.last[ask_key] = ("busy", _("Un autre bilan est en cours de génération : réessayez dans un instant."), logic.now_ts())
            elif svc.used_last_hour(logic.now_ts()) >= s["max_per_hour"]:
                svc.last[ask_key] = ("limit", _("Limite de %(max_per_hour)s bilans par heure atteinte : réessayez plus tard.", max_per_hour=s['max_per_hour']), logic.now_ts())
            else:
                spec = {
                    "system": coach.ASK_SYSTEM,
                    "prompt": coach.ask_user_prompt(ask_facts, q),
                    "max_words": coach.ASK_MAX_WORDS,
                    "max_chars": coach.ASK_ANSWER_CHARS,
                    "min_keep": 1,
                    "neutral": coach.ASK_NEUTRAL,
                    "universe": champai.universe(champdata.of(module.dd).champs),
                }
                svc.spawn(ask_key, ask_scope, ask_facts, spec=spec)
            v = await svc.view(site.cfg, ask_key, ask_scope, insufficient=False)
        if wants_json:
            payload = coach.poll_payload(v)
            payload["key"] = ask_key
            payload["question"] = q
            payload["poll"] = f"{BASE}/joueur/{slug}/analyse/coach/question/etat{ctx['u'](ref='', vs='')}&k={ask_key}"
            return Response(json.dumps(payload, default=str), media_type="application/json", headers={"Cache-Control": "no-store"})
        return RedirectResponse(f"{BASE}/joueur/{slug}/analyse{ctx['u'](ask=ask_key, q=q)}#coach-ask", status_code=303)

    @router.get("/joueur/{slug}/analyse/coach/question/etat")
    async def player_analysis_coach_question_state(slug: str, k: str = "", n: str = "10", file: str = "all",
                                                   champion: str = "", compte: str = ""):
        """Sondage léger de « Demandez à vos statistiques » (JSON) : lecture seule, aucun appel Ollama."""
        site = await Site(module).load()
        tgt = _analysis_target(site, slug, compte)
        if tgt is None or not re.fullmatch(r"[0-9a-f]{24}:[0-9a-f]{24}", k or ""):
            return Response(status_code=404)
        count, queue = prof.parse_period(n), prof.parse_queue(file)
        champion = champion if CHAMP_OK.match(champion or "") else ""
        scope = coach.ask_scope_of(tgt[4]["puuid"], count, queue, champion)
        if not k.startswith(scope + ":"):
            return Response(status_code=404)
        v = await coach.of(module).view(site.cfg, k, scope, insufficient=False)
        return Response(json.dumps(coach.poll_payload(v), default=str), media_type="application/json", headers={"Cache-Control": "no-store"})

    @router.get("/joueur/{slug}/analyse/carte.png")
    async def player_analysis_card(slug: str, n: str = "20", file: str = "all", compte: str = ""):
        """Carte image à partager (Pillow). Route « lourde » (limite de débit dédiée) ; compte ou membre masqué : 404."""
        site = await Site(module).load()
        tgt = _analysis_target(site, slug, compte)
        if tgt is None:
            return Response(status_code=404)
        res = await module.analysis_card(tgt[4]["puuid"], prof.parse_period(n) if n in ("10", "20", "30") else 20, file)
        if res is None:
            return Response(status_code=404)
        return Response(res["png"], media_type="image/png",
                        headers={"Cache-Control": "private, max-age=600", "Content-Disposition": f'inline; filename="analyse-{slug}.png"'})  # i18n: ok

    def _rank_of(r: dict[str, Any]) -> dict[str, Any]:
        t = (r.get("solo_tier") or "").upper()
        if t not in logic.TIERS:
            return {}
        return {"rank": logic.format_rank(t, r.get("solo_division")), "rank_cls": TIER_CLASS.get(t, ""),
                "rank_tier": t, "rank_div": r.get("solo_division"), "rank_lp": r.get("solo_lp")}

    async def _match_ctx(site: Site, match_id: str):
        """(partie, plateforme, dictionnaire puuid → joueur communautaire, puuid masqués) ou None."""
        if not detail.MATCH_OK.match(match_id or ""):
            return None
        mine = [g for g in site.games if g["match_id"] == match_id]
        if not mine:
            return None
        data = await module.repo.get_full(match_id) or await module.repo.get_match(match_id)
        if not data:
            return None
        by_puuid = {r["puuid"]: {**site.player(r["user_id"]), **_rank_of(r)} for r in site.visible_accounts}
        hidden = set(site.hidden_puuids)
        platform = site.by_uid[mine[0]["user_id"]].get("platform") or ""
        return data, platform, by_puuid, hidden

    @router.get("/partie/{match_id}")
    async def match_page(request: Request, match_id: str, msg: str = "", j: str = "", r: str = "", t: str = ""):
        site = await Site(module).load()
        ctx = await _match_ctx(site, match_id)
        if ctx is None:
            return page(request, site, "lol/public_404.html", "", status_code=404)
        data, platform, by_puuid, hidden = ctx
        clips_list = await module.match_clips(match_id, hidden_uids=site.hidden_ids, site=site)
        ld, tl_ld = detail.loader(module), detail.timeline_loader(module)
        full = bool(data.get("full"))
        poll = detail.parse_poll(r) > 0  # interrogation du rafraîchissement automatique : jamais de nouveau chargement
        spawned_full = spawned_tl = False
        if not poll and (not full or detail.needs_upgrade(data)) and ld.can_try(match_id, site.now):
            ld.spawn(match_id, platform)  # détail complet, ou rechargement unique d'une partie à l'ancien format
            spawned_full = True
        try:
            tips.of(module.dd).schedule_refresh()  # infobulles Data Dragon : tâche de fond, jamais bloquant
        except Exception:  # noqa: BLE001
            pass
        timeline = await module.repo.get_timeline(match_id) if full else None
        tl_old = full and detail.tl_needs_upgrade(timeline)  # sans positions : rechargée une fois, en fond
        if not poll and (timeline is None or tl_old) and tl_ld.can_try(match_id, site.now):
            tl_ld.spawn(match_id, platform)  # chronologie : une tentative en fond, plafonds et verrou existants
            spawned_tl = full
        sel = int(j) if j.isdigit() and len(j) < 3 else 0
        # rangs des adversaires : cache d'abord ; chargement en fond (une tentative par partie et par 30 min)
        others = [p.get("puuid") for p in (data.get("info") or {}).get("participants") or []
                  if p.get("puuid") and p.get("puuid") not in by_puuid and p.get("puuid") not in hidden]
        try:
            cached = await module.repo.get_ranks(others)
            if ranks.stale_or_missing(cached, others, site.now):
                ranks.loader(module).spawn(match_id, platform, others)
        except Exception:  # noqa: BLE001 — les rangs ne doivent jamais casser la page
            cached = {}
        view = matchview.build(site, data, by_puuid, hidden, timeline, sel, f"{BASE}/partie/{match_id}", cached)
        view["clips"] = clips_list
        if clips_list:
            tabs = list(view.get("tabs") or [("vue", _("Vue d'ensemble"))])
            view["tabs"] = tabs[:1] + [("clips", _("Temps forts"))] + tabs[1:]
        mt = og.match_text(site, match_id)
        if view.get("replay"):  # fond de carte local (repli : fond dessiné), progression du rattrapage des positions
            view["replay"]["map"] = site.icon("map", "map11")
            view["replay"]["catchup"] = (getattr(module, "backfill_state", None) or {}).get("pos")
            view["replay"]["loading"] = bool(tl_old and (spawned_tl or tl_ld.active(match_id, site.now)))
            if view["replay"].get("state") == "ok":
                raw_t = int(t) if t.isdigit() and len(t) < 6 else 0
                init_t = min(max(raw_t, 0), int(view["replay"].get("dur") or 0))
                view["replay"]["init_t"] = init_t
                view["replay"]["payload"]["t0"] = init_t
        tl_loading = full and timeline is None and match_id in tl_ld.locks and tl_ld.locks[match_id].locked()
        refresh = detail.refresh_needed(
            full=full, upgrading=detail.needs_upgrade(data), timeline=timeline is not None and not tl_old,
            tl_empty=bool(timeline and timeline.get("empty")),
            full_active=spawned_full or ld.active(match_id, site.now),
            tl_active=spawned_tl or tl_ld.active(match_id, site.now))
        return page(request, site, "lol/public_match.html", "", match_id=match_id, v=view, msg=msg,
                    og={"title": f"{mt[0]} · {_guild_name(module)}", "description": mt[1], "image": f"{BASE}/partie/{match_id}/carte.png", "card": True}
                    if mt else None,
                    refresh=refresh, poll=poll, refresh_delays=list(detail.REFRESH_DELAYS),
                    upgrading=detail.needs_upgrade(data),
                    loading=not view["full"] and match_id in ld.locks and ld.locks[match_id].locked(),
                    tl_state="ok" if view["timeline"] else ("empty" if timeline and timeline.get("empty") else
                                                           ("loading" if tl_loading else "none")))

    @router.post("/partie/{match_id}/charger")
    async def match_load(request: Request, match_id: str):
        site = await Site(module).load()
        ctx = await _match_ctx(site, match_id)
        if ctx is None:
            return page(request, site, "lol/public_404.html", "", status_code=404)
        status = await detail.loader(module).load(match_id, ctx[1], force=True)
        msg = {"ok": "", "cached": "", "busy": "busy", "recent": "recent", "cap": "cap"}.get(status, "err")
        return RedirectResponse(f"{BASE}/partie/{match_id}" + (f"?msg={msg}" if msg else ""), status_code=303)

    @router.post("/partie/{match_id}/chronologie")
    async def timeline_load(request: Request, match_id: str):
        site = await Site(module).load()
        ctx = await _match_ctx(site, match_id)
        if ctx is None:
            return page(request, site, "lol/public_404.html", "", status_code=404)
        if not ctx[0].get("full"):  # la chronologie s'appuie sur le détail complet
            return RedirectResponse(f"{BASE}/partie/{match_id}?msg=terr", status_code=303)
        status = await detail.timeline_loader(module).load(match_id, ctx[1], force=True)
        msg = {"ok": "", "cached": "", "busy": "tbusy", "recent": "tbusy", "cap": "tcap"}.get(status, "terr")
        return RedirectResponse(f"{BASE}/partie/{match_id}" + (f"?msg={msg}" if msg else "") + "#chronologie",
                                status_code=303)

    def _png(png: bytes) -> Response:
        return Response(png, media_type="image/png", headers=og.HEADERS)

    @router.get("/carte.png")
    async def site_card():
        """Image d'aperçu du site (aucune donnée de membre) ; mémo court."""
        guild = _guild_name(module)
        png = og.memo(("site", guild))
        if png is None:
            png = og.remember(("site", guild), await asyncio.to_thread(card.render_site_card, guild))
        return _png(png)

    @router.get("/soiree/{eid}/carte.png")
    async def evening_card(eid: str):
        """Carte de soirée 1200x630. Membres masqués déjà exclus par ``Site`` à CHAQUE requête, avant le mémo."""
        site = await Site(module).load()
        ev = soirees.by_id(await soirees.load(site), eid) if evenings.valid_id(eid) else None
        if ev is None:
            return Response(status_code=404)
        data = og.evening_card_data(site, ev, soirees.card(site, ev))
        key = og.evening_key(data)
        png = og.memo(key)
        if png is None:
            png = og.remember(key, await asyncio.to_thread(card.render_evening_card, data))
        return _png(png)

    @router.get("/semaine/carte.png")
    async def week_card(s: str = ""):
        """Carte de la semaine 1200x630. Membres masqués exclus par ``Site`` à CHAQUE requête, avant le mémo."""
        site = await Site(module).load()
        res = await weekly.load(site, s or None) if (not s or weekly.valid_key(s)) else {"W": None}
        W = res["W"]
        if W is None:
            return Response(status_code=404)
        data = og.week_card_data(site, W, weekly.view(site, W))
        key = og.week_key_of(data)
        png = og.memo(key)
        if png is None:
            png = og.remember(key, await asyncio.to_thread(card.render_week_card, data))
        return _png(png)

    @router.get("/partie/{match_id}/carte.png")
    async def match_og_card(match_id: str):
        """Carte de partie (carte Discord existante recadrée 1200x630) : cache disque d'icônes seulement, aucun appel réseau.
        Partie inconnue ou joueurs masqués : 404 (vérifié à chaque requête, avant le mémo)."""
        site = await Site(module).load()
        grp = site.group_of.get(match_id) if detail.MATCH_OK.match(match_id or "") else None
        match = site._data.get(match_id)
        if not grp or not match:
            return Response(status_code=404)
        rows = {r["puuid"]: r for r in site.visible_accounts}
        friends = [dict(rows[e["puuid"]]) for e in grp["members"] if e["puuid"] in rows][:card.MAX_ROWS]
        if not friends:
            return Response(status_code=404)
        directory = getattr(module.dd, "directory", None)
        icons = card.local_icons(directory, card.icon_keys(match, friends, module.dd))
        try:
            data = card.build_card_data(match, friends, module.dd, icons)
        except ValueError:
            return Response(status_code=404)
        key = ("match", match_id, og.digest({k: v for k, v in data.items() if k != "rows"} | {"rows": [
            {k: v for k, v in r.items() if k not in ("champ_icon", "items", "spells")} | {"ic": bool(r.get("champ_icon"))} for r in data["rows"]]}))
        png = og.memo(key)
        if png is None:
            def draw() -> bytes:
                return card.render_match_og(card.render_match_card(data))
            png = og.remember(key, await asyncio.to_thread(draw))
        return _png(png)

    @router.get("/sitemap.xml")
    async def sitemap():
        site = await Site(module).load()
        base = clean_public_url(site.cfg.get("public_url"))
        if not base:
            return Response(status_code=404)
        return Response(og.sitemap_xml(base, site), media_type="application/xml", headers={"Cache-Control": "public, max-age=3600"})

    @router.get("/icone/{kind}/{filename}")
    async def icon(kind: str, filename: str):
        name, _, ext = filename.rpartition(".")
        path = icon_file(getattr(module.dd, "directory", None), kind, name) if kind in assets.KINDS else None
        if path is None or ext != assets.KINDS[kind]:
            return Response(status_code=404)
        return FileResponse(path, media_type=assets.MEDIA[ext], headers={"Cache-Control": "public, max-age=86400"})

    @router.get("/clips/{filename}")
    async def match_clip_file(filename: str):
        from .clips import clip_file_path
        row = await module.clip_by_filename(filename)
        if not row or row.get("status") != "attached":
            return Response(status_code=404)
        hidden_uids = await module.repo.hidden_ids()
        if str(row["user_id"]) in hidden_uids:
            return Response(status_code=404)
        path = clip_file_path(filename, module.clips_folder())
        if path is None:
            return Response(status_code=404)
        return FileResponse(path, media_type=str(row.get("mime") or "video/mp4"),
                            headers={"Cache-Control": "public, max-age=86400"})

    @router.get("/static/{filename}")
    async def static(request: Request, filename: str):
        if filename not in STATIC_FILES or not (STATIC / filename).is_file():
            return Response(status_code=404)
        cc = "public, max-age=2592000, immutable" if (request.query_params.get("v") or filename.endswith(".woff2")) else "public, max-age=2592000"
        return FileResponse(STATIC / filename, media_type=STATIC_FILES[filename], headers={"Cache-Control": cc})

    return router
