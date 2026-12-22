# Installation

!!! warning "Le code n'est pas encore public"
    Le code source sera publié sur [GitHub](https://github.com/Aiglenoir77/discordiabot). Cette page décrit l'installation telle qu'elle se fera, pour que vous puissiez la préparer.

## Ce qu'il vous faut

- une machine allumée en permanence : un petit serveur, un NAS ou un VPS ;
- Docker, ou Python 3.14 ;
- un serveur Discord où vous avez la permission **Gérer le serveur**.

Une installation gère un seul serveur Discord.

## 1. Créer l'application Discord

Cette étape est possible dès maintenant.

1. Ouvrez le [portail développeur](https://discord.com/developers/applications) et créez une application.
2. Dans **Bot**, activez les intents **Server Members** et **Message Content**.
3. Générez le jeton et gardez-le dans un gestionnaire de mots de passe.
4. Dans **OAuth2**, créez un lien d'invitation avec les scopes `bot` et `applications.commands`, puis invitez le bot.

!!! danger "Le jeton est un mot de passe"
    Qui le possède contrôle votre bot. Ne le collez ni dans un salon, ni dans une capture, ni dans un ticket GitHub.

## 2. Renseigner la configuration

Trois valeurs suffisent pour commencer :

```ini
DISCORD_TOKEN=le-jeton-du-bot
GUILD_ID=identifiant-de-votre-serveur
DASHBOARD_PASSWORD=douze-caracteres-ou-plus
```

Pour obtenir l'identifiant, activez le mode développeur dans Discord, puis faites un clic droit sur votre serveur et **Copier l'identifiant**. Toutes les options sont dans la page [Configuration](configuration.md).

## 3. Démarrer

### Avec Docker

```bash
cp platform/.env.example .env      # puis renseignez les trois valeurs
docker compose up -d --build
curl -s http://127.0.0.1:8790/health
```

La base, la clé secrète et les caches vivent dans le volume `discordiabot-data`. Le conteneur tourne sans privilèges, avec un système de fichiers en lecture seule.

### Depuis les sources

```bash
cd platform
cp .env.example .env && chmod 600 .env
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python -m rbot.main
```

Un exemple d'unité systemd est fourni dans `deploy/systemd`.

## 4. Premiers réglages

1. Ouvrez `http://127.0.0.1:8790` et connectez-vous.
2. Ouvrez **Configuration** dans le menu. L'accueil vous la propose tant qu'une étape reste à faire.
3. Suivez les cinq étapes : le bot sur Discord, la connexion au tableau de bord, votre communauté (nom, langue et journal), les extensions, votre équipe.

![Page Configuration : les étapes et leur état](assets/screens/setup.webp){ width=1664 height=1275 loading=lazy }

Chaque point est vérifié en direct. La page signale par exemple une permission manquante, un rôle du bot placé trop bas ou un salon de journal où le bot ne peut pas écrire. Rechargez-la après une correction.

Si Discord refuse le jeton ou les intents, le tableau de bord reste ouvert avec le mot de passe de secours et la page explique quoi corriger.

Pour ouvrir le tableau de bord hors de votre réseau, placez un reverse proxy HTTPS devant lui et renseignez `PUBLIC_URL` et `TRUSTED_PROXY`.

## Essayer la démo { #essayer-la-demo }

La démo lance la vraie interface avec des données fictives. Elle ne demande ni jeton Discord ni clé Riot, et n'envoie rien sur Internet.

```bash
cd platform
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python -m rbot.demo                # puis ouvrez http://127.0.0.1:8790
```

Le mot de passe est `demo-discordia`. Les options `--host`, `--port` et `--dir` changent l'adresse, le port et le dossier de la base.

## Sauvegarder et mettre à jour

```bash
python scripts/backup.py                    # copie vérifiée de la base
python scripts/restore.py <fichier> --yes   # restauration
```

La restauration conserve l'ancienne base. Sauvegardez avant chaque mise à jour.
