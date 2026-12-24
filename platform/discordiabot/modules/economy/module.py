"""Classe du module Économie & mini-jeux."""
from __future__ import annotations

import asyncio
import copy
import logging
import random
import time
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

import discord
from discord.ext import commands
from fastapi import APIRouter

from discordiabot.i18n import _, lazy_gettext, ngettext
from discordiabot.modules.base import Module

from . import logic
from .repo import SCHEMA, EconomyRepo

log = logging.getLogger("discordiabot.economy")

GAME_TTL = {"blackjack": 120, "duel": 60}
COLOR = 0xF1C40F


class EconomyError(Exception):
    """Refus lisible par le membre (solde insuffisant, délai, salon…)."""


def member_name(member: Any) -> str:
    return str(getattr(member, "display_name", None) or getattr(member, "name", None) or member.id)


def avatar_url(member: Any) -> str:
    url = getattr(getattr(member, "display_avatar", None), "url", None)
    return str(url) if url else ""


def role_ids(member: Any) -> list[str]:
    return [str(r.id) for r in getattr(member, "roles", []) or []]


def _deep_merge(default: dict[str, Any], stored: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(default)
    for k, v in (stored or {}).items():
        if isinstance(out.get(k), dict) and isinstance(v, dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


class EconomyModule(Module):
    name = "economy"
    member_data = {'economy_wallets': ('user_id',), 'economy_transactions': ('user_id',), 'economy_cooldowns': ('user_id',), 'economy_purchases': ('user_id',), 'economy_games': ('user_id',), 'economy_quiz_answers': ('user_id',)}
    group = "Communauté"  # i18n: ok
    nav_order = 1
    title = lazy_gettext("Économie & mini-jeux")
    description = lazy_gettext("Monnaie du serveur, récompenses quotidiennes, boutique de rôles et mini-jeux.")
    icon = "🪙"
    glyph = "coin"
    enabled_by_default = False
    default_config: dict[str, Any] = logic.DEFAULT_CONFIG
    schema = SCHEMA

    def __init__(self, core):
        super().__init__(core)
        self.repo = EconomyRepo(core)
        self._locks: dict[str, asyncio.Lock] = {}
        self._items_registered = False
        self.rng: random.Random = random.SystemRandom()

    # --- points d'extension -----------------------------------------------------------------
    def cog(self) -> commands.Cog | None:
        from .cog import EconomyCog

        return EconomyCog(self)

    def router(self) -> APIRouter | None:
        from .web import build_router

        return build_router(self)

    def public_router(self) -> APIRouter | None:
        from .web import build_public_router

        return build_public_router(self)

    def register_dynamic_items(self) -> None:
        if self._items_registered or self.core.bot is None:
            return
        from .views import DYNAMIC_ITEMS

        self.core.bot.add_dynamic_items(*DYNAMIC_ITEMS)
        self._items_registered = True

    async def on_ready(self) -> None:
        self.register_dynamic_items()
        try:
            cfg = await self.get_config()
            await self.repo.purge_transactions(int(cfg.get("transactions_retention_days") or 0))
        except Exception:
            log.exception("Purge de l'historique des transactions impossible")

    async def get_config(self) -> dict[str, Any]:
        row = await self.core.db.get_module_row(self.name)
        return _deep_merge(self.default_config, row["config"] if row else {})

    # --- utilitaires --------------------------------------------------------------------------
    @property
    def tz(self) -> ZoneInfo:
        try:
            return ZoneInfo(self.core.settings.timezone or "Europe/Paris")
        except Exception:
            return logic.PARIS

    def lock(self, key: Any) -> asyncio.Lock:
        k = str(key)
        if k not in self._locks:
            if len(self._locks) > 5000:
                self._locks = {kk: v for kk, v in self._locks.items() if v.locked()}
            self._locks[k] = asyncio.Lock()
        return self._locks[k]

    async def money(self, n: int) -> str:
        return logic.money(n, await self.get_config())

    async def levels_module(self) -> Any | None:
        levels = self.core.modules.get("levels")
        if levels is None or not hasattr(levels, "grant_xp"):
            return None
        try:
            return levels if await levels.is_enabled() else None
        except Exception:
            return None

    async def log_event(self, title: str, description: str, *, color: int = COLOR, member: Any = None) -> None:
        try:
            embed = discord.Embed(title=title, description=description, color=color,
                                  timestamp=datetime.now(timezone.utc))
            if member is not None and avatar_url(member):
                embed.set_thumbnail(url=avatar_url(member))
            await self.core.emit_log(embed, "economy")
        except Exception:
            log.exception("Journal économie")

    async def credit(self, member: Any, amount: int, reason: str, ref: str = "", **kw: Any) -> int:
        return await self.repo.credit(member.id, amount, reason, ref, username=member_name(member),
                                      avatar=avatar_url(member), **kw)

    # --- gains passifs ------------------------------------------------------------------------
    async def handle_message(self, message: Any, *, now: float | None = None, rng: random.Random | None = None) -> int:
        """Gain d'un message (petit montant, délai, salons exclus). Renvoie le montant gagné."""
        if message.guild is None or getattr(message, "webhook_id", None):
            return 0
        member = message.author
        if getattr(member, "bot", False) or not await self.is_enabled():
            return 0
        cfg = await self.get_config()
        now = time.time() if now is None else now
        await self._xp_boost(message, now)
        mcfg = cfg["message"]
        if not mcfg.get("enabled"):
            return 0
        excluded = {str(c) for c in mcfg.get("excluded_channels") or []}
        channel = message.channel
        if str(channel.id) in excluded or str(getattr(channel, "parent_id", "") or "") in excluded:
            return 0
        async with self.lock(member.id):
            wallet = await self.repo.wallet(member.id)
            if wallet and logic.is_on_cooldown(wallet["last_message_ts"], now, int(mcfg.get("cooldown") or 0)):
                return 0
            amount = logic.roll_amount(mcfg.get("min", 1), mcfg.get("max", 3), rng or self.rng)
            await self.credit(member, amount, "message", str(channel.id), now=now,
                              extra=[("UPDATE economy_wallets SET last_message_ts = ? WHERE user_id = ?",
                                      (now, str(member.id)))])
        return amount

    async def _xp_boost(self, message: Any, now: float) -> int:
        """Boost d'XP personnel acheté : XP bonus via le module Niveaux (sans le modifier), au rythme de son délai."""
        try:
            levels = await self.levels_module()
            if levels is None:
                return 0
            member = message.author
            mult = await self.repo.active_boost(member.id, now)
            if mult <= 1:
                return 0
            lcfg = await levels.get_config()
            excluded = {str(c) for c in lcfg.get("no_xp_channels") or []}
            if str(message.channel.id) in excluded or set(role_ids(member)) & {str(r) for r in lcfg.get("no_xp_roles") or []}:
                return 0
            async with self.lock(f"xp:{member.id}"):
                last = await self.repo.get_cooldown(member.id, "xpboost")
                if logic.is_on_cooldown(last, now, int(lcfg.get("cooldown") or 60)):
                    return 0
                await self.repo.set_cooldown(member.id, "xpboost", now)
            avg = (int(lcfg.get("xp_min", 15)) + int(lcfg.get("xp_max", 25))) / 2
            bonus = max(1, round(avg * (mult - 1)))
            await levels.grant_xp(member, bonus, channel=message.channel)
            return bonus
        except Exception:
            log.exception("Boost d'XP")
            return 0

    async def voice_tick(self, guild: Any, *, now: float | None = None) -> int:
        if guild is None or not await self.is_enabled():
            return 0
        cfg = await self.get_config()
        per_min = int(cfg["voice"].get("per_minute") or 0)
        if not cfg["voice"].get("enabled") or per_min <= 0:
            return 0
        afk = getattr(getattr(guild, "afk_channel", None), "id", None)
        credited = 0
        for channel in list(getattr(guild, "voice_channels", []) or []) + list(getattr(guild, "stage_channels", []) or []):
            if afk is not None and channel.id == afk:
                continue
            humans = [m for m in channel.members if not m.bot]
            if len(humans) < 2:
                continue
            for member in humans:
                voice = getattr(member, "voice", None)
                if voice is None or voice.self_deaf or voice.deaf:
                    continue
                await self.credit(member, per_min, "voice", str(channel.id), now=now)
                credited += 1
        return credited

    async def claim_daily(self, member: Any, *, now: float | None = None) -> logic.DailyResult:
        if not await self.is_enabled():
            raise EconomyError(_("L'économie est désactivée."))
        cfg = await self.get_config()
        if not cfg["daily"].get("enabled"):
            raise EconomyError(_("La récompense quotidienne est désactivée."))
        now = time.time() if now is None else now
        async with self.lock(member.id):
            w = await self.repo.wallet(member.id)
            res = logic.daily_claim(w["daily_day"] if w and w["daily_day"] else None,
                                    int(w["daily_streak"]) if w else 0, now, cfg["daily"], self.tz)
            if not res.ok:
                return res
            today = logic.paris_day(now, self.tz).isoformat()
            await self.credit(member, res.amount, "daily", f"série {res.streak}", now=now,  # i18n: ok (référence enregistrée)
                              extra=[("UPDATE economy_wallets SET daily_day = ?, daily_streak = ? WHERE user_id = ?",
                                      (today, res.streak, str(member.id)))])
        return res

    async def work(self, member: Any, *, now: float | None = None, rng: random.Random | None = None) -> tuple[int, str]:
        if not await self.is_enabled():
            raise EconomyError(_("L'économie est désactivée."))
        cfg = await self.get_config()
        wcfg = cfg["work"]
        if not wcfg.get("enabled"):
            raise EconomyError(_("La commande travail est désactivée."))
        now = time.time() if now is None else now
        cd = max(0, int(float(wcfg.get("cooldown_hours") or 0) * 3600))
        async with self.lock(member.id):
            w = await self.repo.wallet(member.id)
            if w and logic.is_on_cooldown(w["work_ts"], now, cd):
                left = logic.cooldown_left(w["work_ts"], now, cd)
                raise EconomyError(_("Tu es encore fatigué : reviens dans %(duration)s.", duration=logic.fmt_duration(left)))
            r = rng or self.rng
            amount = logic.roll_amount(wcfg.get("min", 60), wcfg.get("max", 140), r)
            line = logic.work_line(r)
            await self.credit(member, amount, "work", str(line)[:60], now=now,
                              extra=[("UPDATE economy_wallets SET work_ts = ? WHERE user_id = ?", (now, str(member.id)))])
        return amount, line

    async def process_levelups(self) -> int:
        """Lit les passages de niveau du module Niveaux (table levels_events) et verse le bonus. Renvoie le nombre."""
        if "levels" not in self.core.modules:
            return 0
        exists = await self.core.db.fetchone(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'levels_events'")
        if not exists:
            return 0
        top = await self.core.db.fetchone("SELECT COALESCE(MAX(id), 0) AS id FROM levels_events")
        last_raw = await self.repo.meta("levels_last_event")
        if last_raw is None:  # premier passage : on ne paie pas l'historique
            await self.repo.set_meta("levels_last_event", str(top["id"]))
            return 0
        last = int(last_raw)
        rows = await self.core.db.fetchall(
            "SELECT * FROM levels_events WHERE id > ? ORDER BY id ASC LIMIT 200", (last,))
        if not rows:
            return 0
        await self.repo.set_meta("levels_last_event", str(rows[-1]["id"]))
        if not await self.is_enabled():
            return 0
        cfg = await self.get_config()
        per = int(cfg["levelup"].get("per_level") or 0)
        if not cfg["levelup"].get("enabled") or per <= 0:
            return 0
        paid = 0
        for r in rows:
            gained = max(0, int(r["new_level"]) - int(r["old_level"]))
            if gained:
                await self.repo.credit(r["user_id"], per * gained, "levelup", f"niveau {r['new_level']}",  # i18n: ok (référence enregistrée)
                                       username=r.get("username") or None)
                paid += 1
        return paid

    # --- portefeuille ---------------------------------------------------------------------------
    async def pay(self, sender: Any, target: Any, amount: int, *, now: float | None = None) -> dict[str, int]:
        if not await self.is_enabled():
            raise EconomyError(_("L'économie est désactivée."))
        cfg = await self.get_config()
        pcfg = cfg["pay"]
        if not pcfg.get("enabled"):
            raise EconomyError(_("Les paiements entre membres sont désactivés."))
        if getattr(target, "bot", False):
            raise EconomyError(_("Les bots n'ont pas de portefeuille."))
        if target.id == sender.id:
            raise EconomyError(_("Tu ne peux pas te payer toi-même."))
        amount = int(amount)
        if amount <= 0:
            raise EconomyError(_("Le montant doit être positif."))
        now = time.time() if now is None else now
        min_days = int(pcfg.get("min_account_days") or 0)
        if min_days:
            for who in (sender, target):
                created = getattr(who, "created_at", None)
                if created is not None and (now - created.timestamp()) < min_days * 86400:
                    raise EconomyError(ngettext(
                        "Les comptes Discord de moins de %(n)s jour ne peuvent ni envoyer ni recevoir de paiements.",
                        "Les comptes Discord de moins de %(n)s jours ne peuvent ni envoyer ni recevoir de paiements.",
                        min_days))
        tax = logic.tax_for(amount, pcfg.get("tax_percent", 0))
        async with self.lock(sender.id):
            cap = int(pcfg.get("daily_cap") or 0)
            if cap:
                sent = await self.repo.sum_since(sender.id, "pay_out", logic.day_start_ts(now, self.tz))
                if sent + amount > cap:
                    left = max(0, cap - sent)
                    raise EconomyError(_("Plafond quotidien atteint : tu peux encore envoyer %(amount)s aujourd'hui.",
                                         amount=logic.money(left, cfg)))
            bal = await self.repo.transfer(sender.id, target.id, amount, tax, to_name=member_name(target), now=now)
        if bal is None:
            need = logic.money(amount + tax, cfg)
            if tax:
                raise EconomyError(_("Solde insuffisant : il te faut %(amount)s (dont %(tax)s de taxe).",
                                     amount=need, tax=logic.money(tax, cfg)))
            raise EconomyError(_("Solde insuffisant : il te faut %(amount)s.", amount=need))
        return {"amount": amount, "tax": tax, "balance": bal}

    async def admin_adjust(self, action: str, member: Any, amount: int, actor: Any = None) -> tuple[int, int]:
        """donner | retirer | definir. Renvoie (ancien solde, nouveau solde)."""
        amount = max(0, min(int(amount), logic.MAX_AMOUNT))
        with self.server_locale():  # le nom est enregistré dans l'historique : langue du serveur
            who = member_name(actor) if actor is not None else _("tableau de bord")
        async with self.lock(member.id):
            old = await self.repo.balance(member.id)
            if action == "donner":
                new = await self.credit(member, amount, "admin_give", who)
            elif action == "retirer":
                _taken, new = await self.repo.take_up_to(member.id, amount, "admin_take", who)
            elif action == "definir":
                old, new = await self.repo.set_balance(member.id, amount, "admin_set", who, username=member_name(member))
            else:
                raise EconomyError(_("Action inconnue."))
        cfg = await self.get_config()
        with self.server_locale():  # journal du staff : langue du serveur
            sentence = {"donner": _("%(who)s ajoute %(amount)s pour <@%(uid)s> (%(name)s)."),
                        "retirer": _("%(who)s retire %(amount)s pour <@%(uid)s> (%(name)s)."),
                        "definir": _("%(who)s définit %(amount)s pour <@%(uid)s> (%(name)s).")}[action]
            sentence = sentence % {"who": who, "amount": logic.money(amount, cfg), "uid": member.id,
                                   "name": member_name(member)}
            await self.log_event(_("🪙 Ajustement de solde"),
                                 sentence + "\n" + _("Solde : %(old)s → **%(new)s**.", old=logic.money(old, cfg),
                                                     new=logic.money(new, cfg)), member=member)
        return old, new

    # --- boutique ---------------------------------------------------------------------------
    async def buy_item(self, member: Any, item_id: int, *, now: float | None = None) -> dict[str, Any]:
        if not await self.is_enabled():
            raise EconomyError(_("L'économie est désactivée."))
        cfg = await self.get_config()
        item = await self.repo.item(item_id)
        if item is None:
            raise EconomyError(_("Cet article n'existe plus."))
        now = time.time() if now is None else now
        levels = await self.levels_module()
        guild = getattr(member, "guild", None)
        role = None
        if item["kind"] in ("role", "temp_role", "color"):
            role = guild.get_role(int(item["role_id"])) if guild is not None and str(item["role_id"]).isdigit() else None
            if role is None:
                raise EconomyError(_("Le rôle de cet article est introuvable : préviens le staff."))
            if item["kind"] == "role" and str(role.id) in role_ids(member):
                raise EconomyError(_("Tu as déjà ce rôle."))
        async with self.lock(member.id):
            owned = await self.repo.owned_count(member.id, item["id"])
            balance = await self.repo.balance(member.id)
            reason = logic.can_buy(item, balance=balance, owned=owned, role_ids=role_ids(member),
                                   levels_available=levels is not None)
            if reason:
                raise EconomyError(reason)
            expires = None
            if item["kind"] == "temp_role":
                expires = now + max(1, int(item["duration_days"] or 1)) * 86400
            elif item["kind"] == "xp_boost":
                expires = now + max(1, int(item["duration_hours"] or 1)) * 3600
            new_balance, purchase_id = await self.repo.buy(member.id, item, expires_at=expires, now=now)
        if new_balance is None:
            raise EconomyError(_("Achat impossible : solde ou stock insuffisant."))
        try:
            await self._deliver(member, item, role, purchase_id, cfg)
        except discord.HTTPException:
            # rôle impossible à donner (hiérarchie, permissions) : remboursement intégral
            await self.repo.deactivate_purchase(purchase_id)
            await self.credit(member, int(item["price"]), "shop", f"remboursement item:{item['id']}")  # i18n: ok (référence enregistrée)
            if item.get("stock") is not None:
                await self.repo._run([("UPDATE economy_shop_items SET stock = stock + 1 WHERE id = ?", (item["id"],))])
            raise EconomyError(_("Le bot n'a pas pu te donner le rôle : tu as été remboursé. Préviens le staff."))
        with self.server_locale():  # journal du staff : langue du serveur
            text = _("<@%(uid)s> (%(name)s) achète **%(item)s** pour %(price)s.", uid=member.id,
                     name=member_name(member), item=item["name"], price=logic.money(item["price"], cfg))
            if expires:
                text += "\n" + _("Expire <t:%(ts)s:R>.", ts=int(expires))
            await self.log_event(_("🛒 Achat en boutique"), text, member=member)
        return {"item": item, "balance": new_balance, "expires": expires, "purchase_id": purchase_id}

    async def _deliver(self, member: Any, item: dict[str, Any], role: Any, purchase_id: int, cfg: dict[str, Any]) -> None:
        with self.server_locale():  # raisons d'audit et message du staff : langue du serveur
            await self._deliver_localized(member, item, role, purchase_id, cfg)

    async def _deliver_localized(self, member: Any, item: dict[str, Any], role: Any, purchase_id: int,
                                 cfg: dict[str, Any]) -> None:
        kind = item["kind"]
        if kind == "color":
            color_ids = {str(i["role_id"]) for i in await self.repo.items() if i["kind"] == "color"}
            old = [r for r in getattr(member, "roles", []) if str(r.id) in color_ids and r.id != role.id]
            if old:
                await member.remove_roles(*old, reason=_("Boutique : changement de couleur"))
            await self.repo.deactivate_kind(member.id, "color", keep_id=purchase_id)
        if role is not None and str(role.id) not in role_ids(member):
            await member.add_roles(role, reason=_("Boutique : %(item)s", item=item["name"]))
        if kind == "custom":
            text = _("🛒 <@%(uid)s> (%(name)s) a acheté **%(item)s** (%(price)s). À traiter par le staff.",
                     uid=member.id, name=member_name(member), item=item["name"],
                     price=logic.money(item["price"], cfg))
            dest = self.core.channel(cfg.get("staff_channel"))
            if dest is not None:
                try:
                    await dest.send(text, allowed_mentions=discord.AllowedMentions.none())
                except discord.HTTPException:
                    log.warning("Message au staff impossible")

    async def expire_purchases(self, *, now: float | None = None) -> int:
        """Retire les rôles temporaires arrivés à échéance et clôt les boosts terminés."""
        now = time.time() if now is None else now
        rows = await self.repo.expired_purchases(now)
        guild = self.core.guild()
        done = 0
        for p in rows:
            await self.repo.deactivate_purchase(p["id"])
            done += 1
            if p["kind"] != "temp_role" or guild is None:
                continue
            still = await self.core.db.fetchone(
                "SELECT COUNT(*) AS n FROM economy_purchases WHERE user_id = ? AND role_id = ? AND active = 1",
                (p["user_id"], p["role_id"]))
            if still and int(still["n"]):
                continue  # un autre achat actif couvre encore ce rôle
            member = guild.get_member(int(p["user_id"]))
            role = guild.get_role(int(p["role_id"])) if str(p["role_id"]).isdigit() else None
            if member is None or role is None:
                continue
            try:
                with self.server_locale():
                    reason = _("Boutique : fin de %(item)s", item=p["item_name"])
                await member.remove_roles(role, reason=reason)
            except discord.HTTPException:
                log.warning("Retrait du rôle temporaire %s impossible", p["role_id"])
        return done

    # --- mini-jeux ----------------------------------------------------------------------------
    async def check_game(self, game: str, member: Any, bet: int, channel: Any, *, now: float) -> dict[str, Any]:
        """Vérifie module, jeu, salon, mise et délai. Renvoie la config du jeu."""
        if not await self.is_enabled():
            raise EconomyError(_("L'économie est désactivée."))
        cfg = await self.get_config()
        g = cfg["games"].get(game) or {}
        if not g.get("enabled"):
            raise EconomyError(_("%(game)s est désactivé.", game=logic.GAMES.get(game, game)))
        allowed = {str(c) for c in cfg["games"].get("channels") or []}
        if allowed and channel is not None:
            here = {str(getattr(channel, "id", "")), str(getattr(channel, "parent_id", "") or "")}
            if not here & allowed:
                where = ", ".join(f"<#{c}>" for c in sorted(allowed))
                raise EconomyError(_("Les mini-jeux se jouent dans %(where)s.", where=where))
        lo, hi = int(g.get("min_bet", 1)), int(g.get("max_bet", 1000))
        if bet < lo or bet > hi:
            raise EconomyError(_("Mise entre %(lo)s et %(hi)s.", lo=logic.money(lo, cfg), hi=logic.money(hi, cfg)))
        last = await self.repo.get_cooldown(member.id, f"game:{game}")
        cd = int(g.get("cooldown") or 0)
        if logic.is_on_cooldown(last, now, cd):
            raise EconomyError(_("Patiente encore %(duration)s.", duration=logic.fmt_duration(logic.cooldown_left(last, now, cd))))
        return {**g, "edge": logic.edge_fraction(cfg["games"]), "cfg": cfg}

    async def _stake(self, game: str, member: Any, bet: int, now: float, ref: str = "") -> None:
        bal = await self.repo.debit(member.id, bet, game, ref, now=now)
        if bal is None:
            raise EconomyError(_("Solde insuffisant pour cette mise."))
        await self.repo.set_cooldown(member.id, f"game:{game}", now)

    async def _payout(self, game: str, member: Any, payout: int, bet: int, cfg: dict[str, Any], ref: str = "") -> int:
        bal = await self.credit(member, payout, game, ref) if payout > 0 else await self.repo.balance(member.id)
        if payout - bet >= int(cfg.get("big_win") or 0) > 0:
            with self.server_locale():  # journal du staff : langue du serveur
                await self.log_event(_("🎰 Gros gain"),
                                     _("<@%(uid)s> (%(name)s) gagne %(amount)s net au jeu %(game)s.", uid=member.id,
                                       name=member_name(member), amount=logic.money(payout - bet, cfg),
                                       game=logic.GAMES.get(game, game)), member=member)
        return bal

    async def play_coinflip(self, member: Any, bet: int, choice: str, channel: Any = None, *,
                            now: float | None = None, rng: random.Random | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        if choice not in logic.COIN_SIDES:
            raise EconomyError(_("Choisis pile ou face."))
        async with self.lock(member.id):
            g = await self.check_game("coinflip", member, bet, channel, now=now)
            await self._stake("coinflip", member, bet, now)
            res = logic.coinflip(bet, choice, g["edge"], rng or self.rng)
            payout = bet + res["delta"] if res["won"] else 0
            res["balance"] = await self._payout("coinflip", member, payout, bet, g["cfg"])
        return res

    async def play_dice(self, member: Any, bet: int, channel: Any = None, *, now: float | None = None,
                        rng: random.Random | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        async with self.lock(member.id):
            g = await self.check_game("dice", member, bet, channel, now=now)
            await self._stake("dice", member, bet, now)
            res = logic.dice(bet, g["edge"], rng or self.rng)
            res["balance"] = await self._payout("dice", member, bet + res["delta"], bet, g["cfg"])
        return res

    async def play_slots(self, member: Any, bet: int, channel: Any = None, *, now: float | None = None,
                         rng: random.Random | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        async with self.lock(member.id):
            g = await self.check_game("slots", member, bet, channel, now=now)
            await self._stake("slots", member, bet, now)
            res = logic.slots(bet, g["edge"], rng or self.rng)
            res["balance"] = await self._payout("slots", member, res["payout"], bet, g["cfg"])
        return res

    async def start_blackjack(self, member: Any, bet: int, channel: Any = None, *, now: float | None = None,
                              rng: random.Random | None = None, deck: list[str] | None = None) -> tuple[int, logic.Blackjack]:
        now = time.time() if now is None else now
        async with self.lock(member.id):
            g = await self.check_game("blackjack", member, bet, channel, now=now)
            await self._stake("blackjack", member, bet, now)
            game = logic.Blackjack.start(bet, rng or self.rng, g["edge"], deck=deck)
            gid = await self.repo.create_game("blackjack", member.id, bet, game.to_json(), now + GAME_TTL["blackjack"],
                                              channel_id=str(getattr(channel, "id", "") or ""), now=now)
            if game.status != "playing":
                await self._finish_blackjack(gid, member, game, g["cfg"])
        return gid, game

    async def blackjack_action(self, game_id: int, member: Any, action: str) -> tuple[dict[str, Any], logic.Blackjack]:
        async with self.lock(f"game:{game_id}"):
            row = await self.repo.game(game_id)
            if row is None or row["kind"] != "blackjack":
                raise EconomyError(_("Partie introuvable."))
            if str(row["user_id"]) != str(member.id):
                raise EconomyError(_("Ce n'est pas ta partie : lance la tienne avec /blackjack."))
            if row["status"] != "open":
                raise EconomyError(_("Cette partie est terminée."))
            cfg = await self.get_config()
            edge = logic.edge_fraction(cfg["games"])
            game = logic.Blackjack.from_json(row["state"])
            if action == "hit":
                game.hit(edge)
            else:
                game.stand(edge)
            await self.repo.update_game(game_id, state=game.to_json())
            if game.status != "playing":
                await self._finish_blackjack(game_id, member, game, cfg)
            return row, game

    async def _finish_blackjack(self, game_id: int, member: Any, game: logic.Blackjack, cfg: dict[str, Any]) -> None:
        if await self.repo.close_game(game_id, "done"):
            await self._payout("blackjack", member, game.payout, game.bet, cfg, ref=f"partie {game_id}")  # i18n: ok (référence enregistrée)

    async def create_duel(self, challenger: Any, target: Any, bet: int, channel: Any = None, *,
                          now: float | None = None) -> int:
        now = time.time() if now is None else now
        if getattr(target, "bot", False) or target.id == challenger.id:
            raise EconomyError(_("Choisis un autre membre (pas toi, pas un bot)."))
        async with self.lock(challenger.id):
            await self.check_game("duel", challenger, bet, channel, now=now)
            if await self.repo.balance(target.id) < bet:
                raise EconomyError(_("%(name)s n'a pas assez de pièces pour suivre cette mise.", name=member_name(target)))
            await self._stake("duel", challenger, bet, now, ref=f"défi {target.id}")  # i18n: ok (référence enregistrée)
            return await self.repo.create_game("duel", challenger.id, bet, "{}", now + GAME_TTL["duel"],
                                               other_id=str(target.id),
                                               channel_id=str(getattr(channel, "id", "") or ""), now=now)

    async def answer_duel(self, game_id: int, member: Any, accept: bool, *,
                          rng: random.Random | None = None, now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        row = await self.repo.game(game_id)
        if row is None or row["kind"] != "duel":
            raise EconomyError(_("Duel introuvable."))
        uid = str(member.id)
        if uid not in (row["other_id"], row["user_id"]):
            raise EconomyError(_("Ce duel ne te concerne pas."))
        if accept and uid != row["other_id"]:
            raise EconomyError(_("Seul le membre défié peut accepter."))
        if now > float(row["expires_ts"]) and row["status"] == "open":
            await self.expire_games(now=now)
            raise EconomyError(_("Ce duel a expiré."))
        cfg = await self.get_config()
        bet = int(row["bet"])
        if not accept:
            if not await self.repo.close_game(game_id, "refused"):
                raise EconomyError(_("Ce duel est déjà terminé."))
            await self.repo.credit(row["user_id"], bet, "duel_refund", f"duel {game_id}")
            return {"status": "refused", "by": uid}
        if not await self.repo.close_game(game_id, "busy"):
            raise EconomyError(_("Ce duel est déjà terminé."))
        async with self.lock(uid):
            if await self.repo.debit(uid, bet, "duel", f"duel {game_id}") is None:
                await self.repo.close_game(game_id, "cancelled", expect="busy")
                await self.repo.credit(row["user_id"], bet, "duel_refund", f"duel {game_id}")
                raise EconomyError(_("Solde insuffisant pour accepter : le duel est annulé et la mise rendue."))
        res = logic.duel(bet, logic.edge_fraction(cfg["games"]), rng or self.rng)
        winner = row["user_id"] if res["challenger_wins"] else uid
        loser = uid if res["challenger_wins"] else row["user_id"]
        await self.repo.credit(winner, res["payout"], "duel", f"duel {game_id}")
        await self.repo.close_game(game_id, "done", expect="busy")
        if res["payout"] - bet >= int(cfg.get("big_win") or 0) > 0:
            with self.server_locale():  # journal du staff : langue du serveur
                await self.log_event(_("⚔️ Gros duel"), _("<@%(winner)s> bat <@%(loser)s> et empoche %(amount)s.",
                                                         winner=winner, loser=loser,
                                                         amount=logic.money(res["payout"], cfg)))
        return {"status": "done", "winner": winner, "loser": loser, "payout": res["payout"], "cut": res["cut"],
                "bet": bet}

    async def expire_games(self, *, now: float | None = None) -> list[dict[str, Any]]:
        """Rembourse les parties expirées (blackjack 2 min, duel 60 s). Renvoie les parties traitées."""
        now = time.time() if now is None else now
        done = []
        for g in await self.repo.expired_games(now):
            if g["status"] != "open" or not await self.repo.close_game(g["id"], "expired"):
                continue
            reason = "blackjack_refund" if g["kind"] == "blackjack" else "duel_refund"
            await self.repo.credit(g["user_id"], int(g["bet"]), reason, f"partie {g['id']}", now=now)  # i18n: ok
            done.append(g)
        return done

    # --- défi du jour ----------------------------------------------------------------------------
    async def quiz_today(self, *, now: float | None = None) -> tuple[str, int, dict[str, Any]] | None:
        cfg = await self.get_config()
        now = time.time() if now is None else now
        day = logic.paris_day(now, self.tz)
        q = logic.daily_question(day, cfg["quiz"])
        if q is None:
            return None
        return day.strftime("%Y%m%d"), q[0], q[1]

    async def answer_quiz(self, member: Any, day: str, choice: int, *, now: float | None = None) -> dict[str, Any]:
        if not await self.is_enabled():
            raise EconomyError(_("L'économie est désactivée."))
        cfg = await self.get_config()
        if not cfg["quiz"].get("enabled"):
            raise EconomyError(_("Le défi du jour est désactivé."))
        now = time.time() if now is None else now
        today = await self.quiz_today(now=now)
        if today is None or today[0] != day:
            raise EconomyError(_("Ce défi est terminé : lance /defi-du-jour pour celui d'aujourd'hui."))
        q = today[2]
        correct = int(choice) == int(q["answer"])
        if not await self.repo.record_quiz(day, member.id, correct, now):
            raise EconomyError(_("Tu as déjà répondu au défi d'aujourd'hui. Rendez-vous demain."))
        reward = 0
        if correct:
            reward = int(cfg["quiz"].get("reward") or 0)
            if cfg["quiz"].get("mode") == "first":
                winners = await self.repo.quiz_winners(day)
                if not winners or str(winners[0]["user_id"]) != str(member.id):
                    reward = 0
            if reward:
                await self.credit(member, reward, "quiz", day, now=now)
        return {"correct": correct, "reward": reward, "answer": q["choices"][q["answer"]]}
