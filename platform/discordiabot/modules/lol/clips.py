"""Capture et stockage local des clips vidéo Discord (fonction Clip) pour les temps forts des parties LoL.

Les vidéos sont téléchargées localement (les liens CDN Discord expirent), bornées en taille, filtrées selon
``/lol prive`` et effacées sur disque lors de la suppression du membre (RGPD).
"""
from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import discord

from discordiabot.config import ROOT
from discordiabot.i18n import _, localize_number
from discordiabot.instance import instance_id

from . import clock, logic

log = logging.getLogger("discordiabot.lol")

CLIPS_CHANNEL = instance_id("LOL_CLIPS_CHANNEL")

CLIPS_MIN_MB = 5
CLIPS_DEFAULT_MB = 100
CLIPS_MAX_MB_LIMIT = 250

CLIPS_DEFAULTS: dict[str, Any] = {
    "clips_enabled": False,
    "clips_channel": CLIPS_CHANNEL,
    "clips_max_mb": CLIPS_DEFAULT_MB,
    "clips_auto_attach": True,
}

CLIPS_SCHEMA = """
CREATE TABLE IF NOT EXISTS lol_clips (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id    TEXT NOT NULL DEFAULT '',
    channel_id  TEXT NOT NULL,
    message_id  TEXT NOT NULL UNIQUE,
    user_id     TEXT NOT NULL,
    match_id    TEXT,
    t_sec       INTEGER,
    title       TEXT NOT NULL DEFAULT '',
    filename    TEXT NOT NULL,
    mime        TEXT NOT NULL DEFAULT 'video/mp4',
    size_bytes  INTEGER NOT NULL DEFAULT 0,
    created_at  REAL NOT NULL,
    recorded_at REAL,
    status      TEXT NOT NULL DEFAULT 'pending'
);
CREATE INDEX IF NOT EXISTS idx_lol_clips_match ON lol_clips(match_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_lol_clips_user ON lol_clips(user_id, created_at DESC);
"""

ALLOWED_EXT: dict[str, str] = {
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
}
MIME_EXT: dict[str, str] = {
    "video/mp4": ".mp4",
    "video/webm": ".webm",
    "video/quicktime": ".mov",
}
CLIP_FILE_RE = re.compile(r"^(?P<id>[0-9]+)\.(?P<ext>mp4|webm|mov)$")
_MENTION_RE = re.compile(r"<(?:@!?\d+|@&\d+|#\d+|a?:\w+:\d+)>")
_URL_RE = re.compile(r"https?://\S+")
_HMS_RE = re.compile(r"(?<!\d)(\d{1,2}):([0-5]\d):([0-5]\d)(?!\d)")
_MS_RE = re.compile(r"(?<!\d)(\d{1,2}):([0-5]\d)(?!\d)")
_M_WORD_RE = re.compile(r"(?<!\d)(\d{1,2})\s*m(?:in)?\s*([0-5]\d)?\s*s?(?!\w)", re.I)
MAX_CLIPS_PER_MSG = 3
AUTO_MATCH_BEFORE_S = 60
AUTO_MATCH_AFTER_S = 20 * 60

_FILENAME_TS_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?<!\d)(20\d{2})[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])[-_ T]+([01]\d|2[0-3])[-_.:h]?([0-5]\d)[-_.:m]?([0-5]\d)(?!\d)", re.I), "ymd"),
    (re.compile(r"(?<!\d)(0[1-9]|[12]\d|3[01])[-_.](0[1-9]|1[0-2])[-_.](20\d{2})[-_ T]+([01]\d|2[0-3])[-_.:h]?([0-5]\d)[-_.:m]?([0-5]\d)(?!\d)", re.I), "dmy"),
    (re.compile(r"(?<!\d)(0[1-9]|[12]\d|3[01])(0[1-9]|1[0-2])(20\d{2})[-_ T]([01]\d|2[0-3])([0-5]\d)([0-5]\d)(?!\d)"), "dmy"),
)


def _resolve_tz(tz: ZoneInfo | str | None) -> ZoneInfo:
    if isinstance(tz, ZoneInfo):
        return tz
    if isinstance(tz, str) and tz.strip():
        try:
            return ZoneInfo(tz.strip())
        except Exception:  # noqa: BLE001
            return clock.TZ
    return clock.TZ


def parse_clip_filename_ts(filename: str, *, tz: ZoneInfo | str | None = None,
                           max_ts: float | None = None) -> float | None:
    """Extrait une date/heure locale depuis le nom du fichier vidéo (ex. ``Clip_-_26122026_194325.mp4``)."""
    stem = Path(str(filename or "").strip()).stem
    if not stem:
        return None
    zone = _resolve_tz(tz)
    for rx, order in _FILENAME_TS_PATTERNS:
        m = rx.search(stem)
        if not m:
            continue
        g = [int(x) for x in m.groups()]
        year, month, day = (g[0], g[1], g[2]) if order == "ymd" else (g[2], g[1], g[0])
        hour, minute, second = g[3], g[4], g[5]
        try:
            ts = datetime(year, month, day, hour, minute, second, tzinfo=zone).timestamp()
        except ValueError:
            continue
        if max_ts is not None and ts > float(max_ts) + 300.0:
            continue
        return ts
    return None


class ClipTooLarge(Exception):
    """Pièce jointe vidéo dépassant le plafond configuré."""


def clips_dir(override: Path | None = None) -> Path:
    """Dossier de stockage local des clips (isolé dans les tests via DISCORDIABOT_CLIPS_DIR)."""
    if override is not None:
        return Path(override)
    env = os.environ.get("DISCORDIABOT_CLIPS_DIR")
    return Path(env) if env else (ROOT / "data" / "clips")


def is_video_attachment(att: Any) -> tuple[str, str] | None:
    """Renvoie ``(ext_sans_point, mime)`` si la pièce jointe est une vidéo acceptée, sinon ``None``."""
    name = str(getattr(att, "filename", "") or "").strip().lower()
    ctype = str(getattr(att, "content_type", "") or "").split(";", 1)[0].strip().lower()
    ext = Path(name).suffix
    if ext in ALLOWED_EXT:
        mime = ctype if ctype in MIME_EXT else ALLOWED_EXT[ext]
        return ext.lstrip("."), mime
    if ctype in MIME_EXT:
        ext2 = MIME_EXT[ctype]
        return ext2.lstrip("."), ctype
    if getattr(getattr(att, "flags", None), "clip", False):
        return "mp4", "video/mp4"
    return None


_MSG_URL_RE = re.compile(
    r"^https?://(?:(?:ptb|canary)\.)?discord(?:app)?\.com/channels/\d+/(\d+)/(\d+)/?$"
)


_ATTACHMENT_URL_RE = re.compile(r"discordapp\.(?:com|net)/attachments/", re.I)


def clamp_clips_max_mb(value: Any) -> int:
    """Borne la taille maximale autorisée par clip entre 5 et 250 Mo."""
    try:
        mb = int(value) if value is not None and str(value).strip() != "" else CLIPS_DEFAULT_MB
    except (TypeError, ValueError):
        mb = CLIPS_DEFAULT_MB
    return max(CLIPS_MIN_MB, min(mb, CLIPS_MAX_MB_LIMIT))


def format_import_summary(res: dict[str, int]) -> tuple[str, str]:
    """Formate le bilan d'import pour le tableau de bord et renvoie ``(message, kind)``."""
    base = _(
        "%(imported)s clip(s) importé(s) sur %(scanned)s message(s) analysé(s).",
        imported=res.get("imported", 0),
        scanned=res.get("scanned", 0),
    )
    if auto := int(res.get("auto_attached") or 0):
        base = f"{base} " + _("%(n)s associé(s) automatiquement.", n=auto)
    reasons: list[str] = []
    if n := int(res.get("too_large") or 0):
        reasons.append(_("%(n)s trop volumineux (max %(max_mb)s Mo)", n=n, max_mb=res.get("max_mb", CLIPS_DEFAULT_MB)))
    if n := int(res.get("unlinked") or 0):
        reasons.append(_("%(n)s d'un membre sans compte LoL lié", n=n))
    if n := int(res.get("already_saved") or 0):
        reasons.append(_("%(n)s déjà importé(s)", n=n))
    if n := int(res.get("failed") or 0):
        reasons.append(_("%(n)s en échec de téléchargement", n=n))
    if not reasons:
        return base, "ok"
    detail = _("Motifs ignorés : %(reasons)s.", reasons=", ".join(reasons))
    level = "error" if res.get("imported", 0) == 0 and (res.get("too_large") or res.get("unlinked") or res.get("failed")) else "ok"
    return f"{base} {detail}", level


def parse_message_ref(raw: str, expected_channel_id: str = "") -> int | None:
    """Extrait un identifiant de message Discord depuis un ID brut ou une URL ``discord.com/channels/...``."""
    val = str(raw or "").strip()
    if not val:
        return None
    if val.isdigit() and 15 <= len(val) <= 22:
        return int(val)
    if _ATTACHMENT_URL_RE.search(val):
        raise ValueError(_("Collez le lien du message Discord (Copier le lien du message), pas le lien direct du fichier."))
    m = _MSG_URL_RE.match(val)
    if not m:
        raise ValueError(_("Lien ou identifiant de message Discord invalide."))
    chan_id, msg_id = m.group(1), m.group(2)
    if expected_channel_id and chan_id != expected_channel_id:
        raise ValueError(_("Ce lien pointe vers un autre salon que celui configuré pour les clips."))
    return int(msg_id)


def _message_video_attachments(message: Any) -> list[Any]:
    """Pièces jointes vidéo du message ou de ses instantanés transférés (Clip Discord)."""
    out = [a for a in (getattr(message, "attachments", None) or ()) if is_video_attachment(a) is not None]
    for snap in getattr(message, "message_snapshots", None) or ():
        for a in getattr(snap, "attachments", None) or ():
            if is_video_attachment(a) is not None:
                out.append(a)
    return out


def _message_note_text(message: Any) -> str:
    content = str(getattr(message, "content", "") or "").strip()
    if content:
        return content
    for snap in getattr(message, "message_snapshots", None) or ():
        sc = str(getattr(snap, "content", "") or "").strip()
        if sc:
            return sc
    return ""


def _message_timestamp(message: Any) -> float:
    created = getattr(message, "created_at", None)
    if created is not None and callable(getattr(created, "timestamp", None)):
        return float(created.timestamp())
    return logic.now_ts()


def parse_clip_note(content: str) -> tuple[str, int | None]:
    """Extrait un titre court et un horodatage optionnel (ex. ``14:32`` ou ``14m32``) depuis un message Discord."""
    raw = str(content or "")
    t_sec: int | None = None
    for rx, mode in ((_HMS_RE, "hms"), (_MS_RE, "ms"), (_M_WORD_RE, "m")):
        m = rx.search(raw)
        if not m:
            continue
        if mode == "hms":
            val = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
        elif mode == "ms":
            val = int(m.group(1)) * 60 + int(m.group(2))
        else:
            val = int(m.group(1)) * 60 + (int(m.group(2)) if m.group(2) else 0)
        if 0 <= val < 7200:
            t_sec = val
            break
    cleaned = _MENTION_RE.sub(" ", raw)
    cleaned = _URL_RE.sub(" ", cleaned)
    cleaned = " ".join(cleaned.split()).strip(" ·-|")
    return cleaned[:120], t_sec


def clip_file_path(filename: str, base_dir: Path | None = None) -> Path | None:
    """Chemin sécurisé d'un clip sur disque (ou ``None`` si nom invalide / hors dossier)."""
    if not CLIP_FILE_RE.match(filename or ""):
        return None
    root = clips_dir(base_dir).resolve()
    path = (root / filename).resolve()
    if root not in path.parents:
        return None
    return path if path.is_file() else None


def format_size(size_bytes: int) -> str:
    mb = max(0, int(size_bytes or 0)) / (1024 * 1024)
    if mb >= 1.0:
        return _("%(mb)s Mo", mb=localize_number(f"{mb:.1f}"))
    kb = max(1, round(max(0, int(size_bytes or 0)) / 1024))
    return _("%(kb)s Ko", kb=kb)


def format_clock(seconds: int | None) -> str:
    if seconds is None or seconds < 0:
        return ""
    s = int(seconds)
    return f"{s // 60}:{s % 60:02d}"


async def download_attachment(att: Any, dest: Path, max_bytes: int) -> int:
    """Télécharge une pièce jointe Discord vers ``dest`` en respectant ``max_bytes``."""
    declared = int(getattr(att, "size", 0) or 0)
    if declared > max_bytes:
        raise ClipTooLarge(f"declared={declared}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    try:
        save_fn = getattr(att, "save", None)
        if callable(save_fn) and getattr(att, "read", None) is None:
            await save_fn(tmp)
        else:
            data = await att.read()
            if len(data) > max_bytes:
                raise ClipTooLarge(f"actual={len(data)}")
            tmp.write_bytes(data)
        size = tmp.stat().st_size
        if size <= 0 or size > max_bytes:
            raise ClipTooLarge(f"disk={size}")
        tmp.replace(dest)
        return size
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


class ClipsMixin:
    """Stockage, association et mise en forme des clips vidéo Discord du module LoL."""

    def clips_folder(self) -> Path:
        return clips_dir(getattr(self, "CLIPS_DIR", None))

    def _clip_max_bytes(self, cfg: dict[str, Any]) -> int:
        return clamp_clips_max_mb(cfg.get("clips_max_mb")) * 1024 * 1024

    def _clip_tz(self) -> ZoneInfo:
        settings = getattr(self.core, "settings", None)
        return _resolve_tz(getattr(settings, "timezone", None))

    async def clip_create(self, *, guild_id: Any, channel_id: Any, message_key: str, user_id: Any,
                          ext: str, mime: str, size_bytes: int, title: str, t_sec: int | None,
                          now: float | None = None, recorded_at: float | None = None) -> dict[str, Any]:
        ts = now if now is not None else logic.now_ts()
        db = self.core.db
        tmp_name = f"pending-{message_key}.{ext}"
        await db.execute(
            "INSERT INTO lol_clips(guild_id, channel_id, message_id, user_id, match_id, t_sec, title, "
            "filename, mime, size_bytes, created_at, recorded_at, status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (str(guild_id or ""), str(channel_id), str(message_key), str(user_id), None, t_sec,
             title[:120], tmp_name, mime, int(size_bytes), ts, recorded_at, "pending"))
        row = await db.fetchone("SELECT * FROM lol_clips WHERE message_id = ?", (str(message_key),))
        clip_id = int(row["id"])
        final_name = f"{clip_id}.{ext}"
        await db.execute("UPDATE lol_clips SET filename = ? WHERE id = ?", (final_name, clip_id))
        row["filename"] = final_name
        return row

    async def clip_get(self, clip_id: int) -> dict[str, Any] | None:
        return await self.core.db.fetchone("SELECT * FROM lol_clips WHERE id = ?", (int(clip_id),))

    async def clip_by_filename(self, filename: str) -> dict[str, Any] | None:
        if not CLIP_FILE_RE.match(filename or ""):
            return None
        return await self.core.db.fetchone("SELECT * FROM lol_clips WHERE filename = ?", (filename,))

    async def clip_attach(self, clip_id: int, match_id: str) -> dict[str, Any] | None:
        await self.core.db.execute(
            "UPDATE lol_clips SET match_id = ?, status = ? WHERE id = ?",
            (match_id, "attached", int(clip_id)))
        return await self.clip_get(clip_id)

    async def clip_discard(self, clip_id: int) -> bool:
        row = await self.clip_get(clip_id)
        if not row:
            return False
        path = clip_file_path(row.get("filename") or "", self.clips_folder())
        if path is not None:
            path.unlink(missing_ok=True)
        await self.core.db.execute(
            "UPDATE lol_clips SET status = ?, match_id = NULL, size_bytes = 0 WHERE id = ?",
            ("ignored", int(clip_id)))
        return True

    async def clip_delete(self, clip_id: int) -> bool:
        row = await self.clip_get(clip_id)
        if not row:
            return False
        path = clip_file_path(row.get("filename") or "", self.clips_folder())
        if path is not None:
            path.unlink(missing_ok=True)
        await self.core.db.execute("DELETE FROM lol_clips WHERE id = ?", (int(clip_id),))
        return True

    async def erase_member_clips(self, user_id: Any) -> None:
        """Supprime les fichiers vidéo sur disque appartenant à ``user_id`` (appelé avant la purge SQLite)."""
        rows = await self.core.db.fetchall("SELECT filename FROM lol_clips WHERE user_id = ?", (str(user_id),))
        folder = self.clips_folder()
        for r in rows:
            path = clip_file_path(r.get("filename") or "", folder)
            if path is not None:
                path.unlink(missing_ok=True)

    async def user_recent_games(self, user_id: Any, limit: int = 5, *, now: float | None = None,
                                before_ts: float | None = None) -> list[dict[str, Any]]:
        """Dernières parties d'un membre autour de ``before_ts`` (ou les plus récentes), pour associer un clip."""
        ts = now if now is not None else logic.now_ts()
        accs = await self.repo.accounts(user_id)
        puuids = {a["puuid"] for a in accs if a.get("puuid")}
        if not puuids:
            return []
        cap = max(1, min(int(limit) * 2, 20))
        rows: list[dict[str, Any]] = []
        if before_ts is not None:
            rows = await self.core.db.fetchall(
                "SELECT DISTINCT s.match_id, s.puuid, m.data, m.game_end FROM lol_matches_seen s "
                "JOIN lol_matches m ON m.match_id = s.match_id "
                "WHERE s.user_id = ? AND m.game_end <= ? ORDER BY m.game_end DESC LIMIT ?",
                (str(user_id), float(before_ts) + 7200.0, max(cap, 20)))
        if not rows:
            rows = await self.core.db.fetchall(
                "SELECT DISTINCT s.match_id, s.puuid, m.data, m.game_end FROM lol_matches_seen s "
                "JOIN lol_matches m ON m.match_id = s.match_id "
                "WHERE s.user_id = ? ORDER BY m.game_end DESC LIMIT ?",
                (str(user_id), cap))
        parsed_games: list[dict[str, Any]] = []
        seen_mids: set[str] = set()
        for r in rows:
            mid = r["match_id"]
            if mid in seen_mids:
                continue
            try:
                parsed = json.loads(r["data"])
                summary = logic.summarize(parsed, r["puuid"])
            except ValueError:
                summary = None
            if not summary:
                continue
            seen_mids.add(mid)
            end_ts = float(summary["end_ts"])
            start_ts = end_ts - int(summary.get("duration") or 0)
            champ = self.dd.champion_name(summary["champion_id"], summary["champion"])
            res = _("Remake") if summary["remake"] else (_("Victoire") if summary["win"] else _("Défaite"))
            ago = logic.ago(end_ts, ts)
            kda = f"{summary['kills']}/{summary['deaths']}/{summary['assists']}"
            parsed_games.append({
                "match_id": mid,
                "champion": champ,
                "result": res,
                "win": bool(summary["win"]),
                "kda": kda,
                "ago": ago,
                "queue": summary["queue"],
                "start_ts": start_ts,
                "end_ts": end_ts,
                "label": f"{champ} · {res} ({kda}) · {ago}",
            })
        if before_ts is not None:
            ref = float(before_ts)
            eligible = [g for g in parsed_games if g["start_ts"] <= ref + 300.0]
            if eligible:
                eligible.sort(
                    key=lambda g: (
                        0 if (g["start_ts"] - AUTO_MATCH_BEFORE_S) <= ref <= (g["end_ts"] + 300.0) else 1,
                        -g["end_ts"],
                    )
                )
                return eligible[:limit]
        return parsed_games[:limit]

    async def find_matching_game(self, user_id: Any, ref_ts: float, *,
                                 now: float | None = None) -> dict[str, Any] | None:
        """Renvoie la partie unique correspondant à ``ref_ts`` (pendant la partie ou dans les 20 min suivantes)."""
        games = await self.user_recent_games(user_id, limit=8, now=now or ref_ts, before_ts=ref_ts)
        in_game = [g for g in games if (g["start_ts"] - AUTO_MATCH_BEFORE_S) <= ref_ts <= (g["end_ts"] + 120.0)]
        if len(in_game) == 1:
            return in_game[0]
        if len(in_game) > 1:
            return None
        recent_after = [
            g for g in games if (g["start_ts"] - AUTO_MATCH_BEFORE_S) <= ref_ts <= (g["end_ts"] + AUTO_MATCH_AFTER_S)
        ]
        return recent_after[0] if len(recent_after) == 1 else None

    async def auto_attach_pending_clips(self, user_id: Any, *, now: float | None = None) -> int:
        """Tente d'associer les clips en attente d'un membre dès qu'une nouvelle partie est enregistrée."""
        rows = await self.core.db.fetchall(
            "SELECT id, created_at, recorded_at FROM lol_clips WHERE user_id = ? AND status = 'pending' AND match_id IS NULL",
            (str(user_id),),
        )
        attached = 0
        for r in rows:
            ref_ts = float(r["recorded_at"] if r["recorded_at"] is not None else r["created_at"])
            match = await self.find_matching_game(user_id, ref_ts, now=now)
            if match:
                await self.clip_attach(int(r["id"]), match["match_id"])
                attached += 1
        return attached

    async def match_clips(self, match_id: str, *, hidden_uids: set[str] | None = None,
                          site: Any = None, now: float | None = None) -> list[dict[str, Any]]:
        """Clips attachés à une partie (hors membres masqués et fichiers absents)."""
        rows = await self.core.db.fetchall(
            "SELECT * FROM lol_clips WHERE match_id = ? AND status = ? "
            "ORDER BY COALESCE(t_sec, 999999) ASC, created_at ASC",
            (match_id, "attached"))
        ts = now if now is not None else (getattr(site, "now", None) or logic.now_ts())
        hidden = hidden_uids or set()
        folder = self.clips_folder()
        out: list[dict[str, Any]] = []
        for r in rows:
            uid = str(r["user_id"])
            if uid in hidden:
                continue
            fn = str(r["filename"] or "")
            if clip_file_path(fn, folder) is None:
                continue
            p = site.player(uid) if site is not None else None
            t_sec = int(r["t_sec"]) if r["t_sec"] is not None else None
            out.append({
                "id": int(r["id"]),
                "filename": fn,
                "src": f"/public/lol/clips/{fn}",
                "mime": str(r["mime"] or "video/mp4"),
                "title": str(r["title"] or ""),
                "t_sec": t_sec,
                "clock": format_clock(t_sec),
                "replay_url": f"/public/lol/partie/{match_id}?t={t_sec}#replay" if t_sec is not None else None,
                "size_label": format_size(int(r["size_bytes"] or 0)),
                "when": logic.ago(float(r["created_at"]), ts),
                "author_name": p["name"] if p else _("Un joueur"),
                "author_url": p["url"] if p else None,
            })
        return out

    async def match_clip_counts(self, match_ids: Iterable[str], *, hidden_uids: set[str] | None = None) -> dict[str, int]:
        mids = [m for m in match_ids if m]
        if not mids:
            return {}
        marks = ",".join("?" for _ in mids)
        rows = await self.core.db.fetchall(
            f"SELECT match_id, user_id, filename FROM lol_clips WHERE status = 'attached' AND match_id IN ({marks})",
            tuple(mids))
        hidden = hidden_uids or set()
        folder = self.clips_folder()
        counts: dict[str, int] = {}
        for r in rows:
            if str(r["user_id"]) in hidden:
                continue
            if clip_file_path(str(r["filename"] or ""), folder) is None:
                continue
            mid = str(r["match_id"])
            counts[mid] = counts.get(mid, 0) + 1
        return counts

    async def recent_clips(self, limit: int = 20, *, now: float | None = None) -> list[dict[str, Any]]:
        ts = now if now is not None else logic.now_ts()
        rows = await self.core.db.fetchall(
            "SELECT c.*, a.display_name, a.game_name FROM lol_clips c "
            "LEFT JOIN lol_accounts a ON a.user_id = c.user_id AND a.is_main = 1 "
            "WHERE c.status != 'ignored' ORDER BY c.created_at DESC LIMIT ?",
            (int(limit),))
        folder = self.clips_folder()
        out = []
        for r in rows:
            fn = str(r["filename"] or "")
            created = float(r["created_at"])
            ref_ts = float(r["recorded_at"]) if r.get("recorded_at") is not None else created
            games = await self.user_recent_games(r["user_id"], limit=8, now=ts, before_ts=ref_ts)
            out.append({
                "id": int(r["id"]),
                "match_id": r["match_id"],
                "title": r["title"] or _("Clip sans titre"),
                "clock": format_clock(r["t_sec"]),
                "status": r["status"],
                "author": r.get("display_name") or r.get("game_name") or r["user_id"],
                "size_label": format_size(int(r["size_bytes"] or 0)),
                "when": logic.ago(created, ts),
                "has_file": clip_file_path(fn, folder) is not None,
                "src": f"/public/lol/clips/{fn}",
                "games": games,
            })
        return out

    async def clip_match_url(self, match_id: str, cfg: dict[str, Any] | None = None) -> str | None:
        c = cfg or await self.get_config()
        from .module import clean_public_url
        base = clean_public_url(c.get("public_url"))
        return f"{base}/public/lol/partie/{match_id}#clips" if base else None

    async def _ingest_clip_message(self, message: Any, *, reply: bool = True,
                                     stats: dict[str, int] | None = None) -> int:
        def _bump(key: str) -> None:
            if stats is not None:
                stats[key] = stats.get(key, 0) + 1

        author = getattr(message, "author", None)
        if author is None or getattr(author, "bot", False) or getattr(message, "guild", None) is None:
            return 0
        atts = _message_video_attachments(message)
        if not atts:
            return 0
        if not await self.is_enabled():
            return 0
        cfg = await self.get_config()
        if not cfg.get("clips_enabled", False):
            return 0
        target_chan = str(cfg.get("clips_channel") or "").strip()
        ch = getattr(message, "channel", None)
        ch_ids = {str(getattr(ch, "id", "")), str(getattr(ch, "parent_id", "") or "")}
        if not target_chan or target_chan not in ch_ids:
            return 0
        accounts = await self.repo.accounts(author.id)
        if not accounts:
            _bump("unlinked")
            log.info("lol : clip ignoré sur message %s (membre %s sans compte LoL lié)",
                     getattr(message, "id", "?"), author.id)
            return 0
        max_bytes = self._clip_max_bytes(cfg)
        max_mb = max_bytes // (1024 * 1024)
        auto_attach = bool(cfg.get("clips_auto_attach", True))
        msg_ts = _message_timestamp(message)
        tz = self._clip_tz()
        title, t_sec = parse_clip_note(_message_note_text(message))
        saved = 0
        folder = self.clips_folder()
        for idx, att in enumerate(atts[:MAX_CLIPS_PER_MSG]):
            parsed = is_video_attachment(att)
            if parsed is None:
                continue
            ext, mime = parsed
            msg_key = f"{message.id}" if idx == 0 else f"{message.id}:{idx}"
            if await self.core.db.fetchone("SELECT 1 AS x FROM lol_clips WHERE message_id = ?", (msg_key,)):
                _bump("already_saved")
                continue
            declared = int(getattr(att, "size", 0) or 0)
            if declared > max_bytes:
                _bump("too_large")
                log.info("lol : clip ignoré sur message %s (%.1f Mo > limite %s Mo)",
                         getattr(message, "id", "?"), declared / (1024 * 1024), max_mb)
                continue
            rec_ts = parse_clip_filename_ts(getattr(att, "filename", ""), tz=tz, max_ts=msg_ts)
            ref_ts = rec_ts if rec_ts is not None else msg_ts
            clip = await self.clip_create(
                guild_id=message.guild.id, channel_id=message.channel.id, message_key=msg_key,
                user_id=author.id, ext=ext, mime=mime, size_bytes=0, title=title, t_sec=t_sec,
                now=msg_ts, recorded_at=rec_ts)
            dest = folder / clip["filename"]
            try:
                size = await download_attachment(att, dest, max_bytes)
            except ClipTooLarge:
                _bump("too_large")
                log.info("lol : clip ignoré sur message %s (taille > limite %s Mo)",
                         getattr(message, "id", "?"), max_mb)
                await self.clip_delete(int(clip["id"]))
                continue
            except Exception as exc:  # noqa: BLE001
                _bump("failed")
                log.warning("lol : téléchargement clip %s impossible (%s)", clip["id"], exc.__class__.__name__)
                await self.clip_delete(int(clip["id"]))
                continue
            await self.core.db.execute("UPDATE lol_clips SET size_bytes = ? WHERE id = ?", (size, int(clip["id"])))
            matched = await self.find_matching_game(author.id, ref_ts, now=msg_ts) if auto_attach else None
            if matched:
                await self.clip_attach(int(clip["id"]), matched["match_id"])
                _bump("auto_attached")
            saved += 1
            _bump("imported")
            if not reply:
                continue
            from .views import ClipPickView
            recent = await self.user_recent_games(author.id, limit=5, now=msg_ts, before_ts=ref_ts)
            if matched:
                url = await self.clip_match_url(matched["match_id"], cfg)
                view = ClipPickView(
                    self, int(clip["id"]), str(author.id), recent,
                    attached_match=matched["match_id"], match_url=url,
                )
                text = _(
                    "🎬 **Clip importé et associé automatiquement** à **%(label)s** (`%(match_id)s`).",
                    label=matched["label"],
                    match_id=matched["match_id"],
                )
            else:
                view = ClipPickView(self, int(clip["id"]), str(author.id), recent)
                if recent:
                    text = _("🎬 **Clip récupéré** — à quelle partie l'associer pour les temps forts ?")
                else:
                    text = _("🎬 **Clip récupéré** — aucune partie récente trouvée pour l'associer pour le moment.")
            if title:
                text += f"\n> {title}"
            if t_sec is not None:
                text += f" (`{format_clock(t_sec)}`)"
            try:
                await message.reply(text, view=view, mention_author=False, allowed_mentions=discord.AllowedMentions.none())
            except Exception as exc:  # noqa: BLE001
                log.info("lol : réponse clip non envoyée (%s)", exc.__class__.__name__)
        return saved

    async def handle_clip_message(self, message: Any, *, reply: bool = True) -> int:
        """Capture les clips vidéo postés dans le salon configuré et propose de les associer à une partie."""
        return await self._ingest_clip_message(message, reply=reply)

    async def import_clips_history(self, *, limit: int = 100, message_ref: str = "") -> dict[str, int]:
        """Importe en silence les clips déjà postés dans le salon configuré (sans poster sur Discord)."""
        if not await self.is_enabled():
            raise ValueError(_("Le module LoL est désactivé."))
        cfg = await self.get_config()
        if not cfg.get("clips_enabled", False):
            raise ValueError(_("La capture des clips Discord est désactivée."))
        target_chan = str(cfg.get("clips_channel") or "").strip()
        if not target_chan.isdigit():
            raise ValueError(_("Aucun salon configuré pour les clips Discord."))
        msg_id = parse_message_ref(message_ref, target_chan)
        bot = self.core.bot
        channel = bot.get_channel(int(target_chan))
        if channel is None:
            channel = await bot.fetch_channel(int(target_chan))
        if channel is None:
            raise ValueError(_("Salon Discord introuvable."))
        scanned = 0
        stats = {"imported": 0, "auto_attached": 0, "too_large": 0, "unlinked": 0, "already_saved": 0, "failed": 0}
        if msg_id is not None:
            msg = await channel.fetch_message(msg_id)
            scanned = 1
            await self._ingest_clip_message(msg, reply=False, stats=stats)
        else:
            cap = max(1, min(int(limit), 200))
            async for msg in channel.history(limit=cap):
                scanned += 1
                await self._ingest_clip_message(msg, reply=False, stats=stats)
        return {"scanned": scanned, "max_mb": clamp_clips_max_mb(cfg.get("clips_max_mb")), **stats}
