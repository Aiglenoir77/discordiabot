"""Page Configuration : état de l'installation et premiers réglages, étape par étape.

Rien de secret n'est lu ni affiché : les valeurs sensibles restent dans ``.env``, la page dit seulement si elles sont
renseignées. Les contrôles servent aussi à ``/auth/discord``, pour expliquer un mauvais réglage avant l'écran d'erreur
« redirect_uri » de Discord.
"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode, urlparse

import discord
from fastapi import APIRouter, Depends, Request

from discordiabot.i18n import _, lazy_gettext, ngettext
from discordiabot.web import auth, security

if TYPE_CHECKING:
    from discordiabot.core import Core

log = logging.getLogger("discordiabot.web.setup")

DONE_KEY = "setup_done"
PORTAL = "https://discord.com/developers/applications"
LOGS = "logs"
#: utiles à tous les modules ; chaque module ajoute les siennes (``Module.bot_permissions``)
BASE_PERMISSIONS = ("view_channel", "send_messages", "embed_links", "read_message_history")
#: noms affichés par Discord dans les paramètres d'un rôle
PERMISSION_LABELS: dict[str, Any] = {
    "view_channel": lazy_gettext("Voir les salons"),
    "send_messages": lazy_gettext("Envoyer des messages"),
    "embed_links": lazy_gettext("Intégrer des liens"),
    "read_message_history": lazy_gettext("Voir les anciens messages"),
    "manage_messages": lazy_gettext("Gérer les messages"),
    "moderate_members": lazy_gettext("Exclure temporairement des membres"),
    "kick_members": lazy_gettext("Expulser des membres"),
    "ban_members": lazy_gettext("Bannir des membres"),
    "manage_roles": lazy_gettext("Gérer les rôles"),
    "manage_channels": lazy_gettext("Gérer les salons"),
    "view_audit_log": lazy_gettext("Voir les logs du serveur"),
    "connect": lazy_gettext("Se connecter (vocal)"),
    "speak": lazy_gettext("Parler (vocal)"),
    "move_members": lazy_gettext("Déplacer des membres"),
    "add_reactions": lazy_gettext("Ajouter des réactions"),
    "create_public_threads": lazy_gettext("Créer des fils publics"),
}
_RANK = {"off": 0, "ok": 1, "warn": 2, "error": 3}


@dataclass
class Row:
    """Un contrôle : ``state`` vaut ok, warn, error ou off (sans incidence)."""

    state: str
    title: str
    text: str = ""
    href: str = ""
    action: str = ""


@dataclass
class Step:
    key: str
    title: str
    hint: str
    rows: list[Row] = field(default_factory=list)
    optional: bool = False

    @property
    def state(self) -> str:
        return max((r.state for r in self.rows), key=_RANK.__getitem__, default="off")

    @property
    def ready(self) -> bool:
        return self.state in ("ok", "off")


# --- adresses -------------------------------------------------------------------------------
def _netloc(url: str) -> str:
    """Hôte et port, sans le port par défaut du protocole."""
    parts = urlparse(url)
    host = parts.netloc.rpartition("@")[2].lower()
    default = {"http": ":80", "https": ":443"}.get(parts.scheme, "")
    return host.removesuffix(default) if default else host


def browser_origin(core: "Core", request: Request) -> str:
    """Adresse utilisée par le navigateur, telle que le bot la voit."""
    scheme = "https" if security.is_https(request.scope, core.settings.trusted_proxy) else "http"
    return f"{scheme}://{request.headers.get('host') or request.url.netloc}".lower()


def _loopback(url: str) -> bool:
    host = urlparse(url).hostname or ""
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


def same_host(core: "Core", request: Request) -> bool:
    return _netloc(browser_origin(core, request)) == _netloc(core.settings.public_url)


async def declared_redirects(core: "Core") -> list[str] | None:
    """Adresses de retour déclarées dans le portail Discord ; None si on ne peut pas le savoir (bot hors ligne,
    autre application, Discord muet). Réponse gardée une minute, dix secondes si l'adresse attendue y manque."""
    bot = core.bot
    if not core.connected or str(getattr(bot, "application_id", "")) != core.settings.discord_client_id:
        return None
    known = getattr(core, "_declared_redirects", None)
    if known and known[0] > time.monotonic():
        return known[1]
    try:
        data = await asyncio.wait_for(bot.http.application_info(), timeout=4)
    except (discord.HTTPException, OSError, asyncio.TimeoutError):
        log.warning("Adresses de retour Discord illisibles pour le moment")
        return None
    uris = data.get("redirect_uris")
    if uris is not None:
        core._declared_redirects = (time.monotonic() + (60 if core.settings.oauth_redirect_uri in uris else 10), uris)
    return uris


async def login_problem(core: "Core", request: Request) -> str | None:
    """Raison pour laquelle la connexion avec Discord échouerait à coup sûr, sinon None."""
    settings = core.settings
    if _loopback(settings.public_url) and not _loopback(browser_origin(core, request)):
        return _("La connexion avec Discord n'est pas prête : PUBLIC_URL vaut %(url)s, une adresse qui ne fonctionne que "
                 "sur la machine du bot. Mettez PUBLIC_URL=%(here)s dans .env, puis redémarrez le bot.",
                 url=settings.public_url, here=browser_origin(core, request))
    declared = await declared_redirects(core)
    if declared and settings.oauth_redirect_uri not in declared:
        return _("La connexion avec Discord n'est pas prête : ajoutez l'adresse %(uri)s dans le portail développeur "
                 "Discord (OAuth2, Redirects), puis enregistrez.", uri=settings.oauth_redirect_uri)
    return None


# --- contrôles ------------------------------------------------------------------------------
async def needed_permissions(core: "Core") -> list[str]:
    enabled = await core.db.enabled_modules()
    names = list(BASE_PERMISSIONS)
    for module in core.modules.values():
        if module.name in enabled:
            names += [p for p in module.bot_permissions if p in discord.Permissions.VALID_FLAGS]
    return list(dict.fromkeys(names))


def invite_url(core: "Core", names: list[str]) -> str:
    """Lien d'invitation du bot, limité à son serveur ; les permissions déjà données sont conservées."""
    app_id = getattr(core.bot, "application_id", None) or core.settings.discord_client_id
    if not app_id:
        return ""
    wanted = discord.Permissions(**{n: True for n in names})
    me = getattr(core.guild(), "me", None)
    if me is not None:
        wanted |= me.guild_permissions
    return "https://discord.com/oauth2/authorize?" + urlencode({
        "client_id": app_id, "scope": "bot applications.commands", "permissions": wanted.value,
        "guild_id": core.settings.guild_id, "disable_guild_select": "true"})


async def bot_rows(core: "Core") -> list[Row]:
    title = _("Présence sur le serveur")
    portal = (PORTAL, _("Ouvrir le portail"))
    if not core.connected:
        if not core.settings.token:
            return [Row("error", title, _("DISCORD_TOKEN est vide dans .env : le bot ne peut pas démarrer."), *portal)]
        if core.bot_error == "token":
            return [Row("error", title, _("Discord refuse le jeton du bot. Générez-en un nouveau (rubrique Bot du portail), "
                                          "mettez-le dans DISCORD_TOKEN, puis redémarrez le bot."), *portal)]
        if core.bot_error == "intents":
            msg = (_("Activez Server Members Intent, Message Content Intent et Presence Intent (rubrique Bot du portail, "
                     "ou mettez PRESENCE_INTENT=0), puis redémarrez le bot.")
                   if core.settings.presence_intent else
                   _("Activez Server Members Intent et Message Content Intent (rubrique Bot du portail), puis redémarrez le bot."))
            return [Row("error", title, msg, *portal)]
        return [Row("error", title, _("Le bot n'est pas connecté à Discord. Rechargez cette page dans une minute ; si rien ne "
                                      "change, consultez son journal de démarrage."))]
    names = await needed_permissions(core)
    guild = core.guild()
    if guild is None:
        return [Row("error", title, _("Le bot est connecté, mais absent du serveur %(id)s indiqué dans GUILD_ID.",
                                      id=core.settings.guild_id), invite_url(core, names), _("Inviter le bot"))]
    rows = [Row("ok", title, _("Connecté au serveur %(server)s.", server=guild.name))]
    me = guild.me
    if me is None:
        return rows
    have = me.guild_permissions
    missing = [] if have.administrator else [n for n in names if not getattr(have, n)]
    if missing:
        labels = ", ".join(str(PERMISSION_LABELS.get(n, n)) for n in missing)
        rows.append(Row("warn", _("Permissions du bot"), _("Il manque, pour vos extensions actives : %(list)s.", list=labels),
                        invite_url(core, names), _("Corriger sur Discord")))
    else:
        rows.append(Row("ok", _("Permissions du bot"), _("Le bot a les permissions demandées par vos extensions actives.")))
    roles = [r for r in guild.roles if not r.is_default() and not r.managed]
    above = [r for r in roles if r.position >= me.top_role.position]
    if roles and len(above) == len(roles):
        rows.append(Row("warn", _("Position de son rôle"), _("Le rôle du bot est tout en bas : il ne peut donner aucun rôle. Montez-le "
                                                              "dans Paramètres du serveur, Rôles.")))
    elif roles:
        rows.append(Row("ok", _("Position de son rôle"), _("Le bot peut gérer %(n)s rôles sur %(total)s, ceux placés sous le sien.",
                                                            n=len(roles) - len(above), total=len(roles))))
    if core.settings.presence_intent:
        rows.append(Row("ok", _("Statut en ligne (Presence Intent)"),
                        _("Activé : le statut en ligne des membres est visible dans Membres.")))
    return rows


async def login_rows(core: "Core", request: Request, probe: bool) -> list[Row]:
    s, rows = core.settings, []
    here = browser_origin(core, request)
    if s.oauth_enabled:
        rows.append(Row("ok", _("Compte Discord"), _("Votre équipe se connecte avec son compte Discord.")))
        if not same_host(core, request):
            rows.append(Row("warn", _("Adresse du tableau de bord"),
                            _("Vous utilisez %(here)s, mais PUBLIC_URL vaut %(url)s : Discord renvoie toujours vers cette seconde "
                              "adresse. Gardez celle que vous ouvrez vraiment.", here=here, url=s.public_url)))
        elif s.public_url.startswith("https://") and here.startswith("http://"):
            rows.append(Row("warn", _("Adresse du tableau de bord"),
                            _("L'adresse est la bonne, mais le bot ne reconnaît pas votre reverse proxy : ajoutez "
                              "TRUSTED_PROXY=%(ip)s dans .env.", ip=request.client.host if request.client else "?")))
        else:
            rows.append(Row("ok", _("Adresse du tableau de bord"), s.public_url))
        if probe:
            declared = await declared_redirects(core)
            title = _("Adresse de retour chez Discord")
            if declared is None:
                rows.append(Row("off", title, _("Vérification impossible pour le moment. L'adresse ci-dessous doit figurer dans "
                                                "OAuth2, Redirects."), PORTAL, _("Ouvrir le portail")))
            elif s.oauth_redirect_uri in declared:
                rows.append(Row("ok", title, _("Déclarée dans le portail développeur.")))
            else:
                rows.append(Row("error", title, _("Discord ne la connaît pas : la connexion affichera « redirect_uri ». Ajoutez "
                                                  "l'adresse ci-dessous dans OAuth2, Redirects."), PORTAL, _("Ouvrir le portail")))
    else:
        rows.append(Row("off", _("Compte Discord"), _("Facultatif, mais pratique : chacun se connecte avec son compte, sans mot de "
                                                      "passe partagé.")))
    title = _("Mot de passe de secours")
    if s.password_enabled and s.password_weak:
        rows.append(Row("warn", title, _("Trop court ou trop simple : mettez au moins 12 caractères dans DASHBOARD_PASSWORD.")))
    elif s.password_enabled:
        rows.append(Row("ok", title, _("Actif : il ouvre le tableau de bord même si Discord est en panne.")))
    else:
        rows.append(Row("off", title, _("Désactivé : seule la connexion avec Discord fonctionne.")))
    return rows


async def log_row(core: "Core") -> Row | None:
    logs = core.modules.get(LOGS)
    if logs is None:
        return None
    title = _("Journal du serveur")
    channel_id = (await logs.get_config()).get("channel_id")
    if not await logs.is_enabled() or not channel_id:
        return Row("warn", title, _("Choisissez un salon réservé à l'équipe : le bot y note arrivées, sanctions et erreurs."))
    guild = core.guild()
    if guild is None or guild.me is None:
        return Row("ok", title, _("Salon choisi."))
    channel = guild.get_channel(int(channel_id))
    if channel is None:
        return Row("error", title, _("Le salon choisi n'existe plus."))
    perms = channel.permissions_for(guild.me)
    if not (perms.view_channel and perms.send_messages and perms.embed_links):
        return Row("error", title, _("Le bot ne peut pas écrire dans #%(channel)s : autorisez son rôle dans les permissions de "
                                     "ce salon.", channel=channel.name))
    return Row("ok", title, _("Les événements sont notés dans #%(channel)s.", channel=channel.name))


async def steps(core: "Core", request: Request, probe: bool = False) -> list[Step]:
    """Étapes et contrôles. ``probe`` interroge en plus Discord sur l'adresse de retour déclarée."""
    active = len(await core.db.enabled_modules() & set(core.modules))
    rules = len(await auth.list_rules(core))
    journal = await log_row(core)
    return [
        Step("bot", _("Le bot sur Discord"), _("Il doit être présent, avec les bons droits."), await bot_rows(core)),
        Step("login", _("Connexion au tableau de bord"), _("Comment vous et votre équipe ouvrez cette page."),
             await login_rows(core, request, probe)),
        Step("basics", _("Votre communauté"), _("Son nom, sa langue et son journal."), [journal] if journal else []),
        Step("extensions", _("Extensions"), _("Activez-les une par une, selon les besoins de votre serveur."), [
            Row("ok" if active else "warn", _("Extensions actives"),
                ngettext("%(n)s extension active.", "%(n)s extensions actives.", active) if active
                else _("Aucune pour le moment."), "/extensions", _("Choisir"))]),
        Step("team", _("Votre équipe"), _("Le propriétaire et les administrateurs ont déjà tous les droits."), [
            Row("ok" if rules else "off", _("Accès du staff"),
                ngettext("%(n)s accès défini.", "%(n)s accès définis.", rules) if rules
                else _("Donnez à vos modérateurs les seules extensions dont ils ont besoin."), "/access", _("Régler"))], optional=True),
    ]


async def pending(core: "Core", request: Request) -> list[Step] | None:
    """Étapes à montrer sur l'accueil ; None quand c'est terminé. Une installation complète est classée d'elle-même."""
    await auth.ensure_schema(core.db)
    if await auth.get_meta(core.db, DONE_KEY):
        return None
    todo = [s for s in await steps(core, request) if not s.optional]
    if all(s.ready for s in todo):
        await auth.set_meta(core.db, DONE_KEY, "1")
        return None
    return todo


# --- routes ---------------------------------------------------------------------------------
def build_router() -> APIRouter:
    from discordiabot.web.deps import flash, form_bool, get_core, redirect, render, require_login, require_manager

    router = APIRouter(prefix="/setup", dependencies=[Depends(require_login), Depends(require_manager)])

    @router.get("")
    async def page(request: Request):
        core = get_core(request)
        logs = core.modules.get(LOGS)
        here = browser_origin(core, request)
        return render(request, "setup.html", steps=await steps(core, request, probe=True), has_logs=logs is not None,
                      log_channel=str((await logs.get_config()).get("channel_id") or "") if logs else "",
                      log_enabled=await logs.is_enabled() if logs else False, channels=core.text_channels(),
                      portal=PORTAL, here=here, done=await auth.get_meta(core.db, DONE_KEY))

    @router.post("/basics")
    async def basics(request: Request):
        core = get_core(request)
        form = await request.form()
        chosen = await core.set_locale(str(form.get("locale") or ""))
        if chosen is None:
            flash(request, _("Langue inconnue."), "error")
            return redirect("/setup#basics")
        if "community_name" in form:
            await core.set_community_name(str(form.get("community_name") or ""))
        details, logs = f"nom {core.community_name}, langue {chosen}", core.modules.get(LOGS)
        if logs is not None:
            enabled, channel = form_bool(form, "log_enabled"), str(form.get("log_channel") or "").strip()
            known = {c["id"] for c in core.text_channels()}
            if channel and (not channel.isdigit() or len(channel) > 22 or (known and channel not in known)):
                flash(request, _("Salon inconnu."), "error")
                return redirect("/setup#basics")
            if enabled and not channel:
                flash(request, _("Choisissez un salon pour activer le journal."), "error")
                return redirect("/setup#basics")
            await logs.update_config(channel_id=channel)
            await core.db.set_module_enabled(LOGS, enabled)
            details += f", journal {'actif' if enabled else 'coupé'}"
        await core.db.audit("setup_basics", details)
        flash(request, _("Réglages enregistrés."))
        return redirect("/setup#basics")

    @router.post("/done")
    async def finish(request: Request):
        core = get_core(request)
        await auth.set_meta(core.db, DONE_KEY, "1")
        await core.db.audit("setup_done", "")
        return redirect("/")

    return router


__all__ = ["browser_origin", "build_router", "login_problem", "pending", "same_host", "steps"]
