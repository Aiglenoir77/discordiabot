# Tableau de bord

Tous les réglages passent par une interface web, sur ordinateur comme sur téléphone. Il n'y a pas de fichier de configuration à éditer pour la vie courante du bot.

<figure class="dx-window" markdown="span">
[![L'accueil : état du bot, chiffres du serveur et extensions actives.](assets/screens/home.webp){ loading=lazy width=2040 height=1187 }](assets/screens/home.webp)
<figcaption>L'accueil : état du bot, chiffres du serveur et extensions actives.</figcaption>
</figure>

## Choisir ses extensions

La page **Extensions** présente tous les modules, rangés par rubrique : jeux, serveur, communauté, contenu, vocal et support, analyse. Un interrupteur active ou coupe chacun d'eux, et ses réglages restent enregistrés. Le menu ne montre que les extensions actives.

## Régler une extension de jeu

La page d'un jeu est toujours rangée en cinq onglets, pour retrouver les mêmes réglages au même endroit :

| Onglet | Contenu |
| --- | --- |
| Vue d'ensemble | État de l'extension, ce qui reste à traiter, dernières parties |
| Membres | Comptes liés, comptes masqués |
| Suivi & annonces | Salons, annonces à activer, rôles de rang |
| Compétition | Équilibreur d'équipes, ligue interne, défis |
| Réglages | Clé du jeu, limites et maintenance |

<figure class="dx-window" markdown="span">
[![La page League of Legends du tableau de bord : état, tâches en attente et dernières parties.](assets/screens/lol-admin.webp){ loading=lazy width=2040 height=1275 }](assets/screens/lol-admin.webp)
<figcaption>La page League of Legends du tableau de bord : état, tâches en attente et dernières parties.</figcaption>
</figure>

## Se connecter

- **Avec Discord** : le bot vérifie que la personne est membre du serveur et relit ses rôles toutes les 10 minutes.
- **Avec un mot de passe** : un accès de secours, de 12 caractères au moins, qui donne tous les droits. Il peut être désactivé.

## Donner accès à l'équipe

<figure class="dx-window" markdown="span">
[![L'accès complet, la connexion Discord, la langue et les accès de l'équipe.](assets/screens/access.webp){ loading=lazy width=1664 height=1275 }](assets/screens/access.webp)
<figcaption>L'accès complet, la connexion Discord, la langue et les accès de l'équipe.</figcaption>
</figure>

Le propriétaire du serveur et les administrateurs ouvrent tous les modules. Pour les autres, vous associez un rôle ou un membre à une liste de modules. Un préréglage Modérateur ouvre la modération, l'AutoMod, le journal, les tickets, les giveaways, les sondages et les sessions.

L'onglet **Journal** garde la trace des actions faites depuis le tableau de bord, pendant 365 jours par défaut.

## Suivre les connexions

<figure class="dx-window" markdown="span">
[![Les connexions des 30 derniers jours, avec les tentatives refusées.](assets/screens/logins.webp){ loading=lazy width=1664 height=1275 }](assets/screens/logins.webp)
<figcaption>Les connexions des 30 derniers jours, avec les tentatives refusées.</figcaption>
</figure>

La page **Connexions**, réservée au propriétaire et aux administrateurs, montre qui s'est connecté, quand et depuis quelle adresse IP, ainsi que les tentatives refusées et leur raison. Elle se lit par date, par personne ou par adresse. Chaque ligne est effacée automatiquement au bout de 30 jours.

Derrière un reverse proxy, renseignez `TRUSTED_PROXY` : sans lui, toutes les visites semblent venir du proxy.

## Langue

Vous choisissez la langue du serveur, français ou anglais. Chaque visiteur peut changer celle de son interface, et les réponses privées du bot suivent la langue Discord du membre.

## Pages publiques

Le classement des niveaux, celui de l'économie et le site League of Legends se consultent sans connexion. Ils peuvent être servis sur un port séparé, qui ne donne aucun accès au tableau de bord : voir `PUBLIC_PORT` dans la [configuration](configuration.md#site-public).
