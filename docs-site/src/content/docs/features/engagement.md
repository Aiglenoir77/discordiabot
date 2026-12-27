---
title: "Animation de la communauté"
---

Six modules pour faire participer les membres, chacun utilisable seul.

## Niveaux et XP

<figure class="dx-window">
  <a href="../assets/screens/levels.webp"><img src="../assets/screens/levels.webp" alt="Le podium, l'XP distribuée et les derniers passages de niveau." width="1664" height="1044" loading="lazy" /></a>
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

<figure class="dx-window">
  <a href="../assets/screens/levels-card.webp"><img src="../assets/screens/levels-card.webp" alt="La carte de rang se personnalise avec un aperçu immédiat." width="1664" height="1275" loading="lazy" /></a>
<figcaption>La carte de rang se personnalise avec un aperçu immédiat.</figcaption>
</figure>

Dans le panneau, l'onglet **Réglages** règle les gains et les annonces, **Récompenses et carte** les rôles et la carte. L'XP boostée se lance depuis la **Vue d'ensemble**.

La carte affichée par `/rank` accepte une couleur d'accent, six fonds et une image personnelle. Le classement peut aussi être publié sur une page web, sans connexion.

<figure class="dx-window">
  <a href="../assets/screens/public-levels.webp"><img src="../assets/screens/public-levels.webp" alt="Le classement public, à partager avec vos membres." width="2040" height="1275" loading="lazy" /></a>
<figcaption>Le classement public, à partager avec vos membres.</figcaption>
</figure>

### Mise en route

1. Activez le module, puis donnez au bot **Gérer les rôles** si vous prévoyez des récompenses.
2. Dans **Réglages**, choisissez un rythme et l'endroit des annonces : **salon courant**, **salon fixe**, **message privé** ou **désactivé**.
3. Excluez les salons de commandes et de bots.
4. Dans **Récompenses et carte**, associez vos rôles à des niveaux.

### Réglages

| Réglage | Ce qu'il fait | Défaut |
|---|---|---|
| XP par message | Tirage entre deux valeurs, une fois par délai | 15 à 25, toutes les 60 s |
| XP vocale | Par minute, à partir de deux personnes | 10 |
| Multiplicateurs | De 0 à 10. Le plus élevé des rôles s'applique, puis celui du salon | ×1 |
| XP boostée | ×1,5, ×2 ou ×3 pendant 2 h, 24 h, 48 h ou une semaine | Aucune |
| Garder les anciens rôles récompenses | Cumule les rôles au lieu de garder le plus haut | Non |
| Salons et rôles exclus | Aucun gain d'XP. Les fils suivent leur salon | Aucun |

Le texte d'annonce accepte `{user}`, `{username}`, `{level}` et `{xp}`.

### Combien d'XP pour un niveau ?

Passer du niveau *n* au suivant demande `5n² + 50n + 100` XP. Atteindre le niveau 20 représente 23 850 XP, soit environ 1 193 messages comptés ou 40 heures de vocal.

### Corriger et exporter

`/xp` ajoute, retire ou fixe l'XP d'un membre. Le bouton **Modifier** de l'onglet **Classement** fait la même chose, et permet de remettre ce membre à zéro. Le classement s'exporte en CSV. La remise à zéro complète, dans la **Zone dangereuse**, demande de taper `RESET` : faites une [sauvegarde](../maintenance.md#sauvegarder) avant.

## Économie et mini-jeux

<figure class="dx-window">
  <a href="../assets/screens/economy.webp"><img src="../assets/screens/economy.webp" alt="La monnaie en circulation, les membres les plus riches et les dernières transactions." width="1664" height="1275" loading="lazy" /></a>
<figcaption>La monnaie en circulation, les membres les plus riches et les dernières transactions.</figcaption>
</figure>

Une monnaie virtuelle, dont vous choisissez le nom et le symbole. Elle n'a aucune valeur réelle et ne s'achète pas.

- **Gains** : messages, vocal, `/daily` avec bonus de série, `/work`, passage de niveau.
- **Boutique** : rôles, couleurs de pseudo, boosts d'XP et articles que l'équipe remet à la main.
- **Mini-jeux** : pile ou face, dés, machine à sous, blackjack et duel, avec mises minimale et maximale. Ils sont coupés par défaut.
- **Défi du jour** : une question gaming, une seule réponse par membre.
- **Garde-fous** : taxe sur les paiements, âge minimum du compte et plafond d'envoi par jour.

Les montants se règlent dans l'onglet **Gains**, avec un simulateur qui estime ce que gagne un membre actif par jour. L'onglet **Jeux et défis** réunit les mini-jeux, le défi du jour et sa banque de questions.

<figure class="dx-window">
  <a href="../assets/screens/economy-shop.webp"><img src="../assets/screens/economy-shop.webp" alt="La boutique : prix, stock et état de chaque article." width="1664" height="840" loading="lazy" /></a>
<figcaption>La boutique : prix, stock et état de chaque article.</figcaption>
</figure>

### Gains de départ

| Source | Montant | Fréquence |
|---|---|---|
| Messages | 1 à 3 | Toutes les 60 s |
| Vocal | 1 par minute | À partir de deux personnes |
| `/daily` | 100, plus 20 par jour de série | Une fois par jour, série comptée jusqu'à 7 jours |
| `/work` | 60 à 140 | Toutes les 4 h |
| Passage de niveau | 50 par niveau | À chaque niveau |
| Défi du jour | 150 | Une fois par jour |

Avec ces valeurs, un membre très actif gagne environ 600 pièces par jour. Servez-vous-en pour fixer vos prix.

### Articles de la boutique

| Type | Ce que reçoit le membre |
|---|---|
| Rôle permanent | Un rôle, sans limite de durée |
| Rôle temporaire | Un rôle retiré après 1 à 365 jours |
| Couleur de pseudo | Un rôle de couleur |
| Boost d'XP personnel | Un multiplicateur de 1,1 à 5, pendant 1 à 720 heures |
| Article personnalisé | Ce que vous voulez : l'équipe le remet à la main |

Chaque article a un prix et, si vous le souhaitez, un stock, une limite par membre et un rôle requis. Deux idées pour commencer : une couleur de pseudo à 1 500 pièces et un rôle VIP de 7 jours à 2 500. Pour les articles personnalisés, choisissez un salon d'équipe : les achats à remettre y sont annoncés.

### Mini-jeux

| Jeu | Mises | Délai |
|---|---|---|
| Pile ou face, dés | 10 à 500 | 10 s |
| Machine à sous | 10 à 300 | 15 s |
| Blackjack | 20 à 1 000 | 20 s |
| Duel | 10 à 1 000 | 30 s, avec 60 s pour accepter |

L'avantage de la maison, de 0 à 20 %, vaut 3 % au départ. Vous pouvez limiter les jeux à certains salons ; sans choix, ils sont permis partout.

### Paiements entre membres

`/payer` est actif, sans taxe. Le compte Discord doit avoir au moins 7 jours et un membre envoie 5 000 pièces par jour au plus. Ces trois valeurs se règlent : elles limitent les comptes créés pour cumuler des gains.

## Sondages

<figure class="dx-window">
  <a href="../assets/screens/poll-detail.webp"><img src="../assets/screens/poll-detail.webp" alt="Le détail d'un sondage en cours." width="1664" height="879" loading="lazy" /></a>
<figcaption>Le détail d'un sondage en cours.</figcaption>
</figure>

De 2 à 10 options, choix unique ou multiple, vote anonyme ou non, résultats visibles en direct ou à la fin. Un sondage peut être réservé à un rôle et se clôturer à une date donnée. Créez-le depuis le web ou avec `/sondage créer`.

### Options

| Réglage | Ce qu'il fait | Défaut |
|---|---|---|
| Durée ou date de fin | Clôture automatique. Vide : clôture à la main | Vide |
| Choix multiple | Plusieurs réponses par membre | Non |
| Vote anonyme | Ne montre pas qui a voté quoi | Oui |
| Résultats en direct | Sinon, ils apparaissent à la clôture | Oui |
| Rôle requis | Réserve le vote à un rôle | Aucun |
| Ouvert à tous | Tout membre peut créer un sondage. Sinon, il faut **Gérer les messages** | Non |

Exemple : `/sondage créer question:Quel jeu ce soir ? options:Valorant | Minecraft | Rocket League durée:2h`. Les options se séparent par une barre `|`, et un emoji placé devant est repris sur le bouton. `/sondage terminer` clôture avant l'heure.

## Giveaways

<figure class="dx-window">
  <a href="../assets/screens/giveaways.webp"><img src="../assets/screens/giveaways.webp" alt="Les giveaways en cours." width="1664" height="840" loading="lazy" /></a>
<figcaption>Les giveaways en cours.</figcaption>
</figure>

Les membres participent avec un bouton. Vous pouvez exiger un rôle, un niveau ou un âge minimum de compte, et donner des chances supplémentaires à certains rôles. Le tirage se fait à l'heure prévue, avec la possibilité de tirer de nouveaux gagnants.

### Lancer un tirage

1. Onglet **Nouveau giveaway**, ou `/giveaway start`.
2. Indiquez le lot, le nombre de gagnants (1 au départ) et la durée : `30m`, `1h30m`, `2d` ou `1w`. Une durée remplace la date de fin.
3. Ajoutez si besoin un rôle requis, un niveau minimum ou un âge minimum de compte. Ces conditions sont contrôlées à la participation.
4. Donnez des chances supplémentaires à certains rôles : chaque rôle bonus ajoute une participation.

À la fin, le bot tire les gagnants parmi les participations. `/giveaway reroll` tire un nouveau gagnant si quelqu'un ne se manifeste pas. `/giveaway cancel` arrête sans tirage. Ces commandes demandent **Gérer le serveur**.

## Anniversaires

<figure class="dx-window">
  <a href="../assets/screens/birthdays.webp"><img src="../assets/screens/birthdays.webp" alt="Le calendrier des anniversaires enregistrés." width="1664" height="840" loading="lazy" /></a>
<figcaption>Le calendrier des anniversaires enregistrés.</figcaption>
</figure>

Chaque membre enregistre sa date avec `/anniversaire définir`. L'année est facultative : sans elle, l'âge n'est jamais annoncé. Le bot publie l'annonce à l'heure choisie et peut donner un rôle pour la journée.

### Réglages

| Réglage | Ce qu'il fait | Défaut |
|---|---|---|
| Heure d'annonce | Dans le fuseau du bot. Si le bot était arrêté, il rattrape le jour même | 09:00 |
| Rôle du jour | Donné pour la journée | Aucun |
| Afficher l'âge | Seulement si le membre a indiqué son année | Oui |
| Message privé | Ajoute un mot en privé | Non |

Le message accepte `{user}`, `{username}`, `{age}` et `{server}`. L'équipe peut enregistrer une date dans l'onglet **Ajouter** ou avec `/anniversaire admin-définir`. Un membre parti n'est plus annoncé.

## Rôles en libre-service

<figure class="dx-window">
  <a href="../assets/screens/rolemenus.webp"><img src="../assets/screens/rolemenus.webp" alt="Un menu de rôles : les choix proposés et l'aperçu du message." width="1664" height="1275" loading="lazy" /></a>
<figcaption>Un menu de rôles : les choix proposés et l'aperçu du message.</figcaption>
</figure>

Les membres choisissent leurs rôles avec des boutons, une liste déroulante ou des réactions. Le mode unique n'en autorise qu'un à la fois, et un menu peut proposer jusqu'à 25 rôles.

### Créer un menu

1. Placez le rôle du bot au-dessus de tous les rôles proposés.
2. Créez un menu. Dans l'onglet **Rôles proposés**, choisissez son salon et ajoutez les rôles, chacun avec un emoji.
3. Dans **Message**, choisissez la présentation (**boutons**, **menu déroulant** ou **réactions**), le titre et le texte. L'aperçu suit vos changements.
4. Dans **Règles**, choisissez un mode, puis publiez.

| Mode | Comportement |
|---|---|
| Normal | Un clic donne le rôle, un second le retire |
| Unique | Un seul rôle du menu à la fois |
| Vérification | Donne le rôle, sans pouvoir le retirer |
| Retrait | Ne fait que retirer le rôle |

Un menu accepte 25 rôles, ou 20 avec des réactions. Vous pouvez limiter le nombre de rôles par membre et exiger un rôle pour s'en servir.

:::note[Après une modification]
Le message déjà publié ne change pas tout seul : cliquez sur **Mettre à jour le message**. En mode unique avec réactions, le bot a besoin de **Gérer les messages** pour retirer l'ancienne réaction.
:::
