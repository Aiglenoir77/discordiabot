"""Module « Journal (logs) » : journalise l'activité du serveur dans le salon choisi."""
from __future__ import annotations

import logging
import time
from typing import Any

import discord

from discordiabot.i18n import lazy_gettext
from discordiabot.modules.base import Module
from discordiabot.modules.logs.embeds import ALL_EVENTS, summarize
from discordiabot.instance import instance_id, instance_ids

log = logging.getLogger("discordiabot.logs")

DEFAULT_EVENTS: dict[str, bool] = {key: True for key in ALL_EVENTS}
DEFAULT_IGNORED: list[str] = instance_ids("LOGS_IGNORED_CHANNELS")

SCHEMA = """
CREATE TABLE IF NOT EXISTS logs_entries (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    ts         TEXT NOT NULL DEFAULT (datetime('now')),
    category   TEXT NOT NULL,
    event      TEXT NOT NULL DEFAULT '',
    summary    TEXT NOT NULL DEFAULT '',
    user_id    TEXT,
    channel_id TEXT
);
CREATE INDEX IF NOT EXISTS logs_entries_ts ON logs_entries(ts);
CREATE INDEX IF NOT EXISTS logs_entries_category ON logs_entries(category);
"""

PURGE_INTERVAL = 3600  # secondes entre deux purges automatiques


class LogsModule(Module):
    name = "logs"
    bot_permissions = ("view_audit_log",)
    member_data = {'logs_entries': ('user_id',)}
    group = "Serveur"  # i18n: ok
    nav_order = 4
    title = lazy_gettext("Journal (logs)")
    description = lazy_gettext("Journalise l'activité du serveur (arrivées, messages, rôles, vocal, sanctions…) dans le salon de votre choix.")
    icon = "📋"
    glyph = "list"
    enabled_by_default = False
    default_config = {
        "channel_id": instance_id("LOGS_CHANNEL_ID"),
        "events": dict(DEFAULT_EVENTS),
        "ignored_channels": list(DEFAULT_IGNORED),
        "ignore_bots": True,
        "retention_days": 30,
    }
    schema = SCHEMA

    def __init__(self, core):
        super().__init__(core)
        self._last_purge = 0.0

    # --- points d'extension ----------------------------------------------------------
    def cog(self):
        from discordiabot.modules.logs.cog import LogsCog
        return LogsCog(self)

    def router(self):
        from discordiabot.modules.logs.web import build_router
        return build_router(self)

    async def setup(self) -> None:
        await self.purge_old(force=True)

    # --- configuration ---------------------------------------------------------------
    async def settings(self) -> dict[str, Any]:
        """Config normalisée (les nouveaux événements apparaissent activés)."""
        cfg = await self.get_config()
        events = {**DEFAULT_EVENTS, **(cfg.get("events") or {})}
        cfg["events"] = {k: bool(v) for k, v in events.items()}
        cfg["ignored_channels"] = [str(c) for c in (cfg.get("ignored_channels") or [])]
        cfg["channel_id"] = str(cfg.get("channel_id") or "")
        try:
            cfg["retention_days"] = max(1, int(cfg.get("retention_days") or 30))
        except (TypeError, ValueError):
            cfg["retention_days"] = 30
        return cfg

    async def category_enabled(self, category: str) -> bool:
        cfg = await self.settings()
        return cfg["events"].get(category, True)  # catégorie inconnue → activée

    # --- envoi -----------------------------------------------------------------------
    async def send_log(self, embed: discord.Embed, category: str) -> None:
        """CONTRAT socle : appelé par Core.emit_log pour les logs des autres modules."""
        await self.dispatch(embed, category)

    async def dispatch(self, embed: discord.Embed, category: str, event: str | None = None,
                       user_id: Any = None, channel_id: Any = None, force: bool = False) -> bool:
        """Envoie l'embed si la catégorie est active et l'inscrit dans l'historique.

        Renvoie True si l'envoi Discord a réussi. Ne lève jamais d'exception.
        """
        try:
            cfg = await self.settings()
            if not force and not cfg["events"].get(category, True):
                return False
            if embed.timestamp is None:
                embed.timestamp = discord.utils.utcnow()
            sent = False
            try:
                channel = self.core.channel(cfg["channel_id"])
                if channel is not None:
                    await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
                    sent = True
                else:
                    log.warning("Salon de logs introuvable (%s)", cfg["channel_id"])
            except Exception:
                log.exception("Envoi du log %s", category)
            await self.record(category, event or category, summarize(embed), user_id, channel_id)
            return sent
        except Exception:
            log.exception("dispatch du log %s", category)
            return False

    # --- historique ------------------------------------------------------------------
    async def record(self, category: str, event: str, summary: str, user_id: Any = None,
                     channel_id: Any = None) -> None:
        try:
            await self.core.db.execute(
                "INSERT INTO logs_entries(category, event, summary, user_id, channel_id) VALUES (?, ?, ?, ?, ?)",
                (category, event, summary,
                 str(user_id) if user_id is not None else None,
                 str(channel_id) if channel_id is not None else None),
            )
            await self.purge_old()
        except Exception:
            log.exception("Historique des logs")

    async def purge_old(self, force: bool = False) -> int:
        """Supprime les entrées plus vieilles que retention_days (au plus une fois par heure)."""
        now = time.monotonic()
        if not force and now - self._last_purge < PURGE_INTERVAL:
            return 0
        self._last_purge = now
        cfg = await self.settings()
        assert self.core.db.conn
        cur = await self.core.db.conn.execute(
            "DELETE FROM logs_entries WHERE ts < datetime('now', ?)", (f"-{cfg['retention_days']} days",)
        )
        await self.core.db.conn.commit()
        return cur.rowcount or 0

    @staticmethod
    def _where(category: str | None, q: str) -> tuple[str, tuple[Any, ...]]:
        """Critères du journal : catégorie, et texte du résumé ou id exact d'un membre ou d'un salon."""
        parts: list[str] = []
        params: list[Any] = []
        if category:
            parts.append("category = ?")
            params.append(category)
        if q:
            escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            parts.append("(summary LIKE ? ESCAPE '\\' OR user_id = ? OR channel_id = ?)")
            params += [f"%{escaped}%", q, q]
        return (" WHERE " + " AND ".join(parts) if parts else ""), tuple(params)

    async def recent(self, category: str | None = None, limit: int = 100, offset: int = 0, q: str = "") -> list[dict[str, Any]]:
        where, params = self._where(category, q)
        return await self.core.db.fetchall(
            f"SELECT * FROM logs_entries{where} ORDER BY id DESC LIMIT ? OFFSET ?", (*params, limit, offset))

    async def count(self, category: str | None = None, q: str = "") -> int:
        where, params = self._where(category, q)
        rows = await self.core.db.fetchall(f"SELECT COUNT(*) AS n FROM logs_entries{where}", params)
        return rows[0]["n"]


MODULE = LogsModule
