"""Récap de fin de soirée sur Discord : une seule publication par soirée, désactivé par défaut (``evening_recap_enabled``).

Même mécanisme que les actus (salon des récaps, ``news_claim`` persistant comme anti-doublon, lien en bouton). Aucune donnée
nouvelle : uniquement les parties en base ; les membres et comptes masqués sont exclus par ``Site``.
"""
from __future__ import annotations

import logging
from typing import Any

from . import embeds, evenings, logic, soirees
from discordiabot.i18n import _

log = logging.getLogger("discordiabot.lol")
CHECK_EVERY = 300.0  # secondes entre deux vérifications
MAX_AGE = 12 * 3600  # une soirée plus ancienne n'est jamais annoncée (activation tardive, rattrapage)
MIN_GAMES = 2  # une partie isolée a déjà son récap


class EveningMixin:
    _evening_next = 0.0

    async def evening_tick(self, now: float | None = None, *, force: bool = False) -> list[str]:
        """Publie les soirées terminées (aucune partie depuis 90 min) pas encore annoncées. Ne lève jamais."""
        now = now if now is not None else logic.now_ts()
        try:
            if not force and now < self._evening_next:
                return []
            self._evening_next = now + CHECK_EVERY
            cfg = await self.get_config()
            if not cfg.get("evening_recap_enabled", False):
                return []
            return await self._post_evenings(now, cfg)
        except Exception as exc:  # noqa: BLE001
            log.warning("lol : récap de soirée (%s)", exc.__class__.__name__)
            return []

    async def _post_evenings(self, now: float, cfg: dict[str, Any]) -> list[str]:
        from .public import Site  # import tardif : public importe ce module

        site = await Site(self).load()
        site.now = now
        built = await soirees.load(site)
        notify = {str(r["user_id"]) for r in site.accounts if r.get("notify")}
        links = await self.public_links(cfg)
        done: list[str] = []
        for ev in reversed(built):  # la plus ancienne d'abord
            if ev["end"] + evenings.GAP > now or ev["end"] < now - MAX_AGE or ev["n_played"] < MIN_GAMES:
                continue
            if not notify & set(ev["members"]):
                continue  # aucun membre suivi (notify) dans la soirée : rien n'est annoncé
            key = f"evening:{ev['id']}"
            if not await self.news_claim(key, "evening", now):
                continue
            try:
                url = f"{links.base}/public/lol/soiree/{ev['id']}" if links.base and links.profiles else None
                embed = embeds.evening(soirees.embed_data(site, ev), url)
                await self._send(cfg, embed=embed, **self._link_view([(_("Voir la soirée"), url)]))
            except Exception as exc:  # noqa: BLE001
                log.info("lol : soirée non publiée (%s)", exc.__class__.__name__)
                await self.news_release(key)
                continue
            done.append(ev["id"])
        return done
