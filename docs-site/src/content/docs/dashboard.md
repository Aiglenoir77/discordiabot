---
title: "Tableau de bord"
---

Tous les réglages passent par une interface web, sur ordinateur comme sur téléphone. Il n'y a pas de fichier de configuration à éditer pour la vie courante du bot.

<figure class="dx-window">
  <a href="assets/screens/home.webp"><img src="assets/screens/home.webp" alt="L'accueil : points à traiter, agenda des sept prochains jours et activité du serveur." width="2040" height="1275" loading="lazy" /></a>
<figcaption>L'accueil : points à traiter, agenda des sept prochains jours et activité du serveur.</figcaption>
</figure>

## Lire l'accueil

- **À traiter** : tickets sans réponse, message programmé qui n'est pas parti, flux en panne, pic de messages relevés par AutoMod. Chaque ligne mène à la page qui règle le problème, et le menu affiche le nombre de points à côté du module.
- **À venir** : sessions, fins de giveaway, anniversaires et messages programmés des sept prochains jours.
- **Messages des sept derniers jours** : comparaison avec la semaine d'avant, si le module Statistiques est actif.
- **Derniers changements de l'équipe** : visible par le propriétaire et les administrateurs.

Chaque personne ne voit que les modules auxquels elle a accès.

## Recherche rapide

Appuyez sur `Ctrl+K` (ou `⌘K` sur Mac, `/` ou le bouton **Rechercher…** du menu) pour ouvrir la palette d'accès rapide. Tapez un mot comme « anniversaire », « rôle DJ » ou « compteur » pour ouvrir directement l'onglet ou le réglage voulu. La recherche ne montre que les pages auxquelles votre compte a accès.

## Choisir ses extensions

La page **Extensions** présente tous les modules, rangés par rubrique : jeux, serveur, communauté, contenu, vocal et support, analyse. Un interrupteur active ou coupe chacun d'eux, et ses réglages restent enregistrés. Le menu ne montre que les extensions actives.

Pour débuter, activez trois ou quatre modules, réglez-les, puis ajoutez les suivants. Une suite qui fonctionne bien : Bienvenue, Règlement, Modération, AutoMod et Journal, puis l'animation. Le [tableau des permissions](discord-app.md#permissions) indique ce que chaque module demande.

## Régler une extension de jeu

La page d'un jeu est toujours rangée en cinq onglets, pour retrouver les mêmes réglages au même endroit :

| Onglet | Contenu |
| --- | --- |
| Vue d'ensemble | État de l'extension, ce qui reste à traiter, dernières parties |
| Membres | Comptes liés, comptes masqués |
| Suivi & annonces | Salons, annonces à activer, rôles de rang |
| Compétition | Équilibreur d'équipes, ligue interne, défis |
| Réglages | Clé du jeu, limites et maintenance |

<figure class="dx-window">
  <a href="assets/screens/lol-admin.webp"><img src="assets/screens/lol-admin.webp" alt="La page League of Legends du tableau de bord : état, tâches en attente et dernières parties." width="2040" height="1275" loading="lazy" /></a>
<figcaption>La page League of Legends du tableau de bord : état, tâches en attente et dernières parties.</figcaption>
</figure>

## Se connecter

- **Avec Discord** : le bot vérifie que la personne est membre du serveur et relit ses rôles toutes les 10 minutes.
- **Avec un mot de passe** : un accès de secours, de 12 caractères au moins, qui donne tous les droits. Il peut être désactivé.

La session dure 14 jours sur le même navigateur. Cinq mots de passe faux en 10 minutes bloquent l'adresse pendant 15 minutes.

| Personne | Avec Discord | Avec le mot de passe |
|---|---|---|
| Propriétaire, administrateurs | Tous les modules | Tous les modules |
| Équipe déclarée dans **Accès** | Ses modules | Tous les modules, si elle connaît le mot de passe |
| Simple membre | Refusé | Tous les modules, s'il connaît le mot de passe |
| Personne hors du serveur | Refusé | Tous les modules, si elle connaît le mot de passe |

Gardez donc le mot de passe pour le secours, et donnez à l'équipe un accès par Discord. Voir [comment l'activer](discord-app.md#connexion-discord).

## Donner accès à l'équipe

<figure class="dx-window">
  <a href="assets/screens/access.webp"><img src="assets/screens/access.webp" alt="L'accès complet, la connexion Discord, la langue et les accès de l'équipe." width="1664" height="1275" loading="lazy" /></a>
<figcaption>L'accès complet, la connexion Discord, la langue et les accès de l'équipe.</figcaption>
</figure>

Le propriétaire du serveur et les administrateurs ouvrent tous les modules. Pour les autres, vous associez un rôle ou un membre à une liste de modules. Un préréglage Modérateur ouvre la modération, l'AutoMod, le journal, les tickets, les giveaways, les sondages et les sessions.

L'onglet **Journal** garde la trace des actions faites depuis le tableau de bord, pendant 365 jours par défaut.

1. Ouvrez **Accès** et choisissez un rôle, ou l'identifiant d'un membre.
2. Cochez ses modules, ou **tous les modules**, y compris ceux ajoutés plus tard.
3. Enregistrez. La personne se connecte avec Discord et ne voit que ses modules.

Les droits de plusieurs rôles s'additionnent. Enregistrer de nouveau un rôle remplace sa liste. Un rôle retiré sur Discord cesse d'ouvrir le tableau de bord en 10 minutes au plus.

## Annuaire des membres

La page **Membres** (`/members`), accessible aux gestionnaires et aux modérateurs autorisés sur **Modération**, recense tous les membres du serveur avec recherche, filtres (rôle, salon vocal, exclusions temporaires, humains/bots) et actions **Expulser** ou **Bannir** sécurisées (hiérarchie des rôles, raison, message privé facultatif et journal `📋│logs`).

Pour afficher aussi le statut en ligne/hors ligne de chaque membre, activez *Presence Intent* dans le portail développeur Discord et définissez `PRESENCE_INTENT=1` dans `.env`.

## Suivre les connexions

<figure class="dx-window">
  <a href="assets/screens/logins.webp"><img src="assets/screens/logins.webp" alt="Les connexions des 30 derniers jours, avec les tentatives refusées." width="1664" height="1275" loading="lazy" /></a>
<figcaption>Les connexions des 30 derniers jours, avec les tentatives refusées.</figcaption>
</figure>

La page **Connexions**, réservée au propriétaire et aux administrateurs, montre qui s'est connecté, quand et depuis quelle adresse IP, ainsi que les tentatives refusées et leur raison. Elle se lit par date, par personne ou par adresse. Chaque ligne est effacée automatiquement au bout de 30 jours.

Derrière un reverse proxy, renseignez `TRUSTED_PROXY` : sans lui, toutes les visites semblent venir du proxy.

Que faire d'une tentative inconnue ? Un refus isolé n'est pas grave : la porte est restée fermée. Si une connexion **réussie** vous surprend, changez `DASHBOARD_PASSWORD`, donnez une nouvelle valeur à `SECRET_KEY` pour fermer toutes les sessions, puis relancez le bot. La commande `openssl rand -hex 32` en produit une.

## Langue

Vous choisissez la langue du serveur, français ou anglais. Chaque visiteur peut changer celle de son interface, et les réponses privées du bot suivent la langue Discord du membre.

Les commandes suivent la même règle : un membre dont Discord est en anglais voit `/birthday set`, les autres `/anniversaire définir`. Voir la [liste des commandes](commands.md).

## Pages publiques

<figure class="dx-window">
  <a href="assets/screens/public-community.webp"><img src="assets/screens/public-community.webp" alt="La page publique de la communauté : prochaines sessions, giveaways, classements et liens actifs." width="2040" height="1275" loading="lazy" /></a>
<figcaption>La page publique de la communauté : prochaines sessions, giveaways, classements et liens actifs.</figcaption>
</figure>

La **Page publique** (`/public`), désactivée par défaut, se règle depuis **Page publique** (`/community`) dans le menu : phrase de présentation, lien d'invitation Discord facultatif et choix des blocs affichés sans données privées.

Le classement des niveaux, celui de l'économie et le site League of Legends se consultent sans connexion. Ils peuvent être servis sur un port séparé, qui ne donne aucun accès au tableau de bord : voir `PUBLIC_PORT` dans la [configuration](configuration.md#site-public).
