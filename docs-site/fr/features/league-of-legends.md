# League of Legends

Un module complet pour les serveurs qui jouent ensemble : il suit les parties des membres volontaires et alimente un site public à votre nom.

<figure class="dx-window" markdown="span">
[![L'accueil du site : premier du serveur, records et dernières parties.](../assets/screens/lol-home.webp){ loading=lazy width=2040 height=1275 }](../assets/screens/lol-home.webp)
<figcaption>L'accueil du site : premier du serveur, records et dernières parties.</figcaption>
</figure>

## Lier son compte

Un membre tape `/lol lier Nom#TAG`. Il peut lier jusqu'à cinq comptes, choisir le principal et en retirer un à tout moment. `/lol prive` le retire du site public, `/lol notifications` coupe ses récaps.

Le module demande une clé API Riot, gratuite, à créer sur le portail développeur de Riot Games.

## Le site public

<figure class="dx-window" markdown="span">
[![Les joueurs, filtrables par rang, poste et activité.](../assets/screens/lol-players.webp){ loading=lazy width=2040 height=1275 }](../assets/screens/lol-players.webp)
<figcaption>Les joueurs, filtrables par rang, poste et activité.</figcaption>
</figure>

| Page | Contenu |
|---|---|
| Joueurs | Rang, champions favoris, forme récente et comparaison |
| Fiche joueur | Progression de la saison, parties, analyse, exploits et badges |
| Champions | Ceux que joue la communauté, avec le taux de victoire |
| Stats | Postes, files, jours et heures, duos |
| Ligue | Classement Elo des parties personnalisées |
| Défis, Rotation, Patch, Clash | L'actualité de la semaine |

<figure class="dx-window" markdown="span">
[![La fiche d'un joueur.](../assets/screens/lol-player.webp){ loading=lazy width=2040 height=1275 }](../assets/screens/lol-player.webp)
<figcaption>La fiche d'un joueur.</figcaption>
</figure>

<figure class="dx-window" markdown="span">
[![Les statistiques de la communauté.](../assets/screens/lol-stats.webp){ loading=lazy width=2040 height=1275 }](../assets/screens/lol-stats.webp)
<figcaption>Les statistiques de la communauté.</figcaption>
</figure>

<figure class="dx-window" markdown="span">
[![Les champions joués, sans leurs images car la démonstration est hors ligne.](../assets/screens/lol-champions.webp){ loading=lazy width=2040 height=1275 }](../assets/screens/lol-champions.webp)
<figcaption>Les champions joués, sans leurs images car la démonstration est hors ligne.</figcaption>
</figure>

## Dans Discord

- **Récaps** de fin de partie dans le salon de votre choix. Les résumés de soirée et de semaine sont coupés par défaut.
- **Profils** : `/lol profil`, `/lol partie`, `/lol live`, `/analyse`.
- **Équipes équilibrées** : `/lol equipes` répartit les joueurs d'un salon vocal en deux équipes, selon leur rang et leurs postes.
- **Recherche de duo** : `/lol duo` prévient les membres qui correspondent.
- **Rôles de rang** attribués automatiquement.
- **Défis de la semaine** et badges.
- **Résumé hebdomadaire** : `/semaine`.

## Ligue interne

<figure class="dx-window" markdown="span">
[![Le classement de la saison en cours.](../assets/screens/lol-league.webp){ loading=lazy width=2040 height=1275 }](../assets/screens/lol-league.webp)
<figcaption>Le classement de la saison en cours.</figcaption>
</figure>

Enregistrez le résultat de vos parties personnalisées 5v5 avec `/lol custom resultat`. Le bot calcule un classement Elo propre à votre serveur, remis à zéro chaque mois.

## Coach local, facultatif

Si vous hébergez un serveur Ollama, un modèle de langage peut rédiger un court bilan à partir des chiffres de la page Analyse. Les données ne vont qu'au serveur que vous indiquez.

!!! info "Riot Games"
    DiscordiaBot n'est pas approuvé par Riot Games et ne reflète pas ses opinions. Voir les [mentions complètes](../privacy.md#non-affiliation).
