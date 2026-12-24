"""Module d'exemple « hello » : le plus petit module complet (commande slash, page web, table, migration).

Deux façons de le charger :
  * dossier : ``DISCORDIABOT_EXTRA_MODULES=/chemin/vers/examples/hello`` (le dossier qui CONTIENT ``hello/``) ;
  * paquet pip : ``pip install ./examples/hello`` (entry point ``discordiabot.modules``).
Un module tiers est désactivé par défaut : activez-le depuis le tableau de bord.
"""
from __future__ import annotations

from typing import Any

from discord import Interaction, app_commands
from discord.ext import commands
from fastapi import APIRouter, Request

from discordiabot.api import Module
from discordiabot.web.deps import flash, redirect, render

MAX_GREETING = 200


class HelloCog(commands.Cog, name="Bonjour"):
    def __init__(self, module: "HelloModule"):
        self.module = module

    @app_commands.command(name="hello", description="Dit bonjour")
    async def hello(self, interaction: Interaction) -> None:
        if not await self.module.is_enabled():
            await interaction.response.send_message("Ce module est désactivé.", ephemeral=True)
            return
        message, _ = await self.module.greet(interaction.user.id, interaction.user.display_name)
        await interaction.response.send_message(message)


class HelloModule(Module):
    name = "hello"
    title = "Bonjour"
    description = "Exemple de module : la commande /hello salue le membre et compte ses saluts."
    icon = "👋"
    version = "1.0.0"
    author = "DiscordiaBot"
    license = "AGPL-3.0-or-later"
    group = "Exemples"
    requires_core = ">=1,<2"
    default_config: dict[str, Any] = {"greeting": "Bonjour {user} !"}
    # Version 0 du schéma ; toute évolution ultérieure va dans ``migrations`` (voir README, « Migrations de schéma »).
    schema = "CREATE TABLE IF NOT EXISTS hello_greetings (user_id TEXT PRIMARY KEY, n INTEGER NOT NULL DEFAULT 0);"
    migrations = ("ALTER TABLE hello_greetings ADD COLUMN last_at TEXT;",)

    async def greet(self, user_id: int | str, display_name: str) -> tuple[str, int]:
        """Enregistre un salut et renvoie (message, nombre total de saluts du membre)."""
        await self.core.db.execute(
            "INSERT INTO hello_greetings(user_id, n, last_at) VALUES (?, 1, datetime('now')) "
            "ON CONFLICT(user_id) DO UPDATE SET n = n + 1, last_at = datetime('now')", (str(user_id),))
        row = await self.core.db.fetchone("SELECT n FROM hello_greetings WHERE user_id = ?", (str(user_id),))
        greeting = str((await self.get_config()).get("greeting") or self.default_config["greeting"])
        # replace et non format : le texte vient d'un formulaire, il ne doit jamais pouvoir évaluer d'expression
        return greeting.replace("{user}", display_name), int(row["n"])

    def cog(self) -> commands.Cog:
        return HelloCog(self)

    def router(self) -> APIRouter:
        router = APIRouter()

        @router.get("")
        async def index(request: Request):
            cfg = await self.get_config()
            top = await self.core.db.fetchall("SELECT user_id, n FROM hello_greetings ORDER BY n DESC LIMIT 20")
            return render(request, "hello/index.html", module=self, enabled=await self.is_enabled(),
                          greeting=cfg["greeting"], top=top, max_greeting=MAX_GREETING)

        @router.post("/save")
        async def save(request: Request):
            form = await request.form()
            greeting = str(form.get("greeting") or "").strip()
            if not greeting or len(greeting) > MAX_GREETING:
                flash(request, f"Le message doit faire entre 1 et {MAX_GREETING} caractères.", "error")
            else:
                await self.update_config(greeting=greeting)
                flash(request, "Message enregistré.")
            return redirect("/modules/hello")

        return router


MODULE = HelloModule
