"""Application FastAPI : connexion, accueil, activation des modules, montage des routeurs de modules."""
from __future__ import annotations

import asyncio
import hmac
from urllib.parse import urlparse
import logging
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from jinja2 import ChoiceLoader, Environment, FileSystemLoader, select_autoescape
from starlette.middleware.sessions import SessionMiddleware

import discordiabot
from discordiabot import changelog, home as home_page, i18n
from discordiabot.core import Core
from discordiabot.i18n import _
from discordiabot.web import auth, community, icons, logins, members, nav, search, security, setup
from discordiabot.web.deps import AccessDenied, LoginRequired, flash, get_core, redirect, render, require_login

log = logging.getLogger("discordiabot.web")
HERE = Path(__file__).resolve().parent
DOCS_URL = "https://aiglenoir77.github.io/discordiabot/"


def _localtime_filter(tz_name: str):
    """Filtre Jinja : {{ valeur|localtime }} -> "30/11/2026 20:08" en heure locale.

    Sans ``fmt``, le format suit la langue courante. Accepte un datetime (naïf = UTC) ou une chaîne ISO / SQLite "YYYY-MM-DD HH:MM:SS" (UTC)."""
    tz = ZoneInfo(tz_name)

    def localtime(value, fmt: str | None = None) -> str:
        if not value:
            return ""
        if isinstance(value, str):
            try:
                value = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                return value
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        if fmt:
            return value.astimezone(tz).strftime(fmt)
        return i18n.format_datetime(value, tz)  # format court de la langue courante (fr : 30/11/2026 20:08)

    return localtime



class CachedStaticFiles(StaticFiles):
    """Fichiers statiques avec en-tête Cache-Control (immutable si ?v= ou /fonts/)."""

    async def get_response(self, path: str, scope):
        resp = await super().get_response(path, scope)
        if resp.status_code == 200 and "cache-control" not in resp.headers:
            qs = (scope.get("query_string") or b"").decode("latin-1")
            if "v=" in qs or path.startswith("fonts/"):
                resp.headers["Cache-Control"] = "public, max-age=2592000, immutable"
            else:
                resp.headers["Cache-Control"] = "public, max-age=86400"
        return resp


def create_app(core: Core, public_only: bool | None = None) -> FastAPI:
    app = FastAPI(title=core.settings.brand_name, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.core = core
    settings = core.settings
    public_only = settings.public_only if public_only is None else public_only
    app.state.limiter = limiter = security.Limiter()
    if not public_only and settings.dashboard_password and settings.password_login:
        if settings.password_weak and settings.public_mode:
            log.error("DASHBOARD_PASSWORD trop faible (vide, valeur par défaut ou < 12 caractères) en mode public : "
                      "connexion par mot de passe DÉSACTIVÉE.")
        elif settings.password_weak:
            log.warning("DASHBOARD_PASSWORD faible (< 12 caractères) : à changer avant toute publication.")
    app.state.oauth = auth.DiscordOAuth(
        settings.discord_client_id, settings.discord_client_secret, settings.oauth_redirect_uri
    )
    loaders = [FileSystemLoader(str(HERE / "templates"))]
    loaders += [FileSystemLoader(str(m.templates_dir)) for m in core.modules.values() if m.templates_dir.is_dir()]
    env = Environment(loader=ChoiceLoader(loaders), autoescape=select_autoescape(["html"]))
    i18n.install_jinja(env)
    env.filters["localtime"] = _localtime_filter(core.settings.timezone)
    tz = ZoneInfo(core.settings.timezone)
    env.filters["clock"] = lambda value: i18n.format_clock(value, tz)
    env.globals["icon"] = icons.icon
    env.globals["module_icon"] = icons.module_icon
    env.globals["brand_name"] = settings.brand_name
    env.globals["source_url"] = settings.source_url
    env.globals["app_version"] = discordiabot.__version__
    env.globals["matomo"] = (
        {"url": settings.matomo_url, "site_id": settings.matomo_site_id,
         "cookies": settings.matomo_cookies, "dashboard": settings.matomo_track_dashboard}
        if settings.matomo_enabled else None
    )
    app.state.jinja = env
    app.mount("/static", CachedStaticFiles(directory=str(HERE / "static")), name="static")

    @app.middleware("http")
    async def _locale(request: Request, call_next):
        """Langue de la requête : ``?lang=`` (mémorisée en cookie), cookie, ``Accept-Language``, langue du serveur."""
        asked = i18n.normalize(request.query_params.get("lang"))
        code = (asked or i18n.normalize(request.cookies.get(i18n.LANG_COOKIE))
                or i18n.pick_locale(request.headers.get("accept-language")) or core.locale)
        token = i18n.set_locale(code)
        try:
            response = await call_next(request)
        finally:
            i18n.reset_locale(token)
        if asked and request.cookies.get(i18n.LANG_COOKIE) != asked:
            response.set_cookie(i18n.LANG_COOKIE, asked, max_age=60 * 60 * 24 * 365, path="/", samesite="lax",
                                secure=settings.public_url.startswith("https://"), httponly=True)
        return response

    # Ordre : la session (ajoutée en dernier) enveloppe le journal d'audit, qui lit l'utilisateur connecté.
    if not public_only:
        app.add_middleware(auth.AuditMiddleware)
    # Site public avec PUBLIC_SITE_URL : cookie Secure ajouté seulement aux requêtes arrivées en HTTPS (accès LAN en
    # http intact). Sinon : règle historique (Secure si PUBLIC_URL est en https).
    site_mode = bool(public_only and settings.public_site_url)
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.secret_key,
        session_cookie="discordiabot_session",
        same_site="lax",
        https_only=False if site_mode else settings.public_url.startswith("https://"),
        max_age=60 * 60 * 24 * 14,
    )
    if site_mode and settings.public_site_url.startswith("https://"):
        app.add_middleware(security.SecureCookieMiddleware, trusted=settings.trusted_proxy,
                           site_host=urlparse(settings.public_site_url).netloc if settings.public_site_url.startswith("https://") else "")

    if not public_only:
        _mount_dashboard(app, core, limiter)
    app.include_router(community.build_public_router(core))

    for module in core.modules.values():
        try:
            public_router = module.public_router()
            if public_router is not None:
                app.include_router(public_router, prefix=f"/public/{module.name}")
        except Exception:
            log.exception("Routeur public du module %s ignoré", module.name)

    if public_only:
        # Sur le port public, la racine mène directement au site communautaire.
        @app.get("/", include_in_schema=False)
        async def public_root():
            return RedirectResponse(_public_home(core), status_code=302)

        @app.get("/robots.txt", include_in_schema=False)
        async def public_robots():
            from fastapi.responses import PlainTextResponse
            for module in core.modules.values():
                try:
                    text = await module.robots_txt()
                except Exception:
                    log.exception("robots.txt du module %s ignoré", module.name)
                    continue
                if text:
                    return PlainTextResponse(text, headers={"Cache-Control": "public, max-age=3600"})
            return PlainTextResponse("User-agent: *\nAllow: /\n")

    @app.get("/health")
    async def health():
        if public_only:
            return {"ok": True}
        return {"ok": True, "connected": core.connected}

    @app.get("/ready")
    async def ready():
        """Sonde de disponibilité réelle : base SQLite joignable (délai 2 s) et, sur le tableau de bord, bot connecté.
        200 {ok:true} ou 503 {ok:false, failing:[...]} : noms de contrôles seulement, jamais de détail interne."""
        failing: list[str] = []
        try:
            row = await asyncio.wait_for(core.db.fetchone("SELECT 1 AS one"), timeout=2.0)
            if not row or row["one"] != 1:
                failing.append("db")
        except Exception:
            failing.append("db")
        if not public_only and not core.connected:
            failing.append("bot")
        if failing:
            return JSONResponse({"ok": False, "failing": failing}, status_code=503,
                                headers={"Cache-Control": "no-store"})
        body = {"ok": True, "db": True}
        if not public_only:
            body["bot"] = True
        return JSONResponse(body, headers={"Cache-Control": "no-store"})

    app.add_middleware(GZipMiddleware, minimum_size=500, compresslevel=6)
    app.add_middleware(security.SecurityMiddleware, limiter=limiter, trusted=settings.trusted_proxy,
                       public_url=settings.public_url, public_only=public_only,
                       site_url=settings.public_site_url, site_hsts_subdomains=settings.public_site_hsts_subdomains,
                       img_hosts=tuple(dict.fromkeys(h for m in core.modules.values() for h in m.csp_img_hosts)),
                       matomo_origin=settings.matomo_origin)
    return app


def _public_home(core: Core) -> str:
    """Page d'accueil du site public : module ``public_home`` ayant un routeur public, sinon « levels », sinon le premier."""
    public = [m for m in core.modules.values() if m.public_router() is not None]
    for module in public:
        if module.public_home:
            return f"/public/{module.name}"
    names = [m.name for m in public]
    return f"/public/{'levels' if 'levels' in names else names[0]}" if names else "/health"


def _mount_dashboard(app: FastAPI, core: Core, limiter: security.Limiter) -> None:
    settings = core.settings
    @app.exception_handler(LoginRequired)
    async def _login_redirect(request: Request, exc: LoginRequired):
        if request.method == "GET" and request.url.path != "/":
            request.session["next"] = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        return RedirectResponse("/login", status_code=303)

    @app.exception_handler(AccessDenied)
    async def _access_denied(request: Request, exc: AccessDenied):
        module = core.modules.get(exc.module) if exc.module else None
        return render(request, "denied.html", module=module, staff_only=exc.staff_only,
                      bare=exc.staff_only, status_code=403)

    @app.get("/login")
    async def login_page(request: Request):
        if auth.session_user(request.session):
            return redirect("/")
        return render(request, "login.html", oauth_enabled=core.settings.oauth_enabled,
                      password_enabled=settings.password_enabled)

    @app.post("/login")
    async def login(request: Request):
        if not settings.password_enabled:
            flash(request, _("La connexion par mot de passe est désactivée : utilisez Discord."), "error")
            return redirect("/login")
        ip = security.client_ip(request, settings.trusted_proxy)
        wait = limiter.login_blocked(ip)
        if wait:
            await auth.audit(core, "login_blocked", "trop d'échecs", actor="anonyme")
            await logins.record(request, "password", "blocked")
            return PlainTextResponse(_("Trop d'échecs de connexion : réessayez plus tard."), status_code=429,
                                     headers={"Retry-After": str(int(wait) + 1)})
        form = await request.form()
        password = str(form.get("password", ""))
        if hmac.compare_digest(password.encode(), core.settings.dashboard_password.encode()):
            limiter.login_ok(ip)
            nxt = request.session.pop("next", None)
            request.session.pop("oauth_state", None)
            identity = auth.password_identity()
            request.session["user"] = identity
            request.session["auth"] = True
            await auth.audit(core, "login", "mot de passe", user=identity)
            await logins.record(request, "password")
            return redirect(nxt if auth._safe_next(nxt) else "/")
        limiter.login_failed(ip)
        await auth.audit(core, "login_failed", "mot de passe incorrect", actor="anonyme")
        await logins.record(request, "password", "password")
        flash(request, _("Mot de passe incorrect."), "error")
        return redirect("/login")

    @app.post("/logout")
    async def logout(request: Request):
        request.session.clear()
        flash(request, _("Vous êtes déconnecté."), "info")
        return redirect("/login")

    app.include_router(auth.build_router())
    app.include_router(setup.build_router())
    app.include_router(logins.build_router())
    app.include_router(members.build_router(core))
    app.include_router(community.build_admin_router(core))

    @app.get("/", dependencies=[Depends(require_login)])
    async def home(request: Request):
        manager = auth.is_manager(request.state.user)
        shown = [m for s in nav.sections(m for m in core.modules.values()
                                         if m.name in request.state.allowed and m.name in request.state.enabled)
                 for m in s.modules]
        content = await home_page.collect(core, shown)
        request.state.nav_badges = content.counts
        return render(request, "home.html", guild=core.guild(), home=content, max_tasks=home_page.MAX_TASKS,
                      setup_steps=await setup.pending(core, request) if manager else None,
                      changes=await home_page.team_changes(core) if manager else [])

    @app.get("/search.json", dependencies=[Depends(require_login)])
    async def search_index(request: Request):
        return JSONResponse(
            search.items(core, request.state.allowed, request.state.enabled, request.state.user),
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/changelog", dependencies=[Depends(require_login)])
    async def changelog_page(request: Request, type: str = "", domaine: str = ""):
        kind = type if type in changelog.KINDS else None
        scope = domaine if domaine in changelog.SCOPES else None
        data = changelog.releases_view(i18n.current_locale(), kind=kind, scope=scope)
        return render(request, "changelog.html", cl=data, kind=kind or "", scope=scope or "")

    @app.get("/extensions", dependencies=[Depends(require_login)])
    async def extensions(request: Request, groupe: str = ""):
        modules = [m for m in core.modules.values() if m.name in request.state.allowed]
        keep = nav.GAMES if auth.is_manager(request.state.user) else None
        all_sections = nav.sections(modules, keep=keep, first=nav.GAMES)
        group = groupe if any(s.slug == groupe for s in all_sections) else ""
        guide = DOCS_URL + ("" if i18n.current_locale() == "fr" else "en/") + "writing-a-module/"
        return render(request, "extensions.html", all_sections=all_sections, group=group, module_guide_url=guide)

    @app.post("/modules/{name}/toggle", dependencies=[Depends(require_login)])
    async def toggle(request: Request, name: str):
        module = core.modules.get(name)
        if not module:
            flash(request, _("Module inconnu."), "error")
            return redirect("/")
        enabled = not await module.is_enabled()
        await core.db.set_module_enabled(name, enabled)
        await core.db.audit("module_toggle", f"{name} -> {'on' if enabled else 'off'}")  # auteur ajouté par l'audit
        flash(request, _("%(module)s activé.", module=module.title) if enabled
              else _("%(module)s désactivé.", module=module.title))
        # Retour à la page d'origine, jamais vers un autre site.
        referer = urlparse(request.headers.get("referer") or "")
        origin = referer.path + (f"?{referer.query}" if referer.query else "")
        target = str((await request.form()).get("next") or origin)
        return redirect(target if auth._safe_next(target) else "/extensions")

    for module in core.modules.values():
        try:
            router = module.router()
            if router is not None:
                app.include_router(router, prefix=f"/modules/{module.name}", dependencies=[Depends(require_login)])
        except Exception:  # un module en échec n'empêche pas le tableau de bord de démarrer
            log.exception("Routeur du module %s ignoré", module.name)


__all__ = ["create_app", "get_core"]
