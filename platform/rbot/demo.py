"""Mode démo : une instance complète avec des données d'exemple, sans Discord, sans clé Riot, sans réseau.

    python -m rbot.demo [--port 8790] [--host 127.0.0.1] [--dir DOSSIER]

- une base SQLite neuve (dossier temporaire par défaut ; jamais ``platform/data/``) ;
- six membres fictifs avec leurs comptes, rangs, historique de rang et ~140 parties générées de façon déterministe ;
- une fausse API Riot (``DemoRiot``) branchée sur le client réel : aucune requête ne sort de la machine ;
- aucun jeton Discord : le bot n'est pas démarré, seule l'interface web tourne (mot de passe : ``demo-discordia``).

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
        if "/status/" in url:
            return 200, {"id": PLATFORM, "name": "Demo", "maintenances": [], "incidents": []}
        return 404, {"status": {"status_code": 404}}


class OfflineDD:
    """Data Dragon hors-ligne : vraie classe, remplie en mémoire (noms de champions), aucune requête réseau."""

    def __new__(cls, directory: Path):
        from rbot.modules.lol.riot import DataDragon

        class _Offline(DataDragon):
            async def refresh(self, force: bool = False) -> bool:
                return True

            def _save(self) -> None:  # rien n'est écrit sur disque
                pass

        dd = _Offline(directory)
        dd.version = "16.23.1"
        dd.fetched_at = time.time()
        dd.champions = {str(cid): {"id": name.replace(" ", ""), "name": name} for cid, name in CHAMP_BY_ID.items()}
        dd._loaded = True
        return dd


# --- données -------------------------------------------------------------------------------------
async def seed(core, now: float | None = None) -> dict[str, int]:
    """Remplit la base de la démo (idempotent : réécrit les mêmes lignes)."""
    from rbot.modules.lol import logic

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
    return {"membres": len(MEMBERS), "parties": len(matches), "ligue": ligue}


#: modules actifs dans la démo, en plus de lol : de quoi montrer un tableau de bord vivant
HOME_MODULES = ("moderation", "automod", "levels", "birthdays", "giveaways", "scheduler", "alerts", "sessions",
                "tickets", "stats")


async def seed_dashboard(core: Any, now: datetime | None = None) -> None:
    """Données fictives des autres modules : de quoi remplir l'accueil (à traiter, à venir, activité, changements)."""
    now = (now or datetime.now(timezone.utc)).replace(second=0, microsecond=0)
    db, rng, day = core.db, random.Random(7), timedelta(days=1)
    active = {n for n in HOME_MODULES if n in core.modules}
    for name in active:
        await db.set_module_enabled(name, True)
    sql = lambda dt: dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")  # noqa: E731
    evening = (now.astimezone(ZoneInfo(core.settings.timezone))
               .replace(hour=21, minute=0) + day)
    ids = [m[0] for m in MEMBERS]
    if "tickets" in active:
        for number, label, author, age in ((42, "signalement", 1, 192), (43, "support", 2, 40)):
            await db.execute("INSERT INTO tickets(number, category_label, author_id, author_name, opened_at) "
                             "VALUES (?, ?, ?, ?, ?)", (number, label, str(ids[author]), MEMBERS[author][1],
                                                        sql(now - timedelta(minutes=age))))
    if "scheduler" in active:
        for title, kind, status, nxt in (("Soirée du vendredi", "weekly", "erreur : salon introuvable", 3 * day),  # i18n: ok
                                         ("Rappel du tournoi", "once", "", day)):
            await db.execute("INSERT INTO scheduler_messages(title, content, schedule_type, time_of_day, weekdays, enabled, "
                             "next_run_utc, last_status) VALUES (?, ?, ?, '20:00', '4', 1, ?, ?)",
                             (title, title, kind, (evening - timedelta(hours=2) + nxt - day).astimezone(timezone.utc)
                              .isoformat(), status))
    if "alerts" in active:
        await db.execute("INSERT INTO alerts_feeds(type, source, name, last_check, last_error, error_count) "
                         "VALUES ('rss', 'https://example.org/flux.xml', 'Chaîne de Dorian', ?, 'HTTP 404', 5)",
                         ((now - timedelta(minutes=10)).isoformat(),))
    if "automod" in active:
        for i in range(6):
            await db.execute("INSERT INTO automod_hits(ts, user_id, user_name, filter, actions) VALUES (?, ?, ?, 'links', ?)",
                             (sql(now - timedelta(hours=1 + 3 * i)), str(ids[i % 3]), MEMBERS[i % 3][1], "supprimé"))  # i18n: ok
    if "sessions" in active:
        for game, slots, going, when in (("Valorant", 5, 4, evening - day), ("League of Legends", 10, 6, evening + 3 * day)):
            sid = await db.execute("INSERT INTO sessions(game, starts_at_utc, slots, organizer_id, created_at) "
                                   "VALUES (?, ?, ?, ?, ?)", (game, when.astimezone(timezone.utc).isoformat(), slots,
                                                              str(ids[2]), sql(now)))
            for uid in ids[:going]:
                await db.execute("INSERT INTO sessions_participants(session_id, user_id, ts) VALUES (?, ?, ?)",
                                 (sid, str(uid), sql(now)))
    if "giveaways" in active:
        gid = await db.execute("INSERT INTO giveaways(prize, ends_at_utc) VALUES (?, ?)",
                               ("Une clé de jeu au choix", (evening + timedelta(hours=1)).astimezone(timezone.utc).isoformat()))
        for uid in ids:
            await db.execute("INSERT INTO giveaways_entries(giveaway_id, user_id) VALUES (?, ?)", (gid, str(uid)))
    if "birthdays" in active:
        await core.modules["birthdays"].update_config(channel_id=str(GUILD_ID + 1))
        for i, after in ((3, 1), (4, 5)):
            d = (evening + (after - 1) * day).date()
            await db.execute("INSERT INTO birthdays(user_id, username, day, month) VALUES (?, ?, ?, ?)",
                             (ids[i], MEMBERS[i][1], d.day, d.month))
    if "stats" in active:
        today = core.modules["stats"].today()
        for back in range(1, 31):
            date, weekend = today - back * day, (today - back * day).weekday() >= 4
            for uid in ids:
                await db.execute("INSERT INTO stats_messages_daily VALUES (?, '1', ?, ?)",
                                 (date.isoformat(), str(uid), rng.randint(24, 44) * (2 if weekend else 1) - back // 2))
                await db.execute("INSERT INTO stats_voice_daily VALUES (?, '2', ?, ?)",
                                 (date.isoformat(), str(uid), rng.randint(40, 110) * (2 if weekend else 1)))
            await db.execute("INSERT INTO stats_members_daily VALUES (?, ?, ?, ?)",
                             (date.isoformat(), rng.randint(0, 3), rng.randint(0, 1), 248 - back))
    for action, details, who, ago in (("scheduler_create", "", 3, 50), ("access_rule_save", "", 0, 28),
                                      ("automod_filters", "", 1, 20), ("module_toggle", "giveaways -> on", 0, 2)):
        await db.execute("INSERT INTO dashboard_audit(ts, action, details, actor, actor_id) VALUES (?, ?, ?, ?, ?)",
                         (sql(now - timedelta(hours=ago)), action, details, MEMBERS[who][1], str(ids[who])))


def make_settings(directory: Path, host: str, port: int):
    from rbot.config import Settings

    return Settings(token=None, guild_id=GUILD_ID, db_path=directory / "demo.db", web_host=host, web_port=port,
                    dashboard_password=DEMO_PASSWORD, secret_key="demo-" + "0" * 40, timezone="Europe/Paris",
                    public_url=f"http://{host}:{port}", brand_name=os.getenv("BRAND_NAME") or "DiscordiaBot (démo)")


async def build_core(directory: Path, host: str = "127.0.0.1", port: int = 8790, dashboard: bool = True):
    """Core de démo prêt à servir : base neuve, module lol branché sur la fausse API, données semées.

    ``dashboard=False`` : seul lol est actif et rempli, l'appelant sème les autres modules."""
    from rbot.core import Core, discover_modules
    from rbot.db import Database

    directory.mkdir(parents=True, exist_ok=True)
    os.environ["RIOT_API_KEY"] = DEMO_KEY
    os.environ.setdefault("RBOT_DDRAGON_DIR", str(directory / "ddragon"))
    settings = make_settings(directory, host, port)
    for suffix in ("", "-wal", "-shm"):  # une démo repart toujours d'une base neuve, dans son propre dossier
        (directory / f"demo.db{suffix}").unlink(missing_ok=True)
    core = Core(settings, Database(settings.db_path))
    await core.start(discover_modules(settings), with_bot=False)
    from rbot.web import auth, setup
    await auth.ensure_schema(core.db)
    await auth.set_meta(core.db, setup.DONE_KEY, "1")  # rien à configurer dans une démo : pas de rappel à l'accueil
    if dashboard:
        await seed_dashboard(core)
    lol = core.modules.get("lol")
    if lol is not None:
        counts = await seed(core)
        lol.riot.transport = DemoRiot(generate_matches(time.time()))
        lol.dd = OfflineDD(directory / "ddragon")
        lol.demo_counts = counts
    return core


async def run(directory: Path, host: str, port: int) -> None:
    import uvicorn
    from rbot.web.app import create_app

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    core = await build_core(directory, host, port)
    log = logging.getLogger("rbot.demo")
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
    ap.add_argument("--dir", type=Path, default=None, help="dossier de la base de démo (défaut : dossier temporaire)")
    args = ap.parse_args()
    directory = args.dir or Path(tempfile.mkdtemp(prefix="discordiabot-demo-"))
    asyncio.run(run(directory, args.host, args.port))


if __name__ == "__main__":
    main()
