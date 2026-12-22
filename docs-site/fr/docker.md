# Installer avec Docker

C'est la méthode conseillée : une seule commande démarre le bot, le tableau de bord et la base. L'image existe pour les processeurs amd64 (PC et serveurs courants) et arm64 (Raspberry Pi 64 bits, certains VPS).

## Avant de commencer

- Docker avec son extension Compose : `docker compose version` doit répondre ;
- le jeton du bot et l'identifiant du serveur : voir [Créer l'application Discord](discord-app.md).

## 1. Récupérer les deux fichiers

```bash
mkdir discordiabot && cd discordiabot
base=https://raw.githubusercontent.com/Aiglenoir77/discordiabot/main
curl -fsSLO $base/compose.yaml
curl -fsSL -o .env $base/platform/.env.example && chmod 600 .env
```

Il n'y a pas de code à télécharger ni de compte à créer : l'image est publique sur le registre de GitHub.

## 2. Remplir `.env`

```ini
DISCORD_TOKEN=le-jeton-du-bot
GUILD_ID=identifiant-de-votre-serveur
DASHBOARD_PASSWORD=douze-caracteres-ou-plus
```

Une valeur qui contient `$` ou `#` s'écrit entre apostrophes : `DASHBOARD_PASSWORD='…'`. Les autres options sont décrites dans la [configuration](configuration.md).

## 3. Démarrer et vérifier

```bash
docker compose up -d
docker compose ps                         # état : healthy après quelques secondes
curl -s http://127.0.0.1:8790/health      # réponse : {"ok":true,…}
docker compose logs -f                    # journal en direct, Ctrl+C pour sortir
```

Ouvrez `http://127.0.0.1:8790`, connectez-vous avec le mot de passe, puis suivez la page **Configuration**.

## Ouvrir le tableau de bord depuis un autre ordinateur { #acces-reseau }

Par défaut, les ports n'écoutent que sur la machine elle-même. Deux solutions :

=== "Réseau local"

    Mettez dans `.env` l'adresse locale du serveur, puis appliquez :

    ```ini
    BIND_ADDRESS=192.0.2.10
    PUBLIC_URL=http://192.0.2.10:8790
    ```

    ```bash
    docker compose up -d
    ```

=== "Tunnel SSH"

    Rien à modifier sur le serveur. Depuis votre ordinateur :

    ```bash
    ssh -L 8790:127.0.0.1:8790 utilisateur@serveur
    ```

    Puis ouvrez `http://127.0.0.1:8790`.

!!! warning "Machine exposée à Internet"
    Docker ouvre ses ports sans passer par `ufw`. Ne mettez pas `BIND_ADDRESS=0.0.0.0` sur un VPS : passez par un [reverse proxy HTTPS](reverse-proxy.md).

## Ports

| Port | Contenu | Ouvert |
|---|---|---|
| 8790 (`WEB_PORT`) | Tableau de bord | Toujours |
| 8791 (`PUBLIC_PORT`) | Site public seul, sans accès au tableau de bord | Si `PUBLIC_PORT` est renseigné |

## Où sont les données

Tout vit dans le volume `discordiabot-data`, monté sur `/data` : la base SQLite, la clé secrète des sessions, les transcriptions de tickets, la musique et les caches. Supprimer le conteneur ne touche pas au volume.

!!! danger "`docker compose down -v` efface les données"
    L'option `-v` supprime le volume. Pour arrêter le bot, utilisez `docker compose stop` ou `docker compose down`, sans `-v`.

## Sécurité du conteneur

Le conteneur tourne avec un utilisateur sans privilèges (10001), un système de fichiers en lecture seule, aucune capacité Linux et l'interdiction d'en obtenir. Seuls `/data` et `/tmp` acceptent l'écriture.

## Commandes utiles

| Besoin | Commande |
|---|---|
| Appliquer un changement de `.env` | `docker compose up -d` |
| Redémarrer sans rien changer | `docker compose restart` |
| Voir les 100 dernières lignes | `docker compose logs --tail 100` |
| Mettre à jour | `docker compose pull && docker compose up -d` |
| Arrêter | `docker compose stop` |

`restart` ne relit pas `.env` : après une modification, c'est bien `up -d` qu'il faut.

## Choisir une version { #version }

L'étiquette `latest` suit la dernière version validée. Pour figer une version, ou revenir en arrière, ajoutez dans `.env` l'une des étiquettes de la [page du paquet](https://github.com/Aiglenoir77/discordiabot/pkgs/container/discordiabot) :

```ini
DISCORDIABOT_TAG=sha-xxxxxxx
```

## Passer d'une installation Python à Docker { #migration }

Deux copies du bot ne doivent jamais tourner avec le même jeton : chaque commande recevrait deux réponses. Arrêtez l'ancienne d'abord.

1. Sauvegardez avec `python scripts/backup.py`, puis arrêtez l'ancien service.
2. Copiez votre `.env` à côté de `compose.yaml`. Si vous avez un `instance.json`, copiez-le dans le dossier `platform/data`.
3. Copiez les données dans le volume :

    ```bash
    docker compose create
    docker run --rm --user 0 -v /chemin/platform/data:/ancien:ro -v discordiabot-data:/data \
      ghcr.io/aiglenoir77/discordiabot sh -c "cp -a /ancien/. /data/ && chown -R 10001 /data"
    ```

4. Lancez `docker compose up -d`, puis vérifiez `/health` et quelques pages.

**Retour en arrière** : `docker compose down`, puis relancez l'ancien service. Son dossier n'a pas été modifié.

## Construire l'image soi-même

Utile si vous modifiez le code. Depuis une copie du dépôt :

```bash
docker compose -f compose.yaml -f compose.build.yaml up -d --build
```

Suite : [HTTPS et site public](reverse-proxy.md), puis [sauvegardes et mises à jour](maintenance.md).
