"""Ligue interne des parties personnalisées 5v5 : enregistrement des résultats, Elo, saisons mensuelles.

Mélangé à LolModule (LeagueMixin). Le classement d'une saison est toujours recalculé en rejouant ses matchs
terminés (elo.replay) : annuler un match = changer son statut puis recalculer.
"""
from __future__ import annotations

import json
import logging
from typing import Any

import discord

from . import elo, logic
from discordiabot.i18n import _

log = logging.getLogger("discordiabot.lol")

LEAGUE_DEFAULTS: dict[str, Any] = {
    "league_enabled": True,
    "league_start": "fixed",  # fixed = 1000 ; rank = dérivé du rang solo
    "league_k": elo.DEFAULT_K,
    "league_k_new": elo.DEFAULT_K_NEW,
    "league_provisional": elo.DEFAULT_PROVISIONAL,
    "league_reset_factor": elo.DEFAULT_RESET_FACTOR,
    "league_balance": True,
    "league_min_games": 3,
    "league_channel": "",
    "league_champion_role": "",
    "league_champion_user": "",
    "league_season": "",
}


class LeagueError(Exception):
    """Action de ligue impossible (message prêt à afficher)."""


def _split(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {"blue": [], "red": []}
    for r in rows:
        out.setdefault(r["team"], []).append(r)
    return out


class LeagueMixin:
    # --- réglages ------------------------------------------------------------------------------------
    @staticmethod
    def league_params(cfg: dict[str, Any]) -> dict[str, int]:
        return {"k": int(cfg.get("league_k") or elo.DEFAULT_K),
                "k_new": int(cfg.get("league_k_new") or elo.DEFAULT_K_NEW),
                "provisional": int(cfg.get("league_provisional") if cfg.get("league_provisional") is not None
                                   else elo.DEFAULT_PROVISIONAL)}

    def current_season(self, now: float | None = None) -> str:
        return elo.season_key(self._local(now or logic.now_ts()))

    async def active_season(self) -> str:
        """Saison en cours : celle enregistrée par la clôture, sinon la plus récente jouée, sinon le mois courant."""
        cfg = await self.get_config()
        if cfg.get("league_season"):
            return str(cfg["league_season"])
        row = await self.core.db.fetchone("SELECT MAX(season) AS s FROM lol_custom_matches WHERE status = 'done'")
        return (row or {}).get("s") or self.current_season()

    async def league_channel_id(self, cfg: dict[str, Any]) -> str:
        return str(cfg.get("league_channel") or cfg.get("recap_channel") or "")

    @staticmethod
    def can_manage(member: Any, created_by: Any = None) -> bool:
        """Organisateur de la partie ou modérateur (gérer les messages / exclure temporairement / gérer le serveur)."""
        if created_by is not None and str(getattr(member, "id", "")) == str(created_by):
            return True
        p = getattr(member, "guild_permissions", None)
        return bool(p and (p.manage_messages or p.moderate_members or p.manage_guild or p.administrator))

    # --- matchs ----------------------------------------------------------------------------------------
    async def create_custom_match(self, blue: list[tuple[str, str]], red: list[tuple[str, str]], created_by: Any,
                                  now: float | None = None) -> int:
        db = self.core.db
        mid = await db.execute("INSERT INTO lol_custom_matches(created_at, created_by) VALUES (?, ?)",
                               (now or logic.now_ts(), str(created_by)))
        await self.set_custom_teams(mid, blue, red)
        return int(mid)

    async def set_custom_teams(self, mid: int, blue: list[tuple[str, str]], red: list[tuple[str, str]]) -> None:
        db = self.core.db
        await db.execute("DELETE FROM lol_custom_players WHERE match_id = ?", (mid,))
        for team, players in (("blue", blue), ("red", red)):
            for uid, name in players:
                await db.execute("INSERT OR REPLACE INTO lol_custom_players(match_id, user_id, team, name) "
                                 "VALUES (?,?,?,?)", (mid, str(uid), team, str(name or uid)[:64]))

    async def set_custom_message(self, mid: int, channel_id: Any, message_id: Any) -> None:
        await self.core.db.execute("UPDATE lol_custom_matches SET channel_id = ?, message_id = ? WHERE id = ?",
                                   (str(channel_id) if channel_id else None, str(message_id) if message_id else None,
                                    mid))

    async def custom_match(self, mid: Any) -> dict[str, Any] | None:
        try:
            mid = int(mid)
        except (TypeError, ValueError):
            return None
        row = await self.core.db.fetchone("SELECT * FROM lol_custom_matches WHERE id = ?", (mid,))
        if not row:
            return None
        players = await self.core.db.fetchall("SELECT * FROM lol_custom_players WHERE match_id = ? "
                                              "ORDER BY team, rowid", (mid,))
        return {**row, **_split(players)}

    async def pending_matches(self, limit: int = 20) -> list[dict[str, Any]]:
        rows = await self.core.db.fetchall("SELECT id FROM lol_custom_matches WHERE status = 'pending' "
                                           "ORDER BY created_at DESC LIMIT ?", (limit,))
        return [m for m in [await self.custom_match(r["id"]) for r in rows] if m]

    async def recent_custom_matches(self, limit: int = 20, season: str | None = None) -> list[dict[str, Any]]:
        where, args = ("AND season = ?", (season,)) if season else ("", ())
        rows = await self.core.db.fetchall(
            f"SELECT id FROM lol_custom_matches WHERE status IN ('done', 'cancelled') {where} "
            "ORDER BY decided_at DESC, id DESC LIMIT ?", (*args, limit))
        return [m for m in [await self.custom_match(r["id"]) for r in rows] if m]

    async def _ensure_base(self, season: str, uids: list[str], cfg: dict[str, Any]) -> None:
        """Elo de départ figé à la première partie de la saison (1000 ou dérivé du rang solo)."""
        unranked = int(cfg.get("unranked_value") or logic.DEFAULT_UNRANKED_VALUE)
        for uid in uids:
            if await self.core.db.fetchone("SELECT 1 AS x FROM lol_custom_base WHERE season = ? AND user_id = ?",
                                           (season, uid)):
                continue
            row = await self.repo.get(uid)
            value = logic.rank_points(row.get("solo_tier"), row.get("solo_division"), row.get("solo_lp")) if row else None
            start = elo.initial_rating(value, str(cfg.get("league_start") or "fixed"), unranked)
            await self.core.db.execute("INSERT OR IGNORE INTO lol_custom_base(season, user_id, rating) VALUES (?,?,?)",
                                       (season, uid, start))

    async def record_result(self, mid: Any, winner: str, *, by: str = "", source: str = "web",
                            now: float | None = None, riot_match_id: str | None = None) -> dict[str, Any]:
        """Enregistre le vainqueur (« blue »/« red ») ou annule la partie en attente (« cancel »). Lève LeagueError."""
        m = await self.custom_match(mid)
        if not m:
            raise LeagueError(_("Partie de ligue introuvable."))
        if m["status"] != "pending":
            raise LeagueError(_("Le résultat de cette partie est déjà enregistré."))
        now = now or logic.now_ts()
        db = self.core.db
        if winner == "cancel":
            await db.execute("UPDATE lol_custom_matches SET status = 'void', decided_at = ?, decided_by = ? "
                             "WHERE id = ?", (now, by[:100], m["id"]))
            return await self.custom_match(m["id"])
        if winner not in elo.TEAMS:
            raise LeagueError(_("Vainqueur inconnu."))
        if not m["blue"] or not m["red"]:
            raise LeagueError(_("Chaque équipe doit compter au moins un joueur."))
        cfg = await self.get_config()
        season = self.current_season(now)
        await self._ensure_base(season, [p["user_id"] for p in m["blue"] + m["red"]], cfg)
        await db.execute("UPDATE lol_custom_matches SET status = 'done', winner = ?, season = ?, decided_at = ?, "
                         "decided_by = ?, source = ?, riot_match_id = ? WHERE id = ?",
                         (winner, season, now, by[:100], source, riot_match_id, m["id"]))
        await self.recalc_season(season)
        return await self.custom_match(m["id"])

    async def cancel_result(self, mid: Any, *, by: str = "") -> dict[str, Any]:
        """Annulation par un modérateur d'un match enregistré : retiré du classement, saison recalculée."""
        m = await self.custom_match(mid)
        if not m or m["status"] != "done":
            raise LeagueError(_("Seul un match enregistré peut être annulé."))
        await self.core.db.execute("UPDATE lol_custom_matches SET status = 'cancelled', cancelled_by = ? WHERE id = ?",
                                   (by[:100], m["id"]))
        await self.core.db.execute("UPDATE lol_custom_players SET rating_before = NULL, rating_after = NULL, "
                                   "delta = NULL WHERE match_id = ?", (m["id"],))
        await self.recalc_season(m["season"])
        return await self.custom_match(m["id"])

    # --- calcul ----------------------------------------------------------------------------------------
    async def _season_replay(self, season: str) -> dict[str, Any]:
        cfg = await self.get_config()
        db = self.core.db
        rows = await db.fetchall("SELECT id, winner FROM lol_custom_matches WHERE season = ? AND status = 'done' "
                                 "ORDER BY decided_at, id", (season,))
        matches = []
        for r in rows:
            players = await db.fetchall("SELECT user_id, team FROM lol_custom_players WHERE match_id = ?", (r["id"],))
            matches.append({"id": r["id"], "winner": r["winner"],
                            "blue": [p["user_id"] for p in players if p["team"] == "blue"],
                            "red": [p["user_id"] for p in players if p["team"] == "red"]})
        base = {r["user_id"]: float(r["rating"])
                for r in await db.fetchall("SELECT user_id, rating FROM lol_custom_base WHERE season = ?", (season,))}
        career = {r["user_id"]: int(r["n"]) for r in await db.fetchall(
            "SELECT p.user_id, COUNT(*) AS n FROM lol_custom_players p JOIN lol_custom_matches m ON m.id = p.match_id "
            "WHERE m.status = 'done' AND m.season < ? GROUP BY p.user_id", (season,))}
        result = elo.replay(matches, base, {}, career, **self.league_params(cfg))
        result["base"] = base
        return result

    async def recalc_season(self, season: str) -> dict[str, Any]:
        result = await self._season_replay(season)
        for mid, rows in result["per_match"].items():
            for uid, (before, after, delta) in rows.items():
                await self.core.db.execute("UPDATE lol_custom_players SET rating_before = ?, rating_after = ?, "
                                           "delta = ? WHERE match_id = ? AND user_id = ?",
                                           (before, after, delta, mid, uid))
        return result

    async def _names(self) -> dict[str, str]:
        names = {r["user_id"]: r["name"] for r in await self.core.db.fetchall(
            "SELECT user_id, name FROM lol_custom_players ORDER BY match_id")}
        for r in await self.repo.all():
            names[r["user_id"]] = r.get("display_name") or r.get("game_name") or names.get(r["user_id"], "")
        return names

    async def league_standings(self, season: str | None = None) -> list[dict[str, Any]]:
        season = season or await self.active_season()
        res = await self._season_replay(season)
        rows = elo.standings(res["ratings"], res["stats"])
        names = await self._names()
        for r in rows:
            r["name"] = names.get(r["user_id"]) or r["user_id"]
        return rows

    async def player_elo(self, uid: Any) -> tuple[float, int]:
        """(Elo actuel, parties internes jouées au total) d'un membre."""
        res = await self._season_replay(await self.active_season())
        uid = str(uid)
        rating = res["ratings"].get(uid, res["base"].get(uid, elo.DEFAULT_RATING))
        return rating, res["games"].get(uid, 0)

    async def member_league_stats(self, uid: Any) -> dict[str, Any]:
        rows = await self.league_standings()
        me = next((r for r in rows if r["user_id"] == str(uid)), None)
        rating, career = await self.player_elo(uid)
        return {"row": me, "rating": round(rating), "career": career, "total": len(rows)}

    # --- détection automatique ------------------------------------------------------------------------
    async def league_auto_detect(self, match: dict[str, Any], now: float | None = None) -> dict[str, Any] | None:
        """Partie personnalisée déjà récupérée : enregistre le résultat d'une partie de ligue en attente qui correspond."""
        info = match.get("info") or {}
        if info.get("queueId") != elo.CUSTOM_QUEUE and info.get("gameType") != "CUSTOM_GAME":
            return None
        cfg = await self.get_config()
        if not cfg.get("league_enabled", True):
            return None
        end = logic.match_end_ts(info) or 0
        for m in await self.pending_matches(50):
            if end and end < float(m["created_at"]) - 600:
                continue  # partie jouée avant la composition des équipes
            sides = {}
            for team in elo.TEAMS:
                sides[team] = [r["puuid"] for r in [await self.repo.get(p["user_id"]) for p in m[team]] if r]
            winner = elo.detect_winner(match, sides["blue"], sides["red"])
            if winner:
                mid_riot = (match.get("metadata") or {}).get("matchId")
                done = await self.record_result(m["id"], winner, by=_("détection automatique"), source="auto",
                                                now=now, riot_match_id=mid_riot)
                await self.announce_result(done)
                return done
        return None

    async def announce_result(self, m: dict[str, Any]) -> bool:
        from .embeds import league_result
        cfg = await self.get_config()
        channel_id = m.get("channel_id") or await self.league_channel_id(cfg)
        try:
            await self._send(cfg, channel_id=channel_id, embed=league_result(m))
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("lol : résultat de ligue non annoncé (%s)", exc)
            return False

    # --- saisons -----------------------------------------------------------------------------------------
    async def league_tick(self, now: float) -> bool:
        """Changement de mois : clôture de la saison précédente (une seule fois)."""
        cfg = await self.get_config()
        current = self.current_season(now)
        previous = cfg.get("league_season") or ""
        if previous == current:
            return False
        if not previous:
            await self.update_config(league_season=current)
            return False
        await self.close_season(previous, current, now)
        return True

    async def seasons(self) -> list[dict[str, Any]]:
        rows = await self.core.db.fetchall("SELECT * FROM lol_custom_seasons ORDER BY season DESC")
        out = []
        for r in rows:
            try:
                standings = json.loads(r["standings"])
            except ValueError:
                standings = []
            out.append({**r, "standings": standings, "label": elo.season_label(r["season"])})
        return out

    async def close_season(self, old: str, new: str, now: float) -> dict[str, Any] | None:
        """Archive le classement, réinitialisation douce vers 1000, podium annoncé, rôle de champion déplacé."""
        await self.update_config(league_season=new)  # d'abord : jamais deux clôtures
        cfg = await self.get_config()
        rows = await self.league_standings(old)
        res = await self._season_replay(old)
        factor = float(cfg.get("league_reset_factor") if cfg.get("league_reset_factor") is not None
                       else elo.DEFAULT_RESET_FACTOR)
        ratings = {**res["base"], **res["ratings"]}
        for uid, rating in ratings.items():
            await self.core.db.execute("INSERT OR REPLACE INTO lol_custom_base(season, user_id, rating) VALUES (?,?,?)",
                                       (new, uid, elo.soft_reset(rating, factor)))
        if not rows:
            return None
        champion = rows[0]["user_id"]
        await self.core.db.execute(
            "INSERT OR REPLACE INTO lol_custom_seasons(season, closed_at, champion_id, standings) VALUES (?,?,?,?)",
            (old, now, champion, json.dumps(rows, ensure_ascii=False, default=str)))
        await self.swap_champion_role(cfg, champion)
        from .embeds import league_podium
        try:
            await self._send(cfg, channel_id=await self.league_channel_id(cfg),
                             embed=league_podium(elo.season_label(old), rows[:3]))
        except Exception as exc:  # noqa: BLE001
            log.warning("lol : podium de saison non annoncé (%s)", exc)
        return {"season": old, "champion": champion, "standings": rows}

    async def swap_champion_role(self, cfg: dict[str, Any], champion: str) -> bool:
        """Rôle existant « Champion de la ligue » : retiré au précédent champion, donné au nouveau. Ne crée rien."""
        await self.update_config(league_champion_user=champion)
        role_id = str(cfg.get("league_champion_role") or "")
        guild = self.core.guild()
        if not role_id.isdigit() or guild is None:
            return False
        role = guild.get_role(int(role_id))
        if role is None:
            return False
        try:
            for member in list(getattr(role, "members", []) or []):
                if str(member.id) != champion:
                    await member.remove_roles(role, reason=_("Ligue interne : nouveau champion"))
            prev = str(cfg.get("league_champion_user") or "")
            if prev and prev != champion:
                m = guild.get_member(int(prev)) if prev.isdigit() else None
                if m is not None and role in getattr(m, "roles", []):
                    await m.remove_roles(role, reason=_("Ligue interne : nouveau champion"))
            new = guild.get_member(int(champion)) if champion.isdigit() else None
            if new is not None:
                await new.add_roles(role, reason=_("Ligue interne : champion de la saison"))
        except discord.HTTPException as exc:
            log.warning("lol : rôle de champion impossible (%s)", exc)
            return False
        return True
