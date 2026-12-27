# Journal des versions (Changelog)

> **Langue :** Français · [English](CHANGELOG.en.md) · **Documentation :** [Version web](https://aiglenoir77.github.io/discordiabot/changelog/)

Suivi structuré selon *Keep a Changelog* et le versionnage sémantique (**SemVer**) :
- **Majeure (`X.0.0`)** : refonte, nouveau socle ou évolution structurante du contrat.
- **Mineure (`X.Y.0`)** : nouvelles fonctionnalités rétrocompatibles (tableau de bord, bot, LoL).
- **Sous-mineure / Correctif (`X.Y.Z`)** : corrections, ajustements d'ergonomie, sécurité et maintenance.

## Sommaire des versions

| Version | Date | Type | Résumé |
|---|---|---|---|
| [`v1.3.0`](#130---2026-12-26) | 2026-12-26 | Mineure | Menu Discord allégé à 3 commandes joueur |
| [`v1.2.0`](#120---2026-12-26) | 2026-12-26 | Mineure | Journal des versions unifié et accessible partout |
| [`v1.1.2`](#112---2026-12-26) | 2026-12-26 | Sous-mineure | Correction du panneau de filtres des objets LoL |
| [`v1.1.1`](#111---2026-12-24) | 2026-12-24 | Sous-mineure | Page Membres, renommage du paquet et sécurité CI |
| [`v1.1.0`](#110---2026-12-23) | 2026-12-23 | Mineure | Tableau de bord 1.1, vitrine publique, Objets/Runes et Replay |
| [`v1.0.0`](#100---2026-12-22) | 2026-12-22 | Majeure | Première version open source de DiscordiaBot (AGPL-3.0) |

## [1.3.0] - 2026-12-26

> **Mineure : Menu Discord allégé à 3 commandes joueur**  
> Simplification radicale du menu `/` dans Discord avec uniquement `/lol`, `/eco` et `/profil`, pilotés par boutons interactifs ; l'administration et les fonctions de salon passent par le tableau de bord web et les panneaux de boutons.

### Modifié

- **[Bot Discord] Menu Discord réduit à 3 commandes joueur (/lol, /eco, /profil) :** Regroupement des niveaux, anniversaires et droits RGPD dans /profil, du portefeuille, de la boutique et des mini-jeux dans /eco, et simplification de /lol à 7 sous-commandes joueur avec boutons sur /lol profil.
- **[Tableau de bord] Administration et fonctions de salon sur le tableau de bord et les panneaux :** Retrait des commandes slash d'administration, de modération, de musique, de sessions, de sondages, de tickets et de vocaux temporaires, désormais pilotés via le tableau de bord web et les boutons publiés dans les salons.


## [1.2.0] - 2026-12-26

> **Mineure : Journal des versions unifié et accessible partout**  
> Suivi des versions majeure, mineure et sous-mineure depuis une source unique, lisible sur GitHub, dans le tableau de bord, sur le site public LoL et dans la documentation.

### Ajouté

- **[Tableau de bord] Page Nouveautés dans le tableau de bord (/changelog) :** Historique complet classé par version majeure, mineure et sous-mineure avec filtres par type et par domaine, lien discret depuis le pied de menu et accès via la recherche rapide (Ctrl+K).
- **[Tableau de bord] Page publique des nouveautés communautaires (/public/nouveautes) :** Lorsque la page publique de la communauté est activée, les visiteurs peuvent consulter les dernières évolutions directement depuis le pied de page.
- **[League of Legends] Page Nouveautés sur le site public LoL (/public/lol/nouveautes) :** Journal dédié aux joueurs au thème Hextech avec accès rapide par version, filtre entre nouveautés joueur et notes complètes, lien en pied de page et indexation sitemap.xml.
- **[Sécurité & Infra] Source unique bilingue et documentation Zensical :** Génération contrôlée de CHANGELOG.md (fr), CHANGELOG.en.md (en) et des pages Nouveautés du site de documentation depuis platform/discordiabot/releases.json.


## [1.1.2] - 2026-12-26

> **Sous-mineure : Correction du panneau de filtres des objets LoL**  
> Alignement visuel du menu latéral gauche de /public/lol/objets sur le reste du site public Hextech.

### Corrigé

- **[League of Legends] Menu de filtres sur /public/lol/objets :** Remplacement de la classe obsolète lx-chip par lx-c, encapsulation dans la carte latérale .lx-rc avec compteur du catalogue et amélioration du focus clavier et de la cible tactile mobile.


## [1.1.1] - 2026-12-24

> **Sous-mineure : Page Membres, renommage du paquet et sécurité CI**  
> Ajout de l'annuaire d'administration des membres, renommage du paquet Python en discordiabot et mise à jour des dépendances.

### Ajouté

- **[Tableau de bord] Annuaire et gestion des membres (/members) :** Liste complète avec recherche, filtres, expulsion et bannissement sécurisés respectant la hiérarchie des rôles, et option PRESENCE_INTENT=1 pour afficher le statut en ligne.

### Modifié

- **[Sécurité & Infra] Renommage du paquet Python vers discordiabot :** Unification des imports, scripts, Docker, CI et documentation sous le nom discordiabot tout en conservant le repli rétrocompatible pour les anciennes variables et bases existantes.

### Sécurité & Technique

- **[Sécurité & Infra] Dépendances et chaîne CI :** Mise à jour de discord.py, Babel, packaging et des actions GitHub v7, avec blocage de davey >= 0.2.0 pour compatibilité et suivi documenté de pip-audit.


## [1.1.0] - 2026-12-23

> **Mineure : Tableau de bord 1.1, vitrine publique, Objets/Runes et Replay**  
> Évolution majeure de l'ergonomie du tableau de bord, ouverture de la page publique communauté et enrichissement complet du portail League of Legends.

### Ajouté

- **[Tableau de bord] Nouvel accueil, recherche rapide (Ctrl+K) et mode démo complet :** Points à traiter, agenda sur 7 jours, accès rapide aux modules via Ctrl+K, contrat des modules 1.1.0 et serveur fictif complet via python -m discordiabot.demo.
- **[Tableau de bord] Page publique de la communauté (/public) :** Vitrine optionnelle (désactivée par défaut, réglable dans /community) présentant sessions, giveaways, classements et liens publics sans exposer de données privées.
- **[League of Legends] Catalogues publics Objets et Runes :** Pages /public/lol/objets et /public/lol/runes avec filtres, recettes, arbres à 4 paliers et statistiques calculées sur les parties de la communauté.
- **[League of Legends] Collection et défis Riot par joueur :** Onglet /collection sur les fiches joueur regroupant les défis Riot (lol-challenges-v1), paliers et maîtrise des champions chargés en tâche de fond.
- **[League of Legends] Coach IA interactif et Replay amélioré :** Questions libres sur la page Analyse (« Demandez à vos statistiques ») protégées par aiguard, et replay enrichi d'icônes d'objectifs, plaques de tourelles, raccourcis combats et extraits ?t=.

### Modifié

- **[Tableau de bord] Administration allégée et documentation refondue :** Fiche dédiée par membre LoL (/modules/lol/member/{id}), vouvoiement harmonisé, navigation cohérente et refonte visuelle complète du site de documentation fr/en.


## [1.0.0] - 2026-12-22

> **Majeure : Première version open source de DiscordiaBot (AGPL-3.0)**  
> Publication du socle communautaire complet (21 modules, tableau de bord bilingue, portail League of Legends, conformité RGPD, Docker et documentation).

### Ajouté

- **[Bot Discord] 21 modules communautaires intégrés :** Modération, AutoMod, règlement, bienvenue, journaux, niveaux XP, économie, menus de rôles, commandes personnalisées, messages programmés, salons vocaux temporaires, alertes, sondages, giveaways, anniversaires, statistiques, tickets, sessions, musique, embeds et LoL.
- **[League of Legends] Portail public et suivi League of Legends :** Suivi en direct, prédictions, ligue interne, badges, soirées, résumé de semaine, fiches joueurs (radar, analyse, saison), fiches champions (compétences, calculateur, comparateur) et aperçus Open Graph.
- **[Tableau de bord] Assistant /setup, i18n fr/en et modules externes :** Première configuration guidée en 5 étapes, traduction complète français/anglais, suivi des connexions (/logins), sélection de rôles/salons par étiquettes et API stable pour modules tiers.

### Sécurité & Technique

- **[Sécurité & Infra] RGPD, sécurité réseau, Docker et CI :** Commandes /donnees exporter|effacer, protection CSRF/SSRF, gitleaks, sauvegardes automatisées, image Docker multi-architecture GHCR et export public sans données privées.


[1.3.0]: https://github.com/Aiglenoir77/discordiabot/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/Aiglenoir77/discordiabot/compare/v1.1.2...v1.2.0
[1.1.2]: https://github.com/Aiglenoir77/discordiabot/compare/v1.1.1...v1.1.2
[1.1.1]: https://github.com/Aiglenoir77/discordiabot/compare/v1.1.0...v1.1.1
[1.1.0]: https://github.com/Aiglenoir77/discordiabot/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/Aiglenoir77/discordiabot/releases/tag/v1.0.0
