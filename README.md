# DiscordiaBot

**English** · [Français](README.fr.md) · [Website and documentation](https://aiglenoir77.github.io/discordiabot/en/)

[![DiscordiaBot dashboard](docs-site/en/assets/screens/home.webp)](https://aiglenoir77.github.io/discordiabot/en/)

A free, self-hosted community bot for Discord with a web dashboard. Python 3.14, discord.py, FastAPI, SQLite. Licence: **AGPL-3.0**.

- Modular: moderation, levels, economy and mini-games, tickets, polls, giveaways, music, scheduled messages, statistics, welcome messages,
  League of Legends (profiles, recaps, ranks, public statistics site, team balancer) and more.
- French and English everywhere (dashboard, slash commands, public site).
- Your data stays in one SQLite file; members can export or erase it (`/donnees exporter`, `/donnees effacer`).
- Write your own module in one folder: see [docs-site/en/writing-a-module.md](docs-site/en/writing-a-module.md).

## Try it in two minutes (no Discord token, no Riot key)

```bash
cd platform
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python -m discordiabot.demo        # http://127.0.0.1:8790/public/lol, dashboard password: demo-discordia
```

The demo uses a brand-new database with fictional data and a fake Riot API; nothing leaves your machine.

## Install

See the [installation guide](https://aiglenoir77.github.io/discordiabot/en/getting-started/): Discord application,
`platform/.env.example`, ready-to-use Docker image (`docker compose up -d`, see [docs/docker.md](docs/docker.md)) or `python -m discordiabot.main`. Build the documentation site with
`pip install -r requirements-docs.txt && zensical build && zensical build -f zensical.en.toml`.

## Going public

To expose only the public statistics site, set `PUBLIC_PORT` (a second server that serves nothing but `/public`) and point your HTTPS reverse
proxy at it; set `TRUSTED_PROXY` to the proxy IP. Never expose the dashboard itself without HTTPS. Details: [configuration](docs-site/en/configuration.md).

## Contributing and security

[CONTRIBUTING.md](CONTRIBUTING.md) · [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) · [SECURITY.md](SECURITY.md) · [CHANGELOG.md](CHANGELOG.md) · [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)

## Not affiliated

DiscordiaBot is an independent project. It is **not affiliated with, endorsed or sponsored by Discord Inc. or Riot Games, Inc.** League of
Legends and Riot Games are trademarks or registered trademarks of Riot Games, Inc. DiscordiaBot was created under Riot Games' "Legal Jibber
Jabber" policy using assets owned by Riot Games. Riot Games does not endorse or sponsor this project.
