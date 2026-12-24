"""Module « Règlement & validation » : bouton persistant qui donne le rôle Membre."""
from __future__ import annotations

import logging
import re
from typing import Any

import discord

from discordiabot.i18n import _, lazy_gettext
from discordiabot.modules.base import Module
from discordiabot.modules.rules.views import CUSTOM_ID, DEFAULT_LABEL, RulesView
from discordiabot.instance import instance_id

log = logging.getLogger("discordiabot.rules")

DEFAULT_RULES_TEXT = lazy_gettext("""**1.** Sois respectueux envers tous les membres : pas d'insultes, de harcèlement ni de discrimination.
**2.** Pas de spam, de flood ni de publicité sans autorisation.
**3.** Pas de contenu NSFW, choquant ou illégal.
**4.** Utilise les bons salons pour chaque sujet.
**5.** Les décisions de l'équipe de modération doivent être respectées.

Clique sur le bouton ci-dessous pour accepter le règlement et accéder au serveur.""")

DEFAULT_COLOR = "#5865F2"
EMBED_DESCRIPTION_LIMIT = 4096
EMBED_TITLE_LIMIT = 256


class PublishError(Exception):
    """Erreur de publication, avec un message traduit prêt à afficher."""


def parse_color(value: Any, default: str = DEFAULT_COLOR) -> int:
    """« #RRGGBB » ou « RRGGBB » → entier ; valeur par défaut si invalide."""
    text = str(value or "").strip().lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", text):
        text = default.lstrip("#")
    return int(text, 16)


def normalize_color(value: Any, default: str = DEFAULT_COLOR) -> str:
    return f"#{parse_color(value, default):06X}"


def clean_id(value: Any) -> str:
    """Garde un identifiant Discord (chiffres) sous forme de chaîne, sinon ""."""
    text = str(value or "").strip()
    return text if text.isdigit() else ""


def build_embed(cfg: dict[str, Any]) -> discord.Embed:
    return discord.Embed(
        title=(cfg.get("title") or "")[:EMBED_TITLE_LIMIT] or None,
        description=(cfg.get("text") or "")[:EMBED_DESCRIPTION_LIMIT],
        colour=parse_color(cfg.get("color")),
    )


class RulesModule(Module):
    name = "rules"
    bot_permissions = ("manage_roles",)
    member_data = {'rules_acceptances': ('user_id',)}
    group = "Serveur"  # i18n: ok
    nav_order = 0
    title = lazy_gettext("Règlement & validation")
    description = lazy_gettext("Publie le règlement avec un bouton « J'accepte » qui donne le rôle Membre.")
    icon = "⛔"
    glyph = "book"
    default_config = {
        "channel_id": instance_id("RULES_CHANNEL"),
        "role_id": instance_id("MEMBER_ROLE_ID"),
        "title": lazy_gettext("📜 Règlement du serveur"),
        "text": DEFAULT_RULES_TEXT,
        "color": DEFAULT_COLOR,
        "button_label": DEFAULT_LABEL,
        "confirm_message": lazy_gettext("Merci ! Le règlement est accepté, tu as maintenant accès au serveur. Bon jeu 🎮"),
        "toggle_remove": False,
        "message_id": "",
    }
    schema = """
    CREATE TABLE IF NOT EXISTS rules_acceptances (
        id        INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id   TEXT NOT NULL,
        user_name TEXT NOT NULL DEFAULT '',
        ts        TEXT NOT NULL DEFAULT (datetime('now'))
    );
    CREATE INDEX IF NOT EXISTS rules_acceptances_user ON rules_acceptances(user_id);
    """

    def __init__(self, core):
        super().__init__(core)
        self._view_registered = False

    # --- Discord -------------------------------------------------------------------
    async def on_ready(self) -> None:
        # on_ready peut être rappelé après une reconnexion : n'enregistrer la vue qu'une fois.
        if self._view_registered or self.core.bot is None:
            return
        cfg = await self.get_config()
        self.core.bot.add_view(RulesView(self, cfg.get("button_label") or self.default_label()))
        self._view_registered = True
        log.info("Vue persistante %s enregistrée", CUSTOM_ID)

    def default_label(self) -> str:
        """Libellé par défaut du bouton, dans la langue du serveur (le message publié est le même pour tous)."""
        with self.server_locale():
            return str(DEFAULT_LABEL)

    async def _reply(self, interaction: discord.Interaction, message: str) -> None:
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)

    async def handle_accept(self, interaction: discord.Interaction) -> None:
        """Clic sur le bouton : donne (ou retire) le rôle configuré."""
        with self.member_locale(interaction):
            await self._handle_accept(interaction)

    async def _handle_accept(self, interaction: discord.Interaction) -> None:
        if not await self.is_enabled():
            await self._reply(interaction, _("La validation du règlement est momentanément désactivée. Réessaie plus tard."))
            return
        cfg = await self.get_config()
        guild = interaction.guild
        member = interaction.user
        if guild is None or not isinstance(member, discord.Member):
            await self._reply(interaction, _("Ce bouton ne fonctionne que sur le serveur."))
            return
        role = guild.get_role(int(cfg["role_id"])) if clean_id(cfg.get("role_id")) else None
        if role is None:
            await self._reply(interaction, _("Le rôle à attribuer est introuvable. Préviens un administrateur."))
            return

        try:
            if role in member.roles:
                if cfg.get("toggle_remove"):
                    with self.server_locale():
                        reason = _("Règlement : retrait demandé par le membre")
                    await member.remove_roles(role, reason=reason)
                    await self._reply(interaction, _("Le rôle **%(role)s** t'a été retiré.", role=role.name))
                    await self._log(member, role, accepted=False)
                else:
                    # Membre qui avait déjà le rôle (donné à la main avant le bouton) : on enregistre
                    # quand même sa première validation pour qu'elle apparaisse dans le tableau de bord.
                    if not await self.has_accepted(str(member.id)):
                        await self.record_acceptance(str(member.id), str(member))
                        await self._log(member, role, accepted=True)
                    await self._reply(interaction, _("Tu as déjà accepté le règlement 👍"))
                return
            with self.server_locale():
                reason = _("Règlement accepté")
            await member.add_roles(role, reason=reason)
        except discord.Forbidden:
            log.warning("Permission refusée pour gérer le rôle %s", role.id)
            await self._reply(interaction, _("Je n'ai pas la permission de te donner ce rôle. Préviens un administrateur."))
            return
        except discord.HTTPException:
            log.exception("Échec de l'attribution du rôle %s", role.id)
            await self._reply(interaction, _("Une erreur est survenue, réessaie dans un instant."))
            return

        await self.record_acceptance(str(member.id), str(member))
        await self._reply(interaction, cfg.get("confirm_message") or _("Règlement accepté, bienvenue !"))
        await self._log(member, role, accepted=True)

    async def _log(self, member: discord.Member, role: discord.Role, accepted: bool) -> None:
        with self.server_locale():  # journal du staff : langue du serveur, pas celle du membre
            if accepted:
                embed = discord.Embed(
                    title=_("⛔ Règlement accepté"),
                    description=_("%(mention)s (%(member)s) a accepté le règlement et reçu %(role)s.",
                                  mention=member.mention, member=member, role=role.mention),
                    colour=discord.Colour.green(),
                )
            else:
                embed = discord.Embed(
                    title=_("⛔ Rôle du règlement retiré"),
                    description=_("%(mention)s (%(member)s) a recliqué : %(role)s retiré.",
                                  mention=member.mention, member=member, role=role.mention),
                    colour=discord.Colour.orange(),
                )
            embed.set_footer(text=_("Id membre : %(id)s", id=member.id))
        embed.timestamp = discord.utils.utcnow()
        await self.core.emit_log(embed, "rules")

    # --- données -------------------------------------------------------------------
    async def has_accepted(self, user_id: str) -> bool:
        row = await self.core.db.fetchone("SELECT 1 FROM rules_acceptances WHERE user_id = ? LIMIT 1", (user_id,))
        return row is not None

    async def record_acceptance(self, user_id: str, user_name: str) -> None:
        await self.core.db.execute(
            "INSERT INTO rules_acceptances(user_id, user_name) VALUES (?, ?)", (user_id, user_name)
        )

    async def acceptance_stats(self, limit: int = 20) -> tuple[int, list[dict[str, Any]]]:
        row = await self.core.db.fetchone("SELECT COUNT(DISTINCT user_id) AS n FROM rules_acceptances")
        recent = await self.core.db.fetchall(
            "SELECT user_id, user_name, ts FROM rules_acceptances ORDER BY id DESC LIMIT ?", (limit,)
        )
        return (row["n"] if row else 0), recent

    # --- publication ---------------------------------------------------------------
    async def publish(self) -> str:
        """Publie ou met à jour le message du règlement. Renvoie un message de succès, lève PublishError."""
        if not self.core.connected:
            raise PublishError(_("Le bot est hors ligne : impossible de publier le message pour le moment."))
        cfg = await self.get_config()
        if len(cfg.get("text") or "") > EMBED_DESCRIPTION_LIMIT:
            raise PublishError(_("Le texte dépasse la limite Discord de %(limit)s caractères.", limit=EMBED_DESCRIPTION_LIMIT))
        if not (cfg.get("text") or "").strip():
            raise PublishError(_("Le texte du règlement est vide."))
        channel = self.core.channel(cfg.get("channel_id"))
        if channel is None or not hasattr(channel, "send"):
            raise PublishError(_("Salon du règlement introuvable : vérifie le salon choisi."))

        embed = build_embed(cfg)
        view = RulesView(self, cfg.get("button_label") or self.default_label())
        try:
            message = None
            if clean_id(cfg.get("message_id")):
                try:
                    message = await channel.fetch_message(int(cfg["message_id"]))
                except discord.NotFound:
                    message = None
            if message is not None:
                await message.edit(content=None, embed=embed, view=view)
                result = _("Message du règlement mis à jour.")
            else:
                message = await channel.send(embed=embed, view=view)
                await self.update_config(message_id=str(message.id))
                result = _("Message du règlement publié.")
        except discord.Forbidden:
            raise PublishError(_("Permission refusée : le bot doit pouvoir voir le salon, y écrire et intégrer des liens."))
        except discord.HTTPException as exc:
            raise PublishError(_("Erreur Discord pendant la publication : %(error)s", error=exc.text or exc))
        # Les clics sur le nouveau message sont routés par custom_id : la vue persistante suffit.
        if self.core.bot is not None and not self._view_registered:
            self.core.bot.add_view(view)
            self._view_registered = True
        await self.core.db.audit("rules_publish", result)
        return result

    # --- web -----------------------------------------------------------------------
    def router(self):
        from discordiabot.modules.rules.web import build_router

        return build_router(self)


MODULE = RulesModule
