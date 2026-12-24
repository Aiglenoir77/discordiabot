"""Recherche de duo : /lol duo, suggestions de membres compatibles, vocal duo temporaire (DuoMixin)."""
from __future__ import annotations

import logging
from typing import Any

import discord

from . import logic
from discordiabot.instance import instance_id
from discordiabot.i18n import _, lazy_gettext

log = logging.getLogger("discordiabot.lol")

DEFAULT_DUO_CHANNEL = instance_id("LOL_DUO_CHANNEL")
DUO_DEFAULTS: dict[str, Any] = {
    "duo_channel": DEFAULT_DUO_CHANNEL,
    "duo_voice_category": "",  # vide : catégorie « ──[ SALONS VOCAUX ]── » cherchée par nom
}
DUO_TTL = 2 * 3600
QUEUES = {"solo": lazy_gettext("Classée solo/duo"), "flex": lazy_gettext("Classée flexible"), "normal": lazy_gettext("Normale"), "clash": "Clash"}

DUO_SCHEMA = """
CREATE TABLE IF NOT EXISTS lol_duo_requests (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     TEXT NOT NULL,
    role        TEXT NOT NULL,
    slot        TEXT NOT NULL DEFAULT '',
    queue       TEXT NOT NULL DEFAULT 'solo',
    created_at  REAL NOT NULL,
    expires_at  REAL NOT NULL,
    channel_id  TEXT,
    message_id  TEXT,
    status      TEXT NOT NULL DEFAULT 'open',
    partner_id  TEXT
);
CREATE TABLE IF NOT EXISTS lol_duo_prefs (
    user_id TEXT PRIMARY KEY,
    notify  INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS lol_duo_voice (
    channel_id TEXT PRIMARY KEY,
    request_id INTEGER NOT NULL,
    created_at REAL NOT NULL
);
"""


class DuoError(Exception):
    """Action de duo impossible (message prêt à afficher)."""


def _tier_index(tier: str | None) -> int | None:
    t = (tier or "").upper()
    return logic.TIERS.index(t) if t in logic.TIERS else None


def duo_compatible(requester: dict[str, Any], role: str, candidate: dict[str, Any], queue: str) -> bool:
    """Postes complémentaires (d'après /lol postes) et, en solo, écart de rang d'au plus un palier."""
    prefs = [r for r in (candidate.get("roles_pref") or "").split(",") if r]
    if not prefs or not any(r != role for r in prefs):
        return False
    if queue == "solo":
        a, b = _tier_index(requester.get("solo_tier")), _tier_index(candidate.get("solo_tier"))
        if a is None or b is None or abs(a - b) > 1:
            return False
    return True


class DuoMixin:
    async def set_duo_notify(self, user_id: Any, on: bool) -> None:
        await self.core.db.execute("INSERT INTO lol_duo_prefs(user_id, notify) VALUES (?, ?) "
                                   "ON CONFLICT(user_id) DO UPDATE SET notify = excluded.notify",
                                   (str(user_id), int(bool(on))))

    async def duo_notify_ids(self) -> set[str]:
        return {r["user_id"] for r in await self.core.db.fetchall("SELECT user_id FROM lol_duo_prefs WHERE notify = 1")}

    async def duo_request(self, rid: Any) -> dict[str, Any] | None:
        return await self.core.db.fetchone("SELECT * FROM lol_duo_requests WHERE id = ?", (int(rid),))

    async def duo_suggestions(self, user_id: Any, role: str, queue: str) -> list[dict[str, Any]]:
        me = await self.repo.get(user_id) or {}
        return [r for r in await self.repo.mains()
                if str(r["user_id"]) != str(user_id) and duo_compatible(me, role, r, queue)]

    async def create_duo(self, user_id: Any, role: str, slot: str = "", queue: str = "solo", *,
                         now: float | None = None) -> tuple[dict[str, Any], list[dict[str, Any]], set[str]]:
        """Enregistre une demande ; renvoie (demande, suggestions, ids à mentionner)."""
        now = now or logic.now_ts()
        if role not in logic.ROLES:
            raise DuoError(_("Poste inconnu."))
        queue = queue if queue in QUEUES else "solo"
        if queue == "solo" and not (await self.repo.get(user_id) or {}).get("solo_tier"):
            raise DuoError(_("Pour la solo/duo, lie un compte classé avec `/lol lier Nom#TAG`."))
        rid = await self.core.db.execute(
            "INSERT INTO lol_duo_requests(user_id, role, slot, queue, created_at, expires_at) VALUES (?,?,?,?,?,?)",
            (str(user_id), role, (slot or "")[:80], queue, now, now + DUO_TTL))
        sugg = (await self.duo_suggestions(user_id, role, queue))[:5]
        notify = await self.duo_notify_ids()
        return await self.duo_request(rid), sugg, {str(r["user_id"]) for r in sugg if str(r["user_id"]) in notify}

    def duo_text(self, req: dict[str, Any], sugg: list[dict[str, Any]], ping: set[str]) -> str:
        if req.get("queue") == "clash":
            txt = (_("🏆 <@%(user_id)s> cherche une équipe pour le **Clash** (poste : %(get)s)", user_id=req['user_id'], get=logic.position_name(req['role'])))
            if req.get("slot"):
                txt += f" · {req['slot']}"
            txt += _("\nDemande valable jusqu'à <t:%(ts)s:t>.", ts=int(req['expires_at']))
            return txt
        txt = (_("🎮 <@%(user_id)s> cherche un duo en **%(get)s** (poste : %(get_2)s)", user_id=req['user_id'], get=QUEUES.get(req['queue'], req['queue']), get_2=logic.position_name(req['role'])))
        if req.get("slot"):
            txt += _(" · créneau : %(slot)s", slot=req['slot'])
        txt += _("\nDemande valable jusqu'à <t:%(ts)s:t>.", ts=int(req['expires_at']))
        if sugg:
            names = [f"<@{r['user_id']}>" if str(r["user_id"]) in ping else (r.get("display_name") or r["game_name"])
                     for r in sugg]
            txt += _("\nMembres compatibles : ") + ", ".join(names)
        return txt

    async def accept_duo(self, rid: Any, user_id: Any, *, now: float | None = None) -> dict[str, Any]:
        now = now or logic.now_ts()
        req = await self.duo_request(rid)
        if not req:
            raise DuoError(_("Demande introuvable."))
        if str(req["user_id"]) == str(user_id):
            raise DuoError(_("C'est ta propre demande."))
        if req["status"] != "open" or now > float(req["expires_at"]):
            raise DuoError(_("Cette demande n'est plus disponible."))
        conn = self.core.db.conn
        cur = await conn.execute("UPDATE lol_duo_requests SET status = 'accepted', partner_id = ? "
                                 "WHERE id = ? AND status = 'open'", (str(user_id), int(rid)))
        await conn.commit()
        if cur.rowcount != 1:
            raise DuoError(_("Cette demande n'est plus disponible."))
        return await self.duo_request(rid)

    async def duo_sweep(self, now: float) -> int:
        """Demandes expirées (2 h) : fermées, bouton retiré du message (au mieux)."""
        rows = await self.core.db.fetchall(
            "SELECT * FROM lol_duo_requests WHERE status = 'open' AND expires_at < ?", (now,))
        for r in rows:
            await self.core.db.execute("UPDATE lol_duo_requests SET status = 'expired' WHERE id = ?", (r["id"],))
            if r.get("message_id") and self.core.bot is not None:
                try:
                    ch = await self._channel(r["channel_id"])
                    msg = await ch.fetch_message(int(r["message_id"]))
                    await msg.edit(content=msg.content + _("\n⌛ Demande expirée."), view=None)
                except Exception:  # noqa: BLE001
                    pass
        return len(rows)

    def _duo_category(self, guild: Any, cfg: dict[str, Any]) -> Any:
        cid = str(cfg.get("duo_voice_category") or "")
        for cat in getattr(guild, "categories", []) or []:
            if (cid and str(cat.id) == cid) or (not cid and "SALONS VOCAUX" in (cat.name or "").upper()):  # i18n: ok
                return cat
        return None

    async def create_duo_voice(self, rid: Any, user_id: Any, guild: Any = None, *,
                               now: float | None = None) -> Any:
        now = now or logic.now_ts()
        req = await self.duo_request(rid)
        if not req or req["status"] != "accepted":
            raise DuoError(_("Ce duo n'est pas encore formé."))
        if str(user_id) not in (str(req["user_id"]), str(req["partner_id"])):
            raise DuoError(_("Seuls les deux joueurs du duo peuvent créer le vocal."))
        if await self.core.db.fetchone("SELECT 1 AS x FROM lol_duo_voice WHERE request_id = ?", (int(rid),)):
            raise DuoError(_("Le vocal duo existe déjà."))
        guild = guild or self.core.guild()
        if guild is None:
            raise DuoError(_("Serveur introuvable."))
        cfg = await self.get_config()
        names = []
        for u in (req["user_id"], req["partner_id"]):
            m = guild.get_member(int(u)) if hasattr(guild, "get_member") else None
            names.append(getattr(m, "display_name", None) or "?")
        channel = await guild.create_voice_channel(f"🎮 Duo {names[0]} & {names[1]}"[:100],
                                                   category=self._duo_category(guild, cfg), user_limit=2,
                                                   reason="Vocal duo League of Legends")
        await self.core.db.execute("INSERT INTO lol_duo_voice(channel_id, request_id, created_at) VALUES (?,?,?)",
                                   (str(channel.id), int(rid), now))
        return channel

    async def duo_voice_check(self, channel: Any) -> bool:
        """Supprime un vocal duo vide (seulement ceux créés par le bot). Renvoie True si supprimé."""
        if channel is None or getattr(channel, "members", None):
            return False
        if not await self.core.db.fetchone("SELECT 1 AS x FROM lol_duo_voice WHERE channel_id = ?", (str(channel.id),)):
            return False
        try:
            await channel.delete(reason="Vocal duo vide")
        except discord.NotFound:
            pass
        except discord.HTTPException as exc:
            log.warning("lol : vocal duo non supprimé (%s)", exc)
            return False
        await self.core.db.execute("DELETE FROM lol_duo_voice WHERE channel_id = ?", (str(channel.id),))
        return True

    async def duo_voice_sweep(self, now: float) -> None:
        """Vocaux duo restés vides 10 min après leur création (personne n'est venu)."""
        if self.core.bot is None:
            return
        for r in await self.core.db.fetchall("SELECT * FROM lol_duo_voice WHERE created_at < ?", (now - 600,)):
            ch = self.core.channel(r["channel_id"])
            if ch is None:
                await self.core.db.execute("DELETE FROM lol_duo_voice WHERE channel_id = ?", (r["channel_id"],))
            else:
                await self.duo_voice_check(ch)
