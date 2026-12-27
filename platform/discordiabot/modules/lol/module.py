"""Classe du module League of Legends : liaison des comptes, suivi des parties, rangs, équilibreur."""
from __future__ import annotations

import asyncio
import io
import json
import logging
import math
import os
from pathlib import Path
from datetime import datetime, timedelta
from collections.abc import Iterable
from typing import Any
from urllib.parse import quote, urlsplit
from zoneinfo import ZoneInfo

import discord
from fastapi import APIRouter

from discordiabot.config import ROOT
from discordiabot.modules.base import Module

from . import card, clock, detail, elo, embeds, logic, progress
from .challenges import CHALLENGE_DEFAULTS, CHALLENGE_SCHEMA, ChallengesMixin
from .bets import BETS_DEFAULTS, BETS_SCHEMA, BetError, BetsMixin
from .duo import DUO_DEFAULTS, DUO_SCHEMA, DuoError, DuoMixin
from .ligue import LEAGUE_DEFAULTS, LeagueError, LeagueMixin
from .eveningpost import EveningMixin
from .weeklypost import WeeklyRecapMixin
from .backfill import DEFAULTS as BACKFILL_DEFAULTS, BackfillMixin
from .clips import CLIPS_DEFAULTS, CLIPS_SCHEMA, ClipsMixin
from .news import NEWS_DEFAULTS, NEWS_SCHEMA, NewsMixin
from .repo import SCHEMA, Repo
from .coach import AI_SCHEMA
from .ollama import DEFAULTS as AI_DEFAULTS
from .repair import RepairMixin
from .riot import DataDragon, KeyMissing, KeyRejected, PuuidInvalid, RateLimited, RiotClient, RiotError
from discordiabot.instance import instance_id
from discordiabot.i18n import _, lazy_gettext

log = logging.getLogger("discordiabot.lol")

DEFAULT_CHANNEL = instance_id("LOL_CHANNEL")
DEFAULT_LIVE_CHANNEL = instance_id("LOL_LIVE_CHANNEL")
DEFAULT_PUBLIC_URL = ""
#: requêtes de rang au plus par carte de partie en cours (10 joueurs)
LIVE_RANK_CALLS = 10
NO_PING = discord.AllowedMentions.none()
ERROR_THRESHOLD = 3
#: part de la grande fenêtre (100 req/2 min) que le suivi automatique s'autorise en moyenne
BACKGROUND_PER_MIN = 25
MIN_INTERVAL_SECONDS = 10
MAX_INTERVAL_SECONDS = 3600


class LinkError(Exception):
    """Liaison impossible (message prêt à afficher)."""


def error_text(exc: BaseException) -> str:
    """Exception → phrase en français pour les membres et le web."""
    if isinstance(exc, logic.RiotIdError | logic.BalanceError | LinkError | LeagueError | BetError | DuoError):
        return str(exc)
    if isinstance(exc, KeyMissing):
        return _("La clé API Riot n'est pas configurée : un administrateur doit la renseigner.")
    if isinstance(exc, KeyRejected):
        return _("La clé API Riot a expiré ou est invalide : un administrateur doit la renouveler.")
    if isinstance(exc, RateLimited):
        return _("Trop de requêtes vers Riot en ce moment : réessaie dans une minute.")
    if isinstance(exc, PuuidInvalid):
        return _("Compte Riot à re-lier : son identifiant n'est plus valide (clé API changée), réparation impossible.")
    if isinstance(exc, RiotError):
        return _("Riot ne répond pas correctement (%(exc)s).", exc=exc)
    if isinstance(exc, discord.Forbidden):
        return "permissions Discord insuffisantes"
    if isinstance(exc, discord.HTTPException):
        return _("erreur Discord %(status)s", status=exc.status)
    return str(exc)[:200] or exc.__class__.__name__


def clean_public_url(value: Any) -> str:
    """Adresse du site communautaire : http(s) avec un hôte, sans slash final ; « » si absente ou invalide."""
    text = str(value or "").strip().rstrip("/")
    parts = urlsplit(text)
    if parts.scheme not in ("http", "https") or not parts.netloc or parts.query or parts.fragment:
        return ""
    return text


class PublicLinks:
    """Liens vers le site communautaire pour un message du bot. Aucun lien vers une fiche ou une partie quand
    l'adresse est vide, que les fiches publiques sont coupées ou que le compte est masqué."""

    def __init__(self, base: str = "", profiles: bool = True, slugs: dict[str, str] | None = None,
                 hidden_puuids: set[str] | None = None):
        self.base = clean_public_url(base)
        self.profiles = bool(profiles)
        self.slugs = slugs or {}
        self.hidden = hidden_puuids or set()

    @property
    def home(self) -> str | None:
        return f"{self.base}/public/lol" if self.base else None

    @property
    def league(self) -> str | None:
        return f"{self.base}/public/lol/ligue" if self.base else None

    @property
    def badges(self) -> str | None:
        return f"{self.base}/public/lol/badges" if self.base else None

    @property
    def challenges(self) -> str | None:
        return f"{self.base}/public/lol/defis" if self.base else None

    @property
    def rotation(self) -> str | None:
        return f"{self.base}/public/lol/rotation" if self.base else None

    @property
    def patch(self) -> str | None:
        return f"{self.base}/public/lol/patch" if self.base else None

    @property
    def clash(self) -> str | None:
        return f"{self.base}/public/lol/clash" if self.base else None

    def live(self, puuids: Iterable[str]) -> str | None:
        """Page « En direct » : aucun lien si fiches publiques coupées ou si tous les comptes sont masqués."""
        if not (self.base and self.profiles) or not any(p not in self.hidden for p in puuids):
            return None
        return f"{self.base}/public/lol/live"

    def player(self, user_id: Any) -> str | None:
        slug = self.slugs.get(str(user_id))
        return f"{self.base}/public/lol/joueur/{slug}" if self.base and self.profiles and slug else None

    def analysis(self, user_id: Any) -> str | None:
        url = self.player(user_id)
        return f"{url}/analyse" if url else None

    def match(self, match_id: str, puuids: Iterable[str]) -> str | None:
        if not (self.base and self.profiles and match_id) or not any(p not in self.hidden for p in puuids):
            return None
        return f"{self.base}/public/lol/partie/{quote(match_id, safe='')}"


def _member_name(member: Any) -> str:
    return str(getattr(member, "display_name", None) or getattr(member, "name", None) or getattr(member, "id", "?"))


def _name_of(row: dict[str, Any]) -> str:
    return str(row.get("acct") or row.get("display_name") or row.get("game_name") or "?")


def _avatar(member: Any) -> str | None:
    url = getattr(getattr(member, "display_avatar", None), "url", None)
    return str(url) if url else None


class LolModule(ClipsMixin, WeeklyRecapMixin, EveningMixin, BackfillMixin, RepairMixin, NewsMixin, ChallengesMixin, BetsMixin, DuoMixin, LeagueMixin, Module):
    name = "lol"
    bot_permissions = ("manage_roles",)
    group = "Jeux"  # i18n: ok
    nav_order = 0
    public_home = True
    member_data = {t: ("user_id",) for t in (
        "lol_accounts", "lol_matches_seen", "lol_rank_history", "lol_feats", "lol_privacy", "lol_badges", "lol_bets",
        "lol_challenge_progress", "lol_challenge_claims", "lol_duo_requests", "lol_duo_prefs", "lol_clash_teams",
        "lol_custom_players", "lol_custom_base", "lol_slug_alias", "lol_clips")}
    #: les mises restent (comptabilité des paris, sans identité Riot) ; les parties des adversaires ne sont pas touchées
    member_keep = ("lol_bets",)
    csp_img_hosts = ("https://ddragon.leagueoflegends.com",)
    title = "League of Legends"
    description = (lazy_gettext("Comptes Riot liés, profils et parties, récaps automatiques, rangs, classement du serveur et équilibreur d'équipes 5v5."))
    icon = "⚔️"
    glyph = "pad"
    enabled_by_default = False
    default_config: dict[str, Any] = {
        "platform": logic.DEFAULT_PLATFORM,
        "api_key": "",
        "member_interval_minutes": 3,  # ancienne clé, encore lue si member_interval_seconds n'a jamais été enregistrée
        "member_interval_seconds": 30,
        "recap_channel": DEFAULT_CHANNEL,
        "recaps_enabled": True,
        "recap_image": True,
        "live_enabled": False,
        "live_channel": DEFAULT_LIVE_CHANNEL,
        "rank_changes_enabled": False,
        "weekly_enabled": False,
        "evening_recap_enabled": False,  # récap de fin de soirée : rien n'est annoncé sans accord
        "weekly_recap_enabled": False,  # résumé hebdomadaire (lundi, semaine écoulée) : rien n'est annoncé sans accord
        "weekly_recap_hour": 10,
        "weekly_hour": 18,
        "weekly_last": "",
        "rank_roles_enabled": False,
        "rank_roles": {},
        "roles_last_sync": "",
        "unranked_value": logic.DEFAULT_UNRANKED_VALUE,
        "use_roles": False,
        "role_weight": 150,
        "team_voice_blue": "",
        "team_voice_red": "",
        "feats_enabled": True,
        "feat_kinds": dict(logic.DEFAULT_FEAT_KINDS),
        "public_profiles": True,
        "public_url": DEFAULT_PUBLIC_URL,
        "full_loads_per_hour": 20,
        "timeline_loads_per_hour": 10,
        **BACKFILL_DEFAULTS,
        "mastery_loads_per_hour": 12,
        "rank_loads_per_hour": 60,
        "badges_announce": True,
        "max_accounts": 5,
        "announce_all_accounts": True,
        "rank_role_source": "main",
        "leaderboard_source": "main",
        "aggregate_accounts": True,
        "key_fp": "",
        **LEAGUE_DEFAULTS,
        **BETS_DEFAULTS,
        **DUO_DEFAULTS,
        **CHALLENGE_DEFAULTS,
        **NEWS_DEFAULTS,
        **CLIPS_DEFAULTS,
        **AI_DEFAULTS,
    }
    schema = SCHEMA + BETS_SCHEMA + DUO_SCHEMA + CHALLENGE_SCHEMA + NEWS_SCHEMA + CLIPS_SCHEMA + AI_SCHEMA
    #: cache disque Data Dragon (remplaçable dans les tests)
    DDRAGON_DIR = Path(os.environ.get("DISCORDIABOT_DDRAGON_DIR") or os.environ.get("RBOT_DDRAGON_DIR") or (ROOT / "data" / "ddragon"))

    async def erase_member(self, user_id: int) -> dict[str, int]:
        """Efface aussi les caches rattachés aux comptes Riot du membre (identifiés par ``puuid``), avant les comptes."""
        db = self.core.db
        puuids = [r["puuid"] for r in await db.fetchall("SELECT puuid FROM lol_accounts WHERE user_id = ?", (user_id,))]
        done: dict[str, int] = {}
        for table in ("lol_rank_cache", "lol_mastery", "lol_riot_challenges"):
            n = 0
            for puuid in puuids:
                n += await db.execute_count(f"DELETE FROM {table} WHERE puuid = ?", (puuid,))
            if n:
                done[table] = n
        await self.erase_member_clips(user_id)
        return {**done, **await super().erase_member(user_id)}

    def __init__(self, core):
        super().__init__(core)
        self.riot = RiotClient(self.api_key)
        self.dd = DataDragon(self.DDRAGON_DIR, self.riot.http)
        from .assets import ImageCache
        self.images = ImageCache(self.dd)
        self._rank_fresh: set[str] = set()
        from .live import LiveCache
        self.live_cache = LiveCache()
        self._repair_init()
        self._backfill_init()
        self._lock: asyncio.Lock | None = None
        self._key_alerted = False
        self._post_failures = 0
        self.last_tick_error = ""
        self.last_tick_at: float | None = None
        #: rechargement de l'historique (état affiché par le web, reprise possible)
        self.reload_state: dict[str, Any] = {"running": False, "status": "inactif", "total": 0, "done": 0,
                                             "failed": 0, "user_id": None}
        self._reload_task: asyncio.Task | None = None
        self._reload_stop = False
        #: pause (secondes) entre deux tentatives quand la réserve de requêtes est atteinte (remplaçable en test)
        self.reload_wait = 20.0
        #: importation de l'historique (parties absentes de la base, silencieuse, reprise possible)
        self.import_state: dict[str, Any] = {"running": False, "status": "inactif", "total": 0, "done": 0,
                                             "failed": 0, "user_id": None, "count": 100, "eta": None}
        self._import_task: asyncio.Task | None = None
        self._import_stop = False

    @property
    def repo(self) -> Repo:
        return Repo(self.core.db)

    @property
    def lock(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    async def robots_txt(self) -> str | None:
        from . import og
        return og.robots_text(str((await self.get_config()).get("public_url") or ""))

    async def setup(self) -> None:
        """Migration douce des tables d'une base antérieure (un compte par membre)."""
        from .repo import migrate
        await migrate(self.core.db)

    # --- points d'extension -------------------------------------------------------------------
    def cog(self):
        from .cog import LolCog

        return LolCog(self)

    def router(self) -> APIRouter | None:
        from .web import build_router

        return build_router(self)

    def public_router(self) -> APIRouter:
        from .public import build_public_router

        return build_public_router(self)

    async def on_ready(self) -> None:
        if not getattr(self, "_items_registered", False) and self.core.bot is not None:
            from .views import (BetButton, ClashLftButton, ClipAttachButton, ClipIgnoreButton, DuoAcceptButton,
                                DuoVoiceButton, LeagueResultButton)
            self.core.bot.add_dynamic_items(LeagueResultButton, BetButton, DuoAcceptButton, DuoVoiceButton,
                                            ClashLftButton, ClipAttachButton, ClipIgnoreButton)
            self._items_registered = True
        asyncio.get_running_loop().create_task(self.preload_images())
        asyncio.get_running_loop().create_task(self.check_key_change(startup=True))

    async def preload_images(self) -> int:
        """Icônes carrées de tous les champions (rapide), puis, en fond et une fois par version, splash et illustrations
        « loading » à débit limité et séparé. Les fichiers déjà présents sont ignorés ; ne bloque pas le démarrage."""
        from .assets import champion_art_keys, champion_keys
        await self.dd.refresh()
        n = self.images.schedule(champion_keys(self.dd))
        self.images.schedule_bulk(champion_art_keys(self.dd))
        try:  # fiches Riot (championFull) : rechargées en fond à chaque nouvelle version, jamais bloquant
            from . import champdata
            champdata.of(self.dd).schedule_refresh()
        except Exception:  # noqa: BLE001
            log.info("lol : fiches champions non planifiées")
        return n

    async def close(self) -> None:
        await self.riot.close()

    # --- clé API ------------------------------------------------------------------------------
    async def api_key(self) -> str | None:
        """L'environnement (RIOT_API_KEY) prime sur la clé saisie dans le web."""
        env = (os.getenv("RIOT_API_KEY") or "").strip()
        if env:
            return env
        cfg = await self.get_config()
        return (cfg.get("api_key") or "").strip() or None

    async def key_source(self) -> str | None:
        if (os.getenv("RIOT_API_KEY") or "").strip():
            return "env"
        cfg = await self.get_config()
        return "web" if (cfg.get("api_key") or "").strip() else None

    async def key_status(self) -> dict[str, Any]:
        source = await self.key_source()
        state = self.riot.key_state if source else "missing"
        labels = {"ok": _("Clé valide"), "missing": _("Clé absente"), "invalid": _("Clé refusée"),
                  "unknown": _("Clé non testée")}
        return {"state": state, "label": labels.get(state, state), "source": source,
                "error": self.riot.last_error if state == "invalid" else "",
                "last_ok": self.riot.last_ok_at, "usage": self.riot.limiter.usage(),
                "requests": self.riot.requests}

    async def test_key(self) -> tuple[bool, str]:
        cfg = await self.get_config()
        self.riot.reset_key_state()
        try:
            await self.riot.platform_status(cfg.get("platform"))
        except Exception as exc:  # noqa: BLE001
            return False, error_text(exc)
        self._key_alerted = False
        return True, _("Clé API Riot valide : Riot a répondu.")

    # --- liaison ---------------------------------------------------------------------------------
    async def link(self, user_id: Any, riot_id: str, *, member: Any = None, display_name: str = "",
                   platform: str | None = None, by: str = "", label: str | None = None) -> dict[str, Any]:
        """Lie un compte Riot à un membre (jusqu'à max_accounts, dont un principal) après vérification.

        Lève LinkError / RiotIdError / RiotError. Renvoie la ligne du compte lié."""
        game_name, tag = logic.parse_riot_id(riot_id)
        cfg = await self.get_config()
        explicit_platform = bool(platform and str(platform).strip())
        platform = logic.normalize_platform(platform or cfg.get("platform"))
        account = await self.riot.account_by_riot_id(game_name, tag, platform)
        if not account or not account.get("puuid"):
            raise LinkError(_("Riot ID introuvable : « %(game_name)s#%(tag)s ». Vérifie l'orthographe et le tag.", game_name=game_name, tag=tag))
        puuid = account["puuid"]
        if not explicit_platform:
            try:
                shard = await self.riot.active_shard(puuid, platform)
                detected = str((shard or {}).get("activeShard") or "").strip().lower()
                if detected in logic.PLATFORMS:
                    platform = detected
            except RiotError:
                pass
        other = await self.repo.by_puuid(puuid)
        if other and other["user_id"] != str(user_id):
            raise LinkError(_("Ce compte Riot est déjà lié à un autre membre du serveur."))
        mine = await self.repo.accounts(user_id)
        limit = max(1, int(cfg.get("max_accounts") or 5))
        if other is None and len(mine) >= limit:
            raise LinkError(_("Limite de %(limit)s comptes Riot par membre atteinte : retire-en un avec `/lol delier` avant d'en ajouter un autre.", limit=limit))
        summoner = await self.riot.summoner(puuid, platform)
        if not summoner:
            raise LinkError(_("Ce compte Riot n'a pas de profil League of Legends sur %(v)s.", v=logic.PLATFORMS[platform]))
        entries = await self.riot.league_entries(puuid, platform, fresh=True)
        now = logic.now_ts()
        main = mine[0] if mine else None
        fields = dict(
            game_name=account.get("gameName") or game_name, tag_line=account.get("tagLine") or tag,
            platform=platform, summoner_level=summoner.get("summonerLevel"),
            profile_icon=summoner.get("profileIconId"),
            display_name=_member_name(member) if member is not None else (display_name or (main or {}).get("display_name") or ""),
            avatar_url=_avatar(member) if member is not None else (main or {}).get("avatar_url"),
            rank_updated_at=now, **logic.rank_fields(entries),
        )
        if label is not None:
            fields["label"] = label.strip()[:30]
        if other is None:
            fields.update(puuid=puuid, linked_at=now, last_checked_at=None, live_game_id=None, initialized=0)
        if other is None:
            await self.repo.upsert(user_id, **fields)
        else:
            await self.repo.update_account(puuid, **fields)
        row = await self.repo.by_puuid(puuid)
        if member is not None:  # pseudo/avatar à jour sur tous les comptes du membre
            await self.repo.update(user_id, display_name=fields["display_name"], avatar_url=fields["avatar_url"])
        await self._log_link(row, _("lié"), by)
        await self.sync_member_roles(row, member=member)
        return row

    async def find_account(self, user_id: Any, riot_id: str) -> dict[str, Any]:
        """Compte du membre désigné par « Nom#TAG » (insensible à la casse). Lève LinkError."""
        name, tag = logic.parse_riot_id(riot_id)
        for r in await self.repo.accounts(user_id):
            if (r.get("game_name") or "").lower() == name.lower() and (r.get("tag_line") or "").lower() == tag.lower():
                return r
        raise LinkError(_("« %(name)s#%(tag)s » n'est pas un de tes comptes liés (voir `/lol profil`).", name=name, tag=tag))

    async def unlink(self, user_id: Any, *, member: Any = None, by: str = "", puuid: str | None = None) -> bool:
        """Retire un compte (puuid) ou, sans puuid, tous les comptes du membre.

        Le principal retiré est remplacé par le plus ancien des autres comptes."""
        rows = await self.repo.accounts(user_id)
        if not rows:
            return False
        targets = [r for r in rows if r["puuid"] == puuid] if puuid else rows
        if not targets:
            return False
        for row in targets:
            await self._keep_slug(row)
            await self.repo.delete_account(row["puuid"])
            await self._log_link(row, _("délié"), by)
        cfg = await self.get_config()
        if cfg.get("rank_roles_enabled"):
            await self.sync_member_roles(rows[0], member=member, force=True)
        return True

    async def _keep_slug(self, row: dict[str, Any]) -> None:
        """Garde l'ancienne adresse publique d'un principal retiré (redirection vers la fiche du membre)."""
        if row.get("is_main") and not row.get("hidden"):
            from . import community
            await self.repo.add_slug_alias(community.slugify(row.get("game_name"), row.get("tag_line")),
                                           row["user_id"], row["puuid"])

    async def set_main(self, user_id: Any, puuid: str) -> dict[str, Any]:
        """Désigne le compte principal. Lève LinkError si le compte n'est pas au membre."""
        rows = await self.repo.accounts(user_id)
        new = next((r for r in rows if r["puuid"] == puuid), None)
        if new is None:
            raise LinkError(_("Ce compte n'est pas lié à ce membre."))
        if not new.get("is_main"):
            for r in rows:
                if r.get("is_main"):
                    await self._keep_slug(r)  # l'ancienne adresse redirige vers la fiche
            await self.repo.set_main(user_id, puuid)
            new = await self.repo.by_puuid(puuid)
            await self.sync_member_roles(new)
        return new

    async def set_label(self, user_id: Any, puuid: str, label: str) -> bool:
        row = await self.repo.by_puuid(puuid)
        if not row or row["user_id"] != str(user_id):
            return False
        await self.repo.update_account(puuid, label=label.strip()[:30])
        return True

    async def _log_link(self, row: dict[str, Any], action: str, by: str) -> None:
        e = discord.Embed(title=_("⚔️ Compte League of Legends %(action)s", action=action), color=logic.ACCENT)
        e.add_field(name=_("Membre"), value=f"<@{row['user_id']}> (`{row['user_id']}`)")
        e.add_field(name="Riot ID", value=logic.format_riot_id(row.get("game_name"), row.get("tag_line")))
        e.add_field(name=_("Serveur"), value=logic.PLATFORMS.get(row.get("platform") or "", row.get("platform") or "?"))
        if by:
            e.add_field(name=_("Par"), value=by, inline=False)
        await self.core.emit_log(e, "lol")

    async def set_notify(self, user_id: Any, on: bool) -> bool:
        if not await self.repo.get(user_id):
            return False
        await self.repo.update(user_id, notify=int(bool(on)))
        for r in await self.repo.accounts(user_id):
            await self.repo.update_account(r["puuid"], last_checked_at=None)
        return True

    async def player_profile(self, puuid: str, n: int = 10) -> dict[str, Any] | None:
        """Profil radar d'un compte (cache seul, aucun appel Riot) ; None si inconnu ou masqué. Voir ``profile.py``."""
        return await self.repo.profile(puuid, n)

    async def analysis_card(self, puuid: str, n: int = 20, queue: str = "all") -> dict[str, Any] | None:
        """Carte PNG d'analyse d'un compte (Pillow) + profil : cache seul, aucun appel Riot. None si compte masqué ou
        inconnu (même règle que le site). Mémo de 10 minutes sur le rendu (clé = contenu de la carte)."""
        import hashlib
        import json as _json
        import time
        from . import analysis, profile as prof
        queue = prof.parse_queue(queue)
        pf = await self.repo.light_profile(puuid, n, queue)
        acc = await self.repo.by_puuid(puuid) if pf else None
        if pf is None or acc is None:
            return None
        name = acc.get("display_name") or acc.get("game_name") or _("Joueur")
        data = analysis.card_data(name, pf, queue)
        key = hashlib.sha1(_json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()
        cache = self.__dict__.setdefault("_analysis_cards", {})
        hit = cache.get(key)
        if hit and time.monotonic() - hit[0] < 600:
            return {"png": hit[1], "profile": pf, "name": name}
        directory = getattr(self.dd, "directory", None)

        def draw() -> bytes:
            icons = {}
            for c in data["champions"]:
                try:
                    c["icon"] = card._icon_path(directory, "champion", c["name"]).read_bytes() if directory else None
                except OSError:
                    c["icon"] = None
            return card.render_analysis_card(data)
        png = await asyncio.to_thread(draw)
        if len(cache) > 60:
            cache.clear()
        cache[key] = (time.monotonic(), png)
        return {"png": png, "profile": pf, "name": name}

    async def toggle_private(self, user_id: Any, puuid: str | None = None) -> bool | None:
        """Bascule le masquage sur le site public : du membre entier, ou d'un seul compte (puuid).

        None si aucun compte lié ; sinon le nouvel état (True = masqué)."""
        if not await self.repo.get(user_id):
            return None
        if puuid:
            row = await self.repo.by_puuid(puuid)
            if not row or row["user_id"] != str(user_id):
                return None
            hidden = not row.get("hidden")
            await self.repo.update_account(puuid, hidden=int(hidden))
            return hidden
        hidden = str(user_id) not in await self.repo.hidden_ids()
        await self.repo.set_hidden(user_id, hidden)
        return hidden

    async def set_roles_pref(self, user_id: Any, roles: list[str]) -> bool:
        if not await self.repo.get(user_id):
            return False
        clean = [r for r in dict.fromkeys(roles) if r in logic.ROLES][:2]
        await self.repo.update(user_id, roles_pref=",".join(clean))
        return True

    # --- données ---------------------------------------------------------------------------------
    async def get_match(self, match_id: str, platform: str, *, background: bool = False) -> dict[str, Any] | None:
        """Partie depuis la base (cache indéfini), sinon depuis Riot (réduite puis stockée)."""
        cached = await self.repo.get_match(match_id)
        if cached:
            return cached
        raw = await self.riot.match(match_id, platform, background=background)
        if not raw:
            return None
        data = logic.trim_match(raw)
        await self.repo.save_match(match_id, data, logic.match_end_ts(data["info"]), logic.now_ts(), complete=True)
        return data

    async def recent_summaries(self, puuid: str, platform: str, count: int = 5) -> list[dict[str, Any]]:
        ids = await self.riot.match_ids(puuid, platform, count=count)
        out = []
        for mid in ids[:count]:
            m = await self.get_match(mid, platform)
            s = logic.summarize(m, puuid) if m else None
            if s:
                out.append(s)
        return out

    async def resolve_target(self, *, user_id: Any = None, riot_id: str | None = None,
                             account: str | None = None) -> dict[str, Any]:
        """Membre lié (compte principal, ou « account » = Nom#TAG de l'un de ses comptes) ou Riot ID libre
        → {"puuid", "platform", "account", "row"}. Lève LinkError/RiotError."""
        cfg = await self.get_config()
        if riot_id:
            name, tag = logic.parse_riot_id(riot_id)
            platform = logic.normalize_platform(cfg.get("platform"))
            acc = await self.riot.account_by_riot_id(name, tag, platform)
            if not acc:
                raise LinkError(_("Riot ID introuvable : « %(name)s#%(tag)s ».", name=name, tag=tag))
            row = await self.repo.by_puuid(acc["puuid"])
            return {"puuid": acc["puuid"], "platform": row["platform"] if row else platform, "account": acc, "row": row}
        row = await self.repo.get(user_id)
        if not row:
            raise LinkError(_("Aucun compte Riot lié : utilise /lol lier Nom#TAG."))
        if account:
            row = await self.find_account(user_id, account)
        return {"puuid": row["puuid"], "platform": row["platform"], "row": row,
                "account": {"puuid": row["puuid"], "gameName": row["game_name"], "tagLine": row["tag_line"]}}

    async def _retarget(self, target: dict[str, Any]) -> bool:
        """Cible invalide (puuid périmé) d'un membre lié : répare et met la cible à jour. False sinon."""
        row = target.get("row")
        if not row:
            return False
        new = await self.repair_account(row) or self._migrated.get(row["puuid"])
        fresh = await self.repo.by_puuid(new) if new else None
        if not fresh:
            return False
        target.update(puuid=new, row=fresh, account={"puuid": new, "gameName": fresh["game_name"],
                                                     "tagLine": fresh["tag_line"]})
        return True

    async def profile_data(self, target: dict[str, Any]) -> dict[str, Any]:
        try:
            return await self._profile_data(target)
        except PuuidInvalid:
            if not await self._retarget(target):
                raise
            return await self._profile_data(target)

    async def _profile_data(self, target: dict[str, Any]) -> dict[str, Any]:
        puuid, platform = target["puuid"], target["platform"]
        await self.dd.refresh()
        summoner = await self.riot.summoner(puuid, platform) or {}
        entries = await self.riot.league_entries(puuid, platform)
        data: dict[str, Any] = {"account": target["account"], "platform": platform,
                                "level": summoner.get("summonerLevel"), "icon": summoner.get("profileIconId"),
                                "entries": entries}
        try:
            data["masteries"] = await self.riot.top_mastery(puuid, platform, 3)
        except RiotError:
            data["masteries"] = []
        try:
            data["recent"] = await self.recent_summaries(puuid, platform, 5)
        except RateLimited as exc:
            data["recent"], data["recent_error"] = [], error_text(exc)
        row = target.get("row")
        if row:
            changes = dict(summoner_level=summoner.get("summonerLevel") or row.get("summoner_level"),
                           profile_icon=summoner.get("profileIconId") or row.get("profile_icon"))
            await self.repo.update_account(row["puuid"], **changes)
            await self._apply_rank(row, entries, announce=True)
        return data

    async def last_match(self, target: dict[str, Any]) -> dict[str, Any] | None:
        return (await self.last_match_full(target))[0]

    async def last_match_full(self, target: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """Dernière partie : (résumé, match brut) ; (None, None) si aucune."""
        try:
            ids = await self.riot.match_ids(target["puuid"], target["platform"], count=1)
        except PuuidInvalid:
            if not await self._retarget(target):
                raise
            ids = await self.riot.match_ids(target["puuid"], target["platform"], count=1)
        if not ids:
            return None, None
        await self.dd.refresh()
        m = await self.get_match(ids[0], target["platform"])
        return (logic.summarize(m, target["puuid"]) if m else None), m

    async def live_game(self, target: dict[str, Any]) -> dict[str, Any] | None:
        await self.dd.refresh()
        try:
            return await self.riot.active_game(target["puuid"], target["platform"])
        except PuuidInvalid:
            if not await self._retarget(target):
                raise
            return await self.riot.active_game(target["puuid"], target["platform"])

    async def live_ranks(self, game: dict[str, Any], platform: str) -> dict[str, dict[str, Any] | None]:
        """Rang solo des joueurs d'une partie en cours : puuid → entrée solo ({} = non classé, None = inconnu).

        Cache de rang d'abord, puis au plus LIVE_RANK_CALLS requêtes de fond ; dès que le budget de requêtes
        est bas (RateLimited), les rangs restants sont laissés inconnus (« ? »)."""
        out: dict[str, dict[str, Any] | None] = {}
        calls, stop = 0, False
        for p in game.get("participants") or []:
            puuid = p.get("puuid")
            if not puuid:
                continue
            hit, entries = self.riot.cache.get(("rank", puuid, platform))
            if not hit:
                if stop or calls >= LIVE_RANK_CALLS:
                    out[puuid] = None
                    continue
                calls += 1
                try:
                    entries = await self.riot.league_entries(puuid, platform, background=True)
                except (RateLimited, RiotError) as exc:
                    if isinstance(exc, KeyMissing | KeyRejected):
                        raise
                    stop = isinstance(exc, RateLimited)
                    out[puuid] = None
                    continue
            out[puuid] = logic.entry_for(entries, logic.QUEUE_SOLO) or {}
        return out

    # --- rangs ----------------------------------------------------------------------------------
    async def refresh_rank(self, row: dict[str, Any], *, background: bool = False,
                           announce: bool = True) -> str | None:
        async def fetch(r):
            return await self.riot.league_entries(r["puuid"], r["platform"], fresh=True, background=background)

        try:
            entries, row = await self.with_repair(row, fetch)
        except PuuidInvalid:
            return None
        return await self._apply_rank(row, entries, announce=announce)

    async def announced(self, row: dict[str, Any], cfg: dict[str, Any] | None = None) -> bool:
        """Ce compte est-il annoncé (récaps, live, rangs) ? Tous, ou seulement le principal (option)."""
        cfg = cfg or await self.get_config()
        return bool(row.get("notify")) and (bool(cfg.get("announce_all_accounts", True)) or bool(row.get("is_main")))

    async def _apply_rank(self, row: dict[str, Any], entries: list[dict[str, Any]], *,
                          announce: bool = True) -> str | None:
        """Enregistre le rang du compte ; annonce promotion/rétrogradation (option) et met à jour le rôle de rang."""
        fields = logic.rank_fields(entries)
        change = logic.rank_change(row.get("solo_tier"), row.get("solo_division"),
                                   fields["solo_tier"], fields["solo_division"])
        await self.repo.update_account(row["puuid"], rank_updated_at=logic.now_ts(), **fields)
        await self.record_rank_history(row["user_id"], fields, puuid=row["puuid"])
        new_row = {**row, **fields}
        announceable = change in ("promotion", "relegation") or (change == "placement" and row.get("rank_updated_at"))
        if announceable:
            cfg = await self.get_config()
            if announce and cfg.get("rank_changes_enabled") and await self.announced(row, cfg):
                e = embeds.rank_change(await self._with_acct(new_row), change, fields["solo_tier"],
                                       fields["solo_division"], fields["solo_lp"])
                links = await self.public_links(cfg)
                url = links.player(row["user_id"])
                embeds.add_link(e, _("Voir la fiche du joueur"), url)
                await self._send(cfg, embed=e, **self._link_view([(_("Voir la fiche"), url)]))
        if (row.get("solo_tier") or None) != (fields["solo_tier"] or None):
            await self.sync_member_roles(new_row)
        await self.award_badges(row["user_id"], announce=announce)
        return change

    async def _with_acct(self, row: dict[str, Any]) -> dict[str, Any]:
        """Ligne de compte + « acct » (Riot ID et étiquette) si le membre a plusieurs comptes."""
        if await self.repo.count_accounts(row["user_id"]) > 1:
            return dict(row, acct=logic.account_label(row))
        return row

    async def _with_accts(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [await self._with_acct(r) for r in rows]

    async def role_account(self, user_id: Any) -> dict[str, Any] | None:
        """Compte dont le rang donne le rôle : le principal, ou le meilleur (rank_role_source = best)."""
        cfg = await self.get_config()
        rows = await self.repo.accounts(user_id)
        if not rows:
            return None
        if cfg.get("rank_role_source") == "best":
            picked = logic.member_rows(rows, "best")
            return next((r for r in rows if r["puuid"] == picked[0]["puuid"]), rows[0])
        return rows[0]

    async def sync_member_roles(self, row: dict[str, Any], *, member: Any = None, force: bool = False) -> tuple[set, set]:
        """Rôle de rang (file solo) du compte principal (ou du meilleur compte) : ajoute le rôle du palier,
        retire les autres rôles de rang. Ne crée aucun rôle."""
        cfg = await self.get_config()
        if not cfg.get("rank_roles_enabled") and not force:
            return set(), set()
        mapping = logic.normalize_role_map(cfg.get("rank_roles"))
        if not mapping:
            return set(), set()
        if member is None:
            guild = self.core.guild()
            member = guild.get_member(int(row["user_id"])) if guild else None
        if member is None:
            return set(), set()
        src = await self.role_account(row["user_id"])
        tier = src.get("solo_tier") if src else None
        division = src.get("solo_division") if src else None
        current = [r.id for r in getattr(member, "roles", []) or []]
        to_add, to_remove = logic.rank_role_changes(current, mapping, tier)
        guild = getattr(member, "guild", None)
        if guild is None or not (to_add or to_remove):
            return to_add, to_remove
        label = logic.format_rank(tier, division)
        try:
            add = [r for r in (guild.get_role(int(i)) for i in to_add) if r is not None]
            if add:
                await member.add_roles(*add, reason=f"League of Legends : {label}")
            rm = [r for r in (guild.get_role(int(i)) for i in to_remove) if r is not None]
            if rm:
                await member.remove_roles(*rm, reason=f"League of Legends : {label}")
        except discord.HTTPException as exc:
            log.warning("lol : rôles de rang de %s impossibles (%s)", row["user_id"], exc)
        return to_add, to_remove

    async def sync_all_roles(self) -> int:
        n = 0
        for row in await self.repo.mains():
            add, rm = await self.sync_member_roles(row)
            n += bool(add or rm)
        return n

    # --- publication ----------------------------------------------------------------------------
    async def public_links(self, cfg: dict[str, Any] | None = None) -> PublicLinks:
        """Liens publics autorisés (mêmes règles de visibilité que le site : membres et comptes masqués exclus)."""
        cfg = cfg or await self.get_config()
        base = clean_public_url(cfg.get("public_url", DEFAULT_PUBLIC_URL))
        profiles = bool(cfg.get("public_profiles", True))
        if not base or not profiles:
            return PublicLinks(base, profiles)
        from . import community
        hidden_users = await self.repo.hidden_ids()
        hidden_accounts = await self.repo.hidden_puuids()
        everyone = await self.repo.all()
        hidden = {r["puuid"] for r in everyone if r["user_id"] in hidden_users or r["puuid"] in hidden_accounts}
        groups = logic.group_accounts([r for r in everyone if r["puuid"] not in hidden])
        slugs = community.assign_slugs([accs[0] for accs in groups.values()])
        return PublicLinks(base, profiles, slugs, hidden)

    async def _channel(self, channel_id: Any):
        channel = self.core.channel(channel_id)
        if channel is None and self.core.bot is not None and channel_id:
            try:
                channel = await self.core.bot.fetch_channel(int(channel_id))
            except (discord.HTTPException, ValueError):
                channel = None
        return channel

    @staticmethod
    def live_channel_id(cfg: dict[str, Any]) -> str:
        """Salon des annonces « en partie » ; vide → repli sur le salon des récaps."""
        return str(cfg.get("live_channel") or cfg.get("recap_channel") or DEFAULT_CHANNEL)

    async def _send(self, cfg: dict[str, Any], *, channel_id: Any = None, **kwargs: Any):
        channel = await self._channel(channel_id or cfg.get("recap_channel") or DEFAULT_CHANNEL)
        if channel is None:
            raise RuntimeError(_("salon des annonces introuvable"))
        kwargs.setdefault("allowed_mentions", NO_PING)
        return await channel.send(**kwargs)

    async def post_recap(self, match: dict[str, Any], cfg: dict[str, Any] | None = None,
                         now: float | None = None) -> bool:
        """Publie le récap d'une partie (une seule fois, tous les membres liés et inscrits regroupés)."""
        cfg = cfg or await self.get_config()
        now = now or logic.now_ts()
        mid = (match.get("metadata") or {}).get("matchId") or ""
        trigger = await self.announce_friends(match, cfg)
        if not mid or not trigger:
            return False  # personne de suivi (notify actif) dans la partie : pas de récap
        announced = {f["puuid"] for f in trigger}
        friends = await self.recap_members([p.get("puuid") for p in (match.get("info") or {}).get("participants") or []],
                                           cfg, order=[p.get("puuid") for p in (match.get("info") or {}).get("participants") or []])
        if not await self.repo.record_post(mid, "recap", [f["user_id"] for f in friends], now):
            return False  # déjà publié (anti-doublon)
        for f in friends:
            await self.repo.mark_seen(f["user_id"], [mid], now, puuid=f["puuid"])
        try:
            embed = embeds.recap(match, friends, self.dd)
            links = await self.public_links(cfg)
            detail = links.match(mid, [f["puuid"] for f in friends])
            embeds.add_link(embed, _("Voir le détail de la partie"), detail)
            png, lp = None, {}
            if cfg.get("recap_image", True):
                lp = await self._recap_lp(match, friends)
            found = await self.match_feats(match, friends, cfg, lp, now)
            extra: dict[str, Any] = {}
            found = [(f, x) for f, x in found if f["puuid"] in announced]  # seuls les membres notify sont annoncés
            if found:
                embeds.add_feats(embed, found)
                extra = self._feat_mentions(found)
            extra.update(self._link_view([(_("Voir le détail"), detail)]))
            if cfg.get("recap_image", True):
                png = await self.match_card(match, friends, lp)
            if png:
                embed.set_image(url="attachment://recap.png")
                msg = await self._send(cfg, embed=embed, file=discord.File(io.BytesIO(png), filename="recap.png"),
                                       **extra)
            else:
                msg = await self._send(cfg, embed=embed, **extra)
        except Exception as exc:  # noqa: BLE001
            await self.repo.update_post(mid, status=f"erreur : {error_text(exc)}"[:200])
            await self._post_failed(error_text(exc))
            return False
        self._post_failures = 0
        await self.repo.update_post(mid, message_id=getattr(msg, "id", None),
                                    channel_id=getattr(getattr(msg, "channel", None), "id", None))
        for f in dict.fromkeys(f["user_id"] for f in friends):
            await self.award_badges(f, now=now)
        self.auto_timeline(mid, friends[0]["platform"])
        return True

    @staticmethod
    def _link_view(links: list[tuple[str, str | None]], base: Any = None) -> dict[str, Any]:
        """Arguments « view » (boutons-liens) à passer à l'envoi ; vide s'il n'y a aucun lien."""
        from .views import link_view
        view = link_view(links, base)
        return {"view": view} if view is not None else {}

    async def announce_friends(self, match: dict[str, Any], cfg: dict[str, Any]) -> list[dict[str, Any]]:
        """Comptes annoncés présents dans la partie (tous, ou le principal seulement), avec « acct » si le membre
        a plusieurs comptes (« Exemple#EUW (smurf) »)."""
        linked = {r["puuid"]: r for r in await self.repo.all() if await self.announced(r, cfg)}
        friends = logic.group_friends(match, linked)
        return await self._with_accts(friends)

    async def recap_members(self, puuids: Any, cfg: dict[str, Any],
                            order: list[str] | None = None) -> list[dict[str, Any]]:
        """Tous les comptes liés présents (puuids) à lister dans un récap/annonce : comptes annoncés (notify actif)
        et comptes non annoncés, sauf ceux masqués par /lol prive (membre ou compte). Ordre de « order » si donné."""
        present = set(puuids)
        hidden_users = await self.repo.hidden_ids()
        hidden_accounts = await self.repo.hidden_puuids()
        rows = []
        for r in await self.repo.all():
            if r["puuid"] not in present:
                continue
            if r["user_id"] not in hidden_users and r["puuid"] not in hidden_accounts:  # masqué = invisible, même notifié
                rows.append(r)
        if order:
            rank = {p: i for i, p in enumerate(order)}
            rows.sort(key=lambda r: rank.get(r["puuid"], len(rank)))
        return await self._with_accts(rows)

    def auto_timeline(self, match_id: str, platform: str) -> None:
        """Chronologie d'une partie de la communauté : un chargement « fond » (plafond timeline_loads_per_hour, verrou,
        une seule tentative par délai). Jamais bloquant, jamais d'exception."""
        try:
            detail.timeline_loader(self).spawn(match_id, platform)
        except Exception:  # noqa: BLE001
            log.warning("lol : chronologie automatique impossible", exc_info=True)

    # --- exploits --------------------------------------------------------------------------------
    async def aggregate(self, cfg: dict[str, Any] | None = None) -> bool:
        cfg = cfg or await self.get_config()
        return bool(cfg.get("aggregate_accounts", True))

    async def member_results(self, user_id: Any, match: dict[str, Any]) -> list[bool]:
        """Victoires/défaites enregistrées du membre (tous ses comptes si agrégé) avant cette partie."""
        info = match.get("info") or {}
        mid = (match.get("metadata") or {}).get("matchId") or ""
        sums = []
        for r in await self.repo.member_history(user_id, logic.match_end_ts(info), mid,
                                                main_only=not await self.aggregate()):
            try:
                sums.append(logic.summarize(json.loads(r["data"]), r["puuid"]))
            except ValueError:
                continue
        return logic.results_history(sums)

    async def match_feats(self, match: dict[str, Any], friends: list[dict[str, Any]], cfg: dict[str, Any],
                          lp: dict[str, Any] | None = None,
                          now: float | None = None) -> list[tuple[dict[str, Any], list[dict[str, Any]]]]:
        """Exploits des comptes d'une partie, enregistrés dans lol_feats ; seuls les nouveaux sont renvoyés."""
        if not cfg.get("feats_enabled", True):
            return []
        info = match.get("info") or {}
        mid = (match.get("metadata") or {}).get("matchId") or ""
        kinds = logic.feat_kinds(cfg)
        ts = logic.match_end_ts(info) or now or logic.now_ts()
        out = []
        for f in friends:
            p = logic.participant(match, f["puuid"])
            if p is None:
                continue
            delta = ((lp or {}).get(str(f["user_id"])) or {}).get("delta")
            feats = logic.detect_feats(p, await self.member_results(f["user_id"], match),
                                       duration=logic.duration_seconds(info), queue_id=info.get("queueId"),
                                       lp_delta=delta, kinds=kinds)
            fresh = [x for x in feats
                     if await self.repo.add_feat(f["user_id"], mid, x["feat"], ts, x["detail"], f["puuid"])]
            if fresh:
                out.append((f, fresh))
        return out

    @staticmethod
    def _feat_mentions(found: list[tuple[dict[str, Any], list[dict[str, Any]]]]) -> dict[str, Any]:
        ids = list(dict.fromkeys(str(f["user_id"]) for f, _ in found))
        return {"content": " ".join(f"<@{u}>" for u in ids),
                "allowed_mentions": discord.AllowedMentions(users=[discord.Object(int(u)) for u in ids if u.isdigit()],
                                                            roles=False, everyone=False)}

    async def post_feats(self, match: dict[str, Any], cfg: dict[str, Any] | None = None,
                         now: float | None = None) -> bool:
        """Exploits seuls (récaps désactivés) : embed court et dédié dans le salon des résultats."""
        cfg = cfg or await self.get_config()
        if not cfg.get("feats_enabled", True):
            return False
        friends = await self.announce_friends(match, cfg)
        found = await self.match_feats(match, friends, cfg, None, now) if friends else []
        for uid in dict.fromkeys(f["user_id"] for f in friends):
            await self.award_badges(uid, now=now)
        if not found:
            return False
        try:
            links = await self.public_links(cfg)
            e = embeds.feats(found)
            uids = list(dict.fromkeys(f["user_id"] for f, _ in found))
            if len(uids) == 1:
                embeds.add_link(e, _("Voir la fiche du joueur"), links.player(uids[0]))
            await self._send(cfg, embed=e, **self._feat_mentions(found),
                             **self._link_view([(_("Voir la fiche"), links.player(u)) for u in uids[:5]]))
        except Exception as exc:  # noqa: BLE001
            await self._post_failed(error_text(exc))
            return False
        return True

    # --- progression et badges ---------------------------------------------------------------------
    def today(self, now: float | None = None) -> str:
        return self._local(now or logic.now_ts()).strftime("%Y-%m-%d")

    async def record_rank_history(self, user_id: Any, fields: dict[str, Any], now: float | None = None,
                                  puuid: str | None = None) -> None:
        """Point de rang du jour pour un compte (aucun appel Riot : appelé à chaque lecture de rang)."""
        day = self.today(now)
        for p in progress.history_points(fields):
            await self.repo.add_rank_point(user_id, day, p, puuid)

    async def badge_stats(self, user_id: Any) -> dict[str, Any]:
        """Statistiques du membre : parties, exploits et paliers additionnés sur tous ses comptes
        (option aggregate_accounts), sinon sur le principal seul."""
        agg = await self.aggregate()
        accounts = await self.repo.accounts(user_id)
        main = accounts[0] if accounts else {}
        games = []
        for r in await self.repo.member_games(user_id, main_only=not agg):
            try:
                games.append(logic.summarize(json.loads(r["data"]), r["puuid"]))
            except ValueError:
                continue
        feats = await self.repo.feat_counts(user_id, None if agg else main.get("puuid") or "-")
        others = [a.get("solo_tier") for a in accounts[1:]] if agg else []
        return progress.badge_stats(games, feats, await self.repo.rank_history(user_id),
                                    main.get("solo_tier"), await self.repo.league_counts(user_id),
                                    other_tiers=[t for t in others if t],
                                    challenges=await self.challenge_counts(user_id))

    async def owned_badges(self, user_id: Any) -> dict[str, str | None]:
        per: dict[str, list[str]] = {}
        for r in await self.repo.badges(user_id):
            if r["badge"] in progress.BY_KEY:
                per.setdefault(r["badge"], []).append(r["tier"])
        return {k: progress.best_tier(v) for k, v in per.items()}

    async def award_badges(self, user_id: Any, *, now: float | None = None,
                           announce: bool = True) -> list[tuple[str, str]]:
        """Attribue les badges mérités (anti-doublon en base). La toute première évaluation d'un membre est
        silencieuse (rattrapage de l'historique). Ne lève jamais."""
        try:
            now = now or logic.now_ts()
            if self.reload_state.get("running") or self.import_state.get("running"):
                announce = False  # aucun message pendant un rechargement ou une importation de l'historique
            await self.update_challenges(user_id, now=now, announce=announce)
            first = await self.repo.add_badge(user_id, "_init", "", now)
            stats = await self.badge_stats(user_id)
            new = [(k, t) for k, tiers in progress.evaluate(stats).items() for t in tiers
                   if await self.repo.add_badge(user_id, k, t, now)]
            if new and announce and not first:
                await self.announce_badges(user_id, new, stats)
            return new
        except Exception:  # noqa: BLE001
            log.exception("lol : attribution des badges")
            return []

    async def announce_badges(self, user_id: Any, new: list[tuple[str, str]], stats: dict[str, Any]) -> bool:
        cfg = await self.get_config()
        row = await self.repo.get(user_id)
        if not cfg.get("badges_announce", True) or not row or not row.get("notify"):
            return False
        best: dict[str, str] = {}
        for k, t in new:  # seul le meilleur palier nouvellement débloqué est annoncé
            if k not in best or (t and progress.TIER_NAMES.index(t) > progress.TIER_NAMES.index(best[k])):
                best[k] = t
        try:
            e = embeds.badges_unlocked(row, best, stats)
            url = (await self.public_links(cfg)).player(user_id)
            embeds.add_link(e, _("Voir la fiche du joueur"), url)
            await self._send(cfg, embed=e, **self._link_view([(_("Voir la fiche"), url)]))
        except Exception as exc:  # noqa: BLE001
            log.warning("lol : annonce de badges impossible (%s)", exc)
            return False
        return True

    async def feats_overview(self, user_id: Any = None, limit: int = 10) -> dict[str, Any]:
        """Derniers exploits et compteurs (d'un membre ou de tout le serveur)."""
        puuid = None
        if user_id is not None and not await self.aggregate():
            main = await self.repo.get(user_id)
            puuid = (main or {}).get("puuid") or "-"
        return {"recent": await self.repo.recent_feats(user_id, limit, puuid=puuid),
                "counts": await self.repo.feat_counts(user_id, puuid)}

    async def community_feat_counters(self) -> list[dict[str, Any]]:
        """Compteurs par membre (pentas, quadras, parties parfaites), pour une future page communautaire."""
        per: dict[str, dict[str, Any]] = {}
        names = {r["user_id"]: r.get("display_name") or r.get("game_name") or r["user_id"]
                 for r in await self.repo.all()}
        for r in await self.repo.feat_counts_by_member(logic.FEAT_COUNTERS):
            d = per.setdefault(r["user_id"], {"user_id": r["user_id"], "name": names.get(r["user_id"], r["user_id"]),
                                              **{k: 0 for k in logic.FEAT_COUNTERS}})
            d[r["feat"]] = int(r["n"])
        return sorted(per.values(), key=lambda d: tuple(-d[k] for k in logic.FEAT_COUNTERS) + (d["name"].lower(),))

    async def match_card(self, match: dict[str, Any], friends: list[dict[str, Any]],
                         lp: dict[str, Any] | None = None) -> bytes | None:
        """Carte PNG du récap ; None en cas d'échec (repli sur l'embed texte). Ne lève jamais."""
        try:
            icons = await card.fetch_icons(self.dd, card.icon_keys(match, friends, self.dd))
            data = card.build_card_data(match, friends, self.dd, icons, lp)
            return await asyncio.to_thread(card.render_match_card, data)
        except Exception as exc:  # noqa: BLE001
            log.warning("lol : carte de récap impossible (%s)", exc)
            return None

    async def _recap_lp(self, match: dict[str, Any], friends: list[dict[str, Any]]) -> dict[str, Any]:
        """Variation de LP (classée solo uniquement) : rang enregistré avant → rang rafraîchi. Silencieux si inconnu."""
        out: dict[str, Any] = {}
        if (match.get("info") or {}).get("queueId") != 420:  # classée solo/duo
            return out
        for f in friends[:card.MAX_ROWS]:
            before = await self.repo.by_puuid(f["puuid"]) or f
            if not before.get("solo_tier"):
                continue
            try:
                await self.refresh_rank(before, background=True)
            except Exception:  # noqa: BLE001 — budget de requêtes bas : variation masquée
                continue
            self._rank_fresh.add(f["puuid"])
            out[str(f["user_id"])] = card.lp_change(before, await self.repo.by_puuid(f["puuid"]))
        return out

    async def _post_failed(self, error: str) -> None:
        self._post_failures += 1
        if self._post_failures == ERROR_THRESHOLD:
            e = discord.Embed(title=_("⚔️ Récaps League of Legends en échec"), color=discord.Color.red(),
                              description=_("%(ERROR_THRESHOLD)s publications consécutives ont échoué.", ERROR_THRESHOLD=ERROR_THRESHOLD))
            e.add_field(name="Erreur", value=error[:1024])
            await self.core.emit_log(e, "lol")

    async def announce_live(self, row: dict[str, Any], game: dict[str, Any], cfg: dict[str, Any],
                            now: float) -> bool:
        key = f"live:{row['platform']}_{game.get('gameId')}"
        players = {p.get("puuid") for p in game.get("participants") or []}
        trigger = [r for r in await self.repo.all() if await self.announced(r, cfg) and r["puuid"] in players]
        friends = await self.recap_members(players, cfg) if trigger else []
        if not friends or not await self.repo.record_post(key, "live", [f["user_id"] for f in friends], now):
            return False
        try:
            ranks = await self.live_ranks(game, row["platform"])
        except RiotError:
            ranks = {}
        extra: dict[str, Any] = {}
        if await self.bets_active(cfg) and await self.open_bets(key, game, friends, ranks, cfg, now):
            from .views import bet_view
            extra["view"] = bet_view(key)
        links = await self.public_links(cfg)
        seen: set[str] = set()
        fiches = []
        for f in friends:
            url = links.player(f["user_id"])
            if url and f["user_id"] not in seen:
                seen.add(f["user_id"])
                fiches.append((_("Voir la fiche") if len(friends) == 1 else _("Fiche : %(name)s", name=_name_of(f)), url))
        follow = [(_("Suivre en direct"), links.live([f["puuid"] for f in friends]))]
        extra.update(self._link_view(fiches[:3] + follow, extra.get("view")))
        try:
            msg = await self._send(cfg, channel_id=self.live_channel_id(cfg),
                                   embed=embeds.live(game, friends, self.dd, ranks=ranks), **extra)
        except Exception as exc:  # noqa: BLE001
            await self.repo.update_post(key, status=f"erreur : {error_text(exc)}"[:200])
            return False
        await self.repo.update_post(key, message_id=getattr(msg, "id", None),
                                    channel_id=getattr(getattr(msg, "channel", None), "id", None))
        return True

    def _jump_url(self, channel_id: Any, message_id: Any) -> str:
        guild = self.core.guild() if self.core.bot is not None else None
        gid = getattr(guild, "id", None) or self.core.settings.guild_id
        return f"https://discord.com/channels/{gid}/{channel_id}/{message_id}"

    async def finish_live(self, match: dict[str, Any]) -> bool:
        """Partie terminée : modifie l'annonce « en partie » (résultat + lien vers le récap). Une seule fois."""
        mid = (match.get("metadata") or {}).get("matchId") or ""
        if "_" not in mid:
            return False
        platform, gid = mid.split("_", 1)
        key = f"live:{platform.lower()}_{gid}"
        post = await self.repo.get_post(key)
        if not post or not post.get("message_id") or post.get("status") == "terminée":  # i18n: ok (statut stocké)
            return False
        await self.repo.update_post(key, status="terminée")  # i18n: ok (statut stocké)
        users = [u for u in (post.get("players") or "").split(",") if u]
        linked = {r["puuid"]: r for r in await self.repo.all() if r["user_id"] in users}
        friends = logic.group_friends(match, linked)
        sums = [s for s in (logic.summarize(match, f["puuid"]) for f in friends) if s]
        bet_lines: list[str] = []
        g = await self.bet_game(key)
        if g and g["status"] != "settled":
            team = [s for s in sums if s["team_id"] == g["team_id"]]
            winner = None if (not team or sums[0]["remake"]) else ("w" if team[0]["win"] else "l")
            bet_lines = await self.settle_bets(key, winner)
        if not sums:
            return False
        if sums[0]["remake"]:
            outcome = _("Remake")
        elif len({s["team_id"] for s in sums}) > 1:
            outcome = _("Duel entre amis")
        else:
            outcome = _("Victoire") if sums[0]["win"] else _("Défaite")
        recap = await self.repo.get_post(mid)
        link = (self._jump_url(recap["channel_id"], recap["message_id"])
                if recap and recap.get("message_id") and recap.get("channel_id") else None)
        try:
            channel = await self._channel(post.get("channel_id"))
            msg = await channel.fetch_message(int(post["message_id"]))
            old = msg.embeds[0] if msg.embeds else None
            e = embeds.live_ended(old, outcome, sums[0]["duration_text"], link)
            if bet_lines:
                e.add_field(name=_("💰 Paris"), value="\n".join(bet_lines)[:1024], inline=False)
            links = await self.public_links()
            detail = links.match(mid, [f["puuid"] for f in friends])
            embeds.add_link(e, _("Voir le détail de la partie"), detail)
            await msg.edit(embed=e, view=self._link_view([(_("Voir le détail"), detail)]).get("view"))
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("lol : fin de partie non signalée (%s)", error_text(exc))
            return False

    # --- suivi automatique ------------------------------------------------------------------------
    @staticmethod
    def wanted_seconds(cfg: dict[str, Any]) -> float:
        """Secondes voulues entre deux contrôles d'un membre (member_interval_seconds, borné)."""
        try:
            secs = float(cfg.get("member_interval_seconds") or 0)
        except (TypeError, ValueError):
            secs = 0.0
        if secs <= 0:
            secs = 60.0 * float(cfg.get("member_interval_minutes") or 0.5)
        return min(max(secs, MIN_INTERVAL_SECONDS), MAX_INTERVAL_SECONDS)

    async def get_config(self) -> dict[str, Any]:
        """Config fusionnée ; rétrocompatible : sans member_interval_seconds enregistré, l'ancienne clé en minutes
        (member_interval_minutes) reste appliquée."""
        cfg = await super().get_config()
        row = await self.core.db.get_module_row(self.name)
        stored = (row["config"] if row else None) or {}
        if "member_interval_seconds" not in stored and stored.get("member_interval_minutes"):
            cfg["member_interval_seconds"] = int(float(stored["member_interval_minutes"]) * 60)
        return cfg

    async def effective_interval(self, cfg: dict[str, Any] | None = None) -> float:
        """Minutes entre deux contrôles d'un même membre, relevées si nécessaire pour respecter les limites.

        Budget : le suivi s'autorise BACKGROUND_PER_MIN requêtes/min (50 par 2 min, soit la moitié de la clé de
        développement) ; le limiteur garde en plus 30 requêtes/2 min en réserve pour les commandes. Chaque compte
        coûte ~1,6 requête par contrôle (+1 avec le spectateur) : l'intervalle s'allonge donc avec le nombre de comptes
        (ex. 30 s n'est tenu que jusqu'à ~7 comptes, 1 min jusqu'à ~15)."""
        cfg = cfg or await self.get_config()
        n = await self.repo.count_accounts()  # tous les comptes liés sont suivis (en silence sans notify)
        cost = 1.6 + (1 if cfg.get("live_enabled") else 0)  # ids + parties/rang occasionnels (+ spectateur)
        wanted = self.wanted_seconds(cfg) / 60
        return math.ceil(max(wanted, n * cost / BACKGROUND_PER_MIN) * 100) / 100  # arrondi par excès

    async def tick(self, now: float | None = None, *, max_members: int = 2) -> int:
        """Passage de la boucle (toutes les 10 s) : contrôle au plus max_members comptes dus. Ne lève jamais."""
        try:
            if not await self.is_enabled():
                return 0
            if self.core.bot is not None and not self.core.connected:
                return 0
            async with self.lock:
                return await self._tick(now or logic.now_ts(), max_members)
        except (KeyMissing, KeyRejected) as exc:
            await self._key_problem(exc)
            return 0
        except RateLimited:
            return 0
        except Exception as exc:  # noqa: BLE001
            self.last_tick_error = error_text(exc)
            log.exception("lol : passage du suivi")
            return 0

    async def _key_problem(self, exc: BaseException) -> None:
        self.last_tick_error = error_text(exc)
        if isinstance(exc, KeyRejected) and not self._key_alerted:
            self._key_alerted = True
            e = discord.Embed(title=_("⚔️ Clé API Riot refusée"), color=discord.Color.red(),
                              description=_("Le suivi League of Legends est en pause : la clé a expiré ou est invalide. Renouvelle-la (RIOT_API_KEY ou page du module)."))
            await self.core.emit_log(e, "lol")

    async def _tick(self, now: float, max_members: int) -> int:
        self.last_tick_at = now
        for sweep in (self.bets_sweep, self.duo_sweep, self.duo_voice_sweep):
            try:
                await sweep(now)
            except Exception:  # noqa: BLE001
                log.exception("lol : nettoyage paris/duo")
        try:
            await self.league_tick(now)
        except Exception:  # noqa: BLE001
            log.exception("lol : clôture de saison de la ligue")
        try:
            await self.challenges_tick(now)
        except Exception:  # noqa: BLE001
            log.exception("lol : défis hebdomadaires")
        self.news_tick(now)  # rotation, patch, Clash : tâche de fond, ne lève jamais
        await self.evening_tick(now)  # récap de soirée (désactivé par défaut) : ne lève jamais
        self.weekly_recap_tick(now)  # résumé hebdomadaire (désactivé par défaut) : tâche de fond, ne lève jamais
        if not await self.api_key():
            self.riot.key_state = "missing"
            return 0
        await self.check_key_change()
        cfg = await self.get_config()
        self.backfill_tick(now)  # rattrapage des parties réduites : fond, budget restant seulement, ne lève jamais
        await self.dd.refresh()
        checked = 0
        interval = await self.effective_interval(cfg)
        for row in await self.repo.due(now - interval * 60, limit=max_members * 3):
            if checked >= max_members:
                break
            lim = getattr(self.riot, "limiter", None)
            if lim is not None and lim.wait_time(lim.clock(), True) >= lim.background_max_wait:
                break  # fenêtre de 2 min presque pleine : on ne commence pas un contrôle qui serait interrompu
            # tous les comptes liés sont suivis partie par partie : sans notify, les parties sont enregistrées en
            # silence (aucun récap ni annonce) ; le récap ne part que s'il y a un membre notify dans la partie
            await self.check_member(row, now, cfg)
            checked += 1
        await self._daily(now, cfg)
        await self._weekly(now, cfg)
        self._key_alerted = False
        self.last_tick_error = ""
        return checked

    async def check_member(self, row: dict[str, Any], now: float, cfg: dict[str, Any]) -> int:
        """Contrôle d'un compte ; un puuid invalide est réparé puis le contrôle reprend avec le nouveau. Ne lève
        jamais PuuidInvalid."""
        try:
            return await self._check_member(row, now, cfg)
        except PuuidInvalid:
            new = await self.repair_account(row) or self._migrated.get(row["puuid"])
            fresh = await self.repo.by_puuid(new) if new else None
            if not fresh:
                await self.repo.update_account(row["puuid"], last_checked_at=now)
                return 0
            try:
                return await self._check_member(fresh, now, cfg)
            except PuuidInvalid:
                await self.repo.update_account(fresh["puuid"], last_checked_at=now)
                return 0

    async def _check_member(self, row: dict[str, Any], now: float, cfg: dict[str, Any]) -> int:
        """Nouvelles parties d'un compte inscrit → récaps ; partie en cours (option) ; rang. Renvoie les récaps.

        Tous les comptes du membre sont suivis ; seuls les comptes annoncés (option announce_all_accounts)
        publient récaps et annonces, les autres alimentent exploits, badges et statistiques en silence."""
        uid, puuid, platform = row["user_id"], row["puuid"], row["platform"]
        loud = await self.announced(row, cfg)
        ids = await self.riot.match_ids(puuid, platform, count=5, background=True)
        if not row.get("initialized"):
            # premier contrôle : l'historique existant est marqué vu, rien n'est publié (pas de rafale)
            await self.repo.mark_seen(uid, ids, now, puuid=puuid)
            await self.repo.update_account(puuid, initialized=1, last_checked_at=now)
            for mid in ids:  # ...mais les parties sont enregistrées en base, en silence (statistiques, exploits)
                try:
                    match = await self.get_match(mid, platform, background=True)
                except RateLimited:
                    break  # réserve atteinte : l'importation de l'historique complétera
                except PuuidInvalid:
                    raise
                except RiotError:
                    continue
                if match:
                    await self.record_silently(match, row, cfg, now)
            return 0
        seen = await self.repo.seen(uid, ids, puuid=puuid)
        new_ids = logic.new_match_ids(ids, seen)
        posted, ranked_played = 0, False
        for mid in new_ids:
            await self.repo.mark_seen(uid, [mid], now, puuid=puuid)  # marqué vu avant l'envoi : jamais republié
            match = await self.get_match(mid, platform, background=True)
            if not match:
                continue
            if (match.get("info") or {}).get("queueId") == elo.CUSTOM_QUEUE:
                try:
                    await self.league_auto_detect(match, now)
                except Exception:  # noqa: BLE001
                    log.exception("lol : détection de partie de ligue")
            if (match.get("info") or {}).get("queueId") in logic.RANKED_QUEUES:
                ranked_played = True
            if not loud:
                await self.record_silently(match, row, cfg, now)
            elif cfg.get("recaps_enabled") and logic.is_recent(match, now):
                posted += await self.post_recap(match, cfg, now)
            elif cfg.get("feats_enabled", True) and logic.is_recent(match, now):
                await self.post_feats(match, cfg, now)
            await self.finish_live(match)
        if new_ids and cfg.get("clips_enabled") and cfg.get("clips_auto_attach", True):
            try:
                await self.auto_attach_pending_clips(uid, now=now)
            except Exception:  # noqa: BLE001
                log.exception("lol : association auto des clips")
        rank_old = not row.get("rank_updated_at") or now - float(row["rank_updated_at"]) > 86400
        if puuid in self._rank_fresh:  # déjà rafraîchi pour la variation de LP du récap
            self._rank_fresh.discard(puuid)
            ranked_played = False
            rank_old = False
        if ranked_played or rank_old:
            await self.refresh_rank(row, background=True)
        if cfg.get("live_enabled"):
            game = await self.riot.active_game(puuid, platform, background=True)
            gid = str(game.get("gameId")) if game else None
            from . import live as live_mod
            await live_mod.record(self, row, game, now)  # instantané pour la page publique « En direct »
            if gid and gid != row.get("live_game_id") and loud:
                await self.announce_live(row, game, cfg, now)
            if gid != row.get("live_game_id"):
                await self.repo.update_account(puuid, live_game_id=gid)
        await self.repo.update_account(puuid, last_checked_at=now)
        return posted

    async def record_silently(self, match: dict[str, Any], row: dict[str, Any], cfg: dict[str, Any],
                              now: float) -> None:
        """Exploits et badges d'un compte non annoncé : enregistrés sans aucun message."""
        await self.match_feats(match, [row], cfg, None, now)
        await self.award_badges(row["user_id"], now=now, announce=False)

    def _local(self, now: float) -> datetime:
        try:
            tz = ZoneInfo(self.core.settings.timezone)
        except Exception:  # noqa: BLE001
            tz = clock.TZ
        return datetime.fromtimestamp(now, tz)

    async def _daily(self, now: float, cfg: dict[str, Any]) -> None:
        """Une fois par jour : rôles de rang resynchronisés depuis les rangs enregistrés (aucun appel Riot)."""
        today = self._local(now).strftime("%Y-%m-%d")
        if cfg.get("roles_last_sync") == today:
            return
        await self.update_config(roles_last_sync=today)
        if cfg.get("rank_roles_enabled"):
            await self.sync_all_roles()

    async def _weekly(self, now: float, cfg: dict[str, Any]) -> bool:
        if not cfg.get("weekly_enabled"):
            return False
        local = self._local(now)
        week = local.strftime("%G-W%V")
        if local.weekday() != 0 or local.hour < int(cfg.get("weekly_hour") or 0) or cfg.get("weekly_last") == week:
            return False
        await self.update_config(weekly_last=week)
        return await self.post_weekly(now, cfg)

    async def weekly_data(self, now: float) -> dict[str, Any]:
        notify = {r["user_id"] for r in await self.repo.all() if r.get("notify")}
        games = []
        for r in await self.repo.matches_since(now - 7 * 86400):
            if r["user_id"] not in notify:
                continue
            try:
                s = logic.summarize(json.loads(r["data"]), r["puuid"])
            except ValueError:
                s = None
            if s:
                games.append((r["user_id"], s))
        return logic.weekly_stats(games)

    async def post_weekly(self, now: float, cfg: dict[str, Any]) -> bool:
        stats = await self.weekly_data(now)
        if not stats["games"]:
            return False
        try:
            home = (await self.public_links(cfg)).home
            e = embeds.weekly(stats)
            embeds.add_link(e, _("Voir le site communautaire"), home)
            await self._send(cfg, embed=e, **self._link_view([(_("Voir le site"), home)]))
            return True
        except Exception as exc:  # noqa: BLE001
            await self._post_failed(error_text(exc))
            return False

    # --- équilibreur ------------------------------------------------------------------------------
    async def team_players(self, members: list[tuple[str, str]], use_elo: bool | None = None) -> list[dict[str, Any]]:
        """(user_id, nom) → joueurs de l'équilibreur (valeur = rang solo, sinon valeur des non classés).

        Option « Équilibrer avec l'Elo de la ligue » : un joueur ayant au moins league_min_games matchs internes
        voit sa valeur ajustée par son Elo (elo.balance_value)."""
        cfg = await self.get_config()
        if use_elo is None:
            use_elo = bool(cfg.get("league_balance", True))
        min_games = int(cfg.get("league_min_games") or 0)
        unranked = int(cfg.get("unranked_value") or logic.DEFAULT_UNRANKED_VALUE)
        out = []
        for uid, name in members:
            row = await self.repo.get(uid)
            tier = row.get("solo_tier") if row else None
            value = logic.player_value(tier, row.get("solo_division") if row else None,
                                       row.get("solo_lp") if row else None, unranked)
            out.append({"id": str(uid), "name": name or (row or {}).get("display_name") or str(uid), "value": value,
                        "roles": [r for r in ((row or {}).get("roles_pref") or "").split(",") if r],
                        "linked": row is not None,
                        "label": logic.format_rank(tier, row.get("solo_division") if row else None)
                        if tier else (_("Non classé") if row else _("Non lié"))})
            if use_elo:
                rating, games = await self.player_elo(uid)
                if games >= min_games:
                    out[-1]["value"] = elo.balance_value(value, rating)
                    out[-1]["elo"] = round(rating)
                    out[-1]["label"] += f" · Elo {round(rating)}"
        return out

    async def balance(self, players: list[dict[str, Any]]) -> list[dict[str, Any]]:
        cfg = await self.get_config()
        return logic.balance(players, use_roles=bool(cfg.get("use_roles")),
                             role_weight=int(cfg.get("role_weight") or 150))

    async def leaderboard(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Classement du serveur : un membre une seule fois, sur son principal (leaderboard_source = best : son
        meilleur compte)."""
        cfg = await self.get_config()
        rows = logic.member_rows(await self.repo.all(), str(cfg.get("leaderboard_source") or "main"))
        return logic.leaderboard(rows)

    # --- rechargement de l'historique ---------------------------------------------------------------
    @property
    def reloading(self) -> bool:
        return bool(self.reload_state.get("running"))

    async def reload_progress(self, user_id: Any = None) -> dict[str, Any]:
        total, done = await self.repo.reload_counts(user_id)
        return {**self.reload_state, "total": total, "done": done, "pending": total - done}

    def start_reload(self, user_id: Any = None, *, fresh: bool = False) -> bool:
        """Lance le rechargement en tâche de fond. False si un rechargement est déjà en cours."""
        if self.reloading:
            return False
        self._reload_stop = False
        self.reload_state.update(running=True, status=_("démarrage"), user_id=str(user_id) if user_id else None,
                                 failed=0)
        self._reload_task = asyncio.get_running_loop().create_task(self.run_reload(user_id, fresh=fresh,
                                                                                  _started=True))
        return True

    def stop_reload(self) -> bool:
        if not self.reloading:
            return False
        self._reload_stop = True
        self.reload_state["status"] = _("arrêt demandé")
        return True

    async def run_reload(self, user_id: Any = None, *, fresh: bool = False, _started: bool = False) -> dict[str, Any]:
        """Retélécharge (match-v5) les parties déjà enregistrées pour compléter les champs récents (objets, etc.).

        Aucune partie n'est ajoutée ni dupliquée ; le limiteur et la réserve de requêtes sont respectés (requêtes
        « de fond ») ; la reprise se fait là où le rechargement s'est arrêté ; exploits et badges sont recalculés
        sans aucune annonce. Ne lève jamais."""
        if not _started:
            if self.reloading:
                return self.reload_state
            self._reload_stop = False
            self.reload_state.update(running=True, user_id=str(user_id) if user_id else None, failed=0)
        uid = str(user_id) if user_id else None
        touched: set[str] = set()
        try:
            total, done = await self.repo.reload_counts(uid)
            if fresh or (total and done == total):
                await self.repo.reset_reload(uid)
            targets = await self.repo.reload_targets(uid)
            self.reload_state.update(status=_("en cours"), total=len(targets), done=0)
            blocked, skipped, paused, aborted = 0, 0, False, False
            for t in targets:
                if self._reload_stop:
                    break
                mid = t["match_id"]
                try:
                    raw = await self.riot.match(mid, t["platform"], background=True)
                except RateLimited:
                    blocked += 1
                    skipped += 1
                    if blocked >= 5:
                        paused = True
                        break
                    self.reload_state["status"] = _("attente de la réserve de requêtes")
                    if self.reload_wait:
                        await asyncio.sleep(self.reload_wait)
                    continue
                except (KeyMissing, KeyRejected) as exc:
                    self.reload_state["status"] = _("interrompu : %(error_text)s", error_text=error_text(exc))
                    aborted = True
                    break
                except RiotError:
                    self.reload_state["failed"] += 1
                    continue
                blocked = 0
                if not raw:
                    self.reload_state["failed"] += 1
                    continue
                data = logic.trim_match(raw)
                await self.repo.update_match(mid, data, logic.match_end_ts(data["info"]), logic.now_ts())
                await self.recompute_match(data, touched)
                self.reload_state["done"] += 1
            if self._reload_stop:
                self.reload_state["status"] = _("arrêté (reprise possible)")
            elif paused or skipped:
                self.reload_state["status"] = _("en pause : réserve de requêtes atteinte (reprise possible)")
            elif not aborted:
                self.reload_state["status"] = _("terminé")
            for u in touched:
                await self.award_badges(u, announce=False)
        except Exception as exc:  # noqa: BLE001
            log.exception("lol : rechargement de l'historique")
            self.reload_state["status"] = _("erreur : %(error_text)s", error_text=error_text(exc))
        finally:
            self.reload_state["running"] = False
        return dict(self.reload_state)

    # --- importation de l'historique ------------------------------------------------------------------
    IMPORT_DEFAULT, IMPORT_MAX = 100, 200

    @property
    def importing(self) -> bool:
        return bool(self.import_state.get("running"))

    def import_progress(self) -> dict[str, Any]:
        return dict(self.import_state)

    def start_import(self, user_id: Any = None, count: int | None = None) -> bool:
        """Lance l'importation en tâche de fond. False si une importation est déjà en cours."""
        if self.importing:
            return False
        self._import_stop = False
        self.import_state.update(running=True, status=_("démarrage"), user_id=str(user_id) if user_id else None,
                                 failed=0, total=0, done=0, eta=None, count=self.clamp_import(count))
        self._import_task = asyncio.get_running_loop().create_task(
            self.run_import(user_id, count, _started=True))
        return True

    def stop_import(self) -> bool:
        if not self.importing:
            return False
        self._import_stop = True
        self.import_state["status"] = _("arrêt demandé")
        return True

    @classmethod
    def clamp_import(cls, count: Any) -> int:
        try:
            n = int(count)
        except (TypeError, ValueError):
            n = cls.IMPORT_DEFAULT
        return max(1, min(cls.IMPORT_MAX, n))

    @staticmethod
    def import_chunks(count: int) -> list[tuple[int, int]]:
        """(start, count) des appels d'identifiants : tranches de 100 au plus."""
        return [(s, min(100, count - s)) for s in range(0, count, 100)]

    async def run_import(self, user_id: Any = None, count: int | None = None, *,
                         _started: bool = False) -> dict[str, Any]:
        """Importe les N dernières parties (toutes files) de chaque compte lié absentes de la base.

        Requêtes « de fond » (limiteur et réserve respectés), du plus récent au plus ancien, sans doublon. Les
        parties sont marquées vues : aucun récap, annonce live, exploit ni badge annoncé. Exploits, badges et
        séries sont ensuite recalculés en silence, dans l'ordre chronologique. Reprise : les parties déjà en
        base sont ignorées. Ne lève jamais."""
        count = self.clamp_import(count)
        if not _started:
            if self.importing:
                return self.import_state
            self._import_stop = False
            self.import_state.update(running=True, user_id=str(user_id) if user_id else None, failed=0, total=0,
                                     done=0, eta=None, count=count)
        uid = str(user_id) if user_id else None
        imported: dict[str, dict[str, Any]] = {}
        try:
            self.import_state.update(status=_("liste des parties"), count=count)
            accounts = [a for a in await self.repo.all() if uid is None or str(a["user_id"]) == uid]
            blocked, skipped, paused, aborted = 0, 0, False, False
            todo: dict[str, dict[str, Any]] = {}  # match_id → {platform, owners:[(user_id, puuid)]}
            for acc in accounts:
                got: list[str] = []
                for start, n in self.import_chunks(count):
                    if self._import_stop or paused or aborted:
                        break
                    try:
                        kw = {"start": start} if start else {}

                        async def _ids(r, n=n, kw=kw):
                            return await self.riot.match_ids(r["puuid"], r["platform"], count=n, background=True, **kw)

                        ids, acc = await self.with_repair(acc, _ids)
                    except RateLimited:
                        blocked += 1
                        skipped += 1
                        if blocked >= 5:
                            paused = True
                            break
                        self.import_state["status"] = _("attente de la réserve de requêtes")
                        if self.reload_wait:
                            await asyncio.sleep(self.reload_wait)
                        break
                    except (KeyMissing, KeyRejected) as exc:
                        self.import_state["status"] = _("interrompu : %(error_text)s", error_text=error_text(exc))
                        aborted = True
                        break
                    except RiotError:
                        self.import_state["failed"] += 1
                        break
                    blocked = 0
                    got.extend(ids or [])
                    if len(ids or []) < n:
                        break
                for mid in dict.fromkeys(got):
                    todo.setdefault(mid, {"platform": acc["platform"], "owners": []})["owners"].append(
                        (acc["user_id"], acc["puuid"]))
            self.import_state["total"] = len(todo)
            loop = asyncio.get_running_loop()
            started = loop.time()
            for mid, t in todo.items():
                if self._import_stop or paused or aborted:
                    break
                self.import_state["status"] = _("en cours")
                data = await self.repo.get_match(mid)
                if data is None:
                    try:
                        raw = await self.riot.match(mid, t["platform"], background=True)
                    except RateLimited:
                        blocked += 1
                        skipped += 1
                        if blocked >= 5:
                            paused = True
                            break
                        self.import_state["status"] = _("attente de la réserve de requêtes")
                        if self.reload_wait:
                            await asyncio.sleep(self.reload_wait)
                        continue
                    except (KeyMissing, KeyRejected) as exc:
                        self.import_state["status"] = _("interrompu : %(error_text)s", error_text=error_text(exc))
                        aborted = True
                        break
                    except RiotError:
                        self.import_state["failed"] += 1
                        continue
                    blocked = 0
                    if not raw:
                        self.import_state["failed"] += 1
                        continue
                    data = logic.trim_match(raw)
                    await self.repo.save_match(mid, data, logic.match_end_ts(data["info"]), logic.now_ts(),
                                               complete=True)
                    imported[mid] = data
                now = logic.now_ts()
                if not logic.is_recent(data, now):  # une partie toute fraîche reste au suivi normal (récap)
                    for u, pz in t["owners"]:
                        await self.repo.mark_seen(u, [mid], now, puuid=pz)
                self.import_state["done"] += 1
                left = self.import_state["total"] - self.import_state["done"]
                self.import_state["eta"] = int((loop.time() - started) / self.import_state["done"] * left)
            if self._import_stop:
                self.import_state["status"] = _("arrêté (reprise possible)")
            elif paused or skipped:
                self.import_state["status"] = _("en pause : réserve de requêtes atteinte (reprise possible)")
            elif not aborted:
                self.import_state["status"] = _("terminé")
            await self.recompute_imported(imported)
        except Exception as exc:  # noqa: BLE001
            log.exception("lol : importation de l'historique")
            self.import_state["status"] = _("erreur : %(error_text)s", error_text=error_text(exc))
        finally:
            self.import_state["running"] = False
            self.import_state["eta"] = None
        return dict(self.import_state)

    async def recompute_imported(self, imported: dict[str, dict[str, Any]]) -> None:
        """Exploits puis badges (séries comprises) des parties importées, du plus ancien au plus récent, sans annonce."""
        touched: set[str] = set()
        ordered = sorted(imported.values(), key=lambda m: logic.match_end_ts(m.get("info") or {}))
        for m in ordered:
            await self.recompute_match(m, touched)
        for u in touched:
            await self.award_badges(u, announce=False)

    async def recompute_match(self, match: dict[str, Any], touched: set[str]) -> None:
        """Exploits d'une partie rechargée pour les comptes liés qui y ont joué (aucune annonce)."""
        cfg = await self.get_config()
        linked = {r["puuid"]: r for r in await self.repo.all()}
        friends = logic.group_friends(match, linked)
        if friends:
            await self.match_feats(match, friends, cfg, None, None)
            touched.update(f["user_id"] for f in friends)
