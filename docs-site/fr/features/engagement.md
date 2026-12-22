# Animation de la communauté

Six modules pour faire participer les membres, chacun utilisable seul.

## Niveaux et XP

<figure class="dx-window" markdown="span">
[![Le podium, l'XP distribuée et les derniers passages de niveau.](../assets/screens/levels.webp){ loading=lazy width=1664 height=1044 }](../assets/screens/levels.webp)
<figcaption>Le podium, l'XP distribuée et les derniers passages de niveau.</figcaption>
</figure>

Les membres gagnent de l'XP en écrivant et, si vous le souhaitez, en vocal. Un message rapporte de l'XP une seule fois par délai, ce qui rend le spam inutile. En vocal, l'XP ne compte pas pour une personne seule, en sourdine totale ou dans le salon AFK.

| Rythme proposé | XP par message | Délai |
|---|---|---|
| Classique | 15 à 25 | 60 s |
| Rapide | 25 à 40 | 45 s |
| Détendu | 10 à 15 | 90 s |

- **Rôles récompenses** à chaque palier, cumulés ou remplacés par le plus haut.
- **Multiplicateurs** par rôle et par salon, jusqu'à ×10, et événements temporaires ×1,5, ×2 ou ×3.
- **Simulateur** : il convertit vos réglages en nombre de messages ou en heures de vocal.
- **Annonces** de passage de niveau, avec plusieurs messages tirés au hasard.

<figure class="dx-window" markdown="span">
[![La carte de rang se personnalise avec un aperçu immédiat.](../assets/screens/levels-card.webp){ loading=lazy width=1664 height=1275 }](../assets/screens/levels-card.webp)
<figcaption>La carte de rang se personnalise avec un aperçu immédiat.</figcaption>
</figure>

Dans le panneau, l'onglet **Réglages** règle les gains et les annonces, **Récompenses et carte** les rôles et la carte. L'XP boostée se lance depuis la **Vue d'ensemble**.

La carte affichée par `/rank` accepte une couleur d'accent, six fonds et une image personnelle. Le classement peut aussi être publié sur une page web, sans connexion.

<figure class="dx-window" markdown="span">
[![Le classement public, à partager avec vos membres.](../assets/screens/public-levels.webp){ loading=lazy width=2040 height=1275 }](../assets/screens/public-levels.webp)
<figcaption>Le classement public, à partager avec vos membres.</figcaption>
</figure>

## Économie et mini-jeux

<figure class="dx-window" markdown="span">
[![La monnaie en circulation, les membres les plus riches et les dernières transactions.](../assets/screens/economy.webp){ loading=lazy width=1664 height=1275 }](../assets/screens/economy.webp)
<figcaption>La monnaie en circulation, les membres les plus riches et les dernières transactions.</figcaption>
</figure>

Une monnaie virtuelle, dont vous choisissez le nom et le symbole. Elle n'a aucune valeur réelle et ne s'achète pas.

- **Gains** : messages, vocal, `/daily` avec bonus de série, `/work`, passage de niveau.
- **Boutique** : rôles, couleurs de pseudo, boosts d'XP et articles que l'équipe remet à la main.
- **Mini-jeux** : pile ou face, dés, machine à sous, blackjack et duel, avec mises minimale et maximale. Ils sont coupés par défaut.
- **Défi du jour** : une question gaming, une seule réponse par membre.
- **Garde-fous** : taxe sur les paiements, âge minimum du compte et plafond d'envoi par jour.

Les montants se règlent dans l'onglet **Gains**, avec un simulateur qui estime ce que gagne un membre actif par jour. L'onglet **Jeux et défis** réunit les mini-jeux, le défi du jour et sa banque de questions.

<figure class="dx-window" markdown="span">
[![La boutique : prix, stock et état de chaque article.](../assets/screens/economy-shop.webp){ loading=lazy width=1664 height=840 }](../assets/screens/economy-shop.webp)
<figcaption>La boutique : prix, stock et état de chaque article.</figcaption>
</figure>

## Sondages

<figure class="dx-window" markdown="span">
[![Le détail d'un sondage en cours.](../assets/screens/poll-detail.webp){ loading=lazy width=1664 height=1004 }](../assets/screens/poll-detail.webp)
<figcaption>Le détail d'un sondage en cours.</figcaption>
</figure>

De 2 à 10 options, choix unique ou multiple, vote anonyme ou non, résultats visibles en direct ou à la fin. Un sondage peut être réservé à un rôle et se clôturer à une date donnée. Créez-le depuis le web ou avec `/sondage créer`.

## Giveaways

<figure class="dx-window" markdown="span">
[![Les giveaways en cours.](../assets/screens/giveaways.webp){ loading=lazy width=1664 height=840 }](../assets/screens/giveaways.webp)
<figcaption>Les giveaways en cours.</figcaption>
</figure>

Les membres participent avec un bouton. Vous pouvez exiger un rôle, un niveau ou un âge minimum de compte, et donner des chances supplémentaires à certains rôles. Le tirage se fait à l'heure prévue, avec la possibilité de tirer de nouveaux gagnants.

## Anniversaires

<figure class="dx-window" markdown="span">
[![Le calendrier des anniversaires enregistrés.](../assets/screens/birthdays.webp){ loading=lazy width=1664 height=840 }](../assets/screens/birthdays.webp)
<figcaption>Le calendrier des anniversaires enregistrés.</figcaption>
</figure>

Chaque membre enregistre sa date avec `/anniversaire définir`. L'année est facultative : sans elle, l'âge n'est jamais annoncé. Le bot publie l'annonce à l'heure choisie et peut donner un rôle pour la journée.

## Rôles en libre-service

<figure class="dx-window" markdown="span">
[![Un menu de rôles et son comportement.](../assets/screens/rolemenus.webp){ loading=lazy width=1664 height=1275 }](../assets/screens/rolemenus.webp)
<figcaption>Un menu de rôles et son comportement.</figcaption>
</figure>

Les membres choisissent leurs rôles avec des boutons, une liste déroulante ou des réactions. Le mode unique n'en autorise qu'un à la fois, et un menu peut proposer jusqu'à 25 rôles.
