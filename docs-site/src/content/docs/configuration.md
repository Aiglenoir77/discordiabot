---
title: "Configuration"
---

Les réglages techniques sont lus dans l'environnement ou dans le fichier `.env`. Le reste se règle dans le [tableau de bord](dashboard.md).

:::danger[Secrets]
Le jeton, la clé Riot, le secret OAuth2 et les mots de passe n'ont leur place que dans `.env` ou votre gestionnaire de secrets.
:::

## Indispensable

| Variable | Rôle | Défaut |
|---|---|---|
| `DISCORD_TOKEN` | Jeton du bot. Sans lui, seule l'interface web démarre. | vide |
| `GUILD_ID` | Identifiant de votre serveur Discord. | vide |
| `DASHBOARD_PASSWORD` | Mot de passe du tableau de bord, 12 caractères ou plus. Facultatif avec la connexion Discord. | vide |

### Où se trouve ce fichier ?

- **Docker** : à côté de `compose.yaml`. Appliquez un changement avec `docker compose up -d`.
- **Python** : dans le dossier `platform`. Appliquez un changement en redémarrant le bot.

Écrivez une valeur par ligne, sans espace autour de `=`. Protégez le fichier avec `chmod 600 .env`.

### Exemple commenté

```ini
# Indispensable
DISCORD_TOKEN=le-jeton-du-bot
GUILD_ID=identifiant-de-votre-serveur
DASHBOARD_PASSWORD=douze-caracteres-ou-plus

# Connexion avec Discord, facultatif
PUBLIC_URL=https://bot.example.org
DISCORD_CLIENT_ID=identifiant-de-l-application
DISCORD_CLIENT_SECRET=secret-de-l-application

# Derrière un reverse proxy
TRUSTED_PROXY=127.0.0.1

# Site public, facultatif
PUBLIC_PORT=8791
PUBLIC_SITE_URL=https://stats.example.org
```

## Général

| Variable | Rôle | Défaut |
|---|---|---|
| `BRAND_NAME` | Nom affiché dans le tableau de bord et les pieds de page. | `DiscordiaBot` |
| `TZ_NAME` | Fuseau horaire. | `Europe/Paris` |
| `DEFAULT_LOCALE` | Langue de départ, `fr` ou `en`. | `fr` |
| `SOURCE_URL` | Lien vers le code source, exigé par l'AGPL-3.0 pour une version modifiée. | dépôt du projet |

`TZ_NAME` règle les heures des niveaux, anniversaires, messages programmés, giveaways, tickets, statistiques et League of Legends (défis de la semaine, soirées, statistiques par heure). Un changement prend effet au redémarrage du bot.

## Tableau de bord

| Variable | Rôle | Défaut |
|---|---|---|
| `WEB_HOST`, `WEB_PORT` | Adresse et port d'écoute. | `127.0.0.1`, `8790` |
| `BIND_ADDRESS` | Docker seulement : adresse de la machine où ouvrir les ports. | `127.0.0.1` |
| `PUBLIC_URL` | Adresse du tableau de bord vue par le navigateur. | `http://localhost:8790` |
| `DISCORD_CLIENT_ID`, `DISCORD_CLIENT_SECRET` | Connexion avec Discord (OAuth2). | vide |
| `PASSWORD_LOGIN` | `0` désactive la connexion par mot de passe. | `1` |
| `SECRET_KEY` | Clé de signature des sessions. Vide : générée une fois et conservée. | vide |
| `TRUSTED_PROXY` | Adresse, ou adresses séparées par des virgules, du reverse proxy dont les en-têtes `X-Forwarded-*` sont acceptés. | vide |

:::tip[Erreur « redirect_uri » avec Discord]
Déclarez exactement `PUBLIC_URL` suivi de `/auth/callback` dans **OAuth2 > Redirects** du portail développeur. L'adresse à copier s'affiche dans la page **Configuration** du tableau de bord, qui vérifie aussi que Discord la connaît.
:::

Voir aussi : [HTTPS et site public](reverse-proxy.md), avec les exemples Caddy et nginx et la valeur à donner à `TRUSTED_PROXY`, qui accepte plusieurs adresses séparées par des virgules.

## Site public

| Variable | Rôle | Défaut |
|---|---|---|
| `PUBLIC_PORT` | Second port, qui ne sert que les pages publiques. | vide |
| `PUBLIC_ONLY` | `1` : ce processus ne sert que les pages publiques. | `0` |
| `PUBLIC_SITE_URL` | Adresse publique de ce site. | vide |
| `PUBLIC_SITE_HSTS_SUBDOMAINS` | `1` ajoute `includeSubDomains` à l'en-tête HSTS. | `0` |
| `MATOMO_URL` | URL de votre instance Matomo (ex. `https://matomo.example.org`). Autorisée automatiquement dans la CSP. | vide |
| `MATOMO_SITE_ID` | Identifiant numérique du site dans Matomo. | vide |
| `MATOMO_COOKIES` | `1` active les cookies Matomo (`0` = mode sans cookies). | `0` |
| `MATOMO_TRACK_DASHBOARD` | `1` suit aussi le tableau de bord (sinon pages publiques et portail LoL uniquement). | `0` |

## Données et modules

| Variable | Rôle | Défaut |
|---|---|---|
| `PRESENCE_INTENT` | `1` active *Presence Intent* pour afficher le statut en ligne des membres (à activer aussi sur le portail Discord). | `0` |
| `PURGE_ON_LEAVE` | `1` efface les données d'un membre à son départ. | `0` |
| `AUDIT_RETENTION_DAYS` | Conservation du journal du tableau de bord, 0 pour illimitée. | `365` |
| `RIOT_API_KEY` | Clé Riot, prioritaire sur celle du tableau de bord. | vide |
| `DISCORDIABOT_EXTRA_MODULES` | Dossiers de modules tiers, séparés par `:`. | vide |
| `DISCORDIABOT_ALLOWED_MODULES` | Liste des modules tiers acceptés. | vide |
| `DISCORDIABOT_ALLOW_OVERRIDE` | `1` : un module tiers peut remplacer un module interne. | `0` |

:::caution[Modules tiers]
Un module tiers s'exécute avec tous les droits du bot. N'installez que du code en qui vous avez confiance.
:::
