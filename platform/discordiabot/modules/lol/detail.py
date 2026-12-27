"""Détail public d'une partie : chargement paresseux de la partie complète (match-v5) et modèle d'affichage.

Garde-fous : un verrou par partie, un délai entre deux tentatives sur la même partie et un plafond global de
chargements par heure (réglable : full_loads_per_hour). Jamais d'appel Riot dans le chemin de la requête.
"""
from __future__ import annotations

import asyncio
import json
import re
from collections import deque
from typing import TYPE_CHECKING, Any

from . import fine, logic
from .riot import RiotError
from discordiabot.i18n import _, lazy_gettext

if TYPE_CHECKING:
    from .module import LolModule

MATCH_OK = re.compile(r"^[A-Za-z0-9]{2,8}_[0-9]{3,15}$")
RETRY_AFTER = 600.0
#: version du stockage compact : 2 = dégâts détaillés, runes, objectifs étendus ; 3 = bannissements d'équipe ;
#: 4 = statistiques fines (``ch`` = liste blanche de ``challenges``, temps passé mort, plus longue vie)
#: (les parties d'une version antérieure sont rechargées une seule fois, en fond)
FULL_VERSION = 5
FULL_KEYS = logic.PARTICIPANT_KEYS + (
    "totalDamageTaken", "damageDealtToObjectives", "wardsPlaced", "wardsKilled",
    "firstTowerKill", "turretKills", "inhibitorKills", "totalHeal", "timeCCingOthers", "visionWardsBoughtInGame",
    "individualPosition", "participantId",
    "physicalDamageDealtToChampions", "magicDamageDealtToChampions", "trueDamageDealtToChampions",
    "damageSelfMitigated", "damageDealtToTurrets", "damageDealtToBuildings", "totalHealsOnTeammates",
    "totalDamageShieldedOnTeammates", "totalTimeCCDealt", "goldSpent", "detectorWardsPlaced", "turretTakedowns",
    "inhibitorTakedowns", "dragonKills", "baronKills", "objectivesStolen", "largestMultiKill", "killingSprees",
    "firstTowerAssist", "firstBloodAssist", "timePlayed", "totalDamageDealt",
    "playerAugment1", "playerAugment2", "playerAugment3", "playerAugment4",
    "playerSubteamId", "subteamPlacement") + fine.BASE_EXTRA
OBJECTIVES = ("baron", "dragon", "riftHerald", "tower", "inhibitor", "horde", "atakhan", "champion")


def compact_perks(perks: Any) -> dict[str, list[int]] | None:
    """Runes réduites : p = [arbre principal, 4 runes], s = [arbre secondaire, 2 runes], st = 3 bonus de stats."""
    if not isinstance(perks, dict):
        return None
    out: dict[str, list[int]] = {}
    for st in perks.get("styles") or []:
        if not isinstance(st, dict):
            continue
        key = "p" if st.get("description") == "primaryStyle" else ("s" if st.get("description") == "subStyle" else None)
        if key:
            out[key] = [int(st.get("style") or 0)] + [int(x.get("perk") or 0) for x in st.get("selections") or []
                                                      if isinstance(x, dict)]
    sp = perks.get("statPerks")
    if isinstance(sp, dict):
        out["st"] = [int(sp.get(k) or 0) for k in ("offense", "flex", "defense")]
    return out or None
TEAM_NAMES = {100: lazy_gettext("Équipe bleue"), 200: lazy_gettext("Équipe rouge")}


def compact_full(raw: dict[str, Any]) -> dict[str, Any]:
    """Partie complète réduite (participants étendus + objectifs d'équipe), prête à être stockée."""
    data = logic.trim_match(raw)
    info = raw.get("info") or {}
    parts = []
    for p in info.get("participants") or []:
        row = {k: p.get(k) for k in FULL_KEYS if k in p}
        perks = compact_perks(p.get("perks"))
        if perks:
            row["perks"] = perks
        ch = fine.compact_challenges(p)
        if ch is not None:  # absent : partie sans ``challenges`` (aucune statistique fine inventée)
            row["ch"] = ch
        pg = fine.compact_pings(p)
        if pg:
            row["pg"] = pg
        parts.append(row)
    data["info"]["participants"] = parts
    teams = []
    for t in info.get("teams") or []:
        obj = t.get("objectives") or {}
        bans = sorted(({"championId": int(b.get("championId") or 0), "pickTurn": int(b.get("pickTurn") or 0)}
                       for b in t.get("bans") or [] if isinstance(b, dict) and int(b.get("championId") or 0) > 0),
                      key=lambda b: b["pickTurn"])[:10]
        teams.append({"teamId": t.get("teamId"), "win": t.get("win"), "bans": bans,
                      "objectives": {k: {"first": bool((obj.get(k) or {}).get("first")),
                                         "kills": int((obj.get(k) or {}).get("kills") or 0)}
                                     for k in OBJECTIVES if k in obj}})
    data["info"]["teams"] = teams
    data["full"] = True
    data["v"] = FULL_VERSION
    return data


def needs_upgrade(data: dict[str, Any] | None) -> bool:
    """Partie complète stockée avant l'enrichissement : à recharger une fois."""
    return bool(data and data.get("full") and int(data.get("v") or 1) < FULL_VERSION)


#: types d'événements de chronologie conservés
TL_MONSTERS = {"DRAGON": "dragon", "BARON_NASHOR": "baron", "RIFTHERALD": "herald", "HORDE": "horde",
               "ATAKHAN": "atakhan"}


DEATH_CAP, WARD_CAP = 100, 160
#: type de balise → code compact (1 trinket jaune, 2 balise de contrôle, 3 balise de vision, 4 trinket bleu, 0 autre)
WARD_TYPES = {"YELLOW_TRINKET": 1, "CONTROL_WARD": 2, "SIGHT_WARD": 3, "BLUE_TRINKET": 4}


def _pos(raw: Any) -> tuple[int, int] | None:
    """Position de carte (0 à 14870) réduite en centaines d'unités ; None si absente ou hors carte."""
    if not isinstance(raw, dict):
        return None
    try:
        x, y = int(raw["x"]) // 100, int(raw["y"]) // 100
    except (KeyError, TypeError, ValueError):
        return None
    return (x, y) if 0 <= x <= 149 and 0 <= y <= 149 else None


#: version de la chronologie compacte : absente (1) = sans positions des joueurs ; 2 = ``pp`` (positions par minute),
#: ``ev`` (événements positionnés) et ``lt`` (instant de la dernière image). Les anciennes sont rechargées une fois, en fond.
TL_VERSION = 2
#: événements positionnés du replay : plafond global, dont plaques de tourelle (plafond propre)
EV_CAP, PLATE_CAP = 190, 24
EV_MONSTERS = {"DRAGON": "d", "BARON_NASHOR": "b", "RIFTHERALD": "h", "HORDE": "v", "ATAKHAN": "a"}
#: sous-types de dragon → code entier (0 = inconnu) dans ``ev``
DRAGON_SUBS = ("FIRE_DRAGON", "WATER_DRAGON", "EARTH_DRAGON", "AIR_DRAGON", "HEXTECH_DRAGON", "CHEMTECH_DRAGON",
               "ELDER_DRAGON")


def _pp(raw: Any) -> tuple[int, int] | None:
    """Position réduite au plus proche en centaines d'unités (0 à 149) ; None si absente."""
    if not isinstance(raw, dict):
        return None
    try:
        x, y = round(int(raw["x"]) / 100), round(int(raw["y"]) / 100)
    except (KeyError, TypeError, ValueError):
        return None
    return min(max(x, 0), 149), min(max(y, 0), 149)


#: taille maximale (octets JSON) de ``pp`` + ``ev`` par partie : au-delà, plaques puis derniers kills sont abandonnés
POS_BUDGET = 11_000


def _fit_events(pp: list, ev: list[list[Any]]) -> list[list[Any]]:
    """Borne la taille de ``pp`` + ``ev`` (POS_BUDGET) : on retire d'abord les plaques, puis les kills les plus tardifs ;
    les objectifs épiques et les bâtiments sont gardés en priorité."""
    def size(items: list) -> int:
        return len(json.dumps(pp, separators=(",", ":"), default=str)) + len(json.dumps(items, separators=(",", ":"), default=str))
    ev = list(ev)
    if size(ev) <= POS_BUDGET:
        return ev
    ev = [e for e in ev if e[1] != "p"]
    while ev and size(ev) > POS_BUDGET:
        idx = next((i for i in range(len(ev) - 1, -1, -1) if ev[i][1] == "k"), None)
        ev.pop(idx if idx is not None else len(ev) - 1)
    return ev


def tl_needs_upgrade(tl: dict[str, Any] | None) -> bool:
    """Chronologie stockée avant les positions (sans ``tv`` 2) : à recharger une fois. Une chronologie « introuvable »
    (``empty``) n'est pas concernée : elle suit son propre délai."""
    return bool(tl and not tl.get("empty") and int(tl.get("tv") or 1) < TL_VERSION)


def compact_timeline(raw: dict[str, Any]) -> dict[str, Any]:
    """Chronologie réduite : f = une ligne par minute, 10 joueurs × [or, xp, niveau, sbires] ; e = événements clés ;
    pp = positions par minute (10 paires [x, y] en centaines d'unités, dans l'ordre des participantId) ; ev = événements
    positionnés [t, type, x, y, …] (k : tueur, victime, assistants… ; d/b/h/v/a : tueur, équipe[, sous-type] ; t/i :
    tueur, équipe détruite ; p : équipe) ; lt = instant (s) de la dernière image ; tv = version.

    Les joueurs sont repérés par leur participantId (1 à 10), jamais par puuid."""
    info = raw.get("info") or {}
    frames, events = [], []
    skills: dict[int, list[int]] = {}
    buys: dict[int, list[list[int]]] = {}
    deaths: list[list[int]] = []   # [t, x, y, victime, tueur], x et y en centaines d'unités de carte (0 à 149)
    wards: list[list[int]] = []    # [t, x, y, joueur, type] : seulement si Riot fournit la position de la balise
    pps: list[list[list[int]]] = []
    evp: list[list[Any]] = []
    plates = 0
    for fr in info.get("frames") or []:
        pf = fr.get("participantFrames") or {}
        row = []
        for pid in range(1, 11):
            x = pf.get(str(pid)) or {}
            row.append([int(x.get("totalGold") or 0), int(x.get("xp") or 0), int(x.get("level") or 0),
                        int(x.get("minionsKilled") or 0) + int(x.get("jungleMinionsKilled") or 0)])
        frames.append(row)
        pps.append([list(_pp((pf.get(str(pid)) or {}).get("position")) or (-1, -1)) for pid in range(1, 11)])
        for e in fr.get("events") or []:
            t, typ = int((e.get("timestamp") or 0) // 1000), e.get("type")
            ep = _pp(e.get("position"))
            if ep and typ == "CHAMPION_KILL" and len(evp) < EV_CAP:
                evp.append([t, "k", ep[0], ep[1], int(e.get("killerId") or 0), int(e.get("victimId") or 0)]
                           + [int(x) for x in e.get("assistingParticipantIds") or []][:4])
            elif ep and typ == "ELITE_MONSTER_KILL" and e.get("monsterType") in EV_MONSTERS and len(evp) < EV_CAP:
                item: list[Any] = [t, EV_MONSTERS[e["monsterType"]], ep[0], ep[1], int(e.get("killerId") or 0),
                                   int(e.get("killerTeamId") or 0)]
                if e["monsterType"] == "DRAGON":
                    sub = str(e.get("monsterSubType") or "")
                    item.append(DRAGON_SUBS.index(sub) + 1 if sub in DRAGON_SUBS else 0)
                evp.append(item)
            elif ep and typ == "BUILDING_KILL" and len(evp) < EV_CAP:
                evp.append([t, "i" if e.get("buildingType") == "INHIBITOR_BUILDING" else "t", ep[0], ep[1],
                            int(e.get("killerId") or 0), int(e.get("teamId") or 0)])
            elif ep and typ == "TURRET_PLATE_DESTROYED" and plates < PLATE_CAP:
                plates += 1
                evp.append([t, "p", ep[0], ep[1], int(e.get("teamId") or 0)])
            if typ == "CHAMPION_KILL":
                pos = _pos(e.get("position"))
                if pos and 1 <= int(e.get("victimId") or 0) <= 10 and len(deaths) < DEATH_CAP:
                    deaths.append([t, pos[0], pos[1], int(e["victimId"]), int(e.get("killerId") or 0)])
                events.append({"t": t, "k": "kill", "a": int(e.get("killerId") or 0), "v": int(e.get("victimId") or 0),
                               "s": [int(x) for x in e.get("assistingParticipantIds") or []][:4],
                               "g": int(e.get("shutdownBounty") or 0)})
            elif typ == "ELITE_MONSTER_KILL" and e.get("monsterType") in TL_MONSTERS:
                events.append({"t": t, "k": TL_MONSTERS[e["monsterType"]], "a": int(e.get("killerId") or 0),
                               "tm": int(e.get("killerTeamId") or 0), "m": str(e.get("monsterSubType") or "")[:30]})
            elif typ == "BUILDING_KILL":
                events.append({"t": t, "k": "inhib" if e.get("buildingType") == "INHIBITOR_BUILDING" else "tower",
                               "a": int(e.get("killerId") or 0), "tm": int(e.get("teamId") or 0),
                               "l": str(e.get("laneType") or "")[:12]})
            elif typ == "WARD_PLACED":
                pos = _pos(e.get("position"))
                pid = int(e.get("creatorId") or 0)
                if pos and 1 <= pid <= 10 and len(wards) < WARD_CAP:
                    wards.append([t, pos[0], pos[1], pid, WARD_TYPES.get(str(e.get("wardType") or ""), 0)])
            elif typ == "SKILL_LEVEL_UP" and e.get("levelUpType", "NORMAL") == "NORMAL":
                slot, pid = int(e.get("skillSlot") or 0), int(e.get("participantId") or 0)
                if 1 <= slot <= 4 and 1 <= pid <= 10 and len(skills.setdefault(pid, [])) < 18:
                    skills[pid].append(slot)
            elif typ == "ITEM_PURCHASED" and 1 <= int(e.get("participantId") or 0) <= 10 and int(e.get("itemId") or 0) > 0:
                buys.setdefault(int(e["participantId"]), []).append([t, int(e["itemId"])])
            elif typ == "ITEM_UNDO" and 1 <= int(e.get("participantId") or 0) <= 10:
                lst = buys.get(int(e["participantId"])) or []
                for i in range(len(lst) - 1, -1, -1):  # l'annulation retire le dernier achat de cet objet
                    if lst[i][1] == int(e.get("beforeId") or 0):
                        del lst[i]
                        break
            elif typ == "CHAMPION_SPECIAL_KILL" and e.get("killType") == "KILL_MULTI" and int(e.get("multiKillLength") or 0) >= 3:
                events.append({"t": t, "k": "multi", "a": int(e.get("killerId") or 0),
                               "n": int(e.get("multiKillLength") or 0)})
    out: dict[str, Any] = {"v": 1, "tv": TL_VERSION, "f": frames, "e": events[:400], "dp": deaths}
    if any(q[0] >= 0 for fr_ in pps for q in fr_):  # positions : absentes si Riot n'en a fourni aucune
        out["pp"] = pps
        out["ev"] = _fit_events(pps, sorted(evp, key=lambda q: q[0]))
        frs = info.get("frames") or []
        out["lt"] = int(((frs[-1].get("timestamp") if frs else 0) or 0) // 1000)
    if wards:  # absent quand l'API ne donne pas la position des balises : la carte des balises reste indisponible
        out["wp"] = wards
    if skills or buys:  # ordre de montée des sorts (1 = Q … 4 = R) et achats (temps, objet), par participantId
        out["sk"] = {str(k): v for k, v in sorted(skills.items())}
        out["bu"] = {str(k): v[:80] for k, v in sorted(buys.items())}
    return out


#: un chargement tenté depuis moins de ce délai (s), sans échec connu, compte comme « en cours » pour la page
ACTIVE_WINDOW = 45.0
#: rafraîchissement automatique de la page de partie : délais (s) avant chaque interrogation, au plus 3 essais
REFRESH_DELAYS = (4, 8, 15)
_FAILED = ("cap", "nokey", "error", "missing", "recent")


def is_active(lock: Any, tried: float | None, last: str | None, now: float) -> bool:
    """Chargement en cours : verrou pris, ou tentative toute récente dont l'issue n'est pas un échec connu."""
    if lock is not None and lock.locked():
        return True
    return tried is not None and now - tried < ACTIVE_WINDOW and last not in _FAILED


def refresh_needed(*, full: bool, upgrading: bool, timeline: bool, tl_empty: bool,
                   full_active: bool, tl_active: bool) -> bool:
    """La page de partie doit-elle se rafraîchir seule ? Seulement si un chargement est lancé ou en cours."""
    if not full or upgrading:
        return bool(full_active)
    if not timeline and not tl_empty:
        return bool(tl_active)
    return False


def parse_poll(raw: Any) -> int:
    """Paramètre ?r= : numéro d'interrogation (1 à 3) ; 0 = visite normale ; hors bornes ou illisible = 0."""
    s = str(raw or "")
    return int(s) if s.isdigit() and len(s) == 1 and 1 <= int(s) <= len(REFRESH_DELAYS) else 0


class FullLoader:
    def __init__(self, module: "LolModule"):
        self.module = module
        self.locks: dict[str, asyncio.Lock] = {}
        self.tried: dict[str, float] = {}
        self.attempts: deque[float] = deque()
        self.tasks: set[asyncio.Task] = set()
        self.last: dict[str, str] = {}  # dernier résultat par partie (pour l'affichage « chargement en cours »)

    def active(self, match_id: str, now: float) -> bool:
        return is_active(self.locks.get(match_id), self.tried.get(match_id), self.last.get(match_id), now)

    async def cap(self) -> int:
        try:
            return max(0, int((await self.module.get_config()).get("full_loads_per_hour", 20)))
        except (TypeError, ValueError):
            return 20

    def can_try(self, match_id: str, now: float) -> bool:
        return now - self.tried.get(match_id, -1e12) >= RETRY_AFTER

    async def load(self, match_id: str, platform: str, *, force: bool = False, capped: bool = True) -> str:
        """ok | cached | busy | recent | cap | nokey | error | missing.

        capped=False : le rattrapage de fond applique ses propres plafonds (le plafond des pages publiques reste intact)."""
        status = await self._load(match_id, platform, force=force, capped=capped)
        if status not in ("cached", "busy"):
            self.last[match_id] = status
        return status

    async def _load(self, match_id: str, platform: str, *, force: bool, capped: bool) -> str:
        m = self.module
        if not MATCH_OK.match(match_id or ""):
            return "missing"
        cached = await m.repo.get_full(match_id)
        if cached and not needs_upgrade(cached):
            return "cached"
        lock = self.locks.setdefault(match_id, asyncio.Lock())
        if lock.locked():
            return "busy"
        async with lock:
            now = logic.now_ts()
            if not force and not self.can_try(match_id, now):
                return "recent"
            if now - self.tried.get(match_id, -1e12) < 30:  # même un clic manuel ne martèle pas Riot
                return "recent"
            while self.attempts and self.attempts[0] < now - 3600:
                self.attempts.popleft()
            if capped and len(self.attempts) >= await self.cap():
                return "cap"
            self.tried[match_id] = now
            if capped:
                self.attempts.append(now)
            self.last.pop(match_id, None)
            try:
                raw = await m.riot.match(match_id, logic.normalize_platform(platform), background=True)
            except RiotError as exc:
                return "nokey" if exc.__class__.__name__ in ("KeyMissing", "KeyRejected") else "error"
            except Exception:  # réseau, etc. : la page reste en version réduite
                return "error"
            if not raw or not (raw.get("info") or {}).get("participants"):
                return "missing"
            await m.repo.save_full(match_id, compact_full(raw), logic.now_ts())
            return "ok"

    def spawn(self, match_id: str, platform: str) -> None:
        """Tâche de fond (non bloquante) : jamais d'exception remontée."""
        async def run():
            try:
                await self.load(match_id, platform)
            except Exception:
                pass
        task = asyncio.get_running_loop().create_task(run())
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)


def loader(module: "LolModule") -> FullLoader:
    ld = getattr(module, "_full_loader", None)
    if ld is None:
        ld = module._full_loader = FullLoader(module)
    return ld


def team_label(team_id: Any) -> str:
    return TEAM_NAMES.get(team_id) or _("Équipe %(team_id)s", team_id=team_id)


class TimelineLoader:
    """Chronologie match-v5 : un seul appel par partie, même plafond/verrou/délai que le détail (timeline_loads_per_hour)."""

    def __init__(self, module: "LolModule"):
        self.module = module
        self.locks: dict[str, asyncio.Lock] = {}
        self.tried: dict[str, float] = {}
        self.attempts: deque[float] = deque()
        self.tasks: set[asyncio.Task] = set()
        self.auto: set[str] = set()  # parties dont la dernière tentative était automatique (un clic manuel reste possible)
        self.last: dict[str, str] = {}

    def active(self, match_id: str, now: float) -> bool:
        return is_active(self.locks.get(match_id), self.tried.get(match_id), self.last.get(match_id), now)

    async def cap(self) -> int:
        try:
            return max(0, int((await self.module.get_config()).get("timeline_loads_per_hour", 10)))
        except (TypeError, ValueError):
            return 10

    def can_try(self, match_id: str, now: float) -> bool:
        return now - self.tried.get(match_id, -1e12) >= RETRY_AFTER

    async def load(self, match_id: str, platform: str, *, force: bool = False, auto: bool = False,
                   capped: bool = True) -> str:
        """ok | cached | busy | recent | cap | nokey | error | missing (capped=False : plafonds du rattrapage de fond)."""
        status = await self._load(match_id, platform, force=force, auto=auto, capped=capped)
        if status not in ("cached", "busy"):
            self.last[match_id] = status
        return status

    async def _load(self, match_id: str, platform: str, *, force: bool, auto: bool, capped: bool) -> str:
        m = self.module
        if not MATCH_OK.match(match_id or ""):
            return "missing"
        old = await m.repo.get_timeline(match_id)
        if old and not tl_needs_upgrade(old):
            return "cached"
        lock = self.locks.setdefault(match_id, asyncio.Lock())
        if lock.locked():
            return "busy"
        async with lock:
            now = logic.now_ts()
            if not force and not self.can_try(match_id, now):
                return "recent"
            if now - self.tried.get(match_id, -1e12) < 30 and not (force and match_id in self.auto):
                return "recent"
            while self.attempts and self.attempts[0] < now - 3600:
                self.attempts.popleft()
            if capped and len(self.attempts) >= await self.cap():
                return "cap"
            self.tried[match_id] = now
            if capped:
                self.attempts.append(now)
            self.last.pop(match_id, None)
            (self.auto.add if auto else self.auto.discard)(match_id)
            try:
                raw = await m.riot.timeline(match_id, logic.normalize_platform(platform), background=True)
            except RiotError as exc:
                return "nokey" if exc.__class__.__name__ in ("KeyMissing", "KeyRejected") else "error"
            except Exception:
                return "error"
            if not raw or not ((raw.get("info") or {}).get("frames")):
                # introuvable chez Riot : on le note pour ne plus réessayer (une chronologie déjà stockée à l'ancien
                # format reste intacte : seul son rechargement a échoué)
                if old:
                    return "missing"
                await m.repo.save_timeline(match_id, {"v": 1, "f": [], "e": [], "empty": True}, logic.now_ts())
                return "missing"
            await m.repo.save_timeline(match_id, compact_timeline(raw), logic.now_ts())
            return "ok"

    def spawn(self, match_id: str, platform: str) -> None:
        async def run():
            try:
                await self.load(match_id, platform, auto=True)
            except Exception:
                pass
        task = asyncio.get_running_loop().create_task(run())
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)


def timeline_loader(module: "LolModule") -> TimelineLoader:
    ld = getattr(module, "_timeline_loader", None)
    if ld is None:
        ld = module._timeline_loader = TimelineLoader(module)
    return ld
