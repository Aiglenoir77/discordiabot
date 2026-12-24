"""Événements, boucles et commandes slash du module Économie."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import TYPE_CHECKING, Any

import discord
from discord import app_commands
from discord.app_commands import locale_str
from discord.ext import commands, tasks

from discordiabot.i18n import _

from . import logic
from .module import EconomyError, member_name
from .views import (COLOR, LOSE, NEUTRAL, WIN, blackjack_embed, blackjack_view, duel_view, quiz_embed, quiz_view,
                    shop_embed, shop_view)

if TYPE_CHECKING:
    from .module import EconomyModule

log = logging.getLogger("discordiabot.economy")

ADMIN_ACTIONS = [
    app_commands.Choice(name=locale_str("donner"), value="donner"),
    app_commands.Choice(name=locale_str("retirer"), value="retirer"),
    app_commands.Choice(name=locale_str("définir"), value="definir"),
]
COIN_CHOICES = [app_commands.Choice(name=locale_str("pile"), value="pile"),
                app_commands.Choice(name=locale_str("face"), value="face")]
DICE_FACES = ["⚀", "⚁", "⚂", "⚃", "⚄", "⚅"]
MAX = logic.MAX_AMOUNT


class EconomyCog(commands.Cog, name="Économie"):  # i18n: ok (nom technique du cog)
    def __init__(self, module: "EconomyModule"):
        self.module = module
        self.core = module.core

    async def cog_load(self) -> None:
        self.minute_loop.start()
        self.games_loop.start()

    async def cog_unload(self) -> None:
        self.minute_loop.cancel()
        self.games_loop.cancel()

    # --- événements et boucles -----------------------------------------------------------------
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.guild is None or not isinstance(message.author, discord.Member):
            return
        try:
            await self.module.handle_message(message)
        except Exception:
            log.exception("Gain du message %s", message.id)

    @tasks.loop(minutes=1)
    async def minute_loop(self) -> None:
        for name, job in (("vocal", lambda: self.module.voice_tick(self.core.guild())),
                          ("niveaux", self.module.process_levelups),
                          ("achats expirés", self.module.expire_purchases)):  # i18n: ok (journal)
            try:
                await job()
            except Exception:
                log.exception("Boucle économie (%s)", name)

    @tasks.loop(seconds=15)
    async def games_loop(self) -> None:
        try:
            expired = await self.module.expire_games()
        except Exception:
            log.exception("Expiration des parties")
            return
        for g in expired:
            await self._close_message(g)

    @minute_loop.before_loop
    @games_loop.before_loop
    async def _before(self) -> None:
        if self.core.bot is not None:
            await self.core.bot.wait_until_ready()

    async def _close_message(self, g: dict[str, Any]) -> None:
        channel = self.core.channel(g.get("channel_id"))
        if channel is None or not g.get("message_id"):
            return
        cfg = await self.module.get_config()
        if g["kind"] == "blackjack":
            game = logic.Blackjack.from_json(g["state"])
            member = self.core.guild().get_member(int(g["user_id"])) if self.core.guild() else None
            with self.module.server_locale():  # message public : langue du serveur
                embed = blackjack_embed(game, member or f"<@{g['user_id']}>", cfg, status="expired")
        else:
            with self.module.server_locale():
                embed = discord.Embed(title=_("⚔️ Duel expiré"), color=COLOR, description=_(
                    "<@%(other)s> n'a pas répondu à temps. La mise de <@%(user)s> (%(bet)s) a été rendue.",
                    other=g["other_id"], user=g["user_id"], bet=logic.money(g["bet"], cfg)))
        try:
            await channel.get_partial_message(int(g["message_id"])).edit(embed=embed, view=None)
        except (discord.HTTPException, AttributeError, ValueError):
            pass

    # --- utilitaires ---------------------------------------------------------------------------
    async def _guard(self, interaction: discord.Interaction) -> bool:
        with self.module.member_locale(interaction):
            if interaction.guild is None:
                await self._reply(interaction, _("Cette commande s'utilise uniquement sur le serveur."))
                return False
            if not await self.module.is_enabled():
                await self._reply(interaction, _("L'économie est désactivée pour le moment."))
                return False
        return True

    @staticmethod
    async def _reply(interaction: discord.Interaction, text: str | None = None, *, ephemeral: bool = True,
                     **kwargs: Any) -> None:
        kwargs.setdefault("allowed_mentions", discord.AllowedMentions.none())
        if interaction.response.is_done():
            await interaction.followup.send(text, ephemeral=ephemeral, **kwargs)
        else:
            await interaction.response.send_message(text, ephemeral=ephemeral, **kwargs)

    async def _cfg(self) -> dict[str, Any]:
        return await self.module.get_config()

    async def _store_message(self, interaction: discord.Interaction, game_id: int) -> None:
        try:
            msg = await interaction.original_response()
            await self.module.repo.update_game(game_id, message_id=str(msg.id), channel_id=str(msg.channel.id))
        except Exception:
            log.info("Identifiant du message de la partie %s introuvable", game_id)

    # --- portefeuille -----------------------------------------------------------------------
    @app_commands.command(name=locale_str("solde"), description=locale_str("Affiche ton solde (ou celui d'un membre)."))
    @app_commands.describe(membre=locale_str("Membre à afficher (toi par défaut)"))
    @app_commands.rename(membre=locale_str("membre"))
    @app_commands.guild_only()
    async def solde(self, interaction: discord.Interaction, membre: discord.Member | None = None) -> None:
        if not await self._guard(interaction):
            return
        member = membre or interaction.user
        cfg = await self._cfg()
        w = await self.module.repo.wallet(member.id)
        rank = await self.module.repo.rank(member.id)
        with self.module.member_locale(interaction):
            embed = discord.Embed(title=_("%(symbol)s Portefeuille de %(name)s", symbol=cfg["currency_symbol"],
                                          name=member_name(member)), color=COLOR,
                                  description=f"**{logic.money(w['balance'] if w else 0, cfg)}**")
            if rank:
                embed.add_field(name=_("Classement"), value=f"#{rank}")
            if w and int(w["daily_streak"]):
                embed.add_field(name=_("Série quotidienne"), value=_("%(n)s j", n=w["daily_streak"]))
            if w:
                embed.add_field(name=_("Gagné au total"), value=logic.money(w["earned"], cfg))
        await self._reply(interaction, embed=embed)

    @app_commands.command(name=locale_str("payer"), description=locale_str("Envoie des pièces à un membre."))
    @app_commands.describe(membre=locale_str("Destinataire"), montant=locale_str("Montant à envoyer"))
    @app_commands.rename(membre=locale_str("membre"), montant=locale_str("montant"))
    @app_commands.guild_only()
    async def payer(self, interaction: discord.Interaction, membre: discord.Member,
                    montant: app_commands.Range[int, 1, MAX]) -> None:
        if not await self._guard(interaction):
            return
        try:
            with self.module.member_locale(interaction):
                res = await self.module.pay(interaction.user, membre, montant)
        except EconomyError as e:
            return await self._reply(interaction, f"❌ {e}")
        cfg = await self._cfg()
        with self.module.server_locale():  # message public : langue du serveur
            text = _("💸 %(sender)s envoie **%(amount)s** à %(target)s.", sender=interaction.user.mention,
                     amount=logic.money(res["amount"], cfg), target=membre.mention)
            if res["tax"]:
                text = _("💸 %(sender)s envoie **%(amount)s** à %(target)s (taxe : %(tax)s).",
                         sender=interaction.user.mention, amount=logic.money(res["amount"], cfg),
                         target=membre.mention, tax=logic.money(res["tax"], cfg))
        await self._reply(interaction, text, ephemeral=False,
                          allowed_mentions=discord.AllowedMentions(users=[membre]))

    @app_commands.command(name=locale_str("classement-coins"), description=locale_str("Les 10 membres les plus riches."))
    @app_commands.guild_only()
    async def classement(self, interaction: discord.Interaction) -> None:
        if not await self._guard(interaction):
            return
        cfg = await self._cfg()
        rows = [r for r in await self.module.repo.top(10) if int(r["balance"]) > 0]
        medals = {1: "🥇", 2: "🥈", 3: "🥉"}
        lines = [f"{medals.get(i, f'`#{i}`')} <@{r['user_id']}> — **{logic.money(r['balance'], cfg)}**"
                 for i, r in enumerate(rows, start=1)]
        with self.module.server_locale():  # message public : langue du serveur
            embed = discord.Embed(title=_("%(symbol)s Les plus riches", symbol=cfg["currency_symbol"]), color=COLOR,
                                  description="\n".join(lines) or _("Personne n'a encore de pièces."))
        await self._reply(interaction, embed=embed, ephemeral=False)

    @app_commands.command(name=locale_str("daily"), description=locale_str("Récupère ta récompense quotidienne (bonus de série)."))
    @app_commands.guild_only()
    async def daily(self, interaction: discord.Interaction) -> None:
        if not await self._guard(interaction):
            return
        try:
            with self.module.member_locale(interaction):
                res = await self.module.claim_daily(interaction.user)
        except EconomyError as e:
            return await self._reply(interaction, f"❌ {e}")
        cfg = await self._cfg()
        if not res.ok:
            with self.module.member_locale(interaction):
                text = _("⏳ Déjà récupérée aujourd'hui. Prochaine récompense <t:%(ts)s:R> (série actuelle : %(n)s j).",
                         ts=int(res.next_ts), n=res.streak)
            return await self._reply(interaction, text)
        with self.module.server_locale():  # message public : langue du serveur
            amount = logic.money(res.amount, cfg)
            if res.bonus:
                text = _("🎁 +**%(amount)s** dont %(bonus)s de bonus de série. Série : **%(n)s j**.",
                         amount=amount, bonus=logic.money(res.bonus, cfg), n=res.streak)
            else:
                text = _("🎁 +**%(amount)s**. Série : **%(n)s j**.", amount=amount, n=res.streak)
            if res.reset:
                text += "\n" + _("Ta série précédente a été remise à zéro : un jour a été manqué.")
        await self._reply(interaction, text, ephemeral=False)

    @app_commands.command(name=locale_str("work"), description=locale_str("Travaille pour gagner des pièces."))
    @app_commands.guild_only()
    async def work(self, interaction: discord.Interaction) -> None:
        if not await self._guard(interaction):
            return
        try:
            with self.module.member_locale(interaction):
                amount, line = await self.module.work(interaction.user)
        except EconomyError as e:
            return await self._reply(interaction, f"⏳ {e}")
        cfg = await self._cfg()
        with self.module.server_locale():  # message public : langue du serveur
            text = _("💼 %(line)s : +**%(amount)s**.", line=line, amount=logic.money(amount, cfg))
        await self._reply(interaction, text, ephemeral=False)

    # --- boutique ---------------------------------------------------------------------------
    @app_commands.command(name=locale_str("boutique"), description=locale_str("Ouvre la boutique du serveur."))
    @app_commands.guild_only()
    async def boutique(self, interaction: discord.Interaction) -> None:
        if not await self._guard(interaction):
            return
        cfg = await self._cfg()
        items = await self.module.repo.items(only_enabled=True)
        levels_on = await self.module.levels_module() is not None
        items = [i for i in items if i["kind"] != "xp_boost" or levels_on]
        balance = await self.module.repo.balance(interaction.user.id)
        with self.module.member_locale(interaction):  # boutique éphémère : langue du membre
            view = shop_view(items, cfg)
            embed = shop_embed(items, cfg, balance, levels_on)
        kwargs = {"view": view} if view else {}
        await self._reply(interaction, embed=embed, **kwargs)

    @app_commands.command(name=locale_str("inventaire"), description=locale_str("Tes achats en cours."))
    @app_commands.guild_only()
    async def inventaire(self, interaction: discord.Interaction) -> None:
        if not await self._guard(interaction):
            return
        cfg = await self._cfg()
        rows = await self.module.repo.inventory(interaction.user.id)
        balance = logic.fmt_amount(await self.module.repo.balance(interaction.user.id))
        with self.module.member_locale(interaction):  # réponse éphémère : langue du membre
            lines = []
            for p in rows[:25]:
                kind = logic.ITEM_KINDS.get(p["kind"], p["kind"])
                exp = _(" · expire <t:%(ts)s:R>", ts=int(p["expires_at"])) if p["expires_at"] else ""
                lines.append(f"• **{p['item_name']}** ({kind}){exp}")
            embed = discord.Embed(title=_("🎒 Inventaire"), color=COLOR,
                                  description="\n".join(lines) or _("Rien pour l'instant : jette un œil à /boutique."))
            embed.set_footer(text=_("Solde : %(balance)s %(currency)s", balance=balance, currency=cfg["currency_name"]))
        await self._reply(interaction, embed=embed)

    # --- mini-jeux -----------------------------------------------------------------------------
    @app_commands.command(name=locale_str("pile-ou-face"), description=locale_str("Mise sur pile ou face."))
    @app_commands.describe(mise=locale_str("Montant misé"), choix=locale_str("Pile ou face"))
    @app_commands.rename(mise=locale_str("mise"), choix=locale_str("choix"))
    @app_commands.choices(choix=COIN_CHOICES)
    @app_commands.guild_only()
    async def pile_ou_face(self, interaction: discord.Interaction, mise: app_commands.Range[int, 1, MAX],
                           choix: app_commands.Choice[str]) -> None:
        if not await self._guard(interaction):
            return
        value = choix.value if isinstance(choix, app_commands.Choice) else str(choix)
        try:
            with self.module.member_locale(interaction):
                res = await self.module.play_coinflip(interaction.user, mise, value, interaction.channel)
        except EconomyError as e:
            return await self._reply(interaction, f"❌ {e}")
        cfg = await self._cfg()
        with self.module.server_locale():  # message public : langue du serveur
            side = logic.COIN_SIDES[res["result"]]
            text = (_("🪙 **%(side)s** ! Tu gagnes **%(amount)s**.", side=side, amount=logic.money(res["delta"], cfg))
                    if res["won"] else _("🪙 **%(side)s**… Tu perds %(amount)s.", side=side,
                                         amount=logic.money(mise, cfg)))
            embed = discord.Embed(title=_("Pile ou face"), description=text, color=WIN if res["won"] else LOSE)
            embed.set_footer(text=_("Solde : %(balance)s %(currency)s", balance=logic.fmt_amount(res["balance"]),
                                    currency=cfg["currency_name"]))
        await self._reply(interaction, embed=embed, ephemeral=False)

    @app_commands.command(name=locale_str("des"), description=locale_str("Lance deux dés contre le bot : le plus haut total gagne."))
    @app_commands.describe(mise=locale_str("Montant misé"))
    @app_commands.rename(mise=locale_str("mise"))
    @app_commands.guild_only()
    async def des(self, interaction: discord.Interaction, mise: app_commands.Range[int, 1, MAX]) -> None:
        if not await self._guard(interaction):
            return
        try:
            with self.module.member_locale(interaction):
                res = await self.module.play_dice(interaction.user, mise, interaction.channel)
        except EconomyError as e:
            return await self._reply(interaction, f"❌ {e}")
        cfg = await self._cfg()
        faces = lambda d: " ".join(DICE_FACES[x - 1] for x in d)  # noqa: E731
        with self.module.server_locale():  # message public : langue du serveur
            verdict = {"win": lambda: _("Tu gagnes **%(amount)s**.", amount=logic.money(res["delta"], cfg)),
                       "lose": lambda: _("Le bot gagne, tu perds %(amount)s.", amount=logic.money(mise, cfg)),
                       "tie": lambda: _("Égalité : ta mise t'est rendue.")}[res["outcome"]]()
            embed = discord.Embed(
                title=_("🎲 Dés"), color={"win": WIN, "lose": LOSE, "tie": COLOR}[res["outcome"]],
                description=_("Toi : %(you)s (**%(you_total)s**)\nBot : %(bot)s (**%(bot_total)s**)",
                              you=faces(res["player"]), you_total=sum(res["player"]), bot=faces(res["bot"]),
                              bot_total=sum(res["bot"])) + f"\n\n{verdict}")
            embed.set_footer(text=_("Solde : %(balance)s %(currency)s", balance=logic.fmt_amount(res["balance"]),
                                    currency=cfg["currency_name"]))
        await self._reply(interaction, embed=embed, ephemeral=False)

    @app_commands.command(name=locale_str("machine-a-sous"), description=locale_str("Tente ta chance à la machine à sous."))
    @app_commands.describe(mise=locale_str("Montant misé"))
    @app_commands.rename(mise=locale_str("mise"))
    @app_commands.guild_only()
    async def machine_a_sous(self, interaction: discord.Interaction, mise: app_commands.Range[int, 1, MAX]) -> None:
        if not await self._guard(interaction):
            return
        try:
            with self.module.member_locale(interaction):
                res = await self.module.play_slots(interaction.user, mise, interaction.channel)
        except EconomyError as e:
            return await self._reply(interaction, f"❌ {e}")
        cfg = await self._cfg()
        reels = res["reels"]
        # Animation sobre : 3 états au total (envoi, une édition, résultat), toujours sur le même message.
        frames = ["[ 🔄 | 🔄 | 🔄 ]", f"[ {reels[0]} | {reels[1]} | 🔄 ]"]
        with self.module.server_locale():  # message public : langue du serveur
            title = _("🎰 Machine à sous")
        embed = discord.Embed(title=title, description=frames[0], color=NEUTRAL)
        await self._reply(interaction, embed=embed, ephemeral=False)
        try:
            for frame in frames[1:]:
                await asyncio.sleep(0.8)
                embed.description = frame
                await interaction.edit_original_response(embed=embed)
        except discord.HTTPException:
            pass
        won = res["payout"] > 0
        with self.module.server_locale():
            verdict = (_("Gagné : **%(amount)s** (net %(net)s).", amount=logic.money(res["payout"], cfg),
                         net=f"{'+' if res['delta'] >= 0 else ''}{logic.money(res['delta'], cfg)}") if won
                       else _("Perdu : %(amount)s.", amount=logic.money(mise, cfg)))
            embed.description = f"[ {' | '.join(reels)} ]\n\n{verdict}"
            embed.color = WIN if won else LOSE
            embed.set_footer(text=_("Solde : %(balance)s %(currency)s", balance=logic.fmt_amount(res["balance"]),
                                    currency=cfg["currency_name"]))
        try:
            await asyncio.sleep(0.8)
            await interaction.edit_original_response(embed=embed)
        except discord.HTTPException:
            pass

    @app_commands.command(name=locale_str("blackjack"), description=locale_str("Une main de blackjack contre le croupier."))
    @app_commands.describe(mise=locale_str("Montant misé"))
    @app_commands.rename(mise=locale_str("mise"))
    @app_commands.guild_only()
    async def blackjack(self, interaction: discord.Interaction, mise: app_commands.Range[int, 1, MAX]) -> None:
        if not await self._guard(interaction):
            return
        try:
            with self.module.member_locale(interaction):
                gid, game = await self.module.start_blackjack(interaction.user, mise, interaction.channel)
        except EconomyError as e:
            return await self._reply(interaction, f"❌ {e}")
        cfg = await self._cfg()
        row = await self.module.repo.game(gid)
        with self.module.server_locale():  # message public : langue du serveur
            embed = blackjack_embed(game, interaction.user, cfg, expires_ts=row["expires_ts"] if row else None)
            view = blackjack_view(gid) if game.status == "playing" else None
        if game.status == "playing":
            await self._reply(interaction, embed=embed, view=view, ephemeral=False)
            await self._store_message(interaction, gid)
        else:
            await self._reply(interaction, embed=embed, ephemeral=False)

    @app_commands.command(name=locale_str("duel"), description=locale_str("Défie un membre : le gagnant empoche les deux mises."))
    @app_commands.describe(membre=locale_str("Membre défié"), mise=locale_str("Mise de chacun"))
    @app_commands.rename(membre=locale_str("membre"), mise=locale_str("mise"))
    @app_commands.guild_only()
    async def duel(self, interaction: discord.Interaction, membre: discord.Member,
                   mise: app_commands.Range[int, 1, MAX]) -> None:
        if not await self._guard(interaction):
            return
        try:
            with self.module.member_locale(interaction):
                gid = await self.module.create_duel(interaction.user, membre, mise, interaction.channel)
        except EconomyError as e:
            return await self._reply(interaction, f"❌ {e}")
        cfg = await self._cfg()
        with self.module.server_locale():  # message public : langue du serveur
            embed = discord.Embed(title=_("⚔️ Duel"), color=NEUTRAL, description=_(
                "%(challenger)s défie %(target)s pour **%(amount)s** chacun. Réponse attendue <t:%(ts)s:R>.",
                challenger=interaction.user.mention, target=membre.mention, amount=logic.money(mise, cfg),
                ts=int(time.time()) + 60))
            view = duel_view(gid)
        await self._reply(interaction, membre.mention, embed=embed, view=view, ephemeral=False,
                          allowed_mentions=discord.AllowedMentions(users=[membre]))
        await self._store_message(interaction, gid)

    @app_commands.command(name=locale_str("defi-du-jour"),
                          description=locale_str("La question gaming du jour : une seule réponse par membre."))
    @app_commands.guild_only()
    async def defi_du_jour(self, interaction: discord.Interaction) -> None:
        if not await self._guard(interaction):
            return
        cfg = await self._cfg()
        if not cfg["quiz"].get("enabled"):
            with self.module.member_locale(interaction):
                return await self._reply(interaction, _("Le défi du jour est désactivé."))
        today = await self.module.quiz_today()
        if today is None:
            with self.module.member_locale(interaction):
                return await self._reply(interaction, _("Aucune question disponible."))
        day, _index, q = today
        with self.module.server_locale():  # message public : langue du serveur
            embed = quiz_embed(q, cfg)
            view = quiz_view(day, q)
        await self._reply(interaction, embed=embed, view=view, ephemeral=False)

    # --- administration ------------------------------------------------------------------------
    @app_commands.command(name=locale_str("coins"), description=locale_str("Donne, retire ou définit le solde d'un membre."))
    @app_commands.describe(action=locale_str("Opération"), membre=locale_str("Membre concerné"),
                           montant=locale_str("Montant"))
    @app_commands.rename(action=locale_str("action"), membre=locale_str("membre"), montant=locale_str("montant"))
    @app_commands.choices(action=ADMIN_ACTIONS)
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def coins(self, interaction: discord.Interaction, action: app_commands.Choice[str], membre: discord.Member,
                    montant: app_commands.Range[int, 0, MAX]) -> None:
        if not await self._guard(interaction):
            return
        if membre.bot:
            with self.module.member_locale(interaction):
                return await self._reply(interaction, _("Les bots n'ont pas de portefeuille."))
        value = action.value if isinstance(action, app_commands.Choice) else str(action)
        try:
            with self.module.member_locale(interaction):
                old, new = await self.module.admin_adjust(value, membre, montant, interaction.user)
        except EconomyError as e:
            return await self._reply(interaction, f"❌ {e}")
        cfg = await self._cfg()
        with self.module.member_locale(interaction):
            text = _("✅ Solde de %(member)s : %(old)s → **%(new)s**.", member=membre.mention,
                     old=logic.money(old, cfg), new=logic.money(new, cfg))
        await self._reply(interaction, text)
