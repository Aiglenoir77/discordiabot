"""Composants persistants (DynamicItem) et embeds du module Économie.

L'identifiant de chaque composant encode tout ce qu'il faut pour relire l'état en base : les boutons
fonctionnent encore après un redémarrage du bot.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

import discord

from discordiabot.i18n import _

from . import logic

if TYPE_CHECKING:
    from .module import EconomyModule

log = logging.getLogger("discordiabot.economy")

SHOP_TEMPLATE = r"rbot:eco:shop"
BJ_TEMPLATE = r"rbot:eco:bj:(?P<id>\d+):(?P<act>hit|stand)"
DUEL_TEMPLATE = r"rbot:eco:duel:(?P<id>\d+):(?P<act>accept|refuse)"
QUIZ_TEMPLATE = r"rbot:eco:quiz:(?P<day>\d{8}):(?P<choice>[0-3])"
COLOR = 0xF1C40F
WIN, LOSE, NEUTRAL = 0x57F287, 0xED4245, 0x5865F2
LETTERS = ["🇦", "🇧", "🇨", "🇩"]


def _module(interaction: discord.Interaction) -> "EconomyModule | None":
    core = getattr(interaction.client, "core", None)
    return core.modules.get("economy") if core is not None else None


async def reply(interaction: discord.Interaction, text: str | None = None, *, ephemeral: bool = True, **kw: Any) -> None:
    try:
        if interaction.response.is_done():
            await interaction.followup.send(text, ephemeral=ephemeral, **kw)
        else:
            await interaction.response.send_message(text, ephemeral=ephemeral, **kw)
    except discord.HTTPException:
        log.info("Réponse d'interaction impossible")


# --- boutique ---------------------------------------------------------------------------------
def shop_embed(items: list[dict[str, Any]], cfg: dict[str, Any], balance: int, levels_on: bool) -> discord.Embed:
    embed = discord.Embed(title=_("🛒 Boutique"), color=COLOR,
                          description=_("Ton solde : **%(balance)s**. Choisis un article dans le menu.",
                                        balance=logic.money(balance, cfg)))
    for it in items[:25]:
        bits = [f"**{logic.money(it['price'], cfg)}** · {logic.ITEM_KINDS.get(it['kind'], it['kind'])}"]
        if it["kind"] in ("role", "temp_role", "color") and it.get("role_id"):
            bits.append(f"<@&{it['role_id']}>")
        if it["kind"] == "temp_role":
            bits.append(_("%(n)s j", n=it["duration_days"]))
        if it["kind"] == "xp_boost":
            boost = _("XP ×%(mult)s pendant %(h)s h", mult=logic.fmt_decimal(it["xp_multiplier"]),
                      h=it["duration_hours"])
            bits.append(boost if levels_on else boost + _(" (indisponible)"))
        if it.get("stock") is not None:
            bits.append(_("stock : %(n)s", n=it["stock"]))
        if it.get("required_role"):
            bits.append(_("réservé à <@&%(role)s>", role=it["required_role"]))
        desc = (it.get("description") or "").strip()
        value = " · ".join(bits) + (f"\n{desc[:200]}" if desc else "")
        embed.add_field(name=f"{it.get('emoji') or '•'} {it['name']}"[:256], value=value[:1024], inline=False)
    if not items:
        embed.description = _("La boutique est vide pour l'instant.")
    return embed


class ShopSelect(discord.ui.DynamicItem[discord.ui.Select], template=SHOP_TEMPLATE):
    def __init__(self, options: list[discord.SelectOption] | None = None):
        super().__init__(discord.ui.Select(
            custom_id="rbot:eco:shop", placeholder=_("Acheter un article…"), min_values=1, max_values=1,
            options=options or [discord.SelectOption(label="-", value="0")]))

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Select, match):
        return cls()

    async def callback(self, interaction: discord.Interaction) -> None:
        module = _module(interaction)
        if module is None:
            return
        from .module import EconomyError

        values = list(getattr(self.item, "values", None) or (interaction.data or {}).get("values", []))
        with module.member_locale(interaction):  # réponses éphémères : langue du membre
            if not values or not str(values[0]).isdigit():
                return await reply(interaction, _("Choisis un article."))
            try:
                res = await module.buy_item(interaction.user, int(values[0]))
            except EconomyError as e:
                return await reply(interaction, f"❌ {e}")
            except Exception:
                log.exception("Achat")
                return await reply(interaction, _("Une erreur est survenue, aucun débit n'a eu lieu."))
            cfg = await module.get_config()
            name, balance = res["item"]["name"], logic.money(res["balance"], cfg)
            if res["expires"]:
                text = _("✅ Tu as acheté **%(item)s**. Il expire <t:%(ts)s:R>. Nouveau solde : **%(balance)s**.",
                         item=name, ts=int(res["expires"]), balance=balance)
            else:
                text = _("✅ Tu as acheté **%(item)s**. Nouveau solde : **%(balance)s**.", item=name, balance=balance)
            await reply(interaction, text)


def shop_view(items: list[dict[str, Any]], cfg: dict[str, Any]) -> discord.ui.View | None:
    if not items:
        return None
    opts = [discord.SelectOption(label=it["name"][:100], value=str(it["id"]),
                                 description=f"{logic.fmt_amount(it['price'])} {cfg.get('currency_name', '')}"[:100],
                                 emoji=(it.get("emoji") or None))
            for it in items[:25]]
    view = discord.ui.View(timeout=None)
    view.add_item(ShopSelect(opts))
    return view


# --- blackjack --------------------------------------------------------------------------------
def _hand(cards: list[str], hide_second: bool = False) -> str:
    if hide_second and len(cards) >= 2:
        return f"`{cards[0]}` `??`"
    return " ".join(f"`{c}`" for c in cards)


def blackjack_embed(game: logic.Blackjack, member: Any, cfg: dict[str, Any], *, status: str | None = None,
                    expires_ts: float | None = None) -> discord.Embed:
    status = status or game.status
    playing = status == "playing"
    color = NEUTRAL if playing else WIN if status in ("win", "blackjack") else LOSE if status in ("lose", "bust") else COLOR
    pv = logic.hand_value(game.player)[0]
    embed = discord.Embed(title=_("🃏 Blackjack"), color=color)
    embed.add_field(name=_("Ta main (%(v)s)", v=pv), value=_hand(game.player), inline=True)
    dv = logic.hand_value(game.dealer[:1])[0] if playing else logic.hand_value(game.dealer)[0]
    embed.add_field(name=_("Croupier (%(v)s)", v=f"{dv}{'+' if playing else ''}"), value=_hand(game.dealer, hide_second=playing),
                    inline=True)
    if playing:
        embed.description = _("Mise : **%(bet)s**", bet=logic.money(game.bet, cfg))
        if expires_ts:
            embed.description += _(" · expire <t:%(ts)s:R>", ts=int(expires_ts))
    else:
        net = game.payout - game.bet if status != "expired" else 0
        sign = "+" if net > 0 else ""
        embed.description = _("**%(status)s** · mise %(bet)s · résultat %(result)s",
                              status=logic.BJ_STATUS.get(status, status), bet=logic.money(game.bet, cfg),
                              result=f"{sign}{logic.money(net, cfg)}")
    embed.set_footer(text=_("Joueur : %(name)s", name=getattr(member, "display_name", member)))
    return embed


class BlackjackButton(discord.ui.DynamicItem[discord.ui.Button], template=BJ_TEMPLATE):
    def __init__(self, game_id: int, action: str):
        label, style = ((_("Tirer"), discord.ButtonStyle.primary) if action == "hit"
                        else (_("Rester"), discord.ButtonStyle.secondary))
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"rbot:eco:bj:{game_id}:{action}"))
        self.game_id, self.action = game_id, action

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match):
        return cls(int(match["id"]), match["act"])

    async def callback(self, interaction: discord.Interaction) -> None:
        module = _module(interaction)
        if module is None:
            return
        from .module import EconomyError

        try:
            with module.member_locale(interaction):  # les erreurs sont éphémères : langue du membre
                row, game = await module.blackjack_action(self.game_id, interaction.user, self.action)
        except EconomyError as e:
            return await reply(interaction, f"❌ {e}")
        cfg = await module.get_config()
        try:
            with module.server_locale():  # le message de la partie est public : langue du serveur
                view = blackjack_view(self.game_id) if game.status == "playing" else None
                embed = blackjack_embed(game, interaction.user, cfg, expires_ts=row["expires_ts"])
            await interaction.response.edit_message(embed=embed, view=view)
        except discord.HTTPException:
            log.info("Mise à jour du blackjack impossible")


def blackjack_view(game_id: int) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(BlackjackButton(game_id, "hit"))
    view.add_item(BlackjackButton(game_id, "stand"))
    return view


# --- duel -------------------------------------------------------------------------------------
class DuelButton(discord.ui.DynamicItem[discord.ui.Button], template=DUEL_TEMPLATE):
    def __init__(self, game_id: int, action: str):
        label, style = ((_("Accepter"), discord.ButtonStyle.success) if action == "accept"
                        else (_("Refuser"), discord.ButtonStyle.danger))
        super().__init__(discord.ui.Button(label=label, style=style, custom_id=f"rbot:eco:duel:{game_id}:{action}"))
        self.game_id, self.action = game_id, action

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match):
        return cls(int(match["id"]), match["act"])

    async def callback(self, interaction: discord.Interaction) -> None:
        module = _module(interaction)
        if module is None:
            return
        from .module import EconomyError

        try:
            with module.member_locale(interaction):  # les erreurs sont éphémères : langue du membre
                res = await module.answer_duel(self.game_id, interaction.user, self.action == "accept")
        except EconomyError as e:
            return await reply(interaction, f"❌ {e}")
        cfg = await module.get_config()
        with module.server_locale():  # le message du duel est public : langue du serveur
            if res["status"] == "refused":
                embed = discord.Embed(title=_("⚔️ Duel annulé"), color=COLOR,
                                      description=_("<@%(by)s> a refusé ou annulé le duel. La mise a été rendue.",
                                                    by=res["by"]))
            else:
                embed = discord.Embed(title=_("⚔️ Duel terminé"), color=WIN, description=_(
                    "🪙 La pièce tourne… <@%(winner)s> l'emporte contre <@%(loser)s> et empoche **%(amount)s**.",
                    winner=res["winner"], loser=res["loser"], amount=logic.money(res["payout"], cfg)))
        try:
            await interaction.response.edit_message(embed=embed, view=None, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            log.info("Mise à jour du duel impossible")


def duel_view(game_id: int) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(DuelButton(game_id, "accept"))
    view.add_item(DuelButton(game_id, "refuse"))
    return view


# --- défi du jour ------------------------------------------------------------------------------
class QuizButton(discord.ui.DynamicItem[discord.ui.Button], template=QUIZ_TEMPLATE):
    def __init__(self, day: str, choice: int, label: str | None = None):
        super().__init__(discord.ui.Button(label=(label or LETTERS[choice])[:80], style=discord.ButtonStyle.secondary,
                                           custom_id=f"rbot:eco:quiz:{day}:{choice}"))
        self.day, self.choice = day, choice

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match):
        return cls(match["day"], int(match["choice"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        module = _module(interaction)
        if module is None:
            return
        from .module import EconomyError

        with module.member_locale(interaction):  # réponses éphémères : langue du membre
            try:
                res = await module.answer_quiz(interaction.user, self.day, self.choice)
            except EconomyError as e:
                return await reply(interaction, f"❌ {e}")
            cfg = await module.get_config()
            if not res["correct"]:
                return await reply(interaction, _("Raté : la bonne réponse était **%(answer)s**. Rendez-vous demain.",
                                                  answer=res["answer"]))
            if res["reward"]:
                return await reply(interaction, _("🎉 Bonne réponse ! Tu gagnes **%(amount)s**.",
                                                  amount=logic.money(res["reward"], cfg)))
            await reply(interaction, _("✅ Bonne réponse, mais quelqu'un a été plus rapide que toi aujourd'hui."))


def quiz_embed(question: dict[str, Any], cfg: dict[str, Any]) -> discord.Embed:
    lines = [f"{LETTERS[i]} {c}" for i, c in enumerate(question["choices"])]
    embed = discord.Embed(title=_("🧠 Défi du jour"), color=NEUTRAL,
                          description=f"**{question['q']}**\n\n" + "\n".join(lines))
    reward, currency = logic.fmt_amount(cfg["quiz"].get("reward", 0)), cfg.get("currency_name", "")
    if cfg["quiz"].get("mode") == "first":
        footer = _("Une seule réponse par membre · %(reward)s %(currency)s au premier qui trouve",
                   reward=reward, currency=currency)
    else:
        footer = _("Une seule réponse par membre · %(reward)s %(currency)s à chaque bonne réponse",
                   reward=reward, currency=currency)
    embed.set_footer(text=footer)
    return embed


def quiz_view(day: str, question: dict[str, Any]) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    for i in range(len(question["choices"][:4])):
        view.add_item(QuizButton(day, i))
    return view


DYNAMIC_ITEMS = (ShopSelect, BlackjackButton, DuelButton, QuizButton)
