# Docker

L'image `ghcr.io/aiglenoir77/discordiabot` est construite par la CI (amd64 et arm64) après chaque fusion, si les contrôles bloquants sont verts.

## Installer

```bash
mkdir discordiabot && cd discordiabot
base=https://raw.githubusercontent.com/Aiglenoir77/discordiabot/main
curl -fsSLO $base/compose.yaml
curl -fsSL -o .env $base/platform/.env.example && chmod 600 .env
# renseigner DISCORD_TOKEN, GUILD_ID et DASHBOARD_PASSWORD (12 caractères ou plus) dans .env
docker compose up -d
curl -s http://127.0.0.1:8790/health
```

Une valeur de `.env` qui contient `$` ou `#` s'écrit entre apostrophes : `DASHBOARD_PASSWORD='…'`.

- Les données (base SQLite, clé secrète, caches) vivent dans le volume `discordiabot-data`, monté sur `/data`.
- Le conteneur tourne sans privilèges (utilisateur 10001, système de fichiers en lecture seule, `cap_drop: ALL`).
- Sans `DISCORD_TOKEN`, seul le tableau de bord démarre. Le `HEALTHCHECK` interroge `/health`.
- `instance.json` (valeurs initiales facultatives) se place dans le volume : `/data/instance.json`.

## Ports et reverse proxy

| Port | Contenu | Ouvert |
|---|---|---|
| 8790 (`WEB_PORT`) | tableau de bord | toujours |
| 8791 (`PUBLIC_PORT`) | site public seul | si `PUBLIC_PORT` est renseigné |

Les ports n'écoutent que sur `127.0.0.1`. Si le reverse proxy HTTPS est sur une autre machine, mettez dans `.env`
`BIND_ADDRESS=` l'adresse locale du serveur, et l'IP du proxy dans `TRUSTED_PROXY`. Si le proxy est sur la même machine, le conteneur
le voit avec l'adresse de la passerelle Docker : `docker network inspect discordiabot_default --format '{{(index .IPAM.Config 0).Gateway}}'`.
Docker ouvre ses ports sans passer par `ufw` : ne mettez pas `0.0.0.0` sur une machine exposée à Internet.

## Mettre à jour

```bash
docker compose exec discordiabot python scripts/backup.py --dest /data/backups
docker compose pull && docker compose up -d
```

Après un changement de `.env`, `docker compose up -d` suffit (`restart` ne relit pas ce fichier). Pour figer une version ou revenir en arrière,
mettez `DISCORDIABOT_TAG=sha-xxxxxxx` dans `.env` ; les étiquettes sont listées sur la page du paquet GitHub.

## Sauvegarder et restaurer

```bash
docker compose exec discordiabot python scripts/backup.py --dest /data/backups
docker compose cp discordiabot:/data/backups ./sauvegardes      # à copier aussi hors de la machine
docker compose stop
docker compose run --rm discordiabot python scripts/restore.py /data/backups/discordiabot-….db.gz --yes
docker compose up -d
```

## Passer d'une installation classique à Docker

Deux copies du bot ne doivent jamais tourner avec le même jeton : arrêtez l'ancienne d'abord.

1. Sauvegardez : `python scripts/backup.py`, puis arrêtez le service.
2. Copiez votre `.env` à côté de `compose.yaml`.
3. Copiez les données, clé secrète comprise :

   ```bash
   docker compose create
   docker run --rm --user 0 -v /chemin/platform/data:/ancien:ro -v discordiabot-data:/data \
     ghcr.io/aiglenoir77/discordiabot sh -c "cp -a /ancien/. /data/ && chown -R 10001 /data"
   ```

4. Si vous avez un `instance.json`, copiez-le avant l'étape 3 dans le dossier des données.
5. `docker compose up -d`, puis vérifiez `/health` et les pages.

Retour en arrière : `docker compose down`, puis relancez l'ancien service. Son dossier n'a pas été modifié.

## Construire l'image soi-même

```bash
docker compose -f compose.yaml -f compose.build.yaml up -d --build
```

> La CI construit l'image, la démarre sans jeton Discord et vérifie les deux ports, la sauvegarde, la restauration et la reprise des
> données d'une installation classique (amd64). La connexion à un vrai serveur Discord depuis le conteneur n'est pas couverte.
