# Docker

Démarrage rapide :

```bash
cp platform/.env.example .env      # puis renseigner DISCORD_TOKEN, DASHBOARD_PASSWORD (12 caractères ou plus), GUILD_ID…
docker compose up -d --build
curl -s http://127.0.0.1:8790/health
```

- Les données (base SQLite, clé secrète, caches) vivent dans le volume `discordiabot-data` monté sur `/data`.
  **Sauvegarde** : `docker compose exec discordiabot python scripts/backup.py --dest /data/backups` (les sauvegardes restent dans le volume : les copier aussi hors de la machine).
- Le conteneur tourne sans privilèges (utilisateur 10001, système de fichiers en lecture seule, `cap_drop: ALL`).
- Le tableau de bord n'est publié que sur `127.0.0.1:8790` : placer un reverse proxy HTTPS devant (voir `PUBLIC_URL`,
  `TRUSTED_PROXY`).
- Sans `DISCORD_TOKEN`, seul le tableau de bord démarre : pratique pour une démonstration.
- Le `HEALTHCHECK` interroge `/health`.

- **Restauration** (conteneur arrêté : `docker compose stop`) : `docker compose run --rm discordiabot python scripts/restore.py /data/backups/rbot-….db.gz --yes`.

> La CI construit l'image, la démarre sans jeton Discord et vérifie `/health`, la page de connexion, la sauvegarde et la
> restauration. La connexion à un vrai serveur Discord depuis le conteneur n'est pas couverte.
