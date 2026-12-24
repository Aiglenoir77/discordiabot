"""Fonctions pures de formatage des messages de bienvenue / départ."""
from __future__ import annotations

import re
from typing import Any, Mapping

import discord

from discordiabot.i18n import lazy_gettext

_VAR = re.compile(r"\{(\w+)\}")

#: variables disponibles et leur description (affichées sur la page web)
VARIABLES = {
    "user": lazy_gettext("mention du membre (@pseudo)"),
    "username": lazy_gettext("nom du membre, sans mention"),
    "server": lazy_gettext("nom du serveur"),
    "count": lazy_gettext("nombre de membres du serveur"),
}

SAMPLE_VALUES = {
    "user": "@Raymond",
    "username": "Raymond",
    "server": lazy_gettext("Mon Serveur"),
    "count": "17",
}

DEFAULT_COLOR = "#5865F2"


def render_template(text: str, values: Mapping[str, Any]) -> str:
    """Remplace {nom} par values[nom] ; les accolades inconnues sont laissées telles quelles."""

    def repl(match: re.Match) -> str:
        key = match.group(1)
        return str(values[key]) if key in values else match.group(0)

    return _VAR.sub(repl, text or "")


def member_values(member: Any, guild: Any | None = None) -> dict[str, str]:
    """Valeurs des variables pour un membre (objet discord.Member ou factice équivalent)."""
    guild = guild if guild is not None else getattr(member, "guild", None)
    count = getattr(guild, "member_count", None)
    if count is None and guild is not None:
        count = len(getattr(guild, "members", []) or [])
    return {
        "user": getattr(member, "mention", ""),
        "username": getattr(member, "display_name", None) or getattr(member, "name", ""),
        "server": getattr(guild, "name", "") if guild is not None else "",
        "count": str(count if count is not None else ""),
    }


def parse_color(value: Any, default: str = DEFAULT_COLOR) -> int:
    text = str(value or "").strip().lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", text):
        text = default.lstrip("#")
    return int(text, 16)


def normalize_color(value: Any, default: str = DEFAULT_COLOR) -> str:
    return f"#{parse_color(value, default):06X}"


def clean_id(value: Any) -> str:
    text = str(value or "").strip()
    return text if text.isdigit() else ""


def parse_id_list(values: Any) -> list[str]:
    """Liste d'ids (liste de formulaire ou texte séparé par virgules/espaces), dédoublonnée, ordre conservé."""
    if isinstance(values, str):
        values = re.split(r"[\s,;]+", values)
    out: list[str] = []
    for v in values or []:
        cid = clean_id(v)
        if cid and cid not in out:
            out.append(cid)
    return out


def build_join_message(
    cfg: Mapping[str, Any], values: Mapping[str, Any], avatar_url: str | None = None
) -> tuple[str | None, discord.Embed | None]:
    """(contenu, embed) du message d'arrivée selon le mode configuré."""
    text = render_template(cfg.get("join_text") or "", values)
    if cfg.get("join_mode") != "embed":
        return text[:2000], None
    embed = discord.Embed(
        title=render_template(cfg.get("join_title") or "", values)[:256] or None,
        description=text[:4096],
        colour=parse_color(cfg.get("join_color")),
    )
    if cfg.get("join_thumbnail") and avatar_url:
        embed.set_thumbnail(url=avatar_url)
    return None, embed
