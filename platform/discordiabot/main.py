"""Point d'entrée : python -m discordiabot.main  (bot + interface web dans la même boucle)."""
from __future__ import annotations

import asyncio
import logging

import discord
import uvicorn

from discordiabot.config import load_settings
from discordiabot.core import Core
from discordiabot.web import logins
from discordiabot.web.app import create_app

log = logging.getLogger("discordiabot")


async def run_bot(core: Core, token: str) -> None:
    """Démarre le bot. Un refus de Discord que relancer ne corrigerait pas (jeton, intents) laisse le tableau de bord
    ouvert, pour que la page Configuration explique quoi faire ; toute autre erreur arrête le processus."""
    try:
        await core.bot.start(token)
        return
    except discord.LoginFailure:
        core.bot_error = "token"
        log.error("Discord refuse DISCORD_TOKEN : corrigez .env puis redémarrez. Le tableau de bord reste ouvert.")
    except discord.PrivilegedIntentsRequired:
        core.bot_error = "intents"
        extra = " et Presence Intent (ou mettez PRESENCE_INTENT=0)" if getattr(getattr(core, "settings", None), "presence_intent", False) else ""
        log.error("Activez Server Members Intent, Message Content Intent%s dans le portail développeur, puis redémarrez. "
                  "Le tableau de bord reste ouvert.", extra)
    await core.bot.close()
    await asyncio.Event().wait()


async def forget_logins(core: Core, every: float = 3600) -> None:
    """Efface chaque heure les connexions trop anciennes (et leurs adresses IP), même si personne n'ouvre la page."""
    while True:
        try:
            await logins.purge(core)
        except Exception:
            log.exception("Purge des connexions impossible")
        await asyncio.sleep(every)


async def run() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # Diagnostic de la voix (chiffrement DAVE) : DISCORDIABOT_DEBUG_VOICE=1 dans .env ou l'environnement.
    import os
    if (os.getenv("DISCORDIABOT_DEBUG_VOICE") or os.getenv("RBOT_DEBUG_VOICE")) == "1":
        for name in ("discord.gateway", "discord.voice_state", "discord.voice_client"):
            logging.getLogger(name).setLevel(logging.DEBUG)
    settings = load_settings()
    if not settings.public_only and not settings.oauth_enabled and not settings.dashboard_password:
        raise RuntimeError(
            "Aucune méthode d'authentification configurée : définis DASHBOARD_PASSWORD (≥ 12 car.) "
            "ou DISCORD_CLIENT_ID/DISCORD_CLIENT_SECRET dans .env."
        )
    core = Core(settings)
    await core.start(with_bot=bool(settings.token))
    app = create_app(core)
    cleaner = asyncio.create_task(forget_logins(core), name="purge-connexions")
    server = uvicorn.Server(uvicorn.Config(app, host=settings.web_host, port=settings.web_port, log_level="info"))

    tasks = [asyncio.create_task(server.serve(), name="web")]
    public_server = None
    if settings.public_port and not settings.public_only:
        # Second serveur : uniquement /public, même Core ; c'est lui que le reverse proxy doit viser.
        public_server = uvicorn.Server(uvicorn.Config(create_app(core, public_only=True), host=settings.web_host,
                                                      port=settings.public_port, log_level="info"))
        public_server.install_signal_handlers = lambda: None
        tasks.append(asyncio.create_task(public_server.serve(), name="web-public"))
    if core.bot and settings.token:
        tasks.append(asyncio.create_task(run_bot(core, settings.token), name="bot"))
    else:
        log.warning("DISCORD_TOKEN absent : interface web seule, bot non démarré")

    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for t in done:
            if t.exception():
                log.error("Tâche %s arrêtée", t.get_name(), exc_info=t.exception())
    finally:
        cleaner.cancel()
        server.should_exit = True
        if public_server:
            public_server.should_exit = True
        if core.bot and not core.bot.is_closed():
            await core.bot.close()
        await core.db.close()


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
