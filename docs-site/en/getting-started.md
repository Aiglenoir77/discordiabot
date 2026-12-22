# Installation

!!! warning "The code is not public yet"
    The source code will be published on [GitHub](https://github.com/Aiglenoir77/discordiabot). This page describes the installation as it will work, so you can prepare it.

## What you need

- a machine that is always on: a small server, a NAS or a VPS;
- Docker, or Python 3.14;
- a Discord server where you have the **Manage Server** permission.

One installation manages one Discord server.

## 1. Create the Discord application

You can do this step now.

1. Open the [developer portal](https://discord.com/developers/applications) and create an application.
2. Under **Bot**, turn on the **Server Members** and **Message Content** intents.
3. Generate the token and keep it in a password manager.
4. Under **OAuth2**, create an invite link with the `bot` and `applications.commands` scopes, then invite the bot.

!!! danger "The token is a password"
    Whoever holds it controls your bot. Never paste it in a channel, a screenshot or a GitHub issue.

## 2. Fill in the configuration

Three values are enough to start:

```ini
DISCORD_TOKEN=your-bot-token
GUILD_ID=your-server-id
DASHBOARD_PASSWORD=twelve-characters-or-more
```

To get the ID, turn on developer mode in Discord, then right-click your server and choose **Copy Server ID**. Every option is listed under [Configuration](configuration.md).

## 3. Start

### With Docker

```bash
cp platform/.env.example .env      # then fill in the three values
docker compose up -d --build
curl -s http://127.0.0.1:8790/health
```

The database, secret key and caches live in the `discordiabot-data` volume. The container runs without privileges, on a read-only file system.

### From source

```bash
cd platform
cp .env.example .env && chmod 600 .env
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python -m rbot.main
```

A sample systemd unit is included in `deploy/systemd`.

## 4. First settings

1. Open `http://127.0.0.1:8790` and sign in.
2. Turn on the log and choose its channel.
3. Place the bot's role above the roles it must give.
4. Then turn on the modules one by one.

To open the dashboard outside your network, put an HTTPS reverse proxy in front of it and set `PUBLIC_URL` and `TRUSTED_PROXY`.

## Try the demo { #try-the-demo }

The demo runs the real interface with fictional data. It needs no Discord token and no Riot key, and sends nothing to the Internet.

```bash
cd platform
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python -m rbot.demo                # then open http://127.0.0.1:8790
```

The password is `demo-discordia`. The `--host`, `--port` and `--dir` options change the address, port and database folder.

## Back up and update

```bash
python scripts/backup.py                    # verified copy of the database
python scripts/restore.py <file> --yes      # restore
```

Restoring keeps the old database. Back up before every update.
