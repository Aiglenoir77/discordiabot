# Back up, update, monitor

## Back up { #back-up }

The script copies the database while the bot is running, checks the copy, then compresses it. It keeps the last 14; `--keep` changes that number.

=== "Docker"

    ```bash
    docker compose exec discordiabot python scripts/backup.py --dest /data/backups
    docker compose cp discordiabot:/data/backups ./backups
    ```

=== "Python"

    ```bash
    cd platform && . .venv/bin/activate
    python scripts/backup.py          # into data/backups
    ```

The backup holds the **database**: settings, members, sanctions, statistics. It does not hold `.env`, music or images. Keep `.env` in your password manager.

!!! tip "A copy elsewhere"
    A backup on the same disk does not protect you from that disk failing. Copy it regularly to another machine.

### Automatic backup

=== "Docker"

    In the machine's crontab (`crontab -e`), every night at 4:17:

    ```text
    17 4 * * * cd /path/discordiabot && docker compose exec -T discordiabot python scripts/backup.py --dest /data/backups
    ```

=== "Python"

    Two systemd files are provided in `deploy/systemd`. Adapt the paths, then:

    ```bash
    cp deploy/systemd/discordiabot-backup.service.example /etc/systemd/system/discordiabot-backup.service
    cp deploy/systemd/discordiabot-backup.timer.example /etc/systemd/system/discordiabot-backup.timer
    systemctl daemon-reload && systemctl enable --now discordiabot-backup.timer
    ```

## Restore { #restore }

Stop the bot before replacing its database. The old one is kept next to it, with `avant-restauration` ("before restore") in its name.

=== "Docker"

    ```bash
    docker compose run --rm discordiabot ls /data/backups      # choose the file
    docker compose stop
    docker compose run --rm discordiabot python scripts/restore.py /data/backups/discordiabot-….db.gz --yes
    docker compose up -d
    ```

=== "Python"

    ```bash
    systemctl stop discordiabot
    python scripts/restore.py data/backups/discordiabot-….db.gz --yes
    systemctl start discordiabot
    ```

## Update { #update }

Back up first. The database is adapted automatically the first time the new version starts.

=== "Docker"

    ```bash
    docker compose exec discordiabot python scripts/backup.py --dest /data/backups
    docker compose pull && docker compose up -d
    ```

=== "Python"

    ```bash
    python scripts/backup.py
    git pull --ff-only
    pip install -r requirements.txt
    systemctl restart discordiabot
    ```

Then check that `/ready` answers and that the **Setup** page reports nothing.

**Going back**: with Docker, put the old tag in [`DISCORDIABOT_TAG`](docker.md#version), then restore the backup made before the update. An older version may not know how to read a newer database.

## systemd service, Python installation { #systemd }

A service restarts the bot when the machine boots and after an error. The example provided is already hardened.

```bash
useradd --system --home /opt/discordiabot --shell /usr/sbin/nologin discordiabot
chown -R discordiabot:discordiabot /opt/discordiabot
cp /opt/discordiabot/deploy/systemd/discordiabot.service.example /etc/systemd/system/discordiabot.service
systemctl daemon-reload && systemctl enable --now discordiabot
```

The example assumes an installation in `/opt/discordiabot`. Adapt `WorkingDirectory`, `ExecStart` and `ReadWritePaths` if your folder is elsewhere.

## Monitor

Two addresses answer without signing in, on each port:

| Address | Question asked | When something fails |
|---|---|---|
| `/health` | Does the process answer? | No answer |
| `/ready` | Does the database answer, and is the bot connected to Discord? | Code 503, with `failing`: `db` or `bot` |

Prefer watching `/ready`. With [Uptime Kuma](https://github.com/louislam/uptime-kuma): **HTTP(s) - Keyword** monitor, keyword `"ok":true`, a check every 60 seconds and 2 or 3 retries before the alert.

## Read the logs { #read-the-logs }

=== "Docker"

    ```bash
    docker compose logs --tail 200
    docker compose logs --since 1h
    ```

=== "Python"

    ```bash
    journalctl -u discordiabot -n 200 --no-pager
    journalctl -u discordiabot -p warning --since today
    ```

Read an extract before sharing it: it can contain names, IDs and IP addresses.
