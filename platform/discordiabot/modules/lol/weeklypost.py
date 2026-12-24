"""Récap hebdomadaire sur Discord : une seule publication par semaine, désactivé par défaut (``weekly_recap_enabled``).

Le lundi, à partir de ``weekly_recap_hour`` (fuseau de l'instance), la semaine ISO écoulée est annoncée dans le salon des récaps
(sinon celui des actus), une seule fois (``news_claim`` « weekly:AAAA-Www », persistant). Un redémarrage manqué est rattrapé
pendant 24 h. Rien n'est publié si la semaine compte moins de ``weekly.MIN_WEEK_GAMES`` parties. Le bilan du coach IA est
ajouté s'il est disponible (généré ici si l'IA est activée) ; indisponible ou rejeté, le récap part sans lui, jamais bloqué.
Aucune donnée nouvelle ; les membres et comptes masqués sont exclus par ``Site``.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from . import coach, embeds, evenings, logic, weekly
from discordiabot.i18n import _

log = logging.getLogger("discordiabot.lol")
CHECK_EVERY = 300.0       # secondes entre deux vérifications (boucle du suivi)
CATCH_UP = 24 * 3600.0    # un récap manqué (redémarrage) est encore publié dans ce délai
DEFAULT_HOUR = 10


class WeeklyRecapMixin:
    _weekly_next = 0.0
    _weekly_task: Any = None
    weekly_state: dict[str, Any] = {}

    def weekly_due(self, now: float, cfg: dict[str, Any]) -> tuple[str, float] | None:
        """(semaine à annoncer, instant d'échéance) si ``now`` est dans la fenêtre « lundi à l'heure dite + 24 h »."""
        try:
            hour = max(0, min(int(cfg.get("weekly_recap_hour", DEFAULT_HOUR)), 23))
        except (TypeError, ValueError):
            hour = DEFAULT_HOUR
        cur = weekly.week_key(now)
        loc = evenings.local(weekly.week_bounds(cur)[0])
        due = loc.replace(hour=hour, minute=0, second=0, microsecond=0).timestamp()
        if due <= now < due + CATCH_UP:
            return weekly.shift_key(cur, -1), due
        return None

    def weekly_recap_tick(self, now: float | None = None) -> bool:
        """Appelé par la boucle : lance la vérification en tâche de fond (jamais bloquant, ne lève jamais)."""
        try:
            now = now if now is not None else logic.now_ts()
            if now < self._weekly_next or (self._weekly_task and not self._weekly_task.done()):
                return False
            self._weekly_next = now + CHECK_EVERY
            if self.core.bot is None or not self.core.connected:
                return False
            self._weekly_task = asyncio.get_running_loop().create_task(self.weekly_recap_run(now))
            return True
        except Exception:  # noqa: BLE001
            return False

    async def weekly_recap_run(self, now: float | None = None, *, force_key: str | None = None) -> str | None:
        """Publie la semaine écoulée si c'est le moment, activé et pas déjà fait. Renvoie la clé publiée. Ne lève jamais."""
        now = now if now is not None else logic.now_ts()
        try:
            cfg = await self.get_config()
            if not cfg.get("weekly_recap_enabled", False):
                return None
            due = self.weekly_due(now, cfg)
            if due is None and force_key is None:
                return None
            return await self._post_week(force_key or due[0], now, cfg)
        except Exception as exc:  # noqa: BLE001
            log.warning("lol : récap hebdomadaire (%s)", exc.__class__.__name__)
            return None

    async def weekly_ai_text(self, site: Any, W: dict[str, Any], cfg: dict[str, Any], *, generate: bool) -> str | None:
        """Bilan IA de la semaine : texte en cache, sinon (si ``generate`` et IA activée) généré avec les garde-fous du coach
        (verrou, limite horaire partagée, validation par phrase). Renvoie None si indisponible ; ne lève jamais."""
        try:
            s = coach.ollama.settings(cfg)
            if not s["enabled"] or s["url_error"] or not s["url"]:
                return None
            facts, scope, key, spec = await weekly.ai_context(site, W)
            svc = coach.of(self)
            v = await svc.view(cfg, key, scope, insufficient=False)
            if v["state"] == "ready":
                return v["text"]
            if not generate or v["state"] == "pending":
                return None
            if await svc.generate(key, scope, facts, spec=spec) in ("ok", "cached"):
                row = await self.repo.ai_get(key)
                return row["text"] if row else None
        except Exception:  # noqa: BLE001
            log.info("lol : bilan IA hebdomadaire indisponible")
        return None

    async def _post_week(self, key: str, now: float, cfg: dict[str, Any]) -> str | None:
        from .public import Site  # import tardif : public importe ce module

        claim = f"weekly:{key}"
        if await self.news_seen(claim):
            return None
        site = await Site(self).load()
        site.now = now
        res = await weekly.load(site, key)
        W = res["W"]
        if W is None or W["n"] < weekly.MIN_WEEK_GAMES:
            await self.news_claim(claim, "weekly", now)  # semaine trop calme : rien à annoncer, on n'y revient pas
            return None
        notify = {str(r["user_id"]) for r in site.accounts if r.get("notify")}
        if not notify & set(W["members"]):
            return None  # aucun membre suivi (notify) cette semaine : rien n'est annoncé
        if not await self.news_claim(claim, "weekly", now):
            return None
        try:
            ai = await self.weekly_ai_text(site, W, cfg, generate=True)
            links = await self.public_links(cfg)
            url = f"{links.base}{weekly.BASE}/semaine?s={key}" if links.base and links.profiles else None
            embed = embeds.week_recap(weekly.embed_data(site, W), url, ai)
            channel = cfg.get("recap_channel") or cfg.get("news_channel")
            await self._send(cfg, channel_id=channel, embed=embed, **self._link_view([(_("Voir la semaine"), url)]))
        except Exception as exc:  # noqa: BLE001
            log.info("lol : récap hebdomadaire non publié (%s)", exc.__class__.__name__)
            await self.news_release(claim)
            return None
        return key
