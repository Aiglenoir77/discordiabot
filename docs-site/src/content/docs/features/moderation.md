---
title: "Modération et sécurité"
---

Cinq modules couvrent la vie d'un membre, de son arrivée jusqu'à une éventuelle sanction : l'accueil, le règlement, la surveillance automatique, les sanctions et le journal.

## AutoMod

<figure class="dx-window">
  <a href="../assets/screens/automod.webp"><img src="../assets/screens/automod.webp" alt="L'activité des 7 derniers jours, les filtres les plus déclenchés et le préréglage en place." width="1664" height="1275" loading="lazy" /></a>
<figcaption>L'activité des 7 derniers jours, les filtres les plus déclenchés et le préréglage en place.</figcaption>
</figure>

Choisissez un préréglage pour démarrer, puis ajustez chaque filtre. L'onglet **Filtres** tient sur une page : une ligne par filtre avec ses actions, un interrupteur, et les réglages qui se déplient quand vous cliquez sur la ligne. Un seul bouton enregistre le tout.

| Préréglage | Comportement |
|---|---|
| Bienveillant | Bloque la haine, le harcèlement, le contenu sexuel et les arnaques. Les grossièretés passent. |
| Standard | Tous les dictionnaires, avec des sanctions graduées. Les arnaques valent un jour d'exclusion. |
| Strict | Liens filtrés, sanctions dès la gravité 1, expulsion des arnaqueurs. |

**Ce que les filtres reconnaissent**

- mots interdits, y compris écrits pour contourner le filtre (`c0nn4rd`, lettres espacées ou répétées) ;
- arnaques et hameçonnage, dont les domaines imitant Discord et Steam ;
- liens, invitations Discord, majuscules, mentions de masse, spam, emojis et pièces jointes.

<figure class="dx-window">
  <a href="../assets/screens/automod-dictionaries.webp"><img src="../assets/screens/automod-dictionaries.webp" alt="Les dictionnaires français et anglais, les mots personnalisés et les mots autorisés." width="1664" height="1275" loading="lazy" /></a>
<figcaption>Les dictionnaires français et anglais, les mots personnalisés et les mots autorisés.</figcaption>
</figure>

Chaque terme a une gravité de 1 à 3, et chaque gravité a ses actions : supprimer, avertir dans le salon, donner un avertissement, exclure ou expulser. Dans l'onglet **Mots interdits**, vous pouvez désactiver un terme précis, ajouter les vôtres et exempter des salons ou des rôles.

:::tip[Essayez avant d'appliquer]
L'onglet **Testeur** analyse une phrase avec vos réglages et montre ce qui se déclencherait, sans toucher au serveur.
:::

Les dictionnaires tolèrent volontairement les jurons d'exclamation et le vocabulaire de jeu. Les détections sont conservées 90 jours.

### Mise en route

1. Dans **Extensions**, activez **AutoMod** et **Modération**. L'action « Avertissement » a besoin du second.
2. Donnez au bot les permissions **Gérer les messages**, **Exclure temporairement des membres** et, selon vos sanctions, **Expulser** ou **Bannir des membres**.
3. Dans la **Vue d'ensemble**, choisissez **Standard**. Le bouton **Voir les changements** montre ce que le préréglage modifie avant de l'appliquer.
4. Ouvrez **Testeur** et essayez quelques phrases typiques de votre serveur.
5. Regardez l'onglet **Journal** pendant quelques jours, puis assouplissez les filtres trop sensibles.

### Les filtres et leurs valeurs de départ

| Filtre | Se déclenche quand | Départ | Actions |
|---|---|---|---|
| Arnaques & hameçonnage | Lien ou formule d'arnaque connus | Actif | Supprimer, exclusion d'un jour |
| Invitations Discord | Invitation vers un autre serveur | Actif | Supprimer, avertir dans le salon, avertissement |
| Majuscules | 70 % de majuscules, à partir de 12 lettres | Actif | Supprimer, avertir dans le salon |
| Mentions de masse | 6 mentions, ou @everyone et @here | Actif | Supprimer, avertissement |
| Spam / flood | 5 messages en 5 s, ou 3 messages identiques en 30 s | Actif | Supprimer, exclusion de 5 min |
| Emojis en masse / zalgo | 12 emojis, ou texte déformé | Actif | Supprimer, avertir dans le salon |
| Liens | Tout lien non autorisé | Coupé | Supprimer, avertir dans le salon |
| Pièces jointes / spoilers en masse | 5 fichiers | Coupé | Supprimer |

L'avertissement affiché dans le salon disparaît après 5 secondes. Son texte accepte `{user}` et `{rule}`.

### Gravité des mots interdits

| Gravité | Actions de départ |
|---|---|
| 1 | Supprimer, avertir dans le salon |
| 2 | Supprimer, avertissement |
| 3 | Supprimer, avertissement, exclusion d'une heure |

Pour un mot à vous, choisissez sa gravité et la façon de le chercher : **mot entier**, **début de mot** ou **n'importe où**. Préférez le mot entier : « n'importe où » déclenche aussi sur les mots plus longs qui le contiennent. Le bouton **Ajouter le préréglage gaming** autorise d'un coup le vocabulaire courant des joueurs.

### Qui n'est pas filtré

- les bots et les webhooks, toujours ;
- les membres qui ont la permission **Gérer les messages**, par défaut ;
- les rôles et salons des **Exemptions générales**, et ceux exemptés filtre par filtre. Un fil suit son salon parent.

### Règle native de Discord

**Créer la règle native** copie les termes de gravité 3 dans l'AutoMod intégré à Discord, qui bloque le message avant son affichage. Il accepte 1 000 mots au plus. Cette règle complète le module et reste active si le bot est arrêté.

## Sanctions et historique

<figure class="dx-window">
  <a href="../assets/screens/moderation.webp"><img src="../assets/screens/moderation.webp" alt="Les membres avertis et la prochaine sanction, puis l'historique." width="1664" height="1275" loading="lazy" /></a>
<figcaption>Les membres avertis et la prochaine sanction, puis l'historique.</figcaption>
</figure>

- **Membres avertis** : les plus avertis en tête, avec la prochaine sanction automatique.
- **Historique complet** : cliquez sur un membre pour ne voir que son dossier, filtrez par action, révoquez un avertissement, ajoutez une note interne.
- **Sanctions automatiques** : à un nombre d'avertissements donné, le bot exclut, expulse ou bannit. Les avertissements révoqués ne comptent pas.
- **Message privé** au membre sanctionné, avec un modèle à personnaliser.
- **Rôles exemptés**, qui ne reçoivent jamais de sanction automatique.

Commandes : `/warn`, `/timeout`, `/untimeout`, `/kick`, `/ban`, `/unban`, `/clear`, `/slowmode`, `/infractions`. Chacune exige la permission Discord correspondante.

### Réglages

| Réglage | Ce qu'il fait | Défaut |
|---|---|---|
| Message privé au membre | Prévient la personne sanctionnée. Variables : `{server}`, `{action}`, `{reason}`, `{duration}` | Actif |
| Sanctions automatiques | Action quand le membre atteint exactement ce nombre d'avertissements actifs, quatre paliers au plus | 3 : exclusion d'une heure ; 5 : expulsion |
| Rôles exemptés | Jamais de sanction automatique | Aucun |

### Au quotidien

- **Avertir** : `/warn membre:@Nom raison:Insultes`. Le motif est obligatoire.
- **Exclure un moment** : `/timeout membre:@Nom durée:1h`. Discord limite l'exclusion à 28 jours.
- **Nettoyer un salon** : `/clear nombre:20`. Discord refuse la suppression groupée au-delà de 14 jours.
- **Revoir un dossier** : `/infractions membre:@Nom`, ou l'onglet **Historique**.

L'onglet **Ajouter une entrée** enregistre un avertissement ou une **note interne**, visible de l'équipe seulement. Il n'agit pas sur Discord : pour exclure ou bannir, utilisez la commande.

:::note[Hiérarchie des rôles]
Le bot ne peut pas sanctionner le propriétaire du serveur, ni un membre dont le rôle est au-dessus du sien.
:::

## Journal du serveur

<figure class="dx-window">
  <a href="../assets/screens/logs.webp"><img src="../assets/screens/logs.webp" alt="Les derniers événements, jour par jour, avec une recherche et un filtre par catégorie." width="1664" height="1007" loading="lazy" /></a>
<figcaption>Les derniers événements, jour par jour, avec une recherche et un filtre par catégorie.</figcaption>
</figure>

Le journal publie dans le salon de votre choix : arrivées et départs, messages modifiés ou supprimés, rôles et pseudos, activité vocale, salons, invitations, bannissements. Il reçoit aussi les événements des autres modules. Chaque catégorie s'active séparément et des salons peuvent être ignorés. L'historique est conservé 30 jours par défaut.

La page s'ouvre sur les **Événements**, classés par jour. Cherchez un mot ou l'identifiant d'un membre ou d'un salon, ou cliquez sur le nom d'un membre pour ne voir que ce qui le concerne.

### Mise en route

1. Créez un salon privé, visible de l'équipe et du bot.
2. Dans **Réglages**, choisissez-le comme **salon de logs**.
3. Cliquez sur **Envoyer un log de test**.
4. Donnez au bot la permission **Voir les logs du serveur**, pour qu'il indique qui a fait un changement.

### Réglages

| Réglage | Ce qu'il fait | Défaut |
|---|---|---|
| Événements du serveur | 10 catégories, activables une par une ou toutes ensemble | Toutes actives |
| Événements des modules | Actions des autres extensions : tickets, giveaways, AutoMod… | Tous actifs |
| Conserver l'historique | Durée en jours dans le tableau de bord | 30 jours |
| Ignorer les bots | Laisse de côté l'activité des autres bots | Oui |
| Salons ignorés | Choisissez un salon dans la liste, puis **Ajouter le salon** | Salon de logs, toujours |

## Règlement et validation

<figure class="dx-window">
  <a href="../assets/screens/rules.webp"><img src="../assets/screens/rules.webp" alt="Le règlement et son aperçu, mis à jour pendant la saisie." width="1664" height="1275" loading="lazy" /></a>
<figcaption>Le règlement et son aperçu, mis à jour pendant la saisie.</figcaption>
</figure>

Rédigez le règlement, choisissez le rôle, publiez. Le membre clique sur le bouton, reçoit le rôle et accède au serveur. Une modification met à jour le message déjà publié. L'onglet **Validations** liste les personnes qui ont accepté.

### Mise en route

1. Créez un rôle **Membre** et placez-le sous celui du bot.
2. Dans les permissions du serveur, retirez à **@everyone** l'accès aux salons à protéger, et donnez-le au rôle **Membre**. Gardez le salon du règlement visible de tous.
3. Écrivez le texte, 4 096 caractères au plus, et contrôlez l'aperçu à côté.
4. Choisissez le salon, le rôle et le texte du bouton, 80 caractères au plus.
5. Cliquez sur **Publier le règlement**, puis testez avec un compte ordinaire.

Une option retire le rôle si le membre clique une seconde fois. Pour publier un nouveau message au lieu de modifier l'ancien, videz le champ **Id du message publié**, dans **Après le clic, et message publié**.

:::caution[Membres déjà présents]
Donnez le rôle aux membres actuels avant de fermer les salons, sinon ils en perdent l'accès jusqu'à leur validation.
:::

## Bienvenue et départs

<figure class="dx-window">
  <a href="../assets/screens/welcome.webp"><img src="../assets/screens/welcome.webp" alt="Le message d'arrivée et son aperçu." width="1664" height="1146" loading="lazy" /></a>
<figcaption>Le message d'arrivée et son aperçu.</figcaption>
</figure>

Le message d'arrivée peut être un texte simple ou un encadré avec l'avatar du membre. Vous pouvez ajouter un message privé, un message de départ et des rôles donnés à l'arrivée. Chacun a son onglet, avec un aperçu qui suit vos changements. **Enregistrer et tester** publie un message de test dans le salon de bienvenue.

Variables disponibles : `{user}` (mention), `{username}` (nom), `{server}` (serveur) et `{count}` (nombre de membres).

### Réglages

| Réglage | Ce qu'il fait | Défaut |
|---|---|---|
| Message d'arrivée | Salon, texte et format : encadré ou texte simple | Actif |
| Message de départ | Annonce le départ d'un membre | Coupé |
| Message privé | Envoyé au nouveau membre, s'il accepte les messages privés | Coupé |
| Rôles donnés à l'arrivée | Attribués aussitôt, sans validation | Aucun |
| Ignorer les bots | Pas de message quand un bot arrive | Actif |

:::tip[Avec le module Règlement]
Si un rôle donne accès au serveur après validation du règlement, ne l'ajoutez pas aux rôles d'arrivée : il serait donné avant.
:::
