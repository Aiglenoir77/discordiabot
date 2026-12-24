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
    radio = app_commands.Group(name=locale_str("radio"), description=locale_str("Écouter une radio dans ton salon vocal"),
                               guild_only=True)
    musique = app_commands.Group(name=locale_str("musique"),
                                 description=locale_str("Écouter la bibliothèque musicale du serveur"),
                                 guild_only=True)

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

    @radio.command(name=locale_str("jouer"), description=locale_str("Lancer une radio dans ton salon vocal"))
    @app_commands.describe(station=locale_str("Nom ou catégorie de la station"))
    @app_commands.rename(station=locale_str("station"))
    @app_commands.autocomplete(station=station_autocomplete)
    async def jouer(self, interaction: discord.Interaction, station: app_commands.Range[str, 1, 200]) -> None:
        await self._guard(interaction, self.module.command_play(interaction, station))

    @radio.command(name=locale_str("url"), description=locale_str("Jouer un lien de flux audio (Icecast, MP3, m3u, pls…)"))
    @app_commands.describe(lien=locale_str("Adresse http(s) du flux ou de la liste de lecture"))
    @app_commands.rename(lien=locale_str("lien"))
    async def url(self, interaction: discord.Interaction, lien: app_commands.Range[str, 8, 500]) -> None:
        await self._guard(interaction, self.module.command_url(interaction, lien))

    @radio.command(name=locale_str("stop"), description=locale_str("Arrêter la radio et libérer le salon vocal"))
    async def stop(self, interaction: discord.Interaction) -> None:
        await self._guard(interaction, self.module.command_stop(interaction))

    @radio.command(name=locale_str("volume"), description=locale_str("Régler le volume de la radio (0 à 150)"))
    @app_commands.describe(niveau=locale_str("Volume en pourcentage, de 0 à 150"))
    @app_commands.rename(niveau=locale_str("niveau"))
    async def volume(self, interaction: discord.Interaction, niveau: app_commands.Range[int, 0, 150]) -> None:
        await self._guard(interaction, self.module.command_volume(interaction, level=niveau))

    @radio.command(name=locale_str("info"), description=locale_str("Afficher la radio en cours avec ses commandes"))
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

    @radio.command(name=locale_str("liste"), description=locale_str("Lister les stations disponibles"))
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
    @musique.command(name=locale_str("jouer"),
                     description=locale_str("Jouer un titre ou une liste de la bibliothèque (ajout à la file)"))
    @app_commands.describe(titre=locale_str("Titre, artiste ou liste de lecture"))
    @app_commands.rename(titre=locale_str("titre"))
    @app_commands.autocomplete(titre=library_autocomplete)
    async def m_jouer(self, interaction: discord.Interaction, titre: app_commands.Range[str, 1, 200]) -> None:
        await self._guard(interaction, self.module.command_library(interaction, titre))

    @musique.command(name=locale_str("file"), description=locale_str("Afficher la file d'attente"))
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

    @musique.command(name=locale_str("suivant"), description=locale_str("Passer au titre suivant"))
    async def m_suivant(self, interaction: discord.Interaction) -> None:
        await self._guard(interaction, self.module.command_queue_action(interaction, "next"))

    @musique.command(name=locale_str("pause"), description=locale_str("Mettre la lecture en pause"))
    async def m_pause(self, interaction: discord.Interaction) -> None:
        await self._guard(interaction, self.module.command_queue_action(interaction, "pause"))

    @musique.command(name=locale_str("reprendre"), description=locale_str("Reprendre la lecture"))
    async def m_reprendre(self, interaction: discord.Interaction) -> None:
        await self._guard(interaction, self.module.command_queue_action(interaction, "resume"))

    @musique.command(name=locale_str("boucle"), description=locale_str("Répéter le titre, la file, ou rien"))
    @app_commands.describe(mode=locale_str("Mode de répétition (vide : mode suivant)"))
    @app_commands.rename(mode=locale_str("mode"))
    @app_commands.choices(mode=[app_commands.Choice(name=locale_str("Sans répétition"), value="off"),
                                app_commands.Choice(name=locale_str("Répéter le titre"), value="track"),
                                app_commands.Choice(name=locale_str("Répéter la file"), value="queue")])
    async def m_boucle(self, interaction: discord.Interaction, mode: str | None = None) -> None:
        await self._guard(interaction, self.module.command_queue_action(interaction, "loop", mode))

    @musique.command(name=locale_str("melanger"), description=locale_str("Mélanger les titres à venir"))
    async def m_melanger(self, interaction: discord.Interaction) -> None:
        await self._guard(interaction, self.module.command_queue_action(interaction, "shuffle"))
