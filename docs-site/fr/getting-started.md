# Installation

## Ce qu'il vous faut

- une machine allumée en permanence : un petit serveur, un NAS ou un VPS ;
- Docker, ou Python 3.14 ;
- un serveur Discord où vous avez la permission **Gérer le serveur**.

Une installation gère un seul serveur Discord. Comptez une demi-heure pour tout mettre en place. Cette page donne le chemin court ; chaque étape renvoie vers son guide détaillé.

## 1. Créer l'application Discord

1. Ouvrez le [portail développeur](https://discord.com/developers/applications) et créez une application.
2. Dans **Bot**, activez les intents **Server Members** et **Message Content**.
3. Générez le jeton et gardez-le dans un gestionnaire de mots de passe.
4. Dans **OAuth2**, créez un lien d'invitation avec les scopes `bot` et `applications.commands`, puis invitez le bot.

!!! danger "Le jeton est un mot de passe"
    Qui le possède contrôle votre bot. Ne le collez ni dans un salon, ni dans une capture, ni dans un ticket GitHub.

Guide pas à pas, avec les permissions de chaque module : [Créer l'application Discord](discord-app.md).

## 2. Récupérer les fichiers et remplir la configuration

=== "Docker"

    Deux fichiers suffisent, l'image est déjà construite :

    ```bash
    mkdir discordiabot && cd discordiabot
    base=https://raw.githubusercontent.com/Aiglenoir77/discordiabot/main
    curl -fsSLO $base/compose.yaml
    curl -fsSL -o .env $base/platform/.env.example && chmod 600 .env
    ```

=== "Python"

    Il faut Python 3.14 :

    ```bash
    git clone https://github.com/Aiglenoir77/discordiabot
    cd discordiabot/platform
    cp .env.example .env && chmod 600 .env
    ```

Ouvrez `.env`. Trois valeurs suffisent pour commencer :

```ini
DISCORD_TOKEN=le-jeton-du-bot
GUILD_ID=identifiant-de-votre-serveur
DASHBOARD_PASSWORD=douze-caracteres-ou-plus
```

Pour obtenir l'identifiant, activez le mode développeur dans Discord, puis faites un clic droit sur votre serveur et **Copier l'identifiant**. Toutes les options sont dans la page [Configuration](configuration.md).

## 3. Démarrer

=== "Docker"

    ```bash
    docker compose up -d
    curl -s http://127.0.0.1:8790/health
    ```

    La base, la clé secrète et les caches vivent dans le volume `discordiabot-data`. Le conteneur tourne sans privilèges, avec un système de fichiers en lecture seule. Ports, versions et passage d'une installation Python à Docker : [Installer avec Docker](docker.md).

=== "Python"

    ```bash
    python -m venv .venv && . .venv/bin/activate
    pip install -r requirements.txt
    python -m discordiabot.main
    ```

    Pour un démarrage automatique, installez le [service systemd](maintenance.md#systemd).

## 4. Premiers réglages

1. Ouvrez `http://127.0.0.1:8790` et connectez-vous.
2. Ouvrez **Configuration** dans le menu. L'accueil vous la propose tant qu'une étape reste à faire.
3. Suivez les cinq étapes : le bot sur Discord, la connexion au tableau de bord, votre communauté (nom, langue et journal), les extensions, votre équipe.

![Page Configuration : les étapes et leur état](assets/screens/setup.webp){ width=1664 height=1275 loading=lazy }

Chaque point est vérifié en direct. La page signale par exemple une permission manquante, un rôle du bot placé trop bas ou un salon de journal où le bot ne peut pas écrire. Rechargez-la après une correction.

Si Discord refuse le jeton ou les intents, le tableau de bord reste ouvert avec le mot de passe de secours et la page explique quoi corriger.

Pour ouvrir le tableau de bord hors de votre réseau, suivez [HTTPS et site public](reverse-proxy.md).

Un point bloque ? Voir [Résoudre un problème](troubleshooting.md).

## Essayer la démo { #essayer-la-demo }

La démo lance la vraie interface avec tous les modules actifs et des données fictives (membres, salons, tickets, sessions, classement LoL…). Elle ne demande ni jeton Discord ni clé Riot, et n'envoie rien sur Internet.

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

Ouvrez ensuite `http://127.0.0.1:8790`.

Le mot de passe est `demo-discordia`. Les options `--host`, `--port`, `--dir` et `--lang` (`fr` ou `en`) changent l'adresse, le port, le dossier de la base et la langue.

## Sauvegarder et mettre à jour

=== "Docker"

    ```bash
    docker compose exec discordiabot python scripts/backup.py --dest /data/backups
    docker compose pull && docker compose up -d      # mise à jour
    ```

=== "Python"

    ```bash
    python scripts/backup.py                    # copie vérifiée de la base
    python scripts/restore.py <fichier> --yes   # restauration
    ```

La restauration conserve l'ancienne base. Sauvegardez avant chaque mise à jour.

Sauvegarde automatique, restauration, retour en arrière et surveillance : [Sauvegarder, mettre à jour, surveiller](maintenance.md).
