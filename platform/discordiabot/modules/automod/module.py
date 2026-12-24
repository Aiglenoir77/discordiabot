"""Classe du module AutoMod : application des actions décidées par le moteur pur (engine.py)."""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import discord
from discord.ext import commands
from fastapi import APIRouter

from discordiabot.i18n import _, lazy_gettext, ngettext
from discordiabot.home import HomeTask
from discordiabot.modules.base import Module

from . import dictionaries as dico
from . import engine
from .repo import SCHEMA, HitRepo, migrate

log = logging.getLogger("discordiabot.automod")

#: Durée pendant laquelle une même sanction (par membre et par filtre) n'est pas réappliquée.
SANCTION_COOLDOWN = 30
INVITE_CACHE_TTL = 3600
#: messages relevés en 24 h à partir desquels l'accueil en parle (une sanction suffit)
HOME_MIN_HITS = 5
NATIVE_KEYWORD_RULE = lazy_gettext("DiscordiaBot – mots interdits")
NATIVE_MENTION_RULE = lazy_gettext("DiscordiaBot – mentions de masse")
NATIVE_MESSAGE = lazy_gettext("Message bloqué par DiscordiaBot : il contient un terme interdit sur ce serveur.")
SYNC_REASON = lazy_gettext("Synchronisation depuis le tableau de bord DiscordiaBot")
DASHBOARD_REASON = lazy_gettext("Tableau de bord DiscordiaBot")


def _parse_duration(text: str) -> int:
    from discordiabot.modules.moderation.logic import parse_duration

    return parse_duration(text)


class AutomodModule(Module):
    name = "automod"
    bot_permissions = ("manage_messages", "moderate_members", "kick_members", "ban_members")
    member_data = {'automod_hits': ('user_id',)}
    group = "Serveur"  # i18n: ok
    nav_order = 3
    title = lazy_gettext("AutoMod")
    description = lazy_gettext("Auto-modération : dictionnaires d'insultes, de haine et d'arnaques, liens, invitations, "
                               "majuscules, mentions de masse, spam, emojis et pièces jointes.")
    icon = "🤖"
    glyph = "filter"
    enabled_by_default = False
    default_config: dict[str, Any] = engine.default_config()
    schema = SCHEMA

    def __init__(self, core):
        super().__init__(core)
        self.state = engine.AutomodState()
        self._repo: HitRepo | None = None
        #: code d'invitation → (appartient à ce serveur ?, horodatage)
        self._invite_cache: dict[str, tuple[bool, float]] = {}

    # La base peut être remplacée après coup (ex. tests web) : on suit toujours core.db, sans en garder de copie
    # au-delà de l'objet d'accès (recréé si la base change).
    @property
    def repo(self) -> HitRepo:
        if self._repo is None or self._repo.db is not self.core.db:
            self._repo = HitRepo(self.core.db)
        return self._repo

    async def setup(self) -> None:
        await migrate(self.core.db)
        await self.precompile()

    async def precompile(self, cfg: dict[str, Any] | None = None) -> None:
        """Compile les motifs des dictionnaires (au chargement et après chaque enregistrement)."""
        try:
            engine.matcher_for(cfg or await self.settings())
        except Exception:
            log.exception("AutoMod : compilation des dictionnaires")

    # --- points d'extension -----------------------------------------------------------
    def cog(self) -> commands.Cog | None:
        from .cog import AutomodCog

        return AutomodCog(self)

    # --- accueil du tableau de bord ---------------------------------------------------------------
    async def home_tasks(self) -> list[HomeTask]:
        s = await self.repo.summary(1)
        if s["hits"] < HOME_MIN_HITS and not s["sanctions"]:
            return []
        title = (ngettext("AutoMod a supprimé %(n)s message en 24 heures", "AutoMod a supprimé %(n)s messages en 24 heures",
                          s["deleted"]) if s["deleted"] else
                 ngettext("AutoMod a relevé %(n)s message en 24 heures", "AutoMod a relevé %(n)s messages en 24 heures",
                          s["hits"]))
        detail = (ngettext("%(n)s sanction appliquée.", "%(n)s sanctions appliquées.", s["sanctions"]) if s["sanctions"]
                  else _("Aucune sanction appliquée."))
        return [HomeTask(title, detail, "/modules/automod#journal", _("Lire le journal"))]

    def router(self) -> APIRouter | None:
        from .web import build_router

        return build_router(self)

    # --- configuration ------------------------------------------------------------------
    async def settings(self) -> dict[str, Any]:
        """Config complète (fusion profonde avec les valeurs par défaut, filtre par filtre)."""
        row = await self.core.db.get_module_row(self.name)
        return engine.merge_config(row["config"] if row else {})

    # --- invitations de ce serveur --------------------------------------------------------
    async def own_invite_codes(self, guild: Any, codes: list[str]) -> set[str]:
        """Codes (parmi ``codes``) qui pointent vers ce serveur. Résolus auprès de Discord, puis mis en cache."""
        own: set[str] = set()
        vanity = getattr(guild, "vanity_url_code", None)
        now = time.monotonic()
        bot = self.core.bot
        for code in codes:
            if vanity and code.lower() == vanity.lower():
                own.add(code)
                continue
            cached = self._invite_cache.get(code)
            if cached and now - cached[1] < INVITE_CACHE_TTL:
                if cached[0]:
                    own.add(code)
                continue
            if bot is None:
                continue
            is_own = False
            try:
                invite = await bot.fetch_invite(code, with_counts=False)
                is_own = getattr(getattr(invite, "guild", None), "id", None) == getattr(guild, "id", None)
            except discord.NotFound:
                is_own = False
            except Exception:  # réseau, limite de débit… : ne pas mettre en cache
                log.debug("Résolution d'invitation %s impossible", code, exc_info=True)
                continue
            self._invite_cache[code] = (is_own, now)
            if is_own:
                own.add(code)
        return own

    # --- traitement d'un message -----------------------------------------------------------
    async def handle_message(self, message: Any, edited: bool = False) -> list[engine.Violation]:
        """Analyse un message Discord et applique les actions. Ne lève jamais d'exception."""
        try:
            with self.server_locale():  # détections, journal et messages publics : langue du serveur
                return await self._handle(message, edited)
        except Exception:
            log.exception("AutoMod : traitement du message")
            return []

    async def _handle(self, message: Any, edited: bool) -> list[engine.Violation]:
        guild = getattr(message, "guild", None)
        author = getattr(message, "author", None)
        if guild is None or author is None or guild.id != self.core.settings.guild_id:
            return []
        if getattr(author, "bot", False) or getattr(message, "webhook_id", None):
            return []  # les bots sont toujours ignorés
        if not await self.is_enabled():
            return []
        cfg = await self.settings()
        channel = message.channel
        content = message.content or ""
        perms = None
        try:
            perms = channel.permissions_for(author)
        except Exception:
            pass
        can_manage = bool(getattr(perms, "manage_messages", False) or getattr(perms, "administrator", False))
        role_ids = [r.id for r in getattr(author, "roles", []) or []]
        own: set[str] = set()
        inv = cfg["filters"]["invites"]
        if inv.get("enabled") and inv.get("allow_own", True):
            codes = engine.extract_invite_codes(content)
            if codes:
                own = await self.own_invite_codes(guild, codes)
        mentions = len(getattr(message, "raw_mentions", []) or []) + len(getattr(message, "raw_role_mentions", []) or [])
        now = time.monotonic()
        violations = engine.check_message(
            content, len(getattr(message, "attachments", []) or []), mentions, author.id, now, self.state, cfg,
            role_ids=role_ids, channel_id=getattr(channel, "id", None),
            parent_id=getattr(channel, "parent_id", None), can_manage=can_manage, own_invite_codes=own,
            message_id=getattr(message, "id", None), track=not edited,
        )
        if not violations:
            return []
        plan = engine.plan_actions(violations, cfg, _parse_duration, self.state, author.id, now,
                                   SANCTION_COOLDOWN)
        done = await self.apply(message, violations, plan, cfg)
        await self._record(message, violations, done, edited)
        return violations

    # --- application des actions ----------------------------------------------------------
    async def apply(self, message: Any, violations: list[engine.Violation], plan: engine.ActionPlan,
                    cfg: dict[str, Any]) -> list[str]:
        """Exécute le plan. Renvoie la liste lisible des actions réellement effectuées."""
        member, guild, channel = message.author, message.guild, message.channel
        done: list[str] = []
        if plan.delete:
            try:
                await message.delete()
                done.append(_("message supprimé"))
            except discord.NotFound:
                done.append(_("message déjà supprimé"))
            except Exception as e:
                log.warning("AutoMod : suppression impossible (%s)", e)
                done.append(_("suppression impossible"))
            n = await self._delete_related(channel, plan.related)
            if n:
                done.append(ngettext("%(n)s message de la rafale supprimé", "%(n)s messages de la rafale supprimés", n))
        if plan.notify_rules:
            try:
                text = engine.render_notify(cfg.get("notify_template"), member.mention, plan.notify_rules)
                await channel.send(text, delete_after=5,
                                   allowed_mentions=discord.AllowedMentions(users=[member], roles=False,
                                                                            everyone=False))
                done.append(_("averti dans le salon"))
            except Exception as e:
                log.warning("AutoMod : avertissement dans le salon impossible (%s)", e)
        removed = False
        for v in plan.warn:
            note, gone = await self._warn(guild, member, v)
            done.append(note)
            removed = removed or gone
        if plan.kick is not None and not removed:
            done.append(await self.sanction(guild, member, "kick", None, plan.kick))
            removed = True
        if plan.timeout and not removed:
            v = next((x for x in violations if x.filter == plan.timeout_filter), violations[0])
            done.append(await self.sanction(guild, member, "timeout", plan.timeout, v))
        return done

    async def _delete_related(self, channel: Any, related: list[tuple[str, str]]) -> int:
        n = 0
        for cid, mid in related[:50]:
            try:
                ch = channel if str(getattr(channel, "id", "")) == str(cid) else self.core.channel(cid)
                if ch is None:
                    continue
                await ch.get_partial_message(int(mid)).delete()
                n += 1
            except Exception:
                continue
        return n

    def _bot_user(self, guild: Any) -> Any:
        me = getattr(guild, "me", None)
        if me is not None:
            return me
        return self.core.bot.user if self.core.bot else None

    def _moderation(self):
        return self.core.modules.get("moderation")

    async def _moderation_active(self) -> bool:
        mod = self._moderation()
        if mod is None or not hasattr(mod, "repo"):
            return False
        try:
            return await mod.is_enabled()
        except Exception:
            return False

    async def _mod_record(self, guild: Any, member: Any, action: str, reason: str,
                          duration: int | None = None) -> int | None:
        """Inscrit une entrée dans l'historique du module Modération (source « auto ») s'il est actif."""
        if not await self._moderation_active():
            return None
        bot_user = self._bot_user(guild)
        iid = await self._moderation().repo.add(
            guild_id=guild.id, user_id=member.id, user_name=str(member),
            moderator_id=getattr(bot_user, "id", ""), moderator_name=str(bot_user) if bot_user else "AutoMod",
            action=action, reason=reason, duration_seconds=duration, source="auto",
        )
        try:
            from discordiabot.modules.moderation.embeds import log_embed

            await self.core.emit_log(log_embed(
                action=action, target=f"{member.mention} ({member})",
                moderator=f"{getattr(bot_user, 'mention', '')} (AutoMod)", reason=reason, duration=duration,
                infraction_id=iid, source="auto"), "moderation")
        except Exception:
            log.debug("Embed de modération", exc_info=True)
        return iid

    async def warn(self, guild: Any, member: Any, violation: engine.Violation) -> str:
        """Avertissement enregistré via le module Modération puis escalade éventuelle."""
        return (await self._warn(guild, member, violation))[0]

    async def _warn(self, guild: Any, member: Any, violation: engine.Violation) -> tuple[str, bool]:
        """(note lisible, membre retiré du serveur par l'escalade ?)."""
        if not await self._moderation_active():
            return _("avertissement ignoré (module Modération inactif)"), False
        mod = self._moderation()
        reason = self.reason(violation)
        iid = await self._mod_record(guild, member, "warn", reason)
        try:
            await mod.send_dm(member, server=guild.name, action="warn", reason=reason)
        except Exception:
            pass
        note = _("avertissement n° %(n)s", n=iid)
        extra, removed = await self._escalate(guild, member)
        return note + extra, removed

    async def escalate(self, guild: Any, member: Any) -> str:
        """Applique le palier de sanction automatique atteint (même règle que le cog Modération)."""
        return (await self._escalate(guild, member))[0]

    async def _escalate(self, guild: Any, member: Any) -> tuple[str, bool]:
        from discordiabot.modules.moderation import logic as mlogic

        mod = self._moderation()
        count, step = await mod.escalation_for(guild.id, member.id)
        if not step:
            return "", False
        mcfg = await mod.get_config()
        if mlogic.is_exempt([r.id for r in getattr(member, "roles", [])], mcfg.get("exempt_roles")):
            return " ; " + ngettext("palier de %(n)s avertissement atteint mais membre exempté",
                                    "palier de %(n)s avertissements atteint mais membre exempté", count), False
        me = getattr(guild, "me", None)
        if me is not None and member.top_role.position >= me.top_role.position:
            return " ; " + ngettext("palier de %(n)s avertissement atteint mais mon rôle est trop bas",
                                    "palier de %(n)s avertissements atteint mais mon rôle est trop bas", count), False
        action, duration = step["action"], step.get("duration_seconds") or None
        reason = ngettext("Sanction automatique : %(n)s avertissement", "Sanction automatique : %(n)s avertissements",
                          count)
        try:
            await mod.send_dm(member, server=guild.name, action=action, reason=reason, duration=duration)
        except Exception:
            pass
        try:
            if action == "timeout":
                await member.timeout(timedelta(seconds=duration), reason=reason)
            elif action == "kick":
                await member.kick(reason=reason)
            elif action == "ban":
                await guild.ban(member, reason=reason, delete_message_seconds=0)
        except Exception as e:
            log.warning("AutoMod : escalade impossible (%s)", e)
            return " ; " + ngettext("palier de %(n)s avertissement : sanction échouée (%(err)s)",
                                    "palier de %(n)s avertissements : sanction échouée (%(err)s)", count,
                                    err=e.__class__.__name__), False
        await self._mod_record(guild, member, action, reason, duration if action == "timeout" else None)
        label = str(mlogic.ACTION_LABELS[action]).lower()
        if action == "timeout":
            label = _("%(label)s de %(d)s", label=label, d=mlogic.format_duration(duration))
        return " ; " + ngettext("palier de %(n)s avertissement : %(label)s", "palier de %(n)s avertissements : %(label)s",
                                count, label=label), action in ("kick", "ban")

    async def sanction(self, guild: Any, member: Any, action: str, seconds: int | None,
                       violation: engine.Violation) -> str:
        reason = self.reason(violation)
        try:
            if action == "timeout":
                await member.timeout(timedelta(seconds=seconds), reason=reason)
            else:
                if await self._moderation_active():
                    try:
                        await self._moderation().send_dm(member, server=guild.name, action="kick", reason=reason)
                    except Exception:
                        pass
                await member.kick(reason=reason)
        except Exception as e:
            log.warning("AutoMod : %s impossible (%s)", action, e)
            if action == "timeout":
                return _("exclusion impossible (%(err)s)", err=e.__class__.__name__)
            return _("expulsion impossible (%(err)s)", err=e.__class__.__name__)
        await self._mod_record(guild, member, action, reason, seconds if action == "timeout" else None)
        if action == "timeout":
            from discordiabot.modules.moderation.logic import format_duration

            return _("exclusion de %(d)s", d=format_duration(seconds))
        return _("expulsion")

    @staticmethod
    def reason(violation: engine.Violation) -> str:
        return _("AutoMod — %(title)s : %(detail)s", title=violation.title, detail=violation.detail)[:400]

    # --- journal ----------------------------------------------------------------------------
    async def _record(self, message: Any, violations: list[engine.Violation], done: list[str],
                      edited: bool) -> None:
        member, channel = message.author, message.channel
        content = message.content or ""
        actions = ", ".join(done) or _("aucune")
        for v in violations:
            try:
                await self.repo.add(user_id=member.id, user_name=str(member), channel_id=getattr(channel, "id", ""),
                                    filter=v.filter, detail=_("%(detail)s (message modifié)", detail=v.detail) if edited else v.detail,
                                    content=content, actions=actions, category=v.category,
                                    severity=v.severity, term=v.term)
            except Exception:
                log.exception("AutoMod : enregistrement de la détection")
        try:
            await self.core.emit_log(self.log_embed(message, violations, done, edited), "automod")
        except Exception:
            log.exception("AutoMod : journal")

    @staticmethod
    def log_embed(message: Any, violations: list[engine.Violation], done: list[str],
                  edited: bool = False) -> discord.Embed:
        member, channel = message.author, message.channel
        titles = ", ".join(dict.fromkeys(v.title for v in violations))
        worst = max((v.severity for v in violations), default=0)
        color = discord.Color.dark_red() if worst >= 3 or any(v.filter == "scam" for v in violations) \
            else discord.Color.orange()
        embed = discord.Embed(title=_("🤖 AutoMod : %(titles)s", titles=titles)[:256], color=color,
                              timestamp=datetime.now(timezone.utc))
        embed.add_field(name=_("Membre"), value=f"{member.mention} ({member})"[:1024], inline=True)
        embed.add_field(name=_("Salon"), value=getattr(channel, "mention", "—"), inline=True)
        embed.add_field(name=ngettext("Détection", "Détections", len(violations)),
                        value="\n".join(f"• {v.title} — {v.detail}" for v in violations)[:1024], inline=False)
        embed.add_field(name=_("Actions"), value=(", ".join(done) or _("aucune"))[:1024], inline=False)
        content = message.content or ""
        if content:
            embed.add_field(name=_("Message (modifié)") if edited else _("Message"),
                            value=(content[:1000] + ("…" if len(content) > 1000 else "")), inline=False)
        embed.set_footer(text=_("Id membre : %(id)s", id=member.id))
        return embed

    # --- AutoMod natif de Discord ------------------------------------------------------------
    async def _save_native(self, **changes: Any) -> dict[str, Any]:
        cfg = await self.settings()
        cfg["native"].update(changes)
        await self.set_config(cfg)
        return cfg["native"]

    def _server_text(self, text: Any) -> str:
        """Texte envoyé à Discord (raison d'audit…) dans la langue du serveur."""
        with self.server_locale():
            return str(text)

    @staticmethod
    def _objects(ids: list[str], limit: int) -> list[discord.Object]:
        return [discord.Object(id=int(i)) for i in ids if str(i).isdigit()][:limit]

    async def _fetch_rule(self, guild: Any, rule_id: str) -> Any:
        if not rule_id:
            return None
        try:
            return await guild.fetch_automod_rule(int(rule_id))
        except discord.NotFound:
            return None

    async def native_sync(self, guild: Any) -> tuple[bool, str]:
        """Crée ou met à jour la règle native « mots interdits » (et « mentions » si demandée).
        N'est appelée que sur clic d'un administrateur. Renvoie (succès, message)."""
        cfg = await self.settings()
        native, words = cfg["native"], cfg["filters"]["words"]
        keywords = dico.native_keywords(words, cfg.get("disabled_entries"))
        if not keywords:
            return False, _("Aucun terme à synchroniser : activez au moins un dictionnaire ou ajoutez des mots.")
        roles = self._objects(cfg.get("exempt_roles") or [], 20)
        channels = self._objects(cfg.get("exempt_channels") or [], 50)
        trigger = discord.AutoModTrigger(type=discord.AutoModRuleTriggerType.keyword, keyword_filter=keywords,
                                         allow_list=dico.native_allow_list(words))
        with self.server_locale():  # textes visibles sur Discord : langue du serveur
            keyword_name, mention_name = str(NATIVE_KEYWORD_RULE), str(NATIVE_MENTION_RULE)
            blocked_message, reason = str(NATIVE_MESSAGE)[:150], str(SYNC_REASON)
        actions = [discord.AutoModRuleAction(custom_message=blocked_message)]
        try:
            rule = await self._fetch_rule(guild, native.get("keyword_rule_id"))
            if rule is not None:
                rule = await rule.edit(name=keyword_name, trigger=trigger, actions=actions, enabled=True,
                                       exempt_roles=roles, exempt_channels=channels, reason=reason) or rule
            else:
                rule = await guild.create_automod_rule(
                    name=keyword_name, event_type=discord.AutoModRuleEventType.message_send, trigger=trigger,
                    actions=actions, enabled=True, exempt_roles=roles, exempt_channels=channels, reason=reason)
            mention_id = native.get("mention_rule_id") or ""
            mrule = await self._fetch_rule(guild, mention_id)
            if native.get("mention_enabled"):
                mtrigger = discord.AutoModTrigger(type=discord.AutoModRuleTriggerType.mention_spam,
                                                  mention_limit=max(1, min(50, int(native.get("mention_limit") or 8))),
                                                  mention_raid_protection=True)
                if mrule is not None:
                    mrule = await mrule.edit(name=mention_name, trigger=mtrigger, actions=actions,
                                             enabled=True, exempt_roles=roles, exempt_channels=channels,
                                             reason=reason) or mrule
                else:
                    mrule = await guild.create_automod_rule(
                        name=mention_name, event_type=discord.AutoModRuleEventType.message_send,
                        trigger=mtrigger, actions=actions, enabled=True, exempt_roles=roles,
                        exempt_channels=channels, reason=reason)
                mention_id = str(mrule.id)
            elif mrule is not None:
                await mrule.delete(reason=reason)
                mention_id = ""
            else:
                mention_id = ""
        except discord.Forbidden:
            await self._save_native(last_error=_("Permission « Gérer le serveur » manquante pour le bot."))
            return False, _("Discord a refusé : le bot doit avoir la permission « Gérer le serveur ».")
        except discord.HTTPException as e:
            await self._save_native(last_error=str(e)[:200])
            return False, _("Discord a refusé la synchronisation : %(err)s", err=e)[:300]
        from .repo import fmt_ts, utcnow

        await self._save_native(keyword_rule_id=str(rule.id), mention_rule_id=mention_id, enabled=True,
                                keyword_count=len(keywords), synced_at=fmt_ts(utcnow()), last_error="")
        return True, ngettext("Règle native synchronisée : %(n)s mot-clé bloqué avant l'envoi.",
                          "Règle native synchronisée : %(n)s mots-clés bloqués avant l'envoi.", len(keywords))

    async def native_set_enabled(self, guild: Any, enabled: bool) -> tuple[bool, str]:
        cfg = await self.settings()
        native = cfg["native"]
        found = False
        try:
            for key in ("keyword_rule_id", "mention_rule_id"):
                rule = await self._fetch_rule(guild, native.get(key))
                if rule is not None:
                    await rule.edit(enabled=enabled, reason=self._server_text(DASHBOARD_REASON))
                    found = True
        except discord.HTTPException as e:
            return False, _("Discord a refusé la modification : %(err)s", err=e)[:300]
        if not found:
            await self._save_native(keyword_rule_id="", mention_rule_id="", enabled=True)
            return False, _("Aucune règle native trouvée sur Discord : synchronisez d'abord.")
        await self._save_native(enabled=enabled)
        return True, _("Règle native réactivée.") if enabled else _("Règle native désactivée (conservée sur Discord).")

    async def native_delete(self, guild: Any) -> tuple[bool, str]:
        cfg = await self.settings()
        native = cfg["native"]
        try:
            for key in ("keyword_rule_id", "mention_rule_id"):
                rule = await self._fetch_rule(guild, native.get(key))
                if rule is not None:
                    await rule.delete(reason=self._server_text(DASHBOARD_REASON))
        except discord.HTTPException as e:
            return False, _("Discord a refusé la suppression : %(err)s", err=e)[:300]
        await self._save_native(keyword_rule_id="", mention_rule_id="", keyword_count=0, synced_at="",
                                enabled=True, last_error="")
        return True, _("Règles natives supprimées de Discord.")
