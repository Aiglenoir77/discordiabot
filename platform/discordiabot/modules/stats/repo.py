"""Accès SQL du module stats (aucun contenu de message n'est stocké : uniquement des compteurs agrégés)."""
from __future__ import annotations

from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS stats_messages_daily (
    date       TEXT NOT NULL,
    channel_id TEXT NOT NULL,
    user_id    TEXT NOT NULL,
    count      INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (date, channel_id, user_id)
);
CREATE TABLE IF NOT EXISTS stats_messages_hourly (
    date  TEXT NOT NULL,
    hour  INTEGER NOT NULL,
    count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (date, hour)
);
CREATE TABLE IF NOT EXISTS stats_members_daily (
    date   TEXT PRIMARY KEY,
    joins  INTEGER NOT NULL DEFAULT 0,
    leaves INTEGER NOT NULL DEFAULT 0,
    total  INTEGER
);
CREATE TABLE IF NOT EXISTS stats_voice_daily (
    date       TEXT NOT NULL,
    channel_id TEXT NOT NULL,
    user_id    TEXT NOT NULL,
    minutes    INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (date, channel_id, user_id)
);
CREATE TABLE IF NOT EXISTS stats_snapshots (
    date     TEXT PRIMARY KEY,
    members  INTEGER,
    humans   INTEGER,
    bots     INTEGER,
    online   INTEGER,
    channels INTEGER,
    roles    INTEGER,
    boosts   INTEGER,
    updated  TEXT
);
CREATE TABLE IF NOT EXISTS stats_counters (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    channel_id  TEXT NOT NULL UNIQUE,
    template    TEXT NOT NULL,
    created     INTEGER NOT NULL DEFAULT 0,
    last_name   TEXT,
    last_rename TEXT,
    last_error  TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
"""

DATA_TABLES = ("stats_messages_daily", "stats_messages_hourly", "stats_members_daily", "stats_voice_daily",
               "stats_snapshots")


class Repo:
    def __init__(self, db):
        self.db = db

    # --- écriture ----------------------------------------------------------------------------
    async def add_messages(self, daily: dict[tuple[str, str, str], int], hourly: dict[tuple[str, int], int]) -> None:
        conn = self.db.conn
        await conn.executemany(
            "INSERT INTO stats_messages_daily(date, channel_id, user_id, count) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(date, channel_id, user_id) DO UPDATE SET count = count + excluded.count",
            [(d, c, u, n) for (d, c, u), n in daily.items()],
        )
        await conn.executemany(
            "INSERT INTO stats_messages_hourly(date, hour, count) VALUES (?, ?, ?) "
            "ON CONFLICT(date, hour) DO UPDATE SET count = count + excluded.count",
            [(d, h, n) for (d, h), n in hourly.items()],
        )
        await conn.commit()

    async def add_voice(self, rows: list[tuple[str, str, str]], minutes: int = 1) -> None:
        if not rows:
            return
        await self.db.conn.executemany(
            "INSERT INTO stats_voice_daily(date, channel_id, user_id, minutes) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(date, channel_id, user_id) DO UPDATE SET minutes = minutes + excluded.minutes",
            [(d, c, u, minutes) for d, c, u in rows],
        )
        await self.db.conn.commit()

    async def member_event(self, day: str, kind: str, total: int | None) -> None:
        col = "joins" if kind == "join" else "leaves"
        await self.db.execute(
            f"INSERT INTO stats_members_daily(date, {col}, total) VALUES (?, 1, ?) "
            f"ON CONFLICT(date) DO UPDATE SET {col} = {col} + 1, total = COALESCE(excluded.total, total)",
            (day, total),
        )

    async def set_total(self, day: str, total: int) -> None:
        await self.db.execute(
            "INSERT INTO stats_members_daily(date, total) VALUES (?, ?) "
            "ON CONFLICT(date) DO UPDATE SET total = excluded.total",
            (day, total),
        )

    async def snapshot(self, day: str, data: dict[str, Any], updated: str) -> None:
        """Instantané du jour (remplacé à chaque passage ; « online » n'écrase pas une valeur connue par NULL)."""
        await self.db.execute(
            "INSERT INTO stats_snapshots(date, members, humans, bots, online, channels, roles, boosts, updated) "
            "VALUES (:date, :members, :humans, :bots, :online, :channels, :roles, :boosts, :updated) "
            "ON CONFLICT(date) DO UPDATE SET members = excluded.members, humans = excluded.humans, "
            "bots = excluded.bots, online = COALESCE(excluded.online, online), channels = excluded.channels, "
            "roles = excluded.roles, boosts = excluded.boosts, updated = excluded.updated",
            {"date": day, "updated": updated, **{k: data.get(k) for k in
                                                ("members", "humans", "bots", "online", "channels", "roles",
                                                 "boosts")}},
        )

    async def purge(self, cutoff: str) -> int:
        """Supprime les données des jours < cutoff. Renvoie le nombre de lignes supprimées."""
        total = 0
        for table in DATA_TABLES:
            cur = await self.db.conn.execute(f"DELETE FROM {table} WHERE date < ?", (cutoff,))
            total += cur.rowcount or 0
        await self.db.conn.commit()
        return total

    # --- lecture ------------------------------------------------------------------------------
    async def messages_by_day(self, start: str, end: str) -> dict[str, int]:
        rows = await self.db.fetchall(
            "SELECT date, SUM(count) AS n FROM stats_messages_daily WHERE date BETWEEN ? AND ? GROUP BY date",
            (start, end))
        return {r["date"]: int(r["n"] or 0) for r in rows}

    async def voice_by_day(self, start: str, end: str) -> dict[str, int]:
        rows = await self.db.fetchall(
            "SELECT date, SUM(minutes) AS n FROM stats_voice_daily WHERE date BETWEEN ? AND ? GROUP BY date",
            (start, end))
        return {r["date"]: int(r["n"] or 0) for r in rows}

    async def active_by_day(self, start: str, end: str) -> dict[str, int]:
        rows = await self.db.fetchall(
            "SELECT date, COUNT(DISTINCT user_id) AS n FROM ("
            " SELECT date, user_id FROM stats_messages_daily WHERE date BETWEEN ? AND ?"
            " UNION SELECT date, user_id FROM stats_voice_daily WHERE date BETWEEN ? AND ?) GROUP BY date",
            (start, end, start, end))
        return {r["date"]: int(r["n"] or 0) for r in rows}

    async def active_members(self, start: str, end: str) -> int:
        row = await self.db.fetchone(
            "SELECT COUNT(*) AS n FROM ("
            " SELECT user_id FROM stats_messages_daily WHERE date BETWEEN ? AND ?"
            " UNION SELECT user_id FROM stats_voice_daily WHERE date BETWEEN ? AND ?)",
            (start, end, start, end))
        return int(row["n"] or 0) if row else 0

    async def members_daily(self, start: str, end: str) -> list[dict[str, Any]]:
        return await self.db.fetchall(
            "SELECT * FROM stats_members_daily WHERE date BETWEEN ? AND ? ORDER BY date", (start, end))

    async def totals_until(self, end: str) -> dict[str, int]:
        """Total de membres connu par jour (jusqu'à end, pour la reprise de la dernière valeur)."""
        rows = await self.db.fetchall(
            "SELECT date, total FROM stats_members_daily WHERE total IS NOT NULL AND date <= ? ORDER BY date",
            (end,))
        return {r["date"]: int(r["total"]) for r in rows}

    async def snapshots(self, start: str, end: str) -> dict[str, dict[str, Any]]:
        rows = await self.db.fetchall(
            "SELECT * FROM stats_snapshots WHERE date BETWEEN ? AND ? ORDER BY date", (start, end))
        return {r["date"]: r for r in rows}

    async def latest_snapshot(self) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM stats_snapshots ORDER BY date DESC LIMIT 1")

    async def hourly(self, start: str, end: str) -> list[tuple[str, int, int]]:
        rows = await self.db.fetchall(
            "SELECT date, hour, count FROM stats_messages_hourly WHERE date BETWEEN ? AND ?", (start, end))
        return [(r["date"], r["hour"], r["count"]) for r in rows]

    async def top_channels(self, start: str, end: str, limit: int = 10) -> list[tuple[str, int]]:
        rows = await self.db.fetchall(
            "SELECT channel_id, SUM(count) AS n FROM stats_messages_daily WHERE date BETWEEN ? AND ? "
            "GROUP BY channel_id ORDER BY n DESC, channel_id LIMIT ?", (start, end, limit))
        return [(r["channel_id"], int(r["n"])) for r in rows]

    async def top_members(self, start: str, end: str, limit: int = 10) -> list[tuple[str, int]]:
        rows = await self.db.fetchall(
            "SELECT user_id, SUM(count) AS n FROM stats_messages_daily WHERE date BETWEEN ? AND ? "
            "GROUP BY user_id ORDER BY n DESC, user_id LIMIT ?", (start, end, limit))
        return [(r["user_id"], int(r["n"])) for r in rows]

    async def top_voice_members(self, start: str, end: str, limit: int = 10) -> list[tuple[str, int]]:
        rows = await self.db.fetchall(
            "SELECT user_id, SUM(minutes) AS n FROM stats_voice_daily WHERE date BETWEEN ? AND ? "
            "GROUP BY user_id ORDER BY n DESC, user_id LIMIT ?", (start, end, limit))
        return [(r["user_id"], int(r["n"])) for r in rows]

    # --- compteurs ------------------------------------------------------------------------------
    async def counters(self) -> list[dict[str, Any]]:
        return await self.db.fetchall("SELECT * FROM stats_counters ORDER BY id")

    async def counter(self, counter_id: int) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM stats_counters WHERE id = ?", (counter_id,))

    async def counter_by_channel(self, channel_id: str) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM stats_counters WHERE channel_id = ?", (str(channel_id),))

    async def add_counter(self, channel_id: str, template: str, created: bool) -> int:
        return await self.db.execute(
            "INSERT INTO stats_counters(channel_id, template, created) VALUES (?, ?, ?)",
            (str(channel_id), template, int(created)))

    async def set_template(self, counter_id: int, template: str) -> None:
        await self.db.execute("UPDATE stats_counters SET template = ? WHERE id = ?", (template, counter_id))

    async def counter_renamed(self, counter_id: int, name: str, ts: str) -> None:
        await self.db.execute(
            "UPDATE stats_counters SET last_name = ?, last_rename = ?, last_error = '' WHERE id = ?",
            (name, ts, counter_id))

    async def counter_error(self, counter_id: int, error: str) -> None:
        await self.db.execute("UPDATE stats_counters SET last_error = ? WHERE id = ?", (error[:300], counter_id))

    async def delete_counter(self, counter_id: int) -> None:
        await self.db.execute("DELETE FROM stats_counters WHERE id = ?", (counter_id,))
