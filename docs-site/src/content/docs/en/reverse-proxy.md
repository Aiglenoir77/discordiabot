---
title: "HTTPS and public site"
---

A reverse proxy is a web server placed in front of the bot: it receives visitors over HTTPS, then passes them the pages. You need one as soon as the dashboard or the public site leaves your network.

## Dashboard and public site: two doors

| | Dashboard | Public site |
|---|---|---|
| Port | 8790 (`WEB_PORT`) | 8791 by convention (`PUBLIC_PORT`) |
| Audience | The team, after signing in | Everyone, without signing in |
| Content | Every setting | Leaderboards and League of Legends site |
| Example address | `https://bot.example.org` | `https://stats.example.org` |

**Our advice**: publish only the public site, and keep the dashboard on your local network or behind a VPN.

## Variables to fill in

```ini
# Dashboard
PUBLIC_URL=https://bot.example.org
# Public site
PUBLIC_PORT=8791
PUBLIC_SITE_URL=https://stats.example.org
# IP address of the proxy, as seen by the bot
TRUSTED_PROXY=127.0.0.1
```

`TRUSTED_PROXY` accepts several comma-separated addresses. Only these addresses may tell the bot the visitor's real IP. Without this value, the **Sign-ins** page shows the proxy's address for everyone, and five wrong passwords block the whole team.

### Which address goes in `TRUSTED_PROXY`?

| Situation | Value |
|---|---|
| Python installation, proxy on the same machine | `127.0.0.1` |
| Docker, proxy installed on the same machine | the gateway of the Docker network, see below |
| Proxy on another machine | that machine's IP address |

```bash
docker network inspect discordiabot_default --format '{{(index .IPAM.Config 0).Gateway}}'
```

If the proxy is on another machine, also set `BIND_ADDRESS` (Docker) or `WEB_HOST` (Python) to the local address of the bot's server.

## Example with Caddy

Caddy gets and renews certificates by itself. In `/etc/caddy/Caddyfile`:

```text
bot.example.org {
    reverse_proxy 127.0.0.1:8790
}

stats.example.org {
    reverse_proxy 127.0.0.1:8791
}
```

Then `systemctl reload caddy`. The required headers are sent by default.

## Example with nginx

```nginx
server {
    listen 443 ssl;
    server_name bot.example.org;
    ssl_certificate     /etc/letsencrypt/live/bot.example.org/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/bot.example.org/privkey.pem;

    client_max_body_size 50m;   # music file uploads

    location / {
        proxy_pass http://127.0.0.1:8790;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

For the public site, add a second `server` block with its name and port 8791.

## Check

1. `https://stats.example.org/ready` must answer `{"ok":true,"db":true}`.
2. `https://stats.example.org/login` must not lead to the dashboard: this port does not contain it.
3. Sign in to the dashboard, then open **Sign-ins**: your IP address must appear, not the proxy's.
4. If you use Discord sign-in, add `https://bot.example.org/auth/callback` to the **Redirects** of the [developer portal](discord-app.md#discord-sign-in).

## Before opening to the public

- The password has at least 12 characters. A weaker one is refused as soon as a public site is active.
- `PASSWORD_LOGIN=0` closes password access if the whole team uses Discord. Check first that this sign-in works.
- Fill in the site address in the League of Legends settings: the bot's messages will link to it.
- Read the [Privacy](privacy.md) page and inform your members.
