"""Accès SQLite du module Économie.

Le solde est une colonne de ``economy_wallets`` (CHECK balance >= 0) ; chaque mouvement est journalisé dans
``economy_transactions``. Les débits passent par ``UPDATE … WHERE balance >= ?`` : un solde ne peut jamais
devenir négatif, même si deux clics arrivent en même temps. Les écritures sont sérialisées par un verrou asyncio
(une seule connexion partagée : on garde chaque groupe d'instructions + commit d'un seul tenant).
"""
from __future__ import annotations

import asyncio
import time
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from discordiabot.core import Core

SCHEMA = """
CREATE TABLE IF NOT EXISTS economy_wallets (
    user_id         TEXT PRIMARY KEY,
    username        TEXT NOT NULL DEFAULT '',
    avatar_url      TEXT NOT NULL DEFAULT '',
    balance         INTEGER NOT NULL DEFAULT 0 CHECK (balance >= 0),
    earned          INTEGER NOT NULL DEFAULT 0,
    last_message_ts REAL NOT NULL DEFAULT 0,
    daily_day       TEXT NOT NULL DEFAULT '',
    daily_streak    INTEGER NOT NULL DEFAULT 0,
    work_ts         REAL NOT NULL DEFAULT 0,
    updated_ts      REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS economy_wallets_balance ON economy_wallets(balance DESC);
CREATE TABLE IF NOT EXISTS economy_transactions (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts      REAL NOT NULL,
    user_id TEXT NOT NULL,
    delta   INTEGER NOT NULL,
    reason  TEXT NOT NULL,
    ref     TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS economy_tx_user ON economy_transactions(user_id, ts DESC);
CREATE INDEX IF NOT EXISTS economy_tx_ts ON economy_transactions(ts DESC);
CREATE TABLE IF NOT EXISTS economy_cooldowns (
    user_id TEXT NOT NULL,
    key     TEXT NOT NULL,
    ts      REAL NOT NULL,
    PRIMARY KEY (user_id, key)
);
CREATE TABLE IF NOT EXISTS economy_shop_items (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    name             TEXT NOT NULL,
    description      TEXT NOT NULL DEFAULT '',
    kind             TEXT NOT NULL DEFAULT 'role',
    price            INTEGER NOT NULL DEFAULT 0,
    role_id          TEXT NOT NULL DEFAULT '',
    duration_days    INTEGER NOT NULL DEFAULT 7,
    duration_hours   INTEGER NOT NULL DEFAULT 24,
    xp_multiplier    REAL NOT NULL DEFAULT 1.5,
    stock            INTEGER,
    per_member_limit INTEGER NOT NULL DEFAULT 0,
    required_role    TEXT NOT NULL DEFAULT '',
    enabled          INTEGER NOT NULL DEFAULT 1,
    position         INTEGER NOT NULL DEFAULT 0,
    emoji            TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS economy_purchases (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    ts         REAL NOT NULL,
    user_id    TEXT NOT NULL,
    item_id    INTEGER NOT NULL,
    item_name  TEXT NOT NULL DEFAULT '',
    kind       TEXT NOT NULL DEFAULT '',
    price      INTEGER NOT NULL DEFAULT 0,
    role_id    TEXT NOT NULL DEFAULT '',
    multiplier REAL NOT NULL DEFAULT 1,
    expires_at REAL,
    active     INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS economy_purchases_user ON economy_purchases(user_id, active);
CREATE TABLE IF NOT EXISTS economy_games (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT NOT NULL,
    user_id    TEXT NOT NULL,
    other_id   TEXT NOT NULL DEFAULT '',
    bet        INTEGER NOT NULL,
    state      TEXT NOT NULL DEFAULT '{}',
    status     TEXT NOT NULL DEFAULT 'open',
    channel_id TEXT NOT NULL DEFAULT '',
    message_id TEXT NOT NULL DEFAULT '',
    created_ts REAL NOT NULL,
    expires_ts REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS economy_games_open ON economy_games(status, expires_ts);
CREATE TABLE IF NOT EXISTS economy_quiz_answers (
    day     TEXT NOT NULL,
    user_id TEXT NOT NULL,
    correct INTEGER NOT NULL,
    ts      REAL NOT NULL,
    PRIMARY KEY (day, user_id)
);
CREATE TABLE IF NOT EXISTS economy_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


class EconomyRepo:
    def __init__(self, core: "Core"):
        self.core = core  # on relit toujours core.db (la base peut être remplacée, ex. tests web)
        self._write_lock: asyncio.Lock | None = None

    @property
    def db(self):
        return self.core.db

    def _lock(self) -> asyncio.Lock:
        if self._write_lock is None:
            self._write_lock = asyncio.Lock()
        return self._write_lock

    async def _run(self, statements: list[tuple[str, tuple]]) -> list[list[dict[str, Any]]]:
        """Exécute plusieurs instructions puis un seul commit ; annule tout en cas d'erreur."""
        conn = self.db.conn
        assert conn is not None
        results: list[list[dict[str, Any]]] = []
        async with self._lock():
            try:
                for sql, params in statements:
                    async with conn.execute(sql, params) as cur:
                        rows = await cur.fetchall() if "RETURNING" in sql.upper() else []
                    results.append([dict(r) for r in rows])
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise
        return results

    # --- portefeuilles ------------------------------------------------------------------------
    async def wallet(self, user_id: int | str) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM economy_wallets WHERE user_id = ?", (str(user_id),))

    async def purge_transactions(self, days: int, now: float | None = None) -> int:
        """Supprime l'historique plus vieux que ``days`` jours (0 = illimité). Les soldes (``economy_wallets``) ne changent pas."""
        if days <= 0:
            return 0
        cutoff = (time.time() if now is None else now) - int(days) * 86400
        return await self.db.execute_count("DELETE FROM economy_transactions WHERE ts < ?", (cutoff,))

    async def balance(self, user_id: int | str) -> int:
        row = await self.wallet(user_id)
        return int(row["balance"]) if row else 0

    @staticmethod
    def _ensure_sql(uid: str, username: str | None, avatar: str | None) -> list[tuple[str, tuple]]:
        out = [("INSERT OR IGNORE INTO economy_wallets(user_id, username, avatar_url) VALUES (?, ?, ?)",
                (uid, username or "", avatar or ""))]
        if username or avatar:
            out.append(("UPDATE economy_wallets SET username = COALESCE(NULLIF(?, ''), username),"
                        " avatar_url = COALESCE(NULLIF(?, ''), avatar_url) WHERE user_id = ?",
                        (username or "", avatar or "", uid)))
        return out

    async def ensure(self, user_id: int | str, username: str | None = None, avatar: str | None = None) -> None:
        await self._run(self._ensure_sql(str(user_id), username, avatar))

    async def credit(self, user_id: int | str, amount: int, reason: str, ref: str = "", *,
                     username: str | None = None, avatar: str | None = None, extra: list[tuple[str, tuple]] | None = None,
                     now: float | None = None) -> int:
        """Ajoute ``amount`` (>= 0) et journalise. Renvoie le nouveau solde."""
        uid, amount, now = str(user_id), max(0, int(amount)), time.time() if now is None else now
        stmts = self._ensure_sql(uid, username, avatar)
        stmts.append(("UPDATE economy_wallets SET balance = balance + ?, earned = earned + ?, updated_ts = ?"
                      " WHERE user_id = ? RETURNING balance", (amount, amount, now, uid)))
        stmts.append(("INSERT INTO economy_transactions(ts, user_id, delta, reason, ref) VALUES (?, ?, ?, ?, ?)",
                      (now, uid, amount, reason, str(ref)[:200])))
        stmts += extra or []
        res = await self._run(stmts)
        return int(res[len(self._ensure_sql(uid, username, avatar))][0]["balance"])

    async def debit(self, user_id: int | str, amount: int, reason: str, ref: str = "", *,
                    extra: list[tuple[str, tuple]] | None = None, now: float | None = None) -> int | None:
        """Retire ``amount`` si le solde suffit (atomique). Renvoie le nouveau solde, ou None si refusé."""
        uid, amount, now = str(user_id), max(0, int(amount)), time.time() if now is None else now
        conn = self.db.conn
        assert conn is not None
        async with self._lock():
            try:
                async with conn.execute(
                        "UPDATE economy_wallets SET balance = balance - ?, updated_ts = ?"
                        " WHERE user_id = ? AND balance >= ? RETURNING balance", (amount, now, uid, amount)) as cur:
                    row = await cur.fetchone()
                if row is None:  # rien n'a été modifié : pas besoin d'annuler
                    return None
                await conn.execute(
                    "INSERT INTO economy_transactions(ts, user_id, delta, reason, ref) VALUES (?, ?, ?, ?, ?)",
                    (now, uid, -amount, reason, str(ref)[:200]))
                for sql, params in extra or []:
                    await conn.execute(sql, params)
                await conn.commit()
                return int(row["balance"])
            except Exception:
                await conn.rollback()
                raise

    async def transfer(self, from_id: int | str, to_id: int | str, amount: int, tax: int, *,
                       to_name: str | None = None, now: float | None = None) -> int | None:
        """Paiement : débite amount + taxe, crédite amount. Atomique. Renvoie le solde de l'émetteur ou None."""
        src, dst, now = str(from_id), str(to_id), time.time() if now is None else now
        amount, tax = max(0, int(amount)), max(0, int(tax))
        total = amount + tax
        conn = self.db.conn
        assert conn is not None
        async with self._lock():
            try:
                async with conn.execute(
                        "UPDATE economy_wallets SET balance = balance - ?, updated_ts = ?"
                        " WHERE user_id = ? AND balance >= ? RETURNING balance", (total, now, src, total)) as cur:
                    row = await cur.fetchone()
                if row is None:  # rien n'a été modifié : pas besoin d'annuler
                    return None
                for sql, params in self._ensure_sql(dst, to_name, None):
                    await conn.execute(sql, params)
                await conn.execute("UPDATE economy_wallets SET balance = balance + ?, updated_ts = ? WHERE user_id = ?",
                                   (amount, now, dst))
                tx = "INSERT INTO economy_transactions(ts, user_id, delta, reason, ref) VALUES (?, ?, ?, ?, ?)"
                await conn.execute(tx, (now, src, -amount, "pay_out", dst))
                await conn.execute(tx, (now, dst, amount, "pay_in", src))
                if tax:
                    await conn.execute(tx, (now, src, -tax, "tax", dst))
                await conn.commit()
                return int(row["balance"])
            except Exception:
                await conn.rollback()
                raise

    async def set_balance(self, user_id: int | str, value: int, reason: str = "admin_set", ref: str = "", *,
                          username: str | None = None, now: float | None = None) -> tuple[int, int]:
        """Fixe le solde (>= 0). Renvoie (ancien, nouveau)."""
        uid, value, now = str(user_id), max(0, int(value)), time.time() if now is None else now
        conn = self.db.conn
        assert conn is not None
        async with self._lock():
            try:
                for sql, params in self._ensure_sql(uid, username, None):
                    await conn.execute(sql, params)
                async with conn.execute("SELECT balance FROM economy_wallets WHERE user_id = ?", (uid,)) as cur:
                    old = int((await cur.fetchone())["balance"])
                await conn.execute("UPDATE economy_wallets SET balance = ?, updated_ts = ? WHERE user_id = ?",
                                   (value, now, uid))
                await conn.execute(
                    "INSERT INTO economy_transactions(ts, user_id, delta, reason, ref) VALUES (?, ?, ?, ?, ?)",
                    (now, uid, value - old, reason, str(ref)[:200]))
                await conn.commit()
                return old, value
            except Exception:
                await conn.rollback()
                raise

    async def take_up_to(self, user_id: int | str, amount: int, reason: str, ref: str = "",
                         now: float | None = None) -> tuple[int, int]:
        """Retire au plus ``amount`` (sans descendre sous 0). Renvoie (retiré, nouveau solde)."""
        uid, now = str(user_id), time.time() if now is None else now
        conn = self.db.conn
        assert conn is not None
        async with self._lock():
            try:
                async with conn.execute("SELECT balance FROM economy_wallets WHERE user_id = ?", (uid,)) as cur:
                    row = await cur.fetchone()
                old = int(row["balance"]) if row else 0
                taken = min(old, max(0, int(amount)))
                if taken:
                    await conn.execute("UPDATE economy_wallets SET balance = balance - ?, updated_ts = ? WHERE user_id = ?",
                                       (taken, now, uid))
                    await conn.execute(
                        "INSERT INTO economy_transactions(ts, user_id, delta, reason, ref) VALUES (?, ?, ?, ?, ?)",
                        (now, uid, -taken, reason, str(ref)[:200]))
                await conn.commit()
                return taken, old - taken
            except Exception:
                await conn.rollback()
                raise

    async def set_fields(self, user_id: int | str, **fields: Any) -> None:
        allowed = {"last_message_ts", "daily_day", "daily_streak", "work_ts", "username", "avatar_url"}
        cols = [k for k in fields if k in allowed]
        if not cols:
            return
        uid = str(user_id)
        stmts = self._ensure_sql(uid, None, None)
        stmts.append((f"UPDATE economy_wallets SET {', '.join(f'{c} = ?' for c in cols)} WHERE user_id = ?",
                      (*[fields[c] for c in cols], uid)))
        await self._run(stmts)

    # --- délais des jeux --------------------------------------------------------------------
    async def get_cooldown(self, user_id: int | str, key: str) -> float:
        row = await self.db.fetchone("SELECT ts FROM economy_cooldowns WHERE user_id = ? AND key = ?",
                                     (str(user_id), key))
        return float(row["ts"]) if row else 0.0

    async def set_cooldown(self, user_id: int | str, key: str, ts: float) -> None:
        await self._run([("INSERT INTO economy_cooldowns(user_id, key, ts) VALUES (?, ?, ?)"
                          " ON CONFLICT(user_id, key) DO UPDATE SET ts = excluded.ts", (str(user_id), key, float(ts)))])

    # --- lectures ---------------------------------------------------------------------------
    @staticmethod
    def _search(search: str | None) -> tuple[str, tuple]:
        q = (search or "").strip()
        if not q:
            return "", ()
        like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        return " AND (username LIKE ? ESCAPE '\\' OR user_id = ?)", (like, q)

    async def top(self, limit: int = 10, offset: int = 0, search: str | None = None) -> list[dict[str, Any]]:
        where, params = self._search(search)
        return await self.db.fetchall(
            f"SELECT * FROM economy_wallets WHERE 1=1{where} ORDER BY balance DESC, user_id ASC LIMIT ? OFFSET ?",
            (*params, int(limit), int(offset)))

    async def count(self, search: str | None = None) -> int:
        where, params = self._search(search)
        row = await self.db.fetchone(f"SELECT COUNT(*) AS n FROM economy_wallets WHERE 1=1{where}", params)
        return int(row["n"]) if row else 0

    async def rank(self, user_id: int | str) -> int | None:
        row = await self.wallet(user_id)
        if not row:
            return None
        above = await self.db.fetchone(
            "SELECT COUNT(*) AS n FROM economy_wallets WHERE balance > ? OR (balance = ? AND user_id < ?)",
            (row["balance"], row["balance"], row["user_id"]))
        return int(above["n"]) + 1

    async def stats(self, since: float) -> dict[str, int]:
        row = await self.db.fetchone(
            "SELECT COALESCE(SUM(balance), 0) AS supply, COUNT(*) AS wallets,"
            " COALESCE(MAX(balance), 0) AS richest FROM economy_wallets")
        act = await self.db.fetchone(
            "SELECT COUNT(DISTINCT user_id) AS active, COALESCE(SUM(CASE WHEN delta > 0 THEN delta END), 0) AS minted,"
            " COUNT(*) AS tx FROM economy_transactions WHERE ts >= ?", (float(since),))
        return {**{k: int(v or 0) for k, v in (row or {}).items()}, **{k: int(v or 0) for k, v in (act or {}).items()}}

    async def transactions(self, limit: int = 20, user_id: int | str | None = None) -> list[dict[str, Any]]:
        if user_id is not None:
            return await self.db.fetchall(
                "SELECT t.*, w.username FROM economy_transactions t LEFT JOIN economy_wallets w ON w.user_id = t.user_id"
                " WHERE t.user_id = ? ORDER BY t.ts DESC, t.id DESC LIMIT ?", (str(user_id), int(limit)))
        return await self.db.fetchall(
            "SELECT t.*, w.username FROM economy_transactions t LEFT JOIN economy_wallets w ON w.user_id = t.user_id"
            " ORDER BY t.ts DESC, t.id DESC LIMIT ?", (int(limit),))

    async def sum_since(self, user_id: int | str, reason: str, since: float) -> int:
        row = await self.db.fetchone(
            "SELECT COALESCE(SUM(-delta), 0) AS n FROM economy_transactions WHERE user_id = ? AND reason = ? AND ts >= ?",
            (str(user_id), reason, float(since)))
        return int(row["n"]) if row else 0

    async def earned_by_reason(self, since: float) -> list[dict[str, Any]]:
        return await self.db.fetchall(
            "SELECT reason, COALESCE(SUM(delta), 0) AS total, COUNT(*) AS n FROM economy_transactions"
            " WHERE ts >= ? GROUP BY reason ORDER BY total DESC", (float(since),))

    # --- boutique -----------------------------------------------------------------------------
    ITEM_FIELDS = ("name", "description", "kind", "price", "role_id", "duration_days", "duration_hours",
                   "xp_multiplier", "stock", "per_member_limit", "required_role", "enabled", "position", "emoji")

    async def items(self, only_enabled: bool = False) -> list[dict[str, Any]]:
        where = " WHERE enabled = 1" if only_enabled else ""
        return await self.db.fetchall(f"SELECT * FROM economy_shop_items{where} ORDER BY position ASC, price ASC, id ASC")

    async def item(self, item_id: int) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM economy_shop_items WHERE id = ?", (int(item_id),))

    async def save_item(self, data: dict[str, Any], item_id: int | None = None) -> int:
        cols = [k for k in self.ITEM_FIELDS if k in data]
        if item_id:
            await self._run([(f"UPDATE economy_shop_items SET {', '.join(f'{c} = ?' for c in cols)} WHERE id = ?",
                              (*[data[c] for c in cols], int(item_id)))])
            return int(item_id)
        await self._run([(f"INSERT INTO economy_shop_items({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
                          tuple(data[c] for c in cols))])
        row = await self.db.fetchone("SELECT MAX(id) AS id FROM economy_shop_items")
        return int(row["id"])

    async def delete_item(self, item_id: int) -> None:
        await self._run([("DELETE FROM economy_shop_items WHERE id = ?", (int(item_id),))])

    async def owned_count(self, user_id: int | str, item_id: int) -> int:
        row = await self.db.fetchone("SELECT COUNT(*) AS n FROM economy_purchases WHERE user_id = ? AND item_id = ?",
                                     (str(user_id), int(item_id)))
        return int(row["n"]) if row else 0

    async def buy(self, user_id: int | str, item: dict[str, Any], *, expires_at: float | None,
                  now: float | None = None) -> tuple[int | None, int | None]:
        """Débite le prix, décrémente le stock et enregistre l'achat, en une seule transaction.

        Renvoie (nouveau solde, id d'achat), ou (None, None) si solde ou stock insuffisant."""
        uid, now = str(user_id), time.time() if now is None else now
        price = int(item["price"])
        conn = self.db.conn
        assert conn is not None
        async with self._lock():
            try:
                if item.get("stock") is not None:
                    async with conn.execute(
                            "UPDATE economy_shop_items SET stock = stock - 1 WHERE id = ? AND stock > 0 RETURNING stock",
                            (int(item["id"]),)) as cur:
                        if await cur.fetchone() is None:
                            return None, None
                async with conn.execute(
                        "UPDATE economy_wallets SET balance = balance - ?, updated_ts = ?"
                        " WHERE user_id = ? AND balance >= ? RETURNING balance", (price, now, uid, price)) as cur:
                    row = await cur.fetchone()
                if row is None:  # solde insuffisant : on rend l'unité de stock réservée
                    if item.get("stock") is not None:
                        await conn.execute("UPDATE economy_shop_items SET stock = stock + 1 WHERE id = ?",
                                           (int(item["id"]),))
                        await conn.commit()
                    return None, None
                cur = await conn.execute(
                    "INSERT INTO economy_purchases(ts, user_id, item_id, item_name, kind, price, role_id, multiplier,"
                    " expires_at, active) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)",
                    (now, uid, int(item["id"]), item["name"], item["kind"], price, str(item.get("role_id") or ""),
                     float(item.get("xp_multiplier") or 1), expires_at))
                purchase_id = cur.lastrowid
                await conn.execute(
                    "INSERT INTO economy_transactions(ts, user_id, delta, reason, ref) VALUES (?, ?, ?, ?, ?)",
                    (now, uid, -price, "shop", f"item:{item['id']}"))
                await conn.commit()
                return int(row["balance"]), int(purchase_id)
            except Exception:
                await conn.rollback()
                raise

    async def inventory(self, user_id: int | str) -> list[dict[str, Any]]:
        return await self.db.fetchall(
            "SELECT * FROM economy_purchases WHERE user_id = ? AND active = 1 ORDER BY ts DESC", (str(user_id),))

    async def expired_purchases(self, now: float) -> list[dict[str, Any]]:
        return await self.db.fetchall(
            "SELECT * FROM economy_purchases WHERE active = 1 AND expires_at IS NOT NULL AND expires_at <= ?",
            (float(now),))

    async def deactivate_purchase(self, purchase_id: int) -> None:
        await self._run([("UPDATE economy_purchases SET active = 0 WHERE id = ?", (int(purchase_id),))])

    async def deactivate_kind(self, user_id: int | str, kind: str, keep_id: int | None = None) -> list[dict[str, Any]]:
        rows = await self.db.fetchall(
            "SELECT * FROM economy_purchases WHERE user_id = ? AND kind = ? AND active = 1 AND id != ?",
            (str(user_id), kind, int(keep_id or 0)))
        if rows:
            await self._run([("UPDATE economy_purchases SET active = 0 WHERE id = ?", (r["id"],)) for r in rows])
        return rows

    async def active_boost(self, user_id: int | str, now: float) -> float:
        row = await self.db.fetchone(
            "SELECT MAX(multiplier) AS m FROM economy_purchases WHERE user_id = ? AND kind = 'xp_boost' AND active = 1"
            " AND expires_at > ?", (str(user_id), float(now)))
        return float(row["m"]) if row and row["m"] else 1.0

    async def sales(self) -> dict[int, int]:
        rows = await self.db.fetchall("SELECT item_id, COUNT(*) AS n FROM economy_purchases GROUP BY item_id")
        return {int(r["item_id"]): int(r["n"]) for r in rows}

    # --- parties (blackjack, duel) --------------------------------------------------------
    async def create_game(self, kind: str, user_id: int | str, bet: int, state: str, expires_ts: float, *,
                          other_id: str = "", channel_id: str = "", now: float | None = None) -> int:
        now = time.time() if now is None else now
        await self._run([("INSERT INTO economy_games(kind, user_id, other_id, bet, state, status, channel_id,"
                          " created_ts, expires_ts) VALUES (?, ?, ?, ?, ?, 'open', ?, ?, ?)",
                          (kind, str(user_id), str(other_id), int(bet), state, str(channel_id), now, float(expires_ts)))])
        row = await self.db.fetchone("SELECT MAX(id) AS id FROM economy_games WHERE kind = ? AND user_id = ?",
                                     (kind, str(user_id)))
        return int(row["id"])

    async def game(self, game_id: int) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM economy_games WHERE id = ?", (int(game_id),))

    async def update_game(self, game_id: int, **fields: Any) -> None:
        allowed = {"state", "status", "message_id", "channel_id", "expires_ts"}
        cols = [k for k in fields if k in allowed]
        await self._run([(f"UPDATE economy_games SET {', '.join(f'{c} = ?' for c in cols)} WHERE id = ?",
                          (*[fields[c] for c in cols], int(game_id)))])

    async def close_game(self, game_id: int, status: str, expect: str = "open") -> bool:
        """Passe la partie de ``expect`` à ``status`` : True seulement pour le premier appelant (anti double clic)."""
        res = await self._run([("UPDATE economy_games SET status = ? WHERE id = ? AND status = ? RETURNING id",
                                (status, int(game_id), expect))])
        return bool(res[0])

    async def expired_games(self, now: float) -> list[dict[str, Any]]:
        return await self.db.fetchall("SELECT * FROM economy_games WHERE status IN ('open', 'busy') AND expires_ts <= ?",
                                      (float(now),))

    # --- défi du jour -------------------------------------------------------------------------
    async def quiz_answer(self, day: str, user_id: int | str) -> dict[str, Any] | None:
        return await self.db.fetchone("SELECT * FROM economy_quiz_answers WHERE day = ? AND user_id = ?",
                                      (day, str(user_id)))

    async def record_quiz(self, day: str, user_id: int | str, correct: bool, now: float) -> bool:
        """Enregistre la réponse ; False si le membre a déjà répondu aujourd'hui."""
        res = await self._run([("INSERT OR IGNORE INTO economy_quiz_answers(day, user_id, correct, ts)"
                                " VALUES (?, ?, ?, ?) RETURNING user_id", (day, str(user_id), int(correct), float(now)))])
        return bool(res[0])

    async def quiz_winners(self, day: str) -> list[dict[str, Any]]:
        return await self.db.fetchall(
            "SELECT * FROM economy_quiz_answers WHERE day = ? AND correct = 1 ORDER BY ts ASC", (day,))

    # --- méta -----------------------------------------------------------------------------
    async def meta(self, key: str) -> str | None:
        row = await self.db.fetchone("SELECT value FROM economy_meta WHERE key = ?", (key,))
        return row["value"] if row else None

    async def set_meta(self, key: str, value: str) -> None:
        await self._run([("INSERT INTO economy_meta(key, value) VALUES (?, ?)"
                          " ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, str(value)))])
