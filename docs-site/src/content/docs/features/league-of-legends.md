---
title: "League of Legends"
---

Un module complet pour les serveurs qui jouent ensemble : il suit les parties des membres volontaires et alimente un site public à votre nom.

<figure class="dx-window">
  <a href="../assets/screens/lol-home.webp"><img src="../assets/screens/lol-home.webp" alt="L'accueil du site : premier du serveur, records et dernières parties." width="2040" height="1275" loading="lazy" /></a>
<figcaption>L'accueil du site : premier du serveur, records et dernières parties.</figcaption>
</figure>

## Lier son compte

Un membre tape `/lol lier Nom#TAG`. Il peut lier jusqu'à cinq comptes, choisir le principal et en retirer un à tout moment. `/lol prive` le retire du site public, `/lol notifications` coupe ses récaps.

Le module demande une clé API Riot, gratuite, à créer sur le portail développeur de Riot Games.

### Obtenir la clé Riot

1. Connectez-vous au [portail développeur Riot](https://developer.riotgames.com/) avec un compte Riot.
2. La clé de développement affichée fonctionne aussitôt, mais expire après 24 heures. Elle sert à essayer.
3. Demandez une **Personal API Key** en décrivant votre serveur privé. Elle n'expire pas chaque jour.
4. Collez-la dans l'onglet **Réglages**, ou dans `RIOT_API_KEY`, qui est prioritaire.
5. Choisissez le **serveur de jeu** de votre communauté, puis testez la clé.

Les comptes liés sont contrôlés toutes les 30 secondes au départ. Si votre serveur compte beaucoup de joueurs, espacez ce contrôle, jusqu'à 30 minutes.

## Le site public

<figure class="dx-window">
  <a href="../assets/screens/lol-players.webp"><img src="../assets/screens/lol-players.webp" alt="Les joueurs, filtrables par rang, poste et activité." width="2040" height="1275" loading="lazy" /></a>
<figcaption>Les joueurs, filtrables par rang, poste et activité.</figcaption>
</figure>

| Page | Contenu |
|---|---|
| Joueurs | Rang, champions favoris, forme récente et comparaison |
| Page de partie | Chronologie, statistiques fines et replay animé avec raccourcis combats et extraits partageables |
| Fiche joueur | Progression de la saison, parties, analyse, collection (défis Riot), exploits et badges |
| Champions | Ceux que joue la communauté, avec le taux de victoire |
| Objets | Catalogue filtrable, recettes, améliorations et taux de victoire |
| Runes | Les cinq arbres de runes et les choix de la communauté |
| Stats | Postes, files, jours et heures, duos |
| Ligue | Classement Elo des parties personnalisées |
| Défis, Rotation, Patch, Clash | L'actualité de la semaine |

<figure class="dx-window">
  <a href="../assets/screens/lol-player.webp"><img src="../assets/screens/lol-player.webp" alt="La fiche d'un joueur." width="2040" height="1275" loading="lazy" /></a>
<figcaption>La fiche d'un joueur.</figcaption>
</figure>

<figure class="dx-window">
  <a href="../assets/screens/lol-stats.webp"><img src="../assets/screens/lol-stats.webp" alt="Les statistiques de la communauté." width="2040" height="1275" loading="lazy" /></a>
<figcaption>Les statistiques de la communauté.</figcaption>
</figure>

<figure class="dx-window">
  <a href="../assets/screens/lol-champions.webp"><img src="../assets/screens/lol-champions.webp" alt="Les champions joués, sans leurs images car la démonstration est hors ligne." width="2040" height="1275" loading="lazy" /></a>
<figcaption>Les champions joués, sans leurs images car la démonstration est hors ligne.</figcaption>
</figure>

Le site est servi avec le tableau de bord, sous `/public/lol`, et sur un [port séparé](../reverse-proxy.md) si vous l'ouvrez à Internet. Renseignez son adresse dans **Réglages** pour que les messages du bot y renvoient. Un membre masqué n'y apparaît nulle part.

## Dans Discord

- **Récaps** de fin de partie, de soirée et de semaine, dans le salon de votre choix. Tous sont coupés par défaut.
- **Profils** : `/lol profil`, `/lol partie`, `/lol live`, `/analyse`.
- **Équipes équilibrées** : `/lol equipes` répartit les joueurs d'un salon vocal en deux équipes, selon leur rang et leurs postes.
- **Recherche de duo** : `/lol duo` prévient les membres qui correspondent.
- **Rôles de rang** attribués automatiquement.
- **Défis de la semaine** et badges.
- **Résumé hebdomadaire** : `/semaine`.

### Annonces

Chaque annonce s'active dans **Suivi & annonces**.

| Annonce | Moment | Défaut |
|---|---|---|
| Fin de partie, partie en cours, changement de rang | Au fil des parties | Coupé |
| Exploits | Pentakill, partie parfaite, série de victoires… | Actif |
| Bilan de soirée | Après 90 minutes sans partie | Coupé |
| Distinctions de la semaine | Lundi à 18 h | Coupé |
| Résumé de la communauté | Lundi à 10 h, dès 3 parties | Coupé |
| Rotation gratuite | Mardi à 10 h | Actif |
| Nouveau patch, Clash | À leur parution | Actif |

Commencez par la fin de partie dans un salon dédié : sur un serveur actif, elle publie beaucoup.

### Équipes équilibrées

`/lol equipes` donne un score à chacun : 400 points par palier, 100 par division, et une base de 1 200 (Or IV) pour les non-classés. Jouer hors de ses postes enlève des points. Indiquez-les avec `/lol postes`. Deux salons, bleu et rouge, peuvent accueillir les équipes si le bot a **Déplacer des membres**.

### Rôles de rang

Associez un rôle à chacun des dix paliers. Le bot l'actualise avec le compte principal du membre. Son propre rôle doit être au-dessus.

### Duo et défis

Une recherche `/lol duo` reste ouverte 2 heures ; `/lol duo-notifs` règle qui veut être mentionné. Les défis de la semaine rapportent 50, 100 ou 200 pièces, plus 150 si les trois sont réussis, quand le module Économie est actif.

### Paris en pièces

Coupés au départ. Ils ouvrent pendant 5 minutes au début d'une partie suivie, avec des mises de 10 à 500 pièces virtuelles. Une partie annulée est remboursée. Ils demandent le module Économie et l'annonce des parties en cours.

## Ligue interne

<figure class="dx-window">
  <a href="../assets/screens/lol-league.webp"><img src="../assets/screens/lol-league.webp" alt="Le classement de la saison en cours." width="2040" height="1275" loading="lazy" /></a>
<figcaption>Le classement de la saison en cours.</figcaption>
</figure>

Enregistrez le résultat de vos parties personnalisées 5v5 avec `/lol custom resultat`. Le bot calcule un classement Elo propre à votre serveur. Le 1er de chaque mois, chaque score fait la moitié du chemin vers 1 000 : l'avance s'atténue sans disparaître.

| Réglage | Ce qu'il fait | Défaut |
|---|---|---|
| Score de départ | Le même pour tous, ou de 700 à 1 300 selon le rang | 1 000 |
| Vitesse d'évolution | Plus forte pendant les 5 premières parties | 48, puis 32 |
| Rappel mensuel vers 1 000 | Part de l'écart conservée | La moitié |
| Rôle de champion | Donné au premier de la saison écoulée | Aucun |

## Coach local, facultatif

Si vous hébergez un serveur Ollama, un modèle de langage peut rédiger un court bilan à partir des chiffres de la page Analyse. Les données ne vont qu'au serveur que vous indiquez.

:::note[Riot Games]
DiscordiaBot n'est pas approuvé par Riot Games et ne reflète pas ses opinions. Voir les [mentions complètes](../privacy.md#non-affiliation).
:::

Vous pouvez aussi poser une question courte dans **Demandez à vos statistiques** sous le bilan de la page Analyse : la réponse reste strictement bornée aux chiffres calculés affichés.

Dans **Réglages**, indiquez l'adresse d'Ollama et le modèle. Une réponse est gardée 6 heures, et le coach en rédige 20 par heure au plus. Sans carte graphique, une rédaction peut dépasser le délai de 90 secondes : prenez un petit modèle ou allongez ce délai, jusqu'à 300 secondes.
