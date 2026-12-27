"""Accès SQLite du module League of Legends (toujours via core.db, jamais de référence conservée)."""
from __future__ import annotations

import json
import re
from typing import Any

from .detail import FULL_VERSION, TL_VERSION
from discordiabot.i18n import _

ACCOUNTS_DDL = """CREATE TABLE IF NOT EXISTS lol_accounts (
    puuid           TEXT PRIMARY KEY,
    user_id         TEXT NOT NULL,
    is_main         INTEGER NOT NULL DEFAULT 0,
    label           TEXT NOT NULL DEFAULT '',
    hidden          INTEGER NOT NULL DEFAULT 0,
    game_name       TEXT NOT NULL DEFAULT '',
    tag_line        TEXT NOT NULL DEFAULT '',
    platform        TEXT NOT NULL DEFAULT 'euw1',
    summoner_level  INTEGER,
    profile_icon    INTEGER,
    linked_at       REAL NOT NULL,
    display_name    TEXT NOT NULL DEFAULT '',
    avatar_url      TEXT,
    notify          INTEGER NOT NULL DEFAULT 1,
    roles_pref      TEXT NOT NULL DEFAULT '',
    solo_tier       TEXT, solo_division TEXT, solo_lp INTEGER, solo_wins INTEGER, solo_losses INTEGER,
    flex_tier       TEXT, flex_division TEXT, flex_lp INTEGER, flex_wins INTEGER, flex_losses INTEGER,
    rank_updated_at REAL,
    last_checked_at REAL,
    live_game_id    TEXT,
    initialized     INTEGER NOT NULL DEFAULT 0,
    relink          INTEGER NOT NULL DEFAULT 0
);
"""
SEEN_DDL = """CREATE TABLE IF NOT EXISTS lol_matches_seen (
    match_id TEXT NOT NULL,
    user_id  TEXT NOT NULL,
    seen_at  REAL NOT NULL,
    puuid    TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (match_id, puuid)
);
"""
RANK_DDL = """CREATE TABLE IF NOT EXISTS lol_rank_history (
    user_id  TEXT NOT NULL,
    date     TEXT NOT NULL,
    queue    TEXT NOT NULL,
    tier     TEXT NOT NULL,
    division TEXT,
    lp       INTEGER,
    wins     INTEGER,
    losses   INTEGER,
    puuid    TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (puuid, date, queue)
);
"""

SCHEMA = """
""" + ACCOUNTS_DDL + """CREATE TABLE IF NOT EXISTS lol_matches (
    match_id   TEXT PRIMARY KEY,
    data       TEXT NOT NULL,
    queue_id   INTEGER,
    game_end   REAL,
    fetched_at REAL NOT NULL,
    refetched_at REAL
);
CREATE TABLE IF NOT EXISTS lol_match_full (
    match_id   TEXT PRIMARY KEY,
    data       TEXT NOT NULL,
    fetched_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS lol_rank_cache (
    puuid      TEXT NOT NULL,
    queue      TEXT NOT NULL,
    tier       TEXT NOT NULL DEFAULT '',
    division   TEXT NOT NULL DEFAULT '',
    lp         INTEGER NOT NULL DEFAULT 0,
    wins       INTEGER NOT NULL DEFAULT 0,
    losses     INTEGER NOT NULL DEFAULT 0,
    fetched_at REAL NOT NULL,
    PRIMARY KEY (puuid, queue)
);
CREATE TABLE IF NOT EXISTS lol_match_timeline (
    match_id   TEXT PRIMARY KEY,
    data       TEXT NOT NULL,
    fetched_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS lol_mastery (
    puuid      TEXT PRIMARY KEY,
    data       TEXT NOT NULL,
    fetched_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS lol_riot_challenges (
    puuid      TEXT PRIMARY KEY,
    data       TEXT NOT NULL,
    fetched_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS lol_riot_challenge_configs (
    platform   TEXT PRIMARY KEY,
    data       TEXT NOT NULL,
    fetched_at REAL NOT NULL
);
""" + SEEN_DDL + """CREATE TABLE IF NOT EXISTS lol_posts (
    match_id   TEXT PRIMARY KEY,
    kind       TEXT NOT NULL DEFAULT 'recap',
    message_id TEXT,
    channel_id TEXT,
    players    TEXT NOT NULL DEFAULT '',
    posted_at  REAL NOT NULL,
    status     TEXT NOT NULL DEFAULT 'ok'
);
CREATE TABLE IF NOT EXISTS lol_feats (
    user_id  TEXT NOT NULL,
    match_id TEXT NOT NULL,
    feat     TEXT NOT NULL,
    ts       REAL NOT NULL,
    detail   TEXT NOT NULL DEFAULT '',
    puuid    TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (user_id, match_id, feat)
);
CREATE INDEX IF NOT EXISTS lol_feats_ts ON lol_feats(ts);
CREATE TABLE IF NOT EXISTS lol_privacy (
    user_id TEXT PRIMARY KEY,
    hidden  INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS lol_custom_matches (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    season        TEXT NOT NULL DEFAULT '',
    status        TEXT NOT NULL DEFAULT 'pending',
    winner        TEXT,
    created_at    REAL NOT NULL,
    created_by    TEXT NOT NULL DEFAULT '',
    decided_at    REAL,
    decided_by    TEXT NOT NULL DEFAULT '',
    source        TEXT NOT NULL DEFAULT '',
    riot_match_id TEXT,
    channel_id    TEXT,
    message_id    TEXT,
    cancelled_by  TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS lol_custom_matches_season ON lol_custom_matches(season, status);
CREATE TABLE IF NOT EXISTS lol_custom_players (
    match_id      INTEGER NOT NULL,
    user_id       TEXT NOT NULL,
    team          TEXT NOT NULL,
    name          TEXT NOT NULL DEFAULT '',
    rating_before REAL,
    rating_after  REAL,
    delta         REAL,
    PRIMARY KEY (match_id, user_id)
);
CREATE TABLE IF NOT EXISTS lol_custom_base (
    season  TEXT NOT NULL,
    user_id TEXT NOT NULL,
    rating  REAL NOT NULL,
    PRIMARY KEY (season, user_id)
);
CREATE TABLE IF NOT EXISTS lol_custom_seasons (
    season      TEXT PRIMARY KEY,
    closed_at   REAL NOT NULL,
    champion_id TEXT,
    standings   TEXT NOT NULL DEFAULT '[]'
);
""" + RANK_DDL + """CREATE TABLE IF NOT EXISTS lol_slug_alias (
    slug    TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    puuid   TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS lol_badges (
    user_id     TEXT NOT NULL,
    badge       TEXT NOT NULL,
    tier        TEXT NOT NULL DEFAULT '',
    unlocked_at REAL NOT NULL,
    PRIMARY KEY (user_id, badge, tier)
);
CREATE TABLE IF NOT EXISTS lol_live_cache (
    game_id TEXT PRIMARY KEY,
    data    TEXT NOT NULL,
    seen_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS lol_predictions (
    game_id     TEXT PRIMARY KEY,
    blue_pct    INTEGER NOT NULL,
    red_pct     INTEGER NOT NULL,
    known       INTEGER NOT NULL DEFAULT 0,
    total       INTEGER NOT NULL DEFAULT 0,
    formula     TEXT NOT NULL DEFAULT '',
    blue        TEXT NOT NULL DEFAULT '[]',
    red         TEXT NOT NULL DEFAULT '[]',
    created_at  REAL NOT NULL,
    updated_at  REAL NOT NULL,
    winner      TEXT,
    correct     INTEGER,
    resolved_at REAL
);
"""


OLD_ACCOUNT_COLS = (
    "user_id", "puuid", "game_name", "tag_line", "platform", "summoner_level", "profile_icon", "linked_at",
    "display_name", "avatar_url", "notify", "roles_pref", "solo_tier", "solo_division", "solo_lp", "solo_wins",
    "solo_losses", "flex_tier", "flex_division", "flex_lp", "flex_wins", "flex_losses", "rank_updated_at",
    "last_checked_at", "live_game_id", "initialized",
)

#: champs propres au membre : recopiés sur tous ses comptes
MEMBER_FIELDS = {"notify", "roles_pref", "display_name", "avatar_url"}
ACCOUNT_FIELDS = {
    "puuid", "game_name", "tag_line", "platform", "summoner_level", "profile_icon", "display_name", "avatar_url",
    "notify", "roles_pref", "solo_tier", "solo_division", "solo_lp", "solo_wins", "solo_losses", "flex_tier",
    "flex_division", "flex_lp", "flex_wins", "flex_losses", "rank_updated_at", "last_checked_at", "live_game_id",
    "initialized", "linked_at", "is_main", "label", "hidden", "relink",
}
ORDER = "ORDER BY is_main DESC, linked_at, puuid"


async def migrate(db) -> None:
    """Migration douce et idempotente d'une base antérieure (un compte par membre, clé user_id).

    Rien n'est supprimé : l'ancienne table des comptes est conservée sous le nom lol_accounts_v1, les autres tables
    sont reconstruites par copie dans une seule transaction."""
    async def columns(table: str) -> set[str]:
        return {r["name"] for r in await db.fetchall(f"PRAGMA table_info({table})")}


    cols = await columns("lol_accounts")
    if "is_main" not in cols:
        names = ", ".join(OLD_ACCOUNT_COLS)
        await db.executescript(
            "BEGIN;\nDROP TABLE IF EXISTS lol_accounts_v1;\nALTER TABLE lol_accounts RENAME TO lol_accounts_v1;\n"
            + ACCOUNTS_DDL +
            f"INSERT OR IGNORE INTO lol_accounts({names}, is_main) SELECT {names}, 1 FROM lol_accounts_v1 "
            "WHERE puuid IS NOT NULL AND puuid != '';\nCOMMIT;")
    if "relink" not in await columns("lol_accounts"):
        await db.execute("ALTER TABLE lol_accounts ADD COLUMN relink INTEGER NOT NULL DEFAULT 0")
    await db.executescript(
        "CREATE INDEX IF NOT EXISTS lol_accounts_user ON lol_accounts(user_id);")
    # un seul compte principal par membre (le plus ancien si aucun n'est marqué)
    await db.execute(
        "UPDATE lol_accounts SET is_main = 1 WHERE puuid IN (SELECT (SELECT b.puuid FROM lol_accounts b "
        "WHERE b.user_id = a.user_id ORDER BY b.linked_at, b.puuid LIMIT 1) FROM lol_accounts a "
        "GROUP BY a.user_id HAVING SUM(a.is_main) = 0)")
    main = "COALESCE((SELECT a.puuid FROM lol_accounts a WHERE a.user_id = {t}.user_id AND a.is_main = 1), '')"
    if "puuid" not in await columns("lol_matches_seen"):
        await db.executescript(
            "BEGIN;\nALTER TABLE lol_matches_seen RENAME TO lol_matches_seen_old;\n" + SEEN_DDL +
            "INSERT OR IGNORE INTO lol_matches_seen(match_id, user_id, seen_at, puuid) "
            f"SELECT match_id, user_id, seen_at, {main.format(t='lol_matches_seen_old')} FROM lol_matches_seen_old;\n"
            "DROP TABLE lol_matches_seen_old;\nCOMMIT;")
    if "puuid" not in await columns("lol_rank_history"):
        await db.executescript(
            "BEGIN;\nALTER TABLE lol_rank_history RENAME TO lol_rank_history_old;\n" + RANK_DDL +
            "INSERT OR IGNORE INTO lol_rank_history(user_id, date, queue, tier, division, lp, wins, losses, puuid) "
            "SELECT user_id, date, queue, tier, division, lp, wins, losses, "
            f"{main.format(t='lol_rank_history_old')} FROM lol_rank_history_old;\n"
            "DROP TABLE lol_rank_history_old;\nCOMMIT;")
    if "puuid" not in await columns("lol_feats"):
        await db.execute("ALTER TABLE lol_feats ADD COLUMN puuid TEXT NOT NULL DEFAULT ''")
    await db.execute(f"UPDATE lol_feats SET puuid = {main.format(t='lol_feats')} WHERE puuid = ''")
    if "refetched_at" not in await columns("lol_matches"):
        await db.execute("ALTER TABLE lol_matches ADD COLUMN refetched_at REAL")
    ai_cols = await columns("lol_ai_coach")
    if ai_cols and "removed" not in ai_cols:  # score de qualité du texte (coach.py)
        await db.execute("ALTER TABLE lol_ai_coach ADD COLUMN removed INTEGER NOT NULL DEFAULT 0")
    if ai_cols and "regens" not in ai_cols:
        await db.execute("ALTER TABLE lol_ai_coach ADD COLUMN regens INTEGER NOT NULL DEFAULT 0")
    clip_cols = await columns("lol_clips")
    if clip_cols and "recorded_at" not in clip_cols:
        await db.execute("ALTER TABLE lol_clips ADD COLUMN recorded_at REAL")
    await db.executescript(
        "CREATE INDEX IF NOT EXISTS lol_seen_puuid ON lol_matches_seen(puuid);\n"
        "CREATE INDEX IF NOT EXISTS lol_seen_user ON lol_matches_seen(user_id);\n"
        "CREATE INDEX IF NOT EXISTS lol_feats_puuid ON lol_feats(puuid);")


class Repo:
    def __init__(self, db):
        self.db = db

    # --- comptes ---------------------------------------------------------------------------------
    async def get(self, user_id: Any) -> dict[str, Any] | None:
        """Compte principal du membre (à défaut, son plus ancien compte)."""
        return await self.db.fetchone(f"SELECT * FROM lol_accounts WHERE user_id = ? {ORDER} LIMIT 1",
                                      (str(user_id),))

    async def accounts(self, user_id: Any) -> list[dict[str, Any]]:
        """Tous les comptes du membre, le principal d'abord."""
        return await self.db.fetchall(f"SELECT * FROM lol_accounts WHERE user_id = ? {ORDER}", (str(user_id),))

    async def by_puuid(self, puuid: str) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM lol_accounts WHERE puuid = ?", (puuid,))

    async def all(self) -> list[dict[str, Any]]:
        """Tous les comptes liés (un membre peut en avoir plusieurs)."""
        return await self.db.fetchall("SELECT * FROM lol_accounts ORDER BY lower(display_name), lower(game_name), "
                                      "is_main DESC, linked_at")

    async def mains(self) -> list[dict[str, Any]]:
        return await self.db.fetchall("SELECT * FROM lol_accounts WHERE is_main = 1 "
                                      "ORDER BY lower(display_name), lower(game_name)")

    async def count(self) -> int:
        """Nombre de membres liés."""
        row = await self.db.fetchone("SELECT COUNT(DISTINCT user_id) AS n FROM lol_accounts")
        return int(row["n"] or 0) if row else 0

    async def count_accounts(self, user_id: Any = None) -> int:
        if user_id is None:
            row = await self.db.fetchone("SELECT COUNT(*) AS n FROM lol_accounts")
        else:
            row = await self.db.fetchone("SELECT COUNT(*) AS n FROM lol_accounts WHERE user_id = ?", (str(user_id),))
        return int(row["n"] or 0) if row else 0

    async def count_notify(self) -> int:
        """Comptes suivis pour les récaps (budget de requêtes : un contrôle par compte)."""
        row = await self.db.fetchone("SELECT COUNT(*) AS n FROM lol_accounts WHERE notify = 1")
        return int(row["n"] or 0) if row else 0

    async def upsert(self, user_id: Any, **fields: Any) -> None:
        """Crée ou met à jour un compte (clé : puuid). Le premier compte d'un membre est principal."""
        fields = {k: v for k, v in fields.items() if k in ACCOUNT_FIELDS}
        uid = str(user_id)
        puuid = fields.get("puuid")
        existing = await self.by_puuid(puuid) if puuid else await self.get(uid)
        if existing is not None:
            if existing["user_id"] != uid:
                raise ValueError(_("compte déjà lié à un autre membre"))
            fields.pop("is_main", None)
            await self.update_account(existing["puuid"], **{k: v for k, v in fields.items() if k != "puuid"})
            return
        if not puuid:
            raise ValueError("puuid obligatoire")  # i18n: ok
        main = await self.get(uid)
        if main is not None:  # le nouveau compte reprend les réglages du membre
            for k in MEMBER_FIELDS:
                fields.setdefault(k, main.get(k))
        fields.setdefault("notify", 1)  # récaps actifs par défaut (le membre peut les couper)
        fields["is_main"] = 0 if main is not None else 1
        fields["user_id"] = uid
        fields.setdefault("linked_at", 0.0)
        cols = list(fields)
        await self.db.execute(
            f"INSERT INTO lol_accounts({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
            tuple(fields[c] for c in cols))

    async def update_account(self, puuid: str, **fields: Any) -> None:
        fields = {k: v for k, v in fields.items() if k in ACCOUNT_FIELDS and k not in ("puuid", "is_main")}
        if not fields:
            return
        sets = ", ".join(f"{k} = ?" for k in fields)
        await self.db.execute(f"UPDATE lol_accounts SET {sets} WHERE puuid = ?", (*fields.values(), puuid))

    async def update(self, user_id: Any, **fields: Any) -> None:
        """Champs du membre (récaps, postes, pseudo) : tous ses comptes ; les autres : son compte principal."""
        fields = {k: v for k, v in fields.items() if k in ACCOUNT_FIELDS and k not in ("puuid", "is_main")}
        if not fields:
            return
        member = {k: v for k, v in fields.items() if k in MEMBER_FIELDS}
        if member:
            sets = ", ".join(f"{k} = ?" for k in member)
            await self.db.execute(f"UPDATE lol_accounts SET {sets} WHERE user_id = ?", (*member.values(), str(user_id)))
        rest = {k: v for k, v in fields.items() if k not in MEMBER_FIELDS}
        main = await self.get(user_id)
        if rest and main:
            await self.update_account(main["puuid"], **rest)

    async def set_main(self, user_id: Any, puuid: str) -> bool:
        row = await self.by_puuid(puuid)
        if not row or row["user_id"] != str(user_id):
            return False
        await self.db.execute("UPDATE lol_accounts SET is_main = CASE WHEN puuid = ? THEN 1 ELSE 0 END "
                              "WHERE user_id = ?", (puuid, str(user_id)))
        return True

    async def puuid_columns(self) -> list[tuple[str, str]]:
        """(table, colonne) de toutes les colonnes « puuid » des tables lol_* (copies de migration exclues)."""
        out = []
        for t in await self.db.fetchall("SELECT name FROM sqlite_master WHERE type = 'table' AND name LIKE 'lol\\_%' "
                                        "ESCAPE '\\'"):
            name = t["name"]
            if name.endswith(("_v1", "_old")):
                continue
            for c in await self.db.fetchall(f'PRAGMA table_info("{name}")'):
                if c["name"] == "puuid":
                    out.append((name, "puuid"))
        return out

    async def migrate_puuid(self, old: str, new: str) -> dict[str, int]:
        """Remplace un puuid par un autre dans TOUTES les tables liées, en une transaction atomique (tout ou rien).

        Un conflit de clé (lignes déjà présentes sous le nouveau puuid) garde la ligne du nouveau puuid ; les lignes
        de l'ancien puuid restantes sont alors des doublons. Lève ValueError (puuid illisible) ou l'erreur SQLite
        (la transaction est annulée, rien n'est modifié)."""
        ok = re.compile(r"^[A-Za-z0-9_\-]{3,200}$")
        if not (ok.match(old) and ok.match(new)):
            raise ValueError("puuid illisible")
        if old == new:
            return {}
        cols = await self.puuid_columns()
        stmts, counts = [], {}
        for table, col in cols:
            stmts.append(f'UPDATE OR IGNORE "{table}" SET {col} = \'{new}\' WHERE {col} = \'{old}\';')
            stmts.append(f'DELETE FROM "{table}" WHERE {col} = \'{old}\';')
            r = await self.db.fetchone(f'SELECT COUNT(*) AS n FROM "{table}" WHERE {col} = ?', (old,))
            counts[table] = int(r["n"] or 0)
        conn = self.db.conn
        try:
            await conn.executescript("BEGIN IMMEDIATE;\n" + "\n".join(stmts) + "\nCOMMIT;")
        except Exception:
            try:
                await conn.rollback()
            except Exception:  # noqa: BLE001
                pass
            raise
        return {t: n for t, n in counts.items() if n}

    async def delete_account(self, puuid: str) -> dict[str, Any] | None:
        """Retire un compte ; si c'était le principal, le plus ancien des autres le devient. Renvoie le compte retiré."""
        row = await self.by_puuid(puuid)
        if not row:
            return None
        await self.db.execute("DELETE FROM lol_accounts WHERE puuid = ?", (puuid,))
        await self.db.execute("DELETE FROM lol_matches_seen WHERE puuid = ?", (puuid,))
        await self.db.execute("DELETE FROM lol_riot_challenges WHERE puuid = ?", (puuid,))
        if row.get("is_main"):
            rest = await self.accounts(row["user_id"])
            if rest:
                await self.db.execute("UPDATE lol_accounts SET is_main = 1 WHERE puuid = ?", (rest[0]["puuid"],))
        return row

    async def delete(self, user_id: Any) -> bool:
        """Retire tous les comptes d'un membre."""
        if not await self.get(user_id):
            return False
        await self.db.execute("DELETE FROM lol_accounts WHERE user_id = ?", (str(user_id),))
        await self.db.execute("DELETE FROM lol_matches_seen WHERE user_id = ?", (str(user_id),))
        return True

    async def due(self, before_ts: float, limit: int = 3) -> list[dict[str, Any]]:
        """Comptes à contrôler (tourniquet : les plus anciennement contrôlés d'abord, tous comptes confondus)."""
        return await self.db.fetchall(
            "SELECT * FROM lol_accounts WHERE relink = 0 AND (last_checked_at IS NULL OR last_checked_at <= ?) "
            "ORDER BY COALESCE(last_checked_at, 0), is_main DESC LIMIT ?", (before_ts, limit))

    # --- parties ---------------------------------------------------------------------------------
    async def get_match(self, match_id: str) -> dict[str, Any] | None:
        row = await self.db.fetchone("SELECT data FROM lol_matches WHERE match_id = ?", (match_id,))
        if not row:
            return None
        try:
            return json.loads(row["data"])
        except ValueError:
            return None

    async def has_match(self, match_id: str) -> bool:
        """La partie terminée est-elle déjà en base ? (sans lire ni décoder ses données)"""
        return await self.db.fetchone("SELECT 1 AS x FROM lol_matches WHERE match_id = ?", (match_id,)) is not None

    async def get_full(self, match_id: str) -> dict[str, Any] | None:
        row = await self.db.fetchone("SELECT data FROM lol_match_full WHERE match_id = ?", (match_id,))
        if not row:
            return None
        try:
            return json.loads(row["data"])
        except ValueError:
            return None

    async def full_many(self, match_ids: list[str]) -> list[dict[str, Any]]:
        """Parties détaillées stockées pour ces identifiants (lecture seule, par paquets ; aucune requête Riot)."""
        out: list[dict[str, Any]] = []
        for i in range(0, len(match_ids), 400):
            chunk = match_ids[i:i + 400]
            q = ",".join("?" * len(chunk))
            for row in await self.db.fetchall(f"SELECT data FROM lol_match_full WHERE match_id IN ({q})", tuple(chunk)):
                try:
                    out.append(json.loads(row["data"]))
                except ValueError:
                    continue
        return out

    async def save_full(self, match_id: str, data: dict[str, Any], now: float) -> None:
        await self.db.execute("INSERT OR REPLACE INTO lol_match_full(match_id, data, fetched_at) VALUES (?,?,?)",
                              (match_id, json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str), now))

    async def get_ranks(self, puuids: list[str], queue: str = "solo") -> dict[str, dict[str, Any]]:
        """Rangs en cache (même périmés) des joueurs hors communauté ; tier vide = non classé."""
        puuids = [p for p in dict.fromkeys(puuids) if p][:50]
        if not puuids:
            return {}
        marks = ",".join("?" * len(puuids))
        rows = await self.db.fetchall(
            f"SELECT puuid, tier, division, lp, wins, losses, fetched_at FROM lol_rank_cache "
            f"WHERE queue = ? AND puuid IN ({marks})", (queue, *puuids))
        return {r["puuid"]: dict(r) for r in rows}

    async def save_rank(self, puuid: str, tier: str, division: str, lp: int, wins: int, losses: int, now: float,
                        queue: str = "solo") -> None:
        await self.db.execute(
            "INSERT OR REPLACE INTO lol_rank_cache(puuid, queue, tier, division, lp, wins, losses, fetched_at) "
            "VALUES (?,?,?,?,?,?,?,?)", (puuid, queue, tier or "", division or "", int(lp or 0), int(wins or 0),
                                         int(losses or 0), now))

    async def live_rows(self) -> list[dict[str, Any]]:
        """Instantanés des parties en cours (cache persistant du suivi), du plus récemment vu au plus ancien."""
        out = []
        for r in await self.db.fetchall("SELECT game_id, data FROM lol_live_cache ORDER BY seen_at DESC"):
            try:
                out.append(json.loads(r["data"]))
            except ValueError:
                continue
        return out

    async def live_save(self, game_id: str, data: dict[str, Any], seen_at: float) -> None:
        await self.db.execute("INSERT OR REPLACE INTO lol_live_cache(game_id, data, seen_at) VALUES (?,?,?)",
                              (game_id, json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str), seen_at))

    async def live_delete(self, game_id: str) -> None:
        await self.db.execute("DELETE FROM lol_live_cache WHERE game_id = ?", (game_id,))

    # --- prédictions d'avant-partie mesurées (predictions.py) ------------------------------------------------
    async def pred_upsert(self, rec: dict[str, Any]) -> None:
        """Une ligne par partie ; mise à jour seulement tant que la partie n'est pas jugée."""
        await self.db.execute(
            "INSERT INTO lol_predictions(game_id, blue_pct, red_pct, known, total, formula, blue, red, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(game_id) DO UPDATE SET blue_pct = excluded.blue_pct, "
            "red_pct = excluded.red_pct, known = excluded.known, total = excluded.total, formula = excluded.formula, "
            "blue = excluded.blue, red = excluded.red, updated_at = excluded.updated_at WHERE lol_predictions.resolved_at IS NULL",
            (rec["game_id"], rec["blue_pct"], rec["red_pct"], rec["known"], rec["total"], rec["formula"],
             json.dumps(rec["blue"], separators=(",", ":"), default=str), json.dumps(rec["red"], separators=(",", ":"), default=str),
             rec["ts"], rec["ts"]))

    async def pred_pending(self) -> list[dict[str, Any]]:
        return [dict(r) for r in await self.db.fetchall(
            "SELECT game_id, blue_pct, red_pct FROM lol_predictions WHERE resolved_at IS NULL ORDER BY created_at LIMIT 500")]

    async def pred_resolve(self, game_id: str, winner: str, correct: int | None, now: float) -> None:
        await self.db.execute("UPDATE lol_predictions SET winner = ?, correct = ?, resolved_at = ? "
                              "WHERE game_id = ? AND resolved_at IS NULL", (winner, correct, now, game_id))

    async def pred_rows(self) -> list[dict[str, Any]]:
        return [dict(r) for r in await self.db.fetchall(
            "SELECT game_id, blue_pct, red_pct, known, total, formula, created_at, winner, correct, resolved_at "
            "FROM lol_predictions ORDER BY created_at")]

    async def get_timeline(self, match_id: str) -> dict[str, Any] | None:
        row = await self.db.fetchone("SELECT data FROM lol_match_timeline WHERE match_id = ?", (match_id,))
        if not row:
            return None
        try:
            return json.loads(row["data"])
        except ValueError:
            return None

    async def timelines_many(self, match_ids: list[str]) -> dict[str, dict[str, Any]]:
        """Chronologies compactées déjà en cache (aucun appel Riot), par match_id."""
        out: dict[str, dict[str, Any]] = {}
        for i in range(0, len(match_ids), 500):
            chunk = match_ids[i:i + 500]
            rows = await self.db.fetchall(
                f"SELECT match_id, data FROM lol_match_timeline WHERE match_id IN ({','.join('?' * len(chunk))})", tuple(chunk))
            for r in rows:
                try:
                    out[r["match_id"]] = json.loads(r["data"])
                except ValueError:
                    continue
        return out

    async def lane_rows(self, puuid: str, n: int = 20) -> list[dict[str, Any]]:
        """Phase de lane des ``n`` dernières parties d'un compte, depuis le cache seul. Compte ou membre masqué
        (mêmes règles que les statistiques publiques) ou inconnu : liste vide."""
        from . import analytics
        acc = await self.by_puuid(puuid)
        if not acc or puuid in await self.hidden_puuids() or acc["user_id"] in await self.hidden_ids():
            return []
        n = max(1, min(int(n), 100))
        rows = await self.db.fetchall(
            "SELECT m.data FROM lol_matches_seen s JOIN lol_matches m ON m.match_id = s.match_id "
            "WHERE s.puuid = ? ORDER BY m.game_end DESC LIMIT ?", (puuid, n))
        matches = []
        for r in rows:
            try:
                matches.append(json.loads(r["data"]))
            except ValueError:
                continue
        ids = [(m.get("metadata") or {}).get("matchId") or "" for m in matches]
        return analytics.build_lane_rows(puuid, matches, await self.timelines_many([i for i in ids if i]), n)

    async def heat_inputs(self, puuid: str, n: int = 20) -> dict[str, Any]:
        """Morts et balises d'un compte sur ses ``n`` dernières parties, depuis les chronologies en cache seules (aucun
        appel Riot). Compte ou membre masqué ou inconnu : agrégat vide. ``recent`` = parties examinées."""
        from . import heat
        acc = await self.by_puuid(puuid)
        if not acc or puuid in await self.hidden_puuids() or acc["user_id"] in await self.hidden_ids():
            return dict(heat.aggregate([]), recent=0)
        n = max(1, min(int(n), 100))
        matches, tls = await self._recent_inputs(puuid, n)
        games = []
        for m in matches:
            mid = (m.get("metadata") or {}).get("matchId") or ""
            games.append(heat.game_points(tls.get(mid), (m.get("info") or {}).get("participants") or [], puuid))
        return dict(heat.aggregate(games), recent=len(matches))

    async def _recent_inputs(self, puuid: str, n: int) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
        """Parties brutes et chronologies en cache des ``n`` dernières parties d'un compte (aucun appel Riot)."""
        rows = await self.db.fetchall(
            "SELECT m.data FROM lol_matches_seen s JOIN lol_matches m ON m.match_id = s.match_id "
            "WHERE s.puuid = ? ORDER BY m.game_end DESC LIMIT ?", (puuid, n))
        matches = []
        for r in rows:
            try:
                matches.append(json.loads(r["data"]))
            except ValueError:
                continue
        ids = [(m.get("metadata") or {}).get("matchId") or "" for m in matches]
        # la version réduite (lol_matches) n'a ni objectifs ni dégâts aux objectifs : le détail complet, quand il est
        # en cache, les apporte (même identifiant, mêmes champs de base)
        fulls = {(f.get("metadata") or {}).get("matchId"): f for f in await self.full_many([i for i in ids if i])
                 if (f.get("info") or {}).get("participants")}
        matches = [fulls.get(i) or m for i, m in zip(ids, matches)]
        return matches, await self.timelines_many([i for i in ids if i])

    async def profile(self, puuid: str, n: int = 10) -> dict[str, Any] | None:
        """Profil à 8 axes d'un compte sur ses ``n`` dernières parties (défaut 10, max 20), depuis le cache seul.
        Compte ou membre masqué (mêmes règles que ``lane_rows``) ou inconnu : None. La référence communauté n'utilise
        que les comptes principaux visibles des autres membres."""
        from . import analytics, profile as prof
        acc = await self.by_puuid(puuid)
        hidden_p, hidden_u = await self.hidden_puuids(), await self.hidden_ids()
        if not acc or puuid in hidden_p or acc["user_id"] in hidden_u:
            return None
        n = max(1, min(int(n), prof.MAX_N))

        async def games_of(pu: str) -> list[dict[str, Any]]:
            matches, tls = await self._recent_inputs(pu, n)
            return prof.extract_games(matches, pu, analytics.build_lane_rows(pu, matches, tls, n), n)
        mine = await games_of(puuid)
        others = [await games_of(a["puuid"]) for a in await self.mains()
                  if a["user_id"] != acc["user_id"] and a["puuid"] not in hidden_p and a["user_id"] not in hidden_u]
        role = prof._main_role(mine)[0]
        peers = [prof.member_axis_scores(g) for g in others if len(g) >= prof.MIN_GAMES]
        return prof.build_profile(mine, requested=n, community=prof.community_reference(others, role),
                                  rank=prof.rank_info(acc), peers=peers)

    # --- page Analyse : une seule lecture des parties, aucune requête Riot ---------------------------------------
    async def _hidden_account(self, puuid: str) -> dict[str, Any] | None:
        """Compte visible (ni compte ni membre masqué) ou None : même règle que ``profile`` et ``lane_rows``."""
        acc = await self.by_puuid(puuid)
        if not acc or puuid in await self.hidden_puuids() or acc["user_id"] in await self.hidden_ids():
            return None
        return acc

    async def _recent_filtered(self, puuid: str, limit: int, queue: str = "all",
                               champion: str = "") -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
        """Parties brutes (détail complet fusionné quand il existe) et chronologies en cache d'un compte, filtrées par file
        (en SQL) et champion, les plus récentes d'abord. Avec un champion, 150 parties au plus sont examinées."""
        from . import analytics, profile as prof
        ids = prof.QUEUE_IDS.get(queue)
        sql = "SELECT m.data FROM lol_matches_seen s JOIN lol_matches m ON m.match_id = s.match_id WHERE s.puuid = ?"
        args: list[Any] = [puuid]
        if ids:
            sql += f" AND m.queue_id IN ({','.join('?' * len(ids))})"
            args += list(ids)
        args.append(150 if champion else limit)
        matches = []
        for r in await self.db.fetchall(sql + " ORDER BY m.game_end DESC LIMIT ?", tuple(args)):
            try:
                matches.append(json.loads(r["data"]))
            except ValueError:
                continue
        matches = prof.filter_matches(matches, puuid, queue, champion)[:limit]
        matches.sort(key=lambda m: analytics._i((m.get("info") or {}).get("gameEndTimestamp")), reverse=True)
        ids_ = [(m.get("metadata") or {}).get("matchId") or "" for m in matches]
        fulls = {(f.get("metadata") or {}).get("matchId"): f for f in await self.full_many([i for i in ids_ if i])
                 if (f.get("info") or {}).get("participants")}
        return [fulls.get(i) or m for i, m in zip(ids_, matches)], await self.timelines_many([i for i in ids_ if i])

    async def _member_sig(self, puuid: str) -> tuple:
        r = await self.db.fetchone("SELECT COUNT(*) AS c, MAX(m.game_end) AS e FROM lol_matches_seen s "
                                   "JOIN lol_matches m ON m.match_id = s.match_id WHERE s.puuid = ?", (puuid,))
        g = await self.db.fetchone("SELECT (SELECT COUNT(*) FROM lol_match_timeline) AS t, "
                                   "(SELECT COUNT(*) FROM lol_match_full) AS f")
        return (r["c"], r["e"], g["t"], g["f"]) if r and g else ()

    async def analysis_member(self, puuid: str, n: int, queue: str = "all") -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
        """(parties extraites, notes d'axes face aux adversaires ou None sous MIN_GAMES) d'un compte, avec mémo court :
        la clé change dès qu'une partie, un détail ou une chronologie est ajouté. Sert de brique à la référence communauté,
        aux positions et à la comparaison. Ne vérifie PAS la visibilité : l'appelant filtre les comptes masqués."""
        import time
        from . import analytics, profile as prof
        sig = await self._member_sig(puuid)
        cache = self.db.__dict__.setdefault("_analysis_member_cache", {})  # Repo est recréé à chaque accès : le mémo vit sur la base
        key = (puuid, n, queue)
        hit = cache.get(key)
        if hit and hit[0] == sig and time.monotonic() - hit[1] < 300:
            return hit[2], hit[3]
        matches, tls = await self._recent_filtered(puuid, n, queue)
        games = prof.extract_games(matches, puuid, analytics.build_lane_rows(puuid, matches, tls, n), n)
        scores = prof.member_axis_scores(games) if len(games) >= prof.MIN_GAMES else None
        if len(cache) > 200:
            cache.clear()
        cache[key] = (sig, time.monotonic(), games, scores)
        return games, scores

    async def light_profile(self, puuid: str, n: int, queue: str = "all") -> dict[str, Any] | None:
        """Profil face aux adversaires seulement (comparaison, carte à partager) ; None si compte masqué ou inconnu."""
        from . import profile as prof
        acc = await self._hidden_account(puuid)
        if not acc:
            return None
        n = max(1, min(int(n), prof.MAX_N))
        games, _scores = await self.analysis_member(puuid, n, queue)
        return prof.build_profile(games, requested=n, rank=prof.rank_info(acc))

    async def analysis_data(self, puuid: str, n: int, queue: str = "all", champion: str = "") -> dict[str, Any] | None:
        """Tout ce que la page Analyse lit pour UN compte, en une seule lecture des parties (période actuelle et précédente,
        phase de lane, cartes de chaleur, builds). None si compte masqué ou inconnu."""
        from . import analytics, builds as bl, heat, profile as prof
        acc = await self._hidden_account(puuid)
        if not acc:
            return None
        hidden_p, hidden_u = await self.hidden_puuids(), await self.hidden_ids()
        n = max(1, min(int(n), prof.MAX_N))
        limit = max(2 * n, 40)
        matches, tls = await self._recent_filtered(puuid, limit, queue, champion)
        lane_all = analytics.build_lane_rows(puuid, matches, tls, limit)
        cur_m, prev_m = matches[:n], matches[n:2 * n]
        cur = prof.extract_games(cur_m, puuid, lane_all, n)
        prev = prof.extract_games(prev_m, puuid, lane_all, n)
        entries = [await self.analysis_member(a["puuid"], n, queue) for a in await self.mains()
                   if a["user_id"] != acc["user_id"] and a["puuid"] not in hidden_p and a["user_id"] not in hidden_u]
        others = [e[0] for e in entries]
        peers = [e[1] for e in entries if e[1] is not None]
        pf = prof.build_profile(cur, requested=n, community=prof.community_reference(others, prof._main_role(cur)[0]),
                                rank=prof.rank_info(acc), peers=peers)
        evo = prof.evolution(cur, prev, pf["radar"]["axes"] if pf["radar"] else None)
        pts = [heat.game_points(tls.get((m.get("metadata") or {}).get("matchId") or ""),
                                (m.get("info") or {}).get("participants") or [], puuid) for m in cur_m]
        return {"acc": acc, "profile": pf, "games": cur, "prev_games": prev, "evolution": evo, "lane_rows": lane_all[:n],
                "heat": dict(heat.aggregate(pts), recent=len(cur_m)), "build_games": bl.build_games(matches, tls, puuid),
                "matches": len(matches), "timelines": tls}

    async def builds(self, puuid: str, champions: list[str], n: int = 40) -> dict[str, dict[str, Any]]:
        """Ordre de sorts et d'achat le plus fréquent par champion (chronologies en cache, aucun appel Riot).
        Compte ou membre masqué, ou inconnu : dictionnaire vide."""
        from . import builds as bl
        acc = await self.by_puuid(puuid)
        if not acc or puuid in await self.hidden_puuids() or acc["user_id"] in await self.hidden_ids():
            return {}
        matches, tls = await self._recent_inputs(puuid, max(1, min(int(n), 100)))
        games = bl.build_games(matches, tls, puuid)
        return {c: bl.aggregate(games, c) for c in champions}

    async def community_skill_games(self, champion: str, n: int = 100) -> list[dict[str, Any]]:
        """Parties (avec chronologie en cache) de TOUS les comptes visibles sur ``champion`` (id Data Dragon), pour l'ordre
        de montée communautaire. Aucun puuid en sortie ; comptes et membres masqués exclus ; aucun appel Riot."""
        from . import builds as bl
        hidden_p, hidden_u = await self.hidden_puuids(), await self.hidden_ids()
        out: list[dict[str, Any]] = []
        for acc in await self.all():
            if acc["puuid"] in hidden_p or acc["user_id"] in hidden_u:
                continue
            rows = await self.db.fetchall(
                "SELECT m.data FROM lol_matches_seen s JOIN lol_matches m ON m.match_id = s.match_id "
                "WHERE s.puuid = ? ORDER BY m.game_end DESC LIMIT ?", (acc["puuid"], max(1, min(int(n), 200))))
            mine = []
            for r in rows:
                try:
                    m = json.loads(r["data"])
                except ValueError:
                    continue
                if any(p.get("puuid") == acc["puuid"] and p.get("championName") == champion
                       for p in (m.get("info") or {}).get("participants") or []):
                    mine.append(m)
            if mine:
                tls = await self.timelines_many([(m.get("metadata") or {}).get("matchId") or "" for m in mine])
                out += bl.build_games(mine, tls, acc["puuid"])
        return out

    # --- coach IA : bilans en cache (aucun puuid en clair : la portée est hachée) ----------------------------------
    async def ai_get(self, key: str) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM lol_ai_coach WHERE key = ?", (key,))

    async def ai_latest(self, scope: str) -> dict[str, Any] | None:
        """Bilan le plus récent d'un compte et de ses filtres (quelle que soit l'empreinte des faits)."""
        return await self.db.fetchone("SELECT * FROM lol_ai_coach WHERE scope = ? ORDER BY created_at DESC LIMIT 1", (scope,))

    async def ai_put(self, key: str, scope: str, fingerprint: str, text: str, model: str, duration_ms: int, now: float,
                     removed: int = 0, regens: int = 0) -> None:
        """``removed`` : phrases retirées du texte conservé ; ``regens`` : régénérations nécessaires (score de qualité)."""
        await self.db.execute(
            "INSERT INTO lol_ai_coach(key, scope, fingerprint, text, model, duration_ms, created_at, removed, regens) "
            "VALUES (?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(key) DO UPDATE SET text = excluded.text, model = excluded.model, "
            "duration_ms = excluded.duration_ms, created_at = excluded.created_at, removed = excluded.removed, "
            "regens = excluded.regens",
            (key, scope, fingerprint, text, model, int(duration_ms), now, int(removed), int(regens)))
        await self.db.execute("DELETE FROM lol_ai_coach WHERE created_at < ?", (now - 30 * 86400,))

    async def ai_quality(self, limit: int = 30) -> dict[str, Any]:
        """Qualité des derniers textes IA conservés : effectif, phrases retirées (moyenne) et textes régénérés."""
        rows = await self.db.fetchall("SELECT removed, regens FROM lol_ai_coach ORDER BY created_at DESC LIMIT ?", (limit,))
        n = len(rows)
        return {"n": n, "removed": sum(int(r["removed"] or 0) for r in rows),
                "regens": sum(int(r["regens"] or 0) for r in rows),
                "clean": sum(1 for r in rows if not (r["removed"] or r["regens"]))}

    async def mastery_row(self, puuid: str) -> dict[str, Any] | None:
        """Maîtrises en cache (réduites, triées par points) et date de chargement ; None si jamais chargées."""
        row = await self.db.fetchone("SELECT data, fetched_at FROM lol_mastery WHERE puuid = ?", (puuid,))
        if not row:
            return None
        try:
            parsed = json.loads(row["data"])
        except ValueError:
            return None
        if isinstance(parsed, dict):
            rows = parsed.get("rows") if isinstance(parsed.get("rows"), list) else []
            return {
                "rows": rows,
                "score": parsed.get("score"),
                "total_pts": parsed.get("total_pts"),
                "total_champs": parsed.get("total_champs"),
                "master_plus": parsed.get("master_plus"),
                "fetched_at": float(row["fetched_at"]),
            }
        return {"rows": parsed if isinstance(parsed, list) else [], "fetched_at": float(row["fetched_at"])}

    async def save_mastery(self, puuid: str, rows: list[dict[str, Any]], now: float,
                           *, meta: dict[str, Any] | None = None) -> None:
        payload: Any = {"rows": rows, **meta} if meta else rows
        await self.db.execute("INSERT OR REPLACE INTO lol_mastery(puuid, data, fetched_at) VALUES (?,?,?)",
                              (puuid, json.dumps(payload, separators=(",", ":"), default=str), now))

    async def mastery(self, puuid: str) -> dict[str, Any] | None:
        """Lecture publique des maîtrises : None pour un compte inconnu ou masqué (compte ou membre)."""
        acc = await self.by_puuid(puuid)
        if not acc or puuid in await self.hidden_puuids() or acc["user_id"] in await self.hidden_ids():
            return None
        return await self.mastery_row(puuid)

    async def riot_challenges_row(self, puuid: str) -> dict[str, Any] | None:
        row = await self.db.fetchone("SELECT data, fetched_at FROM lol_riot_challenges WHERE puuid = ?", (puuid,))
        if not row:
            return None
        try:
            return {"data": json.loads(row["data"]), "fetched_at": float(row["fetched_at"])}
        except ValueError:
            return None

    async def save_riot_challenges(self, puuid: str, data: dict[str, Any], now: float) -> None:
        await self.db.execute("INSERT OR REPLACE INTO lol_riot_challenges(puuid, data, fetched_at) VALUES (?,?,?)",
                              (puuid, json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str), now))

    async def riot_challenges(self, puuid: str) -> dict[str, Any] | None:
        """Défis Riot publics : None pour un compte inconnu ou masqué (compte ou membre)."""
        acc = await self.by_puuid(puuid)
        if not acc or puuid in await self.hidden_puuids() or acc["user_id"] in await self.hidden_ids():
            return None
        return await self.riot_challenges_row(puuid)

    async def riot_challenge_configs(self, platform: str) -> dict[str, Any] | None:
        row = await self.db.fetchone("SELECT data, fetched_at FROM lol_riot_challenge_configs WHERE platform = ?", (platform,))
        if not row:
            return None
        try:
            return {"configs": json.loads(row["data"]), "fetched_at": float(row["fetched_at"])}
        except ValueError:
            return None

    async def save_riot_challenge_configs(self, platform: str, configs: dict[str, Any], now: float) -> None:
        await self.db.execute("INSERT OR REPLACE INTO lol_riot_challenge_configs(platform, data, fetched_at) VALUES (?,?,?)",
                              (platform, json.dumps(configs, ensure_ascii=False, separators=(",", ":"), default=str), now))

    async def save_timeline(self, match_id: str, data: dict[str, Any], now: float) -> None:
        await self.db.execute("INSERT OR REPLACE INTO lol_match_timeline(match_id, data, fetched_at) VALUES (?,?,?)",
                              (match_id, json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str), now))

    async def save_match(self, match_id: str, data: dict[str, Any], game_end: float, now: float,
                         *, complete: bool = False) -> None:
        """Enregistre (ou remplace) une partie ; complete = données à jour (pas à recharger)."""
        await self.db.execute(
            "INSERT OR REPLACE INTO lol_matches(match_id, data, queue_id, game_end, fetched_at, refetched_at) "
            "VALUES (?,?,?,?,?,?)",
            (match_id, json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str),
             (data.get("info") or {}).get("queueId"), game_end, now, now if complete else None),
        )

    async def update_match(self, match_id: str, data: dict[str, Any], game_end: float, now: float) -> None:
        """Remplace les données d'une partie déjà enregistrée (jamais de nouvelle ligne) et la marque rechargée."""
        await self.db.execute(
            "UPDATE lol_matches SET data = ?, queue_id = ?, game_end = ?, refetched_at = ? WHERE match_id = ?",
            (json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str), (data.get("info") or {}).get("queueId"),
             game_end, now, match_id))

    async def seen(self, user_id: Any, match_ids: list[str], puuid: str | None = None) -> set[str]:
        if not match_ids:
            return set()
        q = ",".join("?" for _ in match_ids)
        col, key = ("puuid", puuid) if puuid else ("user_id", str(user_id))
        rows = await self.db.fetchall(
            f"SELECT match_id FROM lol_matches_seen WHERE {col} = ? AND match_id IN ({q})", (key, *match_ids))
        return {r["match_id"] for r in rows}

    async def mark_seen(self, user_id: Any, match_ids: list[str], now: float, puuid: str | None = None) -> None:
        if puuid is None:
            main = await self.get(user_id)
            puuid = main["puuid"] if main else ""
        for mid in match_ids:
            await self.db.execute(
                "INSERT OR IGNORE INTO lol_matches_seen(match_id, user_id, seen_at, puuid) VALUES (?,?,?,?)",
                (mid, str(user_id), now, puuid))

    async def is_posted(self, match_id: str) -> bool:
        return await self.db.fetchone("SELECT 1 AS x FROM lol_posts WHERE match_id = ?", (match_id,)) is not None

    async def record_post(self, match_id: str, kind: str, players: list[str], now: float, *,
                          message_id: Any = None, channel_id: Any = None, status: str = "ok") -> bool:
        """Réserve la publication (anti-doublon). Renvoie False si elle existait déjà."""
        if await self.is_posted(match_id):
            return False
        await self.db.execute(
            "INSERT OR IGNORE INTO lol_posts(match_id, kind, message_id, channel_id, players, posted_at, status) "
            "VALUES (?,?,?,?,?,?,?)",
            (match_id, kind, str(message_id) if message_id else None, str(channel_id) if channel_id else None,
             ",".join(players), now, status))
        return True

    async def get_post(self, match_id: str) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM lol_posts WHERE match_id = ?", (match_id,))

    async def update_post(self, match_id: str, **fields: Any) -> None:
        allowed = {k: v for k, v in fields.items() if k in ("message_id", "channel_id", "status", "players")}
        if allowed:
            sets = ", ".join(f"{k} = ?" for k in allowed)
            await self.db.execute(f"UPDATE lol_posts SET {sets} WHERE match_id = ?", (*allowed.values(), match_id))

    async def recent_posts(self, limit: int = 10) -> list[dict[str, Any]]:
        return await self.db.fetchall(
            "SELECT p.*, m.data FROM lol_posts p LEFT JOIN lol_matches m ON m.match_id = p.match_id "
            "WHERE p.kind = 'recap' ORDER BY p.posted_at DESC LIMIT ?", (limit,))

    async def recent_tracked(self, limit: int = 10) -> list[dict[str, Any]]:
        """Dernières parties suivies (vues par le suivi et présentes en base), avec le compte joué."""
        return await self.db.fetchall(
            "SELECT s.match_id, s.user_id, s.seen_at, m.data, m.game_end, a.puuid, a.display_name, a.game_name, "
            "a.tag_line, a.label, a.is_main, p.status AS post_status FROM lol_matches_seen s "
            "JOIN lol_matches m ON m.match_id = s.match_id "
            "JOIN lol_accounts a ON a.puuid = s.puuid LEFT JOIN lol_posts p ON p.match_id = s.match_id "
            "ORDER BY m.game_end DESC LIMIT ?", (limit,))

    async def matches_since(self, since_ts: float) -> list[dict[str, Any]]:
        """(user_id, puuid, données) des parties des comptes liés terminées depuis since_ts, par ordre chronologique."""
        return await self.db.fetchall(
            "SELECT s.user_id, a.puuid, m.data, m.game_end FROM lol_matches_seen s "
            "JOIN lol_matches m ON m.match_id = s.match_id JOIN lol_accounts a ON a.puuid = s.puuid "
            "WHERE m.game_end >= ? ORDER BY m.game_end", (since_ts,))

    async def count_matches_since(self, since_ts: float) -> int:
        row = await self.db.fetchone("SELECT COUNT(*) AS n FROM lol_matches WHERE game_end >= ?", (since_ts,))
        return int(row["n"] or 0) if row else 0

    async def member_history(self, user_id: Any, before_ts: float, exclude: str = "",
                             limit: int = 15, *, main_only: bool = False) -> list[dict[str, Any]]:
        """Parties enregistrées d'un membre (tous ses comptes) terminées avant before_ts, ordre chronologique."""
        extra = "AND a.is_main = 1 " if main_only else ""
        rows = await self.db.fetchall(
            "SELECT m.match_id, m.data, m.game_end, a.puuid FROM lol_matches_seen s "
            "JOIN lol_matches m ON m.match_id = s.match_id JOIN lol_accounts a ON a.puuid = s.puuid "
            f"WHERE s.user_id = ? AND m.game_end < ? AND m.match_id != ? {extra}ORDER BY m.game_end DESC LIMIT ?",
            (str(user_id), before_ts, exclude, limit))
        return list(reversed(rows))

    # --- exploits --------------------------------------------------------------------------------
    async def add_feat(self, user_id: Any, match_id: str, feat: str, ts: float, detail: str = "",
                       puuid: str = "") -> bool:
        """Enregistre un exploit (anti-doublon). Renvoie False s'il existait déjà."""
        if await self.db.fetchone("SELECT 1 AS x FROM lol_feats WHERE user_id = ? AND match_id = ? AND feat = ?",
                                  (str(user_id), match_id, feat)):
            return False
        if not puuid:
            main = await self.get(user_id)
            puuid = main["puuid"] if main else ""
        await self.db.execute("INSERT OR IGNORE INTO lol_feats(user_id, match_id, feat, ts, detail, puuid) "
                              "VALUES (?,?,?,?,?,?)", (str(user_id), match_id, feat, ts, detail[:200], puuid))
        return True

    async def recent_feats(self, user_id: Any = None, limit: int = 10, *, puuid: str | None = None) -> list[dict[str, Any]]:
        where, args = [], []
        if user_id is not None:
            where.append("f.user_id = ?")
            args.append(str(user_id))
        if puuid:
            where.append("f.puuid = ?")
            args.append(puuid)
        clause = ("WHERE " + " AND ".join(where)) if where else ""
        return await self.db.fetchall(
            "SELECT f.*, a.display_name, a.game_name FROM lol_feats f "
            f"LEFT JOIN lol_accounts a ON a.user_id = f.user_id AND a.is_main = 1 {clause} "
            "ORDER BY f.ts DESC LIMIT ?", (*args, limit))

    async def feat_counts(self, user_id: Any = None, puuid: str | None = None) -> dict[str, int]:
        where, args = [], []
        if user_id is not None:
            where.append("user_id = ?")
            args.append(str(user_id))
        if puuid:
            where.append("puuid = ?")
            args.append(puuid)
        clause = ("WHERE " + " AND ".join(where)) if where else ""
        rows = await self.db.fetchall(f"SELECT feat, COUNT(*) AS n FROM lol_feats {clause} GROUP BY feat", tuple(args))
        return {r["feat"]: int(r["n"]) for r in rows}

    async def feat_counts_by_member(self, feats: tuple[str, ...]) -> list[dict[str, Any]]:
        q = ",".join("?" for _ in feats)
        return await self.db.fetchall(
            f"SELECT user_id, feat, COUNT(*) AS n FROM lol_feats WHERE feat IN ({q}) GROUP BY user_id, feat", feats)

    # --- site communautaire ----------------------------------------------------------------------
    async def hidden_ids(self) -> set[str]:
        rows = await self.db.fetchall("SELECT user_id FROM lol_privacy WHERE hidden = 1")
        return {r["user_id"] for r in rows}

    async def set_hidden(self, user_id: Any, hidden: bool) -> None:
        await self.db.execute("INSERT INTO lol_privacy(user_id, hidden) VALUES (?, ?) "
                              "ON CONFLICT(user_id) DO UPDATE SET hidden = excluded.hidden",
                              (str(user_id), 1 if hidden else 0))

    async def hidden_puuids(self) -> set[str]:
        rows = await self.db.fetchall("SELECT puuid FROM lol_accounts WHERE hidden = 1")
        return {r["puuid"] for r in rows}

    async def add_slug_alias(self, slug: str, user_id: Any, puuid: str) -> None:
        await self.db.execute("INSERT OR REPLACE INTO lol_slug_alias(slug, user_id, puuid) VALUES (?,?,?)",
                              (slug, str(user_id), puuid))

    async def slug_alias(self, slug: str) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM lol_slug_alias WHERE slug = ?", (slug,))

    async def all_games(self, limit: int = 3000) -> list[dict[str, Any]]:
        """Parties en base des comptes liés (les plus récentes d'abord), avec user_id et puuid du compte joué."""
        return await self.db.fetchall(
            "SELECT s.user_id, a.puuid, m.match_id, m.data, m.game_end FROM lol_matches_seen s "
            "JOIN lol_matches m ON m.match_id = s.match_id JOIN lol_accounts a ON a.puuid = s.puuid "
            "ORDER BY m.game_end DESC LIMIT ?", (limit,))

    async def backfill_rows(self, limit: int = 3000) -> list[dict[str, Any]]:
        """Parties des membres VISIBLES (ni membre masqué, ni compte masqué), la plus récente d'abord, avec leur plateforme
        et la présence du détail complet / de la chronologie. Lecture seule, aucun appel Riot."""
        rows = await self.db.fetchall(
            "SELECT m.match_id AS match_id, MAX(m.game_end) AS game_end, MIN(a.platform) AS platform, "
            "MAX(f.match_id IS NOT NULL) AS has_full, MAX(t.match_id IS NOT NULL) AS has_tl, "
            "MAX(f.match_id IS NOT NULL AND CASE WHEN json_valid(f.data) THEN COALESCE(json_extract(f.data, '$.v'), 1) "
            "ELSE 1 END >= ?) AS fine, "
            "MAX(t.match_id IS NOT NULL AND (CASE WHEN json_valid(t.data) THEN COALESCE(json_extract(t.data, '$.tv'), 1) "
            "ELSE 1 END >= ? OR (json_valid(t.data) AND json_extract(t.data, '$.empty') IS NOT NULL))) AS tl_pos "
            "FROM lol_matches_seen s JOIN lol_matches m ON m.match_id = s.match_id "
            "JOIN lol_accounts a ON a.puuid = s.puuid "
            "LEFT JOIN lol_match_full f ON f.match_id = m.match_id "
            "LEFT JOIN lol_match_timeline t ON t.match_id = m.match_id "
            "WHERE a.hidden = 0 AND s.user_id NOT IN (SELECT user_id FROM lol_privacy WHERE hidden = 1) "
            "GROUP BY m.match_id ORDER BY game_end DESC LIMIT ?", (FULL_VERSION, TL_VERSION, limit))
        return [{"match_id": r["match_id"], "game_end": r["game_end"], "platform": r["platform"],
                 "has_full": bool(r["has_full"]), "has_tl": bool(r["has_tl"]), "fine": bool(r["fine"]),
                 "tl_pos": bool(r["tl_pos"])} for r in rows]

    async def count_matches(self) -> int:
        row = await self.db.fetchone("SELECT COUNT(DISTINCT s.match_id) AS n FROM lol_matches_seen s "
                                     "JOIN lol_accounts a ON a.puuid = s.puuid")
        return int(row["n"] or 0) if row else 0

    # --- rechargement de l'historique -------------------------------------------------------------
    async def reload_targets(self, user_id: Any = None) -> list[dict[str, Any]]:
        """Parties enregistrées à recharger (jamais rechargées), la plus récente d'abord, avec la plateforme."""
        where, args = ("AND s.user_id = ?", (str(user_id),)) if user_id is not None else ("", ())
        return await self.db.fetchall(
            "SELECT s.match_id, MIN(a.platform) AS platform, MIN(a.user_id) AS user_id FROM lol_matches_seen s "
            "JOIN lol_matches m ON m.match_id = s.match_id JOIN lol_accounts a ON a.puuid = s.puuid "
            f"WHERE m.refetched_at IS NULL {where} GROUP BY s.match_id ORDER BY MAX(m.game_end) DESC", args)

    async def reload_counts(self, user_id: Any = None) -> tuple[int, int]:
        """(parties à recharger au total, déjà rechargées)."""
        where, args = ("WHERE s.user_id = ?", (str(user_id),)) if user_id is not None else ("", ())
        row = await self.db.fetchone(
            "SELECT COUNT(*) AS n, SUM(CASE WHEN refetched_at IS NOT NULL THEN 1 ELSE 0 END) AS done FROM ("
            "SELECT DISTINCT s.match_id AS match_id, m.refetched_at AS refetched_at FROM lol_matches_seen s "
            f"JOIN lol_matches m ON m.match_id = s.match_id JOIN lol_accounts a ON a.puuid = s.puuid {where})", args)
        return (int(row["n"] or 0), int(row["done"] or 0)) if row else (0, 0)

    async def reset_reload(self, user_id: Any = None) -> None:
        """Remet les parties à recharger (nouveau rechargement complet)."""
        if user_id is None:
            await self.db.execute("UPDATE lol_matches SET refetched_at = NULL")
        else:
            await self.db.execute("UPDATE lol_matches SET refetched_at = NULL WHERE match_id IN "
                                  "(SELECT match_id FROM lol_matches_seen WHERE user_id = ?)", (str(user_id),))

    # --- progression du rang ---------------------------------------------------------------------
    async def add_rank_point(self, user_id: Any, day: str, p: dict[str, Any], puuid: str | None = None) -> None:
        """Un point par jour, par compte et par file : le dernier de la journée remplace les précédents."""
        if puuid is None:
            main = await self.get(user_id)
            puuid = main["puuid"] if main else ""
        await self.db.execute(
            "INSERT OR REPLACE INTO lol_rank_history(user_id, date, queue, tier, division, lp, wins, losses, puuid) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (str(user_id), day, p["queue"], p["tier"], p.get("division"), p.get("lp"), p.get("wins"), p.get("losses"),
             puuid))

    async def rank_history(self, user_id: Any = None, since: str = "", *, puuid: str | None = None,
                           all_accounts: bool = False) -> list[dict[str, Any]]:
        """Points de rang. Par défaut : le compte principal du membre (ou de chaque membre) ;
        puuid = un compte précis ; all_accounts = tous les comptes du membre."""
        where, args = "", []
        if puuid:
            where, args = "AND puuid = ?", [puuid]
        elif user_id is None and all_accounts:
            where = ""
        elif user_id is not None and all_accounts:
            where, args = "AND user_id = ?", [str(user_id)]
        elif user_id is not None:
            where, args = ("AND (puuid IN (SELECT puuid FROM lol_accounts WHERE user_id = ? AND is_main = 1) "
                           "OR (puuid = '' AND user_id = ?))", [str(user_id), str(user_id)])
        else:
            where = "AND puuid IN (SELECT puuid FROM lol_accounts WHERE is_main = 1)"
        return await self.db.fetchall(f"SELECT * FROM lol_rank_history WHERE date >= ? {where} ORDER BY date",
                                      (since, *args))

    # --- badges ---------------------------------------------------------------------------------
    async def badges(self, user_id: Any = None) -> list[dict[str, Any]]:
        where, args = ("WHERE user_id = ?", (str(user_id),)) if user_id is not None else ("", ())
        return await self.db.fetchall(f"SELECT * FROM lol_badges {where} ORDER BY unlocked_at", args)

    async def add_badge(self, user_id: Any, badge: str, tier: str, ts: float) -> bool:
        """Anti-doublon : False si ce palier était déjà débloqué."""
        if await self.db.fetchone("SELECT 1 AS x FROM lol_badges WHERE user_id = ? AND badge = ? AND tier = ?",
                                  (str(user_id), badge, tier)):
            return False
        await self.db.execute("INSERT OR IGNORE INTO lol_badges(user_id, badge, tier, unlocked_at) VALUES (?,?,?,?)",
                              (str(user_id), badge, tier, ts))
        return True

    async def member_games(self, user_id: Any, *, main_only: bool = False) -> list[dict[str, Any]]:
        """Parties du membre, tous comptes confondus (ou son principal seulement)."""
        extra = "AND a.is_main = 1 " if main_only else ""
        return await self.db.fetchall(
            "SELECT m.data, a.puuid FROM lol_matches_seen s JOIN lol_matches m ON m.match_id = s.match_id "
            f"JOIN lol_accounts a ON a.puuid = s.puuid WHERE s.user_id = ? {extra}ORDER BY m.game_end",
            (str(user_id),))

    async def league_counts(self, user_id: Any) -> dict[str, int]:
        uid = str(user_id)
        row = await self.db.fetchone(
            "SELECT COUNT(*) AS g, SUM(CASE WHEN m.winner = p.team THEN 1 ELSE 0 END) AS w FROM lol_custom_players p "
            "JOIN lol_custom_matches m ON m.id = p.match_id WHERE p.user_id = ? AND m.status = 'done'", (uid,))
        t = await self.db.fetchone("SELECT COUNT(*) AS n FROM lol_custom_seasons WHERE champion_id = ?", (uid,))
        return {"league_games": int((row or {}).get("g") or 0), "league_wins": int((row or {}).get("w") or 0),
                "league_titles": int((t or {}).get("n") or 0)}
