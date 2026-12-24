"""Accès à la table music_stations."""
from __future__ import annotations

from typing import Any

from discordiabot.db import Database

from . import logic

SCHEMA = """
CREATE TABLE IF NOT EXISTS music_stations (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    category   TEXT NOT NULL DEFAULT 'Divers',
    stream_url TEXT NOT NULL,
    homepage   TEXT NOT NULL DEFAULT '',
    logo_url   TEXT NOT NULL DEFAULT '',
    enabled    INTEGER NOT NULL DEFAULT 1,
    position   INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS music_stations_position ON music_stations(position, id);
CREATE TABLE IF NOT EXISTS music_tracks (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    filename      TEXT NOT NULL UNIQUE,
    original_name TEXT NOT NULL DEFAULT '',
    title         TEXT NOT NULL DEFAULT '',
    artist        TEXT NOT NULL DEFAULT '',
    album         TEXT NOT NULL DEFAULT '',
    duration      REAL,
    cover         TEXT NOT NULL DEFAULT '',
    size          INTEGER NOT NULL DEFAULT 0,
    added_at      TEXT NOT NULL DEFAULT (datetime('now')),
    added_by      TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS music_playlists (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS music_playlist_items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    playlist_id INTEGER NOT NULL REFERENCES music_playlists(id) ON DELETE CASCADE,
    track_id    INTEGER NOT NULL REFERENCES music_tracks(id) ON DELETE CASCADE,
    position    INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS music_playlist_items_pl ON music_playlist_items(playlist_id, position);
CREATE TABLE IF NOT EXISTS music_url_history (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    url       TEXT NOT NULL,
    title     TEXT NOT NULL DEFAULT '',
    played_by TEXT NOT NULL DEFAULT '',
    played_at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""

HISTORY_MAX = 20


class MusicRepo:
    def __init__(self, db: Database):
        self.db = db

    async def count(self) -> int:
        row = await self.db.fetchone("SELECT COUNT(*) AS n FROM music_stations")
        return int(row["n"]) if row else 0

    async def seed_defaults(self) -> int:
        for i, (name, cat, url, home) in enumerate(logic.DEFAULT_STATIONS):
            await self.db.execute(
                "INSERT INTO music_stations(name, category, stream_url, homepage, position) VALUES (?, ?, ?, ?, ?)",
                (name, cat, url, home, (i + 1) * 10),
            )
        return len(logic.DEFAULT_STATIONS)

    async def list(self, *, enabled_only: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT * FROM music_stations"
        if enabled_only:
            sql += " WHERE enabled = 1"
        return await self.db.fetchall(sql + " ORDER BY position, id")

    async def get(self, station_id: Any) -> dict[str, Any] | None:
        try:
            sid = int(str(station_id).strip())
        except (TypeError, ValueError):
            return None
        return await self.db.fetchone("SELECT * FROM music_stations WHERE id = ?", (sid,))

    async def find(self, query: str) -> dict[str, Any] | None:
        """Par id, puis nom exact (sans casse ni accents)."""
        q = str(query or "").strip()
        if q.isdigit():
            row = await self.get(q)
            if row:
                return row
        target = logic.fold(q)
        for row in await self.list():
            if logic.fold(row["name"]) == target:
                return row
        return None

    async def add(self, data: dict[str, str]) -> int:
        row = await self.db.fetchone("SELECT COALESCE(MAX(position), 0) AS p FROM music_stations")
        return await self.db.execute(
            "INSERT INTO music_stations(name, category, stream_url, homepage, logo_url, position)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (data["name"], data["category"], data["stream_url"], data.get("homepage", ""),
             data.get("logo_url", ""), int(row["p"]) + 10),
        )

    async def update(self, station_id: int, data: dict[str, str]) -> None:
        await self.db.execute(
            "UPDATE music_stations SET name = ?, category = ?, stream_url = ?, homepage = ?, logo_url = ?"
            " WHERE id = ?",
            (data["name"], data["category"], data["stream_url"], data.get("homepage", ""),
             data.get("logo_url", ""), int(station_id)),
        )

    async def set_enabled(self, station_id: int, enabled: bool) -> None:
        await self.db.execute("UPDATE music_stations SET enabled = ? WHERE id = ?", (int(enabled), int(station_id)))

    async def delete(self, station_id: int) -> None:
        await self.db.execute("DELETE FROM music_stations WHERE id = ?", (int(station_id),))

    async def move(self, station_id: int, direction: str) -> bool:
        """Échange la position avec la station voisine de la même catégorie. False si déjà au bord."""
        st = await self.get(station_id)
        if not st:
            return False
        same = [s for s in await self.list() if s["category"] == st["category"]]
        idx = next(i for i, s in enumerate(same) if s["id"] == st["id"])
        j = idx - 1 if direction == "up" else idx + 1
        if j < 0 or j >= len(same):
            return False
        other = same[j]
        a, b = st["position"], other["position"]
        if a == b:  # positions égales : on les écarte d'abord
            b = a + (1 if direction == "down" else -1)
        await self.db.execute("UPDATE music_stations SET position = ? WHERE id = ?", (b, st["id"]))
        await self.db.execute("UPDATE music_stations SET position = ? WHERE id = ?", (a, other["id"]))
        return True

    # --- bibliothèque -------------------------------------------------------------------------------
    async def add_track(self, *, filename: str, original_name: str, title: str, artist: str, album: str,
                        duration: float | None, size: int, added_by: str = "") -> int:
        return await self.db.execute(
            "INSERT INTO music_tracks(filename, original_name, title, artist, album, duration, size, added_by)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (filename, original_name, title, artist, album, duration, int(size), added_by),
        )

    async def set_cover(self, track_id: int, cover: str) -> None:
        await self.db.execute("UPDATE music_tracks SET cover = ? WHERE id = ?", (cover, int(track_id)))

    async def list_tracks(self) -> list[dict[str, Any]]:
        return await self.db.fetchall(
            "SELECT * FROM music_tracks ORDER BY lower(artist), lower(album), lower(title), id")

    async def get_track(self, track_id: Any) -> dict[str, Any] | None:
        try:
            tid = int(str(track_id).strip())
        except (TypeError, ValueError):
            return None
        return await self.db.fetchone("SELECT * FROM music_tracks WHERE id = ?", (tid,))

    async def update_track(self, track_id: int, title: str, artist: str, album: str) -> None:
        await self.db.execute("UPDATE music_tracks SET title = ?, artist = ?, album = ? WHERE id = ?",
                              (title, artist, album, int(track_id)))

    async def delete_track(self, track_id: int) -> None:
        await self.db.execute("DELETE FROM music_tracks WHERE id = ?", (int(track_id),))

    # --- listes de lecture ----------------------------------------------------------------------------
    async def list_playlists(self) -> list[dict[str, Any]]:
        return await self.db.fetchall(
            "SELECT p.*, (SELECT COUNT(*) FROM music_playlist_items i WHERE i.playlist_id = p.id) AS n"
            " FROM music_playlists p ORDER BY lower(p.name), p.id")

    async def get_playlist(self, playlist_id: Any) -> dict[str, Any] | None:
        try:
            pid = int(str(playlist_id).strip())
        except (TypeError, ValueError):
            return None
        return await self.db.fetchone("SELECT * FROM music_playlists WHERE id = ?", (pid,))

    async def create_playlist(self, name: str) -> int:
        return await self.db.execute("INSERT INTO music_playlists(name) VALUES (?)", (name,))

    async def rename_playlist(self, playlist_id: int, name: str) -> None:
        await self.db.execute("UPDATE music_playlists SET name = ? WHERE id = ?", (name, int(playlist_id)))

    async def delete_playlist(self, playlist_id: int) -> None:
        await self.db.execute("DELETE FROM music_playlists WHERE id = ?", (int(playlist_id),))

    async def playlist_tracks(self, playlist_id: int) -> list[dict[str, Any]]:
        return await self.db.fetchall(
            "SELECT t.*, i.id AS item_id, i.position FROM music_playlist_items i"
            " JOIN music_tracks t ON t.id = i.track_id WHERE i.playlist_id = ? ORDER BY i.position, i.id",
            (int(playlist_id),))

    async def add_to_playlist(self, playlist_id: int, track_id: int) -> int:
        row = await self.db.fetchone(
            "SELECT COALESCE(MAX(position), 0) AS p FROM music_playlist_items WHERE playlist_id = ?",
            (int(playlist_id),))
        return await self.db.execute(
            "INSERT INTO music_playlist_items(playlist_id, track_id, position) VALUES (?, ?, ?)",
            (int(playlist_id), int(track_id), int(row["p"]) + 1))

    async def remove_playlist_item(self, item_id: int) -> None:
        await self.db.execute("DELETE FROM music_playlist_items WHERE id = ?", (int(item_id),))

    async def move_playlist_item(self, item_id: int, direction: str) -> bool:
        item = await self.db.fetchone("SELECT * FROM music_playlist_items WHERE id = ?", (int(item_id),))
        if not item:
            return False
        rows = await self.db.fetchall(
            "SELECT * FROM music_playlist_items WHERE playlist_id = ? ORDER BY position, id", (item["playlist_id"],))
        for i, r in enumerate(rows):  # renumérote pour éviter les égalités
            await self.db.execute("UPDATE music_playlist_items SET position = ? WHERE id = ?", (i + 1, r["id"]))
        idx = next(i for i, r in enumerate(rows) if r["id"] == item["id"])
        j = idx - 1 if direction == "up" else idx + 1
        if j < 0 or j >= len(rows):
            return False
        await self.db.execute("UPDATE music_playlist_items SET position = ? WHERE id = ?", (j + 1, rows[idx]["id"]))
        await self.db.execute("UPDATE music_playlist_items SET position = ? WHERE id = ?", (idx + 1, rows[j]["id"]))
        return True

    # --- historique des liens libres -----------------------------------------------------------------
    async def add_history(self, url: str, title: str, played_by: str) -> None:
        await self.db.execute("INSERT INTO music_url_history(url, title, played_by) VALUES (?, ?, ?)",
                              (url, title, played_by))
        await self.db.execute(
            "DELETE FROM music_url_history WHERE id NOT IN"
            " (SELECT id FROM music_url_history ORDER BY id DESC LIMIT ?)", (HISTORY_MAX,))

    async def list_history(self) -> list[dict[str, Any]]:
        return await self.db.fetchall("SELECT * FROM music_url_history ORDER BY id DESC LIMIT ?", (HISTORY_MAX,))

    async def get_history(self, entry_id: Any) -> dict[str, Any] | None:
        try:
            hid = int(str(entry_id).strip())
        except (TypeError, ValueError):
            return None
        return await self.db.fetchone("SELECT * FROM music_url_history WHERE id = ?", (hid,))

    async def find_track(self, query: str) -> dict[str, Any] | None:
        """Par id, puis titre exact, puis « artiste – titre » (sans casse ni accents)."""
        q = str(query or "").strip()
        if q.isdigit():
            row = await self.get_track(q)
            if row:
                return row
        target = logic.fold(q)
        rows = await self.list_tracks()
        for row in rows:
            if logic.fold(row["title"]) == target or logic.fold(row["original_name"]) == target:
                return row
        for row in rows:
            if target and target in logic.fold(f"{row['artist']} {row['title']}"):
                return row
        return None
