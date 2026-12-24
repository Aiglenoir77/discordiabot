"""Module « Tickets de support » : panneaux, ouverture de salons privés, transcription et fermeture."""
from __future__ import annotations

import asyncio
import functools
import io
import logging
from datetime import timedelta
from pathlib import Path
from typing import Any

import discord
from discord.ext import commands

from discordiabot import i18n
from discordiabot.i18n import _, lazy_gettext
from discordiabot.home import HomeTask
from discordiabot.modules.base import Module

from .logic import (
    CLOSE_MODES,
    build_overwrites_spec,
    can_close,
    check_can_open,
    clean_id,
    closed_name,
    format_number,
    is_staff,
    normalize_channel_name,
    now_utc,
    parse_db_time,
    render_ticket_name,
    render_welcome,
    validate_panel,
)
from .repo import SCHEMA, TicketsRepo
from .transcript import message_to_dict, render_transcript_html
from discordiabot.instance import instance_id

log = logging.getLogger("discordiabot.tickets")

LOGS_CHANNEL_ID = instance_id("LOGS_CHANNEL_ID")


class TicketError(Exception):
    """Erreur affichable telle quelle (Discord ou web)."""


class PublishError(Exception):
    """Erreur de publication d'un panneau, message en français."""


def _as_member(fn):
    """Exécute une méthode d'interaction dans la langue du membre (réponses éphémères)."""
    @functools.wraps(fn)
    async def wrapper(self, interaction, *args, **kwargs):
        with self.member_locale(interaction):
            return await fn(self, interaction, *args, **kwargs)
    return wrapper


def overwrites_from_spec(spec: list[dict[str, Any]], guild: Any) -> dict[Any, discord.PermissionOverwrite]:
    """Convertit la spécification pure en surcharges discord.py (cibles introuvables ignorées)."""
    result: dict[Any, discord.PermissionOverwrite] = {}
    for entry in spec:
        if entry["kind"] == "role":
            target = guild.default_role if entry["id"] == guild.id else guild.get_role(entry["id"])
        else:
            me = getattr(guild, "me", None)
            target = me if me is not None and me.id == entry["id"] else guild.get_member(entry["id"])
        if target is None:
            continue
        values = {p: True for p in entry["allow"]} | {p: False for p in entry["deny"]}
        result[target] = discord.PermissionOverwrite(**values)
    return result


def member_roles(member: Any) -> list[int]:
    return [r.id for r in (getattr(member, "roles", None) or [])]


def member_is_admin(member: Any) -> bool:
    perms = getattr(member, "guild_permissions", None)
    return bool(getattr(perms, "administrator", False))


class TicketsModule(Module):
    name = "tickets"
    bot_permissions = ("manage_channels", "manage_roles")
    member_data = {'tickets': ('author_id',)}
    member_keep = ('tickets',)
    group = "Vocal & support"
    nav_order = 3
    title = lazy_gettext("Tickets de support")
    description = lazy_gettext(
        "Panneaux d'ouverture de tickets : salon privé avec le staff, transcription HTML à la fermeture.")
    icon = "🎫"
    glyph = "ticket"
    enabled_by_default = False
    default_config: dict[str, Any] = {
        "max_open_per_category": 1,       # tickets ouverts par membre et par catégorie (0 = illimité)
        "cooldown": 60,                   # secondes entre deux ouvertures par membre (0 = aucun)
        "transcript_channel_id": LOGS_CHANNEL_ID,
        "dm_transcript": True,            # envoyer la transcription en MP à l'auteur
        "close_mode": "delete",           # delete | archive
        "delete_delay": 5,                # secondes avant suppression du salon
        "ping_staff": True,               # mentionner les rôles staff à l'ouverture
    }
    schema = SCHEMA

    def __init__(self, core):
        super().__init__(core)
        self.repo = TicketsRepo(core)
        self._lock = asyncio.Lock()
        self._tasks: set[asyncio.Task] = set()
        self._items_registered = False

    async def erase_member(self, user_id: int) -> dict[str, int]:
        """Les tickets (métadonnées) sont conservés, mais les transcriptions HTML des échanges du membre sont supprimées."""
        done = 0
        for row in await self.core.db.fetchall("SELECT id FROM tickets WHERE author_id = ?", (str(user_id),)):
            try:
                self.transcript_file(row["id"]).unlink()
                done += 1
            except FileNotFoundError:
                pass
            except OSError:
                log.warning("Suppression de la transcription du ticket %s impossible", row["id"], exc_info=True)
        return {"tickets_transcriptions": done} if done else {}

    # --- chemins -----------------------------------------------------------------------------
    @property
    def transcripts_dir(self) -> Path:
        return Path(self.core.settings.db_path).parent / "transcripts"

    def transcript_file(self, ticket_id: int) -> Path:
        """Chemin d'une transcription, dérivé uniquement de l'id entier (jamais d'une saisie)."""
        return self.transcripts_dir / f"{int(ticket_id)}.html"

    # --- enregistrement Discord ----------------------------------------------------------------
    def cog(self) -> commands.Cog | None:
        from .cog import TicketsCog

        return TicketsCog(self)

    def register_dynamic_items(self) -> None:
        if self._items_registered or self.core.bot is None:
            return
        from .views import TicketControlButton, TicketOpenButton, TicketOpenSelect

        self.core.bot.add_dynamic_items(TicketOpenButton, TicketOpenSelect, TicketControlButton)
        self._items_registered = True
        log.info("Composants dynamiques des tickets enregistrés")

    async def on_ready(self) -> None:
        self.register_dynamic_items()

    # --- accueil du tableau de bord ---------------------------------------------------------------
    async def home_tasks(self) -> list[HomeTask]:
        waiting = [t for t in await self.repo.list_tickets(status="open", limit=200) if not t["claimed_by"]]
        guild, out = self.core.settings.guild_id, []
        for t in reversed(waiting):  # le plus ancien d'abord
            opened = parse_db_time(t["opened_at"]) or now_utc()
            number = format_number(t["number"])
            title = (_("Ticket %(number)s, %(category)s", number=number, category=t["category_label"])
                     if t["category_label"] else _("Ticket %(number)s", number=number))
            detail = _("Ouvert par %(author)s %(ago)s. Personne ne l'a pris en charge.",
                       author=t["author_name"] or _("un membre"), ago=i18n.format_ago(opened))
            direct = guild and t["channel_id"]
            out.append(HomeTask(title, detail, action=_("Ouvrir le ticket"),
                                href=f"https://discord.com/channels/{guild}/{t['channel_id']}" if direct
                                else "/modules/tickets/tickets",
                                level="warn" if now_utc() - opened > timedelta(hours=1) else "info"))
        return out

    def router(self):
        from .web import build_router

        return build_router(self)

    # --- utilitaires d'interaction ------------------------------------------------------------
    @staticmethod
    async def _reply(interaction: discord.Interaction, message: str, **kwargs: Any) -> None:
        kwargs.setdefault("ephemeral", True)
        try:
            if interaction.response.is_done():
                await interaction.followup.send(message, **kwargs)
            else:
                await interaction.response.send_message(message, **kwargs)
        except discord.HTTPException:
            log.warning("Réponse à l'interaction impossible", exc_info=True)

    @staticmethod
    async def _defer(interaction: discord.Interaction) -> None:
        if not interaction.response.is_done():
            await interaction.response.defer(ephemeral=True, thinking=True)

    async def staff_roles_for(self, ticket: dict[str, Any]) -> list[str]:
        """Rôles staff du ticket : ceux de sa catégorie actuelle, sinon l'instantané pris à l'ouverture."""
        if ticket.get("category_id") is not None:
            cat = await self.repo.get_category(ticket["category_id"])
            if cat is not None and cat["staff_role_ids"]:
                return cat["staff_role_ids"]
        return list(ticket.get("staff_role_ids") or [])

    def _s(self, message: Any) -> str:
        """Texte paresseux rendu dans la langue du serveur (raisons d'audit Discord, valeurs stockées)."""
        with self.server_locale():
            return str(message)

    @_as_member
    async def ticket_for_interaction(self, interaction: discord.Interaction) -> dict[str, Any] | None:
        if not await self.is_enabled():
            await self._reply(interaction, _("Les tickets sont momentanément désactivés."))
            return None
        ticket = await self.repo.ticket_by_channel(interaction.channel_id)
        if ticket is None:
            await self._reply(interaction, _("Cette commande s'utilise dans le salon d'un ticket."))
            return None
        return ticket

    # --- ouverture ---------------------------------------------------------------------------
    async def precheck(self, member_id: int, category: dict[str, Any]) -> str | None:
        cfg = await self.get_config()
        return check_can_open(
            open_count=await self.repo.count_open(member_id, category["id"]),
            max_open=int(cfg.get("max_open_per_category") or 0),
            last_opened_at=parse_db_time(await self.repo.last_opened_at(member_id)),
            now=now_utc(),
            cooldown=int(cfg.get("cooldown") or 0),
        )

    async def _load_open(self, panel_id: int, category_id: int) -> tuple[dict, dict] | str:
        if not await self.is_enabled():
            return _("Les tickets sont momentanément désactivés. Réessaie plus tard.")
        panel = await self.repo.get_panel(panel_id)
        category = await self.repo.get_category(category_id)
        if panel is None or not panel["enabled"] or category is None or category["panel_id"] != panel["id"]:
            return _("Ce type de ticket n'est plus disponible.")
        return panel, category

    @_as_member
    async def handle_open(self, interaction: discord.Interaction, panel_id: int, category_id: int, *,
                          reset_select: bool = False) -> None:
        loaded = await self._load_open(panel_id, category_id)
        if reset_select:
            self._schedule(self._reset_panel_message(interaction, panel_id))
        if isinstance(loaded, str):
            await self._reply(interaction, loaded)
            return
        panel, category = loaded
        member = interaction.user
        if interaction.guild is None or not isinstance(member, discord.Member):
            await self._reply(interaction, _("Les tickets ne s'ouvrent que sur le serveur."))
            return
        error = await self.precheck(member.id, category)
        if error:
            await self._reply(interaction, error)
            return
        if category["questions"]:
            from .views import QuestionsModal

            await interaction.response.send_modal(QuestionsModal(self, panel_id, category))
            return
        await self.open_from_interaction(interaction, panel_id, category_id, [])

    @_as_member
    async def open_from_interaction(self, interaction: discord.Interaction, panel_id: int, category_id: int,
                                    answers: list[dict[str, str]]) -> None:
        loaded = await self._load_open(panel_id, category_id)
        if isinstance(loaded, str):
            await self._reply(interaction, loaded)
            return
        panel, category = loaded
        await self._defer(interaction)
        try:
            channel, _ticket = await self.create_ticket(interaction.guild, interaction.user, panel, category, answers)
        except TicketError as exc:
            await self._reply(interaction, str(exc))
            return
        await self._reply(interaction, _("🎫 Ton ticket est ouvert : %(channel)s", channel=channel.mention))

    async def create_ticket(self, guild: Any, member: Any, panel: dict[str, Any], category: dict[str, Any],
                            answers: list[dict[str, str]]) -> tuple[Any, dict[str, Any]]:
        """Crée le salon privé et le ticket en base ; lève TicketError avec un message affichable."""
        async with self._lock:
            error = await self.precheck(member.id, category)
            if error:
                raise TicketError(error)
            dcat_id = clean_id(category.get("discord_category_id"))
            dcat = guild.get_channel(int(dcat_id)) if dcat_id else None
            if dcat is None or not hasattr(dcat, "create_text_channel"):
                raise TicketError(_("La catégorie Discord de ce type de ticket est introuvable. Préviens un administrateur."))
            number = await self.repo.next_number()
            author_name = str(getattr(member, "name", None) or member)
            ticket_id = await self.repo.create_ticket(
                number=number, panel_id=panel["id"], category=category, author_id=member.id,
                author_name=author_name, answers=answers)
            name = render_ticket_name(category.get("name_template"), number=number, username=author_name,
                                      user_id=member.id, category=category.get("label") or "")
            me = getattr(guild, "me", None)
            spec = build_overwrites_spec(everyone_id=guild.id, author_id=member.id,
                                         staff_role_ids=category["staff_role_ids"],
                                         bot_id=me.id if me is not None else None)
            with self.server_locale():
                topic = _("Ticket #%(n)s de %(author)s — %(label)s", n=format_number(number), author=author_name,
                          label=category.get("label") or "")[:1024]
                reason = _("Ticket #%(n)s ouvert par %(author)s", n=format_number(number), author=author_name)
            try:
                channel = await dcat.create_text_channel(
                    name, overwrites=overwrites_from_spec(spec, guild), topic=topic, reason=reason,
                )
            except discord.Forbidden:
                await self.repo.delete_ticket(ticket_id)
                raise TicketError(_("Je n'ai pas pu créer le salon du ticket : il me faut « Gérer les salons » et « Gérer les "
                                   "permissions » dans la catégorie choisie. Préviens un administrateur."))
            except discord.HTTPException as exc:
                await self.repo.delete_ticket(ticket_id)
                log.exception("Création du salon de ticket")
                raise TicketError(_("Erreur Discord pendant la création du ticket : %(error)s", error=exc.text or exc))
            await self.repo.set_channel(ticket_id, channel.id)
        ticket = await self.repo.get_ticket(ticket_id)
        with self.server_locale():
            await self._send_welcome(channel, member, category, ticket)
            await self._log_event(_("🎫 Ticket ouvert"), discord.Colour.green(), ticket, [
                (_("Auteur"), f"{getattr(member, 'mention', '')} ({author_name})"),
                (_("Salon"), getattr(channel, "mention", str(channel.id))),
            ])
        return channel, ticket

    async def _send_welcome(self, channel: Any, member: Any, category: dict[str, Any], ticket: dict[str, Any]) -> None:
        from .views import build_controls_view

        cfg = await self.get_config()
        mention = getattr(member, "mention", f"<@{member.id}>")
        label = category.get("label") or _("Support")
        embed = discord.Embed(
            title=_("🎫 Ticket #%(n)s — %(label)s", n=format_number(ticket["number"]), label=label)[:256],
            description=render_welcome(category.get("welcome_message"), user_mention=mention,
                                       username=ticket["author_name"], category=category.get("label") or "",
                                       number=ticket["number"]),
            colour=discord.Colour.blurple(),
        )
        for a in ticket["answers"][:25]:
            embed.add_field(name=str(a.get("question") or _("Question"))[:256],
                            value=(str(a.get("answer") or "").strip() or "—")[:1024], inline=False)
        embed.set_footer(text=_("🔒 Fermer · 🙋 Prendre en charge (staff) · ➕ Ajouter un membre (staff) · 📄 Transcription"))
        parts = [mention]
        if cfg.get("ping_staff", True):
            parts += [f"<@&{rid}>" for rid in category["staff_role_ids"]]
        try:
            await channel.send(
                content=" ".join(parts), embed=embed, view=build_controls_view(ticket["id"]),
                allowed_mentions=discord.AllowedMentions(everyone=False, users=True, roles=True),
            )
        except discord.HTTPException:
            log.exception("Message d'accueil du ticket %s", ticket["id"])

    # --- contrôles ---------------------------------------------------------------------------
    @_as_member
    async def handle_control(self, interaction: discord.Interaction, action: str, ticket_id: int) -> None:
        if not await self.is_enabled():
            await self._reply(interaction, _("Les tickets sont momentanément désactivés."))
            return
        ticket = await self.repo.get_ticket(ticket_id)
        if ticket is None:
            await self._reply(interaction, _("Ce ticket est introuvable."))
            return
        member = interaction.user
        staff_roles = await self.staff_roles_for(ticket)
        staff = is_staff(member_roles(member), staff_roles, is_admin=member_is_admin(member))
        if action == "delete":
            await self._delete_archived(interaction, ticket, staff)
            return
        if ticket["status"] != "open":
            await self._reply(interaction, _("Ce ticket est déjà fermé."))
            return
        if action == "close":
            if not can_close(member.id, member_roles(member), ticket, staff_roles, is_admin=member_is_admin(member)):
                await self._reply(interaction, _("Seuls l'auteur du ticket et le staff peuvent le fermer."))
                return
            from .views import ConfirmCloseView

            await self._reply(interaction, _("Fermer ce ticket ? Une transcription sera enregistrée."),
                              view=ConfirmCloseView(self, ticket_id))
        elif action == "claim":
            if not staff:
                await self._reply(interaction, _("Seul le staff peut prendre en charge un ticket."))
                return
            if ticket["claimed_by"]:
                who = _("toi") if ticket["claimed_by"] == str(member.id) else f"<@{ticket['claimed_by']}>"
                await self._reply(interaction, _("Ce ticket est déjà pris en charge par %(who)s.", who=who))
                return
            await self.repo.claim(ticket_id, member.id, str(getattr(member, "name", member)))
            announce = self._s(lazy_gettext("🙋 %(member)s prend en charge ce ticket.", member=member.mention))
            await self._reply(interaction, announce, ephemeral=False,
                              allowed_mentions=discord.AllowedMentions.none())
        elif action == "add":
            if not staff:
                await self._reply(interaction, _("Seul le staff peut ajouter un membre au ticket."))
                return
            from .views import AddMemberView

            await self._reply(interaction, _("Qui veux-tu ajouter à ce ticket ?"), view=AddMemberView(self, ticket_id))
        elif action == "transcript":
            if not (staff or str(member.id) == ticket["author_id"]):
                await self._reply(interaction, _("Seuls l'auteur du ticket et le staff peuvent obtenir la transcription."))
                return
            await self._defer(interaction)
            channel = interaction.channel
            try:
                html_text = await self.build_transcript(ticket, channel)
            except discord.HTTPException:
                await self._reply(interaction, _("Impossible de lire l'historique du salon."))
                return
            file = discord.File(io.BytesIO(html_text.encode("utf-8")), filename=self._transcript_name(ticket))
            try:
                await interaction.followup.send(_("📄 Transcription actuelle du ticket :"), file=file, ephemeral=True)
            except discord.HTTPException:
                log.warning("Envoi de la transcription éphémère impossible", exc_info=True)

    async def _delete_archived(self, interaction: discord.Interaction, ticket: dict[str, Any], staff: bool) -> None:
        if ticket["status"] != "closed":
            await self._reply(interaction, _("Ferme d'abord le ticket."))
            return
        if not staff:
            await self._reply(interaction, _("Seul le staff peut supprimer un ticket archivé."))
            return
        channel = self.core.channel(ticket["channel_id"])
        if channel is None:
            await self._reply(interaction, _("Salon introuvable."))
            return
        await self._reply(interaction, _("🗑️ Suppression du salon…"))
        try:
            await channel.delete(reason=self._s(lazy_gettext("Ticket #%(n)s archivé supprimé",
                                                             n=format_number(ticket["number"]))))
        except discord.HTTPException:
            log.warning("Suppression du ticket archivé %s impossible", ticket["id"], exc_info=True)

    @_as_member
    async def member_action(self, interaction: discord.Interaction, ticket_id: int, action: str, target: Any) -> None:
        """Ajout/retrait d'un membre (staff uniquement)."""
        ticket = await self.repo.get_ticket(ticket_id)
        if ticket is None or ticket["status"] != "open":
            await self._reply(interaction, _("Ce ticket est fermé ou introuvable."))
            return
        member = interaction.user
        if not is_staff(member_roles(member), await self.staff_roles_for(ticket), is_admin=member_is_admin(member)):
            await self._reply(interaction, _("Seul le staff peut gérer les membres d'un ticket."))
            return
        channel = self.core.channel(ticket["channel_id"])
        if channel is None or not hasattr(channel, "set_permissions"):
            await self._reply(interaction, _("Salon du ticket introuvable."))
            return
        if getattr(target, "bot", False):
            await self._reply(interaction, _("Inutile d'ajouter ou de retirer un bot."))
            return
        mention = getattr(target, "mention", f"<@{target.id}>")
        number = format_number(ticket["number"])
        try:
            if action == "add":
                await channel.set_permissions(target, view_channel=True, send_messages=True, read_message_history=True,
                                              attach_files=True, embed_links=True,
                                              reason=self._s(lazy_gettext("Ticket #%(n)s : ajout par %(member)s",
                                                                          n=number, member=member)))
                message = self._s(lazy_gettext("➕ %(member)s a été ajouté au ticket.", member=mention))
            else:
                if str(target.id) == ticket["author_id"]:
                    await self._reply(interaction, _("Impossible de retirer l'auteur : ferme plutôt le ticket."))
                    return
                await channel.set_permissions(target, overwrite=None,
                                              reason=self._s(lazy_gettext("Ticket #%(n)s : retrait par %(member)s",
                                                                          n=number, member=member)))
                message = self._s(lazy_gettext("➖ %(member)s a été retiré du ticket.", member=mention))
        except discord.HTTPException:
            await self._reply(interaction, _("Discord a refusé le changement de permissions (permission « Gérer les "
                                             "permissions » manquante ?)."))
            return
        await self._reply(interaction, message, ephemeral=False,
                          allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False))

    @_as_member
    async def rename_from_interaction(self, interaction: discord.Interaction, ticket_id: int, name: str) -> None:
        ticket = await self.repo.get_ticket(ticket_id)
        member = interaction.user
        if ticket is None or ticket["status"] != "open":
            await self._reply(interaction, _("Ce ticket est fermé ou introuvable."))
            return
        if not is_staff(member_roles(member), await self.staff_roles_for(ticket), is_admin=member_is_admin(member)):
            await self._reply(interaction, _("Seul le staff peut renommer un ticket."))
            return
        channel = self.core.channel(ticket["channel_id"])
        if channel is None:
            await self._reply(interaction, _("Salon du ticket introuvable."))
            return
        new_name = normalize_channel_name(name, fallback=f"ticket-{format_number(ticket['number'])}")
        await self._defer(interaction)
        try:
            await asyncio.wait_for(channel.edit(name=new_name, reason=self._s(lazy_gettext("Ticket renommé par %(member)s", member=member))), timeout=10)
        except asyncio.TimeoutError:
            await self._reply(interaction, _("Discord limite les renommages (2 toutes les 10 minutes) : réessaie plus tard."))
            return
        except discord.HTTPException:
            await self._reply(interaction, _("Renommage refusé par Discord."))
            return
        await self._reply(interaction, _("✏️ Salon renommé en **%(name)s**.", name=new_name))

    # --- fermeture ---------------------------------------------------------------------------
    @_as_member
    async def close_from_interaction(self, interaction: discord.Interaction, ticket_id: int, reason: str) -> None:
        ticket = await self.repo.get_ticket(ticket_id)
        member = interaction.user
        if ticket is None or ticket["status"] != "open":
            await self._reply(interaction, _("Ce ticket est déjà fermé."))
            return
        if not can_close(member.id, member_roles(member), ticket, await self.staff_roles_for(ticket),
                         is_admin=member_is_admin(member)):
            await self._reply(interaction, _("Seuls l'auteur du ticket et le staff peuvent le fermer."))
            return
        await self._defer(interaction)
        try:
            message = await self.close_ticket(ticket_id, closer_id=member.id,
                                              closer_name=str(getattr(member, "name", member)), reason=reason)
        except TicketError as exc:
            await self._reply(interaction, str(exc))
            return
        await self._reply(interaction, message)

    def _transcript_name(self, ticket: dict[str, Any]) -> str:
        return _("transcription-ticket-%(n)s.html", n=format_number(ticket["number"]))

    async def build_transcript(self, ticket: dict[str, Any], channel: Any) -> str:
        """Transcription HTML, toujours rendue dans la langue du serveur."""
        messages = [message_to_dict(m) async for m in channel.history(limit=None, oldest_first=True)]
        with self.server_locale():
            fields = {
                _("Ticket"): f"#{format_number(ticket['number'])}",
                _("Catégorie"): ticket.get("category_label"),
                _("Auteur"): f"{ticket.get('author_name')} ({ticket.get('author_id')})",
                _("Salon"): f"#{getattr(channel, 'name', '')}",
                _("Ouvert le"): ticket.get("opened_at"),
                _("Pris en charge par"): ticket.get("claimed_by_name"),
                _("Fermé le"): ticket.get("closed_at"),
                _("Fermé par"): ticket.get("closed_by_name"),
                _("Raison"): ticket.get("close_reason"),
            }
            for a in ticket.get("answers") or []:
                fields[str(a.get("question") or _("Question"))] = a.get("answer")
            title = _("Ticket #%(n)s — %(label)s", n=format_number(ticket["number"]),
                      label=ticket.get("category_label") or "")
            return render_transcript_html(messages, info={"title": title, "fields": fields},
                                          tz=self.core.settings.timezone)

    def write_transcript(self, ticket_id: int, html_text: str) -> Path:
        path = self.transcript_file(ticket_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(html_text, encoding="utf-8")
        return path

    async def close_ticket(self, ticket_id: int, *, closer_id: Any = None, closer_name: str = "",
                           reason: str = "") -> str:
        """Ferme le ticket : transcription, envois, journal puis suppression/archivage différé du salon."""
        async with self._lock:
            ticket = await self.repo.get_ticket(ticket_id)
            if ticket is None:
                raise TicketError(_("Ticket introuvable."))
            if ticket["status"] != "open":
                raise TicketError(_("Ce ticket est déjà fermé."))
            # Marqué fermé tout de suite : un double clic ne déclenche pas deux fermetures.
            await self.repo.close(ticket_id, closed_by=closer_id, closed_by_name=closer_name, reason=reason)
        cfg = await self.get_config()
        channel = self.core.channel(ticket["channel_id"])
        path: Path | None = None
        warnings: list[str] = []
        ticket = await self.repo.get_ticket(ticket_id)
        if channel is not None and hasattr(channel, "history"):
            try:
                path = self.write_transcript(ticket_id, await self.build_transcript(ticket, channel))
            except discord.HTTPException:
                log.exception("Lecture de l'historique du ticket %s", ticket_id)
                warnings.append(_("transcription impossible (historique illisible)"))
            except OSError:
                log.exception("Écriture de la transcription du ticket %s", ticket_id)
                warnings.append(_("transcription non enregistrée (erreur disque)"))
        else:
            warnings.append(_("salon introuvable, pas de transcription"))
        if path is not None:
            await self.core.db.execute("UPDATE tickets SET transcript_path = ? WHERE id = ?", (str(path), ticket_id))
        ticket = await self.repo.get_ticket(ticket_id)
        with self.server_locale():
            filename = self._transcript_name(ticket)
            summary = self._summary_embed(ticket)

        target = self.core.channel(cfg.get("transcript_channel_id")) if cfg.get("transcript_channel_id") else None
        if target is not None and hasattr(target, "send"):
            try:
                await target.send(embed=summary, file=discord.File(str(path), filename=filename) if path else None)
            except discord.HTTPException:
                log.warning("Envoi de la transcription dans le salon %s impossible", cfg.get("transcript_channel_id"))
                warnings.append(_("envoi dans le salon des transcriptions impossible"))
        if cfg.get("dm_transcript") and path is not None:
            author = self._resolve_member(ticket["author_id"])
            if author is not None and hasattr(author, "send"):
                try:
                    with self.server_locale():
                        dm = _("🔒 Ton ticket #%(n)s sur le serveur a été fermé. Voici sa transcription.",
                               n=format_number(ticket["number"]))
                    await author.send(dm, file=discord.File(str(path), filename=filename))
                except discord.HTTPException:
                    pass  # MP fermés : sans importance
        with self.server_locale():
            await self._log_event(_("🔒 Ticket fermé"), discord.Colour.red(), ticket, [
                (_("Fermé par"), f"<@{closer_id}> ({closer_name})" if closer_id else (closer_name or _("tableau de bord"))),
                (_("Raison"), reason or "—"),
            ])
        if channel is not None:
            self._schedule(self._finalize(channel, ticket, cfg))
        message = _("🔒 Ticket #%(n)s fermé.", n=format_number(ticket["number"]))
        if warnings:
            message += " ⚠️ " + " ; ".join(warnings) + "."
        return message

    async def _finalize(self, channel: Any, ticket: dict[str, Any], cfg: dict[str, Any]) -> None:
        mode = cfg.get("close_mode") if cfg.get("close_mode") in CLOSE_MODES else "delete"
        delay = max(0, int(cfg.get("delete_delay") or 0))
        with self.server_locale():
            label = _("Ticket #%(n)s", n=format_number(ticket["number"]))
            closed_reason = _("%(label)s fermé", label=label)
            archived_reason = _("%(label)s archivé", label=label)
            closing_text = _("🔒 Ticket fermé. Ce salon sera supprimé dans %(n)s s.", n=delay)
            archived_text = _("🗄️ Ticket fermé et archivé : l'auteur n'y a plus accès.")
            from .views import build_controls_view

            archived_view = build_controls_view(ticket["id"], ("delete",))
        try:
            if mode == "delete":
                await channel.send(closing_text)
                await asyncio.sleep(delay)
                await channel.delete(reason=closed_reason)
            else:
                author = next((t for t in (getattr(channel, "overwrites", None) or {})
                               if str(getattr(t, "id", "")) == ticket["author_id"]), None)
                if author is not None:
                    await channel.set_permissions(author, overwrite=None, reason=archived_reason)
                await channel.edit(name=closed_name(getattr(channel, "name", "") or f"ticket-{ticket['number']}"),
                                   reason=archived_reason)
                await channel.send(archived_text, view=archived_view)
        except discord.HTTPException:
            log.warning("Finalisation du ticket %s impossible", ticket["id"], exc_info=True)

    def _schedule(self, coro) -> asyncio.Task:
        task = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def _reset_panel_message(self, interaction: discord.Interaction, panel_id: int) -> None:
        """Remet le menu déroulant du panneau à zéro (sinon le même choix ne peut pas être refait)."""
        from .views import build_panel_view

        message = getattr(interaction, "message", None)
        panel = await self.repo.get_panel(panel_id)
        if message is None or panel is None:
            return
        categories = await self.repo.categories(panel_id)
        with self.server_locale():
            view = build_panel_view(panel, categories)
        try:
            await message.edit(view=view)
        except discord.HTTPException:
            pass

    def _resolve_member(self, user_id: Any) -> Any:
        guild = self.core.guild()
        if guild is None or not clean_id(user_id):
            return None
        return guild.get_member(int(user_id))

    def _summary_embed(self, ticket: dict[str, Any]) -> discord.Embed:
        embed = discord.Embed(title=_("📄 Ticket #%(n)s — %(label)s", n=format_number(ticket["number"]),
                                      label=ticket["category_label"])[:256],
                              colour=discord.Colour.dark_grey())
        embed.add_field(name=_("Auteur"), value=f"<@{ticket['author_id']}> ({ticket['author_name']})"[:1024])
        if ticket.get("claimed_by"):
            embed.add_field(name=_("Pris en charge par"), value=f"<@{ticket['claimed_by']}>")
        embed.add_field(name=_("Fermé par"), value=(f"<@{ticket['closed_by']}>" if ticket.get("closed_by")
                                                 else ticket.get("closed_by_name") or "—")[:1024])
        if ticket.get("close_reason"):
            embed.add_field(name=_("Raison"), value=ticket["close_reason"][:1024], inline=False)
        embed.set_footer(text=_("Ouvert le %(opened)s UTC · fermé le %(closed)s UTC", opened=ticket["opened_at"],
                                closed=ticket.get("closed_at") or "—"))
        return embed

    async def _log_event(self, title: str, colour: discord.Colour, ticket: dict[str, Any],
                         fields: list[tuple[str, str]]) -> None:
        description = _("Ticket #%(n)s — %(label)s", n=format_number(ticket["number"]),
                        label=ticket["category_label"])
        embed = discord.Embed(title=title, description=description, colour=colour)
        for name, value in fields:
            embed.add_field(name=name, value=str(value)[:1024] or "—", inline=False)
        embed.set_footer(text=_("Id auteur : %(id)s", id=ticket["author_id"]))
        embed.timestamp = discord.utils.utcnow()
        await self.core.emit_log(embed, "tickets")

    async def channel_deleted(self, channel_id: int) -> None:
        """Salon de ticket supprimé à la main : le ticket est marqué fermé (sans transcription)."""
        ticket = await self.repo.ticket_by_channel(channel_id)
        if ticket is not None and ticket["status"] == "open":
            await self.repo.close(ticket["id"], closed_by="", closed_by_name="", reason=_("Salon supprimé manuellement"))

    # --- web : fermeture et publication ------------------------------------------------------
    async def close_from_web(self, ticket_id: int, reason: str = "") -> str:
        if not self.core.connected:
            raise TicketError(_("Le bot est hors ligne : impossible de fermer le ticket pour le moment."))
        return await self.close_ticket(ticket_id, closer_id=None, closer_name=self._s(lazy_gettext("Tableau de bord")), reason=reason)

    async def publish(self, panel_id: int) -> str:
        from .views import build_panel_embed, build_panel_view

        panel = await self.repo.get_panel(panel_id)
        if panel is None:
            raise PublishError(_("Panneau introuvable."))
        if not self.core.connected:
            raise PublishError(_("Le bot est hors ligne : impossible de publier le panneau pour le moment."))
        categories = await self.repo.categories(panel_id)
        errors = validate_panel(panel, categories, for_publish=True)
        if errors:
            raise PublishError(_("Publication impossible : %(errors)s", errors=" ".join(errors)))
        channel = self.core.channel(panel["channel_id"])
        if channel is None or not hasattr(channel, "send"):
            raise PublishError(_("Salon de publication introuvable : vérifie le salon choisi."))
        with self.server_locale():
            embed, view = build_panel_embed(panel), build_panel_view(panel, categories)
        try:
            message = None
            if clean_id(panel["message_id"]):
                try:
                    message = await channel.fetch_message(int(panel["message_id"]))
                except discord.NotFound:
                    message = None
            if message is not None:
                await message.edit(content=None, embed=embed, view=view)
                result = _("Panneau « %(title)s » mis à jour.", title=panel["title"])
            else:
                message = await channel.send(embed=embed, view=view)
                await self.repo.set_message(panel_id, message.id)
                result = _("Panneau « %(title)s » publié.", title=panel["title"])
        except discord.Forbidden:
            raise PublishError(_("Permission refusée : le bot doit pouvoir voir le salon, y écrire et intégrer des liens."))
        except discord.HTTPException as exc:
            raise PublishError(_("Erreur Discord pendant la publication : %(error)s", error=exc.text or exc))
        self.register_dynamic_items()
        await self.core.db.audit("tickets_publish", result)
        return result

    async def delete_panel(self, panel_id: int, delete_message: bool = False) -> list[str]:
        panel = await self.repo.get_panel(panel_id)
        if panel is None:
            return [_("Panneau introuvable.")]
        warnings: list[str] = []
        if delete_message and clean_id(panel["message_id"]):
            if not self.core.connected:
                warnings.append(_("Bot hors ligne : le message Discord n'a pas été supprimé."))
            else:
                channel = self.core.channel(panel["channel_id"])
                if channel is not None and hasattr(channel, "fetch_message"):
                    try:
                        await (await channel.fetch_message(int(panel["message_id"]))).delete()
                    except discord.NotFound:
                        pass
                    except discord.HTTPException:
                        warnings.append(_("Le message Discord n'a pas pu être supprimé (permission refusée ?)."))
        await self.repo.delete_panel(panel_id)
        await self.core.db.audit("tickets_panel_delete", panel["title"])
        return warnings


__all__ = ["TicketsModule", "TicketError", "PublishError", "overwrites_from_spec"]
