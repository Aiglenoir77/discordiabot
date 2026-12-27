---
title: "Confidentialité"
---

**La personne qui administre une installation est responsable du traitement des données.** Tout est stocké dans la base SQLite de cette installation. Rien n'est envoyé aux auteurs du projet.

## Données traitées

| Module | Données personnelles | Conservation |
|---|---|---|
| Niveaux | identifiant Discord, pseudo, nombre de messages, XP, minutes vocales | tant que le module est utilisé |
| Économie | identifiant, pseudo, solde, transactions, achats, parties | tant que le module est utilisé |
| Statistiques | identifiant, compteurs de messages et de vocal par jour | réglable, de 7 à 3650 jours |
| League of Legends | identifiant, comptes Riot liés, rangs, parties suivies, badges ; pour chaque partie, les 10 joueurs | tant que le module est utilisé ; bouton *Délier* dans `/lol profil` |
| Modération | identifiant, pseudo, sanction, modérateur, motif | conservées, pour les besoins de la modération |
| AutoMod | identifiant, pseudo, extrait du message | 90 jours |
| Journal | identifiant, contenu des messages modifiés ou supprimés, vocal, rôles | 30 jours par défaut |
| Tickets | identifiant, pseudo, transcription des échanges | conservés, comme dossier de support |
| Anniversaires | identifiant, pseudo, jour et mois, année facultative | jusqu'à suppression depuis `/profil` |
| Sondages, giveaways, sessions, règlement | identifiant, votes, participations, inscriptions, acceptation du règlement | tant que le module est utilisé, ou jusqu'à effacement depuis `/profil` |
| Tableau de bord | journal des actions, accès par rôle ou membre | 365 jours par défaut |
| Connexions au tableau de bord | adresse IP, date, résultat ; identifiant et pseudo avec Discord | 30 jours |

## Droits des membres

- Depuis `/profil` → **Mes données** → **Exporter (JSON)**, le bot envoie un fichier JSON avec les données du membre dans tous les modules. Les identifiants techniques des comptes Riot n'y figurent pas.
- Depuis `/profil` → **Mes données** → **Effacer mes données**, le bot les efface après confirmation. Restent conservés les sanctions, les tickets, les connexions au tableau de bord (30 jours au plus), les mises de paris internes et les parties des autres joueurs.
- Avec `PURGE_ON_LEAVE=1`, l'effacement est automatique quand un membre quitte le serveur.

## Si vous administrez le bot

Le journal technique du serveur web et vos sauvegardes peuvent aussi contenir des adresses IP : leur durée dépend de votre machine.

Informez vos membres, indiquez un contact et traitez les demandes que les commandes ne couvrent pas. Respectez aussi les conditions de Discord et de Riot Games. Cette page est un modèle à adapter, pas un avis juridique.

## Ce site

Ce site ne dépose pas de cookie. Il mesure son audience avec Matomo, un outil open source installé sur le serveur du projet (`matomo.eagleblack.fr`). Votre navigateur lui envoie l'adresse et le titre des pages ouvertes, le site d'où vous venez, les liens externes et les téléchargements cliqués, l'heure de la visite et des informations techniques comme la taille de l'écran. Comme pour toute connexion, ce serveur reçoit aussi votre adresse IP et le nom de votre navigateur. Un bloqueur de publicités peut empêcher cette mesure sans gêner la lecture. Le bot et son tableau de bord ne contiennent pas cet outil.

Votre navigateur garde en local le choix du thème clair ou sombre. Il est hébergé par GitHub Pages, qui peut enregistrer les adresses IP des visiteurs pour sa sécurité.

<a id="non-affiliation"></a>

## Non-affiliation
DiscordiaBot est un projet indépendant. Il n'est ni affilié à Discord Inc. ou Riot Games, Inc., ni approuvé ou parrainé par ces sociétés.

League of Legends et Riot Games sont des marques ou des marques déposées de Riot Games, Inc. DiscordiaBot a été créé selon la politique « Legal Jibber Jabber » de Riot Games, avec des éléments appartenant à Riot Games. Riot Games ne soutient ni ne parraine ce projet.
