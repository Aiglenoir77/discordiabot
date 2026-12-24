"""Tests du module League of Legends (sans réseau : réponses Riot simulées)."""
from __future__ import annotations

import asyncio
import copy
import json
import types
from types import SimpleNamespace

import pytest

from discordiabot.modules.lol import embeds, logic
from discordiabot.modules.lol.module import LolModule, LinkError, error_text
from discordiabot.modules.lol.riot import (DataDragon, KeyMissing, KeyRejected, RateLimited, RateLimiter, RiotClient,
                                   TTLCache)

NOW = 1_764_600_000.0  # ~ 1er décembre 2025, peu importe : on fixe les horodatages autour

PUUID_A = "puuid-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
PUUID_B = "puuid-bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"


# --- jeux de données réalistes -----------------------------------------------------------------------
def account(puuid=PUUID_A, name="Exampleplayer", tag="EUW"):
    return {"puuid": puuid, "gameName": name, "tagLine": tag}


def summoner(puuid=PUUID_A, level=312, icon=5432):
    return {"puuid": puuid, "profileIconId": icon, "revisionDate": 1764590000000, "summonerLevel": level}


def entries(tier="GOLD", rank="II", lp=57, wins=48, losses=41, flex=True):
    out = [{"leagueId": "x", "queueType": "RANKED_SOLO_5x5", "tier": tier, "rank": rank, "puuid": PUUID_A,
            "leaguePoints": lp, "wins": wins, "losses": losses, "veteran": False, "inactive": False,
            "freshBlood": False, "hotStreak": True}]
    if flex:
        out.append({"leagueId": "y", "queueType": "RANKED_FLEX_SR", "tier": "SILVER", "rank": "I", "puuid": PUUID_A,
                    "leaguePoints": 12, "wins": 10, "losses": 12})
    return out


def participant(puuid, champ_id, champ, team, win, k, d, a, cs=180, jungle=12, dmg=24300, vision=31, **kw):
    p = {"puuid": puuid, "riotIdGameName": kw.pop("name", "Joueur"), "riotIdTagline": "EUW", "championId": champ_id,
         "championName": champ, "teamId": team, "win": win, "kills": k, "deaths": d, "assists": a,
         "totalMinionsKilled": cs, "neutralMinionsKilled": jungle, "totalDamageDealtToChampions": dmg,
         "visionScore": vision, "goldEarned": 12000, "teamPosition": "MIDDLE", "champLevel": 16,
         "gameEndedInEarlySurrender": False, "pentaKills": 0, "item0": 3089, "perks": {"x": 1}}
    p.update(kw)
    return p


def match(mid="EUW1_7000000001", queue=420, end_offset=600, duration=1800, players=None):
    players = players or [participant(PUUID_A, 103, "Ahri", 100, True, 7, 2, 9)] + [
        participant(f"other-{i}", 1 + i, f"Champ{i}", 100 if i < 4 else 200, i < 4, 3, 4, 5) for i in range(9)]
    end_ms = int((NOW - end_offset) * 1000)
    return {"metadata": {"dataVersion": "2", "matchId": mid, "participants": [p["puuid"] for p in players]},
            "info": {"gameCreation": end_ms - duration * 1000 - 60000, "gameDuration": duration,
                     "gameEndTimestamp": end_ms, "gameStartTimestamp": end_ms - duration * 1000,
                     "gameMode": "CLASSIC", "queueId": queue, "platformId": "EUW1", "participants": players,
                     "teams": [{"teamId": 100, "win": players[0]["win"]}, {"teamId": 200, "win": not players[0]["win"]}]}}


class FakeRiot:
    """Transport simulé : routes (sous-chaîne d'URL → (statut, en-têtes, JSON)) et journal des appels."""

    def __init__(self):
        self.routes: list[tuple[str, tuple[int, dict, object]]] = []
        self.calls: list[str] = []

    def add(self, fragment, body, status=200, headers=None):
        self.routes.insert(0, (fragment, (status, headers or {"X-App-Rate-Limit": "20:1,100:120"}, body)))

    async def __call__(self, url, headers):
        assert headers.get("X-Riot-Token"), "en-tête X-Riot-Token manquant"
        self.calls.append(url)
        for fragment, (status, h, body) in self.routes:
            if fragment in url:
                return status, h, json.dumps(body).encode() if body is not None else b"{}"
        return 404, {}, b'{"status": {"status_code": 404}}'


async def _nosleep(_):
    return None


class FakeDD:
    version = "16.23.1"

    def champion_name(self, cid, fallback=""):
        return {"103": "Ahri", "64": "Lee Sin"}.get(str(cid), fallback or "?")

    def champion_icon(self, cid, fallback=""):
        return f"https://ddragon.leagueoflegends.com/cdn/{self.version}/img/champion/{fallback or cid}.png"

    def profile_icon(self, icon):
        return f"https://ddragon.leagueoflegends.com/cdn/{self.version}/img/profileicon/{icon}.png"

    def _ensure_loaded(self):
        pass

    async def refresh(self, force=False):
        return True


class FakeChannel:
    def __init__(self):
        self.sent = []
        self.id = 1500000000000013865

    async def send(self, content=None, **kw):
        self.sent.append(kw.get("embed"))
        return SimpleNamespace(id=len(self.sent), channel=self)


@pytest.fixture
async def lol(tmp_path, monkeypatch):
    from discordiabot.core import Core
    from discordiabot.db import Database
    from tests.conftest import make_settings

    monkeypatch.setenv("RIOT_API_KEY", "RGAPI-test-0000")
    monkeypatch.setattr(LolModule, "DDRAGON_DIR", tmp_path / "ddragon")
    core = Core(make_settings(tmp_path), Database(tmp_path / "lol.db"))
    await core.start([LolModule], with_bot=False)
    mod: LolModule = core.modules["lol"]
    await core.db.set_module_enabled("lol", True)
    fake = FakeRiot()
    mod.riot.transport = fake
    mod.riot.sleep = _nosleep
    mod.dd = FakeDD()
    channel = FakeChannel()

    async def _channel(_cid):
        return channel

    mod._channel = _channel
    mod.fake, mod.channel_out = fake, channel
    yield mod
    await core.db.close()


def setup_account(fake, puuid=PUUID_A, name="Exampleplayer", tier="GOLD", rank="II", lp=57):
    fake.add(f"by-riot-id/{name}/EUW", account(puuid, name))
    fake.add(f"summoners/by-puuid/{puuid}", summoner(puuid))
    fake.add(f"entries/by-puuid/{puuid}", entries(tier, rank, lp))


# --- limiteur -------------------------------------------------------------------------------------------
class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    async def sleep(self, s):
        self.t += s


async def _linked(lol, uid=111, puuid=PUUID_A, name="Exampleplayer", notify=True):
    setup_account(lol.fake, puuid, name)
    await lol.link(uid, f"{name}#EUW", display_name=name)
    await lol.set_notify(uid, notify)
    return await lol.repo.get(uid)


# --- équilibreur ---------------------------------------------------------------------------------------
def _players(values):
    return [{"id": str(i), "name": f"J{i}", "value": v} for i, v in enumerate(values)]


# --- web ----------------------------------------------------------------------------------------------
def _seed(c):
    async def go():
        await c.core.db.connect()
        repo = c.core.modules["lol"].repo
        await repo.upsert(111, puuid=PUUID_A, game_name="Exampleplayer", tag_line="EUW", platform="euw1",
                          linked_at=NOW, display_name="Red", notify=1, solo_tier="DIAMOND", solo_division="II",
                          solo_lp=40, solo_wins=60, solo_losses=50, summoner_level=300)
        await repo.upsert(222, puuid=PUUID_B, game_name="Keen", tag_line="EUW", platform="euw1", linked_at=NOW,
                          display_name="Keen")
        m = logic.trim_match(match("EUW1_web", end_offset=3600))
        m["info"]["gameEndTimestamp"] = int((logic.now_ts() - 3600) * 1000)
        await repo.save_match("EUW1_web", m, logic.match_end_ts(m["info"]), NOW)
        await repo.mark_seen(111, ["EUW1_web"], NOW)
        await c.core.db.close()
    asyncio.run(go())


async def _cfg(c, mod):
    from discordiabot.db import Database
    db = Database(mod.core.db.path)
    await db.connect()
    row = await db.get_module_row("lol")
    await db.close()
    return {**mod.default_config, **row["config"]}


# --- carte de partie en cours, salon live, fin de partie -----------------------------------------------
def _game10(gid=7123456789, friend=PUUID_A):
    parts = []
    for i in range(10):
        puuid = friend if i == 0 else f"p{i}"
        parts.append({"puuid": puuid, "teamId": 100 if i < 5 else 200, "championId": 103 if i == 0 else 64,
                      "riotId": ("Exampleplayer" if i == 0 else f"J{i}") + "#EUW"})
    return {"gameId": gid, "gameMode": "CLASSIC", "gameQueueConfigId": 420, "gameStartTime": 1764599000000,
            "gameLength": 0, "participants": parts}


class _Msg:
    def __init__(self, embed, channel, mid):
        self.embeds, self.channel, self.id = [embed], channel, mid

    async def edit(self, embed=None, **kw):
        self.embeds = [embed]


# --- carte image du récap (lot 2) ---------------------------------------------------------------------
from discordiabot.modules.lol import card as lolcard  # noqa: E402

PNG_SIG = b"\x89PNG\r\n\x1a\n"


def _png_size(data):
    from PIL import Image
    import io as _io
    return Image.open(_io.BytesIO(data)).size


def _icon_png(color=(200, 80, 40)):
    from PIL import Image
    import io as _io
    buf = _io.BytesIO()
    Image.new("RGB", (20, 20), color).save(buf, format="PNG")
    return buf.getvalue()


def _card_match(win=True, items=True, players=None):
    kw = ({"item0": 3089, "item1": 3020, "item6": 3340, "summoner1Id": 4, "summoner2Id": 14} if items
          else {"item0": 0})
    players = players or [participant(PUUID_A, 103, "Ahri", 100, win, 7, 2, 9, **kw)] + [
        participant(f"x{i}", i + 1, f"C{i}", 100 if i < 4 else 200, win if i < 4 else not win, 1, 1, 1)
        for i in range(9)]
    return logic.trim_match(match("EUW1_C1", players=players))


ROW_A = {"user_id": "111", "puuid": PUUID_A, "display_name": "Exampleplayer"}


class FileChannel(FakeChannel):
    async def send(self, content=None, **kw):
        self.files = getattr(self, "files", []) + [kw.get("file")]
        return await super().send(content, **kw)


# --- exploits (lot 3) ---------------------------------------------------------------------------------
def _p(**kw):
    base = {"kills": 3, "deaths": 4, "assists": 5, "win": True, "totalMinionsKilled": 100,
            "neutralMinionsKilled": 0}
    base.update(kw)
    return base


def _kinds(feats):
    return [f["feat"] for f in feats]


async def _feat_linked(lol):
    setup_account(lol.fake)
    await lol.link("111", "Exampleplayer#EUW", display_name="Red")
    await lol.set_notify("111", True)


# --- site communautaire (lot 4) ----------------------------------------------------------------------
from discordiabot.modules.lol import community, detail as lol_detail, public as lol_public  # noqa: E402


def _g(uid, mid, k, d, a, win, end, champ_id=103, champ="Ahri", team=100, remake=False, cs=6.0, penta=0):
    return {"user_id": uid, "match_id": mid,
            "s": {"kills": k, "deaths": d, "assists": a, "win": win, "end_ts": end, "champion_id": champ_id,
                  "champion": champ, "team_id": team, "remake": remake, "cs_per_min": cs, "pentakills": penta}}


from discordiabot.modules.lol import assets as lol_assets  # noqa: E402


PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 300
JPG = b"\xff\xd8\xff\xe0" + b"0" * 300


class _FakeImgHttp:
    def __init__(self):
        self.urls = []

    async def get(self, url, headers):
        self.urls.append(url)
        return (404, {}, b"") if "Absent" in url else (200, {"Content-Type": "image/png"}, JPG if url.endswith(".jpg") else PNG)


# --- ligue interne -------------------------------------------------------------------------------------
from discordiabot.modules.lol import elo  # noqa: E402
from discordiabot.modules.lol.ligue import LeagueError  # noqa: E402

NOV = NOW - 10 * 86400  # novembre 2025 (NOW ≈ 1er décembre 2025)


TEAM_B = [("1", "Alpha"), ("2", "Bravo")]
TEAM_R = [("3", "Charlie"), ("4", "Delta")]


class FakeRole:
    def __init__(self, rid):
        self.id, self.members = rid, []


class FakeMember:
    def __init__(self, uid, roles=()):
        self.id, self.roles = uid, list(roles)

    async def add_roles(self, *roles, reason=None):
        for r in roles:
            self.roles.append(r)
            r.members.append(self)

    async def remove_roles(self, *roles, reason=None):
        for r in roles:
            self.roles.remove(r)
            r.members.remove(self)


# --- progression du rang et badges (lot B) -------------------------------------------------------------
from discordiabot.modules.lol import progress  # noqa: E402


def _games(n, champ="Ahri", win=True, start=NOW, **kw):
    return [{"win": win if not callable(win) else win(i), "remake": False, "end_ts": start + i * 3600,
             "champion": champ, "champion_id": 103, "kills": kw.get("k", 5), "deaths": kw.get("d", 3)}
            for i in range(n)]


# --- lot C : paris en Pièces ------------------------------------------------------------------------
from discordiabot.modules.lol import bets as lolbets, duo as lolduo  # noqa: E402
from discordiabot.modules.lol.bets import BetError  # noqa: E402
from discordiabot.modules.lol.duo import DuoError  # noqa: E402


class FakeEcoRepo:
    """Faux module économie : soldes en mémoire, extra exécutés dans la même transaction (rollback sinon)."""

    def __init__(self, db):
        self.db, self.bal, self.log = db, {}, []

    async def _tx(self, extra):
        conn = self.db.conn
        try:
            for sql, params in extra or []:
                await conn.execute(sql, params)
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise

    async def debit(self, uid, amount, reason, ref="", *, extra=None, now=None):
        uid = str(uid)
        if self.bal.get(uid, 0) < amount:
            return None
        await self._tx(extra)  # lève → solde inchangé
        self.bal[uid] -= amount
        self.log.append((uid, -amount, reason))
        return self.bal[uid]

    async def credit(self, uid, amount, reason, ref="", *, extra=None, now=None, **kw):
        await self._tx(extra)
        self.bal[str(uid)] = self.bal.get(str(uid), 0) + amount
        self.log.append((str(uid), amount, reason))
        return self.bal[str(uid)]


class FakeEconomy:
    def __init__(self, db, enabled=True):
        self.repo, self.enabled = FakeEcoRepo(db), enabled

    async def is_enabled(self):
        return self.enabled

    async def money(self, n):
        return f"{n} RC"


async def _bets_setup(lol, mode="fixed"):
    eco = FakeEconomy(lol.core.db)
    lol.core.modules["economy"] = eco
    eco.repo.bal.update({"500": 1000, "501": 1000, "111": 1000})
    await _linked(lol)
    sent = []

    class Chan:
        id = 555

        async def send(self, content=None, **kw):
            m = _Msg(kw.get("embed"), self, 1)
            m.view = kw.get("view")
            sent.append(m)
            return m

        async def fetch_message(self, mid):
            return sent[0]

    async def _channel(cid):
        return Chan()

    lol._channel = _channel
    await lol.update_config(live_enabled=True, live_channel="555", bets_enabled=True, bets_odds_mode=mode)
    lol.fake.add(f"entries/by-puuid/{PUUID_A}", entries())
    return eco, sent


def _end(win=True, remake=False):
    p = participant(PUUID_A, 103, "Ahri", 100, win, 10, 2, 8, gameEndedInEarlySurrender=remake)
    return logic.trim_match(match("EUW1_7123456789", players=[p], duration=200 if remake else 1800))


async def _duo_members(lol):
    await _linked(lol)  # 111 : Or II
    await lol.repo.upsert(222, puuid=PUUID_B, platform="euw1", game_name="Bob", tag_line="EUW", display_name="Bob", linked_at=NOW,
                          solo_tier="SILVER", solo_division="I", roles_pref="UTILITY")
    await lol.repo.upsert(333, puuid="p333", platform="euw1", game_name="Cid", tag_line="EUW", display_name="Cid", linked_at=NOW,
                          solo_tier="DIAMOND", solo_division="I", roles_pref="UTILITY")


# --- lot D : fil, détail de partie, chargement paresseux, filtres ------------------------------------------
FULL_ID = "EUW1_7000000001"


def _full_raw(mid=FULL_ID):
    m = match(mid, end_offset=3600)
    m["info"]["gameEndTimestamp"] = int((logic.now_ts() - 3600) * 1000)
    for p in m["info"]["participants"]:
        p["totalDamageTaken"] = 1000
        p["firstBloodKill"] = p["puuid"] == PUUID_A
        p["riotIdGameName"] = p["riotIdGameName"] if p["puuid"] != PUUID_A else "Exampleplayer"
    m["info"]["participants"][1]["riotIdGameName"] = "Inconnu"
    m["info"]["teams"] = [
        {"teamId": 100, "win": True, "objectives": {"tower": {"first": True, "kills": 9}, "dragon": {"first": False, "kills": 3},
                                                     "baron": {"first": True, "kills": 1}, "riftHerald": {"first": True, "kills": 2},
                                                     "inhibitor": {"first": True, "kills": 2}}},
        {"teamId": 200, "win": False, "objectives": {"tower": {"first": False, "kills": 2}, "dragon": {"first": True, "kills": 1}}}]
    return m


def _public_seed(c):
    _seed(c)

    async def go():
        await c.core.db.connect()
        repo = c.core.modules["lol"].repo
        m = logic.trim_match(_full_raw())
        await repo.save_match(FULL_ID, m, logic.match_end_ts(m["info"]), NOW)
        await repo.mark_seen(111, [FULL_ID], NOW)
        await c.core.db.close()
    asyncio.run(go())


def _wait_tasks(c, mod):
    async def w():
        for name in ("_full_loader", "_timeline_loader"):
            ld = getattr(mod, name, None)
            for _ in range(50):  # borné : jamais de boucle infinie
                pending = [t for t in list(ld.tasks) if not t.done()] if ld else []
                if not pending:
                    break
                await asyncio.wait(pending, timeout=5)
            if ld:
                ld.tasks.clear()
    c.portal.call(w)


# --- plusieurs comptes Riot par membre -----------------------------------------------------------------
PUUID_C = "puuid-cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
PUUID_D = "puuid-dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"


async def _two_accounts(lol, notify=True):
    """Membre 111 : Exampleplayer (principal, Or II) + Smurf (Platine IV)."""
    await _linked(lol, notify=notify)
    setup_account(lol.fake, PUUID_C, "Smurf", "PLATINUM", "IV", 10)
    await lol.link(111, "Smurf#EUW", label="smurf")
    return await lol.repo.accounts(111)


OLD_DDL = """
CREATE TABLE lol_accounts (user_id TEXT PRIMARY KEY, puuid TEXT NOT NULL, game_name TEXT NOT NULL DEFAULT '',
  tag_line TEXT NOT NULL DEFAULT '', platform TEXT NOT NULL DEFAULT 'euw1', summoner_level INTEGER, profile_icon INTEGER,
  linked_at REAL NOT NULL, display_name TEXT NOT NULL DEFAULT '', avatar_url TEXT, notify INTEGER NOT NULL DEFAULT 0,
  roles_pref TEXT NOT NULL DEFAULT '', solo_tier TEXT, solo_division TEXT, solo_lp INTEGER, solo_wins INTEGER,
  solo_losses INTEGER, flex_tier TEXT, flex_division TEXT, flex_lp INTEGER, flex_wins INTEGER, flex_losses INTEGER,
  rank_updated_at REAL, last_checked_at REAL, live_game_id TEXT, initialized INTEGER NOT NULL DEFAULT 0);
CREATE TABLE lol_matches (match_id TEXT PRIMARY KEY, data TEXT NOT NULL, queue_id INTEGER, game_end REAL,
  fetched_at REAL NOT NULL);
CREATE TABLE lol_matches_seen (match_id TEXT NOT NULL, user_id TEXT NOT NULL, seen_at REAL NOT NULL,
  PRIMARY KEY (match_id, user_id));
CREATE TABLE lol_feats (user_id TEXT NOT NULL, match_id TEXT NOT NULL, feat TEXT NOT NULL, ts REAL NOT NULL,
  detail TEXT NOT NULL DEFAULT '', PRIMARY KEY (user_id, match_id, feat));
CREATE TABLE lol_rank_history (user_id TEXT NOT NULL, date TEXT NOT NULL, queue TEXT NOT NULL, tier TEXT NOT NULL,
  division TEXT, lp INTEGER, wins INTEGER, losses INTEGER, PRIMARY KEY (user_id, date, queue));
"""


def _penta_match(mid, puuid, **kw):
    players = [participant(puuid, 103, "Ahri", 100, True, 12, 0, 8, pentaKills=1)] + [
        participant(f"o{mid}{i}", i + 1, f"C{i}", 100 if i < 4 else 200, i < 4, 1, 3, 2) for i in range(9)]
    return match(mid=mid, players=players, **kw)


def _seed_multi(c):
    async def go():
        await c.core.db.connect()
        repo = c.core.modules["lol"].repo
        await repo.upsert(111, puuid=PUUID_A, game_name="Exampleplayer", tag_line="EUW", platform="euw1",
                          linked_at=NOW, display_name="Red", notify=1, solo_tier="DIAMOND", solo_division="II",
                          solo_lp=40, solo_wins=60, solo_losses=50, summoner_level=300)
        await repo.upsert(111, puuid=PUUID_C, game_name="Smurfplayer", tag_line="EUW", platform="euw1",
                          linked_at=NOW + 1, label="smurf", solo_tier="GOLD", solo_division="I", solo_lp=10)
        for mid, puuid in (("EUW1_ma", PUUID_A), ("EUW1_mc", PUUID_C)):
            m = logic.trim_match(match(mid, end_offset=3600, players=[
                participant(puuid, 103, "Ahri", 100, True, 7, 2, 9)] + [
                participant(f"x{mid}{i}", 1 + i, f"Champ{i}", 100 if i < 4 else 200, i < 4, 3, 4, 5)
                for i in range(9)]))
            m["info"]["gameEndTimestamp"] = int((logic.now_ts() - 3600) * 1000)
            await repo.save_match(mid, m, logic.match_end_ts(m["info"]), NOW)
            await repo.mark_seen(111, [mid], NOW, puuid=puuid)
        await c.core.db.close()
    asyncio.run(go())


async def _seed_reload(lol):
    """Deux comptes, trois parties enregistrées sans objets (anciens enregistrements)."""
    await _two_accounts(lol)
    for mid, puuid in (("EUW1_r1", PUUID_A), ("EUW1_r2", PUUID_A), ("EUW1_r3", PUUID_C)):
        m = logic.trim_match(_penta_match(mid, puuid))
        for p in m["info"]["participants"]:
            p.pop("item0", None)
        await lol.repo.save_match(mid, m, logic.match_end_ts(m["info"]), NOW)
        await lol.repo.mark_seen(111, [mid], NOW, puuid=puuid)
        lol.fake.add(f"matches/{mid}", _penta_match(mid, puuid))
    await lol.repo.add_badge(111, "_init", "", NOW)  # évaluation initiale faite : les badges seraient annoncés
    lol.reload_wait = 0


# --- importation de l'historique -----------------------------------------------------------------------
def _seed_import(lol, a_ids, c_ids=(), big=False):
    """Routes simulées : listes d'identifiants (par tranche) et parties, la plus récente d'abord."""
    for puuid, ids in ((PUUID_A, a_ids), (PUUID_C, c_ids)):
        for start in range(0, max(len(ids), 1), 100):
            lol.fake.add(f"by-puuid/{puuid}/ids?start={start}&", ids[start:start + 100])
        for i, mid in enumerate(ids):
            if not any(f"matches/{mid}" in f for f, _ in lol.fake.routes):
                lol.fake.add(f"matches/{mid}", _penta_match(mid, puuid, end_offset=86400 * 3 + i * 3600,
                                                            queue=(420, 450, 400)[i % 3]))
    lol.reload_wait = 0
    if big:  # grosse importation : limites larges annoncées par l'API
        hdr = {"X-App-Rate-Limit": "5000:1,50000:120"}
        lol.fake.routes = [(f, (st, hdr, b)) for f, (st, _h, b) in lol.fake.routes]
        lol.riot.limiter.limits = [(5000, 1.0), (50000, 120.0)]


async def _collect(sent, content):
    sent.append(content)


# --- lot 6 : page de détail complète (score, SVG, onglets, chronologie) ----------------------------------------------
import xml.etree.ElementTree as ET  # noqa: E402

from discordiabot.modules.lol import charts as lol_charts, matchview as lol_matchview, perf as lol_perf  # noqa: E402


def _pl(team, k, d, a, dmg=20000, vision=20, cs=150, obj=3000, role="MIDDLE", win=True):
    return {"k": k, "d": d, "a": a, "dmg": dmg, "vision": vision, "cs": cs, "obj": obj, "team": team, "role": role,
            "win": win}


def _rich_raw(mid=FULL_ID):
    raw = _full_raw(mid)
    for i, p in enumerate(raw["info"]["participants"], start=1):
        p.update({"participantId": i, "physicalDamageDealtToChampions": 9000, "magicDamageDealtToChampions": 12000,
                  "trueDamageDealtToChampions": 3300, "damageSelfMitigated": 5000, "damageDealtToObjectives": 4000,
                  "damageDealtToTurrets": 1500, "totalHeal": 800, "totalDamageShieldedOnTeammates": 300,
                  "timeCCingOthers": 12, "wardsPlaced": 9, "wardsKilled": 3, "visionWardsBoughtInGame": 2,
                  "goldSpent": 10500, "summoner1Id": 4, "summoner2Id": 14,
                  "perks": {"statPerks": {"offense": 5008, "flex": 5008, "defense": 5002},
                            "styles": [{"description": "primaryStyle", "style": 8100,
                                        "selections": [{"perk": 8112}, {"perk": 8139}, {"perk": 8138}, {"perk": 8135}]},
                                       {"description": "subStyle", "style": 8300, "selections": [{"perk": 8304}, {"perk": 8347}]}]}})
    raw["info"]["participants"][0].update(kills=11, deaths=1, assists=9)
    raw["info"]["participants"][9].update(kills=0, deaths=9, assists=1)
    raw["info"]["teams"][0]["objectives"]["atakhan"] = {"first": False, "kills": 1}
    raw["info"]["teams"][0]["objectives"]["champion"] = {"first": True, "kills": 30}
    return raw


def _tl_raw():
    frames = []
    for m in range(0, 11):
        pf = {str(i): {"totalGold": 500 + m * 300 * (1.2 if i <= 5 else 1), "xp": 200 + m * 400, "level": 1 + m // 2,
                       "minionsKilled": m * 8, "jungleMinionsKilled": m} for i in range(1, 11)}
        ev = []
        if m == 3:
            ev.append({"type": "CHAMPION_KILL", "timestamp": 190000, "killerId": 1, "victimId": 6, "assistingParticipantIds": [2], "shutdownBounty": 0})
            ev.append({"type": "ELITE_MONSTER_KILL", "timestamp": 200000, "killerId": 2, "killerTeamId": 100,
                       "monsterType": "DRAGON", "monsterSubType": "FIRE_DRAGON"})
        if m == 7:
            ev.append({"type": "BUILDING_KILL", "timestamp": 430000, "killerId": 7, "teamId": 100, "buildingType": "TOWER_BUILDING", "laneType": "MID_LANE"})
            ev.append({"type": "WARD_PLACED", "timestamp": 431000, "creatorId": 1})
        frames.append({"participantFrames": pf, "events": ev})
    return {"metadata": {"participants": ["secret-puuid"]}, "info": {"frames": frames}}


def _seed_rich(c, with_timeline=True, version2=True):
    async def go():
        await c.core.db.connect()
        repo = c.core.modules["lol"].repo
        full = lol_detail.compact_full(_rich_raw())
        if not version2:
            full.pop("v")
            for p in full["info"]["participants"]:
                for k in ("physicalDamageDealtToChampions", "magicDamageDealtToChampions", "trueDamageDealtToChampions", "perks"):
                    p.pop(k, None)
        await repo.save_full(FULL_ID, full, NOW)
        if with_timeline:
            await repo.save_timeline(FULL_ID, lol_detail.compact_timeline(_tl_raw()), NOW)
        await c.core.db.close()
    asyncio.run(go())


# --- liens vers le site public ------------------------------------------------------------------------
class _KwChannel:
    def __init__(self):
        self.id = 1500000000000013865
        self.calls = []
        self.msgs = {}

    async def send(self, content=None, **kw):
        self.calls.append(kw)
        m = SimpleNamespace(id=len(self.calls), channel=self, embeds=[kw.get("embed")], view=kw.get("view"))

        async def edit(embed=None, **k):
            m.embeds, m.view = [embed], k.get("view")

        m.edit = edit
        self.msgs[m.id] = m
        return m

    async def fetch_message(self, mid):
        return self.msgs[mid]


import discord  # noqa: E402


def _urls(view):
    return [c.url for c in view.children] if view is not None else []


# ===== infobulles riches et probabilité de victoire =====
from discordiabot.modules.lol import tips as lol_tips, winprob as lol_winprob  # noqa: E402

ITEM_RAW = {"data": {"3031": {"name": "Lame d'infini", "plaintext": "Augmente les <b>dégâts</b>", "gold": {"base": 625, "total": 3450, "sell": 2415},
                              "description": "<mainText><stats><attention>80</attention> dégâts d'attaque<br><attention>25 %</attention> critique</stats><br><br><passive>Parfait :</passive> inflige +<scaleAD>40 %</scaleAD> <script>alert(1)</script><img src=x onerror=alert(1)></mainText>",
                              "from": ["1038", "1018", "9999"], "stats": {"FlatPhysicalDamageMod": 80, "FlatCritChanceMod": 0.25, "Inconnu": 4}},
                      "1038": {"name": "Épée longue", "gold": {"base": 1300, "total": 1300, "sell": 910}, "description": "", "stats": {}},
                      "1018": {"name": "Cape d'agilité", "gold": {"total": 800}, "stats": {}}, "abc": {"name": "x"}}}
RUNES_RAW = [{"id": 8100, "name": "Domination", "slots": [{"runes": [{"id": 8112, "name": "Électrocution", "shortDesc": "Court <b>texte</b>", "longDesc": "Long <i>texte</i>"}]}]}]
SPELL_RAW = {"data": {"Flash": {"key": "4", "name": "Saut éclair", "description": "Se téléporte", "cooldownBurn": "300"}}}


def _wp_data():
    team_of = {i: 100 if i <= 5 else 200 for i in range(1, 11)}
    frames = []
    for m in range(0, 12):
        frames.append([[500 + m * 300 * (1.0 + (0.4 if m >= 6 and i <= 5 else 0)), 200 + m * 400, 3, 5] for i in range(1, 11)])
    ev = [{"t": 190, "k": "kill", "a": 1, "v": 6}, {"t": 400, "k": "tower", "a": 1, "tm": 200, "l": "MID_LANE"}]
    ev += [{"t": 500 + i, "k": "kill", "a": 1, "v": 6 + i} for i in range(5)]  # ace bleu
    ev += [{"t": 520 + 10 * i, "k": "dragon", "a": 2, "tm": 100, "m": "FIRE_DRAGON"} for i in range(4)]  # âme
    ev += [{"t": 600, "k": "baron", "a": 3, "tm": 100}, {"t": 650, "k": "inhib", "a": 3, "tm": 200}]
    return frames, ev, team_of


# --- lots 2+3 : fil regroupé, récap avec toute l'équipe, chronologie automatique ----------------------------
def _gm(mid, uid, team, win, end_ts=100, **kw):
    s = {"win": win, "remake": False, "team_id": team, "end_ts": end_ts, "kills": 1, "deaths": 1, "assists": 1}
    return {"user_id": uid, "match_id": mid, "s": s, **kw}


def _friends_match(mid="EUW1_F1", team_b=100, extra=()):
    players = [participant(PUUID_A, 103, "Ahri", 100, True, 7, 2, 9),
               participant(PUUID_B, 64, "LeeSin", team_b, team_b == 100, 4, 3, 12)] + list(extra) + [
        participant(f"o{i}", i + 1, f"C{i}", 100 if i < 3 else 200, i < 3, 1, 1, 1) for i in range(7 - len(extra))]
    return logic.trim_match(match(mid, players=players))


async def _site_with(lol, hide=None, profiles=True, m=None):
    from discordiabot.modules.lol import public
    m = m or _friends_match()
    await lol.update_config(public_profiles=profiles)
    await lol.repo.save_match(m["metadata"]["matchId"], m, logic.match_end_ts(m["info"]), NOW)
    await lol.repo.mark_seen(111, [m["metadata"]["matchId"]], NOW, puuid=PUUID_A)  # 222 : aucune ligne « vue »
    if hide:
        await lol.toggle_private(hide)
    return await public.Site(lol).load()


async def _drain_timeline(lol):
    ld = lol_detail.timeline_loader(lol)
    while ld.tasks:
        await asyncio.gather(*list(ld.tasks))
    return ld


# --- réparation automatique des puuid invalides ---------------------------------------------------------
PUUID_NEW = "puuid-nnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnnn"
DECRYPT = {"status": {"message": f"Bad Request - Exception decrypting {PUUID_A}", "status_code": 400}}


async def _linked_with_data(lol, puuid=PUUID_A, uid="42"):
    """Un compte lié avec des lignes dans toutes les tables liées par puuid."""
    await lol.repo.upsert(uid, puuid=puuid, game_name="Exampleplayer", tag_line="EUW", platform="euw1", linked_at=NOW,
                          notify=1, initialized=1)
    db = lol.core.db
    await db.execute("INSERT INTO lol_matches_seen(match_id, user_id, seen_at, puuid) VALUES ('M1', ?, 1, ?)", (uid, puuid))
    await db.execute("INSERT INTO lol_rank_history(user_id, date, queue, tier, puuid) VALUES (?, '2025-01-01', 'solo', 'GOLD', ?)",
                     (uid, puuid))
    await db.execute("INSERT INTO lol_feats(user_id, match_id, feat, ts, puuid) VALUES (?, 'M1', 'penta', 1, ?)", (uid, puuid))
    await db.execute("INSERT INTO lol_slug_alias(slug, user_id, puuid) VALUES ('exampleplayer', ?, ?)", (uid, puuid))


async def _count(lol, puuid):
    n = 0
    for table, col in await lol.repo.puuid_columns():
        r = await lol.core.db.fetchone(f'SELECT COUNT(*) AS n FROM "{table}" WHERE {col} = ?', (puuid,))
        n += r["n"]
    return n


# --- suivi de tous les comptes liés (sans notify : enregistrement silencieux) ---------------------------
def _duo_match(mid, puuids, end_offset=60):
    players = [participant(p, 103 + i, "Ahri", 100, True, 5, 2, 7) for i, p in enumerate(puuids)] + [
        participant(f"o{i}", 1 + i, f"C{i}", 100 if i < 3 else 200, i < 3, 1, 1, 1) for i in range(8)]
    return match(mid, players=players, end_offset=end_offset)


# --- point 6 : noms d'objets, bannissements, rangs des adversaires ------------------------------------------
from discordiabot.modules.lol import ranks as lol_ranks  # noqa: E402


def _prep_tips(mod, items):
    td = lol_tips.TipData(mod.dd)
    td.loaded, td.items, td.fetched_at = True, items, __import__("time").time()
    mod.dd._tipdata = td
    return td


def _bans_raw(with_bans=True):
    raw = _rich_raw()
    for p in raw["info"]["participants"]:
        p["item1"], p["item2"] = 3031, 999999
    raw["info"]["participants"][0]["item3"] = 7777  # nom piégé
    if with_bans:
        raw["info"]["teams"][0]["bans"] = [{"championId": 55, "pickTurn": 3}, {"championId": 22, "pickTurn": 1},
                                           {"championId": -1, "pickTurn": 5}]
        raw["info"]["teams"][1]["bans"] = [{"championId": 99, "pickTurn": 2}]
    return raw


def _seed_full(c, raw, version=None):
    async def go():
        await c.core.db.connect()
        full = lol_detail.compact_full(raw)
        if version is not None:
            full["v"] = version
        await c.core.modules["lol"].repo.save_full(FULL_ID, full, NOW)
        await c.core.db.close()
    asyncio.run(go())


def _league(tier="BRONZE", rank="II", lp=33):
    return [{"queueType": "RANKED_SOLO_5x5", "tier": tier, "rank": rank, "leaguePoints": lp, "wins": 10, "losses": 9}]


# --- défis hebdomadaires ------------------------------------------------------------------------------------
from datetime import datetime as _dt  # noqa: E402
from zoneinfo import ZoneInfo as _ZI  # noqa: E402

from discordiabot.modules.lol import challenges as chl  # noqa: E402

_PARIS = _ZI("Europe/Paris")


def _ts(y, mo, d, h=0, mi=0, s=0):
    return _dt(y, mo, d, h, mi, s, tzinfo=_PARIS).timestamp()


def _cg(win=True, k=5, d=2, a=5, cs=7.0, vision=20, pos="Milieu", dur=1800, champ=1, friends=0, end=1000, day=None,
       damage=20000, remake=False):
    kda = None if d == 0 else round((k + a) / d, 2)
    return {"win": win, "kills": k, "deaths": d, "assists": a, "kda": kda, "cs_per_min": cs, "vision": vision,
            "position": pos, "duration": dur, "champion_id": champ, "champion": f"C{champ}", "friends": friends,
            "end_ts": end, "day": day or "2025-12-01", "damage": damage, "remake": remake}


def _ev(key, games):
    return chl.evaluate(chl.BY_KEY[key], games)


# --- module : paiement unique, économie inactive, masqués, annonces -----------------------------------------------
WEEK_NOW = NOW + 2 * 86400  # mercredi 3 décembre 2025 (semaine 2025-W49 : 1er → 7 décembre)


async def _chal_week(lol, keys=("e_games_3", "e_wins_2", "e_firstwin_1"), now=WEEK_NOW):
    cfg = await lol.get_config()
    rw = lol.challenge_rewards(cfg)
    wb = chl.week_bounds(now)
    defs = [{"slot": i, "key": k, "tier": chl.BY_KEY[k]["tier"], "goal": chl.BY_KEY[k]["goal"],
             "title": chl.BY_KEY[k]["title"], "desc": chl.BY_KEY[k]["desc"], "reward": rw[chl.BY_KEY[k]["tier"]]}
            for i, k in enumerate(keys)]
    await lol.core.db.execute(
        "INSERT OR REPLACE INTO lol_challenges_weeks(week, start_ts, end_ts, challenges, bonus, redraw, drawn_at, "
        "announced_at, recap_at) VALUES (?,?,?,?,?,0,?,?,NULL)",
        (wb["key"], wb["start"], wb["end"], json.dumps(defs), rw["bonus"], now, now))
    return await lol.challenge_week(wb["key"])


async def _chal_games(lol, n=3, win=True, uid=111, puuid=PUUID_A, prefix="EUW1_c", start=1):
    for i in range(n):
        mid = f"{prefix}{start + i}"
        m = logic.trim_match(match(mid, end_offset=-(i + 1) * 3600 + 0, players=[
            participant(puuid, 103, "Ahri", 100, win, 7, 2, 9)] + [
            participant(f"o{mid}{j}", 1 + j, f"Champ{j}", 100 if j < 4 else 200, j < 4, 3, 4, 5) for j in range(9)]))
        await lol.repo.save_match(mid, m, logic.match_end_ts(m["info"]), NOW)
        await lol.repo.mark_seen(uid, [mid], NOW, puuid=puuid)


async def _chal_setup(lol, economy=True, enabled=True):
    eco = None
    if economy:
        eco = FakeEconomy(lol.core.db)
        lol.core.modules["economy"] = eco
    await _linked(lol)
    await lol.update_config(challenges_enabled=enabled)
    await _chal_week(lol)
    return eco


# --- commandes et pages -----------------------------------------------------------------------------------------
def _inter(uid=111):
    sent = {}

    class Resp:
        def is_done(self):
            return False

        async def send_message(self, content=None, **kw):
            sent.update(kw, content=content)

    return SimpleNamespace(response=Resp(), user=SimpleNamespace(id=uid, display_name="Red"),
                           guild=SimpleNamespace(name="Example Guild")), sent


def _cog(lol):
    from discordiabot.modules.lol.cog import LolCog
    cog = LolCog.__new__(LolCog)
    cog.module, cog.core = lol, lol.core
    return LolCog, cog


# --- page publique « En direct » ---------------------------------------------------------------------
def _live_game(gid=7001, members=(PUUID_A, PUUID_B), start=None, queue=420):
    """Partie spectator-v5 simulée : `members` en équipe bleue, 5 adversaires hors communauté."""
    parts = [{"puuid": p, "teamId": 100, "championId": 103 + i, "riotId": f"Ami{i}#EUW", "spell1Id": 4,
              "spell2Id": 14, "perks": {"perkIds": [8112, 8126, 8138, 8135, 8226, 8210, 5008, 5008, 5002],
                                        "perkStyle": 8100, "perkSubStyle": 8200}}
             for i, p in enumerate(members)]
    parts += [{"puuid": f"foe-{gid}-{i}", "teamId": 100 if i < 5 - len(members) else 200, "championId": 10 + i,
               "riotId": f"Foe{i}#EUW", "spell1Id": 4, "spell2Id": 12, "perks": {"perkIds": [8005], "perkStyle": 8000,
                                                                                 "perkSubStyle": 8300}}
              for i in range(10 - len(members))]
    return {"gameId": gid, "platformId": "EUW1", "gameMode": "CLASSIC", "gameQueueConfigId": queue,
            "gameStartTime": start if start is not None else 1764599000000, "gameLength": 420,
            "observers": {"encryptionKey": "SECRET-KEY"}, "participants": parts,
            "bannedChampions": [{"championId": 55, "teamId": 100, "pickTurn": 1},
                                {"championId": 77, "teamId": 200, "pickTurn": 2}, {"championId": -1, "teamId": 200}]}


async def _announce_views(lol, **cfg):
    sent = []

    async def send(content=None, **kw):
        sent.append(kw)
        return SimpleNamespace(id=len(sent), channel=lol.channel_out)
    lol.channel_out.send = send
    await lol.update_config(live_enabled=True, public_url="https://lol.example.org", **cfg)
    row = await lol.repo.get(111)
    assert await lol.announce_live(row, _live_game(7004, (PUUID_A,)), await lol.get_config(), NOW)
    view = sent[0].get("view")
    return [(c.label, c.url) for c in (view.children if view else [])]


def _live_client_seed(c, *, with_rank_cache=True):
    _seed(c)
    return c


def _put_live(c, game, platform="euw1", members=(PUUID_A, PUUID_B)):
    from discordiabot.modules.lol import live
    mod = c.core.modules["lol"]

    async def go():
        now = logic.now_ts()
        snap = live.snapshot(game, platform, list(members), now)
        await mod.live_cache.load(mod.repo, now)
        await mod.live_cache.seen(mod.repo, snap, now)
        await mod.repo.save_rank("foe-7001-0", "EMERALD", "IV", 30, 55, 45, now)
        await mod.repo.save_rank("foe-7001-5", "GOLD", "II", 10, 20, 30, now)
        return snap
    return c.portal.call(go)


def _pm(pts, wr=None, games=0):
    return {"pts": pts, "wr": wr, "games": games}


# --- statistiques avancées et pages par champion -------------------------------------------------------
from discordiabot.modules.lol import analytics as an, statcharts  # noqa: E402

ROLES5 = ["TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"]
KEEPERS = [(103, "Ahri", "MIDDLE"), (64, "LeeSin", "JUNGLE"), (22, "Ashe", "BOTTOM"), (86, "Garen", "TOP"),
           (412, "Thresh", "UTILITY")]


def _sim_match(i, puuids, champ=None, win=True, role=None, items=None, hour_shift=0, queue=420, duration=1800,
               opp="Zed", opp_id=238, full=False, fb=False, dragon=True, perks=True):
    """Partie simulée : les puuids donnés sont dans l'équipe 100 (même champion/poste, ou selon ``champ``)."""
    cid, cname, crole = champ or KEEPERS[i % 5]
    role = role or crole
    items = items or [3089, 3020, 3157, 3135, 0, 0]
    players = []
    for n, pz in enumerate(puuids):
        r = role if n == 0 else ROLES5[(ROLES5.index(role) + n) % 5]
        kw = {f"item{j}": it for j, it in enumerate(items) if it}
        kw.update(item6=3340, summoner1Id=4, summoner2Id=14, teamPosition=r, firstBloodKill=(fb and n == 0))
        if full:
            kw["perks"] = {"styles": [{"description": "primaryStyle", "style": 8100,
                                       "selections": [{"perk": 8112}, {"perk": 8139}, {"perk": 8138}, {"perk": 8135}]},
                                      {"description": "subStyle", "style": 8200,
                                       "selections": [{"perk": 8226}, {"perk": 8210}]}],
                           "statPerks": {"offense": 5008, "flex": 5008, "defense": 5002}}
        players.append(participant(pz, cid, cname, 100, win, 8, 3, 6, **kw))
    k = len(players)
    for n in range(10 - k):
        team = 100 if n < 5 - k else 200
        pos = ROLES5[(n + k) % 5] if team == 100 else ROLES5[n % 5]
        champ_o = (opp_id, opp) if team == 200 and pos == role else (900 + n, f"Opp{n}")
        players.append(participant(f"o{i}-{n}", champ_o[0], champ_o[1], team, not win, 4, 5, 6, teamPosition=pos))
    if not fb:
        players[-1]["firstBloodKill"] = True  # le premier sang revient toujours à quelqu'un : ici à l'équipe 200
    m = match(f"EUW1_{i + 100}", queue=queue, end_offset=hour_shift, duration=duration, players=players)
    if full:
        m["info"]["teams"] = [{"teamId": 100, "win": win, "objectives": {"dragon": {"first": dragon, "kills": 2},
                                                                            "tower": {"first": win, "kills": 5}}},
                              {"teamId": 200, "win": not win, "objectives": {"dragon": {"first": not dragon, "kills": 1},
                                                                                "tower": {"first": not win, "kills": 2}}}]
    return m


def _store(m, full=False):
    return lol_detail.compact_full(m) if full else logic.trim_match(m)


def _games_from(matches, who):
    """Jeux {user_id, match_id, puuid, s} + données par partie, comme ``Site``."""
    games, data = [], {}
    for m in matches:
        mid = m["metadata"]["matchId"]
        data[mid] = m
        for uid, pz in who:
            s = logic.summarize(m, pz)
            if s:
                games.append({"user_id": uid, "match_id": mid, "puuid": pz, "s": s})
    return games, data


def _seed_stats_site(c, n=40):
    """Deux membres visibles (A, B), un membre masqué (C, Mordekaiser) ; quelques parties avec détail complet."""
    async def go():
        await c.core.db.connect()
        repo = c.core.modules["lol"].repo
        await repo.upsert(111, puuid=PUUID_A, game_name="Exampleplayer", tag_line="EUW", platform="euw1",
                          linked_at=NOW, display_name="Red", solo_tier="DIAMOND", solo_division="II", solo_lp=40)
        await repo.upsert(222, puuid=PUUID_B, game_name="Keen", tag_line="EUW", platform="euw1", linked_at=NOW + 1,
                          display_name="Keen")
        await repo.upsert(333, puuid=PUUID_C, game_name="Caché", tag_line="EUW", platform="euw1", linked_at=NOW + 2,
                          display_name="Caché")
        await repo.set_hidden(333, True)
        for i in range(n):
            full = i % 3 == 0
            kind = i % 4
            if kind == 0:   # A et B ensemble
                who, champ = [(111, PUUID_A), (222, PUUID_B)], (103, "Ahri", "MIDDLE")
            elif kind == 1:
                who, champ = [(111, PUUID_A)], KEEPERS[i % 5]
            elif kind == 2:
                who, champ = [(222, PUUID_B)], KEEPERS[(i + 1) % 5]
            else:           # membre masqué
                who, champ = [(333, PUUID_C)], (82, "Mordekaiser", "TOP")
            m = _sim_match(i, [pz for _u, pz in who], champ, win=i % 3 != 1, hour_shift=i * 7000 + 600,
                           queue=420 if i % 5 else 450, full=full, fb=i % 2 == 0,
                           opp="Zed" if i % 2 else "Syndra", opp_id=238 if i % 2 else 134)
            mid = m["metadata"]["matchId"]
            await repo.save_match(mid, _store(m), logic.match_end_ts(m["info"]), NOW)
            if full:
                await repo.save_full(mid, _store(m, True), NOW)
            for uid, pz in who:
                await repo.mark_seen(uid, [mid], NOW, puuid=pz)
        await c.core.db.close()
    asyncio.run(go())



# --- vainqueur sur la page « En direct », animations, infobulles de champions et d'objectifs ---------------
from types import SimpleNamespace  # noqa: E402
from discordiabot.modules.lol import live as lol_live, matchview as lol_mv  # noqa: E402

_TPL_DIR = lol_public.Path(lol_public.__file__).parent / "templates" / "lol"


def _res_site(win_blue, remake=False, with_teams=True):
    parts = [{"puuid": "pz-a", "teamId": 100, "win": win_blue, "kills": 7, "goldEarned": 12000, "gameEndedInEarlySurrender": remake},
             {"puuid": "pz-b", "teamId": 100, "win": win_blue, "kills": 3, "goldEarned": 9000},
             {"puuid": "pz-h", "teamId": 100, "win": win_blue, "kills": 1, "goldEarned": 5000},
             {"puuid": "pz-x", "teamId": 200, "win": not win_blue, "kills": 4, "goldEarned": 10000}]
    info = {"gameDuration": 1750, "gameEndTimestamp": 1, "participants": parts}
    if with_teams:
        info["teams"] = [{"teamId": 100, "win": win_blue}, {"teamId": 200, "win": not win_blue}]
    return SimpleNamespace(_data={"EUW1_1": {"info": info}} if win_blue is not None else {}, by_uid={"u1": 1, "u2": 2, "u3": 3},
                           player=lambda uid: {"name": {"u1": "Skull48", "u2": "Keen", "u3": "Caché"}[uid]})


CHAMP_RAW = {"data": {"Ahri": {"key": "103", "id": "Ahri", "name": "Ahri", "title": "la Renarde à neuf queues",
                               "tags": ["Mage", "Assassin"], "blurb": "Ahri <b>est</b> une vastaya " + "très ancienne " * 30},
                      "Evil": {"key": "999", "id": "Evil", "name": "<script>alert(1)</script>", "title": "x\"y", "tags": ["Support"], "blurb": ""}}}


# --- actus : rotation gratuite, patch, Clash -----------------------------------------------------------
from datetime import datetime as _dt  # noqa: E402
from zoneinfo import ZoneInfo as _ZI  # noqa: E402

from discordiabot.modules.lol import news  # noqa: E402


def _paris(y, mo, d, h=10, mi=0):
    return _dt(y, mo, d, h, mi, tzinfo=_ZI("Europe/Paris")).timestamp()


TUE = _paris(2026, 12, 1, 10, 5)  # mardi 1er déc. 2026, semaine ISO 49
CHAMP_OLD = {"data": {"Ahri": {"key": "103", "name": "Ahri", "stats": {"hp": 590, "armor": 21, "attackdamage": 53},
                               "spells": [{"name": "Orbe", "cooldownBurn": "7", "costBurn": "55", "rangeBurn": "970",
                                           "effectBurn": [None, "40/65"]}] * 4},
                     "LeeSin": {"key": "64", "name": "Lee Sin", "stats": {"hp": 645}, "spells": [
                         {"name": "Onde", "cooldownBurn": "10", "costBurn": "50", "rangeBurn": "1200", "effectBurn": []}] * 4}}}


def _champ_new(extra=False, armor=22):
    new = json.loads(json.dumps(CHAMP_OLD))
    new["data"]["Ahri"]["stats"]["armor"] = armor
    new["data"]["Ahri"]["spells"][0]["cooldownBurn"] = "6"
    if extra:
        new["data"]["Zed"] = {"key": "238", "name": "Zed", "stats": {"hp": 654}, "spells": []}
    return new


ITEMS_OLD = {"data": {"3089": {"name": "Coiffe de Rabadon", "gold": {"total": 3600, "purchasable": True},
                               "maps": {"11": True}, "stats": {"FlatMagicDamageMod": 140}},
                      "9999": {"name": "Mode ARAM", "gold": {"total": 100, "purchasable": True}, "maps": {"11": False},
                               "stats": {}}}}


def _items_new(cost=3500):
    new = json.loads(json.dumps(ITEMS_OLD))
    new["data"]["3089"]["gold"]["total"] = cost
    new["data"]["3089"]["stats"]["FlatMagicDamageMod"] = 130
    new["data"]["4000"] = {"name": "Nouvel objet", "gold": {"total": 2000, "purchasable": True}, "maps": {"11": True},
                           "stats": {}}
    return new


class FakeNet:
    """Réseau d'actus simulé : versions Data Dragon, instantanés, HEAD des notes."""

    def __init__(self, versions=("16.23.1", "16.22.1"), notes=404):
        self.versions, self.notes, self.calls, self.heads = list(versions), notes, [], []

    async def json(self, url):
        self.calls.append(url)
        if url.endswith("versions.json"):
            return self.versions
        if "/16.99" in url:
            raise RuntimeError("HTTP 404")
        if "championFull" in url:
            return _champ_new(False, 23) if "/16.24" in url else (
                _champ_new() if "/16.23" in url else CHAMP_OLD)
        if "item.json" in url:
            return _items_new(3400) if "/16.24" in url else (
                _items_new() if "/16.23" in url else ITEMS_OLD)
        raise RuntimeError("HTTP 404")

    async def head(self, url):
        self.heads.append(url)
        return self.notes


def _net(lol, **kw):
    net = FakeNet(**kw)
    lol._news_json, lol._news_head = net.json, net.head
    return net


FREE = {"freeChampionIds": [103, 64, 7], "freeChampionIdsForNewPlayers": [103, 5], "maxNewPlayerLevel": 10}


def _clash_raw(start, reg):
    return [{"id": 1, "themeId": 7, "nameKey": "bandle_city", "nameKeySecondary": "day_1",
             "schedule": [{"id": 11, "registrationTime": int(reg * 1000), "startTime": int(start * 1000),
                           "cancelled": False}]},
            {"id": 2, "themeId": 7, "nameKey": "bandle_city", "nameKeySecondary": "day_2",
             "schedule": [{"id": 12, "registrationTime": int((reg + 86400) * 1000),
                           "startTime": int((start + 86400) * 1000), "cancelled": False},
                          {"id": 13, "registrationTime": 1, "startTime": 2, "cancelled": True}]}]


CLASH_START = _paris(2026, 12, 12, 19, 0)
CLASH_REG = CLASH_START - 3 * 3600


async def _clash_setup(lol):
    await _linked(lol)
    lol.fake.add("/lol/clash/v1/tournaments", _clash_raw(CLASH_START, CLASH_REG))
    lol.fake.add(f"/lol/clash/v1/players/by-puuid/{PUUID_A}", [{"teamId": "T1", "position": "MIDDLE", "role": "CAPTAIN"}])
    lol.fake.add("/lol/clash/v1/teams/T1", {"id": "T1", "name": "Les Vengeurs", "abbreviation": "VNG", "tier": 2})
    _net(lol)
    await lol.update_config(patch_enabled=False)


def _clash_msgs(lol):
    return [e for e in lol.channel_out.sent if "Clash" in (e.title or "")]


def _slash_inter(uid=111):
    sent = {}

    class Resp:
        def __init__(self):
            self.done = False

        def is_done(self):
            return self.done

        async def defer(self, **kw):
            self.done = True

        async def send_message(self, content=None, **kw):
            sent.update(kw, content=content)

    class Follow:
        async def send(self, content=None, **kw):
            sent.update(kw, content=content)

    return SimpleNamespace(response=Resp(), followup=Follow(), user=SimpleNamespace(id=uid, display_name="Red"),
                           guild=SimpleNamespace(name="Example Guild")), sent


async def _aret(x):
    return x


# --- phase de lane (lane.py) -----------------------------------------------------------------------------
def _lane_players(me_role="MIDDLE", opp_role="MIDDLE"):
    ps = [participant(PUUID_A, 103, "Ahri", 100, True, 7, 2, 9, teamPosition=me_role, participantId=1)]
    ps += [participant(f"o{i}", 10 + i, f"C{i}", 100 if i < 5 else 200, i < 5, 1, 1, 1,
                       teamPosition=("TOP" if i % 5 == 0 else "JUNGLE" if i % 5 == 1 else "BOTTOM" if i % 5 == 2 else "UTILITY"),
                       participantId=i + 1) for i in range(1, 10)]
    ps[5]["teamPosition"] = opp_role  # participantId 6 : adversaire (équipe 200)
    ps[5]["championName"] = "Zed"
    return ps


def _lane_tl(minutes=16):
    frames = []
    for m in range(minutes):
        row = [[m * 300, m * 400, m, m * 8] for _ in range(10)]
        row[0] = [m * 350, m * 450, m, m * 9]  # moi (pid 1)
        row[5] = [m * 300, m * 400, m, m * 7]  # adversaire (pid 6)
        frames.append(row)
    ev = [{"t": 120, "k": "kill", "a": 1, "v": 6, "s": [], "g": 0},
          {"t": 300, "k": "kill", "a": 6, "v": 1, "s": [], "g": 0},
          {"t": 700, "k": "kill", "a": 7, "v": 1, "s": [], "g": 0},
          {"t": 800, "k": "tower", "a": 1, "tm": 200, "l": "MID_LANE"}]
    return {"v": 1, "f": frames, "e": ev}


# --- profil à 8 axes (profile.py) ------------------------------------------------------------------------------
def _prof_matches(n=8, strong=True, champs=("Ahri", "Ahri", "Zed", "Lux")):
    out = []
    for i in range(n):
        ps = _lane_players()
        me = ps[0]
        me["championName"] = champs[i % len(champs)]
        if strong:
            me.update(kills=10, deaths=1 + i % 2, assists=12, totalDamageDealtToChampions=40000, visionScore=50,
                      totalMinionsKilled=220, firstBloodKill=bool(i % 2), win=bool(i % 3))
        out.append(match(mid=f"EUW1_p{i}", end_offset=600 + 100 * i, players=ps))
    return out


def _prof_games(n=8, with_tl=True, **kw):
    from discordiabot.modules.lol import lane, profile
    ms = _prof_matches(n, **kw)
    rows = [lane.lane_row(m, _lane_tl() if with_tl and i % 2 == 0 else None, PUUID_A) for i, m in enumerate(ms)]
    return profile.extract_games(ms, PUUID_A, rows, 10), rows


# --- lot C : onglet « Analyse » de la fiche publique ---------------------------------------------------
def _analysis_seed(c, n=6):
    _seed(c)

    async def go():
        await c.core.db.connect()
        repo = c.core.modules["lol"].repo
        for i, m in enumerate(_prof_matches(n)):
            mid = f"EUW1_p{i}"
            await repo.save_match(mid, m, logic.match_end_ts(m["info"]), NOW)
            await repo.mark_seen(111, [mid], NOW, PUUID_A)
        await repo.save_timeline("EUW1_p0", _lane_tl(), NOW)
        await c.core.db.close()
    asyncio.run(go())


# --- lot G : analyse approfondie (positions, point de bascule, pics de puissance, cartes de chaleur) --------------
def _pos_raw():
    raw = _tl_raw()
    ev = raw["info"]["frames"][3]["events"]
    ev[0]["position"] = {"x": 4312, "y": 9876}
    raw["info"]["frames"][5]["events"].append({"type": "CHAMPION_KILL", "timestamp": 301000, "killerId": 6, "victimId": 1,
                                               "position": {"x": 7400, "y": 7400}})
    raw["info"]["frames"][5]["events"].append({"type": "CHAMPION_KILL", "timestamp": 302000, "killerId": 6, "victimId": 2,
                                               "position": {"x": 99999, "y": 5}})  # hors carte : ignoré
    raw["info"]["frames"][7]["events"][1].update({"wardType": "CONTROL_WARD", "position": {"x": 5000, "y": 5100}})
    return raw


def _heat_seed(c, with_dp=True, with_wp=False):
    _analysis_seed(c, n=6)

    async def go():
        await c.core.db.connect()
        repo = c.core.modules["lol"].repo
        for i in range(3):
            tl = _lane_tl()
            if with_dp:
                tl["dp"] = [[300 + k, 12 + k, 100 - k, 1, 6] for k in range(3)] + [[700, 70, 30, 1, 7], [800, 60, 60, 6, 1]]
            if with_wp:
                tl["wp"] = [[100 + k, 50 + k, 60, 1, 3] for k in range(12)]
            await repo.save_timeline(f"EUW1_p{i}", tl, NOW)
        await c.core.db.close()
    asyncio.run(go())


# --- lot D : objectifs réels, builds par champion, maîtrise ---------------------------------------------------
def _obj_players(with_obj=True):
    ps = _lane_players()
    if with_obj:
        for i, p in enumerate(ps):
            p.update(damageDealtToObjectives=9000 if i == 0 else 4000, turretTakedowns=3 if i == 0 else 1,
                     dragonKills=1 if i == 0 else 0, baronKills=0)
    return ps


def _obj_match(i, with_obj=True, teams=True):
    m = match(mid=f"EUW1_p{i}", end_offset=600 + 100 * i, players=_obj_players(with_obj))
    if teams:
        m["info"]["teams"] = [{"teamId": 100, "win": True, "objectives": {"tower": {"kills": 6}, "dragon": {"kills": 3}}},
                              {"teamId": 200, "win": False, "objectives": {"tower": {"kills": 2}, "dragon": {"kills": 1}}}]
    return m


def _build_tl_raw():
    ev = []
    for i, s in enumerate([1, 2, 1, 3, 1, 4, 1, 3, 1, 3, 4, 3, 3, 2, 2, 4, 2, 2]):
        ev.append({"type": "SKILL_LEVEL_UP", "timestamp": 60000 + i * 1000, "participantId": 1, "skillSlot": s,
                   "levelUpType": "NORMAL"})
    ev.append({"type": "SKILL_LEVEL_UP", "timestamp": 70000, "participantId": 1, "skillSlot": 2, "levelUpType": "EVOLVE"})
    ev += [{"type": "ITEM_PURCHASED", "timestamp": 1000, "participantId": 1, "itemId": 1056},
           {"type": "ITEM_PURCHASED", "timestamp": 2000, "participantId": 1, "itemId": 2003},
           {"type": "ITEM_PURCHASED", "timestamp": 300000, "participantId": 1, "itemId": 3020},
           {"type": "ITEM_PURCHASED", "timestamp": 400000, "participantId": 1, "itemId": 3157},
           {"type": "ITEM_UNDO", "timestamp": 401000, "participantId": 1, "beforeId": 3157, "afterId": 0},
           {"type": "ITEM_PURCHASED", "timestamp": 500000, "participantId": 1, "itemId": 3089},
           {"type": "ITEM_PURCHASED", "timestamp": 600000, "participantId": 1, "itemId": 3157},
           {"type": "ITEM_PURCHASED", "timestamp": 3000, "participantId": 2, "itemId": 1055}]
    raw = _tl_raw()
    raw["info"]["frames"][1]["events"] += ev
    return raw


def _bgame(win, skills="QWQEQR", items=(3020, 3089, 3157), tl=True, champ="Ahri"):
    return {"mid": "m", "champion": champ, "win": win, "tl": tl, "skills": skills, "items": list(items)}


# --- lot F : prédictions mesurées, observations par règles, duels et synergies ------------------------------------
def _pred_row(blue, red, correct, formula="pre-v1", resolved=True):
    return {"blue_pct": blue, "red_pct": red, "correct": correct, "formula": formula, "resolved_at": 1.0 if resolved else None}


def _irow(i, win, end_ts, duration=1500, hour=21, weekday=2, key="103", champion="Ahri", vision_min=1.0, uid="111", team=100, mid=None):
    return {"mid": mid or f"M{i}", "uid": uid, "acct": "p", "win": win, "end_ts": end_ts, "duration": duration, "hour": hour,
            "weekday": weekday, "key": key, "champion": champion, "vision_min": vision_min, "team": team, "role": "MIDDLE",
            "opp": None, "allies": ()}


def _evening_rows(sessions=6, win_first=5, win_late=1):
    rows = []
    base = 1_764_000_000
    for s in range(sessions):
        t = base + s * 86400
        for g in range(3):
            win = (s < win_first) if g == 0 else ((s < win_late) if g == 2 else s % 2 == 0)
            t += 1500 + 300
            rows.append(_irow(len(rows), win, t, weekday=s % 7))
    return rows


# --- rattrapage en arrière-plan et rafraîchissement automatique de la page de partie -----------------------
from discordiabot.modules.lol import backfill as lol_bf  # noqa: E402


def _bf_rows():
    return [
        {"match_id": "EUW1_100", "platform": "euw1", "game_end": 100, "has_full": True, "has_tl": False},
        {"match_id": "EUW1_300", "platform": "euw1", "game_end": 300, "has_full": False, "has_tl": False},
        {"match_id": "EUW1_200", "platform": "euw1", "game_end": 200, "has_full": False, "has_tl": False},
        {"match_id": "EUW1_400", "platform": "euw1", "game_end": 400, "has_full": True, "has_tl": False},
        {"match_id": "EUW1_500", "platform": "euw1", "game_end": 500, "has_full": True, "has_tl": True},
        {"match_id": "mauvais id", "platform": "euw1", "game_end": 900, "has_full": False, "has_tl": False},
    ]


async def _bf_seed(lol):
    """A visible (111), B masqué (222) ; parties : visible récente, visible ancienne, masquée, et celle d'un membre masqué."""
    repo = lol.repo
    await repo.upsert(111, puuid=PUUID_A, game_name="Exampleplayer", tag_line="EUW", platform="euw1", linked_at=NOW)
    await repo.upsert(222, puuid=PUUID_B, game_name="Keen", tag_line="EUW", platform="euw1", linked_at=NOW)
    await repo.set_hidden(222, True)
    for mid, puuid, uid, off in (("EUW1_7000000010", PUUID_A, 111, 7200), ("EUW1_7000000011", PUUID_A, 111, 3600),
                                 ("EUW1_7000000012", PUUID_B, 222, 600)):
        m = logic.trim_match(match(mid, end_offset=off, players=[participant(puuid, 103, "Ahri", 100, True, 7, 2, 9)] + [
            participant(f"o{mid}{i}", 1 + i, f"Champ{i}", 100 if i < 4 else 200, i < 4, 3, 4, 5) for i in range(9)]))
        await repo.save_match(mid, m, logic.match_end_ts(m["info"]), NOW)
        await repo.mark_seen(uid, [mid], NOW, puuid=puuid)
    for mid in ("EUW1_7000000010", "EUW1_7000000011", "EUW1_7000000012"):
        lol.fake.add("matches/" + mid, _full_raw(mid))
        lol.fake.add(f"matches/{mid}/timeline", _tl_raw())


def _seed_member_b(c, n=8):
    async def go():
        await c.core.db.connect()
        repo = c.core.modules["lol"].repo
        for i, m in enumerate(_prof_matches(n, strong=False)):
            m = copy.deepcopy(m)
            mid = f"EUW1_q{i}"
            m["metadata"]["matchId"] = mid
            m["info"]["participants"][0]["puuid"] = PUUID_B
            await repo.save_match(mid, m, logic.match_end_ts(m["info"]), NOW)
            await repo.mark_seen(222, [mid], NOW, PUUID_B)
        await c.core.db.close()
    asyncio.run(go())


# --- LOT H : coach IA (Ollama) -- aucune connexion réelle : faux serveur aiohttp local ou monkeypatch ---------------------
def _fake_ollama(handlers):
    """Faux serveur Ollama (127.0.0.1, port libre) ; ``handlers`` : chemin -> coroutine(request) -> Response."""
    from aiohttp import web

    class Fake:
        def __init__(self):
            self.calls = []

        async def __aenter__(self):
            app = web.Application()

            def wrap(h):
                async def inner(req):
                    body = await req.json() if req.can_read_body else None
                    self.calls.append((req.path, body))
                    return await h(req, body)
                return inner
            for path, h in handlers.items():
                app.router.add_route("*", path, wrap(h))
            self.runner = web.AppRunner(app)
            await self.runner.setup()
            site = web.TCPSite(self.runner, "127.0.0.1", 0)
            await site.start()
            self.port = site._server.sockets[0].getsockname()[1]
            self.url = f"http://127.0.0.1:{self.port}"
            return self

        async def __aexit__(self, *a):
            await self.runner.cleanup()
    return Fake()


def _coach_cfg(url="http://127.0.0.1:1", **kw):
    return dict(ai_enabled=True, ollama_url=url, ollama_model="gros", ollama_fallback_model="petit", **kw)


def _fake_chat(monkeypatch, calls, text=None, delay=0.0):
    """Remplace ollama.chat : enregistre les invites et répond avec des nombres tirés des faits (ou ``text``)."""
    from discordiabot.modules.lol import ollama

    async def fake(cfg, system, user):
        calls.append((system, user))
        if delay:
            await asyncio.sleep(delay)
        facts = json.loads(user.split("\n", 1)[1].split("\n\nCorrection")[0])
        body = text if text is not None else (
            f"Situation : {facts['parties']} parties et {facts['victoires']} victoires.\nForces : régularité.\n"
            "À travailler : vision, action : poser une balise.\nDéfi : une balise avant 3 minutes.")
        return ollama.Result("ok", body, "gros", 1234)
    monkeypatch.setattr(ollama, "chat", fake)


def _wait_coach(c, mod, base="/public/lol/joueur/exampleplayer-euw/analyse"):
    from discordiabot.modules.lol import coach

    async def drain():
        tasks = list(coach.of(mod).tasks)
        if tasks:
            await asyncio.gather(*tasks)
    c.portal.call(drain)
    return c.get(base).text


def coach_keys(c, mod):
    async def go():
        rows = await mod.core.db.fetchall("SELECT key FROM lol_ai_coach ORDER BY created_at")
        return [r["key"] for r in rows]
    return c.portal.call(go)


# --- statistiques fines (challenges) -------------------------------------------------------------------------------
from discordiabot.modules.lol import fine as lol_fine, insights as lol_insights  # noqa: E402


def _ch(**kw):
    """Objet ``challenges`` réaliste : toutes les clés de la liste blanche (à 0) plus du bruit, puis les valeurs données."""
    base = {k: 0 for k in lol_fine.CH_KEYS}
    base.update({"someUnusedChallenge": 7, "legendaryCount": 2, "abilityUses": 0})
    base.update(kw)
    return base


def _fine_raw(mid=FULL_ID):
    raw = _rich_raw(mid)
    for i, p in enumerate(raw["info"]["participants"]):
        p["challenges"] = _ch(soloKills=3 if i == 0 else 0, skillshotsDodged=25 - i, controlWardsPlaced=4,
                              wardTakedowns=9 if i == 0 else 1, turretPlatesTaken=5 if i == 0 else 1,
                              epicMonsterSteals=1 if i == 0 else 0, survivedSingleDigitHpCount=1 if i == 0 else 0,
                              damagePerMinute=812.4567, killParticipation=0.654321, maxCsAdvantageOnLaneOpponent=31.77,
                              visionScoreAdvantageLaneOpponent=0.412345, teamDamagePercentage=0.31)
        p["totalTimeSpentDead"], p["longestTimeSpentLiving"] = 180 + 10 * i, 900
        p["allInPings"], p["onMyWayPings"] = 2, 3
    return raw


def _fp(pid, team, role, name, stats, hidden=False):
    return {"pid": pid, "team": team, "role_key": role, "name": name, "champ": f"C{pid}", "cls": "blue" if team == 100 else "red",
            "hidden": hidden, "member": pid == 1, "stats": stats}


def _fine_games(n=8, mine=10.0, opp=5.0, win_every=2):
    return [{"win": i % win_every == 0, "fine": {"skillshotsDodged": mine, "soloKills": 3.0 if i % win_every == 0 else 0.0},
             "fine_ref": {"skillshotsDodged": opp, "soloKills": 1.0}, "minutes": 30.0, "mid": f"EUW1_{i + 100}",
             "champion": "Ahri", "matched": True} for i in range(n)]


def _fine_page_seed(c, hidden_other=False, with_ch=True):
    _public_seed(c)

    async def go():
        await c.core.db.connect()
        repo = c.core.modules["lol"].repo
        raw = _fine_raw()
        full = lol_detail.compact_full(raw)
        if not with_ch:
            for p in full["info"]["participants"]:
                p.pop("ch", None)
            full["v"] = 3
        await repo.save_full(FULL_ID, full, NOW)
        if hidden_other:
            await repo.upsert(444, puuid="other-4", game_name="Caché", tag_line="EUW", platform="euw1", linked_at=NOW + 5)
            await repo.set_hidden(444, True)
        await c.core.db.close()
    asyncio.run(go())


def _fine_member_seed(c, n=8):
    _seed(c)

    async def go():
        await c.core.db.connect()
        repo = c.core.modules["lol"].repo
        for i, m in enumerate(_prof_matches(n)):
            mid = f"EUW1_80000{i:04d}"
            m = copy.deepcopy(m)
            m["metadata"]["matchId"] = mid
            for j, p in enumerate(m["info"]["participants"]):
                p["ch"] = _ch(soloKills=2 + i if j == 0 else 0, skillshotsDodged=20 if j == 0 else 8,
                              controlWardsPlaced=4 if j == 0 else 2, wardTakedowns=3) | {"pings": 4}
                p["ch"] = {k: v for k, v in p["ch"].items() if k in lol_fine.CH_KEYS or k == "pings"}
                p["totalTimeSpentDead"] = 100
            m["full"], m["v"] = True, lol_detail.FULL_VERSION
            await repo.save_match(mid, logic.trim_match(m), logic.match_end_ts(m["info"]), NOW)
            await repo.save_full(mid, m, NOW)
            await repo.mark_seen(111, [mid], NOW, PUUID_A)
        await c.core.db.close()
    asyncio.run(go())


# --- fiches champions Riot (championFull) : couche de données et page /champion/<id> --------------------------
from discordiabot.modules.lol import champdata  # noqa: E402


def _full_fixture():
    spell = lambda i, slot, **k: {  # noqa: E731
        "id": f"Ahri{slot}", "name": f"Sort {slot}", "description": "Inflige des <b>dégâts</b>.<br>Deuxième ligne.",
        "tooltip": 'Inflige <magicDamage>{{ e1 }} dégâts</magicDamage> et {{ totaldamage }} bonus.<br><br>Recharge : {{ cooldown }} s{{ spellmodifierdescriptionappend }}',
        "maxrank": 5, "cooldownBurn": "7/6/5", "costBurn": "55", "rangeBurn": "900", "effectBurn": [None, "40/80", "0"],
        "resource": "55 Mana", "image": {"full": f"Ahri{slot}.png"}, **k}
    return {"type": "champion", "version": "16.24.1", "data": {
        "Ahri": {"id": "Ahri", "key": "103", "name": "Ahri", "title": "Renarde à neuf queues", "blurb": "Courte <i>histoire</i>.",
                 "lore": "Ahri est une Vastaya.<br><br>Elle chasse. <script>alert(1)</script>",
                 "tags": ["Mage", "Assassin"], "partype": "Mana", "info": {"attack": 3, "defense": 4, "magic": 8, "difficulty": 5},
                 "stats": {"hp": 590, "hpperlevel": 104, "mp": 418, "mpperlevel": 25, "movespeed": 330, "armor": 21,
                           "armorperlevel": 4.2, "spellblock": 30, "spellblockperlevel": 1.3, "attackrange": 550,
                           "hpregen": 2.5, "hpregenperlevel": 0.6, "mpregen": 8, "mpregenperlevel": 0.8, "crit": 0,
                           "critperlevel": 0, "attackdamage": 53, "attackdamageperlevel": 3, "attackspeedperlevel": 2.2,
                           "attackspeed": 0.668},
                 "passive": {"name": "Vol essentiel", "description": "Récupère des <font color='#f00'>PV</font>.",
                             "image": {"full": "Ahri_SoulEater2.png"}},
                 "spells": [spell(0, s) for s in "QWER"],
                 "skins": [{"id": "103000", "num": 0, "name": "default", "chromas": False},
                           {"id": "103001", "num": 1, "name": "Ahri dynastique", "chromas": True},
                           {"id": "103002", "num": 2, "name": "Ahri <b>de minuit</b>", "chromas": False,}],
                 "allytips": ["Astuce alliée."], "enemytips": ["Astuce ennemie."]},
        "Yone": {"id": "Yone", "key": "777", "name": "Yone", "title": "l'Inoublié", "blurb": "Frère de Yasuo.", "lore": "Frère de Yasuo.",
                 "tags": ["Fighter"], "partype": "Impulsion", "info": {"attack": 8, "defense": 4, "magic": 4, "difficulty": 8},
                 "stats": {"hp": 620, "armor": 33}, "passive": {"name": "P", "description": "d", "image": {"full": "Yone_P.png"}},
                 "spells": [], "skins": [{"num": 0, "name": "default"}]},
        "Casse": {"id": "../x", "name": "Mauvais"}, "Vide": "pas un dict", "SansPV": {"id": "Zzz", "name": "Z", "stats": {}}}}


# --- phase 3 : analyse communautaire de la fiche champion (champstats) --------------------------------------------
def _cr(i, win=True, dur=1800, **kw):
    r = {"uid": "1", "acct": "p", "mid": f"EUW1_{i}", "key": "103", "champion": "Ahri", "champion_id": 103, "role": "MIDDLE",
         "win": win, "k": 5, "d": 2, "a": 6, "cs_min": 7.0, "dmg_min": 800.0, "vision": 20, "vision_min": 1.0, "kp": 60,
         "duration": dur, "team": 100, "end_ts": 1_700_000_000 + i * 3600, "items": [], "spells": (4, 14), "fine": None,
         "opp": None, "allies": (), "gold_min": 400.0, "damage": 20000, "dmg_share": 0.25, "dmix": None, "version": "16.24",
         "penta": 0, "quadra": 0}
    r.update(kw)
    return r


# --- phase 4 : liste des champions (filtres, tri, vues), comparateur, nouveautés du patch ---------------------
import re as _re  # noqa: E402
from discordiabot.modules.lol import champlist  # noqa: E402


def _cl_visible(html):
    """Noms normalisés des lignes (cartes ou lignes de tableau) visibles : une ligne filtrée porte l'attribut ``hidden``."""
    out = []
    for m in _re.finditer(r'<(?:li|tr) (data-cl-i[^>]*)>', html):
        if not _re.search(r'\shidden(\s|$)', m.group(1)):
            out.append(_re.search(r'data-n="([a-z0-9]*)"', m.group(1)).group(1))
    return out


def _phase4_setup(c, tmp_path, monkeypatch):
    import time as _time
    mod = c.core.modules["lol"]
    dd = mod.dd
    dd.directory, dd.version, dd._loaded = tmp_path / "dd", "", True
    dd.champions = {"103": {"id": "Ahri", "name": "Ahri"}, "777": {"id": "Yone", "name": "Yone"}, "86": {"id": "Garen", "name": "Garen"},
                    "238": {"id": "Zed", "name": "Zed"}, "82": {"id": "Mordekaiser", "name": "Mordekaiser"}}
    for k in ("_champfull", "_champdata", "_tipdata"):
        dd.__dict__.pop(k, None)
    full = champdata.parse_full(_full_fixture())
    full["Garen"] = dict(full["Ahri"], id="Garen", key="86", name="Garen", title="la Puissance de Demacia", tags=["Fighter", "Tank"],
                         partype="Aucun", info={"attack": 7, "defense": 7, "magic": 1, "difficulty": 2})
    full["Garen"]["stats"] = dict(full["Garen"]["stats"], hp=690, hpperlevel=98, mp=0, mpperlevel=0, attackrange=175)
    (tmp_path / "dd").mkdir(exist_ok=True)
    (tmp_path / "dd" / "champs_full_fr.json").write_text(json.dumps({"schema": 1, "v": "16.24.1", "champs": full}))
    dd.__dict__.pop("_champfull", None)

    async def hist(self, n=12):
        return [{"week": "2026-12-15", "label": "15 au 22 déc.", "start_ts": _time.time() - 86400, "level": 10, "regular": [103], "newbies": []}]

    async def patch(self):
        return {"short": "16.24", "version": "16.24.1", "summary": {"champions": {"new": ["Yone"], "changed": [
            {"key": "103", "name": "Ahri", "stats": ["PV de base 590 → 600"], "spells": ["Recharge de Orbe d'illusion 7 → 6"]}]}}}
    monkeypatch.setattr(LolModule, "rotation_history", hist)
    monkeypatch.setattr(LolModule, "patch_latest", patch)
    monkeypatch.setattr(LolModule, "patch_view", lambda self, now=None, compute=False: _async_value(None))


async def _async_value(v):
    return v


# --- phase 5 : résumé IA par champion (client mocké, aucune connexion réelle) -------------------------------------
def _champ_ai_setup(c, tmp_path):
    import copy
    mod = c.core.modules["lol"]
    dd = mod.dd
    dd.directory, dd.version, dd._loaded = tmp_path / "dd", "", True
    dd.champions = {"103": {"id": "Ahri", "name": "Ahri"}, "82": {"id": "Mordekaiser", "name": "Mordekaiser"}}
    for k in ("_champfull", "_champdata", "_tipdata"):
        dd.__dict__.pop(k, None)
    full = champdata.parse_full(_full_fixture())
    full["Mordekaiser"] = copy.deepcopy(full["Ahri"])
    full["Mordekaiser"].update(id="Mordekaiser", name="Mordekaiser", key="82")
    full["Ahri"]["spells"][0]["desc"] = "Texte avec 40 dégâts."
    (tmp_path / "dd").mkdir(exist_ok=True)
    (tmp_path / "dd" / "champs_full_fr.json").write_text(json.dumps({"schema": 1, "v": "16.24.1", "champs": full}))
    dd.__dict__.pop("_champfull", None)
    return mod


def _champ_ai_text(facts_user, **kw):
    return ("Identité : un mage mobile, mana 418.\nKit : des dégâts à distance.\nConseils de jeu : restez à distance. Gardez la mobilité.\n"
            "Contre lui : évitez la ligne.\n")


async def coach_clear(mod):
    await mod.core.db.execute("DELETE FROM lol_ai_coach")
    from discordiabot.modules.lol import coach
    coach.of(mod).last.clear()


# --- LOT J : prédictions enregistrées en continu par le suivi + qualité du résumé IA (validation par phrase) ------------
async def _rank_member(lol, puuid=PUUID_A, tier="GOLD", div="II"):
    await lol.repo.update_account(puuid, solo_tier=tier, solo_division=div, solo_lp=50, solo_wins=30, solo_losses=20,
                                  rank_updated_at=NOW)


async def _drain_rank_loader(lol):
    """Attend les chargements de rangs de fond lancés par le suivi (comportement existant, hors de la mesure testée)."""
    from discordiabot.modules.lol import ranks
    tasks = list(ranks.loader(lol).tasks)
    if tasks:
        await asyncio.gather(*tasks)


async def _foe_ranks(lol, gid=7001, tier="SILVER", which=(3, 4)):
    for i in which:
        await lol.repo.save_rank(f"foe-{gid}-{i}", tier, "II", 40, 20, 20, NOW)


# --- qualité du résumé IA : noms de compétences, phrases, consignes, régénération -------------------------------------
def _ahri_facts():
    return {"champion": "Ahri", "classes": ["Mage"], "competences": [
        {"touche": "Passif", "etiquette": "Passif — Vol d'essence", "nom": "Vol d'essence", "description": "Soigne après 3 sorts."},
        {"touche": "Q", "etiquette": "Q — Orbe d'illusion", "nom": "Orbe d'illusion", "description": "Inflige 40 dégâts."},
        {"touche": "W", "etiquette": "W — Feu de renard", "nom": "Feu de renard", "description": "Lance 3 feux."},
        {"touche": "E", "etiquette": "E — Charme", "nom": "Charme", "description": "Charme la cible."},
        {"touche": "R", "etiquette": "R — Assaut spirituel", "nom": "Assaut spirituel", "description": "Bondit 3 fois."}]}


def _fake_sequence(monkeypatch, texts, seen):
    from discordiabot.modules.lol import ollama

    async def fake(cfg, system, user):
        seen.append((cfg.get("ai_temperature"), user))
        return ollama.Result("ok", texts[min(len(seen) - 1, len(texts) - 1)], "gros", 10)
    monkeypatch.setattr(ollama, "chat", fake)


# --- annuaire des joueurs (/public/lol/joueurs) -----------------------------------------------------
PUUID_E = "puuid-eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee"
PUUID_F = "puuid-ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff"


def _seed_directory(c):
    """Exampleplayer (Diamant II, 2 comptes dont un smurf), Zed (Or IV), Keen (non classé), Fantome (Or I, masqué par /lol prive)."""
    async def go():
        await c.core.db.connect()
        repo = c.core.modules["lol"].repo
        await repo.upsert(111, puuid=PUUID_A, game_name="Exampleplayer", tag_line="EUW", platform="euw1", linked_at=NOW,
                          display_name="Red", notify=1, solo_tier="DIAMOND", solo_division="II", solo_lp=40,
                          solo_wins=60, solo_losses=50, summoner_level=300, flex_tier="SILVER", flex_division="I", flex_lp=12)
        await repo.upsert(111, puuid=PUUID_C, game_name="Smurfplayer", tag_line="EUW", platform="euw1", linked_at=NOW + 1,
                          label="smurf", solo_tier="GOLD", solo_division="I", solo_lp=10)
        await repo.upsert(222, puuid=PUUID_B, game_name="Keen", tag_line="EUW", platform="euw1", linked_at=NOW,
                          display_name="Keen")
        await repo.upsert(333, puuid=PUUID_E, game_name="Zed", tag_line="EUW", platform="euw1", linked_at=NOW,
                          display_name="Zed", solo_tier="GOLD", solo_division="IV", solo_lp=5, solo_wins=10,
                          solo_losses=12, summoner_level=80)
        await repo.upsert(444, puuid=PUUID_F, game_name="Fantome", tag_line="EUW", platform="euw1", linked_at=NOW,
                          display_name="Fantome", solo_tier="CHALLENGER", solo_division="I", solo_lp=900,
                          solo_wins=1, solo_losses=0, summoner_level=500)
        for mid, puuid, uid in (("EUW1_da", PUUID_A, 111), ("EUW1_dc", PUUID_C, 111), ("EUW1_de", PUUID_E, 333)):
            m = logic.trim_match(match(mid, end_offset=3600, players=[
                participant(puuid, 103, "Ahri", 100, True, 7, 2, 9)] + [
                participant(f"x{mid}{i}", 1 + i, f"Champ{i}", 100 if i < 4 else 200, i < 4, 3, 4, 5) for i in range(9)]))
            m["info"]["gameEndTimestamp"] = int((logic.now_ts() - 3600) * 1000)
            await repo.save_match(mid, m, logic.match_end_ts(m["info"]), NOW)
            await repo.mark_seen(uid, [mid], NOW, puuid=puuid)
        await c.core.db.close()
    asyncio.run(go())


def _names(html):
    """Noms (ordre d'affichage) des cartes de la grille."""
    import re
    return re.findall(r'<b><a href="/public/lol/joueur/[^"]+">([^<]+)</a></b>', html)


def _visible(html):
    """data-n des lignes non masquées (le filtrage serveur masque, il ne retire pas : un filtrage client progressif suit)."""
    import re
    return [re.search(r'data-n="(\w+)"', m.group(1)).group(1) for m in re.finditer(r'<li class="dr-i" ([^>]*)>', html) if " hidden" not in m.group(1)]


# ===== Replay de la partie : positions (pp), événements (ev), version (tv), rattrapage, onglet =====
from discordiabot.modules.lol import replay as lol_replay  # noqa: E402


def _rp_raw(minutes=30, kills_per_min=1, assists=1):
    """Chronologie brute avec positions : dernière image à l'instant réel de fin de partie."""
    frames = []
    for m in range(0, minutes + 1):
        pf = {str(i): {"totalGold": 500 + m * 300 * (1.2 if i <= 5 else 1), "xp": 200 + m * 400, "level": 1 + m // 2,
                       "minionsKilled": m * 8, "jungleMinionsKilled": m,
                       "position": {"x": (1000 + 137 * m * i) % 14800, "y": (900 + 211 * m + 50 * i) % 14800}} for i in range(1, 11)}
        ev = []
        for n in range(kills_per_min if m else 0):
            ev.append({"type": "CHAMPION_KILL", "timestamp": m * 60000 - 5000 + n, "killerId": 1 + (m + n) % 5,
                       "victimId": 6 + (m + n) % 5, "assistingParticipantIds": [2, 3, 4, 5][:assists],
                       "position": {"x": 14820, "y": 14820 if m % 2 else 7450}})
        if m == 5:
            ev.append({"type": "ELITE_MONSTER_KILL", "timestamp": 300000, "killerId": 2, "killerTeamId": 100,
                       "monsterType": "DRAGON", "monsterSubType": "AIR_DRAGON", "position": {"x": 9866, "y": 4414}})
            ev.append({"type": "ELITE_MONSTER_KILL", "timestamp": 301000, "killerId": 2, "killerTeamId": 100,
                       "monsterType": "ELDER_GRUB", "position": {"x": 1, "y": 1}})  # type inconnu : ignoré
        if m == 8:
            ev.append({"type": "BUILDING_KILL", "timestamp": 480000, "killerId": 7, "teamId": 100,
                       "buildingType": "TOWER_BUILDING", "laneType": "MID_LANE", "position": {"x": 5000, "y": 5000}})
            ev.append({"type": "BUILDING_KILL", "timestamp": 481000, "killerId": 1, "teamId": 200,
                       "buildingType": "INHIBITOR_BUILDING", "laneType": "BOT_LANE", "position": {"x": 13000, "y": 1000}})
            ev.append({"type": "TURRET_PLATE_DESTROYED", "timestamp": 482000, "teamId": 200, "position": {"x": 12000, "y": 12000}})
            ev.append({"type": "CHAMPION_KILL", "timestamp": 483000, "killerId": 1, "victimId": 6})  # sans position : ignoré
        frames.append({"participantFrames": pf, "events": ev, "timestamp": m * 60000})
    frames[-1]["timestamp"] = minutes * 60000 - 17000
    return {"metadata": {"participants": ["secret-puuid"]}, "info": {"frames": frames}}


def _seed_pos(c, tl, mutate=None, hidden_other=False):
    async def go():
        await c.core.db.connect()
        mod = c.core.modules["lol"]
        raw = _rich_raw()
        if mutate:
            mutate(raw)
        await mod.repo.save_full(FULL_ID, lol_detail.compact_full(raw), NOW)
        if tl is not None:
            await mod.repo.save_timeline(FULL_ID, tl, NOW)
        if hidden_other:
            await mod.repo.upsert(333, puuid="other-3", game_name="Secretname", tag_line="EUW", platform="euw1", linked_at=NOW)
            await mod.toggle_private(333)
        await c.core.db.close()
    asyncio.run(go())


def _replay_json(html):
    import re
    m = re.search(r'<script type="application/json" id="rp-data">(.*?)</script>', html, re.S)
    assert m, "charge utile du replay absente"
    return m.group(1), json.loads(m.group(1))


# --- mode soirée -------------------------------------------------------------------------------------------------
from discordiabot.modules.lol import evenings as ev_mod  # noqa: E402
from zoneinfo import ZoneInfo as _ZI  # noqa: E402
from datetime import datetime as _dt  # noqa: E402


def _evts(y, mo, d, h, mi=0):
    return _dt(y, mo, d, h, mi, tzinfo=_ZI("Europe/Paris")).timestamp()


def _eg(mid, start, win=True, uids=("u1",), kind=None, dur=1800, k=5, d=3, a=4, remake=False, scores=None, penta=0, queue="Classée solo/duo"):
    members = [{"uid": u, "champion": "Ahri", "champion_id": 103, "k": k, "d": d, "a": a, "win": win,
                "score": (scores or {}).get(u), "mvp": False, "penta": penta} for u in uids]
    return {"match_id": mid, "start": start, "end": start + dur, "duration": dur, "queue": queue, "remake": remake,
            "kind": kind, "win": win, "members": members}


def _seed_evenings(c):
    """Soirée A (5 parties, Red + Keen + Zed ; Fantome masqué la rejoint à la partie 2) ; soirée B (Red seul, 2 parties, 3 jours plus tôt)."""
    async def go():
        await c.core.db.connect()
        repo = c.core.modules["lol"].repo
        for uid, puuid, name in ((111, PUUID_A, "Exampleplayer"), (222, PUUID_B, "Keen"), (333, PUUID_E, "Zed"), (444, PUUID_F, "Fantome")):
            await repo.upsert(uid, puuid=puuid, game_name=name, tag_line="EUW", platform="euw1", linked_at=NOW, display_name=name,
                              notify=1, solo_tier="GOLD", solo_division="II", solo_lp=40, solo_wins=10, solo_losses=9, summoner_level=100)
        base = logic.now_ts() - 4 * 3600
        plan = [(base + i * 2400, w, ((PUUID_A, 111), (PUUID_B, 222), (PUUID_E, 333)) if i < 4 else ((PUUID_A, 111),)) for i, w in enumerate([True, True, False, False, False])]
        plan += [(logic.now_ts() - 3 * 86400 + i * 2400, True, ((PUUID_A, 111),)) for i in range(2)]
        for n, (start, win, who) in enumerate(plan):
            mid = f"EUW1_ev{n}"
            players = [participant(p, 103 + j, f"Champ{j}", 100, win, 6 + j, 2 + j, 5) for j, (p, _u) in enumerate(who)]
            if n == 1:
                players.append(participant(PUUID_F, 90, "Hidden", 100, win, 20, 0, 5))
            players += [participant(f"x{mid}{i}", 1 + i, f"C{i}", 100 if len(players) + i < 5 else 200, win if len(players) + i < 5 else not win, 3, 4, 5) for i in range(10 - len(players))]
            m = logic.trim_match(match(mid, players=players))
            m["info"]["gameEndTimestamp"] = int((start + 1800) * 1000)
            m["info"]["gameStartTimestamp"] = int(start * 1000)
            await repo.save_match(mid, m, logic.match_end_ts(m["info"]), NOW)
            for p, u in who:
                await repo.mark_seen(u, [mid], NOW, puuid=p)
            await repo.mark_seen(444, [mid], NOW, puuid=PUUID_F) if n == 1 else None
        await c.core.db.close()
    asyncio.run(go())


# --- page « Saison » ---------------------------------------------------------------------------------------
def _sg(day, hour, win=True, k=5, d=2, a=7, champ="Ahri", mid=None, dur=1800, remake=False, minute=0):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    ts = datetime(*day, hour, minute, tzinfo=ZoneInfo("Europe/Paris")).timestamp()
    return {"mid": mid or f"EUW1_{day[1]}{day[2]}{hour}{minute}", "ts": ts, "win": win, "remake": remake, "k": k, "d": d, "a": a,
            "dur": dur, "dmg": 20000 + k * 100, "cs": 150, "champ": champ, "cid": 103, "penta": 0, "vision": 20, "kp": 50}


def _season_seed(c, hidden_other=False):
    _analysis_seed(c, 12)

    async def go():
        await c.core.db.connect()
        repo = c.core.modules["lol"].repo
        for i, (t, dv, lp) in enumerate([("SILVER", "II", 40), ("SILVER", "I", 20), ("GOLD", "IV", 10), ("GOLD", "IV", 60)]):
            await repo.add_rank_point(111, f"2025-11-{10 + i * 5}", {"queue": "solo", "tier": t, "division": dv, "lp": lp}, puuid=PUUID_A)
        await repo.add_badge(111, "regular", "bronze", NOW - 5 * 86400)
        await repo.add_feat(111, "EUW1_p1", "perfect", NOW - 2 * 86400, "Ahri", puuid=PUUID_A)
        await c.core.db.close()
    asyncio.run(go())


# --- aperçus de liens (Open Graph, Twitter, canonique), cartes d'aperçu, robots.txt, sitemap ------------------------
def _og(text, prop):
    import html as _h
    import re
    m = re.search(r'<meta (?:property|name)="%s" content="([^"]*)"' % re.escape(prop), text)
    return _h.unescape(m.group(1)) if m else None


def _has_preview(text):
    return 'property="og:title"' in text


def _check_preview(r, path, image=None):
    t = r.text
    base = "https://lol.example.org"
    assert r.status_code == 200 and _has_preview(t) and "noindex" not in t
    assert f'<link rel="canonical" href="{base}{path}">' in t and _og(t, "og:url") == base + path
    img = _og(t, "og:image")
    assert img and img.startswith(base + "/public/lol/") and (image is None or img == base + image)
    assert _og(t, "twitter:image") == img and _og(t, "twitter:card") == "summary_large_image"
    assert _og(t, "og:site_name") and _og(t, "og:locale") == "fr_FR" and _og(t, "og:type") and _og(t, "og:title")
    d = _og(t, "og:description")
    assert d and len(d) <= 200 and _og(t, "twitter:description") == d
    assert "10.91" not in t.split("</head>")[0] and "puuid" not in t.split("</head>")[0].lower()
    return d


# --- résumé hebdomadaire --------------------------------------------------------------------------------------------
from discordiabot.modules.lol import weekly as wk  # noqa: E402


def evenings_local(ts):
    return ev_mod.local(ts)


def _wg(mid, start, uids=("u1",), win=True, k=5, d=3, a=4, scores=None, kind=None, remake=False, champion="Ahri", cid=103, penta=0):
    g = _eg(mid, start, win=win, uids=uids, kind=kind, k=k, d=d, a=a, scores=scores or {u: 60.0 for u in uids}, remake=remake, penta=penta)
    for m in g["members"]:
        m["champion"], m["champion_id"] = champion, cid
    return g


async def _week_seed(mod):
    """Semaine 50 : 3 parties de Exampleplayer. Semaine 51 : soirée A (5 parties, Exampleplayer + Keen + Zed ; Fantome masqué à la
    partie 2) et soirée B (Exampleplayer seul, 2 parties) ; semaine 52 : une partie finie lundi 00 h 10."""
    repo = mod.repo
    t_link = _evts(2026, 12, 16, 9)
    for uid, puuid, name, linked in ((111, PUUID_A, "Exampleplayer", NOW), (222, PUUID_B, "Keen", NOW), (333, PUUID_E, "<b>Zed</b>", t_link), (444, PUUID_F, "Fantome", NOW)):
        await repo.upsert(uid, puuid=puuid, game_name=name.strip("<b>/") if uid == 333 else name, tag_line="EUW", platform="euw1",
                          linked_at=linked, display_name=name, notify=1, solo_tier="GOLD", solo_division="II", solo_lp=40,
                          solo_wins=10, solo_losses=9, summoner_level=100)
    plan = [(_evts(2026, 12, 8, 20) + i * 2400, i == 0, ((PUUID_A, 111),), f"EUW1_p{i}") for i in range(3)]
    plan += [(_evts(2026, 12, 15, 21) + i * 2400, i < 2, ((PUUID_A, 111), (PUUID_B, 222), (PUUID_E, 333)) if i < 4 else ((PUUID_A, 111),), f"EUW1_wk{i}")
             for i in range(5)]
    plan += [(_evts(2026, 12, 19, 15) + i * 2400, True, ((PUUID_A, 111),), f"EUW1_wb{i}") for i in range(2)]
    plan += [(_evts(2026, 12, 20, 23, 40), True, ((PUUID_A, 111),), "EUW1_wz")]
    for start, win, who, mid in plan:
        players = [participant(p, 103 + j, f"Champ{j}", 100, win, 6 + j, 2 + j, 5) for j, (p, _u) in enumerate(who)]
        if mid == "EUW1_wk1":
            players.append(participant(PUUID_F, 90, "Hidden", 100, win, 20, 0, 5))
        players += [participant(f"x{mid}{i}", 1 + i, f"C{i}", 100 if len(players) + i < 5 else 200, win if len(players) + i < 5 else not win, 3, 4, 5)
                    for i in range(10 - len(players))]
        m = logic.trim_match(match(mid, players=players))
        m["info"]["gameEndTimestamp"] = int((start + 1800) * 1000)
        m["info"]["gameStartTimestamp"] = int(start * 1000)
        await repo.save_match(mid, m, logic.match_end_ts(m["info"]), NOW)
        for p, u in who:
            await repo.mark_seen(u, [mid], NOW, puuid=p)
        if mid == "EUW1_wk1":
            await repo.mark_seen(444, [mid], NOW, puuid=PUUID_F)
    for uid, puuid, day, tier, div, lp in ((111, PUUID_A, 13, "GOLD", "II", 40), (111, PUUID_A, 20, "GOLD", "I", 20), (222, PUUID_B, 13, "GOLD", "II", 50),
                                           (222, PUUID_B, 20, "GOLD", "II", 20), (444, PUUID_F, 13, "SILVER", "I", 0), (444, PUUID_F, 20, "GOLD", "I", 90)):
        await mod.record_rank_history(uid, {"solo_tier": tier, "solo_division": div, "solo_lp": lp, "solo_wins": 1, "solo_losses": 1},
                                      now=_evts(2026, 12, day, 12), puuid=puuid)
    await repo.add_feat(111, "EUW1_wk0", "penta", _evts(2026, 12, 15, 21, 30), "Pentakill (Ahri)", puuid=PUUID_A)
    await repo.add_feat(444, "EUW1_wk1", "penta", _evts(2026, 12, 15, 22, 10), "Pentakill caché", puuid=PUUID_F)


def _seed_weeks(c):
    async def go():
        await c.core.db.connect()
        await _week_seed(c.core.modules["lol"])
        await c.core.db.close()
    asyncio.run(go())


def _week_page_ai(c, mod, base):
    from discordiabot.modules.lol import coach

    async def drain():
        tasks = list(coach.of(mod).tasks)
        if tasks:
            await asyncio.gather(*tasks)
    c.portal.call(drain)
    return c.get(base).text


async def _post_setup(lol, **cfg):
    await _week_seed(lol)
    assert await lol.toggle_private(444) is True
    await lol.update_config(public_url="https://exemple.test", **cfg)


MON_10H05 = _evts(2026, 12, 21, 10, 5)


__all__ = ['asyncio', 'copy', 'json', 'types', 'SimpleNamespace', 'pytest', 'embeds', 'logic', 'LolModule', 'LinkError', 'error_text', 'DataDragon', 'KeyMissing', 'KeyRejected', 'RateLimited', 'RateLimiter', 'RiotClient', 'TTLCache', 'NOW', 'PUUID_A', 'PUUID_B', 'account', 'summoner', 'entries', 'participant', 'match', 'FakeRiot', '_nosleep', 'FakeDD', 'FakeChannel', 'lol', 'setup_account', 'Clock', '_linked', '_players', '_seed', '_cfg', '_game10', '_Msg', 'lolcard', 'PNG_SIG', '_png_size', '_icon_png', '_card_match', 'ROW_A', 'FileChannel', '_p', '_kinds', '_feat_linked', 'community', 'lol_detail', 'lol_public', '_g', 'lol_assets', 'PNG', 'JPG', '_FakeImgHttp', 'elo', 'LeagueError', 'NOV', 'TEAM_B', 'TEAM_R', 'FakeRole', 'FakeMember', 'progress', '_games', 'lolbets', 'lolduo', 'BetError', 'DuoError', 'FakeEcoRepo', 'FakeEconomy', '_bets_setup', '_end', '_duo_members', 'FULL_ID', '_full_raw', '_public_seed', '_wait_tasks', 'PUUID_C', 'PUUID_D', '_two_accounts', 'OLD_DDL', '_penta_match', '_seed_multi', '_seed_reload', '_seed_import', '_collect', 'ET', 'lol_charts', 'lol_matchview', 'lol_perf', '_pl', '_rich_raw', '_tl_raw', '_seed_rich', '_KwChannel', 'discord', '_urls', 'lol_tips', 'lol_winprob', 'ITEM_RAW', 'RUNES_RAW', 'SPELL_RAW', '_wp_data', '_gm', '_friends_match', '_site_with', '_drain_timeline', 'PUUID_NEW', 'DECRYPT', '_linked_with_data', '_count', '_duo_match', 'lol_ranks', '_prep_tips', '_bans_raw', '_seed_full', '_league', '_dt', '_ZI', 'chl', '_PARIS', '_ts', '_cg', '_ev', 'WEEK_NOW', '_chal_week', '_chal_games', '_chal_setup', '_inter', '_cog', '_live_game', '_announce_views', '_live_client_seed', '_put_live', '_pm', 'an', 'statcharts', 'ROLES5', 'KEEPERS', '_sim_match', '_store', '_games_from', '_seed_stats_site', 'lol_live', 'lol_mv', '_TPL_DIR', '_res_site', 'CHAMP_RAW', 'news', '_paris', 'TUE', 'CHAMP_OLD', '_champ_new', 'ITEMS_OLD', '_items_new', 'FakeNet', '_net', 'FREE', '_clash_raw', 'CLASH_START', 'CLASH_REG', '_clash_setup', '_clash_msgs', '_slash_inter', '_aret', '_lane_players', '_lane_tl', '_prof_matches', '_prof_games', '_analysis_seed', '_pos_raw', '_heat_seed', '_obj_players', '_obj_match', '_build_tl_raw', '_bgame', '_pred_row', '_irow', '_evening_rows', 'lol_bf', '_bf_rows', '_bf_seed', '_seed_member_b', '_fake_ollama', '_coach_cfg', '_fake_chat', '_wait_coach', 'coach_keys', 'lol_fine', 'lol_insights', '_ch', '_fine_raw', '_fp', '_fine_games', '_fine_page_seed', '_fine_member_seed', 'champdata', '_full_fixture', '_cr', '_re', 'champlist', '_cl_visible', '_phase4_setup', '_async_value', '_champ_ai_setup', '_champ_ai_text', 'coach_clear', '_rank_member', '_drain_rank_loader', '_foe_ranks', '_ahri_facts', '_fake_sequence', 'PUUID_E', 'PUUID_F', '_seed_directory', '_names', '_visible', 'lol_replay', '_rp_raw', '_seed_pos', '_replay_json', 'ev_mod', '_evts', '_eg', '_seed_evenings', '_sg', '_season_seed', '_og', '_has_preview', '_check_preview', 'wk', 'evenings_local', '_wg', '_week_seed', '_seed_weeks', '_week_page_ai', '_post_setup', 'MON_10H05']
