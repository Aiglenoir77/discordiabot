"""Réparation automatique des puuid Riot invalides (clé API regénérée : HTTP 400 « Exception decrypting »).

Les puuid sont chiffrés par clé d'API. Quand la clé change, les puuid enregistrés avec l'ancienne clé échouent :
on retrouve le nouveau puuid via account-v1 (Riot ID) puis on le migre dans toutes les tables, sans perte."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import discord

from discordiabot.i18n import _

from . import logic
from .riot import KeyMissing, KeyRejected, PuuidInvalid, RateLimited, RiotError, _fingerprint

log = logging.getLogger("discordiabot.lol")

REPAIR_COOLDOWN = 600.0  # un essai de réparation par compte et par 10 minutes


class RepairMixin:
    """Réparation, vérification globale et détection de changement de clé (mélangé à LolModule)."""

    def _repair_init(self) -> None:
        self._repair_at: dict[str, float] = {}
        self._migrated: dict[str, str] = {}  # ancien puuid → nouveau (réparé pendant la tâche en cours)
        self._key_fp_seen: str | None = None
        self.verify_gap = 1.5  # secondes entre deux comptes (vérification étalée)
        self.verify_state: dict[str, Any] = {"running": False, "status": "inactif", "checked": 0, "total": 0,
                                             "repaired": 0, "relink": 0}
        self._verify_task: asyncio.Task | None = None
        self.repair_clock = time.time

    async def repair_account(self, row: dict[str, Any] | str, *, force: bool = False) -> str | None:
        """Tente de réparer un compte dont le puuid est invalide. Renvoie le nouveau puuid, ou None.

        Ne lève jamais. force=True (bouton « Réparer ») ignore le délai de 10 minutes."""
        try:
            old = row if isinstance(row, str) else row["puuid"]
            cur = await self.repo.by_puuid(old)
            if cur is None:
                return self._migrated.get(old)
            now = self.repair_clock()
            last = self._repair_at.get(old)
            if not force and last is not None and now - last < REPAIR_COOLDOWN:
                return None
            self._repair_at[old] = now
            cfg = await self.get_config()
            platform = logic.normalize_platform(cur.get("platform") or cfg.get("platform"))
            try:
                acc = await self.riot.account_by_riot_id(cur["game_name"], cur["tag_line"], platform,
                                                         fresh=True, background=not force)
            except (KeyMissing, KeyRejected, RateLimited, RiotError):
                return None  # panne passagère : on réessaiera après le délai
            if not acc or not acc.get("puuid"):
                await self._mark_relink(cur, _("Riot ID introuvable (compte renommé ou transféré)"))
                return None
            new = acc["puuid"]
            if new == old:
                if cur.get("relink"):
                    await self.repo.update_account(old, relink=0)
                return None
            other = await self.repo.by_puuid(new)
            if other is not None and other["user_id"] != cur["user_id"]:
                await self._mark_relink(cur, _("le nouveau puuid est déjà lié à un autre membre"))
                return None
            try:
                moved = await self.repo.migrate_puuid(old, new)
            except Exception as exc:  # noqa: BLE001 — transaction annulée, rien n'est perdu
                log.warning("lol : migration du puuid impossible : %s", exc)
                return None
            await self.repo.update_account(new, relink=0, game_name=acc.get("gameName") or cur["game_name"],
                                           tag_line=acc.get("tagLine") or cur["tag_line"])
            self._migrated[old] = new
            self._repair_at.pop(old, None)
            self.riot.cache.drop_value(old)
            self._rank_fresh.discard(old)
            with self.server_locale():  # journal du staff : langue du serveur
                e = discord.Embed(title=_("⚔️ Compte Riot réparé"), color=discord.Color.green(),
                                  description=_("**%(riot_id)s** : l'identifiant Riot enregistré n'était plus valide "
                                                "(clé API changée). Nouvel identifiant retrouvé, %(n)s ligne(s) migrée(s), "
                                                "aucune donnée perdue.",
                                                riot_id=logic.format_riot_id(cur['game_name'], cur['tag_line']),
                                                n=sum(moved.values())))
            await self.core.emit_log(e, "lol")
            return new
        except Exception:  # noqa: BLE001
            log.exception("lol : réparation du puuid")
            return None

    async def _mark_relink(self, row: dict[str, Any], reason: str) -> None:
        """Compte à re-lier : on arrête de le suivre ; journalisé une seule fois (à la transition)."""
        if row.get("relink"):
            return
        await self.repo.update_account(row["puuid"], relink=1)
        with self.server_locale():  # journal du staff : langue du serveur
            e = discord.Embed(title=_("⚔️ Compte Riot à re-lier"), color=discord.Color.orange(),
                              description=_("**%(riot_id)s** : %(reason)s. Le suivi de ce compte est suspendu ; "
                                            "le membre doit le re-lier (ou utilise « Réparer » dans le tableau de bord).",
                                            riot_id=logic.format_riot_id(row['game_name'], row['tag_line']), reason=reason))
        try:
            await self.core.emit_log(e, "lol")
        except Exception:  # noqa: BLE001
            log.exception("lol : journal du compte à re-lier")

    async def with_repair(self, row: dict[str, Any], fn):
        """Exécute fn(row) ; sur PuuidInvalid, répare le compte puis réessaie une fois avec le nouveau puuid.

        Renvoie (résultat, ligne utilisée) ; lève PuuidInvalid seulement si la réparation est impossible."""
        try:
            return await fn(row), row
        except PuuidInvalid:
            new = await self.repair_account(row) or self._migrated.get(row["puuid"])
            fresh = await self.repo.by_puuid(new) if new else None
            if not fresh:
                raise
            return await fn(fresh), fresh

    # --- vérification globale ----------------------------------------------------------------------
    async def verify_all(self, *, manual: bool = False, user_id: Any = None) -> dict[str, Any]:
        """Un appel léger par compte ; répare les puuid invalides. Étalée (verify_gap), requêtes de fond. Ne lève jamais."""
        if self.verify_state["running"]:
            return dict(self.verify_state)
        rows = [r for r in await self.repo.all() if user_id is None or str(r["user_id"]) == str(user_id)]
        self.verify_state.update(running=True, status="en cours", checked=0, total=len(rows), repaired=0, relink=0)  # i18n: ok
        try:
            for i, row in enumerate(rows):
                if i and self.verify_gap and not manual:
                    await asyncio.sleep(self.verify_gap)
                try:
                    await self.riot.summoner(row["puuid"], row["platform"], fresh=True, background=not manual)
                    if row.get("relink"):
                        await self.repo.update_account(row["puuid"], relink=0)
                except PuuidInvalid:
                    new = await self.repair_account(row, force=manual)
                    if new:
                        self.verify_state["repaired"] += 1
                    else:
                        cur = await self.repo.by_puuid(row["puuid"])
                        if cur and cur.get("relink"):
                            self.verify_state["relink"] += 1
                except (KeyMissing, KeyRejected) as exc:
                    self.verify_state["status"] = _("interrompu : %(reason)s", reason=exc)
                    break
                except RateLimited:
                    self.verify_state["status"] = _("interrompu : réserve de requêtes atteinte")
                    break
                except Exception:  # noqa: BLE001
                    log.exception("lol : vérification d'un compte")
                self.verify_state["checked"] += 1
            else:
                self.verify_state["status"] = _("terminé")
        finally:
            self.verify_state["running"] = False
        return dict(self.verify_state)

    def start_verify(self, *, manual: bool = False) -> bool:
        """Lance verify_all en tâche de fond (False si déjà en cours)."""
        if self.verify_state["running"] or (self._verify_task and not self._verify_task.done()):
            return False
        self._verify_task = asyncio.get_running_loop().create_task(self.verify_all(manual=manual))
        return True

    async def check_key_change(self, *, startup: bool = False) -> bool:
        """Clé API différente de la précédente empreinte (ou démarrage) → vérification en fond. Ne lève jamais."""
        try:
            key = await self.api_key()
            if not key:
                return False
            fp = _fingerprint(key)
            if self._key_fp_seen == fp and not startup:
                return False
            self._key_fp_seen = fp
            cfg = await self.get_config()
            changed = cfg.get("key_fp") != fp
            if changed:
                await self.update_config(key_fp=fp)
            if changed or startup:
                return self.start_verify()
        except Exception:  # noqa: BLE001
            log.exception("lol : détection de changement de clé")
        return False
