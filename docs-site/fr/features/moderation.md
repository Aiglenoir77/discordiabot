# Modération et sécurité

Cinq modules couvrent la vie d'un membre, de son arrivée jusqu'à une éventuelle sanction : l'accueil, le règlement, la surveillance automatique, les sanctions et le journal.

## AutoMod

<figure class="dx-window" markdown="span">
[![Le préréglage en place, l'activité des 7 derniers jours et les filtres les plus déclenchés.](../assets/screens/automod.webp){ loading=lazy width=1664 height=1275 }](../assets/screens/automod.webp)
<figcaption>Le préréglage en place, l'activité des 7 derniers jours et les filtres les plus déclenchés.</figcaption>
</figure>

Choisissez un préréglage pour démarrer, puis ajustez chaque filtre. L'onglet **Filtres** tient sur une page : une ligne par filtre, un interrupteur, et les réglages détaillés qui se déplient au besoin. Un seul bouton enregistre le tout.

| Préréglage | Comportement |
|---|---|
| Bienveillant | Bloque la haine, le harcèlement, le contenu sexuel et les arnaques. Les grossièretés passent. |
| Standard | Tous les dictionnaires, avec des sanctions graduées. Les arnaques valent un jour d'exclusion. |
| Strict | Liens filtrés, sanctions dès la gravité 1, expulsion des arnaqueurs. |

**Ce que les filtres reconnaissent**

- mots interdits, y compris écrits pour contourner le filtre (`c0nn4rd`, lettres espacées ou répétées) ;
- arnaques et hameçonnage, dont les domaines imitant Discord et Steam ;
- liens, invitations Discord, majuscules, mentions de masse, spam, emojis et pièces jointes.

<figure class="dx-window" markdown="span">
[![Les dictionnaires français et anglais, les mots personnalisés et les mots autorisés.](../assets/screens/automod-dictionaries.webp){ loading=lazy width=1664 height=1275 }](../assets/screens/automod-dictionaries.webp)
<figcaption>Les dictionnaires français et anglais, les mots personnalisés et les mots autorisés.</figcaption>
</figure>

Chaque terme a une gravité de 1 à 3, et chaque gravité a ses actions : supprimer, avertir dans le salon, donner un avertissement, exclure ou expulser. Dans l'onglet **Mots interdits**, vous pouvez désactiver un terme précis, ajouter les vôtres et exempter des salons ou des rôles.

!!! tip "Essayez avant d'appliquer"
    L'onglet **Testeur** analyse une phrase avec vos réglages et montre ce qui se déclencherait, sans toucher au serveur.

Les dictionnaires tolèrent volontairement les jurons d'exclamation et le vocabulaire de jeu. Les détections sont conservées 90 jours.

## Sanctions et historique

<figure class="dx-window" markdown="span">
[![L'historique : membre, action, motif, modérateur et source.](../assets/screens/moderation.webp){ loading=lazy width=1664 height=1241 }](../assets/screens/moderation.webp)
<figcaption>L'historique : membre, action, motif, modérateur et source.</figcaption>
</figure>

- **Historique complet** : filtrez par membre ou par action, révoquez un avertissement, ajoutez une note interne.
- **Sanctions automatiques** : à un nombre d'avertissements donné, le bot exclut, expulse ou bannit. Les avertissements révoqués ne comptent pas.
- **Message privé** au membre sanctionné, avec un modèle à personnaliser.
- **Rôles exemptés**, qui ne reçoivent jamais de sanction automatique.

Commandes : `/warn`, `/timeout`, `/untimeout`, `/kick`, `/ban`, `/unban`, `/clear`, `/slowmode`, `/infractions`. Chacune exige la permission Discord correspondante.

## Journal du serveur

<figure class="dx-window" markdown="span">
[![Les derniers événements, filtrables par catégorie.](../assets/screens/logs.webp){ loading=lazy width=1664 height=1028 }](../assets/screens/logs.webp)
<figcaption>Les derniers événements, filtrables par catégorie.</figcaption>
</figure>

Le journal publie dans le salon de votre choix : arrivées et départs, messages modifiés ou supprimés, rôles et pseudos, activité vocale, salons, invitations, bannissements. Il reçoit aussi les événements des autres modules. Chaque catégorie s'active séparément et des salons peuvent être ignorés. L'historique est conservé 30 jours par défaut.

## Règlement et validation

<figure class="dx-window" markdown="span">
[![L'aperçu du règlement, tel qu'il apparaîtra dans Discord.](../assets/screens/rules.webp){ loading=lazy width=1664 height=840 }](../assets/screens/rules.webp)
<figcaption>L'aperçu du règlement, tel qu'il apparaîtra dans Discord.</figcaption>
</figure>

Rédigez le règlement, choisissez le rôle, publiez. Le membre clique sur le bouton, reçoit le rôle et accède au serveur. Une modification met à jour le message déjà publié. L'onglet **Validations** liste les personnes qui ont accepté.

## Bienvenue et départs

<figure class="dx-window" markdown="span">
[![Les messages d'arrivée et de départ, avec leurs variables.](../assets/screens/welcome.webp){ loading=lazy width=1664 height=1275 }](../assets/screens/welcome.webp)
<figcaption>Les messages d'arrivée et de départ, avec leurs variables.</figcaption>
</figure>

Le message d'arrivée peut être un texte simple ou un encadré avec l'avatar du membre. Vous pouvez ajouter un message privé, un message de départ et des rôles donnés à l'arrivée. Un bouton envoie un message de test.

Variables disponibles : `{user}` (mention), `{username}` (nom), `{server}` (serveur) et `{count}` (nombre de membres).
