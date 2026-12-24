"""Défis hebdomadaires League of Legends, récompensés en monnaie virtuelle (mélangé à LolModule : ChallengesMixin).

Partie pure (sans réseau ni base) : semaine (lundi 00:00 → lundi suivant 00:00, fuseau de l'instance), catalogue de défis,
tirage déterministe (graine = semaine ISO), progression d'un défi à partir des parties du membre, séries de semaines.
Partie mixin : tables, évaluation, paiement unique via l'économie, annonces, récap, données des pages.
"""
from __future__ import annotations

import asyncio
import json
import logging
import random
import sqlite3
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from . import logic
from .clock import NAME as TZ
from .evenings import MONTHS_SHORT as MONTHS
from discordiabot.i18n import _, lazy_gettext

log = logging.getLogger("discordiabot.lol")

TIERS = ("easy", "medium", "hard")
TIER_LABEL = {"easy": lazy_gettext("Facile"), "medium": lazy_gettext("Moyen"), "hard": lazy_gettext("Difficile")}
TIER_EMOJI = {"easy": "🟢", "medium": "🟠", "hard": "🔴"}
BONUS_SLOT = 3
#: délai après la fin d'une semaine pendant lequel ses dernières parties comptent encore, avant le récap
GRACE = 3600.0
#: une semaine terminée depuis plus longtemps n'est plus récapitulée (marquée sans message)
RECAP_MAX_AGE = 10 * 86400.0

CHALLENGE_DEFAULTS: dict[str, Any] = {
    "challenges_enabled": None,  # None = automatique (actif si le module économie l'est) ; True / False = forcé
    "challenge_reward_easy": 50,
    "challenge_reward_medium": 100,
    "challenge_reward_hard": 200,
    "challenge_bonus": 150,
    "challenge_channel": "",
    "challenges_announce": True,
}

CHALLENGE_SCHEMA = """
CREATE TABLE IF NOT EXISTS lol_challenges_weeks (
    week      TEXT PRIMARY KEY,
    start_ts  REAL NOT NULL,
    end_ts    REAL NOT NULL,
    challenges TEXT NOT NULL,
    bonus     INTEGER NOT NULL DEFAULT 0,
    redraw    INTEGER NOT NULL DEFAULT 0,
    drawn_at  REAL NOT NULL,
    announced_at REAL,
    recap_at  REAL
);
CREATE TABLE IF NOT EXISTS lol_challenge_progress (
    week       TEXT NOT NULL,
    user_id    TEXT NOT NULL,
    slot       INTEGER NOT NULL,
    value      INTEGER NOT NULL DEFAULT 0,
    done_at    REAL,
    updated_at REAL NOT NULL,
    PRIMARY KEY (week, user_id, slot)
);
CREATE TABLE IF NOT EXISTS lol_challenge_claims (
    week       TEXT NOT NULL,
    user_id    TEXT NOT NULL,
    slot       INTEGER NOT NULL,
    amount     INTEGER NOT NULL DEFAULT 0,
    status     TEXT NOT NULL DEFAULT 'pending',
    created_at REAL NOT NULL,
    announced_at REAL,
    PRIMARY KEY (week, user_id, slot)
);
CREATE INDEX IF NOT EXISTS lol_challenge_claims_week ON lol_challenge_claims(week);
"""


class ChallengeError(Exception):
    """Action de défi impossible (message prêt à afficher)."""


# --- semaine ---------------------------------------------------------------------------------------------
def _zone(tz: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(tz or TZ)
    except Exception:  # noqa: BLE001
        return ZoneInfo(TZ)


def week_bounds(now: float, tz: str | None = TZ) -> dict[str, Any]:
    """Semaine locale contenant `now` : lundi 00:00 inclus → lundi suivant 00:00 exclu (heure légale : une semaine
    de changement d'heure dure 167 ou 169 h). Clé = semaine ISO « 2026-W49 »."""
    zone = _zone(tz)
    local = datetime.fromtimestamp(now, zone)
    monday = (local - timedelta(days=local.weekday())).date()
    nxt = monday + timedelta(days=7)
    start = datetime(monday.year, monday.month, monday.day, tzinfo=zone).timestamp()
    end = datetime(nxt.year, nxt.month, nxt.day, tzinfo=zone).timestamp()
    iso = monday.isocalendar()
    return {"key": f"{iso[0]}-W{iso[1]:02d}", "start": start, "end": end, "monday": monday.isoformat()}


def week_monday(key: str) -> date:
    year, week = key.split("-W")
    return date.fromisocalendar(int(year), int(week), 1)




def week_label(key: str) -> str:
    """« 1 – 7 déc. » (lundi → dimanche)."""
    try:
        mon = week_monday(key)
    except (ValueError, TypeError):
        return key
    sun = mon + timedelta(days=6)
    a = f"{mon.day}" if mon.month == sun.month else f"{mon.day} {MONTHS[mon.month - 1]}"
    return f"{a} – {sun.day} {MONTHS[sun.month - 1]}"


def remaining_text(end: float, now: float) -> str:
    s = int(end - now)
    if s <= 0:
        return _("terminée")
    if s < 60:
        return _("moins d'une minute")
    days, rest = divmod(s, 86400)
    hours, rest = divmod(rest, 3600)
    if days:
        return f"{days} j {hours} h"
    if hours:
        return f"{hours} h {rest // 60:02d} min"
    return f"{rest // 60} min"


def day_of(ts: float, tz: str | None = TZ) -> str:
    return datetime.fromtimestamp(ts or 0, _zone(tz)).strftime("%Y-%m-%d")


# --- catalogue ---------------------------------------------------------------------------------------------
def _c(group: str, tier: str, goal: int, title: str, desc: str, rule: str, **params: Any) -> dict[str, Any]:
    return {"key": f"{tier[0]}_{group}_{goal}", "group": group, "tier": tier, "goal": goal, "title": title, "desc": desc,
            "rule": rule, "params": params}


#: défis (données). rule : wins / games / count (parties vérifiant une condition) / sum / champions / streak /
#: first_win / days / friends. Tout défi d'une même famille (group) est exclu du tirage s'il y en a déjà un.
CATALOG: list[dict[str, Any]] = [
    # --- faciles
    _c("games", "easy", 3, lazy_gettext("Jouer 3 parties"), lazy_gettext("Terminer 3 parties suivies."), "games"),
    _c("wins", "easy", 2, lazy_gettext("Gagner 2 parties"), lazy_gettext("Remporter 2 parties."), "wins"),
    _c("firstwin", "easy", 1, lazy_gettext("Bien démarrer"), lazy_gettext("Gagner ta première partie de la semaine."), "first_win"),
    _c("kda", "easy", 1, lazy_gettext("KDA d'au moins 3"), lazy_gettext("Finir une partie avec un KDA de 3 ou plus."), "count",
       field="kda", op=">=", value=3),
    _c("cs", "easy", 1, lazy_gettext("6 CS par minute"), lazy_gettext("Atteindre 6 CS/min sur une partie en Faille."), "count",
       field="cs_per_min", op=">=", value=6, sr=True),
    _c("vision", "easy", 1, lazy_gettext("Vision de 20"), lazy_gettext("Obtenir un score de vision de 20 ou plus en Faille."), "count",
       field="vision", op=">=", value=20, sr=True),
    _c("assists", "easy", 1, "10 assists", lazy_gettext("Faire 10 assists ou plus en une partie."), "count",
       field="assists", op=">=", value=10),
    _c("friend", "easy", 1, lazy_gettext("Jouer entre amis"), lazy_gettext("Jouer 1 partie avec un ami du serveur dans ton équipe."), "friends"),
    _c("champs", "easy", 3, lazy_gettext("3 champions différents"), lazy_gettext("Jouer 3 champions différents."), "champions"),
    _c("days", "easy", 2, lazy_gettext("Deux jours de jeu"), lazy_gettext("Jouer sur 2 jours différents."), "days"),
    # --- moyens
    _c("wins", "medium", 4, lazy_gettext("Gagner 4 parties"), lazy_gettext("Remporter 4 parties."), "wins"),
    _c("games", "medium", 7, lazy_gettext("Jouer 7 parties"), lazy_gettext("Terminer 7 parties suivies."), "games"),
    _c("kda", "medium", 1, lazy_gettext("KDA d'au moins 5"), lazy_gettext("Finir une partie avec un KDA de 5 ou plus."), "count",
       field="kda", op=">=", value=5),
    _c("cs", "medium", 1, lazy_gettext("7 CS par minute"), lazy_gettext("Atteindre 7 CS/min sur une partie en Faille."), "count",
       field="cs_per_min", op=">=", value=7, sr=True),
    _c("vision", "medium", 1, lazy_gettext("Vision de 30"), lazy_gettext("Obtenir un score de vision de 30 ou plus en Faille."), "count",
       field="vision", op=">=", value=30, sr=True),
    _c("nodeath", "medium", 3, lazy_gettext("Parties propres"), lazy_gettext("Finir 3 parties sans mourir plus de 3 fois."), "count",
       field="deaths", op="<=", value=3),
    _c("champs", "medium", 5, lazy_gettext("5 champions différents"), lazy_gettext("Jouer 5 champions différents."), "champions"),
    _c("role_support", "medium", 2, lazy_gettext("Au service de l'équipe"), lazy_gettext("Jouer Support 2 fois."), "count",
       field="position", op="==", value="Support"),
    _c("role_jungle", "medium", 2, lazy_gettext("Roi de la jungle"), lazy_gettext("Jouer Jungle 2 fois."), "count",
       field="position", op="==", value="Jungle"),
    _c("role_mid", "medium", 2, lazy_gettext("Voie du milieu"), lazy_gettext("Jouer Milieu 2 fois."), "count",
       field="position", op="==", value="Milieu"),  # i18n: ok (donnée stockée)
    _c("quickwin", "medium", 1, lazy_gettext("Victoire éclair"), lazy_gettext("Gagner une partie en moins de 25 minutes."), "count",
       field="duration", op="<", value=25 * 60, win=True),
    _c("streak", "medium", 3, lazy_gettext("Série de 3"), lazy_gettext("Enchaîner 3 victoires d'affilée."), "streak"),
    _c("friend", "medium", 3, lazy_gettext("Équipe soudée"), lazy_gettext("Jouer 3 parties avec un ami du serveur dans ton équipe."), "friends"),
    _c("kills", "medium", 40, lazy_gettext("40 éliminations"), lazy_gettext("Cumuler 40 éliminations sur la semaine."), "sum", field="kills"),
    # --- difficiles
    _c("wins", "hard", 7, lazy_gettext("Gagner 7 parties"), lazy_gettext("Remporter 7 parties."), "wins"),
    _c("games", "hard", 15, lazy_gettext("Jouer 15 parties"), lazy_gettext("Terminer 15 parties suivies."), "games"),
    _c("streak", "hard", 5, lazy_gettext("Série de 5"), lazy_gettext("Enchaîner 5 victoires d'affilée."), "streak"),
    _c("kda", "hard", 1, lazy_gettext("KDA d'au moins 8"), lazy_gettext("Finir une partie avec un KDA de 8 ou plus."), "count",
       field="kda", op=">=", value=8),
    _c("cs", "hard", 1, lazy_gettext("9 CS par minute"), lazy_gettext("Atteindre 9 CS/min sur une partie en Faille."), "count",
       field="cs_per_min", op=">=", value=9, sr=True),
    _c("vision", "hard", 1, lazy_gettext("Vision de 50"), lazy_gettext("Obtenir un score de vision de 50 ou plus en Faille."), "count",
       field="vision", op=">=", value=50, sr=True),
    _c("nodeath", "hard", 6, lazy_gettext("Série propre"), lazy_gettext("Finir 6 parties sans mourir plus de 3 fois."), "count",
       field="deaths", op="<=", value=3),
    _c("quickwin", "hard", 2, lazy_gettext("Deux victoires éclair"), lazy_gettext("Gagner 2 parties en moins de 25 minutes."), "count",
       field="duration", op="<", value=25 * 60, win=True),
    _c("friend", "hard", 3, lazy_gettext("Victoires entre amis"), lazy_gettext("Gagner 3 parties avec un ami du serveur dans ton équipe."),
       "friends", win=True),
    _c("damage", "hard", 1, lazy_gettext("40 000 dégâts"), lazy_gettext("Infliger 40 000 dégâts aux champions en une partie."), "count",
       field="damage", op=">=", value=40000),
    _c("perfect", "hard", 1, lazy_gettext("Partie parfaite"), lazy_gettext("Finir une partie sans mourir avec 8 éliminations/assists ou plus."),
       "count", field="deaths", op="<=", value=0, extra=("ka", 8)),
    _c("champs", "hard", 8, lazy_gettext("8 champions différents"), lazy_gettext("Jouer 8 champions différents."), "champions"),
]
BY_KEY = {c["key"]: c for c in CATALOG}
assert len(BY_KEY) == len(CATALOG), lazy_gettext("clés de défis en double")

_OPS = {">=": lambda a, b: a >= b, "<=": lambda a, b: a <= b, "<": lambda a, b: a < b, ">": lambda a, b: a > b,
        "==": lambda a, b: a == b}


def _field(g: dict[str, Any], name: str) -> Any:
    if name == "kda":
        return float("inf") if g.get("kda") is None else float(g["kda"])  # None = parfait (aucune mort)
    return g.get(name) or (0 if name != "position" else "")


def _meets(g: dict[str, Any], p: dict[str, Any]) -> bool:
    if p.get("win") and not g.get("win"):
        return False
    if p.get("sr") and not g.get("position"):
        return False  # statistique propre à la Faille (ARAM, Arena : sans poste)
    if not _OPS[p["op"]](_field(g, p["field"]), p["value"]):
        return False
    extra = p.get("extra")
    if extra and extra[0] == "ka" and int(g.get("kills") or 0) + int(g.get("assists") or 0) < extra[1]:
        return False
    return True


def progress_value(defn: dict[str, Any], games: list[dict[str, Any]]) -> int:
    """Progression brute d'un défi pour un membre : `games` = ses parties de la semaine (tous comptes confondus),
    sans remakes, résumés logic.summarize enrichis (« friends » : amis du serveur dans l'équipe, « day » : jour
    local). Fonction pure."""
    gs = sorted((g for g in games if g and not g.get("remake")), key=lambda g: g.get("end_ts") or 0)
    rule, p = defn["rule"], defn.get("params") or {}
    if rule == "games":
        return len(gs)
    if rule == "wins":
        return sum(1 for g in gs if g.get("win"))
    if rule == "count":
        return sum(1 for g in gs if _meets(g, p))
    if rule == "sum":
        return sum(int(g.get(p["field"]) or 0) for g in gs)
    if rule == "champions":
        return len({g.get("champion_id") or g.get("champion") for g in gs})
    if rule == "streak":
        best = cur = 0
        for g in gs:
            cur = cur + 1 if g.get("win") else 0
            best = max(best, cur)
        return best
    if rule == "first_win":
        return int(bool(gs) and bool(gs[0].get("win")))
    if rule == "days":
        return len({g.get("day") or day_of(g.get("end_ts") or 0) for g in gs})
    if rule == "friends":
        return sum(1 for g in gs if int(g.get("friends") or 0) >= 1 and (g.get("win") or not p.get("win")))
    return 0


def evaluate(defn: dict[str, Any], games: list[dict[str, Any]]) -> dict[str, Any]:
    goal = max(1, int(defn["goal"]))
    value = progress_value(defn, games)
    return {"value": value, "goal": goal, "done": value >= goal, "pct": min(100, int(100 * value / goal))}


def build_games(entries: list[tuple[dict[str, Any], str]], owners: dict[str, str], user_id: str,
                tz: str | None = TZ) -> list[dict[str, Any]]:
    """Parties du membre depuis (partie complète, puuid du compte). Remakes et parties personnalisées exclus, un
    seul exemplaire par partie. « friends » : autres membres liés (hors lui) dans la même équipe."""
    out, seen = [], set()
    for match, puuid in entries:
        s = logic.summarize(match, puuid)
        if s is None or s["remake"] or s["queue_id"] == 0 or s["match_id"] in seen:
            continue
        seen.add(s["match_id"])
        mates = {owners[x.get("puuid")] for x in (match.get("info") or {}).get("participants") or []
                 if x.get("teamId") == s["team_id"] and owners.get(x.get("puuid")) not in (None, str(user_id))}
        s["friends"] = len(mates)
        s["day"] = day_of(s["end_ts"], tz)
        out.append(s)
    out.sort(key=lambda g: g["end_ts"] or 0)
    return out


# --- tirage ------------------------------------------------------------------------------------------------
def draw(week_key: str, salt: int = 0, catalog: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Un défi facile, un moyen, un difficile, de familles différentes. Déterministe : même semaine (+ même
    nombre de relances) → même tirage, avant comme après un redémarrage."""
    catalog = catalog or CATALOG
    rng = random.Random(f"rbot-lol-challenges:{week_key}:{salt}")
    chosen: list[dict[str, Any]] = []
    used: set[str] = set()
    for tier in TIERS:
        pool = [c for c in catalog if c["tier"] == tier]
        fresh = [c for c in pool if c["group"] not in used] or pool
        pick = fresh[rng.randrange(len(fresh))]
        used.add(pick["group"])
        chosen.append(pick)
    return chosen


# --- séries (hall of fame) ---------------------------------------------------------------------------------
def week_streaks(full_weeks: set[str], current_key: str) -> tuple[int, int]:
    """(meilleure série, série en cours) de semaines consécutives où les 3 défis ont été complétés. La série en
    cours inclut la semaine précédente même si la semaine courante n'est pas encore terminée."""
    days = sorted({week_monday(k).toordinal() for k in full_weeks})
    best = run = 0
    prev = None
    ends: dict[int, int] = {}
    for d in days:
        run = run + 1 if prev is not None and d - prev == 7 else 1
        best, prev = max(best, run), d
        ends[d] = run
    cur_ord = week_monday(current_key).toordinal()
    cur = ends.get(cur_ord) or ends.get(cur_ord - 7) or 0
    return best, cur


def bar(value: int, goal: int, width: int = 10) -> str:
    filled = round(width * min(value, goal) / goal) if goal else 0
    return "▰" * filled + "▱" * (width - filled)


# --- mixin -------------------------------------------------------------------------------------------------
class ChallengesMixin:
    _chal_lock_obj: asyncio.Lock | None = None

    @property
    def chal_lock(self) -> asyncio.Lock:
        if self._chal_lock_obj is None:
            self._chal_lock_obj = asyncio.Lock()
        return self._chal_lock_obj

    # --- réglages --------------------------------------------------------------------------------------------
    async def challenges_on(self, cfg: dict[str, Any] | None = None) -> bool:
        """Actifs si forcés ; en automatique (défaut), seulement quand le module économie est actif."""
        cfg = cfg or await self.get_config()
        val = cfg.get("challenges_enabled")
        if val is None:
            return await self.economy() is not None
        return bool(val)

    @staticmethod
    def challenge_rewards(cfg: dict[str, Any]) -> dict[str, int]:
        def num(key: str, default: int) -> int:
            try:
                return max(0, min(int(cfg.get(key) if cfg.get(key) is not None else default), 1_000_000))
            except (TypeError, ValueError):
                return default
        return {"easy": num("challenge_reward_easy", 50), "medium": num("challenge_reward_medium", 100),
                "hard": num("challenge_reward_hard", 200), "bonus": num("challenge_bonus", 150)}

    def challenge_tz(self) -> str:
        return self.core.settings.timezone or TZ

    def challenge_channel_id(self, cfg: dict[str, Any]) -> str:
        return str(cfg.get("challenge_channel") or cfg.get("recap_channel") or "")

    # --- semaines --------------------------------------------------------------------------------------------
    @staticmethod
    def _week_row(row: dict[str, Any] | None) -> dict[str, Any] | None:
        if not row:
            return None
        try:
            defs = json.loads(row["challenges"])
        except ValueError:
            defs = []
        return {**row, "defs": defs, "label": week_label(row["week"])}

    async def challenge_week(self, key: str) -> dict[str, Any] | None:
        return self._week_row(await self.core.db.fetchone(
            "SELECT * FROM lol_challenges_weeks WHERE week = ?", (key,)))

    async def current_week(self, now: float | None = None) -> dict[str, Any] | None:
        return await self.challenge_week(week_bounds(now or logic.now_ts(), self.challenge_tz())["key"])

    async def _insert_week(self, now: float, cfg: dict[str, Any], salt: int = 0) -> dict[str, Any]:
        wb = week_bounds(now, self.challenge_tz())
        rewards = self.challenge_rewards(cfg)
        defs = [{"slot": i, "key": c["key"], "tier": c["tier"], "goal": c["goal"], "title": c["title"],
                 "desc": c["desc"], "reward": rewards[c["tier"]]} for i, c in enumerate(draw(wb["key"], salt))]
        await self.core.db.execute(
            "INSERT OR REPLACE INTO lol_challenges_weeks(week, start_ts, end_ts, challenges, bonus, redraw, drawn_at,"
            " announced_at, recap_at) VALUES (?,?,?,?,?,?,?, NULL, NULL)",
            (wb["key"], wb["start"], wb["end"], json.dumps(defs, ensure_ascii=False, default=str), rewards["bonus"], salt, now))
        return await self.challenge_week(wb["key"])

    async def ensure_week(self, now: float | None = None, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
        """Semaine courante : tirée une seule fois (stable après redémarrage : la graine est la semaine ISO)."""
        now = now or logic.now_ts()
        cfg = cfg or await self.get_config()
        cur = await self.current_week(now)
        if cur:
            return cur
        return await self._insert_week(now, cfg)

    async def draw_week(self, now: float | None = None, *, redraw: bool = False) -> dict[str, Any]:
        """Tirage forcé (semaine sans tirage) ou relance (nouveau tirage, graine différente) par un modérateur.
        Refusé si des récompenses ou des complétions ont déjà été enregistrées. Lève ChallengeError."""
        now = now or logic.now_ts()
        cfg = await self.get_config()
        async with self.chal_lock:
            cur = await self.current_week(now)
            if cur and not redraw:
                raise ChallengeError(_("Les défis de la semaine sont déjà tirés (utilise « Relancer le tirage »)."))
            salt = 0
            if cur:
                used = await self.core.db.fetchone("SELECT COUNT(*) AS n FROM lol_challenge_claims WHERE week = ?",
                                                   (cur["week"],))
                if used and used["n"]:
                    raise ChallengeError(_("Des défis ont déjà été complétés cette semaine : relance impossible."))
                salt = int(cur["redraw"]) + 1
                await self.core.db.execute("DELETE FROM lol_challenge_progress WHERE week = ?", (cur["week"],))
            return await self._insert_week(now, cfg, salt)

    async def _open_weeks(self, now: float, cfg: dict[str, Any]) -> list[dict[str, Any]]:
        """Semaine courante (tirée si besoin) + semaine précédente tant qu'elle est dans le délai de grâce."""
        weeks = [await self.ensure_week(now, cfg)]
        rows = await self.core.db.fetchall(
            "SELECT * FROM lol_challenges_weeks WHERE end_ts <= ? AND end_ts + ? > ? AND recap_at IS NULL",
            (now, GRACE, now))
        weeks += [self._week_row(r) for r in rows]
        return weeks

    # --- parties et progression -----------------------------------------------------------------------------
    async def member_week_games(self, user_id: Any, start: float, end: float) -> list[dict[str, Any]]:
        """Parties du membre (tous ses comptes visibles additionnés) terminées pendant la semaine."""
        db = self.core.db
        hidden = await self.repo.hidden_puuids()
        rows = await db.fetchall(
            "SELECT m.match_id, m.data, a.puuid FROM lol_matches_seen s JOIN lol_matches m ON m.match_id = s.match_id "
            "JOIN lol_accounts a ON a.puuid = s.puuid WHERE s.user_id = ? AND m.game_end >= ? AND m.game_end < ? "
            "ORDER BY m.game_end", (str(user_id), start, end))
        entries = []
        for r in rows:
            if r["puuid"] in hidden:
                continue
            try:
                entries.append((json.loads(r["data"]), r["puuid"]))
            except ValueError:
                continue
        owners = {a["puuid"]: a["user_id"] for a in await self.repo.all()}
        return build_games(entries, owners, str(user_id), self.challenge_tz())

    async def member_challenges(self, user_id: Any, week: dict[str, Any] | None = None,
                                now: float | None = None) -> list[dict[str, Any]]:
        """Défis de la semaine avec la progression calculée à la volée (commande /lol defis)."""
        now = now or logic.now_ts()
        week = week or await self.current_week(now)
        if not week:
            return []
        games = await self.member_week_games(user_id, week["start_ts"], week["end_ts"])
        done = {r["slot"]: r["done_at"] for r in await self.core.db.fetchall(
            "SELECT slot, done_at FROM lol_challenge_progress WHERE week = ? AND user_id = ?",
            (week["week"], str(user_id)))}
        out = []
        for d in week["defs"]:
            defn = BY_KEY.get(d["key"]) or {"rule": "", "goal": d["goal"], "params": {}}
            ev = evaluate({**defn, "goal": d["goal"]}, games)
            ev["done"] = ev["done"] or bool(done.get(d["slot"]))
            out.append({**d, **ev})
        return out

    async def _claim(self, week: dict[str, Any], uid: str, slot: int, amount: int, now: float) -> dict[str, Any] | None:
        """Crée la réclamation (clé unique : jamais deux fois) ; la paie si l'économie est active. None si déjà
        enregistrée."""
        db = self.core.db
        eco = await self.economy()
        status = "pending" if eco is not None and amount > 0 else "none"
        try:
            await db.execute("INSERT INTO lol_challenge_claims(week, user_id, slot, amount, status, created_at) "
                             "VALUES (?,?,?,?,?,?)",
                             (week["week"], uid, slot, amount if status == "pending" else 0, status, now))
        except sqlite3.IntegrityError:
            return None
        if status == "pending":
            await self._pay_claim(week, uid, slot, amount, now)
        return {"week": week["week"], "user_id": uid, "slot": slot, "amount": amount if status != "none" else 0}

    def _claim_reason(self, week: dict[str, Any], slot: int) -> str:
        if slot == BONUS_SLOT:
            return _("Défi LoL : tous les défis de la semaine")
        title = next((d["title"] for d in week["defs"] if d["slot"] == slot), _("défi %(v)s", v=slot + 1))
        return _("Défi LoL %(title)s", title=title)

    async def _pay_claim(self, week: dict[str, Any], uid: str, slot: int, amount: int, now: float) -> bool:
        """Crédit + passage à « paid » dans la même transaction (WHERE status = 'pending') : jamais payé deux fois."""
        eco = await self.economy()
        if eco is None or amount <= 0:
            return False
        row = await self.core.db.fetchone("SELECT status FROM lol_challenge_claims WHERE week = ? AND user_id = ? "
                                          "AND slot = ?", (week["week"], uid, slot))
        if not row or row["status"] != "pending":
            return False
        upd = ("UPDATE lol_challenge_claims SET status = 'paid' WHERE week = ? AND user_id = ? AND slot = ? "
               "AND status = 'pending'", (week["week"], uid, slot))
        try:
            await eco.repo.credit(uid, amount, self._claim_reason(week, slot),
                                  f"lolchallenge:{week['week']}:{slot}:{uid}", extra=[upd], now=now)
        except Exception:  # noqa: BLE001 — resté « pending » : repris au prochain passage
            log.warning("lol : récompense de défi non versée (%s, %s)", week["week"], uid, exc_info=True)
            return False
        return True

    async def challenges_pay_pending(self) -> int:
        """Récompenses créées mais non versées (économie momentanément en erreur) : reprises, sans doublon."""
        if await self.economy() is None:
            return 0
        n = 0
        async with self.chal_lock:
            for r in await self.core.db.fetchall("SELECT * FROM lol_challenge_claims WHERE status = 'pending'"):
                week = await self.challenge_week(r["week"])
                if week and await self._pay_claim(week, r["user_id"], r["slot"], int(r["amount"]), logic.now_ts()):
                    n += 1
        return n

    async def _eval_member(self, week: dict[str, Any], uid: str, now: float) -> list[dict[str, Any]]:
        """Recalcule et enregistre la progression d'un membre sur une semaine ; renvoie les nouvelles complétions."""
        db = self.core.db
        games = await self.member_week_games(uid, week["start_ts"], week["end_ts"])
        old = {r["slot"]: r for r in await db.fetchall(
            "SELECT * FROM lol_challenge_progress WHERE week = ? AND user_id = ?", (week["week"], uid))}
        new: list[dict[str, Any]] = []
        all_done = bool(week["defs"])
        for d in week["defs"]:
            defn = BY_KEY.get(d["key"]) or {"rule": "", "params": {}}
            ev = evaluate({**defn, "goal": d["goal"]}, games)
            prev = old.get(d["slot"])
            done_at = prev["done_at"] if prev and prev["done_at"] else (now if ev["done"] else None)
            value = max(ev["value"], int(prev["value"]) if prev and prev["done_at"] else 0)
            await db.execute(
                "INSERT INTO lol_challenge_progress(week, user_id, slot, value, done_at, updated_at) VALUES (?,?,?,?,?,?)"
                " ON CONFLICT(week, user_id, slot) DO UPDATE SET value = excluded.value, done_at = excluded.done_at,"
                " updated_at = excluded.updated_at", (week["week"], uid, d["slot"], value, done_at, now))
            all_done = all_done and done_at is not None
            if done_at is not None:
                got = await self._claim(week, uid, d["slot"], int(d["reward"]), now)
                if got:
                    new.append({**got, "title": d["title"], "tier": d["tier"], "bonus": False})
        if all_done:
            got = await self._claim(week, uid, BONUS_SLOT, int(week["bonus"]), now)
            if got:
                new.append({**got, "title": _("Tous les défis de la semaine"), "tier": "bonus", "bonus": True})
        return new

    async def update_challenges(self, user_id: Any, *, now: float | None = None,
                                announce: bool = True) -> list[dict[str, Any]]:
        """Après une partie : progression du membre sur la semaine courante (et la précédente pendant le délai de
        grâce), complétions enregistrées et payées une seule fois, puis annoncées. Ne lève jamais."""
        try:
            now = now or logic.now_ts()
            cfg = await self.get_config()
            if not await self.challenges_on(cfg):
                return []
            new: list[dict[str, Any]] = []
            async with self.chal_lock:
                for week in await self._open_weeks(now, cfg):
                    new += await self._eval_member(week, str(user_id), now)
            if new and announce:
                await self.announce_challenges(now)
            return new
        except Exception:  # noqa: BLE001
            log.exception("lol : mise à jour des défis")
            return []

    async def evaluate_week(self, week: dict[str, Any], now: float) -> int:
        """Tous les membres liés pour une semaine (rattrapage avant le récap). Renvoie les nouvelles complétions."""
        n = 0
        async with self.chal_lock:
            for uid in dict.fromkeys(r["user_id"] for r in await self.repo.all()):
                n += len(await self._eval_member(week, uid, now))
        return n

    # --- annonces --------------------------------------------------------------------------------------------
    async def _visible_name(self, uid: str) -> str:
        row = await self.repo.get(uid)
        return (row or {}).get("display_name") or (row or {}).get("game_name") or uid

    async def _reward_strings(self, week: dict[str, Any]) -> dict[Any, str]:
        """Récompenses affichables (vide si le module économie est inactif : défis sans récompense)."""
        if await self.economy() is None:
            return {}
        out: dict[Any, str] = {}
        for d in week["defs"]:
            if int(d["reward"]) > 0:
                out[d["slot"]] = await self._money(int(d["reward"]))
        if int(week["bonus"]) > 0:
            out[BONUS_SLOT] = await self._money(int(week["bonus"]))
        return out

    async def announce_launch(self, week: dict[str, Any], cfg: dict[str, Any] | None = None,
                              now: float | None = None) -> bool:
        """Lancement des défis dans le salon des résultats (une seule fois : marqué avant l'envoi)."""
        from . import embeds
        cfg = cfg or await self.get_config()
        now = now or logic.now_ts()
        await self.core.db.execute("UPDATE lol_challenges_weeks SET announced_at = ? WHERE week = ?",
                                   (now, week["week"]))
        if not cfg.get("challenges_announce", True):
            return False
        try:
            url = (await self.public_links(cfg)).challenges
            e = embeds.challenges_launch(week, await self._reward_strings(week), now)
            embeds.add_link(e, _("Voir la progression de la communauté"), url)
            await self._send(cfg, channel_id=self.challenge_channel_id(cfg), embed=e,
                             **self._link_view([(_("Voir les défis"), url)]))
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("lol : lancement des défis non annoncé (%s)", exc)
            return False

    async def announce_challenges(self, now: float | None = None) -> int:
        """Complétions non encore annoncées : un message par membre, avec mention. Membres masqués ou sans
        notification : jamais annoncés (marqués pour ne rien divulguer plus tard). Silence pendant un
        rechargement ou une importation de l'historique."""
        from . import embeds
        if self.reload_state.get("running") or self.import_state.get("running"):
            return 0
        now = now or logic.now_ts()
        cfg = await self.get_config()
        db = self.core.db
        rows = await db.fetchall("SELECT * FROM lol_challenge_claims WHERE announced_at IS NULL ORDER BY created_at, slot")
        if not rows:
            return 0
        hidden = await self.repo.hidden_ids()
        per: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            per.setdefault(r["user_id"], []).append(r)
        sent = 0
        weeks: dict[str, Any] = {}
        for uid, claims in per.items():
            for c in claims:  # marqué avant l'envoi : jamais annoncé deux fois
                await db.execute("UPDATE lol_challenge_claims SET announced_at = ? WHERE week = ? AND user_id = ? "
                                 "AND slot = ?", (now, c["week"], uid, c["slot"]))
            row = await self.repo.get(uid)
            if not cfg.get("challenges_announce", True) or uid in hidden or not row or not row.get("notify"):
                continue
            items = []
            for c in claims:
                if c["week"] not in weeks:
                    weeks[c["week"]] = await self.challenge_week(c["week"])
                w = weeks[c["week"]]
                if not w:
                    continue
                d = next((x for x in w["defs"] if x["slot"] == c["slot"]), None)
                items.append({"title": d["title"] if d else _("Tous les défis de la semaine"),
                              "tier": d["tier"] if d else "bonus", "bonus": c["slot"] == BONUS_SLOT,
                              "money": await self._money(int(c["amount"])) if c["status"] == "paid" else ""})
            if not items:
                continue
            try:
                url = (await self.public_links(cfg)).challenges
                e = embeds.challenges_done(row, items)
                embeds.add_link(e, _("Voir les défis de la semaine"), url)
                await self._send(cfg, channel_id=self.challenge_channel_id(cfg), embed=e,
                                 **self._feat_mentions([(row, [])]), **self._link_view([(_("Voir les défis"), url)]))
                sent += 1
            except Exception as exc:  # noqa: BLE001
                log.warning("lol : défi complété non annoncé (%s)", exc)
        return sent

    async def week_results(self, week: dict[str, Any]) -> dict[str, Any]:
        """Qui a complété quoi (membres masqués exclus) : par défi, et membres ayant tout complété."""
        hidden = await self.repo.hidden_ids()
        rows = await self.core.db.fetchall(
            "SELECT user_id, slot FROM lol_challenge_progress WHERE week = ? AND done_at IS NOT NULL ORDER BY done_at",
            (week["week"],))
        per_slot: dict[int, list[str]] = {d["slot"]: [] for d in week["defs"]}
        for r in rows:
            if r["user_id"] not in hidden and r["slot"] in per_slot:
                per_slot[r["slot"]].append(r["user_id"])
        n = len(week["defs"])
        count: dict[str, int] = {}
        for users in per_slot.values():
            for u in users:
                count[u] = count.get(u, 0) + 1
        return {"per_slot": per_slot, "all_done": [u for u, c in count.items() if n and c >= n]}

    async def post_challenge_recap(self, week: dict[str, Any], cfg: dict[str, Any], now: float) -> bool:
        from . import embeds
        res = await self.week_results(week)
        if not any(res["per_slot"].values()) or not cfg.get("challenges_announce", True):
            return False
        try:
            names = {u: await self._visible_name(u) for users in res["per_slot"].values() for u in users}
            url = (await self.public_links(cfg)).challenges
            e = embeds.challenges_recap(week, res, names, await self._reward_strings(week))
            embeds.add_link(e, _("Voir le hall of fame"), url)
            await self._send(cfg, channel_id=self.challenge_channel_id(cfg), embed=e,
                             **self._link_view([(_("Voir les défis"), url)]))
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("lol : récap des défis non publié (%s)", exc)
            return False

    async def challenges_tick(self, now: float) -> bool:
        """Boucle : tirage de la semaine, annonce de lancement (une fois), récap des semaines terminées (une fois),
        récompenses restantes et annonces en attente. Ne lève jamais (appelé sous try)."""
        cfg = await self.get_config()
        if not await self.challenges_on(cfg):
            return False
        async with self.chal_lock:
            cur = await self.ensure_week(now, cfg)
        if not cur.get("announced_at"):
            await self.announce_launch(cur, cfg, now)
        for r in await self.core.db.fetchall(
                "SELECT * FROM lol_challenges_weeks WHERE end_ts + ? <= ? AND recap_at IS NULL ORDER BY end_ts",
                (GRACE, now)):
            week = self._week_row(r)
            await self.core.db.execute("UPDATE lol_challenges_weeks SET recap_at = ? WHERE week = ?",
                                       (now, week["week"]))  # d'abord : jamais deux récaps
            if now - week["end_ts"] > RECAP_MAX_AGE:
                continue
            await self.evaluate_week(week, now)
            await self.announce_challenges(now)
            await self.post_challenge_recap(week, cfg, now)
        await self.challenges_pay_pending()
        await self.announce_challenges(now)
        return True

    # --- données des pages et commandes ------------------------------------------------------------------------
    async def challenge_history(self, limit: int = 12) -> list[dict[str, Any]]:
        """Dernières semaines avec le nombre de membres (visibles) ayant complété chaque défi."""
        out = []
        for r in await self.core.db.fetchall("SELECT * FROM lol_challenges_weeks ORDER BY start_ts DESC LIMIT ?",
                                             (limit,)):
            w = self._week_row(r)
            res = await self.week_results(w)
            out.append({**w, "done": {s: len(u) for s, u in res["per_slot"].items()},
                        "perfect": len(res["all_done"])})
        return out

    async def challenge_hall(self, now: float | None = None) -> list[dict[str, Any]]:
        """Hall of fame : séries de semaines où les 3 défis ont été complétés (membres masqués exclus)."""
        now = now or logic.now_ts()
        hidden = await self.repo.hidden_ids()
        weeks = await self.core.db.fetchall("SELECT week, challenges FROM lol_challenges_weeks")
        need = {w["week"]: len(json.loads(w["challenges"])) for w in weeks}
        counts: dict[tuple[str, str], int] = {}
        for r in await self.core.db.fetchall(
                "SELECT week, user_id, COUNT(*) AS n FROM lol_challenge_progress WHERE done_at IS NOT NULL "
                "GROUP BY week, user_id"):
            counts[(r["user_id"], r["week"])] = int(r["n"])
        per: dict[str, set[str]] = {}
        for (uid, wk), n in counts.items():
            if uid not in hidden and need.get(wk) and n >= need[wk]:
                per.setdefault(uid, set()).add(wk)
        cur_key = week_bounds(now, self.challenge_tz())["key"]
        out = []
        for uid, full in per.items():
            best, cur = week_streaks(full, cur_key)
            out.append({"user_id": uid, "best": best, "current": cur, "weeks": len(full)})
        out.sort(key=lambda d: (-d["best"], -d["current"], -d["weeks"], d["user_id"]))
        return out

    async def challenge_board(self, week: dict[str, Any]) -> dict[str, Any]:
        """Progression de la communauté sur la semaine (lignes persistées, membres masqués exclus)."""
        hidden = await self.repo.hidden_ids()
        rows = await self.core.db.fetchall("SELECT * FROM lol_challenge_progress WHERE week = ?", (week["week"],))
        per_slot: dict[int, list[dict[str, Any]]] = {d["slot"]: [] for d in week["defs"]}
        goals = {d["slot"]: max(1, int(d["goal"])) for d in week["defs"]}
        for r in rows:
            if r["user_id"] in hidden or r["slot"] not in per_slot:
                continue
            g = goals[r["slot"]]
            per_slot[r["slot"]].append({"user_id": r["user_id"], "value": int(r["value"]), "goal": g,
                                        "pct": min(100, int(100 * int(r["value"]) / g)),
                                        "done": r["done_at"] is not None})
        for lst in per_slot.values():
            lst.sort(key=lambda x: (not x["done"], -x["pct"], x["user_id"]))
        return {"per_slot": per_slot, "results": await self.week_results(week)}

    async def challenges_dashboard(self, now: float | None = None) -> dict[str, Any]:
        """Données de l'onglet « Défis » du tableau de bord."""
        now = now or logic.now_ts()
        cfg = await self.get_config()
        week = await self.current_week(now)
        board = await self.challenge_board(week) if week else None
        return {"on": await self.challenges_on(cfg), "economy": await self.economy() is not None,
                "week": week, "board": board, "history": await self.challenge_history(10),
                "rewards": self.challenge_rewards(cfg), "remaining": remaining_text(week["end_ts"], now) if week else "",
                "catalog": len(CATALOG), "tier_label": TIER_LABEL, "tier_emoji": TIER_EMOJI}

    async def challenge_counts(self, user_id: Any) -> dict[str, int]:
        """Statistiques pour les badges de défis : défis complétés et semaines parfaites."""
        uid = str(user_id)
        rows = await self.core.db.fetchall(
            "SELECT p.week, COUNT(*) AS n FROM lol_challenge_progress p WHERE p.user_id = ? AND p.done_at IS NOT NULL "
            "GROUP BY p.week", (uid,))
        need = {w["week"]: len(json.loads(w["challenges"]))
                for w in await self.core.db.fetchall("SELECT week, challenges FROM lol_challenges_weeks")}
        return {"challenge_done": sum(int(r["n"]) for r in rows),
                "challenge_weeks": sum(1 for r in rows if need.get(r["week"]) and int(r["n"]) >= need[r["week"]])}
