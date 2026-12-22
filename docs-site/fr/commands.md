# Commandes

DiscordiaBot propose 96 commandes slash. Une commande n'agit que si son module est actif. Les options suivies de `?` sont facultatives.

Les noms ci-dessous sont ceux d'un Discord en français, ou dans toute autre langue que l'anglais. Un membre dont Discord est en anglais voit les noms anglais, par exemple `/birthday set` pour `/anniversaire définir` : la page anglaise de cette liste les donne tous.

La colonne **Permission Discord** indique la permission demandée au départ. Vous pouvez la changer, ou limiter une commande à un rôle ou à un salon, dans **Paramètres du serveur > Intégrations**.

## Modération

| Commande | Effet | Options | Permission Discord |
|---|---|---|---|
| `/warn` | Avertir un membre | `membre` `raison` | Exclure temporairement des membres |
| `/timeout` | Exclure temporairement un membre (28 jours max) | `membre` `durée` `raison?` | Exclure temporairement des membres |
| `/untimeout` | Lever l'exclusion temporaire d'un membre | `membre` `raison?` | Exclure temporairement des membres |
| `/kick` | Expulser un membre du serveur | `membre` `raison?` | Expulser des membres |
| `/ban` | Bannir un utilisateur du serveur | `membre` `raison?` `supprimer_messages?` | Bannir des membres |
| `/unban` | Révoquer le bannissement d'un utilisateur | `identifiant` `raison?` | Bannir des membres |
| `/clear` | Supprimer des messages récents (moins de 14 jours) | `nombre` `membre?` | Gérer les messages |
| `/infractions` | Afficher l'historique de modération d'un membre | `membre` | Exclure temporairement des membres |
| `/slowmode` | Régler le mode lent du salon (0 pour le désactiver) | `secondes` | Gérer les salons |

## Niveaux et XP

| Commande | Effet | Options | Permission Discord |
|---|---|---|---|
| `/rank` | Affiche la carte de rang d'un membre. | `membre?` |  |
| `/leaderboard` | Affiche le top 10 des membres les plus actifs. |  |  |
| `/xp` | Ajoute, retire ou définit l'XP d'un membre. | `action` `membre` `quantité` | Gérer le serveur |

## Économie et mini-jeux

| Commande | Effet | Options | Permission Discord |
|---|---|---|---|
| `/solde` | Affiche ton solde (ou celui d'un membre). | `membre?` |  |
| `/payer` | Envoie des pièces à un membre. | `membre` `montant` |  |
| `/classement-coins` | Les 10 membres les plus riches. |  |  |
| `/daily` | Récupère ta récompense quotidienne (bonus de série). |  |  |
| `/work` | Travaille pour gagner des pièces. |  |  |
| `/boutique` | Ouvre la boutique du serveur. |  |  |
| `/inventaire` | Tes achats en cours. |  |  |
| `/pile-ou-face` | Mise sur pile ou face. | `mise` `choix` |  |
| `/des` | Lance deux dés contre le bot : le plus haut total gagne. | `mise` |  |
| `/machine-a-sous` | Tente ta chance à la machine à sous. | `mise` |  |
| `/blackjack` | Une main de blackjack contre le croupier. | `mise` |  |
| `/duel` | Défie un membre : le gagnant empoche les deux mises. | `membre` `mise` |  |
| `/defi-du-jour` | La question gaming du jour : une seule réponse par membre. |  |  |
| `/coins` | Donne, retire ou définit le solde d'un membre. | `action` `membre` `montant` | Gérer le serveur |

## Sondages

| Commande | Effet | Options |
|---|---|---|
| `/sondage créer` | Créer un sondage à boutons dans ce salon | `question` `options` `durée?` `multiple?` `anonyme?` `résultats_en_direct?` `rôle_requis?` |
| `/sondage terminer` | Clôturer un sondage maintenant | `id` |

## Giveaways

| Commande | Effet | Options | Permission Discord |
|---|---|---|---|
| `/giveaway start` | Lancer un giveaway | `prix` `durée` `gagnants?` `salon?` `rôle_requis?` | Gérer le serveur |
| `/giveaway end` | Terminer un giveaway maintenant et tirer les gagnants | `id` | Gérer le serveur |
| `/giveaway reroll` | Tirer de nouveaux gagnants pour un giveaway terminé | `id` `nombre?` | Gérer le serveur |
| `/giveaway cancel` | Annuler un giveaway en cours (sans tirage) | `id` | Gérer le serveur |
| `/giveaway list` | Lister les giveaways en cours |  | Gérer le serveur |

## Anniversaires

| Commande | Effet | Options |
|---|---|---|
| `/anniversaire définir` | Enregistrer ta date d'anniversaire | `jour` `mois` `année?` |
| `/anniversaire supprimer` | Effacer ta date d'anniversaire |  |
| `/anniversaire voir` | Voir la date d'anniversaire d'un membre | `membre?` |
| `/anniversaire prochains` | Les 10 prochains anniversaires du serveur |  |
| `/anniversaire admin-définir` | (Modération) Enregistrer l'anniversaire d'un membre | `membre` `jour` `mois` `année?` |

## Sessions de jeu

| Commande | Effet | Options |
|---|---|---|
| `/session créer` | Planifier une session de jeu | `jeu` `quand` `places?` `description?` `rôle?` `durée?` |
| `/session liste` | Les prochaines sessions de jeu |  |
| `/session moi` | Mes prochaines sessions |  |
| `/session annuler` | Annuler une session (organisateur ou modérateur) | `session` `série?` |

## Vocaux temporaires

| Commande | Effet | Options |
|---|---|---|
| `/voice rename` | Renommer ton salon vocal temporaire | `nom` |
| `/voice limit` | Limiter le nombre de places (0 = illimité) | `places` |
| `/voice lock` | Verrouiller ton salon (plus personne ne peut entrer) |  |
| `/voice unlock` | Déverrouiller ton salon |  |
| `/voice kick` | Expulser un membre de ton salon | `membre` |
| `/voice transfer` | Transférer la propriété de ton salon | `membre` |
| `/voice claim` | Réclamer le salon si son propriétaire est parti |  |

## Musique et radios

| Commande | Effet | Options |
|---|---|---|
| `/radio jouer` | Lancer une radio dans ton salon vocal | `station` |
| `/radio url` | Jouer un lien de flux audio (Icecast, MP3, m3u, pls…) | `lien` |
| `/radio stop` | Arrêter la radio et libérer le salon vocal |  |
| `/radio volume` | Régler le volume de la radio (0 à 150) | `niveau` |
| `/radio info` | Afficher la radio en cours avec ses commandes |  |
| `/radio liste` | Lister les stations disponibles |  |
| `/musique jouer` | Jouer un titre ou une liste de la bibliothèque (ajout à la file) | `titre` |
| `/musique file` | Afficher la file d'attente |  |
| `/musique suivant` | Passer au titre suivant |  |
| `/musique pause` | Mettre la lecture en pause |  |
| `/musique reprendre` | Reprendre la lecture |  |
| `/musique boucle` | Répéter le titre, la file, ou rien | `mode?` |
| `/musique melanger` | Mélanger les titres à venir |  |

## Tickets

| Commande | Effet | Options |
|---|---|---|
| `/ticket fermer` | Fermer ce ticket (transcription puis suppression du salon) | `raison?` |
| `/ticket ajouter` | Ajouter un membre à ce ticket (staff) | `membre` |
| `/ticket retirer` | Retirer un membre de ce ticket (staff) | `membre` |
| `/ticket renommer` | Renommer le salon de ce ticket (staff) | `nom` |

## Statistiques

| Commande | Effet | Options |
|---|---|---|
| `/stats` | Résumé de l'activité du serveur sur les 7 derniers jours. |  |

## League of Legends

| Commande | Effet | Options |
|---|---|---|
| `/lol custom resultat` | Enregistrer le résultat d'une partie de ligue interne | `gagnant` `partie?` |
| `/lol lier` | Lier un compte Riot (Nom#TAG) à ton profil Discord (jusqu'à 5) | `riot_id` `etiquette?` |
| `/lol principal` | Choisir ton compte Riot principal | `riot_id` |
| `/lol delier` | Retirer un de tes comptes Riot liés | `riot_id?` |
| `/lol comptes` | Comptes Riot liés d'un membre, rangs et compte principal | `membre?` |
| `/lol recharger` | Administrateurs : recharger l'historique des parties enregistrées | `membre?` |
| `/lol importer` | Modérateurs : importer les dernières parties absentes (sans annonce) | `membre?` `nombre?` |
| `/lol notifications` | Activer ou couper les récaps automatiques de tes parties | `activer` |
| `/lol prive` | Masquer ou réafficher ton profil (ou un compte) sur le site public | `riot_id?` |
| `/lol postes` | Indiquer tes postes préférés (pour l'équilibreur d'équipes) | `principal?` `secondaire?` |
| `/lol duo` | Chercher un partenaire de duo parmi les membres liés | `poste` `creneau?` `file?` |
| `/lol duo-notifs` | Être mentionné quand une demande de duo te correspond | `activer` |
| `/lol profil` | Profil League of Legends d'un membre ou d'un Riot ID | `membre?` `riot_id?` `compte?` |
| `/lol partie` | Dernière partie détaillée d'un membre | `membre?` |
| `/lol live` | Partie en cours d'un membre | `membre?` |
| `/lol exploits` | Derniers exploits et compteurs (pentas, parties parfaites…) | `membre?` |
| `/lol badges` | Badges et succès d'un membre | `membre?` |
| `/lol classement` | Classement du serveur (rang solo/duo puis LP) |  |
| `/lol equipes` | Former deux équipes équilibrées (salon vocal ou liste de membres) | `salon?` `membres?` |
| `/lol ligue` | Classement de la ligue interne et tes stats | `membre?` |
| `/lol defis` | Défis de la semaine et ta progression | `membre?` |
| `/lol defis-historique` | Défis des semaines passées et séries de semaines complétées |  |
| `/lol rotation` | Champions gratuits de la semaine |  |
| `/lol patch` | Dernier patch : notes officielles et résumé des changements |  |
| `/lol clash` | Prochain week-end Clash et équipes de la communauté |  |
| `/analyse` | LoL : analyse de jeu d'un membre (radar, style, point fort, image et lien) | `membre?` `periode?` |
| `/semaine` | LoL : résumé de la semaine de la communauté (bilan, MVP, progressions, soirée) |  |

## Données personnelles

| Commande | Effet | Options |
|---|---|---|
| `/donnees exporter` | Recevoir une copie de tes données (fichier JSON) |  |
| `/donnees effacer` | Effacer tes données personnelles (niveaux, économie, LoL…) |  |
