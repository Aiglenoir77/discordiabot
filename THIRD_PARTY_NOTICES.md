# Third-party notices

DiscordiaBot is licensed under [AGPL-3.0](LICENSE). It includes or uses the work of others.

## Included in this repository
| Work | Where | Licence |
|---|---|---|
| Inter typeface | `platform/discordiabot/web/static/fonts/`, `docs-site/*/assets/fonts/` | SIL OFL 1.1 ([text](platform/discordiabot/web/static/fonts/LICENSE-Inter.txt)) |
| Cinzel typeface | `platform/discordiabot/modules/lol/static/` | SIL OFL 1.1 ([text](platform/discordiabot/modules/lol/static/OFL-Cinzel.txt)) |

## Python packages installed by `platform/requirements.txt`
| Package | Licence |
|---|---|
| aiosqlite, davey, discord.py, FastAPI | MIT |
| Babel, itsdangerous, Jinja2, python-dotenv, Uvicorn | BSD |
| defusedxml | PSF |
| mutagen | GPL-2.0-or-later |
| packaging | Apache-2.0 or BSD-2-Clause |
| Pillow | MIT-CMU |
| PyNaCl, python-multipart | Apache-2.0 |

These packages install their own dependencies, each under its own licence. The Docker image also installs FFmpeg and libopus from Debian.

## Riot Games
League of Legends names, images and game data belong to Riot Games, Inc. The bot downloads game images from Riot's Data Dragon service when
it runs. DiscordiaBot is not endorsed by Riot Games: see the notice in the [README](README.md#not-affiliated).
