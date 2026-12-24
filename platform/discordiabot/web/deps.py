"""Outils partagés par les pages web des modules."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

if TYPE_CHECKING:
    from discordiabot.core import Core


class LoginRequired(HTTPException):
    def __init__(self) -> None:
        super().__init__(status_code=303, headers={"Location": "/login"})


class AccessDenied(HTTPException):
    """Connecté mais sans droit sur cette page (module non autorisé, page réservée aux administrateurs)."""

    def __init__(self, module: str | None = None, staff_only: bool = False) -> None:
        super().__init__(status_code=403)
        self.module = module
        self.staff_only = staff_only


def get_core(request: Request) -> "Core":
    return request.app.state.core


async def require_login(request: Request) -> None:
    """Dépendance FastAPI : redirige vers /login si non connecté ; 403 si le module de l'URL
    (/modules/<nom>/…) n'est pas dans les droits de l'utilisateur."""
    from discordiabot import home
    from discordiabot.web import auth

    user = await auth.current_user(request)
    if user is None:
        raise LoginRequired()
    allowed = await auth.allowed_modules(get_core(request), user)
    request.state.user = user
    request.state.allowed = allowed
    request.state.enabled = await get_core(request).db.enabled_modules()
    if not allowed:
        raise AccessDenied(staff_only=True)
    module = auth.module_of_path(request.url.path)
    if module is not None and module not in allowed:
        raise AccessDenied(module)
    core = get_core(request)
    if request.method != "GET":
        core.home_counts = None  # l'action peut avoir traité un point
    elif request.url.path != "/":  # l'accueil fait son propre relevé, complet
        request.state.nav_badges = await home.counts(core, [m for m in core.modules.values()
                                                        if m.name in request.state.enabled])


async def require_manager(request: Request) -> None:
    """Dépendance FastAPI (après require_login) : propriétaire et administrateurs seulement."""
    from discordiabot.web import auth

    if not auth.is_manager(getattr(request.state, "user", None)):
        raise AccessDenied()


async def require_members_access(request: Request) -> None:
    """Dépendance FastAPI : gestionnaires et modérateurs autorisés sur le module modération."""
    from discordiabot.web import auth

    user = getattr(request.state, "user", None)
    allowed = getattr(request.state, "allowed", set())
    if not (auth.is_manager(user) or "moderation" in allowed):
        raise AccessDenied()


def flash(request: Request, message: str, kind: str = "ok") -> None:
    """Message affiché une fois en haut de la page suivante (kind : ok | error | info)."""
    # Réaffecter la liste (et non la modifier sur place) pour que la session soit bien réenregistrée.
    request.session["flash"] = list(request.session.get("flash", [])) + [{"message": message, "kind": kind}]


def render(request: Request, template: str, **context: Any) -> HTMLResponse:
    """Rend un gabarit en lui passant core, modules, flash et l'URL courante."""
    core = get_core(request)
    env = request.app.state.jinja
    from discordiabot.web import auth, nav

    flashes = request.session.pop("flash", [])
    user = getattr(request.state, "user", None) or auth.session_user(request.session)
    allowed = getattr(request.state, "allowed", None)
    if allowed is None:
        allowed = set(core.modules) if auth.is_manager(user) else set()
    modules = [m for m in core.modules.values() if m.name in allowed]
    enabled = getattr(request.state, "enabled", None)
    current = auth.module_of_path(request.url.path)
    # Menu : modules actifs seulement, plus celui de la page ouverte (réglable avant d'être activé).
    shown = [m for m in modules if enabled is None or m.name in enabled or m.name == current]
    is_manager = auth.is_manager(user)
    context.setdefault("status_code", 200)
    status_code = context.pop("status_code")
    html = env.get_template(template).render(
        request=request,
        core=core,
        modules=modules,
        enabled_modules=enabled or set(),
        current_module=current,
        nav_badges=getattr(request.state, "nav_badges", {}),
        nav_sections=nav.sections(shown, keep=nav.GAMES if is_manager else None),
        games_slug=nav.GAMES_SLUG,
        user=user,
        user_role=auth.role_label(user),
        is_manager=is_manager,
        can_view_members=is_manager or "moderation" in allowed,
        flashes=flashes,
        path=request.url.path,
        **context,
    )
    return HTMLResponse(html, status_code=status_code)


def redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def form_bool(form: Any, key: str) -> bool:
    """Case à cocher HTML : présente = vraie."""
    return form.get(key) in ("on", "true", "1", "yes")


def form_int(form: Any, key: str, default: int | None = None) -> int | None:
    value = (form.get(key) or "").strip()
    try:
        return int(value)
    except ValueError:
        return default
