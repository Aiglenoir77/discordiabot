"""Paris en monnaie virtuelle sur les parties en cours (mélangé à LolModule : BetsMixin).

Le débit et le crédit passent par le module économie (core.modules["economy"]) : la mise est débitée et le pari
enregistré dans la même transaction (economy.repo.debit(extra=...)) ; chaque paiement ou remboursement met à
jour le pari dans la transaction du crédit (WHERE status = 'open' : jamais payé deux fois).
"""
from __future__ import annotations

import asyncio
import logging
import sqlite3
from typing import Any

from . import logic
from discordiabot.i18n import _, lazy_gettext

log = logging.getLogger("discordiabot.lol")

BETS_DEFAULTS: dict[str, Any] = {
    "bets_enabled": False,  # actif seulement si le module économie l'est aussi
    "bets_window_minutes": 5,
    "bets_min": 10,
    "bets_max": 500,
    "bets_block_players": True,
    "bets_odds_mode": "fixed",  # fixed | ranks
    "bets_odds": 1.9,
}
#: partie jamais résolue après ce délai → mises remboursées
BET_TIMEOUT = 2 * 3600
SIDES = {"w": lazy_gettext("Victoire"), "l": lazy_gettext("Défaite")}

BETS_SCHEMA = """
CREATE TABLE IF NOT EXISTS lol_bet_games (
    game_key   TEXT PRIMARY KEY,
    opened_at  REAL NOT NULL,
    closes_at  REAL NOT NULL,
    team_id    INTEGER NOT NULL DEFAULT 100,
    odds_win   REAL NOT NULL,
    odds_loss  REAL NOT NULL,
    excluded   TEXT NOT NULL DEFAULT '',
    status     TEXT NOT NULL DEFAULT 'open',
    resolved_at REAL
);
CREATE TABLE IF NOT EXISTS lol_bets (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    game_key  TEXT NOT NULL,
    user_id   TEXT NOT NULL,
    side      TEXT NOT NULL,
    amount    INTEGER NOT NULL,
    odds      REAL NOT NULL,
    placed_at REAL NOT NULL,
    status    TEXT NOT NULL DEFAULT 'open',
    payout    INTEGER NOT NULL DEFAULT 0,
    UNIQUE (game_key, user_id)
);
CREATE INDEX IF NOT EXISTS lol_bets_game ON lol_bets(game_key);
"""


class BetError(Exception):
    """Pari impossible (message prêt à afficher)."""


def rank_odds(friend_avg: float | None, enemy_avg: float | None, fixed: float) -> tuple[float, float]:
    """Cotes (victoire, défaite) des membres : fixes, ou dérivées de l'écart de rang moyen (400 points = 1 palier)."""
    if friend_avg is None or enemy_avg is None:
        return fixed, fixed
    p = 1 / (1 + 10 ** ((enemy_avg - friend_avg) / 800))
    clamp = lambda x: round(min(4.0, max(1.15, x)), 2)  # noqa: E731
    return clamp(0.95 / p), clamp(0.95 / (1 - p))


def team_points(players: list[dict[str, Any]], ranks: dict[str, Any]) -> float | None:
    pts = [logic.rank_points(e.get("tier"), e.get("rank"), e.get("leaguePoints"))
           for e in (ranks.get(p.get("puuid")) for p in players) if e]
    pts = [x for x in pts if x is not None]
    return sum(pts) / len(pts) if pts else None


class BetsMixin:
    _bet_lock_obj: asyncio.Lock | None = None

    @property
    def _bet_lock(self) -> asyncio.Lock:
        if self._bet_lock_obj is None:
            self._bet_lock_obj = asyncio.Lock()
        return self._bet_lock_obj

    async def economy(self) -> Any | None:
        """Module économie s'il est chargé et actif."""
        eco = self.core.modules.get("economy")
        if eco is None or not hasattr(eco, "repo"):
            return None
        try:
            return eco if await eco.is_enabled() else None
        except Exception:  # noqa: BLE001
            return None

    async def bets_active(self, cfg: dict[str, Any] | None = None) -> bool:
        cfg = cfg or await self.get_config()
        return bool(cfg.get("bets_enabled")) and await self.economy() is not None

    async def _money(self, n: int) -> str:
        eco = await self.economy()
        try:
            return await eco.money(n) if eco is not None and hasattr(eco, "money") else _("%(n)s Pièces", n=n)
        except Exception:  # noqa: BLE001
            return _("%(n)s Pièces", n=n)

    async def open_bets(self, key: str, game: dict[str, Any], friends: list[dict[str, Any]],
                        ranks: dict[str, Any], cfg: dict[str, Any], now: float) -> bool:
        """Ouvre les paris d'une partie annoncée. Rien si les membres sont dans les deux équipes."""
        parts = game.get("participants") or []
        by_puuid = {p.get("puuid"): p for p in parts}
        teams = {by_puuid[f["puuid"]].get("teamId") for f in friends if f["puuid"] in by_puuid}
        if len(teams) != 1:
            return False
        team = int(teams.pop() or 100)
        fixed = float(cfg.get("bets_odds") or 1.9)
        if cfg.get("bets_odds_mode") == "ranks":
            ow, ol = rank_odds(team_points([p for p in parts if p.get("teamId") == team], ranks or {}),
                               team_points([p for p in parts if p.get("teamId") != team], ranks or {}), fixed)
        else:
            ow = ol = fixed
        excluded = [r["user_id"] for r in await self.repo.all() if r["puuid"] in by_puuid]
        window = max(1.0, float(cfg.get("bets_window_minutes") or 5)) * 60
        await self.core.db.execute(
            "INSERT OR IGNORE INTO lol_bet_games(game_key, opened_at, closes_at, team_id, odds_win, odds_loss, excluded)"
            " VALUES (?,?,?,?,?,?,?)", (key, now, now + window, team, ow, ol, ",".join(map(str, excluded))))
        return True

    async def bet_game(self, key: str) -> dict[str, Any] | None:
        return await self.core.db.fetchone("SELECT * FROM lol_bet_games WHERE game_key = ?", (key,))

    async def bets_for(self, key: str) -> list[dict[str, Any]]:
        return await self.core.db.fetchall("SELECT * FROM lol_bets WHERE game_key = ? ORDER BY id", (key,))

    async def place_bet(self, user_id: Any, key: str, side: str, amount: int, *, now: float | None = None) -> dict:
        """Débite la mise et enregistre le pari (atomique). Lève BetError."""
        now = now or logic.now_ts()
        cfg = await self.get_config()
        eco = await self.economy()
        if eco is None or not cfg.get("bets_enabled"):
            raise BetError(_("Les paris sont désactivés."))
        if side not in SIDES:
            raise BetError(_("Pari inconnu."))
        g = await self.bet_game(key)
        if not g or g["status"] != "open" or now > float(g["closes_at"]):
            raise BetError(_("Les paris sur cette partie sont fermés."))
        uid = str(user_id)
        if cfg.get("bets_block_players", True) and uid in (g.get("excluded") or "").split(","):
            raise BetError(_("Tu joues dans cette partie : impossible de parier dessus."))
        lo, hi = int(cfg.get("bets_min") or 1), int(cfg.get("bets_max") or 500)
        if not lo <= int(amount) <= hi:
            raise BetError(_("La mise doit être comprise entre %(lo)s et %(hi)s.", lo=lo, hi=hi))
        if await self.core.db.fetchone("SELECT 1 AS x FROM lol_bets WHERE game_key = ? AND user_id = ?", (key, uid)):
            raise BetError(_("Tu as déjà parié sur cette partie."))
        odds = float(g["odds_win"] if side == "w" else g["odds_loss"])
        insert = ("INSERT INTO lol_bets(game_key, user_id, side, amount, odds, placed_at) VALUES (?,?,?,?,?,?)",
                  (key, uid, side, int(amount), odds, now))
        try:
            balance = await eco.repo.debit(uid, int(amount), _("Pari League of Legends"), f"lolbet:{key}",
                                           extra=[insert], now=now)
        except sqlite3.IntegrityError:
            raise BetError(_("Tu as déjà parié sur cette partie.")) from None
        if balance is None:
            raise BetError(_("Solde insuffisant."))
        return {"side": side, "amount": int(amount), "odds": odds, "balance": balance}

    async def settle_bets(self, key: str, winner: str | None, now: float | None = None) -> list[str]:
        """Paie (winner = 'w'/'l') ou rembourse (None) les paris ouverts. Renvoie les lignes du récap."""
        now = now or logic.now_ts()
        g = await self.bet_game(key)
        if not g or g["status"] == "settled":
            return []
        eco = await self.economy()
        if eco is None:
            log.warning("lol : paris de %s non réglés (économie inactive)", key)
            return []
        lines: list[str] = []
        async with self._bet_lock:
            lost = 0
            for b in await self.bets_for(key):
                if b["status"] != "open":
                    continue
                if winner is None:
                    pay, status = int(b["amount"]), "refunded"
                elif b["side"] == winner:
                    pay, status = int(int(b["amount"]) * float(b["odds"])), "won"
                else:
                    pay, status = 0, "lost"
                upd = ("UPDATE lol_bets SET status = ?, payout = ? WHERE id = ? AND status = 'open'",
                       (status, pay, b["id"]))
                if pay > 0:
                    reason = _("Remboursement pari LoL") if status == "refunded" else _("Gain pari LoL")
                    await eco.repo.credit(b["user_id"], pay, reason, f"lolbet:{key}", extra=[upd], now=now)
                else:
                    await self.core.db.execute(*upd)
                    lost += 1
                if status == "won":
                    lines.append(f"🏆 <@{b['user_id']}> +{await self._money(pay)}")
                elif status == "refunded":
                    lines.append(_("↩️ <@%(user_id)s> remboursé (%(v)s)", user_id=b['user_id'], v=await self._money(pay)))
            if lost:
                lines.append(_("💸 %(lost)s pari%(v)s perdu%(v)s", lost=lost, v='s' if lost > 1 else ''))
            await self.core.db.execute("UPDATE lol_bet_games SET status = 'settled', resolved_at = ? WHERE game_key = ?",
                                       (now, key))
        return lines

    async def bets_sweep(self, now: float) -> int:
        """Parties jamais résolues sous 2 h : mises remboursées. Aucun appel Riot."""
        rows = await self.core.db.fetchall(
            "SELECT game_key FROM lol_bet_games WHERE status != 'settled' AND opened_at < ?", (now - BET_TIMEOUT,))
        n = 0
        for r in rows:
            if await self.economy() is None:
                break
            await self.settle_bets(r["game_key"], None, now)
            n += 1
        return n
