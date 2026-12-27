"""Vues Discord de l'équilibreur (« Mélanger autrement », « Déplacer… ») et bouton persistant de la ligue interne."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

import discord

from . import embeds, logic
from discordiabot.i18n import _, lazy_gettext, localize_number

if TYPE_CHECKING:
    from .module import LolModule

log = logging.getLogger("discordiabot.lol")


class TeamsView(discord.ui.View):
    def __init__(self, module: "LolModule", solutions: list[dict[str, Any]], author_id: int, *, can_move: bool,
                 match_id: int | None = None):
        super().__init__(timeout=1800)
        self.module = module
        self.match_id = match_id
        if match_id is not None:
            self.add_item(LeagueResultButton(match_id))
        self.solutions = solutions
        self.index = 0
        self.author_id = author_id
        if len(solutions) < 2:
            self.remove_item(self.shuffle)
        if not can_move:
            self.remove_item(self.move)

    @discord.ui.button(label=str(lazy_gettext("Mélanger autrement")), style=discord.ButtonStyle.secondary, emoji="🔀")
    async def shuffle(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.index = (self.index + 1) % len(self.solutions)
        if self.match_id is not None:
            m = await self.module.custom_match(self.match_id)
            if m and m["status"] == "pending":
                sol = self.solutions[self.index]
                await self.module.set_custom_teams(self.match_id, *team_pairs(sol))
        await interaction.response.edit_message(
            embed=embeds.teams(self.solutions[self.index], self.index, len(self.solutions)), view=self)

    @discord.ui.button(label=str(lazy_gettext("Déplacer dans les salons vocaux")), style=discord.ButtonStyle.primary, emoji="🔊")
    async def move(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        perms = getattr(interaction.user, "guild_permissions", None)
        if not (perms and perms.move_members):
            await interaction.response.send_message(_("Il faut la permission « Déplacer des membres »."), ephemeral=True)
            return
        cfg = await self.module.get_config()
        guild = interaction.guild
        blue = guild.get_channel(int(cfg.get("team_voice_blue") or 0)) if guild else None
        red = guild.get_channel(int(cfg.get("team_voice_red") or 0)) if guild else None
        if not isinstance(blue, discord.VoiceChannel) or not isinstance(red, discord.VoiceChannel):
            await interaction.response.send_message(_("Salons vocaux des équipes introuvables (voir la page du module)."),
                                                    ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        sol = self.solutions[self.index]
        moved, skipped = 0, 0
        for team, channel in (("blue", blue), ("red", red)):
            for p in sol[team]:
                member = guild.get_member(int(p["id"])) if str(p["id"]).isdigit() else None
                if member is None or member.voice is None or member.voice.channel is None:
                    skipped += 1
                    continue
                try:
                    await member.move_to(channel, reason=_("Équilibreur League of Legends"))
                    moved += 1
                except discord.HTTPException:
                    skipped += 1
        msg = _("✅ %(moved)s joueur%(v)s déplacé%(v)s.", moved=moved, v='s' if moved > 1 else '')
        if skipped:
            msg += _(" %(skipped)s non déplacé%(v)s (hors vocal ou permission manquante).", skipped=skipped, v='s' if skipped > 1 else '')
        await interaction.followup.send(msg, ephemeral=True)


RESULT_TEMPLATE = r"rbot:lolcm:(?P<id>\d+)"


def team_pairs(sol: dict[str, Any]) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Solution de l'équilibreur → (bleus, rouges) en (id, nom), joueurs Discord uniquement."""
    return tuple([(str(p["id"]), p.get("name") or str(p["id"])) for p in sol[t] if str(p["id"]).isdigit()]
                 for t in ("blue", "red"))  # type: ignore[return-value]


MAX_COMPONENTS = 25


def link_view(links: list[tuple[str, str | None]], base: discord.ui.View | None = None) -> discord.ui.View | None:
    """Boutons-liens (sans custom_id) ajoutés à une vue existante (paris…) ou dans une vue neuve.

    Les liens vides sont ignorés ; discord.py range 5 boutons par rangée, 25 au plus par message. Renvoie `base`
    (inchangée) ou None s'il n'y a rien à afficher."""
    view = base
    for label, url in links:
        if not url:
            continue
        if view is None:
            view = discord.ui.View(timeout=None)
        if len(view.children) >= MAX_COMPONENTS:
            break
        view.add_item(discord.ui.Button(style=discord.ButtonStyle.link, label=label[:80], url=url))
    return view


def _lol(interaction: discord.Interaction):
    core = getattr(interaction.client, "core", None)
    return core.modules.get("lol") if core is not None else None


class LeagueResultButton(discord.ui.DynamicItem[discord.ui.Button], template=RESULT_TEMPLATE):
    """« Enregistrer le résultat » : persistant (l'identifiant encode la partie de ligue)."""

    def __init__(self, match_id: int):
        super().__init__(discord.ui.Button(label=_("Enregistrer le résultat"), emoji="🏆",
                                           style=discord.ButtonStyle.success, custom_id=f"rbot:lolcm:{match_id}"))
        self.match_id = int(match_id)

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        module = _lol(interaction)
        if module is None:
            return
        m = await module.custom_match(self.match_id)
        if not m or m["status"] != "pending":
            await interaction.response.send_message(_("Le résultat de cette partie est déjà enregistré."), ephemeral=True)
            return
        if not module.can_manage(interaction.user, m["created_by"]):
            await interaction.response.send_message(_("Seuls l'organisateur et les modérateurs enregistrent le résultat."),
                                                    ephemeral=True)
            return
        await interaction.response.send_message(_("Résultat de la partie de ligue n° %(match_id)s :", match_id=self.match_id),
                                                view=DecideView(module, self.match_id), ephemeral=True)


class DecideView(discord.ui.View):
    """Choix éphémère : 🟦 a gagné / 🟥 a gagné / Annuler."""

    def __init__(self, module: "LolModule", match_id: int):
        super().__init__(timeout=300)
        self.module = module
        self.match_id = match_id

    async def _decide(self, interaction: discord.Interaction, winner: str) -> None:
        from .module import error_text
        try:
            m = await self.module.record_result(self.match_id, winner, by=str(interaction.user.id), source="bouton")
        except Exception as exc:  # noqa: BLE001
            await interaction.response.edit_message(content=f"❌ {error_text(exc)}", view=None)
            return
        await interaction.response.edit_message(
            content=_("✅ Partie annulée.") if winner == "cancel" else _("✅ Résultat enregistré."), view=None)
        if winner != "cancel" and interaction.channel is not None:
            try:
                await interaction.channel.send(embed=embeds.league_result(m),
                                               allowed_mentions=discord.AllowedMentions.none())
            except discord.HTTPException:
                pass

    @discord.ui.button(label=str(lazy_gettext("🟦 a gagné")), style=discord.ButtonStyle.primary)
    async def blue(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._decide(interaction, "blue")

    @discord.ui.button(label=str(lazy_gettext("🟥 a gagné")), style=discord.ButtonStyle.danger)
    async def red(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._decide(interaction, "red")

    @discord.ui.button(label=str(lazy_gettext("Annuler la partie")), style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._decide(interaction, "cancel")


# --- paris sur les parties en cours -------------------------------------------------------------------
BET_TEMPLATE = r"rbot:lolbet:(?P<side>[wl]):(?P<gid>[a-z0-9]+_\d+)"


def bet_view(key: str) -> discord.ui.View:
    """Boutons persistants « Parier Victoire » / « Parier Défaite » sous l'annonce live."""
    view = discord.ui.View(timeout=None)
    gid = key.removeprefix("live:")
    view.add_item(BetButton("w", gid))
    view.add_item(BetButton("l", gid))
    return view


class BetButton(discord.ui.DynamicItem[discord.ui.Button], template=BET_TEMPLATE):
    def __init__(self, side: str, gid: str):
        label = _("Parier Victoire") if side == "w" else _("Parier Défaite")
        super().__init__(discord.ui.Button(label=label, emoji="🪙",
                                           style=discord.ButtonStyle.success if side == "w"
                                           else discord.ButtonStyle.danger,
                                           custom_id=f"rbot:lolbet:{side}:{gid}"))
        self.side, self.gid = side, gid

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match):
        return cls(match["side"], match["gid"])

    async def callback(self, interaction: discord.Interaction) -> None:
        module = _lol(interaction)
        if module is None:
            return
        await interaction.response.send_modal(BetModal(module, f"live:{self.gid}", self.side))


class BetModal(discord.ui.Modal):
    def __init__(self, module: "LolModule", key: str, side: str):
        super().__init__(title=_("Parier sur une victoire") if side == "w" else _("Parier sur une défaite"))
        self.module, self.key, self.side = module, key, side
        self.amount = discord.ui.TextInput(label=_("Mise (Pièces)"), placeholder="ex. 100", max_length=7)
        self.add_item(self.amount)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        from .module import error_text
        try:
            amount = int(str(self.amount.value).strip().replace(" ", ""))
        except ValueError:
            await interaction.response.send_message(_("❌ Montant invalide."), ephemeral=True)
            return
        try:
            bet = await self.module.place_bet(interaction.user.id, self.key, self.side, amount)
        except Exception as exc:  # noqa: BLE001
            await interaction.response.send_message(f"❌ {error_text(exc)}", ephemeral=True)
            return
        odds = localize_number(bet["odds"])
        await interaction.response.send_message(
            _("✅ Pari enregistré : %(v)s sur %(v_2)s (cote %(odds)s).", v=await self.module._money(bet['amount']), v_2=_('la victoire') if self.side == 'w' else _('la défaite'), odds=odds), ephemeral=True)


# --- recherche de duo -------------------------------------------------------------------------------
class DuoAcceptButton(discord.ui.DynamicItem[discord.ui.Button], template=r"rbot:lolduo:acc:(?P<id>\d+)"):
    def __init__(self, rid: int):
        super().__init__(discord.ui.Button(label=_("Je suis partant"), emoji="🤝", style=discord.ButtonStyle.success,
                                           custom_id=f"rbot:lolduo:acc:{rid}"))
        self.rid = int(rid)

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        from .module import error_text
        module = _lol(interaction)
        if module is None:
            return
        try:
            req = await module.accept_duo(self.rid, interaction.user.id)
        except Exception as exc:  # noqa: BLE001
            await interaction.response.send_message(f"❌ {error_text(exc)}", ephemeral=True)
            return
        await interaction.response.edit_message(view=None)
        view = discord.ui.View(timeout=None)
        view.add_item(DuoVoiceButton(self.rid))
        await interaction.followup.send(_("🤝 <@%(user_id)s> et <@%(partner_id)s> partent en duo, bon jeu !", user_id=req['user_id'], partner_id=req['partner_id']),
                                        view=view, allowed_mentions=discord.AllowedMentions(users=True))


class DuoVoiceButton(discord.ui.DynamicItem[discord.ui.Button], template=r"rbot:lolduo:vc:(?P<id>\d+)"):
    def __init__(self, rid: int):
        super().__init__(discord.ui.Button(label=_("Créer un vocal duo"), emoji="🔊", style=discord.ButtonStyle.primary,
                                           custom_id=f"rbot:lolduo:vc:{rid}"))
        self.rid = int(rid)

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        from .module import error_text
        module = _lol(interaction)
        if module is None:
            return
        try:
            ch = await module.create_duo_voice(self.rid, interaction.user.id, interaction.guild)
        except Exception as exc:  # noqa: BLE001
            await interaction.response.send_message(f"❌ {error_text(exc)}", ephemeral=True)
            return
        await interaction.response.send_message(_("✅ Vocal créé : %(mention)s (supprimé quand il est vide).", mention=ch.mention),
                                                ephemeral=True)


# --- Clash : « Je cherche une équipe » ---------------------------------------------------------------
CLASH_TEMPLATE = r"rbot:lolclash:lft:(?P<id>\d+)"


def clash_view(weekend_id: Any, links: list[tuple[str, str | None]] | None = None) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(ClashLftButton(int(weekend_id)))
    return link_view(links or [], view) or view


class ClashLftButton(discord.ui.DynamicItem[discord.ui.Button], template=CLASH_TEMPLATE):
    """« Je cherche une équipe » : persistant (l'identifiant encode le week-end Clash)."""

    def __init__(self, weekend_id: int):
        super().__init__(discord.ui.Button(label=_("Je cherche une équipe"), emoji="🏆", style=discord.ButtonStyle.primary,
                                           custom_id=f"rbot:lolclash:lft:{weekend_id}"))
        self.weekend_id = int(weekend_id)

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        module = _lol(interaction)
        if module is None:
            return
        if not await module.repo.get(interaction.user.id):
            await interaction.response.send_message(_("Lie d'abord ton compte Riot depuis `/lol profil`."), ephemeral=True)
            return
        await interaction.response.send_message(_("Quel poste cherches-tu pour le Clash ?"),
                                                view=ClashRoleView(module, self.weekend_id), ephemeral=True)


class ClashRoleView(discord.ui.View):
    """Choix éphémère du poste, puis publication de la demande dans le salon de discussion."""

    def __init__(self, module: "LolModule", weekend_id: int):
        super().__init__(timeout=300)
        from . import logic
        self.module, self.weekend_id = module, weekend_id
        select = discord.ui.Select(placeholder=_("Ton poste"), options=[
            discord.SelectOption(label=logic.position_name(r), value=r) for r in logic.ROLES])
        select.callback = self._picked  # type: ignore[assignment]
        self.select = select
        self.add_item(select)

    async def _picked(self, interaction: discord.Interaction) -> None:
        from .module import error_text
        try:
            url = await self.module.clash_lft(interaction.user.id, self.weekend_id, self.select.values[0])
        except Exception as exc:  # noqa: BLE001
            await interaction.response.edit_message(content=f"❌ {error_text(exc)}", view=None)
            return
        await interaction.response.edit_message(content=_("✅ Demande publiée") + (f" : {url}" if url else "."), view=None)


# --- panneaux interactifs /lol profil --------------------------------------------------------
class _LinkAccountModal(discord.ui.Modal):
    """Formulaire pour lier un compte Riot (Nom#TAG)."""

    def __init__(self, cog: Any):
        super().__init__(title=_("🔗 Lier un compte Riot"))
        self.cog = cog
        self.riot_input = discord.ui.TextInput(label=_("Riot ID (Nom#TAG)"), placeholder="Caps#EUW", max_length=40)
        self.label_input = discord.ui.TextInput(label=_("Étiquette (facultatif)"), placeholder="smurf",
                                                required=False, max_length=24)
        self.add_item(self.riot_input)
        self.add_item(self.label_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        etq = str(self.label_input.value or "").strip() or None
        await self.cog.lier(interaction, str(self.riot_input.value).strip(), etq)


class _AccountActionSelect(discord.ui.Select):
    """Menu déroulant pour choisir un compte lié (principal ou délier)."""

    def __init__(self, cog: Any, rows: list[dict[str, Any]], mode: str):
        self.cog = cog
        self.mode = mode
        options = [
            discord.SelectOption(
                label=logic.format_riot_id(r["game_name"], r["tag_line"])[:100],
                value=logic.format_riot_id(r["game_name"], r["tag_line"])[:100],
                description=(_("Compte principal") if r.get("is_main") else (r.get("account_label") or None)),
            )
            for r in rows[:25]
        ]
        placeholder = _("Définir comme compte principal…") if mode == "main" else _("Délier un compte…")
        super().__init__(placeholder=placeholder, min_values=1, max_values=1, options=options)

    async def callback(self, interaction: discord.Interaction) -> None:
        rid = self.values[0]
        if self.mode == "main":
            await self.cog.principal(interaction, rid)
        else:
            await self.cog.delier(interaction, rid)


class _RolesSelect(discord.ui.Select):
    """Choix de 1 à 2 postes préférés pour l'équilibreur d'équipes."""

    def __init__(self, cog: Any):
        self.cog = cog
        options = [discord.SelectOption(label=str(logic.POSITIONS[r]), value=r) for r in logic.ROLES]
        super().__init__(placeholder=_("Choisir tes postes préférés (1 ou 2)…"),
                         min_values=1, max_values=2, options=options)

    async def callback(self, interaction: discord.Interaction) -> None:
        roles = list(self.values)
        if not await self.cog.module.set_roles_pref(interaction.user.id, roles):
            await interaction.response.send_message(_("Lie d'abord ton compte Riot."), ephemeral=True)
            return
        txt = ", ".join(logic.position_name(r) for r in dict.fromkeys(roles))
        await interaction.response.send_message(_("✅ Postes préférés : %(txt)s.", txt=txt), ephemeral=True)


class LolAccountsView(discord.ui.View):
    """Gestion complète des comptes Riot et préférences personnelles via boutons."""

    def __init__(self, cog: Any, owner_id: int, rows: list[dict[str, Any]]):
        super().__init__(timeout=180)
        self.cog = cog
        self.owner_id = owner_id
        self.link_btn.label = _("➕ Lier un compte")
        self.list_btn.label = _("📋 Mes comptes")
        self.priv_btn.label = _("👁️ Visibilité site")
        self.recap_btn.label = _("🔔 Notifs récap")
        self.duo_btn.label = _("🤝 Notifs duo")
        if len(rows) > 1:
            self.add_item(_AccountActionSelect(cog, rows, "main"))
        if rows:
            self.add_item(_AccountActionSelect(cog, rows, "unlink"))
            self.add_item(_RolesSelect(cog))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.owner_id

    @discord.ui.button(style=discord.ButtonStyle.success, row=0)
    async def link_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(_LinkAccountModal(self.cog))

    @discord.ui.button(style=discord.ButtonStyle.secondary, row=0)
    async def list_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.cog.comptes(interaction, None)

    @discord.ui.button(style=discord.ButtonStyle.secondary, row=0)
    async def priv_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.cog.prive(interaction, None)

    @discord.ui.button(style=discord.ButtonStyle.secondary, row=1)
    async def recap_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        rows = await self.cog.module.repo.accounts(interaction.user.id)
        if not rows:
            await interaction.response.send_message(_("Lie d'abord un compte Riot."), ephemeral=True)
            return
        cur = all(bool(r.get("notify", True)) for r in rows)
        await self.cog.notifications(interaction, not cur)

    @discord.ui.button(style=discord.ButtonStyle.secondary, row=1)
    async def duo_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        rows = await self.cog.module.repo.accounts(interaction.user.id)
        if not rows:
            await interaction.response.send_message(_("Lie d'abord un compte Riot."), ephemeral=True)
            return
        cur = any(bool(r.get("duo_notify")) for r in rows)
        await self.cog.duo_notifs(interaction, not cur)


class LolExtrasView(discord.ui.View):
    """Panneau secondaire Défis, Ligue et Actus LoL depuis /lol profil."""

    def __init__(self, cog: Any, member: Any):
        super().__init__(timeout=180)
        self.cog = cog
        self.member = member
        self.defis_btn.label = _("🎯 Défis")
        self.hist_btn.label = _("📅 Historique défis")
        self.ligue_btn.label = _("🏆 Ligue interne")
        self.patch_btn.label = _("📰 Patch")
        self.rot_btn.label = _("🔄 Rotation")
        self.clash_btn.label = _("⚔️ Clash")

    @discord.ui.button(style=discord.ButtonStyle.primary, row=0)
    async def defis_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.cog.defis(interaction, self.member)

    @discord.ui.button(style=discord.ButtonStyle.secondary, row=0)
    async def hist_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.cog.defis_historique(interaction)

    @discord.ui.button(style=discord.ButtonStyle.secondary, row=0)
    async def ligue_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.cog.ligue(interaction, self.member)

    @discord.ui.button(style=discord.ButtonStyle.secondary, row=1)
    async def patch_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.cog.patch(interaction)

    @discord.ui.button(style=discord.ButtonStyle.secondary, row=1)
    async def rot_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.cog.rotation(interaction)

    @discord.ui.button(style=discord.ButtonStyle.secondary, row=1)
    async def clash_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.cog.clash(interaction)


class LolProfileView(discord.ui.View):
    """Boutons attachés à /lol profil."""

    def __init__(self, cog: Any, *, member: Any, owner_id: int, url: str | None, linked: bool):
        super().__init__(timeout=300)
        self.cog = cog
        self.member = member
        self.owner_id = owner_id
        if url:
            self.add_item(discord.ui.Button(label=_("Voir la fiche"), url=url))
        if linked and member is not None:
            b_ana = discord.ui.Button(label=_("📊 Analyse"), style=discord.ButtonStyle.primary, custom_id="lolp:ana")
            b_ana.callback = self._on_analyse
            self.add_item(b_ana)

            b_badges = discord.ui.Button(label=_("🏅 Badges"), style=discord.ButtonStyle.secondary, custom_id="lolp:badges")
            b_badges.callback = self._on_badges
            self.add_item(b_badges)

            b_exp = discord.ui.Button(label=_("💥 Exploits"), style=discord.ButtonStyle.secondary, custom_id="lolp:exp")
            b_exp.callback = self._on_exploits
            self.add_item(b_exp)

            b_ext = discord.ui.Button(label=_("🎯 Défis & Actus"), style=discord.ButtonStyle.secondary,
                                      custom_id="lolp:extras")
            b_ext.callback = self._on_extras
            self.add_item(b_ext)
        if owner_id:
            b_acc = discord.ui.Button(label=_("🔗 Mes comptes Riot"), style=discord.ButtonStyle.secondary,
                                      custom_id="lolp:accounts")
            b_acc.callback = self._on_accounts
            self.add_item(b_acc)

    async def _on_analyse(self, interaction: discord.Interaction) -> None:
        await self.cog.analyse(interaction, self.member)

    async def _on_badges(self, interaction: discord.Interaction) -> None:
        await self.cog.badges(interaction, self.member)

    async def _on_exploits(self, interaction: discord.Interaction) -> None:
        await self.cog.exploits(interaction, self.member)

    async def _on_extras(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message(_("Choisis une section League of Legends :"),
                                                view=LolExtrasView(self.cog, self.member), ephemeral=True)

    async def _on_accounts(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(_("Action réservée à ton propre profil."), ephemeral=True)
            return
        rows = await self.cog.module.repo.accounts(interaction.user.id)
        await interaction.response.send_message(
            _("Gère tes comptes Riot liés et tes préférences :"),
            view=LolAccountsView(self.cog, self.owner_id, rows),
            ephemeral=True,
        )


CLIP_ATTACH_TEMPLATE = r"rbot:lolclip:attach:(?P<clip>\d+):(?P<match>[A-Za-z0-9_]+)"
CLIP_IGNORE_TEMPLATE = r"rbot:lolclip:ignore:(?P<clip>\d+)"


async def _attach_clip_interaction(interaction: discord.Interaction, module: "LolModule", clip_id: int, match_id: str) -> None:
    clip = await module.clip_get(clip_id)
    if not clip or clip.get("status") == "ignored":
        await interaction.response.send_message(_("Ce clip n'est plus disponible."), ephemeral=True)
        return
    if not module.can_manage(interaction.user, clip["user_id"]):
        await interaction.response.send_message(_("Seul l'auteur du clip ou un modérateur peut le classer."), ephemeral=True)
        return
    await module.clip_attach(clip_id, match_id)
    url = await module.clip_match_url(match_id)
    msg = _("✅ Clip ajouté aux **temps forts** de la partie `%(match_id)s`.", match_id=match_id)
    view = link_view([(_("Voir les temps forts"), url)]) if url else None
    await interaction.response.edit_message(content=msg, view=view)


class ClipAttachButton(discord.ui.DynamicItem[discord.ui.Button], template=CLIP_ATTACH_TEMPLATE):
    """Bouton persistant : associe un clip Discord à la dernière partie jouée."""

    def __init__(self, clip_id: int, match_id: str, label: str | None = None):
        lbl = (label or _("Associer à la dernière partie"))[:80]
        super().__init__(discord.ui.Button(
            label=lbl, emoji="🎬", style=discord.ButtonStyle.success,
            custom_id=f"rbot:lolclip:attach:{int(clip_id)}:{match_id}"))
        self.clip_id = int(clip_id)
        self.match_id = str(match_id)

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match):
        return cls(int(match["clip"]), str(match["match"]), label=getattr(item, "label", None))

    async def callback(self, interaction: discord.Interaction) -> None:
        module = _lol(interaction)
        if module is None:
            return
        await _attach_clip_interaction(interaction, module, self.clip_id, self.match_id)


class ClipIgnoreButton(discord.ui.DynamicItem[discord.ui.Button], template=CLIP_IGNORE_TEMPLATE):
    """Bouton persistant : ignore un clip Discord et supprime le fichier local."""

    def __init__(self, clip_id: int):
        super().__init__(discord.ui.Button(
            label=_("Ignorer"), emoji="🗑️", style=discord.ButtonStyle.secondary,
            custom_id=f"rbot:lolclip:ignore:{int(clip_id)}"))
        self.clip_id = int(clip_id)

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Button, match):
        return cls(int(match["clip"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        module = _lol(interaction)
        if module is None:
            return
        clip = await module.clip_get(self.clip_id)
        if not clip:
            await interaction.response.send_message(_("Ce clip n'est plus disponible."), ephemeral=True)
            return
        if not module.can_manage(interaction.user, clip["user_id"]):
            await interaction.response.send_message(_("Seul l'auteur du clip ou un modérateur peut le retirer."), ephemeral=True)
            return
        await module.clip_discard(self.clip_id)
        await interaction.response.edit_message(content=_("🗑️ Clip ignoré et retiré."), view=None)


class ClipMatchSelect(discord.ui.Select):
    def __init__(self, module: "LolModule", clip_id: int, games: list[dict[str, Any]]):
        opts = [discord.SelectOption(label=g["label"][:100], value=g["match_id"][:100], description=g["queue"][:100])
                for g in games[:5]]
        super().__init__(placeholder=_("Choisir une autre partie récente…")[:150], min_values=1, max_values=1, options=opts)
        self.module = module
        self.clip_id = int(clip_id)

    async def callback(self, interaction: discord.Interaction) -> None:
        await _attach_clip_interaction(interaction, self.module, self.clip_id, self.values[0])


class ClipPickView(discord.ui.View):
    """Vue d'association d'un clip Discord aux temps forts d'une partie."""

    def __init__(self, module: "LolModule", clip_id: int, author_id: str, games: list[dict[str, Any]], *,
                 attached_match: str | None = None, match_url: str | None = None):
        super().__init__(timeout=1800)
        if attached_match:
            if match_url:
                self.add_item(discord.ui.Button(label=_("Voir les temps forts"), url=match_url))
            others = [g for g in games if g["match_id"] != attached_match]
            if others:
                self.add_item(ClipMatchSelect(module, clip_id, others))
        else:
            if games:
                g0 = games[0]
                lbl = f"{g0['champion']} · {g0['result']} ({g0['ago']})"
                self.add_item(ClipAttachButton(clip_id, g0["match_id"], label=lbl))
            if len(games) > 1:
                self.add_item(ClipMatchSelect(module, clip_id, games))
        self.add_item(ClipIgnoreButton(clip_id))
