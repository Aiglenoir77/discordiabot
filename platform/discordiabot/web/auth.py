"""Connexion au tableau de bord avec Discord (OAuth2), droits par module et journal d'audit.

- Mot de passe (DASHBOARD_PASSWORD) : accès de secours « propriétaire », tous les droits.
- Discord : flux « authorization code », scopes identify + guilds.members.read. Le jeton d'accès ne sert que dans
  le callback ; la session ne garde que l'identité et les rôles (relus toutes les 10 min via le bot s'il est en ligne).
- Droits : propriétaire du serveur et membres Administrateur → tout ; sinon table web_permissions
  (rôle ou membre → liste de modules, ou « * »).
"""
from __future__ import annotations

import hmac
import json
import logging
import re
import secrets
import time
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode

import aiohttp
from fastapi import APIRouter, Depends, Request
from starlette.middleware.base import BaseHTTPMiddleware
from discordiabot import i18n
from discordiabot.i18n import _
from discordiabot.instance import instance_id

if TYPE_CHECKING:
    from discordiabot.core import Core
    from discordiabot.db import Database

log = logging.getLogger("discordiabot.web.auth")

API = "https://discord.com/api/v10"
AUTHORIZE_URL = "https://discord.com/oauth2/authorize"
SCOPES = "identify guilds.members.read"
RECHECK_SECONDS = 600
ALL = "*"

#: Préréglage optionnel pour un rôle Modérateur (sélectionné dans le tableau de bord)
PRESET_ROLE_ID = instance_id("MODERATOR_ROLE_ID")
PRESET_LABEL = "Modérateur"
PRESET_MODULES = ["moderation", "automod", "logs", "tickets", "giveaways", "polls", "sessions"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS web_permissions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT NOT NULL CHECK (kind IN ('role', 'user')),
    target_id  TEXT NOT NULL,
    label      TEXT NOT NULL DEFAULT '',
    modules    TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (kind, target_id)
);
CREATE TABLE IF NOT EXISTS web_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

_MODULE_RE = re.compile(r"^/modules/([^/]+)")
_NAME_RE = re.compile(r"^[a-z0-9_]{1,40}$")


# --- schéma ------------------------------------------------------------------------------
async def ensure_schema(db: "Database") -> None:
    """Crée les tables du socle web (une fois par connexion) et pose le préréglage modérateur."""
    if getattr(db, "_web_auth_ready", None) is db.conn:
        return
    from discordiabot.web import logins
    await db.executescript(SCHEMA + logins.SCHEMA)
    cols = {c["name"] for c in await db.fetchall("PRAGMA table_info(dashboard_audit)")}
    if "actor" not in cols:
        await db.execute("ALTER TABLE dashboard_audit ADD COLUMN actor TEXT NOT NULL DEFAULT ''")
    if "actor_id" not in cols:
        await db.execute("ALTER TABLE dashboard_audit ADD COLUMN actor_id TEXT NOT NULL DEFAULT ''")
    if await get_meta(db, "permissions_seeded") is None:
        if PRESET_ROLE_ID:
            await db.execute(
                "INSERT OR IGNORE INTO web_permissions(kind, target_id, label, modules) VALUES ('role', ?, ?, ?)",
                (PRESET_ROLE_ID, PRESET_LABEL, json.dumps(PRESET_MODULES)),
            )
        await set_meta(db, "permissions_seeded", "1")
    # INSERT OR IGNORE : une seule reprise, même si deux requêtes arrivent ensemble au premier démarrage.
    if await db.execute_count("INSERT OR IGNORE INTO web_meta(key, value) VALUES ('logins_adopted', '1')"):
        await logins.adopt_audit(db)
    db._web_auth_ready = db.conn


async def get_meta(db: "Database", key: str) -> str | None:
    row = await db.fetchone("SELECT value FROM web_meta WHERE key = ?", (key,))
    return row["value"] if row else None


async def set_meta(db: "Database", key: str, value: str) -> None:
    await db.execute(
        "INSERT INTO web_meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


# --- OAuth2 Discord ------------------------------------------------------------------------
class OAuthError(Exception):
    """Discord a refusé ou n'a pas répondu (message en français, affichable)."""


class DiscordOAuth:
    """Appels HTTP vers Discord (remplaçable par un faux dans les tests : app.state.oauth)."""

    def __init__(self, client_id: str | None, client_secret: str | None, redirect_uri: str):
        self.client_id = client_id or ""
        self.client_secret = client_secret or ""
        self.redirect_uri = redirect_uri

    def authorize_url(self, state: str) -> str:
        return AUTHORIZE_URL + "?" + urlencode({
            "response_type": "code",
            "client_id": self.client_id,
            "scope": SCOPES,
            "state": state,
            "redirect_uri": self.redirect_uri,
            "prompt": "none",
        })

    @staticmethod
    def _session() -> aiohttp.ClientSession:
        return aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=10),
            headers={"User-Agent": "RbotDashboard (local, 1.0)", "Accept": "application/json"},
        )

    async def exchange_code(self, code: str) -> str:
        """Échange le code contre un jeton d'accès (gardé en mémoire le temps du callback seulement)."""
        data = {"grant_type": "authorization_code", "code": code, "redirect_uri": self.redirect_uri}
        try:
            async with self._session() as s:
                async with s.post(f"{API}/oauth2/token", data=data,
                                  auth=aiohttp.BasicAuth(self.client_id, self.client_secret)) as r:
                    if r.status != 200:
                        raise OAuthError(_("Discord a refusé le code de connexion (HTTP %(status)s).", status=r.status))
                    payload = await r.json()
        except aiohttp.ClientError as exc:
            raise OAuthError(_("Discord ne répond pas : réessayez dans un instant.")) from exc
        token = payload.get("access_token")
        if not token:
            raise OAuthError(_("Réponse de Discord inattendue (pas de jeton)."))
        return token

    async def _get(self, token: str, path: str) -> tuple[int, Any]:
        try:
            async with self._session() as s:
                async with s.get(f"{API}{path}", headers={"Authorization": f"Bearer {token}"}) as r:
                    body = await r.json() if r.status == 200 else None
                    return r.status, body
        except aiohttp.ClientError as exc:
            raise OAuthError(_("Discord ne répond pas : réessayez dans un instant.")) from exc

    async def fetch_user(self, token: str) -> dict:
        status, body = await self._get(token, "/users/@me")
        if status != 200 or not body:
            raise OAuthError(_("Impossible de lire votre profil Discord (HTTP %(status)s).", status=status))
        return body

    async def fetch_member(self, token: str, guild_id: int) -> dict | None:
        """Membre du serveur (rôles), None si l'utilisateur n'en fait pas partie."""
        status, body = await self._get(token, f"/users/@me/guilds/{guild_id}/member")
        if status == 404:
            return None
        if status != 200 or body is None:
            raise OAuthError(_("Impossible de lire vos rôles sur le serveur (HTTP %(status)s).", status=status))
        return body


# --- identité --------------------------------------------------------------------------------
def avatar_url(user_id: str, avatar: str | None) -> str | None:
    if not avatar:
        return None
    ext = "gif" if avatar.startswith("a_") else "png"
    return f"https://cdn.discordapp.com/avatars/{user_id}/{avatar}.{ext}?size=64"


def password_identity() -> dict:
    return {
        "method": "password", "user_id": None, "username": "Propriétaire", "avatar": None,
        "roles": [], "is_owner": True, "is_admin": True, "checked_at": time.time(),
    }


async def guild_facts(core: "Core") -> tuple[str | None, set[str]]:
    """(id du propriétaire, rôles Administrateur) : lus sur le bot s'il est en ligne, sinon dernier état connu."""
    guild = core.guild()
    if guild is not None:
        owner = str(guild.owner_id) if guild.owner_id else None
        admin_roles = sorted(str(r.id) for r in guild.roles if r.permissions.administrator)
        await set_meta(core.db, "guild_facts", json.dumps({"owner_id": owner, "admin_roles": admin_roles}))
        return owner, set(admin_roles)
    raw = await get_meta(core.db, "guild_facts")
    if not raw:
        return None, set()
    data = json.loads(raw)
    return data.get("owner_id"), set(data.get("admin_roles") or [])


async def build_identity(core: "Core", user: dict, member: dict) -> dict:
    """Identité de session à partir des réponses Discord (/users/@me et membre du serveur)."""
    await ensure_schema(core.db)
    uid = str(user["id"])
    roles = [str(r) for r in member.get("roles") or []]
    owner_id, admin_roles = await guild_facts(core)
    is_owner = owner_id == uid
    is_admin = is_owner or bool(admin_roles & set(roles))
    guild = core.guild()
    if guild is not None:
        live = guild.get_member(int(uid))
        if live is not None:
            is_admin = is_owner or live.guild_permissions.administrator
    name = member.get("nick") or user.get("global_name") or user.get("username") or uid
    return {
        "method": "discord", "user_id": uid, "username": name, "handle": user.get("username") or "",
        "avatar": avatar_url(uid, user.get("avatar")), "roles": roles,
        "is_owner": is_owner, "is_admin": is_admin, "checked_at": time.time(),
    }


def is_manager(user: dict | None) -> bool:
    """Propriétaire (ou mot de passe) et administrateurs : tout, y compris la page Accès."""
    return bool(user and (user.get("is_owner") or user.get("is_admin")))


def role_label(user: dict | None) -> str:
    if not user:
        return ""
    if user.get("method") == "password":
        return _("Mot de passe de secours")
    if user.get("is_owner"):
        return _("Propriétaire du serveur")
    if user.get("is_admin"):
        return _("Administrateur")
    return _("Staff")


def actor_of(user: dict | None) -> tuple[str, str]:
    """(libellé, id) pour le journal d'audit."""
    if not user:
        return "", ""
    if user.get("method") == "password":
        return "mot de passe", ""
    return str(user.get("username") or user.get("user_id")), str(user.get("user_id") or "")


def session_user(session: dict) -> dict | None:
    user = session.get("user")
    if user:
        return user
    if session.get("auth"):  # session ouverte avant l'arrivée de la connexion Discord : mot de passe
        return password_identity()
    return None


async def current_user(request: Request) -> dict | None:
    """Utilisateur connecté ; ses rôles sont re-vérifiés toutes les 10 min via le bot s'il est en ligne."""
    session = request.session
    user = session_user(session)
    if user is None:
        return None
    if user.get("method") == "discord" and time.time() - float(user.get("checked_at") or 0) > RECHECK_SECONDS:
        core = request.app.state.core
        guild = core.guild()
        if guild is not None:  # sinon : dernier état connu
            member = guild.get_member(int(user["user_id"]))
            if member is None:
                session.clear()
                return None
            owner_id, _admin_ids = await guild_facts(core)
            user = {
                **user,
                "roles": [str(r.id) for r in member.roles if not r.is_default()],
                "is_owner": owner_id == str(member.id),
                "is_admin": owner_id == str(member.id) or member.guild_permissions.administrator,
                "username": member.display_name,
                "checked_at": time.time(),
            }
            session["user"] = user
    return user


# --- droits ----------------------------------------------------------------------------------
def _decode_modules(raw: str) -> list[str]:
    try:
        value = json.loads(raw or "[]")
    except ValueError:
        return []
    if value == ALL:
        return [ALL]
    return [str(v) for v in value] if isinstance(value, list) else []


async def allowed_modules(core: "Core", user: dict | None) -> set[str]:
    """Noms des modules installés que l'utilisateur peut ouvrir."""
    installed = set(core.modules)
    if not user:
        return set()
    if is_manager(user):
        return installed
    await ensure_schema(core.db)
    targets = [("role", r) for r in user.get("roles") or []]
    if user.get("user_id"):
        targets.append(("user", str(user["user_id"])))
    if not targets:
        return set()
    clause = " OR ".join("(kind = ? AND target_id = ?)" for _target in targets)
    params = tuple(v for t in targets for v in t)
    rows = await core.db.fetchall(f"SELECT modules FROM web_permissions WHERE {clause}", params)
    granted: set[str] = set()
    for row in rows:
        mods = _decode_modules(row["modules"])
        if ALL in mods:
            return installed
        granted.update(mods)
    return granted & installed


def module_of_path(path: str) -> str | None:
    m = _MODULE_RE.match(path)
    return m.group(1) if m else None


async def list_rules(core: "Core") -> list[dict]:
    await ensure_schema(core.db)
    rows = await core.db.fetchall("SELECT * FROM web_permissions ORDER BY kind, label, id")
    for row in rows:
        row["modules"] = _decode_modules(row["modules"])
    return rows


async def upsert_rule(core: "Core", kind: str, target_id: str, label: str, modules: list[str]) -> None:
    await ensure_schema(core.db)
    value = json.dumps(ALL if ALL in modules else sorted(set(modules)))
    await core.db.execute(
        "INSERT INTO web_permissions(kind, target_id, label, modules) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(kind, target_id) DO UPDATE SET label = excluded.label, modules = excluded.modules, "
        "updated_at = datetime('now')",
        (kind, target_id, label, value),
    )


# --- journal d'audit -------------------------------------------------------------------------
async def audit(core: "Core", action: str, details: str = "", user: dict | None = None,
                actor: str | None = None) -> None:
    await ensure_schema(core.db)
    label, actor_id = actor_of(user)
    await core.db.execute(
        "INSERT INTO dashboard_audit(action, details, actor, actor_id) VALUES (?, ?, ?, ?)",
        (action, details, actor or label or "anonyme", actor_id),
    )


async def recent_audit(core: "Core", limit: int = 100) -> list[dict]:
    await ensure_schema(core.db)
    return await core.db.fetchall("SELECT * FROM dashboard_audit ORDER BY id DESC LIMIT ?", (limit,))


class AuditMiddleware(BaseHTTPMiddleware):
    """Note l'auteur de chaque action POST : complète les lignes d'audit écrites par la route,
    ou en ajoute une (méthode + chemin) si la route n'en a écrit aucune."""

    async def dispatch(self, request: Request, call_next):
        core = request.app.state.core
        if request.method not in ("POST", "PUT", "PATCH", "DELETE") or core.db.conn is None:
            return await call_next(request)
        before = session_user(request.session)
        try:
            await ensure_schema(core.db)
            row = await core.db.fetchone("SELECT COALESCE(MAX(id), 0) AS m FROM dashboard_audit")
            start = row["m"] if row else 0
        except Exception:
            log.exception("audit : lecture")
            return await call_next(request)
        response = await call_next(request)
        try:
            if core.db.conn is None:
                return response
            user = session_user(request.session) or before
            label, actor_id = actor_of(user)
            label = label or "anonyme"
            row = await core.db.fetchone("SELECT COUNT(*) AS n FROM dashboard_audit WHERE id > ?", (start,))
            if row and row["n"]:
                await core.db.execute(
                    "UPDATE dashboard_audit SET actor = ?, actor_id = ? WHERE id > ? AND actor = ''",
                    (label, actor_id, start),
                )
            else:
                await core.db.execute(
                    "INSERT INTO dashboard_audit(action, details, actor, actor_id) VALUES (?, ?, ?, ?)",
                    (request.method, f"{request.url.path} → {response.status_code}", label, actor_id),
                )
        except Exception:
            log.exception("audit : écriture")
        return response


# --- routes ----------------------------------------------------------------------------------
def build_router() -> APIRouter:
    from discordiabot.web import logins
    from discordiabot.web.deps import flash, get_core, redirect, render, require_login, require_manager

    router = APIRouter()

    @router.get("/auth/discord")
    async def auth_discord(request: Request):
        core = get_core(request)
        if not core.settings.oauth_enabled:
            flash(request, _("La connexion avec Discord n'est pas configurée : utilisez le mot de passe."), "error")
            return redirect("/login")
        from discordiabot.web import setup
        problem = await setup.login_problem(core, request)
        if problem:
            flash(request, problem, "error")
            return redirect("/login")
        if not setup.same_host(core, request) and "suite" not in request.query_params:
            # Discord renvoie vers PUBLIC_URL : on part de cette adresse, sinon le cookie de session n'y serait pas lu.
            return redirect(core.settings.public_url + "/auth/discord?suite=1")
        state = secrets.token_urlsafe(32)
        request.session["oauth_state"] = state
        return redirect(request.app.state.oauth.authorize_url(state))

    @router.get("/auth/callback")
    async def auth_callback(request: Request, code: str | None = None, state: str | None = None,
                            error: str | None = None):
        core = get_core(request)
        expected = request.session.pop("oauth_state", None)
        if error:
            if error == "access_denied":
                flash(request, _("Connexion annulée sur Discord : aucune donnée n'a été transmise."), "info")
            else:
                flash(request, _("Discord a interrompu la connexion (%(error)s).", error=error[:60]), "error")
            return redirect("/login")
        if not expected or not state or not hmac.compare_digest(state.encode(), expected.encode()):
            await audit(core, "login_refused", "state OAuth invalide", actor="anonyme")
            await logins.record(request, "discord", "state")
            flash(request, _("Lien de connexion expiré ou invalide : relancez la connexion avec Discord."), "error")
            return redirect("/login")
        if not code or not core.settings.oauth_enabled:
            flash(request, _("Réponse de Discord incomplète : relancez la connexion."), "error")
            return redirect("/login")
        oauth = request.app.state.oauth
        try:
            token = await oauth.exchange_code(code)
            try:
                user = await oauth.fetch_user(token)
                member = await oauth.fetch_member(token, core.settings.guild_id)
            finally:
                del token  # le jeton ne survit pas au callback
        except OAuthError as exc:
            await logins.record(request, "discord", "discord")
            flash(request, str(exc), "error")
            return redirect("/login")
        name = user.get("global_name") or user.get("username") or str(user.get("id"))
        if member is None:
            await audit(core, "login_refused", f"{name} ({user.get('id')}) : pas membre du serveur", actor=name)
            await logins.record(request, "discord", "not_member", user.get("id") or "", name)
            guild = core.guild()
            server_label = guild.name if guild else core.settings.brand_name
            flash(request, _("Ce compte Discord n'est pas membre du serveur %(server)s.", server=server_label), "error")
            return redirect("/login")
        identity = await build_identity(core, user, member)
        if not await allowed_modules(core, identity):
            await audit(core, "login_refused", f"{identity['username']} ({identity['user_id']}) : aucun droit",
                        user=identity)
            await logins.record(request, "discord", "no_rights", identity["user_id"], identity["username"])
            flash(request, _("Accès réservé au staff : votre compte n'a aucun droit sur le tableau de bord. "
                             "Demandez à un administrateur de vous en donner."), "error")
            return redirect("/login")
        nxt = request.session.pop("next", None)
        request.session["user"] = identity
        request.session["auth"] = True
        await audit(core, "login", "Discord", user=identity)
        await logins.record(request, "discord", user_id=identity["user_id"], name=identity["username"])
        flash(request, _("Connecté en tant que %(name)s.", name=identity["username"]))
        return redirect(nxt if _safe_next(nxt) else "/")

    # --- page Accès au tableau de bord ---------------------------------------------------
    @router.get("/access", dependencies=[Depends(require_login), Depends(require_manager)])
    async def access_page(request: Request, edit: int | None = None):
        core = get_core(request)
        rules = await list_rules(core)
        roles = core.roles()
        role_names = {r["id"]: r["name"] for r in roles}
        guild = core.guild()
        for rule in rules:
            name = None
            if rule["kind"] == "role":
                name = role_names.get(rule["target_id"])
            elif guild is not None:
                m = guild.get_member(int(rule["target_id"]))
                name = m.display_name if m else None
            rule["name"] = name or rule["label"] or rule["target_id"]
            rule["all"] = ALL in rule["modules"]
        editing = next((r for r in rules if r["id"] == edit), None)
        installed = {m.name for m in core.modules.values()}
        entries = await recent_audit(core, 100)
        return render(request, "access.html", rules=rules, roles=roles, editing=editing, installed=installed,
                      entries=entries, preset_id=PRESET_ROLE_ID, preset_modules=PRESET_MODULES,
                      preset_present=bool(PRESET_ROLE_ID) and any(r["kind"] == "role" and r["target_id"] == PRESET_ROLE_ID for r in rules))

    @router.post("/access/rules", dependencies=[Depends(require_login), Depends(require_manager)])
    async def access_save(request: Request):
        core = get_core(request)
        form = await request.form()
        kind = str(form.get("kind") or "role")
        target = str(form.get("role_id") if kind == "role" else form.get("user_id") or "").strip()
        if kind not in ("role", "user") or not target.isdigit() or len(target) > 22:
            flash(request, _("Choisissez un rôle ou saisissez l'identifiant numérique d'un membre."), "error")
            return redirect("/access")
        modules = [str(m) for m in form.getlist("modules") if _NAME_RE.match(str(m))]
        if form.get("all"):
            modules = [ALL]
        if not modules:
            flash(request, _("Cochez au moins un module (ou « Tous les modules »)."), "error")
            return redirect("/access")
        label = str(form.get("label") or "").strip()[:80]
        if kind == "role":
            label = next((r["name"] for r in core.roles() if r["id"] == target), label)
        else:
            guild = core.guild()
            member = guild.get_member(int(target)) if guild is not None else None
            label = member.display_name if member else label
        await upsert_rule(core, kind, target, label, modules)
        await core.db.audit("access_rule_save", f"{kind} {label or target} → {', '.join(modules)}")
        flash(request, _("Accès enregistrés pour %(name)s.", name=label or target))
        return redirect("/access")

    @router.post("/access/rules/{rule_id}/delete", dependencies=[Depends(require_login), Depends(require_manager)])
    async def access_delete(request: Request, rule_id: int):
        core = get_core(request)
        await ensure_schema(core.db)
        row = await core.db.fetchone("SELECT * FROM web_permissions WHERE id = ?", (rule_id,))
        if row:
            await core.db.execute("DELETE FROM web_permissions WHERE id = ?", (rule_id,))
            await core.db.audit("access_rule_delete", f"{row['kind']} {row['label'] or row['target_id']}")
            flash(request, _("Accès retirés à %(name)s.", name=row["label"] or row["target_id"]))
        return redirect("/access")

    @router.post("/access/preset", dependencies=[Depends(require_login), Depends(require_manager)])
    async def access_preset(request: Request):
        core = get_core(request)
        form = await request.form()
        role_id = str(form.get("role_id") or PRESET_ROLE_ID or "").strip()
        if not role_id.isdigit() or len(role_id) > 22:
            flash(request, _("Choisissez un rôle pour appliquer le préréglage Modérateur."), "error")
            return redirect("/access")
        label = next((r["name"] for r in core.roles() if r["id"] == role_id), PRESET_LABEL)
        await upsert_rule(core, "role", role_id, label, PRESET_MODULES)
        await core.db.audit("access_preset", label)
        flash(request, _("Préréglage appliqué au rôle %(role)s.", role=label))
        return redirect("/access")

    @router.post("/access/locale", dependencies=[Depends(require_login), Depends(require_manager)])
    async def access_locale(request: Request):
        core = get_core(request)
        form = await request.form()
        chosen = await core.set_locale(str(form.get("locale") or ""))
        if chosen is None:
            flash(request, _("Langue inconnue."), "error")
        else:
            await core.db.audit("locale", chosen)
            flash(request, _("Langue du serveur enregistrée : %(lang)s.", lang=i18n.locale_name(chosen)))
        return redirect("/access")

    return router


def _safe_next(url: str | None) -> bool:
    """Chemin interne seulement. Les navigateurs lisent « \\ » comme « / » et ignorent tabulations et retours à la ligne."""
    return bool(url) and url.startswith("/") and not url.startswith(("//", "/auth/")) and "\\" not in url and url.isprintable()
