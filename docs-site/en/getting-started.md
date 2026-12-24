# Installation

## What you need

- a machine that is always on: a small server, a NAS or a VPS;
- Docker, or Python 3.14;
- a Discord server where you have the **Manage Server** permission.

One installation manages one Discord server. Allow half an hour to set everything up. This page gives the short path; each step links to its detailed guide.

## 1. Create the Discord application

1. Open the [developer portal](https://discord.com/developers/applications) and create an application.
2. Under **Bot**, turn on the **Server Members** and **Message Content** intents.
3. Generate the token and keep it in a password manager.
4. Under **OAuth2**, create an invite link with the `bot` and `applications.commands` scopes, then invite the bot.

!!! danger "The token is a password"
    Whoever holds it controls your bot. Never paste it in a channel, a screenshot or a GitHub issue.

Step-by-step guide, with each module's permissions: [Create the Discord application](discord-app.md).

## 2. Get the files and fill in the configuration

=== "Docker"

    Two files are enough, the image is already built:

    ```bash
    mkdir discordiabot && cd discordiabot
    base=https://raw.githubusercontent.com/Aiglenoir77/discordiabot/main
    curl -fsSLO $base/compose.yaml
    curl -fsSL -o .env $base/platform/.env.example && chmod 600 .env
    ```

=== "Python"

    You need Python 3.14:

    ```bash
    git clone https://github.com/Aiglenoir77/discordiabot
    cd discordiabot/platform
    cp .env.example .env && chmod 600 .env
    ```

Open `.env`. Three values are enough to start:

```ini
DISCORD_TOKEN=your-bot-token
GUILD_ID=your-server-id
DASHBOARD_PASSWORD=twelve-characters-or-more
```

To get the ID, turn on developer mode in Discord, then right-click your server and choose **Copy Server ID**. Every option is listed under [Configuration](configuration.md).

## 3. Start

=== "Docker"

    ```bash
    docker compose up -d
    curl -s http://127.0.0.1:8790/health
    ```

    The database, secret key and caches live in the `discordiabot-data` volume. The container runs without privileges, on a read-only file system. Ports, versions and moving a Python installation to Docker: [Install with Docker](docker.md).

=== "Python"

    ```bash
    python -m venv .venv && . .venv/bin/activate
    pip install -r requirements.txt
    python -m discordiabot.main
    ```

    To start automatically, install the [systemd service](maintenance.md#systemd).

## 4. First settings

1. Open `http://127.0.0.1:8790` and sign in.
2. Open **Setup** in the menu. The home page suggests it as long as a step is left to do.
3. Follow the five steps: the bot on Discord, dashboard sign-in, your community (name, language and log), extensions, your team.

![Setup page: the steps and their status](assets/screens/setup.webp){ width=1664 height=1275 loading=lazy }

Every point is checked live. For example, the page reports a missing permission, a bot role placed too low, or a log channel where the bot cannot write. Reload it after a fix.

If Discord rejects the token or the intents, the dashboard stays open with the backup password and the page explains what to fix.

To open the dashboard outside your network, follow [HTTPS and public site](reverse-proxy.md).

Something stuck? See [Troubleshooting](troubleshooting.md).

## Try the demo { #try-the-demo }

The demo runs the real interface with every module enabled and fictional data (members, channels, tickets, sessions, LoL ladder, and more). It needs no Discord token and no Riot key, and sends nothing to the Internet.

=== "Docker"

    ```bash
    docker run --rm -p 127.0.0.1:8790:8790 ghcr.io/aiglenoir77/discordiabot python -m discordiabot.demo --host 0.0.0.0
    ```

=== "Python"

    ```bash
    git clone https://github.com/Aiglenoir77/discordiabot && cd discordiabot/platform
    python -m venv .venv && . .venv/bin/activate
    pip install -r requirements.txt
    python -m discordiabot.demo
    ```

Then open `http://127.0.0.1:8790`.

The password is `demo-discordia`. The `--host`, `--port`, `--dir` and `--lang` (`fr` or `en`) options change the address, port, database folder and language.

## Back up and update

=== "Docker"

    ```bash
    docker compose exec discordiabot python scripts/backup.py --dest /data/backups
    docker compose pull && docker compose up -d      # update
    ```

=== "Python"

    ```bash
    python scripts/backup.py                    # verified copy of the database
    python scripts/restore.py <file> --yes      # restore
    ```

Restoring keeps the old database. Back up before every update.

Automatic backup, restoring, going back and monitoring: [Back up, update, monitor](maintenance.md).
