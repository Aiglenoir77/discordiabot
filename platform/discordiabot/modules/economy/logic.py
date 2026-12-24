"""Logique pure du module Économie : gains, séries, taxes, mini-jeux. Aucune dépendance à Discord ni à la base."""
from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable
from zoneinfo import ZoneInfo

from babel.numbers import format_decimal

from discordiabot.i18n import _, current_locale, lazy_gettext
from discordiabot.instance import instance_id

PARIS = ZoneInfo("Europe/Paris")
BOT_COMMANDS_CHANNEL = instance_id("BOT_COMMANDS_CHANNEL")
MAX_AMOUNT = 1_000_000_000

GAMES = {
    "coinflip": lazy_gettext("Pile ou face"),
    "dice": lazy_gettext("Dés"),
    "slots": lazy_gettext("Machine à sous"),
    "blackjack": lazy_gettext("Blackjack"),
    "duel": lazy_gettext("Duel"),
}

ITEM_KINDS = {
    "role": lazy_gettext("Rôle permanent"),
    "temp_role": lazy_gettext("Rôle temporaire"),
    "color": lazy_gettext("Couleur de pseudo"),
    "xp_boost": lazy_gettext("Boost d'XP personnel"),
    "custom": lazy_gettext("Article personnalisé"),
}

REASONS = {
    "message": lazy_gettext("Message"),
    "voice": lazy_gettext("Vocal"),
    "daily": lazy_gettext("Récompense quotidienne"),
    "work": lazy_gettext("Travail"),
    "levelup": lazy_gettext("Passage de niveau"),
    "pay_out": lazy_gettext("Paiement envoyé"),
    "pay_in": lazy_gettext("Paiement reçu"),
    "tax": lazy_gettext("Taxe"),
    "shop": lazy_gettext("Achat en boutique"),
    "admin_give": lazy_gettext("Ajout par le staff"),
    "admin_take": lazy_gettext("Retrait par le staff"),
    "admin_set": lazy_gettext("Solde défini par le staff"),
    "coinflip": lazy_gettext("Pile ou face"),
    "dice": lazy_gettext("Dés"),
    "slots": lazy_gettext("Machine à sous"),
    "blackjack": lazy_gettext("Blackjack"),
    "blackjack_refund": lazy_gettext("Blackjack remboursé"),
    "duel": lazy_gettext("Duel"),
    "duel_refund": lazy_gettext("Duel remboursé"),
    "quiz": lazy_gettext("Défi du jour"),
}


def reason_label(reason: str) -> str:
    return str(REASONS.get(reason, reason))


DEFAULT_CONFIG: dict[str, Any] = {
    "currency_name": "Pièces",  # i18n: ok (valeur par défaut enregistrée)
    "currency_symbol": "🪙",
    "message": {"enabled": True, "min": 1, "max": 3, "cooldown": 60, "excluded_channels": []},
    "voice": {"enabled": True, "per_minute": 1},
    "daily": {"enabled": True, "base": 100, "streak_step": 20, "streak_max_days": 7},
    "work": {"enabled": True, "min": 60, "max": 140, "cooldown_hours": 4},
    "levelup": {"enabled": True, "per_level": 50},
    "pay": {"enabled": True, "tax_percent": 0, "min_account_days": 7, "daily_cap": 5000},
    # Mini-jeux d argent virtuel : désactivés par défaut, à activer explicitement par l administrateur.
    "games": {
        "house_edge": 3,
        "channels": [BOT_COMMANDS_CHANNEL] if BOT_COMMANDS_CHANNEL else [],
        "coinflip": {"enabled": False, "min_bet": 10, "max_bet": 500, "cooldown": 10},
        "dice": {"enabled": False, "min_bet": 10, "max_bet": 500, "cooldown": 10},
        "slots": {"enabled": False, "min_bet": 10, "max_bet": 300, "cooldown": 15},
        "blackjack": {"enabled": False, "min_bet": 20, "max_bet": 1000, "cooldown": 20},
        "duel": {"enabled": False, "min_bet": 10, "max_bet": 1000, "cooldown": 30},
    },
    "quiz": {"enabled": True, "reward": 150, "mode": "first", "questions": []},
    "staff_channel": "",
    "big_win": 1000,
    "public_enabled": False,
    # Historique des transactions : jours conservés (0 = illimité). Les soldes ne dépendent pas de cet historique.
    "transactions_retention_days": 0,
}


def clamp_int(value: Any, lo: int, hi: int, default: int) -> int:
    try:
        v = int(float(str(value).replace(",", ".").strip()))
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


def fmt_amount(n: int | float) -> str:
    """1234567 → « 1 234 567 » en français, « 1,234,567 » en anglais (séparateurs de la langue courante)."""
    try:
        return format_decimal(int(n), format="#,##0", locale=current_locale().replace("-", "_"))
    except Exception:
        return str(int(n))


def fmt_mult2(value: Any) -> str:
    """Multiplicateur à deux décimales (``2,50`` en français, ``2.50`` en anglais)."""
    try:
        return format_decimal(float(value), format="0.00", locale=current_locale().replace("-", "_"))
    except Exception:
        return str(value)


def fmt_decimal(value: Any) -> str:
    """Nombre décimal sans zéros inutiles (×1,5 en français, ×1.5 en anglais)."""
    try:
        return format_decimal(float(value), format="#,##0.##", locale=current_locale().replace("-", "_"))
    except Exception:
        return str(value)


def money(n: int | float, cfg: dict[str, Any]) -> str:
    return f"{fmt_amount(n)} {cfg.get('currency_symbol') or '🪙'}"


# --- gains ------------------------------------------------------------------------------------
def roll_amount(lo: int, hi: int, rng: random.Random | None = None) -> int:
    lo, hi = int(lo), int(hi)
    if hi < lo:
        lo, hi = hi, lo
    if hi <= 0:
        return 0
    return (rng or random.SystemRandom()).randint(max(0, lo), hi)


def is_on_cooldown(last_ts: float | None, now: float, cooldown: float) -> bool:
    return bool(last_ts) and now - float(last_ts) < float(cooldown)


def cooldown_left(last_ts: float | None, now: float, cooldown: float) -> int:
    if not last_ts:
        return 0
    return max(0, int(float(cooldown) - (now - float(last_ts)) + 0.999))


def fmt_duration(seconds: int) -> str:
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds} s"
    if seconds < 3600:
        return f"{seconds // 60} min"
    h, m = divmod(seconds // 60, 60)
    return f"{h} h {m:02d}" if m else f"{h} h"


def paris_day(ts: float, tz: ZoneInfo = PARIS) -> date:
    return datetime.fromtimestamp(float(ts), tz).date()


def day_start_ts(ts: float, tz: ZoneInfo = PARIS) -> float:
    d = datetime.fromtimestamp(float(ts), tz)
    return d.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def next_day_ts(ts: float, tz: ZoneInfo = PARIS) -> float:
    d = datetime.fromtimestamp(float(ts), tz).date() + timedelta(days=1)
    return datetime(d.year, d.month, d.day, tzinfo=tz).timestamp()


@dataclass
class DailyResult:
    ok: bool
    amount: int = 0
    streak: int = 0
    bonus: int = 0
    reset: bool = False
    next_ts: float = 0.0


def daily_claim(last_day: str | None, streak: int, now: float, cfg: dict[str, Any],
                tz: ZoneInfo = PARIS) -> DailyResult:
    """Calcule la récompense quotidienne. ``last_day`` = date ISO (fuseau ``tz``) du dernier retrait."""
    today = paris_day(now, tz)
    nxt = next_day_ts(now, tz)
    last = date.fromisoformat(last_day) if last_day else None
    if last == today:
        return DailyResult(ok=False, streak=int(streak or 0), next_ts=nxt)
    reset = False
    if last is not None and last == today - timedelta(days=1):
        new_streak = int(streak or 0) + 1
    else:
        reset = last is not None and int(streak or 0) > 1
        new_streak = 1
    base = max(0, int(cfg.get("base", 100)))
    step = max(0, int(cfg.get("streak_step", 20)))
    cap = max(1, int(cfg.get("streak_max_days", 7)))
    bonus = step * (min(new_streak, cap) - 1)
    return DailyResult(ok=True, amount=base + bonus, streak=new_streak, bonus=bonus, reset=reset, next_ts=nxt)


def tax_for(amount: int, tax_percent: float) -> int:
    """Taxe prélevée en plus du montant envoyé (arrondie à l'entier inférieur)."""
    pct = max(0.0, min(50.0, float(tax_percent or 0)))
    return int(int(amount) * pct // 100)


WORK_LINES = [
    lazy_gettext("Tu as farmé des ressources pour une guilde sur un serveur de survie"),
    lazy_gettext("Tu as joué le rôle de coach pour une équipe de ranked qui stagnait en argent"),
    lazy_gettext("Tu as testé en avant-première un DLC plein de bugs et rédigé le rapport"),
    lazy_gettext("Tu as commenté un tournoi amateur avec beaucoup d'enthousiasme"),
    lazy_gettext("Tu as monté la vidéo des meilleurs moments d'un streamer"),
    lazy_gettext("Tu as réparé une manette dont le joystick dérivait"),
    lazy_gettext("Tu as été modérateur du chat pendant un live de six heures"),
    lazy_gettext("Tu as speedrunné un tutoriel pour un développeur pressé"),
    lazy_gettext("Tu as livré des pizzas à une LAN party"),
    lazy_gettext("Tu as construit une base entière pour un ami sur Satisfactory"),
    lazy_gettext("Tu as traduit les dialogues d'un jeu indépendant"),
    lazy_gettext("Tu as nettoyé la RAM et refait la pâte thermique d'un PC gamer"),
    lazy_gettext("Tu as été le tank que personne ne voulait jouer"),
    lazy_gettext("Tu as escorté une caravane de marchands dans un MMO"),
    lazy_gettext("Tu as vendu des objets rares à l'hôtel des ventes au bon moment"),
    lazy_gettext("Tu as créé des cartes personnalisées pour un serveur Minecraft"),
    lazy_gettext("Tu as servi de cobaye pour un nouveau mode de jeu compétitif"),
    lazy_gettext("Tu as organisé le planning des raids de la semaine"),
    lazy_gettext("Tu as doublé un PNJ secondaire dans un jeu narratif"),
    lazy_gettext("Tu as gagné un petit tournoi de jeu de combat dans un bar"),
]


def work_line(rng: random.Random | None = None) -> str:
    return (rng or random.SystemRandom()).choice(WORK_LINES)


def simulate_day(cfg: dict[str, Any], *, messages: int = 60, voice_minutes: int = 60, work_runs: int = 2,
                 streak: int = 7) -> dict[str, int]:
    """Gain moyen d'une journée pour un membre actif (moyennes, sans jeux)."""
    m = cfg.get("message") or {}
    v = cfg.get("voice") or {}
    d = cfg.get("daily") or {}
    w = cfg.get("work") or {}
    msg_gain = (int(m.get("min", 0)) + int(m.get("max", 0))) / 2 * messages if m.get("enabled") else 0
    voice_gain = int(v.get("per_minute", 0)) * voice_minutes if v.get("enabled") else 0
    daily_gain = 0
    if d.get("enabled"):
        cap = max(1, int(d.get("streak_max_days", 7)))
        daily_gain = int(d.get("base", 0)) + int(d.get("streak_step", 0)) * (min(max(1, streak), cap) - 1)
    work_gain = 0
    if w.get("enabled"):
        max_runs = max(1, 24 // max(1, int(w.get("cooldown_hours", 4))))
        work_gain = (int(w.get("min", 0)) + int(w.get("max", 0))) / 2 * min(work_runs, max_runs)
    total = msg_gain + voice_gain + daily_gain + work_gain
    return {"message": round(msg_gain), "voice": round(voice_gain), "daily": round(daily_gain),
            "work": round(work_gain), "total": round(total)}


# --- avantage maison --------------------------------------------------------------------------
def edge_fraction(cfg_games: dict[str, Any]) -> float:
    return max(0.0, min(20.0, float(cfg_games.get("house_edge", 3) or 0))) / 100


def apply_edge(profit: int, edge: float) -> int:
    """Gain net réduit de l'avantage maison (jamais négatif, au moins 1 si le gain brut l'était)."""
    if profit <= 0:
        return profit
    return max(1, int(profit * (1 - edge)))


# --- pile ou face -----------------------------------------------------------------------------
COIN_SIDES = {"pile": lazy_gettext("Pile"), "face": lazy_gettext("Face")}


def coinflip(bet: int, choice: str, edge: float, rng: random.Random) -> dict[str, Any]:
    result = rng.choice(["pile", "face"])
    won = result == choice
    delta = apply_edge(bet, edge) if won else -bet
    return {"result": result, "won": won, "delta": delta}


# --- dés --------------------------------------------------------------------------------------
def dice(bet: int, edge: float, rng: random.Random) -> dict[str, Any]:
    player = [rng.randint(1, 6), rng.randint(1, 6)]
    bot = [rng.randint(1, 6), rng.randint(1, 6)]
    p, b = sum(player), sum(bot)
    if p > b:
        outcome, delta = "win", apply_edge(bet, edge)
    elif p < b:
        outcome, delta = "lose", -bet
    else:
        outcome, delta = "tie", 0
    return {"player": player, "bot": bot, "outcome": outcome, "delta": delta}


# --- machine à sous ---------------------------------------------------------------------------
SLOT_SYMBOLS = ["🍒", "🍋", "🍇", "🔔", "💎", "7️⃣"]
SLOT_WEIGHTS = [30, 25, 20, 13, 8, 4]
SLOT_TRIPLE = {"🍒": 5, "🍋": 8, "🍇": 12, "🔔": 25, "💎": 60, "7️⃣": 150}
SLOT_PAIR = 1.5  # deux symboles identiques (n'importe où)


def _slot_base_multiplier(reels: list[str]) -> float:
    a, b, c = reels
    if a == b == c:
        return float(SLOT_TRIPLE[a])
    if a == b or b == c or a == c:
        return SLOT_PAIR
    return 0.0


def slot_base_rtp() -> float:
    """Taux de redistribution théorique de la table de base (somme exacte sur les 6³ combinaisons)."""
    total = sum(SLOT_WEIGHTS)
    probs = [w / total for w in SLOT_WEIGHTS]
    rtp = 0.0
    for i, a in enumerate(SLOT_SYMBOLS):
        for j, b in enumerate(SLOT_SYMBOLS):
            for k, c in enumerate(SLOT_SYMBOLS):
                rtp += probs[i] * probs[j] * probs[k] * _slot_base_multiplier([a, b, c])
    return rtp


_SLOT_RTP = slot_base_rtp()


def slot_scale(edge: float) -> float:
    """Facteur appliqué aux gains pour que le retour moyen vaille 1 - avantage maison."""
    return (1 - edge) / _SLOT_RTP


def spin_reels(rng: random.Random) -> list[str]:
    return rng.choices(SLOT_SYMBOLS, weights=SLOT_WEIGHTS, k=3)


def slots(bet: int, edge: float, rng: random.Random) -> dict[str, Any]:
    reels = spin_reels(rng)
    mult = _slot_base_multiplier(reels)
    payout = int(bet * mult * slot_scale(edge)) if mult else 0
    return {"reels": reels, "multiplier": mult, "payout": payout, "delta": payout - bet}


def slot_paytable(edge: float) -> list[tuple[str, float]]:
    s = slot_scale(edge)
    rows = [(f"{sym} {sym} {sym}", round(m * s, 2)) for sym, m in sorted(SLOT_TRIPLE.items(), key=lambda kv: -kv[1])]
    rows.append((_("Deux symboles identiques"), round(SLOT_PAIR * s, 2)))
    return rows


# --- blackjack --------------------------------------------------------------------------------
RANKS = ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"]
SUITS = ["♠", "♥", "♦", "♣"]


def new_deck(rng: random.Random, decks: int = 2) -> list[str]:
    cards = [f"{r}{s}" for _ in range(decks) for s in SUITS for r in RANKS]
    rng.shuffle(cards)
    return cards


def card_rank(card: str) -> str:
    return card[:-1]


def hand_value(cards: Iterable[str]) -> tuple[int, bool]:
    """(valeur, souple) : les as valent 11 tant que la main ne dépasse pas 21, sinon 1."""
    total, aces = 0, 0
    for c in cards:
        r = card_rank(c)
        if r == "A":
            aces += 1
            total += 11
        elif r in ("J", "Q", "K"):
            total += 10
        else:
            total += int(r)
    while total > 21 and aces:
        total -= 10
        aces -= 1
    return total, aces > 0


def is_blackjack(cards: list[str]) -> bool:
    return len(cards) == 2 and hand_value(cards)[0] == 21


@dataclass
class Blackjack:
    bet: int
    deck: list[str]
    player: list[str] = field(default_factory=list)
    dealer: list[str] = field(default_factory=list)
    status: str = "playing"  # playing | win | blackjack | lose | push | bust
    payout: int = 0          # somme rendue au joueur (mise comprise)

    @classmethod
    def start(cls, bet: int, rng: random.Random, edge: float = 0.0, deck: list[str] | None = None) -> "Blackjack":
        g = cls(bet=bet, deck=list(deck) if deck is not None else new_deck(rng))
        g.player = [g.deck.pop(), g.deck.pop()]
        g.dealer = [g.deck.pop(), g.deck.pop()]
        if is_blackjack(g.player) or is_blackjack(g.dealer):
            g._settle(edge)
        return g

    def hit(self, edge: float = 0.0) -> None:
        if self.status != "playing":
            return
        self.player.append(self.deck.pop())
        value = hand_value(self.player)[0]
        if value > 21:
            self.status, self.payout = "bust", 0
        elif value == 21:
            self.stand(edge)

    def stand(self, edge: float = 0.0) -> None:
        if self.status != "playing":
            return
        while hand_value(self.dealer)[0] < 17:  # le croupier tire jusqu'à 17 (reste sur tous les 17)
            self.dealer.append(self.deck.pop())
        self._settle(edge)

    def _settle(self, edge: float) -> None:
        p, d = hand_value(self.player)[0], hand_value(self.dealer)[0]
        pbj, dbj = is_blackjack(self.player), is_blackjack(self.dealer)
        if pbj and dbj:
            self.status, self.payout = "push", self.bet
        elif pbj:
            self.status, self.payout = "blackjack", self.bet + apply_edge(self.bet * 3 // 2, edge)
        elif dbj:
            self.status, self.payout = "lose", 0
        elif p > 21:
            self.status, self.payout = "bust", 0
        elif d > 21 or p > d:
            self.status, self.payout = "win", self.bet + apply_edge(self.bet, edge)
        elif p == d:
            self.status, self.payout = "push", self.bet
        else:
            self.status, self.payout = "lose", 0

    def to_json(self) -> str:
        return json.dumps({"bet": self.bet, "deck": self.deck, "player": self.player, "dealer": self.dealer,
                           "status": self.status, "payout": self.payout})

    @classmethod
    def from_json(cls, raw: str) -> "Blackjack":
        d = json.loads(raw)
        return cls(bet=int(d["bet"]), deck=list(d["deck"]), player=list(d["player"]), dealer=list(d["dealer"]),
                   status=d.get("status", "playing"), payout=int(d.get("payout", 0)))


BJ_STATUS = {
    "playing": lazy_gettext("Partie en cours"),
    "win": lazy_gettext("Gagné"),
    "blackjack": lazy_gettext("Blackjack"),
    "lose": lazy_gettext("Perdu"),
    "push": lazy_gettext("Égalité, mise rendue"),
    "bust": lazy_gettext("Dépassé (plus de 21)"),
    "expired": lazy_gettext("Partie expirée, mise rendue"),
}


# --- duel -------------------------------------------------------------------------------------
def duel(bet: int, edge: float, rng: random.Random) -> dict[str, Any]:
    """Pile ou face entre deux membres : le gagnant empoche le pot moins la part de la maison."""
    pot = 2 * bet
    cut = int(pot * edge)
    return {"challenger_wins": rng.random() < 0.5, "payout": pot - cut, "cut": cut}


# --- défi du jour -----------------------------------------------------------------------------
QUESTIONS_FILE = Path(__file__).resolve().parent / "questions.json"


def builtin_questions() -> list[dict[str, Any]]:
    try:
        return normalize_questions(json.loads(QUESTIONS_FILE.read_text("utf-8")))
    except Exception:
        return []


def normalize_questions(raw: Any) -> list[dict[str, Any]]:
    out = []
    for q in raw or []:
        if not isinstance(q, dict):
            continue
        text = str(q.get("q") or "").strip()[:300]
        choices = [str(c).strip()[:80] for c in (q.get("choices") or []) if str(c).strip()][:4]
        try:
            answer = int(q.get("answer", 0))
        except (TypeError, ValueError):
            continue
        if text and len(choices) >= 2 and 0 <= answer < len(choices):
            out.append({"q": text, "choices": choices, "answer": answer})
    return out


def question_bank(cfg_quiz: dict[str, Any]) -> list[dict[str, Any]]:
    custom = normalize_questions(cfg_quiz.get("questions"))
    return custom or builtin_questions()


def question_index(day: date, n: int) -> int:
    """Question du jour : parcourt la banque dans un ordre mélangé stable (pas de répétition avant la fin)."""
    if n <= 0:
        return 0
    ordinal = day.toordinal()
    cycle, pos = divmod(ordinal, n)
    order = list(range(n))
    seed = int(hashlib.sha256(f"rbot-quiz-{cycle}".encode()).hexdigest()[:12], 16)
    random.Random(seed).shuffle(order)
    return order[pos]


def daily_question(day: date, cfg_quiz: dict[str, Any]) -> tuple[int, dict[str, Any]] | None:
    bank = question_bank(cfg_quiz)
    if not bank:
        return None
    i = question_index(day, len(bank))
    return i, bank[i]


# --- boutique ---------------------------------------------------------------------------------
def can_buy(item: dict[str, Any], *, balance: int, owned: int, role_ids: Iterable[str],
            levels_available: bool) -> str | None:
    """Renvoie la raison du refus, ou None si l'achat est possible."""
    if not item.get("enabled"):
        return _("Cet article n'est plus en vente.")
    if item.get("kind") == "xp_boost" and not levels_available:
        return _("Le boost d'XP n'est pas disponible : le module Niveaux est inactif.")
    stock = item.get("stock")
    if stock is not None and int(stock) <= 0:
        return _("Rupture de stock.")
    limit = int(item.get("per_member_limit") or 0)
    if limit and owned >= limit:
        return _("Limite atteinte (%(limit)s par membre).", limit=limit)
    req = str(item.get("required_role") or "")
    if req and req not in {str(r) for r in role_ids}:
        return _("Il te manque le rôle requis pour cet article.")
    if balance < int(item.get("price") or 0):
        return _("Solde insuffisant.")
    return None


def parse_id_list(values: Iterable[Any]) -> list[str]:
    out: list[str] = []
    for v in values:
        for part in str(v or "").replace(";", ",").split(","):
            p = part.strip().strip("<#@&>")
            if p.isdigit() and p not in out:
                out.append(p)
    return out
