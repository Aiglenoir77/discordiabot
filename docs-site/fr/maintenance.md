# Sauvegarder, mettre à jour, surveiller

## Sauvegarder { #sauvegarder }

Le script copie la base pendant que le bot tourne, vérifie la copie, puis la compresse. Il garde les 14 dernières ; `--keep` change ce nombre.

=== "Docker"

    ```bash
    docker compose exec discordiabot python scripts/backup.py --dest /data/backups
    docker compose cp discordiabot:/data/backups ./sauvegardes
    ```

=== "Python"

    ```bash
    cd platform && . .venv/bin/activate
    python scripts/backup.py          # dans data/backups
    ```

La sauvegarde contient la **base** : réglages, membres, sanctions, statistiques. Elle ne contient pas `.env`, la musique ni les images. Gardez `.env` dans votre gestionnaire de mots de passe.

!!! tip "Une copie ailleurs"
    Une sauvegarde sur le même disque ne protège pas d'une panne de ce disque. Copiez-la régulièrement sur une autre machine.

### Sauvegarde automatique

=== "Docker"

    Dans la crontab de la machine (`crontab -e`), chaque nuit à 4 h 17 :

    ```text
    17 4 * * * cd /chemin/discordiabot && docker compose exec -T discordiabot python scripts/backup.py --dest /data/backups
    ```

=== "Python"

    Deux fichiers systemd sont fournis dans `deploy/systemd`. Adaptez les chemins, puis :

    ```bash
    cp deploy/systemd/discordiabot-backup.service.example /etc/systemd/system/discordiabot-backup.service
    cp deploy/systemd/discordiabot-backup.timer.example /etc/systemd/system/discordiabot-backup.timer
    systemctl daemon-reload && systemctl enable --now discordiabot-backup.timer
    ```

## Restaurer { #restaurer }

Arrêtez le bot avant de remplacer sa base. L'ancienne est conservée à côté, avec `avant-restauration` dans son nom.

=== "Docker"

    ```bash
    docker compose run --rm discordiabot ls /data/backups      # choisir le fichier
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

## Mettre à jour { #mettre-a-jour }

Sauvegardez d'abord. La base est adaptée automatiquement au premier démarrage de la nouvelle version.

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

Vérifiez ensuite que `/ready` répond et que la page **Configuration** ne signale rien.

**Revenir en arrière** : avec Docker, mettez l'ancienne étiquette dans [`DISCORDIABOT_TAG`](docker.md#version), puis restaurez la sauvegarde faite avant la mise à jour. Une ancienne version peut ne pas savoir lire une base plus récente.

## Service systemd, installation Python { #systemd }

Un service relance le bot au démarrage de la machine et après une erreur. L'exemple fourni est déjà durci.

```bash
useradd --system --home /opt/discordiabot --shell /usr/sbin/nologin discordiabot
chown -R discordiabot:discordiabot /opt/discordiabot
cp /opt/discordiabot/deploy/systemd/discordiabot.service.example /etc/systemd/system/discordiabot.service
systemctl daemon-reload && systemctl enable --now discordiabot
```

L'exemple suppose une installation dans `/opt/discordiabot`. Adaptez `WorkingDirectory`, `ExecStart` et `ReadWritePaths` si votre dossier est ailleurs.

## Surveiller

Deux adresses répondent sans connexion, sur chaque port :

| Adresse | Question posée | En cas de panne |
|---|---|---|
| `/health` | Le processus répond-il ? | Aucune réponse |
| `/ready` | La base répond-elle, et le bot est-il connecté à Discord ? | Code 503, avec `failing` : `db` ou `bot` |

Surveillez plutôt `/ready`. Avec [Uptime Kuma](https://github.com/louislam/uptime-kuma) : moniteur **HTTP(s) - Keyword**, mot-clé `"ok":true`, contrôle toutes les 60 secondes et 2 ou 3 essais avant l'alerte.

## Lire les journaux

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

Relisez un extrait avant de le partager : il peut contenir des pseudos, des identifiants et des adresses IP.
