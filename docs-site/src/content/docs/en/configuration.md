---
title: "Configuration"
---

Technical settings are read from the environment or the `.env` file. Everything else is set in the [dashboard](dashboard.md).

:::danger[Secrets]
The token, Riot key, OAuth2 secret and passwords belong only in `.env` or your secret manager.
:::

## Required

| Variable | Purpose | Default |
|---|---|---|
| `DISCORD_TOKEN` | Bot token. Without it, only the web interface starts. | empty |
| `GUILD_ID` | Your Discord server ID. | empty |
| `DASHBOARD_PASSWORD` | Dashboard password, 12 characters or more. Optional with Discord login. | empty |

### Where is this file?

- **Docker**: next to `compose.yaml`. Apply a change with `docker compose up -d`.
- **Python**: in the `platform` folder. Apply a change by restarting the bot.

Write one value per line, with no space around `=`. Protect the file with `chmod 600 .env`.

### Commented example

```ini
# Essentials
DISCORD_TOKEN=your-bot-token
GUILD_ID=your-server-id
DASHBOARD_PASSWORD=twelve-characters-or-more

# Discord sign-in, optional
PUBLIC_URL=https://bot.example.org
DISCORD_CLIENT_ID=application-id
DISCORD_CLIENT_SECRET=application-secret

# Behind a reverse proxy
TRUSTED_PROXY=127.0.0.1

# Public site, optional
PUBLIC_PORT=8791
PUBLIC_SITE_URL=https://stats.example.org
```

## General

| Variable | Purpose | Default |
|---|---|---|
| `BRAND_NAME` | Name shown in the dashboard and footers. | `DiscordiaBot` |
| `TZ_NAME` | Time zone. | `Europe/Paris` |
| `DEFAULT_LOCALE` | Starting language, `fr` or `en`. | `fr` |
| `SOURCE_URL` | Link to the source code, required by the AGPL-3.0 for a modified version. | project repository |

`TZ_NAME` sets the times for levels, birthdays, scheduled messages, giveaways, tickets, statistics and League of Legends (weekly challenges, evenings, hourly statistics). A change takes effect when the bot restarts.

## Dashboard

| Variable | Purpose | Default |
|---|---|---|
| `WEB_HOST`, `WEB_PORT` | Listening address and port. | `127.0.0.1`, `8790` |
| `BIND_ADDRESS` | Docker only: host address the ports are opened on. | `127.0.0.1` |
| `PUBLIC_URL` | Dashboard address as seen by the browser. | `http://localhost:8790` |
| `DISCORD_CLIENT_ID`, `DISCORD_CLIENT_SECRET` | Login with Discord (OAuth2). | empty |
| `PASSWORD_LOGIN` | `0` disables password login. | `1` |
| `SECRET_KEY` | Session signing key. Empty: generated once and kept. | empty |
| `TRUSTED_PROXY` | Address of the reverse proxy whose `X-Forwarded-*` headers are accepted. | empty |

:::tip[\"redirect_uri\" error with Discord]
Declare exactly `PUBLIC_URL` followed by `/auth/callback` under **OAuth2 > Redirects** in the developer portal. The address to copy is shown on the dashboard's **Setup** page, which also checks that Discord knows it.
:::

See also: [HTTPS and public site](reverse-proxy.md), with the Caddy and nginx examples and the value to give `TRUSTED_PROXY`, which accepts several comma-separated addresses.

## Public site

| Variable | Purpose | Default |
|---|---|---|
| `PUBLIC_PORT` | Second port that serves only the public pages. | empty |
| `PUBLIC_ONLY` | `1`: this process serves only the public pages. | `0` |
| `PUBLIC_SITE_URL` | Public address of that site. | empty |
| `PUBLIC_SITE_HSTS_SUBDOMAINS` | `1` adds `includeSubDomains` to the HSTS header. | `0` |
| `MATOMO_URL` | URL of your Matomo instance (e.g. `https://matomo.example.org`). Automatically allowed in CSP. | empty |
| `MATOMO_SITE_ID` | Numeric site ID in Matomo. | empty |
| `MATOMO_COOKIES` | `1` enables Matomo cookies (`0` = cookieless mode). | `0` |
| `MATOMO_TRACK_DASHBOARD` | `1` also tracks the dashboard (otherwise public pages and LoL portal only). | `0` |

## Data and modules

| Variable | Purpose | Default |
|---|---|---|
| `PRESENCE_INTENT` | `1` enables *Presence Intent* to show members' online status (must also be enabled in the Discord developer portal). | `0` |
| `PURGE_ON_LEAVE` | `1` erases a member's data when they leave. | `0` |
| `AUDIT_RETENTION_DAYS` | How long the dashboard log is kept, 0 for unlimited. | `365` |
| `RIOT_API_KEY` | Riot key, takes priority over the one in the dashboard. | empty |
| `DISCORDIABOT_EXTRA_MODULES` | Third-party module folders, separated by `:`. | empty |
| `DISCORDIABOT_ALLOWED_MODULES` | List of accepted third-party modules. | empty |
| `DISCORDIABOT_ALLOW_OVERRIDE` | `1`: a third-party module may replace a built-in one. | `0` |

:::caution[Third-party modules]
A third-party module runs with all the bot's rights. Install only code you trust.
:::
