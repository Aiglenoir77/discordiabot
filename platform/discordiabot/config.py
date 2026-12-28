"""Réglages lus depuis l'environnement (fichier .env à la racine de platform/)."""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BRAND_NAME = "DiscordiaBot"
DEFAULT_SOURCE_URL = "https://github.com/Aiglenoir77/discordiabot"


@dataclass(frozen=True)
class Settings:
    token: str | None
    guild_id: int
    db_path: Path
    web_host: str
    web_port: int
    dashboard_password: str
    secret_key: str
    timezone: str
    # Connexion au tableau de bord avec Discord (OAuth2). Vides = seul le mot de passe fonctionne.
    discord_client_id: str | None = None
    discord_client_secret: str | None = None
    public_url: str = "http://localhost:8790"
    # Publication : PUBLIC_ONLY=1 ne monte que /public ; PUBLIC_PORT = second serveur public (vide = désactivé).
    public_only: bool = False
    public_port: int | None = None
    trusted_proxy: frozenset[str] = frozenset()
    password_login: bool = True
    # Site public (port PUBLIC_PORT) : URL vue par les visiteurs (ex. https://stats.example.org). Facultative.
    # Distincte de public_url (retour OAuth du tableau de bord LAN). Vide = le site public garde le comportement
    # historique (dérivé de public_url).
    public_site_url: str = ""
    public_site_hsts_subdomains: bool = False
    brand_name: str = DEFAULT_BRAND_NAME
    source_url: str = DEFAULT_SOURCE_URL
    #: langue par défaut du tableau de bord, des sites publics et du bot (catalogue disponible, sinon « fr »)
    default_locale: str = "fr"
    #: PRESENCE_INTENT=1 : active Presence Intent pour afficher le statut en ligne des membres
    presence_intent: bool = False
    #: PURGE_ON_LEAVE=1 : efface les données personnelles d'un membre quand il quitte le serveur (RGPD)
    purge_on_leave: bool = False
    #: AUDIT_RETENTION_DAYS : durée de conservation du journal d'audit du tableau de bord (0 = illimitée)
    audit_retention_days: int = 365
    # Modules tiers : dossiers (séparés par « : »), liste blanche facultative (None = tous), remplacement d'un module interne.
    extra_modules: tuple[str, ...] = ()
    allowed_modules: frozenset[str] | None = None
    allow_override: bool = False
    # Suivi statistique Matomo facultatif (désactivé par défaut ; sans cookies par défaut).
    matomo_url: str = ""
    matomo_site_id: int | None = None
    matomo_cookies: bool = False
    matomo_track_dashboard: bool = False

    @property
    def oauth_enabled(self) -> bool:
        return bool(self.discord_client_id and self.discord_client_secret)

    @property
    def public_mode(self) -> bool:
        return self.public_only or self.public_port is not None

    @property
    def password_weak(self) -> bool:
        pw = self.dashboard_password
        return not pw or pw.lower() in ("changeme", "changez-moi") or len(pw) < 12

    @property
    def password_enabled(self) -> bool:
        """Connexion par mot de passe active : désactivée si vide, PASSWORD_LOGIN=0, ou mot de passe faible en mode public."""
        return bool(self.dashboard_password) and self.password_login and not (self.public_mode and self.password_weak)

    @property
    def oauth_redirect_uri(self) -> str:
        return self.public_url.rstrip("/") + "/auth/callback"

    @property
    def matomo_enabled(self) -> bool:
        return bool(self.matomo_url and self.matomo_site_id and self.matomo_site_id > 0)

    @property
    def matomo_origin(self) -> str:
        if not self.matomo_enabled:
            return ""
        parsed = urlparse(self.matomo_url)
        return f"{parsed.scheme}://{parsed.netloc}"


def _env_compat(primary: str, legacy: str | None = None) -> str:
    """Lit ``primary`` puis se replie sur l'ancien nom ``RBOT_*`` si défini."""
    val = (os.getenv(primary) or "").strip()
    if val or not legacy:
        return val
    return (os.getenv(legacy) or "").strip()


def _flag(name: str, default: bool, *, legacy: str | None = None) -> bool:
    raw = _env_compat(name, legacy).lower()
    return default if not raw else raw in ("1", "true", "yes", "on")


def _resolve_db_path(data_dir: Path) -> Path:
    """Résout DB_PATH, puis discordiabot.db, ou l'historique rbot.db si déjà présent."""
    explicit = (os.getenv("DB_PATH") or "").strip()
    if explicit:
        return Path(explicit)
    primary = data_dir / "discordiabot.db"
    legacy = data_dir / "rbot.db"
    if not primary.exists() and legacy.exists():
        return legacy
    return primary


def _clean_matomo_url(raw: str | None) -> str:
    """Valide une URL Matomo (http/https sans identifiants, requête ni caractères d'injection CSP/HTML)."""
    val = (raw or "").strip().rstrip("/")
    if not val or any(c.isspace() or c in "\"'<>?;#" for c in val):
        return ""
    parsed = urlparse(val)
    if parsed.scheme not in ("http", "https") or not parsed.netloc or parsed.username or parsed.password:
        return ""
    path = parsed.path.rstrip("/")
    return f"{parsed.scheme}://{parsed.netloc}{path}"


def _positive_int(raw: str | None) -> int | None:
    val = (raw or "").strip()
    if not val.isdigit():
        return None
    num = int(val)
    return num if num > 0 else None


def _name_set(raw: str | None) -> frozenset[str] | None:
    names = frozenset(n.strip() for n in (raw or "").split(",") if n.strip())
    return names or None


def _load_or_create_secret_key(data_dir: Path) -> str:
    env_key = (os.getenv("SECRET_KEY") or "").strip()
    if env_key:
        return env_key
    key_file = data_dir / ".secret_key"
    try:
        if key_file.is_file():
            existing = key_file.read_text(encoding="utf-8").strip()
            if len(existing) >= 32:
                return existing
        data_dir.mkdir(parents=True, exist_ok=True)
        generated = secrets.token_hex(32)
        key_file.write_text(generated + "\n", encoding="utf-8")
        try:
            os.chmod(key_file, 0o600)
        except OSError:
            pass
        return generated
    except OSError:
        return secrets.token_hex(32)


def load_settings() -> Settings:
    load_dotenv(ROOT / ".env")
    raw_guild = (os.getenv("GUILD_ID") or "").strip()
    if not raw_guild or not raw_guild.isdigit():
        raise ValueError("GUILD_ID manquant ou invalide dans .env (identifiant numérique du serveur Discord).")
    data_dir = Path(os.getenv("DATA_DIR") or str(ROOT / "data"))
    db_path = _resolve_db_path(data_dir)
    return Settings(
        token=os.getenv("DISCORD_TOKEN") or None,
        guild_id=int(raw_guild),
        db_path=db_path,
        web_host=os.getenv("WEB_HOST", "127.0.0.1"),
        web_port=int(os.getenv("WEB_PORT", "8790")),
        dashboard_password=os.getenv("DASHBOARD_PASSWORD") or "",
        secret_key=_load_or_create_secret_key(db_path.parent),
        timezone=os.getenv("TZ_NAME", "Europe/Paris"),
        discord_client_id=os.getenv("DISCORD_CLIENT_ID") or None,
        discord_client_secret=os.getenv("DISCORD_CLIENT_SECRET") or None,
        public_url=(os.getenv("PUBLIC_URL") or "http://localhost:8790").rstrip("/"),
        public_only=_flag("PUBLIC_ONLY", False),
        public_port=int(os.getenv("PUBLIC_PORT", "").strip()) if (os.getenv("PUBLIC_PORT") or "").strip() else None,
        trusted_proxy=frozenset(p.strip() for p in (os.getenv("TRUSTED_PROXY") or "").split(",") if p.strip()),
        password_login=_flag("PASSWORD_LOGIN", True),
        public_site_url=(os.getenv("PUBLIC_SITE_URL") or "").strip().rstrip("/"),
        public_site_hsts_subdomains=_flag("PUBLIC_SITE_HSTS_SUBDOMAINS", False),
        brand_name=(os.getenv("BRAND_NAME") or DEFAULT_BRAND_NAME).strip() or DEFAULT_BRAND_NAME,
        source_url=(os.getenv("SOURCE_URL") or DEFAULT_SOURCE_URL).strip() or DEFAULT_SOURCE_URL,
        default_locale=(os.getenv("DEFAULT_LOCALE") or "fr").strip() or "fr",
        presence_intent=_flag("PRESENCE_INTENT", False),
        purge_on_leave=_flag("PURGE_ON_LEAVE", False),
        audit_retention_days=max(0, int((os.getenv("AUDIT_RETENTION_DAYS") or "365").strip())),
        extra_modules=tuple(p.strip() for p in _env_compat("DISCORDIABOT_EXTRA_MODULES", "RBOT_EXTRA_MODULES").split(":") if p.strip()),
        allowed_modules=_name_set(_env_compat("DISCORDIABOT_ALLOWED_MODULES", "RBOT_ALLOWED_MODULES")),
        allow_override=_flag("DISCORDIABOT_ALLOW_OVERRIDE", False, legacy="RBOT_ALLOW_OVERRIDE"),
        matomo_url=_clean_matomo_url(os.getenv("MATOMO_URL")),
        matomo_site_id=_positive_int(os.getenv("MATOMO_SITE_ID")),
        matomo_cookies=_flag("MATOMO_COOKIES", False),
        matomo_track_dashboard=_flag("MATOMO_TRACK_DASHBOARD", False),
    )
