# DiscordiaBot

[English](README.md) · **Français** · [Site et documentation](https://aiglenoir77.github.io/discordiabot/)

[![Tableau de bord de DiscordiaBot](docs-site/fr/assets/screens/home.webp)](https://aiglenoir77.github.io/discordiabot/)

Un bot communautaire Discord libre et auto-hébergé, avec tableau de bord web. Python 3.14, discord.py, FastAPI, SQLite. Licence : **AGPL-3.0**.

- Modulaire : modération, niveaux, économie et mini-jeux, tickets, sondages, giveaways, musique, messages programmés, statistiques, messages
  d'accueil, League of Legends (profils, récaps, rangs, site public de statistiques, équilibreur d'équipes) et plus.
- Français et anglais partout (tableau de bord, commandes slash, site public).
- Vos données restent dans un seul fichier SQLite ; les membres peuvent les exporter ou les effacer (`/donnees exporter`, `/donnees effacer`).
- Écrivez votre propre module dans un dossier : voir [docs-site/fr/writing-a-module.md](docs-site/fr/writing-a-module.md).

## Essayer en deux minutes (sans jeton Discord ni clé Riot)

```bash
cd platform
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python -m discordiabot.demo        # http://127.0.0.1:8790/public/lol, mot de passe du tableau de bord : demo-discordia
```

La démo utilise une base neuve avec des données fictives et une fausse API Riot ; rien ne sort de votre machine.

## Installer

Voir le [guide d'installation](https://aiglenoir77.github.io/discordiabot/getting-started/) : application Discord,
`platform/.env.example`, image Docker prête à l'emploi (`docker compose up -d`, voir [docs/docker.md](docs/docker.md)) ou `python -m discordiabot.main`. Construire le site de documentation :
`pip install -r requirements-docs.txt && zensical build && zensical build -f zensical.en.toml`.

## Ouvrir le site public

Pour n'exposer que le site public de statistiques, définissez `PUBLIC_PORT` (un second serveur qui ne sert que `/public`) et pointez votre
reverse proxy HTTPS dessus ; `TRUSTED_PROXY` = IP du proxy. N'exposez jamais le tableau de bord lui-même sans HTTPS. Détails :
[configuration](docs-site/fr/configuration.md).

## Contribuer et sécurité

[CONTRIBUTING.md](CONTRIBUTING.md) · [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) · [SECURITY.md](SECURITY.md) · [CHANGELOG.md](CHANGELOG.md) · [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)

## Non affilié

DiscordiaBot est un projet indépendant. Il n'est **ni affilié, ni approuvé, ni parrainé par Discord Inc. ou Riot Games, Inc.** League of
Legends et Riot Games sont des marques ou des marques déposées de Riot Games, Inc. DiscordiaBot a été créé selon la politique « Legal Jibber
Jabber » de Riot Games, avec des éléments appartenant à Riot Games. Riot Games ne soutient ni ne parraine ce projet.
