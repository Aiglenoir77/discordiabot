# Install with Docker

This is the recommended method: a single command starts the bot, the dashboard and the database. The image exists for amd64 processors (common PCs and servers) and arm64 (64-bit Raspberry Pi, some VPS).

## Before you start

- Docker with its Compose extension: `docker compose version` must answer;
- the bot token and the server ID: see [Create the Discord application](discord-app.md).

## 1. Get the two files

```bash
mkdir discordiabot && cd discordiabot
base=https://raw.githubusercontent.com/Aiglenoir77/discordiabot/main
curl -fsSLO $base/compose.yaml
curl -fsSL -o .env $base/platform/.env.example && chmod 600 .env
```

There is no code to download and no account to create: the image is public on GitHub's registry.

## 2. Fill in `.env`

```ini
DISCORD_TOKEN=the-bot-token
GUILD_ID=your-server-id
DASHBOARD_PASSWORD=twelve-characters-or-more
```

A value containing `$` or `#` goes between single quotes: `DASHBOARD_PASSWORD='…'`. The other options are described in the [configuration](configuration.md).

## 3. Start and check

```bash
docker compose up -d
docker compose ps                         # status: healthy after a few seconds
curl -s http://127.0.0.1:8790/health      # answer: {"ok":true,…}
docker compose logs -f                    # live log, Ctrl+C to leave
```

Open `http://127.0.0.1:8790`, sign in with the password, then follow the **Setup** page.

## Open the dashboard from another computer { #network-access }

By default, the ports only listen on the machine itself. Two solutions:

=== "Local network"

    Put the server's local address in `.env`, then apply:

    ```ini
    BIND_ADDRESS=192.0.2.10
    PUBLIC_URL=http://192.0.2.10:8790
    ```

    ```bash
    docker compose up -d
    ```

=== "SSH tunnel"

    Nothing to change on the server. From your computer:

    ```bash
    ssh -L 8790:127.0.0.1:8790 user@server
    ```

    Then open `http://127.0.0.1:8790`.

!!! warning "Machine exposed to the Internet"
    Docker opens its ports without going through `ufw`. Do not set `BIND_ADDRESS=0.0.0.0` on a VPS: use an [HTTPS reverse proxy](reverse-proxy.md).

## Ports

| Port | Content | Open |
|---|---|---|
| 8790 (`WEB_PORT`) | Dashboard | Always |
| 8791 (`PUBLIC_PORT`) | Public site only, with no way into the dashboard | If `PUBLIC_PORT` is set |

## Where the data lives

Everything lives in the `discordiabot-data` volume, mounted on `/data`: the SQLite database, the session secret key, ticket transcripts, music and caches. Removing the container does not touch the volume.

!!! danger "`docker compose down -v` erases the data"
    The `-v` option deletes the volume. To stop the bot, use `docker compose stop` or `docker compose down`, without `-v`.

## Container security

The container runs as an unprivileged user (10001), with a read-only file system, no Linux capability and no way to gain any. Only `/data` and `/tmp` can be written to.

## Useful commands

| Need | Command |
|---|---|
| Apply a change to `.env` | `docker compose up -d` |
| Restart without changing anything | `docker compose restart` |
| See the last 100 lines | `docker compose logs --tail 100` |
| Update | `docker compose pull && docker compose up -d` |
| Stop | `docker compose stop` |

`restart` does not read `.env` again: after a change, `up -d` is the one you need.

## Choose a version { #version }

The `latest` tag follows the last validated version. To pin a version, or go back, add to `.env` one of the tags from the [package page](https://github.com/Aiglenoir77/discordiabot/pkgs/container/discordiabot):

```ini
DISCORDIABOT_TAG=sha-xxxxxxx
```

## Move from a Python installation to Docker { #migration }

Two copies of the bot must never run with the same token: each command would get two answers. Stop the old one first.

1. Back up with `python scripts/backup.py`, then stop the old service.
2. Copy your `.env` next to `compose.yaml`. If you have an `instance.json`, copy it into the `platform/data` folder.
3. Copy the data into the volume:

    ```bash
    docker compose create
    docker run --rm --user 0 -v /path/platform/data:/old:ro -v discordiabot-data:/data \
      ghcr.io/aiglenoir77/discordiabot sh -c "cp -a /old/. /data/ && chown -R 10001 /data"
    ```

4. Run `docker compose up -d`, then check `/health` and a few pages.

**Going back**: `docker compose down`, then start the old service again. Its folder was not modified.

## Build the image yourself

Useful if you change the code. From a copy of the repository:

```bash
docker compose -f compose.yaml -f compose.build.yaml up -d --build
```

Next: [HTTPS and public site](reverse-proxy.md), then [backups and updates](maintenance.md).
