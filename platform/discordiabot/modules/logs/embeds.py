"""Construction des embeds du journal : fonctions PURES (aucun appel réseau).

Elles acceptent de vrais objets discord.py ou des objets factices (``types.SimpleNamespace``) exposant les
mêmes attributs : ``id``, ``name``, ``mention``, ``display_avatar.url``, ``created_at``…
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

import discord

from discordiabot.i18n import _, lazy_gettext

GREEN = discord.Colour(0x2ECC71)   # arrivée / création
RED = discord.Colour(0xE74C3C)     # départ / suppression / ban
ORANGE = discord.Colour(0xE67E22)  # modification
BLUE = discord.Colour(0x3498DB)    # information

DESC_LIMIT = 4096
FIELD_LIMIT = 1024
TITLE_LIMIT = 256
AUTHOR_LIMIT = 256

#: Événements « serveur » (cases à cocher) : clé → libellé
SERVER_EVENTS: dict[str, str] = {
    "member_join": lazy_gettext("Arrivées de membres"),
    "member_leave": lazy_gettext("Départs de membres"),
    "message_delete": lazy_gettext("Messages supprimés"),
    "message_edit": lazy_gettext("Messages modifiés"),
    "member_update": lazy_gettext("Rôles et pseudos des membres"),
    "voice": lazy_gettext("Activité vocale (arrivée, départ, déplacement)"),
    "channel_changes": lazy_gettext("Création / suppression de salons"),
    "role_changes": lazy_gettext("Création / suppression de rôles"),
    "ban": lazy_gettext("Bannissements et débannissements"),
    "invites": lazy_gettext("Création d'invitations"),
}
#: Catégories émises par les autres modules via core.emit_log
MODULE_EVENTS: dict[str, str] = {
    "rules": lazy_gettext("Règlement"),
    "welcome": lazy_gettext("Bienvenue"),
    "moderation": lazy_gettext("Modération"),
    "scheduler": lazy_gettext("Messages programmés"),
    "levels": lazy_gettext("Niveaux & XP"),
    "rolemenus": lazy_gettext("Rôles en libre-service"),
    "automod": lazy_gettext("AutoMod"),
    "customcmds": lazy_gettext("Commandes personnalisées"),
    "tempvoice": lazy_gettext("Vocaux temporaires"),
    "embeds": lazy_gettext("Constructeur d'embeds"),
    "alerts": lazy_gettext("Alertes Twitch / YouTube / RSS"),
    "giveaways": lazy_gettext("Giveaways"),
    "polls": lazy_gettext("Sondages"),
    "birthdays": lazy_gettext("Anniversaires"),
    "stats": lazy_gettext("Statistiques"),
    "tickets": lazy_gettext("Tickets de support"),
    "general": lazy_gettext("Général / autres"),
}
ALL_EVENTS: dict[str, str] = {**SERVER_EVENTS, **MODULE_EVENTS}


# --- utilitaires ------------------------------------------------------------------
def truncate(text: Any, limit: int) -> str:
    """Coupe proprement un texte à ``limit`` caractères (avec « … »)."""
    text = "" if text is None else str(text)
    if len(text) <= limit:
        return text
    return text[: max(limit - 1, 0)].rstrip() + "…"


def ts(dt: datetime | None, style: str = "f") -> str:
    """Horodatage Discord (<t:…:f>), « inconnu » si absent."""
    if dt is None:
        return _("inconnu")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return f"<t:{int(dt.timestamp())}:{style}>"


def _name(user: Any) -> str:
    if user is None:
        return _("inconnu")
    return str(getattr(user, "name", None) or user)


def _avatar(user: Any) -> str | None:
    av = getattr(user, "display_avatar", None)
    return getattr(av, "url", None) if av is not None else None


def _mention(obj: Any) -> str:
    m = getattr(obj, "mention", None)
    return m if m else f"`{_name(obj)}`"


def user_line(user: Any) -> str:
    """« @mention (nom · id) » pour un utilisateur."""
    if user is None:
        return _("inconnu")
    return f"{_mention(user)} (`{_name(user)}` · `{getattr(user, 'id', '?')}`)"


def _base(title: str, colour: discord.Colour, user: Any = None, description: str | None = None) -> discord.Embed:
    embed = discord.Embed(
        title=truncate(title, TITLE_LIMIT),
        colour=colour,
        description=truncate(description, DESC_LIMIT) if description else None,
        timestamp=datetime.now(timezone.utc),
    )
    if user is not None:
        embed.set_author(name=truncate(_name(user), AUTHOR_LIMIT), icon_url=_avatar(user))
        embed.set_footer(text=_("ID utilisateur : %(id)s", id=getattr(user, "id", "?")))
    return embed


def _field(embed: discord.Embed, name: str, value: Any, inline: bool = True) -> None:
    value = truncate(value, FIELD_LIMIT) if value not in (None, "") else "—"
    embed.add_field(name=truncate(name, 256), value=value, inline=inline)


def _content_block(content: str | None, limit: int) -> str:
    content = (content or "").strip()
    return truncate(content, limit) if content else _("*(aucun texte)*")


def _role_list(roles: Iterable[Any]) -> str:
    items = [_mention(r) for r in roles if not getattr(r, "is_default", lambda: False)()]
    if not items:
        return _("aucun")
    out = ""
    for i, item in enumerate(items):
        piece = item if not out else ", " + item
        if len(out) + len(piece) > FIELD_LIMIT - 20:
            return out + _(" … (+%(n)s)", n=len(items) - i)
        out += piece
    return out


def _channel_type(channel: Any) -> str:
    kind = str(getattr(channel, "type", "") or "")
    return {
        "text": _("Textuel"), "voice": _("Vocal"), "category": _("Catégorie"), "news": _("Annonces"),
        "stage_voice": _("Conférence"), "forum": _("Forum"), "media": _("Média"),
    }.get(kind.split(".")[-1], kind or _("inconnu"))


# --- membres ------------------------------------------------------------------------
def build_member_join_embed(member: Any, member_count: int | None = None,
                            now: datetime | None = None) -> discord.Embed:
    now = now or datetime.now(timezone.utc)
    created = getattr(member, "created_at", None)
    e = _base(_("📥 Arrivée d'un membre"), GREEN, member, _("%(user)s a rejoint le serveur.", user=user_line(member)))
    _field(e, _("Compte créé"), f"{ts(created)} ({ts(created, 'R')})")
    if created is not None:
        c = created if created.tzinfo else created.replace(tzinfo=timezone.utc)
        if now - c < timedelta(days=7):
            _field(e, _("⚠️ Attention"), _("Compte créé il y a moins de 7 jours."))
    if member_count:
        _field(e, _("Membres"), str(member_count))
    if getattr(member, "bot", False):
        _field(e, _("Type"), _("🤖 Bot"))
    return e


def build_member_leave_embed(member: Any, member_count: int | None = None) -> discord.Embed:
    e = _base(_("📤 Départ d'un membre"), RED, member, _("%(user)s a quitté le serveur.", user=user_line(member)))
    joined = getattr(member, "joined_at", None)
    _field(e, _("Arrivé le"), f"{ts(joined)} ({ts(joined, 'R')})" if joined else _("inconnu"))
    _field(e, _("Rôles"), _role_list(getattr(member, "roles", []) or []), inline=False)
    if member_count:
        _field(e, _("Membres restants"), str(member_count))
    return e


def build_member_update_embed(member: Any, before_nick: str | None, after_nick: str | None,
                              added_roles: Iterable[Any] = (), removed_roles: Iterable[Any] = ()
                              ) -> discord.Embed | None:
    """Rôles ajoutés/retirés et changement de pseudo ; None s'il n'y a rien à signaler."""
    added, removed = list(added_roles), list(removed_roles)
    nick_changed = (before_nick or None) != (after_nick or None)
    if not (added or removed or nick_changed):
        return None
    if nick_changed and not (added or removed):
        title = _("✏️ Pseudo modifié")
    elif not nick_changed:
        title = _("🎭 Rôles modifiés")
    else:
        title = _("✏️ Membre modifié")
    e = _base(title, ORANGE, member, user_line(member))
    if nick_changed:
        _field(e, _("Ancien pseudo"), truncate(before_nick or _("*(aucun)*"), FIELD_LIMIT))
        _field(e, _("Nouveau pseudo"), truncate(after_nick or _("*(aucun)*"), FIELD_LIMIT))
    if added:
        _field(e, _("➕ Rôles ajoutés"), _role_list(added), inline=False)
    if removed:
        _field(e, _("➖ Rôles retirés"), _role_list(removed), inline=False)
    return e


# --- messages -----------------------------------------------------------------------
def build_message_delete_embed(message: Any) -> discord.Embed:
    author = getattr(message, "author", None)
    channel = getattr(message, "channel", None)
    header = _("Message de %(user)s supprimé dans %(channel)s.", user=user_line(author), channel=_mention(channel)) + "\n\n" + _("**Contenu :**") + "\n"
    attachments = list(getattr(message, "attachments", []) or [])
    body = _content_block(getattr(message, "content", ""), DESC_LIMIT - len(header) - 10)
    e = _base(_("🗑️ Message supprimé"), RED, author, header + body)
    if attachments:
        _field(e, _("Pièces jointes (%(n)s)", n=len(attachments)),
               "\n".join(f"[{getattr(a, 'filename', _('fichier'))}]({getattr(a, 'url', '')})" for a in attachments),
               inline=False)
    _field(e, _("Envoyé"), ts(getattr(message, "created_at", None)))
    _field(e, _("ID du message"), f"`{getattr(message, 'id', '?')}`")
    _field(e, _("Salon"), f"{_mention(channel)} (`{getattr(channel, 'id', '?')}`)")
    return e


def build_raw_message_delete_embed(message_id: int, channel: Any) -> discord.Embed:
    """Suppression d'un message absent du cache (contenu inconnu)."""
    e = _base(_("🗑️ Message supprimé"), RED, None,
              _("Un message ancien (absent du cache, contenu inconnu) a été supprimé dans %(channel)s.", channel=_mention(channel)))
    _field(e, _("ID du message"), f"`{message_id}`")
    _field(e, _("Salon"), f"{_mention(channel)} (`{getattr(channel, 'id', '?')}`)")
    return e


def build_message_edit_embed(before_content: str | None, after: Any) -> discord.Embed | None:
    """Message modifié ; None si le texte est identique (ex. aperçu de lien qui se charge)."""
    if (before_content or "") == (getattr(after, "content", "") or ""):
        return None
    author = getattr(after, "author", None)
    channel = getattr(after, "channel", None)
    url = getattr(after, "jump_url", None)
    link = " — " + _("[aller au message](%(url)s)", url=url) if url else ""
    e = _base(_("✏️ Message modifié"), ORANGE, author,
              _("Message de %(user)s modifié dans %(channel)s", user=user_line(author), channel=_mention(channel)) + link + ".")
    _field(e, _("Avant"), _content_block(before_content, FIELD_LIMIT), inline=False)
    _field(e, _("Après"), _content_block(getattr(after, "content", ""), FIELD_LIMIT), inline=False)
    _field(e, _("ID du message"), f"`{getattr(after, 'id', '?')}`")
    _field(e, _("Salon"), f"{_mention(channel)} (`{getattr(channel, 'id', '?')}`)")
    return e


# --- vocal --------------------------------------------------------------------------
def build_voice_embed(member: Any, before_channel: Any, after_channel: Any) -> discord.Embed | None:
    """Arrivée, départ ou déplacement vocal ; None si le salon n'a pas changé (micro coupé, etc.)."""
    b_id = getattr(before_channel, "id", None)
    a_id = getattr(after_channel, "id", None)
    if b_id == a_id:
        return None
    if before_channel is None:
        return _base(_("🔊 Connexion vocale"), GREEN, member, _("%(user)s a rejoint %(channel)s.", user=user_line(member), channel=_mention(after_channel)))
    if after_channel is None:
        return _base(_("🔇 Déconnexion vocale"), RED, member, _("%(user)s a quitté %(channel)s.", user=user_line(member), channel=_mention(before_channel)))
    return _base(_("🔀 Déplacement vocal"), ORANGE, member,
                 _("%(user)s est passé de %(before)s à %(after)s.", user=user_line(member),
                   before=_mention(before_channel), after=_mention(after_channel)))


# --- salons, rôles ------------------------------------------------------------------
def build_channel_embed(channel: Any, created: bool) -> discord.Embed:
    name = _name(channel)
    category = getattr(channel, "category", None)
    if created:
        e = _base(_("📁 Salon créé"), GREEN, None, _("Le salon %(channel)s (`%(name)s`) a été créé.", channel=_mention(channel), name=name))
    else:
        e = _base(_("🗑️ Salon supprimé"), RED, None, _("Le salon `#%(name)s` a été supprimé.", name=name))
    _field(e, _("Type"), _channel_type(channel))
    _field(e, _("Catégorie"), _name(category) if category else _("aucune"))
    _field(e, _("ID"), f"`{getattr(channel, 'id', '?')}`")
    return e


def build_role_embed(role: Any, created: bool) -> discord.Embed:
    name = _name(role)
    if created:
        e = _base(_("🎭 Rôle créé"), GREEN, None, _("Le rôle %(role)s (`%(name)s`) a été créé.", role=_mention(role), name=name))
    else:
        e = _base(_("🗑️ Rôle supprimé"), RED, None, _("Le rôle `@%(name)s` a été supprimé.", name=name))
    colour = getattr(role, "colour", None) or getattr(role, "color", None)
    if colour is not None:
        _field(e, _("Couleur"), str(colour))
    _field(e, _("ID"), f"`{getattr(role, 'id', '?')}`")
    return e


# --- bans, invitations --------------------------------------------------------------
def build_ban_embed(user: Any, banned: bool, moderator: Any = None, reason: str | None = None) -> discord.Embed:
    if banned:
        e = _base(_("🔨 Membre banni"), RED, user, _("%(user)s a été banni du serveur.", user=user_line(user)))
    else:
        e = _base(_("🕊️ Membre débanni"), GREEN, user, _("%(user)s a été débanni.", user=user_line(user)))
    if moderator is not None:
        _field(e, _("Par"), user_line(moderator))
    if reason:
        _field(e, _("Raison"), reason, inline=False)
    return e


def build_invite_embed(invite: Any) -> discord.Embed:
    inviter = getattr(invite, "inviter", None)
    channel = getattr(invite, "channel", None)
    code = getattr(invite, "code", "?")
    e = _base(_("🔗 Invitation créée"), BLUE, inviter,
              _("%(user)s a créé l'invitation `%(code)s` pour %(channel)s.", user=user_line(inviter), code=code, channel=_mention(channel)))
    max_uses = getattr(invite, "max_uses", 0) or 0
    max_age = getattr(invite, "max_age", 0) or 0
    _field(e, _("Utilisations max."), str(max_uses) if max_uses else _("illimitées"))
    if max_age:
        hours, rem = divmod(int(max_age), 3600)
        minutes = f"{rem // 60:02d}"
        _field(e, _("Expire après"), _("%(h)s h %(m)s", h=hours, m=minutes) if hours else _("%(m)s min", m=rem // 60))
    else:
        _field(e, _("Expire après"), _("jamais"))
    if getattr(invite, "temporary", False):
        _field(e, _("Adhésion"), _("temporaire"))
    url = getattr(invite, "url", None)
    if url:
        _field(e, _("Lien"), url, inline=False)
    return e


def build_test_embed() -> discord.Embed:
    e = _base(_("🧪 Log de test"), BLUE, None,
              _("Ceci est un message de test envoyé depuis le tableau de bord : le journal fonctionne !"))
    e.set_footer(text=_("DiscordiaBot · module Journal"))
    return e


def summarize(embed: discord.Embed, limit: int = 300) -> str:
    """Résumé texte d'un embed pour l'historique local."""
    parts = [embed.title or "", embed.description or ""]
    text = " — ".join(p for p in parts if p).replace("\n", " ")
    return truncate(text, limit)
