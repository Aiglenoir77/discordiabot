"""Commandes /radio et événements vocaux du module Musique & radios."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.app_commands import locale_str
from discord.ext import commands

from discordiabot.i18n import _, ngettext

from . import logic
from .module import DISABLED
from .views import queue_embed, stations_embed

if TYPE_CHECKING:
    from .module import MusicModule

log = logging.getLogger("discordiabot.music")


class MusicCog(commands.Cog, name="Musique & radios"):

    def __init__(self, module: "MusicModule"):
        self.module = module
        self.core = module.core

    def _our_guild(self, guild: discord.Guild | None) -> bool:
        return guild is not None and guild.id == self.core.settings.guild_id

    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before: discord.VoiceState,
                                    after: discord.VoiceState) -> None:
        if not self._our_guild(member.guild):
            return
        try:
            await self.module.handle_voice_state(member, before, after)
        except Exception:
            log.exception("on_voice_state_update (radio)")

    async def station_autocomplete(self, interaction: discord.Interaction,
                                   current: str) -> list[app_commands.Choice[str]]:
        try:
            stations = await self.module.repo.list(enabled_only=True)
        except Exception:
            return []
        return [app_commands.Choice(name=logic.choice_label(s), value=str(s["id"]))
                for s in logic.match_stations(stations, current)]

    async def library_autocomplete(self, interaction: discord.Interaction,
                                   current: str) -> list[app_commands.Choice[str]]:
        try:
            tracks = await self.module.repo.list_tracks()
            playlists = await self.module.repo.list_playlists()
        except Exception:
            return []
        q = logic.fold(current).strip()
        out: list[app_commands.Choice[str]] = []
        for p in playlists:
            if not q or q in logic.fold(p["name"]):
                with self.module.member_locale(interaction):
                    count = ngettext("%(n)s titre", "%(n)s titres", p["n"])
                out.append(app_commands.Choice(name=f"📜 {p['name']} ({count})"[:100], value=f"p:{p['id']}"))
        for t in tracks:
            hay = logic.fold(f"{t['artist']} {t['title']} {t['album']}")
            if not q or all(w in hay for w in q.split()):
                label = f"{t['artist']} – {t['title']}" if t["artist"] else t["title"]
                out.append(app_commands.Choice(name=label[:100], value=f"t:{t['id']}"))
        return out[:25]

    async def _guard(self, interaction: discord.Interaction, coro) -> None:
        try:
            await coro
        except Exception:
            log.exception("Commande /radio")
            try:
                with self.module.member_locale(interaction):
                    text = _("Une erreur est survenue.")
                await self.module.reply(interaction, text)
            except Exception:
                pass

    async def jouer(self, interaction: discord.Interaction, station: app_commands.Range[str, 1, 200]) -> None:
        await self._guard(interaction, self.module.command_play(interaction, station))

    async def url(self, interaction: discord.Interaction, lien: app_commands.Range[str, 8, 500]) -> None:
        await self._guard(interaction, self.module.command_url(interaction, lien))

    async def stop(self, interaction: discord.Interaction) -> None:
        await self._guard(interaction, self.module.command_stop(interaction))

    async def volume(self, interaction: discord.Interaction, niveau: app_commands.Range[int, 0, 150]) -> None:
        await self._guard(interaction, self.module.command_volume(interaction, level=niveau))

    async def info(self, interaction: discord.Interaction) -> None:
        async def run():
            if not await self.module.is_enabled():
                with self.module.member_locale(interaction):
                    text = str(DISABLED)
                await self.module.reply(interaction, text)
                return
            payload = await self.module.info_payload()
            kwargs = {"embed": payload["embed"], "ephemeral": False}
            if payload["view"] is not None:
                kwargs["view"] = payload["view"]
            await self.module.reply(interaction, **kwargs)
        await self._guard(interaction, run())

    async def liste(self, interaction: discord.Interaction) -> None:
        async def run():
            if not await self.module.is_enabled():
                with self.module.member_locale(interaction):
                    text = str(DISABLED)
                await self.module.reply(interaction, text)
                return
            stations = await self.module.repo.list()
            with self.module.member_locale(interaction):
                embed = stations_embed(stations)
            await self.module.reply(interaction, embed=embed)
        await self._guard(interaction, run())

    # --- /musique -----------------------------------------------------------------------------------
    async def m_jouer(self, interaction: discord.Interaction, titre: app_commands.Range[str, 1, 200]) -> None:
        await self._guard(interaction, self.module.command_library(interaction, titre))

    async def m_file(self, interaction: discord.Interaction) -> None:
        async def run():
            if not await self.module.is_enabled():
                with self.module.member_locale(interaction):
                    text = str(DISABLED)
                await self.module.reply(interaction, text)
                return
            with self.module.member_locale(interaction):
                embed = queue_embed(self.module.state_dict())
            await self.module.reply(interaction, embed=embed)
        await self._guard(interaction, run())

    async def m_suivant(self, interaction: discord.Interaction) -> None:
        await self._guard(interaction, self.module.command_queue_action(interaction, "next"))

    async def m_pause(self, interaction: discord.Interaction) -> None:
        await self._guard(interaction, self.module.command_queue_action(interaction, "pause"))

    async def m_reprendre(self, interaction: discord.Interaction) -> None:
        await self._guard(interaction, self.module.command_queue_action(interaction, "resume"))

    async def m_boucle(self, interaction: discord.Interaction, mode: str | None = None) -> None:
        await self._guard(interaction, self.module.command_queue_action(interaction, "loop", mode))

    async def m_melanger(self, interaction: discord.Interaction) -> None:
        await self._guard(interaction, self.module.command_queue_action(interaction, "shuffle"))
