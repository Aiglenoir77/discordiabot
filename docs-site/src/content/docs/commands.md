---
title: "Commandes"
---

DiscordiaBot expose **3 commandes slash** pensées uniquement pour les joueurs dans Discord (`/lol`, `/eco`, `/profil`). Toutes les actions secondaires passent par des **boutons interactifs** dans Discord, et toute la configuration ou modération passe par le **tableau de bord web** (ainsi que les panneaux à boutons dans les salons pour les tickets et salons vocaux temporaires).

Les noms ci-dessous sont ceux d'un Discord en français (ou dans toute langue autre que l'anglais). En anglais, `/profil` devient `/profile`.

## League of Legends (`/lol`)

| Commande | Effet | Options |
|---|---|---|
| `/lol profil` | Fiche du joueur avec boutons interactifs (*Mes comptes Riot*, *Analyse*, *Badges*, *Exploits*, *Défis & Actus*, lien vers le site) | `membre?` `riot_id?` `compte?` |
| `/lol partie` | Dernière partie détaillée d'un membre | `membre?` |
| `/lol live` | Partie en cours d'un membre | `membre?` |
| `/lol equipes` | Former deux équipes équilibrées (salon vocal ou liste de mentions) | `salon?` `membres?` |
| `/lol duo` | Chercher un partenaire de duo parmi les membres liés | `poste` `creneau?` `file?` |
| `/lol classement` | Classement du serveur (rang solo/duo puis LP) |  |
| `/lol semaine` | Résumé de la semaine de la communauté (bilan, MVP, progressions, soirée) |  |

Depuis le bouton **🔗 Mes comptes Riot** de `/lol profil`, chaque joueur peut lier jusqu'à 5 comptes, choisir son compte principal, délier un compte, régler ses postes préférés, masquer son profil du site public et gérer ses notifications de récap ou de duo.

## Économie et mini-jeux (`/eco`)

| Commande | Effet | Options |
|---|---|---|
| `/eco` | Ouvre ton portefeuille (ou celui d'un membre) avec boutons *Daily*, *Travailler*, *Boutique*, *Inventaire*, *Classement*, *Payer* et *Mini-jeux* (*Défi du jour*, *Pile ou face*, *Dés*, *Machine à sous*, *Blackjack*, *Duel*) | `membre?` |

## Profil serveur (`/profil`)

| Commande | Effet | Options |
|---|---|---|
| `/profil` | Affiche ta carte de niveau / XP et ton anniversaire, avec boutons *Classement*, *Anniversaires* (voir les prochains, définir ou effacer le tien) et *Mes données* (export JSON ou effacement RGPD) | `membre?` |

## Fonctions sans commande `/`

- **Modération, Giveaways, Statistiques, Musique & Radios, Sessions de jeu, Sondages :** pilotés depuis le tableau de bord web (`/members`, `/modules/…`) et par les boutons des messages publiés sur Discord.
- **Salons vocaux temporaires et Tickets :** chaque salon vocal temporaire et chaque ticket dispose de son propre **panneau à boutons** publié dans le salon.
- **Commandes personnalisées :** les administrateurs peuvent toujours ajouter leurs propres commandes slash ou préfixes depuis le module *Commandes personnalisées* du tableau de bord.
