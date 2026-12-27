"""Mode démo : une instance complète avec des données d'exemple, sans Discord, sans clé Riot, sans réseau.

    python -m discordiabot.demo [--port 8790] [--host 127.0.0.1] [--dir DOSSIER]

- une base SQLite neuve (dossier temporaire par défaut ; jamais ``platform/data/``) ;
- 24 membres fictifs, tous les modules activés et remplis de données réalistes, et un serveur Discord simulé en mémoire ;
- une fausse API Riot (``DemoRiot``) branchée sur le client réel : aucune requête ne sort de la machine ;
- aucune connexion Discord ni réseau : seule l'interface web tourne (mot de passe : ``demo-discordia``).

Tout est fictif : aucun identifiant réel, aucun puuid réel. Les images de champions (Data Dragon) ne sont pas
téléchargées : la démo reste hors-ligne, les vignettes sont simplement absentes.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import random
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

DEMO_PASSWORD = "demo-discordia"
DEMO_KEY = "RGAPI-demo-offline-0000"
GUILD_ID = 800000000000009000
PLATFORM = "euw1"

CHAMPIONS: dict[str, tuple[int, str]] = {  # nom -> (id, nom)
    "Ahri": (103, "Ahri"), "Lee Sin": (64, "Lee Sin"), "Jinx": (222, "Jinx"), "Thresh": (412, "Thresh"),
    "Garen": (86, "Garen"), "Lux": (99, "Lux"), "Yasuo": (157, "Yasuo"), "Ashe": (22, "Ashe"),
    "Leona": (89, "Leona"), "Darius": (122, "Darius"), "Ezreal": (81, "Ezreal"), "Sona": (37, "Sona"),
    "Vi": (254, "Vi"), "Syndra": (134, "Syndra"), "Malphite": (54, "Malphite"), "Caitlyn": (51, "Caitlyn"),
    "Nautilus": (111, "Nautilus"), "Zed": (238, "Zed"), "Kayn": (141, "Kayn"), "Ornn": (516, "Ornn"),
}
CHAMP_BY_ID = {cid: name for cid, name in CHAMPIONS.values()}
POOLS = {
    "TOP": ["Garen", "Darius", "Ornn", "Malphite"],
    "JUNGLE": ["Lee Sin", "Vi", "Kayn"],
    "MIDDLE": ["Ahri", "Lux", "Syndra", "Zed", "Yasuo"],
    "BOTTOM": ["Jinx", "Ashe", "Ezreal", "Caitlyn"],
    "UTILITY": ["Thresh", "Leona", "Sona", "Nautilus"],
}
ROLES = list(POOLS)

#: (identifiant de membre, nom, étiquette Riot, poste, rang de départ (palier, division, PL), niveau d'adresse 0-1)
MEMBERS = [
    (800000000000000001, "Aurore", "DEMO", "MIDDLE", ("GOLD", "II", 57), 0.62),
    (800000000000000002, "Basile", "DEMO", "JUNGLE", ("PLATINUM", "IV", 12), 0.58),
    (800000000000000003, "Capucine", "DEMO", "BOTTOM", ("SILVER", "I", 80), 0.52),
    (800000000000000004, "Dorian", "DEMO", "TOP", ("EMERALD", "III", 33), 0.66),
    (800000000000000005, "Eloïse", "DEMO", "UTILITY", ("GOLD", "IV", 5), 0.55),
    (800000000000000006, "Fabien", "DEMO", "MIDDLE", ("BRONZE", "I", 44), 0.47),
]
TIERS = ["IRON", "BRONZE", "SILVER", "GOLD", "PLATINUM", "EMERALD", "DIAMOND"]
OTHER_NAMES = ["Nimbus", "Orchidée", "Quartz", "Rafale", "Sirocco", "Tempête", "Urane", "Vesper", "Zéphyr",
               "Argile", "Brume", "Cobalt", "Dune", "Ember", "Fjord", "Glacier", "Harmonie", "Ivoire"]


def puuid_of(user_id: int) -> str:
    return f"demo-puuid-{user_id}-" + "x" * 40


# --- générateur de parties ---------------------------------------------------------------------
def _participant(rng: random.Random, puuid: str, name: str, tag: str, role: str, team: int, win: bool,
                 skill: float, champ: str | None = None, duration: int = 1800) -> dict[str, Any]:
    champ = champ or rng.choice(POOLS[role])
    cid = CHAMPIONS[champ][0]
    power = 0.6 + skill * 0.8 + (0.2 if win else -0.1)
    k = max(0, int(rng.gauss(5 * power, 2.5)))
    d = max(0, int(rng.gauss(5.2 / power, 2.0)))
    a = max(0, int(rng.gauss(6.5 * power * (1.5 if role == "UTILITY" else 1), 3)))
    minutes = duration / 60
    cs_rate = {"UTILITY": 1.0, "JUNGLE": 4.0}.get(role, 7.2) * (0.8 + 0.3 * power)
    cs = int(minutes * cs_rate)
    return {
        "puuid": puuid, "riotIdGameName": name, "riotIdTagline": tag, "championId": cid, "championName": champ,
        "teamId": team, "win": win, "kills": k, "deaths": d, "assists": a, "totalMinionsKilled": cs,
        "neutralMinionsKilled": int(minutes * 2) if role == "JUNGLE" else rng.randint(0, 12),
        "totalDamageDealtToChampions": int(minutes * 700 * power * rng.uniform(0.8, 1.2)),
        "visionScore": int(minutes * (2.2 if role == "UTILITY" else 0.9) * rng.uniform(0.7, 1.3)),
        "goldEarned": int(minutes * 400 * power), "teamPosition": role, "champLevel": min(18, 9 + int(minutes / 3)),
        "gameEndedInEarlySurrender": False, "pentaKills": 1 if rng.random() < 0.01 and win else 0,
        "quadraKills": 0, "tripleKills": 1 if rng.random() < 0.08 else 0, "doubleKills": rng.randint(0, 3),
        "firstBloodKill": rng.random() < 0.1, "largestKillingSpree": min(k, rng.randint(0, 6)),
        "summoner1Id": 4, "summoner2Id": 14 if role == "JUNGLE" else 7,
        "item0": 3089, "item1": 3020, "item2": 3157, "item3": 3135, "item4": 0, "item5": 0, "item6": 3340,
    }


def generate_matches(now: float, rng: random.Random | None = None, per_member: int = 24) -> list[dict[str, Any]]:
    """Parties fictives (déjà au format réduit de la base), du plus ancien au plus récent."""
    rng = rng or random.Random(20260101)
    matches: list[dict[str, Any]] = []
    n = 0
    plan: list[list[int]] = []  # chaque partie : liste d'indices de membres présents
    for i in range(len(MEMBERS)):
        for _ in range(per_member):
            group = [i]
            if rng.random() < 0.3:  # une partie sur trois en duo/trio avec d'autres membres
                group += rng.sample([j for j in range(len(MEMBERS)) if j != i], rng.choice([1, 1, 2]))
            plan.append(sorted(set(group)))
    seen: set[tuple[int, ...]] = set()
    span = 55 * 86400
    for k, group in enumerate(plan):
        key = tuple(group) + (k // 6,)
        if len(group) > 1 and key in seen:
            continue
        seen.add(key)
        n += 1
        end = now - span * (1 - k / len(plan)) + rng.uniform(0, 3600) - 1800
        end = min(end, now - 900 - n)
        duration = rng.randint(1380, 2400)
        queue = 420 if rng.random() < 0.85 else 440
        team = rng.choice([100, 200])
        skill = sum(MEMBERS[i][5] for i in group) / len(group)
        win = rng.random() < 0.35 + 0.5 * skill
        parts: list[dict[str, Any]] = []
        free_roles = {t: list(ROLES) for t in (100, 200)}
        for i in group:
            uid, name, tag, role, _rank, sk = MEMBERS[i]
            if role not in free_roles[team]:
                role = free_roles[team][0]
            free_roles[team].remove(role)
            champ = rng.choice(POOLS[role][:3] if rng.random() < 0.7 else POOLS[role])
            parts.append(_participant(rng, puuid_of(uid), name, tag, role, team, win, sk, champ, duration))
        for t in (100, 200):
            for role in free_roles[t][: 5 - sum(1 for p in parts if p["teamId"] == t)]:
                nm = rng.choice(OTHER_NAMES)
                t_win = win if t == team else not win
                parts.append(_participant(rng, f"demo-other-{n}-{t}-{role}", nm, f"{rng.randint(100, 999)}", role, t,
                                          t_win, rng.uniform(0.35, 0.65), None, duration))
        parts.sort(key=lambda p: (p["teamId"], ROLES.index(p["teamPosition"])))
        mid = f"EUW1_9{n:09d}"
        end_ms = int(end * 1000)
        matches.append({
            "metadata": {"matchId": mid, "participants": [p["puuid"] for p in parts]},
            "info": {"gameCreation": end_ms - duration * 1000 - 60000, "gameDuration": duration,
                     "gameEndTimestamp": end_ms, "gameStartTimestamp": end_ms - duration * 1000,
                     "gameMode": "CLASSIC", "queueId": queue, "gameVersion": "16.23.1", "participants": parts,
                     "teams": [{"teamId": team, "win": win}, {"teamId": 300 - team, "win": not win}]},
        })
    matches.sort(key=lambda m: m["info"]["gameEndTimestamp"])
    return matches


# --- fausse API Riot ----------------------------------------------------------------------------

DEMO_CHAL_CFG = [
    {"id": 101101, "state": "ENABLED", "category": "EXPERTISE", "leaderboard": True,
     "localizedNames": {"fr_FR": {"name": "Tueur méthodique", "shortDescription": "Réussir des éliminations en solo"},
                        "en_US": {"name": "Methodical Slayer", "shortDescription": "Score solo takedowns"}},
     "thresholds": {"IRON": 5, "BRONZE": 15, "SILVER": 30, "GOLD": 60, "PLATINUM": 100, "DIAMOND": 150, "MASTER": 200, "GRANDMASTER": 300, "CHALLENGER": 500}},
    {"id": 201101, "state": "ENABLED", "category": "TEAMWORK", "leaderboard": False,
     "localizedNames": {"fr_FR": {"name": "Contrôle de la carte", "shortDescription": "Participer aux dragons et barons"},
                        "en_US": {"name": "Map Control", "shortDescription": "Assist on dragons and barons"}},
     "thresholds": {"IRON": 5, "BRONZE": 15, "SILVER": 30, "GOLD": 50, "PLATINUM": 80, "DIAMOND": 120, "MASTER": 180}},
    {"id": 301101, "state": "ENABLED", "category": "IMAGINATION", "leaderboard": False,
     "localizedNames": {"fr_FR": {"name": "Survie miraculeuse", "shortDescription": "Survivre à un combat avec très peu de PV"},
                        "en_US": {"name": "Miracle Escape", "shortDescription": "Survive a fight on low health"}},
     "thresholds": {"IRON": 2, "BRONZE": 5, "SILVER": 12, "GOLD": 25, "PLATINUM": 40, "DIAMOND": 60, "MASTER": 90}},
    {"id": 401101, "state": "ENABLED", "category": "VETERANCY", "leaderboard": False,
     "localizedNames": {"fr_FR": {"name": "Fidèle de la Faille", "shortDescription": "Victoires cumulées sur la Faille"},
                        "en_US": {"name": "Rift Veteran", "shortDescription": "Total wins on Summoner's Rift"}},
     "thresholds": {"IRON": 10, "BRONZE": 30, "SILVER": 75, "GOLD": 150, "PLATINUM": 250, "DIAMOND": 400, "MASTER": 600}},
    {"id": 501101, "state": "ENABLED", "category": "COLLECTION", "leaderboard": False,
     "localizedNames": {"fr_FR": {"name": "Maître d'armes", "shortDescription": "Champions joués avec maîtrise élevée"},
                        "en_US": {"name": "Armory Master", "shortDescription": "Champions played with high mastery"}},
     "thresholds": {"IRON": 3, "BRONZE": 8, "SILVER": 15, "GOLD": 25, "PLATINUM": 40, "DIAMOND": 60, "MASTER": 80}},
]


def demo_player_challenges(idx: int) -> dict:
    lv_sets = [
        ("MASTER", 215, 0.02, 140), ("DIAMOND", 130, 0.08, None), ("PLATINUM", 48, 0.14, None),
        ("GOLD", 180, 0.25, None), ("DIAMOND", 64, 0.06, None),
    ]
    base_pts = 5400 + idx * 420
    items = []
    for k, cfg in enumerate(DEMO_CHAL_CFG):
        lv, val, pct, pos = lv_sets[(idx + k) % len(lv_sets)]
        items.append({"challengeId": cfg["id"], "level": lv, "value": val, "percentile": pct,
                      "achievedTime": 1765000000000 + k * 86400000, **({"position": pos} if pos else {})})
    return {
        "totalPoints": {"current": base_pts, "max": 12000, "level": "DIAMOND" if idx % 2 == 0 else "PLATINUM", "percentile": 0.12 + idx * 0.03},
        "categoryPoints": {
            "EXPERTISE": {"current": 1450 + idx * 80, "max": 3000, "level": "MASTER" if idx == 0 else "DIAMOND", "percentile": 0.09},
            "TEAMWORK": {"current": 1120 + idx * 60, "max": 2500, "level": "DIAMOND", "percentile": 0.14},
            "IMAGINATION": {"current": 860 + idx * 50, "max": 2000, "level": "PLATINUM", "percentile": 0.21},
            "VETERANCY": {"current": 1210 + idx * 70, "max": 2500, "level": "DIAMOND", "percentile": 0.16},
            "COLLECTION": {"current": 760 + idx * 40, "max": 2000, "level": "GOLD", "percentile": 0.28},
        },
        "preferences": {"challengeIds": [101101, 501101, 201101]},
        "challenges": items,
    }


class DemoRiot:
    """Transport « Riot » hors-ligne branché sur ``RiotClient.transport`` : comptes, rangs et parties de la démo."""

    def __init__(self, matches: list[dict[str, Any]]):
        self.matches = {m["metadata"]["matchId"]: m for m in matches}
        self.calls: list[str] = []

    async def __call__(self, url: str, headers: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
        self.calls.append(url)
        status, body = self.route(url)
        return status, {"X-App-Rate-Limit": "20:1,100:120"}, json.dumps(body).encode()

    def route(self, url: str) -> tuple[int, Any]:
        from urllib.parse import unquote
        url = unquote(url)
        member_by_puuid = {puuid_of(m[0]): m for m in MEMBERS}
        if "/by-riot-id/" in url:
            name = url.split("/by-riot-id/")[1].split("/")[0]
            for uid, nm, tag, *_ in MEMBERS:
                if nm.lower() == name.lower():
                    return 200, {"puuid": puuid_of(uid), "gameName": nm, "tagLine": tag}
            return 404, {"status": {"status_code": 404}}
        puuid = next((p for p in member_by_puuid if p in url), "")
        member = member_by_puuid.get(puuid)
        if "/accounts/by-puuid/" in url and member:
            return 200, {"puuid": puuid, "gameName": member[1], "tagLine": member[2]}
        if "/summoners/by-puuid/" in url and member:
            return 200, {"puuid": puuid, "profileIconId": 29, "revisionDate": int(time.time() * 1000),
                         "summonerLevel": 150 + int(member[5] * 200)}
        if "/entries/by-puuid/" in url and member:
            tier, division, lp = member[4]
            return 200, [{"queueType": "RANKED_SOLO_5x5", "tier": tier, "rank": division, "leaguePoints": lp,
                          "wins": 60, "losses": 50, "puuid": puuid}]
        if "/champion-masteries/" in url and member:
            return 200, [{"championId": CHAMPIONS[c][0], "championLevel": 7 - i, "championPoints": 90000 - i * 20000,
                          "lastPlayTime": int(time.time() * 1000)} for i, c in enumerate(POOLS[member[3]][:3])]
        if "/matches/by-puuid/" in url and "/ids" in url:
            ids = [mid for mid, m in sorted(self.matches.items(), key=lambda kv: -kv[1]["info"]["gameEndTimestamp"])
                   if puuid in m["metadata"]["participants"]]
            return 200, ids[:20]
        if "/lol/match/v5/matches/" in url and url.endswith("/timeline"):
            return 404, {}
        if "/lol/match/v5/matches/" in url:
            mid = url.rsplit("/", 1)[1]
            return (200, self.matches[mid]) if mid in self.matches else (404, {})
        if "/champion-rotations" in url:
            return 200, {"freeChampionIds": [CHAMPIONS[c][0] for c in ("Garen", "Ahri", "Ashe", "Thresh")],
                         "freeChampionIdsForNewPlayers": [], "maxNewPlayerLevel": 10}
        if "/spectator/" in url:
            return 404, {}
        if "/lol/challenges/v1/challenges/config" in url:
            return 200, DEMO_CHAL_CFG
        if "/lol/challenges/v1/player-data/" in url and member:
            idx = next((i for i, m in enumerate(MEMBERS) if m[0] == member[0]), 0)
            return 200, demo_player_challenges(idx)
        if "/status/" in url:
            return 200, {"id": PLATFORM, "name": "Demo", "maintenances": [], "incidents": []}
        return 404, {"status": {"status_code": 404}}


class OfflineDD:
    """Data Dragon hors-ligne : vraie classe, remplie en mémoire (noms de champions), aucune requête réseau."""

    def __new__(cls, directory: Path):
        from discordiabot.modules.lol.riot import DataDragon

        class _Offline(DataDragon):
            async def refresh(self, force: bool = False) -> bool:
                return True

            def _save(self) -> None:  # rien n'est écrit sur disque
                pass

        from discordiabot.modules.lol import tips

        dd = _Offline(directory)
        dd.version = "16.23.1"
        dd.fetched_at = time.time()
        dd.champions = {str(cid): {"id": name.replace(" ", ""), "name": name} for cid, name in CHAMP_BY_ID.items()}
        td = tips.TipData(dd)
        td.loaded = True
        td.schema = tips.TIPS_SCHEMA
        td.version = dd.version
        td.fetched_at = dd.fetched_at
        td.items = {
            "1058": {"n": "Baguette trop grosse", "t": "Puissance pure", "d": "<stats>+60 Puissance</stats>",
                     "c": 1200, "b": 1200, "s": 840, "f": [], "i": ["3089"], "tg": ["SpellDamage"],
                     "m": ["11", "12"], "buy": True, "dp": 1, "rq": "", "sp": False, "st": {"FlatMagicDamageMod": 60}},
            "3089": {"n": "Coiffe de Rabadon", "t": "Augmente massivement la puissance",
                     "d": "<stats>+130 Puissance</stats><br><passive>Opus</passive> : augmente la puissance de 30 %.",
                     "c": 3600, "b": 1200, "s": 2520, "f": ["1058", "1058"], "i": [], "tg": ["SpellDamage"],
                     "m": ["11", "12"], "buy": True, "dp": 3, "rq": "", "sp": False, "st": {"FlatMagicDamageMod": 130}},
            "3020": {"n": "Chaussures de sorcier", "t": "Pénétration magique",
                     "d": "<stats>+45 Vitesse de déplacement<br>+12 Pénétration magique</stats>",
                     "c": 1100, "b": 800, "s": 770, "f": ["1001"], "i": [], "tg": ["Boots", "MagicPenetration"],
                     "m": ["11", "12"], "buy": True, "dp": 2, "rq": "", "sp": False, "st": {"FlatMovementSpeedMod": 45}},
            "1001": {"n": "Bottes", "t": "Vitesse de déplacement", "d": "<stats>+25 Vitesse de déplacement</stats>",
                     "c": 300, "b": 300, "s": 210, "f": [], "i": ["3020"], "tg": ["Boots"],
                     "m": ["11", "12"], "buy": True, "dp": 1, "rq": "", "sp": False, "st": {"FlatMovementSpeedMod": 25}},
            "3157": {"n": "Sablier de Zhonya", "t": "Stase et armure",
                     "d": "<stats>+105 Puissance<br>+50 Armure</stats><br><active>Stase</active> : vous rend invulnérable pendant 2,5 s.",
                     "c": 3250, "b": 550, "s": 2275, "f": ["1058"], "i": [], "tg": ["SpellDamage", "Armor", "Active"],
                     "m": ["11", "12"], "buy": True, "dp": 3, "rq": "", "sp": False, "st": {"FlatMagicDamageMod": 105, "FlatArmorMod": 50}},
            "3135": {"n": "Bâton du vide", "t": "Pénétration magique",
                     "d": "<stats>+95 Puissance</stats>", "c": 3000, "b": 1050, "s": 2100, "f": [], "i": [],
                     "tg": ["SpellDamage", "MagicPenetration"], "m": ["11", "12"], "buy": True, "dp": 3,
                     "rq": "", "sp": False, "st": {"FlatMagicDamageMod": 95}},
            "3340": {"n": "Balise camouflée", "t": "Pose une balise de vision", "d": "Pose une balise camouflée.",
                     "c": 0, "b": 0, "s": 0, "f": [], "i": [], "tg": ["Trinket", "Vision"],
                     "m": ["11"], "buy": True, "dp": 1, "rq": "", "sp": False, "st": {}},
        }
        td.runes = {
            "8000": {"n": "Précision", "tree": True, "key": "Precision", "slots": [["8005", "8010"], ["9111"], ["9104"], ["8014"]]},
            "8005": {"n": "Attaque soutenue", "sh": "3 attaques consécutives infligent des dégâts supplémentaires.",
                     "lg": "3 attaques consécutives sur un champion infligent des dégâts adaptatifs supplémentaires.", "tr": "Précision", "tr_id": "8000", "sl": 0},
            "8010": {"n": "Conquérant", "sh": "Accumule de la force adaptative en combat.",
                     "lg": "Gagne de la force adaptative à chaque compétence ou attaque contre des champions.", "tr": "Précision", "tr_id": "8000", "sl": 0},
            "9111": {"n": "Triomphe", "sh": "Les éliminations rendent des PV.", "lg": "Les éliminations restaurent 5 % des PV manquants.", "tr": "Précision", "tr_id": "8000", "sl": 1},
            "9104": {"n": "Légende : alacrité", "sh": "Gagne de la vitesse d'attaque.", "lg": "Gagne de la vitesse d'attaque permanente.", "tr": "Précision", "tr_id": "8000", "sl": 2},
            "8014": {"n": "Coup de grâce", "sh": "Plus de dégâts aux cibles affaiblies.", "lg": "Inflige 8 % de dégâts supplémentaires aux champions sous 40 % PV.", "tr": "Précision", "tr_id": "8000", "sl": 3},
            "8100": {"n": "Domination", "tree": True, "key": "Domination", "slots": [["8112"], ["8126"], ["8138"], ["8135"]]},
            "8112": {"n": "Électrocution", "sh": "3 coups rapides infligent des dégâts explosifs.",
                     "lg": "Toucher un champion 3 fois en 3 s inflige des dégâts adaptatifs.", "tr": "Domination", "tr_id": "8100", "sl": 0},
            "8126": {"n": "Coup bas", "sh": "Dégâts bruts sur cible entravée.", "lg": "Inflige des dégâts bruts supplémentaires aux cibles ralenties ou immobilisées.", "tr": "Domination", "tr_id": "8100", "sl": 1},
            "8138": {"n": "Arracheur d'œil", "sh": "Force adaptative à l'élimination.", "lg": "Gagne de la force adaptative après une élimination.", "tr": "Domination", "tr_id": "8100", "sl": 2},
            "8135": {"n": "Chasseur de trésors", "sh": "Or bonus par élimination unique.", "lg": "Octroie des PO bonus lors des éliminations uniques.", "tr": "Domination", "tr_id": "8100", "sl": 3},
            "8200": {"n": "Sorcellerie", "tree": True, "key": "Sorcery", "slots": [["8229"]]},
            "8229": {"n": "Comète arcanique", "sh": "Lance une comète sur les ennemis touchés par une compétence.",
                     "lg": "Toucher un champion avec une compétence envoie une comète à son emplacement.", "tr": "Sorcellerie", "tr_id": "8200", "sl": 0},
        }
        dd.runes = {k: {"name": v["n"], "icon": ""} for k, v in td.runes.items()}
        dd._tipdata = td
        dd._loaded = True
        return dd


# --- données -------------------------------------------------------------------------------------
async def seed(core, now: float | None = None) -> dict[str, int]:
    """Remplit la base de la démo (idempotent : réécrit les mêmes lignes)."""
    from discordiabot.modules.lol import logic, ranks, riot_challenges, status as lol_status

    now = now or time.time()
    lol = core.modules["lol"]
    await core.db.set_module_enabled("lol", True)
    await lol.update_config(public_url="", public_profiles=True, recaps_enabled=False, live_enabled=False,
                            weekly_enabled=False, rank_changes_enabled=False)
    repo = lol.repo
    rng = random.Random(7)
    matches = generate_matches(now)
    for uid, name, tag, role, (tier, division, lp), _sk in MEMBERS:
        wins = 60 + rng.randint(0, 40)
        await repo.upsert(uid, puuid=puuid_of(uid), game_name=name, tag_line=tag, platform=PLATFORM, linked_at=now - 90 * 86400,
                          display_name=name, notify=0, solo_tier=tier, solo_division=division, solo_lp=lp,
                          solo_wins=wins, solo_losses=wins - 8 + rng.randint(0, 16), summoner_level=150 + rng.randint(0, 200),
                          profile_icon=29, rank_updated_at=now, initialized=1, roles_pref=role)
        await repo.save_rank(puuid_of(uid), tier, division, lp, wins, wins - 5, now)
        idx = TIERS.index(tier) * 400
        for d in range(30, -1, -1):  # trente jours d'historique de rang (marche aléatoire)
            idx += rng.randint(-25, 30)
            day = time.strftime("%Y-%m-%d", time.localtime(now - d * 86400))
            t = TIERS[min(len(TIERS) - 1, max(0, idx // 400))]
            await repo.add_rank_point(uid, day, {"queue": "solo", "tier": t, "division": division, "lp": (idx % 100),
                                                 "wins": wins, "losses": wins}, puuid=puuid_of(uid))
    for m in matches:
        mid = m["metadata"]["matchId"]
        trimmed = logic.trim_match(m)
        end = logic.match_end_ts(trimmed["info"])
        await repo.save_match(mid, trimmed, end, now, complete=True)
        for uid, *_ in MEMBERS:
            if puuid_of(uid) in m["metadata"]["participants"]:
                await repo.mark_seen(uid, [mid], now, puuid=puuid_of(uid))
    ligue = 0  # ligue interne : parties personnalisées 3 contre 3 réparties sur les derniers jours
    for n in range(8):
        t = now - (8 - n) * 3600 * 11
        if lol.current_season(t) != lol.current_season(now):
            continue  # début de mois : on reste dans la saison courante
        order = list(MEMBERS)
        rng.shuffle(order)
        pick = lambda group: [(str(m[0]), m[1]) for m in group]
        blue, red = pick(order[:3]), pick(order[3:])
        mid = await lol.create_custom_match(blue, red, "demo", now=t)
        await lol.record_result(mid, "blue" if rng.random() < 0.5 else "red", by="demo", source="demo", now=t)
        ligue += 1
    await repo.save_riot_challenge_configs(PLATFORM, riot_challenges.compact_configs(DEMO_CHAL_CFG), now)
    for idx, (uid, _nm, _tag, role, *_rest) in enumerate(MEMBERS):
        await repo.save_riot_challenges(puuid_of(uid), riot_challenges.compact_player(demo_player_challenges(idx)), now)
        await repo.save_mastery(puuid_of(uid), [
            {"cid": CHAMPIONS[c][0], "lvl": 7 - i, "pts": 90000 - i * 20000, "last": int(now) - i * 86400}
            for i, c in enumerate(POOLS[role][:3])
        ], now)
    lol_status.loader(lol).cache[PLATFORM] = (now, None)
    ranks.apex_loader(lol).cache[PLATFORM] = (now, {"gm": 320, "chall": 810})
    return {"membres": len(MEMBERS), "parties": len(matches), "ligue": ligue}


BASE_ID = 800000000000000000
NAMES = ["Aurore", "Basile", "Capucine", "Dorian", "Eloïse", "Fabien", "Gaspard", "Hélia", "Isidore", "Jade", "Kenzo",
         "Lila", "Maël", "Nora", "Oscar", "Pénélope", "Quentin", "Rose", "Sacha", "Théa", "Ulysse", "Violette", "Wassim", "Zoé"]

DEMO_TEXT: dict[str, dict[str, Any]] = {
    "fr": {
        "guild": "Communauté Démo", "community_tagline": "Serveur de démonstration hors ligne : soirées de jeu, classements et événements.", "text": ["annonces", "règlement", "général", "entraide", "recherche-de-groupe", "partage-créatif",
                                             "journal"],
        "voice": ["Salon commun", "Squad de Lila", "Squad de Maël", "Concentration"], "cats": ["Informations", "Discussions", "Vocal"],
        "roles": ["Membre", "Habitué", "Vétéran", "Animation", "Modération", "Administration", "DiscordiaBot"],
        "shop": [("Rôle Mécène", "Un rôle visible dans la liste des membres", "role", 2500, "💎"),
                 ("Pseudo turquoise", "Couleur de pseudo pendant 30 jours", "color", 900, "🎨"),
                 ("Boost d'XP x1,5", "Actif pendant 24 heures", "xp_boost", 600, "⚡"),
                 ("Choix du film", "Vous choisissez le film de la soirée", "custom", 1800, "🎬")],
        "polls": [("Quel jeu pour la soirée de vendredi ?", ["Jeu coopératif", "Jeu de société", "Course", "Quiz"]),
                  ("Quel jour pour le tournoi ?", ["Samedi", "Dimanche"]),
                  ("Un salon dédié à la photo ?", ["Oui", "Non", "Sans avis"])],
        "giveaways": [("Jeu indépendant au choix", 2), ("Pack de stickers", 5), ("Rôle Mécène pendant un mois", 1)],
        "sessions": [("Soirée coopérative", "On finit la campagne", 5), ("Tournoi amical", "Équipes tirées au sort", 10),
                     ("Découverte", "Débutants bienvenus", 6), ("Quiz musical", "", 12), ("Soirée jeux de société", "", 8)],
        "tcats": [("Aide", "🛟"), ("Signalement", "🚩"), ("Partenariat", "🤝")], "panel": "Besoin d'aide ?",
        "panel_desc": "Choisissez une catégorie : un salon privé s'ouvre avec l'équipe.",
        "infr": [("warn", "Messages hors sujet répétés"), ("timeout", "Spam dans le salon général"), ("warn", "Publicité non autorisée"),
                 ("kick", "Compte publicitaire"), ("warn", "Ton agressif"), ("timeout", "Mentions répétées"), ("ban", "Lien d'arnaque")],
        "cmds": [("regles", "Rappelle les règles du serveur"), ("horaires", "Horaires des soirées"), ("reseaux", "Liens de la communauté"),
                 ("tuto", "Guide du nouveau membre")],
        "sched": [("Rappel de la soirée jeux", "weekly"), ("Message du lundi", "weekly"), ("Bilan du mois", "monthly")],
        "menu": ("Vos centres d'intérêt", "Choisissez les salons qui vous intéressent.", ["Jeux", "Cinéma", "Musique", "Photo"]),
        "feeds": [("youtube", "Chaîne de la communauté"), ("rss", "Blog du projet")],
        "embed": ("Soirée communautaire", "Rendez-vous **vendredi à 21 h** dans le salon commun.\nAu programme : jeux, quiz et bonne humeur."),
        "hits": [("links", "Lien non autorisé"), ("spam", "7 messages en 5 s"), ("caps", "92 % de majuscules"), ("invites", "Invitation externe"),
                 ("scam", "Domaine d'arnaque connu"), ("mentions", "9 mentions")],
        "rules": ("Règles de la communauté", "1. Respectez chaque membre.\n2. Pas de publicité sans accord de l'équipe.\n3. Utilisez le bon "
                  "salon pour chaque sujet.\n\nCliquez sur le bouton pour accéder au serveur.", "✅ J'accepte les règles"),
        "welcome": ("Bienvenue sur {server} !", "Bonjour {user}, vous êtes le membre n° {count}.\nPrésentez-vous quand vous voulez !"),
        "journal": [("member_join", "Arrivée de Zoé"), ("message_edit", "Message modifié par Nora dans #général"),
                    ("voice", "Lila a rejoint Squad de Lila"), ("moderation", "Avertissement : Kenzo, messages hors sujet répétés"),
                    ("tickets", "Ticket #42 ouvert par Isidore"), ("member_update", "Oscar reçoit le rôle Habitué"),
                    ("message_delete", "Message supprimé dans #entraide"), ("automod", "Lien non autorisé retiré dans #général")],
    },
    "en": {
        "guild": "Demo Community", "community_tagline": "Offline demo server: game sessions, leaderboards and community events.", "text": ["announcements", "rules", "general", "help", "looking-for-group", "creative-corner", "logs"],
        "voice": ["Lounge", "Lila's squad", "Maël's squad", "Focus"], "cats": ["Information", "Chat", "Voice"],
        "roles": ["Member", "Regular", "Veteran", "Events", "Moderation", "Administration", "DiscordiaBot"],
        "shop": [("Patron role", "A role shown in the member list", "role", 2500, "💎"),
                 ("Turquoise name", "Name colour for 30 days", "color", 900, "🎨"),
                 ("x1.5 XP boost", "Active for 24 hours", "xp_boost", 600, "⚡"),
                 ("Movie pick", "You choose tonight's movie", "custom", 1800, "🎬")],
        "polls": [("Which game on Friday night?", ["Co-op game", "Board game", "Racing", "Quiz"]),
                  ("Which day for the tournament?", ["Saturday", "Sunday"]), ("A photo channel?", ["Yes", "No", "No opinion"])],
        "giveaways": [("Indie game of your choice", 2), ("Sticker pack", 5), ("Patron role for a month", 1)],
        "sessions": [("Co-op night", "Finishing the campaign", 5), ("Friendly tournament", "Random teams", 10),
                     ("Discovery", "Beginners welcome", 6), ("Music quiz", "", 12), ("Board game night", "", 8)],
        "tcats": [("Help", "🛟"), ("Report", "🚩"), ("Partnership", "🤝")], "panel": "Need help?",
        "panel_desc": "Pick a category: a private channel opens with the team.",
        "infr": [("warn", "Repeated off-topic messages"), ("timeout", "Spam in the general channel"), ("warn", "Unauthorised advertising"),
                 ("kick", "Advertising account"), ("warn", "Aggressive tone"), ("timeout", "Repeated mentions"), ("ban", "Scam link")],
        "cmds": [("guidelines", "Shows the server rules"), ("schedule", "Event schedule"), ("socials", "Community links"),
                 ("tutorial", "New member guide")],
        "sched": [("Game night reminder", "weekly"), ("Monday message", "weekly"), ("Monthly review", "monthly")],
        "menu": ("Your interests", "Pick the channels you care about.", ["Games", "Movies", "Music", "Photo"]),
        "feeds": [("youtube", "Community channel"), ("rss", "Project blog")],
        "embed": ("Community night", "See you **Friday at 9 pm** in the lounge.\nGames, a quiz and good company."),
        "hits": [("links", "Link not allowed"), ("spam", "7 messages in 5 s"), ("caps", "92% capitals"), ("invites", "External invite"),
                 ("scam", "Known scam domain"), ("mentions", "9 mentions")],
        "rules": ("Community rules", "1. Respect every member.\n2. No advertising without the team's agreement.\n3. Use the right channel for "
                  "each topic.\n\nClick the button to access the server.", "✅ I accept the rules"),
        "welcome": ("Welcome to {server}!", "Hello {user}, you are member no. {count}.\nIntroduce yourself whenever you like!"),
        "journal": [("member_join", "Zoé joined"), ("message_edit", "Message edited by Nora in #general"), ("voice", "Lila joined Lila's squad"),
                    ("moderation", "Warning: Kenzo, repeated off-topic messages"), ("tickets", "Ticket #42 opened by Isidore"),
                    ("member_update", "Oscar was given the Regular role"), ("message_delete", "Message deleted in #help"),
                    ("automod", "Disallowed link removed in #general")],
    },
}


def uid(i: int) -> int:
    return BASE_ID + i + 1


def fake_bot(t: dict[str, Any], guild_id: int):
    """Bot de façade : vrai objet ``discord.Guild`` construit en mémoire, aucune connexion."""
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    import discord

    state = MagicMock()
    state.self_id = uid(90)
    state.user = SimpleNamespace(id=uid(90))
    state.member_cache_flags = discord.MemberCacheFlags.all()
    state.cache_guild_expressions = False
    state.shard_count = None
    state.store_user = lambda data, **_: discord.User(state=state, data=data)
    roles = [{"id": str(guild_id), "name": "@everyone", "position": 0}]
    palette = [0x94A3B8, 0x2DD4BF, 0x6B97FF, 0xF59E0B, 0x34D399, 0xEF6F6C, 0x22A3EE]
    roles += [{"id": str(BASE_ID + 500 + i), "name": n, "position": i + 1, "color": palette[i]} for i, n in enumerate(t["roles"])]
    for r in roles:
        perms = "8" if r["id"] == str(BASE_ID + 506) else "0"
        r.update(permissions=perms, hoist=True, managed=False, mentionable=False, color=r.get("color", 0), colors={
            "primary_color": r.get("color", 0), "secondary_color": None, "tertiary_color": None}, flags=0)
    chans = [{"id": str(BASE_ID + 300 + i), "type": 4, "name": n, "position": i} for i, n in enumerate(t["cats"])]
    chans += [{"id": str(BASE_ID + 100 + i), "type": 0, "name": n, "position": i, "parent_id": str(BASE_ID + 300 + (i > 1))}
              for i, n in enumerate(t["text"])]
    chans += [{"id": str(BASE_ID + 200 + i), "type": 2, "name": n, "position": i, "parent_id": str(BASE_ID + 302), "bitrate": 64000,
               "user_limit": 0} for i, n in enumerate(t["voice"])]
    for c in chans:
        c.update(permission_overwrites=[], nsfw=False)
    members = [{"user": {"id": str(uid(i)), "username": n.lower(), "discriminator": "0", "global_name": n, "avatar": f"{uid(i):032x}"},
                "roles": [str(BASE_ID + 500 + min(4, i % 7))], "joined_at": "2026-01-10T10:00:00+00:00", "flags": 0, "deaf": False,
                "mute": False} for i, n in enumerate(NAMES)]
    members.append({"user": {"id": str(uid(90)), "username": "discordiabot", "discriminator": "0", "global_name": "DiscordiaBot",
                             "avatar": f"{uid(90):032x}", "bot": True}, "roles": [str(BASE_ID + 506)],
                    "joined_at": "2026-01-01T10:00:00+00:00", "flags": 0, "deaf": False, "mute": False})
    guild = discord.Guild(state=state, data={"id": str(guild_id), "name": t["guild"], "member_count": 248, "roles": roles,
                                             "channels": chans, "members": members, "owner_id": str(uid(0))})
    return SimpleNamespace(
        is_ready=lambda: True, is_closed=lambda: False, get_guild=lambda i: guild, get_channel=guild.get_channel,
        get_user=lambda i: guild.get_member(i), user=guild.me, guilds=[guild], voice_clients=[], latency=0.04,
        get_cog=lambda n: None, tree=SimpleNamespace(get_commands=lambda **_: [None] * 39), wait_until_ready=lambda: asyncio.sleep(0))


async def seed_dashboard(core: Any, lang: str = "fr", now: float | None = None, avatar_urls: bool = False) -> None:
    """Active tous les modules et remplit le tableau de bord de données fictives déterministes."""
    from discordiabot import i18n
    from discordiabot.modules.automod import repo as automod
    from discordiabot.modules.levels import logic as levels
    from discordiabot.web import auth

    t = DEMO_TEXT.get(lang, DEMO_TEXT["fr"])
    now_ts = now or time.time()
    rng, db = random.Random(11), core.db
    today = datetime.now(timezone.utc)
    iso = lambda d: d.strftime("%Y-%m-%d %H:%M:%S")

    async def add(table: str, **v) -> None:
        await db.execute(f"INSERT INTO {table}({','.join(v)}) VALUES ({','.join('?' * len(v))})",
                         tuple(json.dumps(x, ensure_ascii=False) if isinstance(x, (list, dict)) else x for x in v.values()))

    for name in core.modules:
        await db.set_module_enabled(name, True)
    await auth.ensure_schema(db)
    visits = [(0, ""), (1, ""), (None, "password"), (0, ""), (2, ""), (5, "no_rights"), (1, ""), (None, ""), (0, "")]
    for k, (i, why) in enumerate(reversed(visits)):  # adresses réservées à la documentation (RFC 5737)
        await add("web_logins", ts=iso(today - timedelta(hours=9 * (len(visits) - k))), method="password" if i is None else "discord",
                  result="refused" if why else "ok", reason=why, user_id="" if i is None else str(uid(i)),
                  name="" if i is None else NAMES[i], ip="203.0.113.77" if why else f"192.0.2.{(i or 0) + 14 + k % 2}")
    text = [str(BASE_ID + 100 + i) for i in range(len(t["text"]))]
    voice = [str(BASE_ID + 200 + i) for i in range(len(t["voice"]))]
    people = list(enumerate(NAMES))
    weight = [1 / (1 + i * 0.22) for i, _ in people]

    if "stats" in core.modules:
        total = 171
        for back in range(89, -1, -1):  # trois mois d'activité : plus calme en semaine, en légère hausse
            day = today - timedelta(days=back)
            d = day.strftime("%Y-%m-%d")
            lively = (1.5 if day.weekday() in (4, 5, 6) else 1.0) * (1.25 - back / 260)
            joins, leaves = rng.randint(0, 3), int(rng.random() < 0.55)
            total = 248 if back == 0 else min(248, total + joins - leaves)
            await add("stats_members_daily", date=d, joins=joins, leaves=leaves, total=total)
            for i, _n in people:
                n = int(rng.gauss(17, 6) * weight[i] * lively)
                if n > 0:
                    await add("stats_messages_daily", date=d, channel_id=text[rng.choice([2, 2, 2, 3, 4, 5])], user_id=str(uid(i)), count=n)
                v = int(rng.gauss(55, 30) * weight[(i * 5) % len(NAMES)] * lively)
                if v > 0:
                    await add("stats_voice_daily", date=d, channel_id=rng.choice(voice), user_id=str(uid(i)), minutes=v)
            for hour in range(24):
                shape = 0.05 if hour < 7 else 0.35 if hour < 12 else 0.6 if hour < 18 else 1.5 if hour < 23 else 0.7
                await add("stats_messages_hourly", date=d, hour=hour, count=max(0, int(rng.gauss(14, 4) * shape * lively)))

    if "levels" in core.modules:
        for i, n in people:
            xp = int(64000 * weight[i] ** 1.5) + rng.randint(0, 900)
            av = f"https://cdn.discordapp.com/avatars/{uid(i)}/x.png" if avatar_urls else ""
            await add("levels_members", user_id=str(uid(i)), username=n, avatar_url=av,
                      xp=xp, level=levels.level_from_total_xp(xp)[0], messages=xp // 21, voice_minutes=xp // 34,
                      last_message_ts=now_ts - i * 900)
        for k in range(7):
            i = rng.randrange(12)
            lv = levels.level_from_total_xp(int(64000 * weight[i] ** 1.5))[0]
            await add("levels_events", ts=now_ts - k * 9000 - 1200, user_id=str(uid(i)), username=NAMES[i], old_level=lv - 1, new_level=lv)
        await core.modules["levels"].update_config(
            rewards=[{"level": 5, "role_id": str(BASE_ID + 501)}, {"level": 15, "role_id": str(BASE_ID + 502)}])

    from discordiabot.web import community as _community
    await _community.set_config(core, {
        "enabled": True,
        "tagline": t["community_tagline"],
        "show_stats": True, "show_sessions": True, "show_giveaways": True,
        "show_levels": True, "show_economy": True, "show_links": True,
    })

    if "economy" in core.modules:
        await core.modules["economy"].update_config(public_enabled=True)
        for i, n in people:
            av = f"https://cdn.discordapp.com/avatars/{uid(i)}/x.png" if avatar_urls else ""
            await add("economy_wallets", user_id=str(uid(i)), username=n, avatar_url=av,
                      balance=int(9200 * weight[(i * 7) % len(NAMES)]), earned=12000, daily_streak=rng.randint(0, 9), updated_ts=now_ts)
        for k in range(60):
            reason, amount = rng.choice([("message", 3), ("voice", 12), ("daily", 140), ("work", 95), ("levelup", 50), ("shop", -600)])
            await add("economy_transactions", ts=now_ts - k * 5200 - 300, user_id=str(uid(rng.randrange(16))), delta=amount, reason=reason)
        for k, (name, desc, kind, price, emoji) in enumerate(t["shop"]):
            await add("economy_shop_items", name=name, description=desc, kind=kind, price=price, emoji=emoji, position=k,
                      role_id=str(BASE_ID + 502) if kind in ("role", "color") else "")

    if "polls" in core.modules:
        for k, (q, opts) in enumerate(t["polls"]):
            await add("polls", channel_id=text[2], message_id=str(BASE_ID + 700 + k), question=q,
                      options=[{"emoji": "", "label": o} for o in opts], status="ended" if k == 2 else "running",
                      ends_at_utc=(today + timedelta(days=2 - 3 * (k == 2), hours=3)).isoformat())
            for i in range(24 - 5 * k):
                await add("polls_votes", poll_id=k + 1, user_id=str(uid(i)), option_index=rng.choices(range(len(opts)), [5, 3, 2, 2][:len(opts)])[0])

    if "giveaways" in core.modules:
        for k, (prize, winners) in enumerate(t["giveaways"]):
            done = k == 2
            await add("giveaways", channel_id=text[0], message_id=str(BASE_ID + 720 + k), prize=prize, winners_count=winners,
                      min_level=5 * (k == 0), ends_at_utc=(today + timedelta(days=-2 if done else k + 1, hours=4)).isoformat(),
                      status="ended" if done else "running", winners=[str(uid(4))] if done else [])
            for i in range(22 - 4 * k):
                await add("giveaways_entries", giveaway_id=k + 1, user_id=str(uid(i)))

    if "sessions" in core.modules:
        monday = (today - timedelta(days=today.weekday())).replace(hour=20, minute=0, second=0, microsecond=0)
        for k, (game, desc, slots) in enumerate(t["sessions"]):
            start = max(monday + timedelta(days=[4, 5, 2, 6, 3][k]),
                        today.replace(hour=20, minute=0, second=0, microsecond=0) + timedelta(days=k % 2 + 1))
            await add("sessions", game=game, description=desc, starts_at_utc=start.isoformat(), slots=slots, organizer_id=str(uid(k)),
                      channel_id=text[4], status="planned", recurrence="weekly" if k == 0 else "")
            for i in range(slots - 1 - k % 3):
                await add("sessions_participants", session_id=k + 1, user_id=str(uid(i + k)), status="going", ts=today.isoformat())

    if "tickets" in core.modules:
        await add("tickets_panels", channel_id=text[3], message_id=str(BASE_ID + 740), title=t["panel"], description=t["panel_desc"])
        for k, (label, emoji) in enumerate(t["tcats"]):
            await add("tickets_categories", panel_id=1, label=label, emoji=emoji, staff_role_ids=[str(BASE_ID + 504)], position=k)
        for k in range(11):
            done = k > 4
            await add("tickets", number=42 - k, panel_id=1, category_id=k % 3 + 1, category_label=t["tcats"][k % 3][0],
                      channel_id=str(BASE_ID + 760 + k), author_id=str(uid(8 + k)), author_name=NAMES[8 + k],
                      claimed_by=str(uid(1 + k % 3)) if k != 0 else "", claimed_by_name=NAMES[1 + k % 3] if k != 0 else "",
                      claimed_at=iso(today - timedelta(hours=5 * k - 1)) if k else None, status="closed" if done else "open",
                      opened_at=iso(today - timedelta(hours=5 * k + 1)), closed_at=iso(today - timedelta(hours=5 * k - 7)) if done else None)

    if "moderation" in core.modules:
        for k, (action, reason) in reversed(list(enumerate(t["infr"]))):  # la plus ancienne d'abord : numéros croissants
            await add("moderation_infractions", ts=iso(today - timedelta(hours=19 * k + 2)), guild_id=str(core.settings.guild_id),
                      user_id=str(uid(10 + k)), user_name=NAMES[10 + k], moderator_id=str(uid(k % 2 + 1)),
                      moderator_name=NAMES[k % 2 + 1], action=action, reason=reason,
                      duration_seconds=3600 if action == "timeout" else None, active=int(k < 3))

    if "automod" in core.modules:
        with i18n.using(core.locale):
            deleted, warned = str(automod._DELETED), str(automod._SANCTIONS[0]) % {"n": 1}
        for k in range(34):
            flt, detail = t["hits"][min(5, int(rng.expovariate(0.6)))]
            i = 9 + min(12, int(rng.expovariate(0.4)))
            await add("automod_hits", ts=iso(today - timedelta(hours=4.5 * k)), user_id=str(uid(i)), user_name=NAMES[i],
                      channel_id=text[2], filter=flt, detail=detail, actions=deleted if k % 3 else f"{deleted}, {warned}",
                      severity=1 + k % 2)

    if "customcmds" in core.modules:
        for k, (name, desc) in enumerate(t["cmds"]):
            await add("customcmds_commands", name=name, description=desc, trigger_type="slash",
                      response_type="embed" if k % 2 else "text", content=desc, embed_title=desc, uses=128 - 31 * k)

    if "scheduler" in core.modules:
        for k, (title, kind) in enumerate(t["sched"]):
            noon = today.replace(hour=17, minute=0, second=0, microsecond=0)
            if kind == "monthly":
                nxt = (noon.replace(day=28) + timedelta(days=4)).replace(day=1)
            else:
                nxt = noon + timedelta(days=(([4, 0][k] - noon.weekday() - 1) % 7) + 1)
            await add("scheduler_messages", title=title, channel_id=text[0], content=title, schedule_type=kind,
                      time_of_day="18:00", weekdays=json.dumps([nxt.weekday()]) if kind == "weekly" else None,
                      day_of_month=1 if kind == "monthly" else None, next_run_utc=nxt.isoformat())

    if "rolemenus" in core.modules:
        name, desc, opts = t["menu"]
        await add("rolemenus_menus", name=name, title=name, description=desc, channel_id=text[1], style="buttons")
        for k, o in enumerate(opts):
            await add("rolemenus_options", menu_id=1, role_id=str(BASE_ID + 500 + k), label=o, emoji="🎮🎬🎵📷"[k], position=k)

    if "alerts" in core.modules:
        for k, (kind, name) in enumerate(t["feeds"]):
            await add("alerts_feeds", type=kind, source=["UC" + "x" * 22, "https://example.org/feed.xml"][k], name=name,
                      channel_id=text[0], initialized=1, last_check=today.isoformat(), error_count=5 * k,
                      last_error="HTTP 404" if k else "")

    await db.execute("DELETE FROM dashboard_audit")
    for hours, action, detail, i in ((52, "scheduler_create", "", 3), (27, "access_rule_save", "", 0),
                                     (20, "automod_filters", "", 1), (2, "module_toggle", "giveaways -> on", 0)):
        await add("dashboard_audit", ts=iso(today - timedelta(hours=hours)), action=action, details=detail, actor=NAMES[i], actor_id=str(uid(i)))

    if "embeds" in core.modules:
        title, desc = t["embed"]
        await add("embeds_templates", name=title, payload={"content": "", "embeds": [{
            "title": title, "description": desc, "color": 0x2DD4BF, "footer": {"text": t["guild"]},
            "fields": [{"name": "📍", "value": t["voice"][0], "inline": True}, {"name": "🕘", "value": "21:00", "inline": True}]}]})

    if "rules" in core.modules:
        title, body, button = t["rules"]
        await core.modules["rules"].update_config(channel_id=text[1], role_id=str(BASE_ID + 500), title=title, text=body, button_label=button)

    if "welcome" in core.modules:
        title, body = t["welcome"]
        welcome = core.modules["welcome"]
        await welcome.update_config(join_channel_id=text[2], join_title=title, join_text=body,
                                    leave_text=welcome.resolved_default_config()["leave_text"])

    if "logs" in core.modules:
        await core.modules["logs"].update_config(channel_id=text[6])
        for k, (category, summary) in reversed(list(enumerate(t["journal"]))):
            await add("logs_entries", ts=iso(today - timedelta(minutes=23 * k + 4)), category=category, summary=summary)

    if "birthdays" in core.modules:
        await core.modules["birthdays"].update_config(channel_id=text[2])
        for i, n in people[:18]:
            await add("birthdays", user_id=uid(i), username=n, day=(i * 7) % 27 + 1, month=(i * 5) % 12 + 1)

    if "tempvoice" in core.modules:
        await add("tempvoice_hubs", hub_channel_id=voice[1], category_id=str(BASE_ID + 302))
        await add("tempvoice_channels", channel_id=voice[2], hub_id=1, owner_id=str(uid(11)), created_at=iso(today - timedelta(minutes=35)))


def make_settings(directory: Path, host: str, port: int):
    from discordiabot.config import Settings

    return Settings(token=None, guild_id=GUILD_ID, db_path=directory / "demo.db", web_host=host, web_port=port,
                    dashboard_password=DEMO_PASSWORD, secret_key="demo-" + "0" * 40, timezone="Europe/Paris",
                    public_url=f"http://{host}:{port}", brand_name=os.getenv("BRAND_NAME") or "DiscordiaBot (démo)")


async def build_core(directory: Path, host: str = "127.0.0.1", port: int = 8790, dashboard: bool = True,
                     lang: str = "fr", avatar_urls: bool = False):
    """Core de démo prêt à servir : base neuve, tous les modules actifs et remplis, serveur Discord simulé.

    ``dashboard=False`` : seul lol est actif et rempli (usage tests unitaires légers).
    """
    from discordiabot.core import Core, discover_modules
    from discordiabot.db import Database

    directory.mkdir(parents=True, exist_ok=True)
    os.environ["RIOT_API_KEY"] = DEMO_KEY
    os.environ.setdefault("DISCORDIABOT_DDRAGON_DIR", str(directory / "ddragon"))
    settings = make_settings(directory, host, port)
    for suffix in ("", "-wal", "-shm"):  # une démo repart toujours d'une base neuve, dans son propre dossier
        (directory / f"demo.db{suffix}").unlink(missing_ok=True)
    core = Core(settings, Database(settings.db_path))
    await core.start(discover_modules(settings), with_bot=False)
    await core.set_locale(lang)
    from discordiabot.web import auth, setup
    await auth.ensure_schema(core.db)
    await auth.set_meta(core.db, setup.DONE_KEY, "1")  # rien à configurer dans une démo : pas de rappel à l'accueil
    if dashboard:
        await seed_dashboard(core, lang=lang, avatar_urls=avatar_urls)
        core.bot = fake_bot(DEMO_TEXT.get(lang, DEMO_TEXT["fr"]), core.settings.guild_id)
    lol = core.modules.get("lol")
    if lol is not None:
        counts = await seed(core)
        lol.riot.transport = DemoRiot(generate_matches(time.time()))
        lol.dd = OfflineDD(directory / "ddragon")
        lol.demo_counts = counts
    return core


async def run(directory: Path, host: str, port: int, lang: str = "fr") -> None:
    import uvicorn
    from discordiabot.web.app import create_app

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    core = await build_core(directory, host, port, lang=lang)
    log = logging.getLogger("discordiabot.demo")
    log.info("Démo prête : http://%s:%s  (mot de passe : %s) — données dans %s", host, port, DEMO_PASSWORD, directory)
    server = uvicorn.Server(uvicorn.Config(create_app(core), host=host, port=port, log_level="warning"))
    try:
        await server.serve()
    finally:
        await core.db.close()


def main() -> None:
    ap = argparse.ArgumentParser(description="Instance de démonstration hors-ligne (données fictives).")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--lang", choices=sorted(DEMO_TEXT), default="fr")
    ap.add_argument("--dir", type=Path, default=None, help="dossier de la base de démo (défaut : dossier temporaire)")
    args = ap.parse_args()
    directory = args.dir or Path(tempfile.mkdtemp(prefix="discordiabot-demo-"))
    asyncio.run(run(directory, args.host, args.port, lang=args.lang))


if __name__ == "__main__":
    main()
