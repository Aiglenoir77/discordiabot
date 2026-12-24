"""Page Membres : liste complète des membres Discord, filtres et expulsion/bannissement sécurisés."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode

import discord
from fastapi import APIRouter, Depends, Request

from discordiabot.i18n import _, lazy_gettext, lazy_pgettext, ngettext
from discordiabot.modules.moderation import logic
from discordiabot.web import auth
from discordiabot.web.deps import flash, form_bool, form_int, get_core, redirect, render, require_login, require_members_access

if TYPE_CHECKING:
    from discordiabot.core import Core

log = logging.getLogger("discordiabot.web.members")

PER_PAGE = 50
ONLINE_STATES = {"online", "idle", "dnd"}
PRESENCE_LABELS: dict[str, tuple[Any, str]] = {
    "online": (lazy_pgettext("presence", "En ligne"), "ok"),
    "idle": (lazy_gettext("Absent"), "info"),
    "dnd": (lazy_gettext("Ne pas déranger"), "error"),
    "offline": (lazy_gettext("Hors ligne"), ""),
}


def _actor_context(user: dict[str, Any], guild: discord.Guild) -> tuple[int, int | None, str, str]:
    """Renvoie (actor_id, actor_top, actor_name, actor_mention) pour les contrôles et journaux."""
    if user.get("method") == "password":
        name = _("Tableau de bord")
        return (guild.owner_id or 0), None, name, name
    uid = int(user["user_id"])
    actor_member = guild.get_member(uid)
    if actor_member is not None:
        return uid, actor_member.top_role.position, str(actor_member), actor_member.mention
    # Membre absent du cache : seul le propriétaire garde la main, sinon blocage de sécurité sur la hiérarchie.
    return uid, -1, str(user.get("username") or uid), f"<@{uid}>"


def _voice_channel(member: discord.Member) -> str:
    voice = getattr(member, "voice", None)
    channel = getattr(voice, "channel", None) if voice is not None else None
    return str(channel.name) if channel is not None else ""


def _is_timed_out(member: discord.Member, now: datetime) -> bool:
    until = getattr(member, "timed_out_until", None)
    return bool(until is not None and until > now)


def _presence_of(member: discord.Member, enabled: bool) -> tuple[str, str, str]:
    if not enabled:
        return "", "", ""
    key = str(getattr(member, "status", "offline"))
    label, cls = PRESENCE_LABELS.get(key, PRESENCE_LABELS["offline"])
    return key, str(label), cls


def _avatar_url(member: discord.Member) -> str:
    try:
        return str(member.display_avatar.url)
    except Exception:
        return ""


def _member_row(
    member: discord.Member,
    *,
    guild: discord.Guild,
    actor_id: int,
    actor_top: int | None,
    bot_top: int | None,
    presence_enabled: bool,
    now: datetime,
) -> dict[str, Any]:
    presence_key, presence_label, presence_cls = _presence_of(member, presence_enabled)
    voice_name = _voice_channel(member)
    timed_out = _is_timed_out(member, now)
    roles = [
        {"id": str(r.id), "name": r.name, "color": str(r.color)}
        for r in sorted(member.roles, key=lambda r: -r.position)
        if not r.is_default()
    ]
    block_reason = logic.check_target(
        actor_id=actor_id,
        target_id=member.id,
        owner_id=guild.owner_id,
        target_is_bot=bool(member.bot),
        actor_top=actor_top,
        target_top=member.top_role.position,
        bot_top=bot_top,
    )
    return {
        "id": str(member.id),
        "display_name": member.display_name,
        "handle": member.name,
        "avatar": _avatar_url(member),
        "is_bot": bool(member.bot),
        "is_owner": guild.owner_id == member.id,
        "is_admin": bool(member.guild_permissions.administrator),
        "presence": presence_key,
        "presence_label": presence_label,
        "presence_cls": presence_cls,
        "voice": voice_name,
        "timed_out": timed_out,
        "timed_out_until": member.timed_out_until if timed_out else None,
        "joined_at": member.joined_at,
        "roles": roles[:3],
        "extra_roles": max(0, len(roles) - 3),
        "can_moderate": block_reason is None,
        "block_reason": block_reason or "",
    }


def build_router(core: "Core") -> APIRouter:
    router = APIRouter(dependencies=[Depends(require_login), Depends(require_members_access)])

    @router.get("/members")
    async def members_page(request: Request, q: str = "", statut: str = "", role: str = "", page: int = 1):
        guild = core.guild() if core.connected else None
        presence_enabled = bool(core.settings.presence_intent)
        valid_statuses = {"voice", "timeout", "humans", "bots"} | ({ "online" } if presence_enabled else set())
        chosen_status = statut if statut in valid_statuses else ""
        query = q.strip()
        role_id = role.strip() if role.strip().isdigit() else ""

        if guild is None:
            return render(
                request, "members.html",
                connected=False, presence_enabled=presence_enabled,
                totals={"total": 0, "online": None, "voice": 0, "bots": 0},
                rows=[], roles=[], total_filtered=0, page=1, pages=1,
                page_url=lambda n: "/members",
                filters={"q": query, "statut": chosen_status, "role": role_id},
                can_kick=False, can_ban=False, dm_default=True, current_url="/members",
            )

        now = datetime.now(timezone.utc)
        all_members = list(guild.members)
        totals = {
            "total": len(all_members),
            "online": sum(1 for m in all_members if str(getattr(m, "status", "")) in ONLINE_STATES) if presence_enabled else None,
            "voice": sum(1 for m in all_members if _voice_channel(m)),
            "bots": sum(1 for m in all_members if m.bot),
        }

        q_low = query.lower()
        filtered: list[discord.Member] = []
        for m in all_members:
            if q_low and not (q_low in m.display_name.lower() or q_low in m.name.lower() or q_low in str(m.id)):
                continue
            if chosen_status == "online" and str(getattr(m, "status", "")) not in ONLINE_STATES:
                continue
            if chosen_status == "voice" and not _voice_channel(m):
                continue
            if chosen_status == "timeout" and not _is_timed_out(m, now):
                continue
            if chosen_status == "humans" and m.bot:
                continue
            if chosen_status == "bots" and not m.bot:
                continue
            if role_id and not any(str(r.id) == role_id for r in m.roles if not r.is_default()):
                continue
            filtered.append(m)

        def _sort_key(m: discord.Member) -> tuple[int, int, str]:
            online_rank = 0 if (presence_enabled and str(getattr(m, "status", "")) in ONLINE_STATES) else 1
            voice_rank = 0 if _voice_channel(m) else 1
            return (online_rank, voice_rank, m.display_name.lower())

        filtered.sort(key=_sort_key)

        total_filtered = len(filtered)
        pages = max(1, -(-total_filtered // PER_PAGE))
        page = min(max(1, page), pages)
        slice_members = filtered[(page - 1) * PER_PAGE : page * PER_PAGE]

        actor_id, actor_top, _actor_name, _actor_mention = _actor_context(request.state.user, guild)
        me = guild.me
        bot_top = me.top_role.position if me is not None else None
        can_kick = bool(me and (me.guild_permissions.administrator or me.guild_permissions.kick_members))
        can_ban = bool(me and (me.guild_permissions.administrator or me.guild_permissions.ban_members))

        rows = [
            _member_row(
                m, guild=guild, actor_id=actor_id, actor_top=actor_top,
                bot_top=bot_top, presence_enabled=presence_enabled, now=now,
            )
            for m in slice_members
        ]

        mod = core.modules.get("moderation")
        dm_default = bool((await mod.get_config()).get("dm_enabled", True)) if mod is not None else True

        def page_url(n: int) -> str:
            params = {k: v for k, v in (("q", query), ("statut", chosen_status), ("role", role_id)) if v}
            if n > 1:
                params["page"] = str(n)
            return "/members" + (f"?{urlencode(params)}" if params else "")

        current_url = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        return render(
            request, "members.html",
            connected=True, presence_enabled=presence_enabled, totals=totals,
            rows=rows, roles=core.roles(), total_filtered=total_filtered,
            page=page, pages=pages, page_url=page_url,
            filters={"q": query, "statut": chosen_status, "role": role_id},
            can_kick=can_kick, can_ban=can_ban, dm_default=dm_default, current_url=current_url,
        )

    async def _moderate(request: Request, user_id: str, action: str):
        form = await request.form()
        nxt = str(form.get("next") or "")
        dest = nxt if auth._safe_next(nxt) else "/members"

        if not user_id.isdigit():
            flash(request, _("Identifiant de membre invalide."), "error")
            return redirect(dest)
        guild = core.guild() if core.connected else None
        if guild is None:
            flash(request, _("Le bot n'est pas connecté à Discord : action impossible."), "error")
            return redirect(dest)
        member = guild.get_member(int(user_id))
        if member is None:
            flash(request, _("Ce membre n'est plus présent sur le serveur."), "error")
            return redirect(dest)

        me = guild.me
        if action == "kick" and not (me and (me.guild_permissions.administrator or me.guild_permissions.kick_members)):
            flash(request, _("Le bot n'a pas la permission Discord d'expulser des membres."), "error")
            return redirect(dest)
        if action == "ban" and not (me and (me.guild_permissions.administrator or me.guild_permissions.ban_members)):
            flash(request, _("Le bot n'a pas la permission Discord de bannir des membres."), "error")
            return redirect(dest)

        actor_id, actor_top, actor_name, actor_mention = _actor_context(request.state.user, guild)
        if err := logic.check_target(
            actor_id=actor_id, target_id=member.id, owner_id=guild.owner_id,
            target_is_bot=bool(member.bot), actor_top=actor_top,
            target_top=member.top_role.position, bot_top=me.top_role.position if me else None,
        ):
            flash(request, err, "error")
            return redirect(dest)

        reason = str(form.get("reason") or "").strip()[:400]
        send_dm = form_bool(form, "send_dm")
        delete_days = max(0, min(7, form_int(form, "delete_days", 0) or 0)) if action == "ban" else 0
        mod = core.modules.get("moderation")

        dm_note = ""
        if send_dm and mod is not None:
            sent = await mod.send_dm(member, server=guild.name, action=action, reason=reason or None, force=True)
            dm_note = " " + (_("MP envoyé.") if sent else _("MP impossible (messages privés fermés ?)."))

        audit_text = logic.audit_reason(actor_name, reason or None)
        try:
            if action == "kick":
                await member.kick(reason=audit_text)
            else:
                await guild.ban(member, reason=audit_text, delete_message_seconds=delete_days * 86400)
        except discord.Forbidden:
            flash(request, _("Discord refuse cette action : vérifiez les permissions et la position du rôle du bot."), "error")
            return redirect(dest)
        except discord.HTTPException as e:
            flash(request, _("Action Discord impossible : %(error)s", error=e.text or str(e)), "error")
            return redirect(dest)

        iid: int | None = None
        if mod is not None:
            mod_id = str(actor_id) if request.state.user.get("method") == "discord" else ""
            iid = await mod.repo.add(
                guild_id=core.settings.guild_id, user_id=str(member.id), user_name=str(member),
                moderator_id=mod_id, moderator_name=actor_name, action=action, reason=reason or None, source="web",
            )
            from discordiabot.modules.moderation.embeds import log_embed

            extra = (
                {lazy_gettext("Messages supprimés"): ngettext("%(n)s dernier jour", "%(n)s derniers jours", delete_days)}
                if delete_days else None
            )
            with mod.server_locale():
                embed = log_embed(
                    action=action, target=f"{member.mention} ({member})",
                    moderator=actor_mention, reason=reason or None, infraction_id=iid, extra=extra, source="web",
                )
            await core.emit_log(embed, "moderation")

        await core.db.audit(f"member_{action}", f"{member} ({member.id})" + (f" : {reason}" if reason else ""))
        if action == "kick":
            msg = _("👢 %(member)s a été expulsé", member=member.display_name)
        else:
            msg = _("🔨 %(member)s a été banni", member=member.display_name)
        if iid is not None:
            msg += f" (n° {iid})"
        flash(request, msg + "." + dm_note)
        return redirect(dest)

    @router.post("/members/{user_id}/kick")
    async def kick_member(request: Request, user_id: str):
        return await _moderate(request, user_id, "kick")

    @router.post("/members/{user_id}/ban")
    async def ban_member(request: Request, user_id: str):
        return await _moderate(request, user_id, "ban")

    return router
