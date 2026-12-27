---
title: "Contenu et annonces"
---

Rédigez, programmez et publiez depuis le navigateur, sans écrire de JSON.

## Constructeur d'embeds

<figure class="dx-window">
  <a href="../assets/screens/embeds.webp"><img src="../assets/screens/embeds.webp" alt="L'éditeur et son aperçu, mis à jour pendant la saisie." width="1664" height="1275" loading="lazy" /></a>
<figcaption>L'éditeur et son aperçu, mis à jour pendant la saisie.</figcaption>
</figure>

Composez un message avec texte, encadrés, champs, images et boutons-liens. L'aperçu reprend le thème sombre de Discord. Un modèle peut être publié plusieurs fois, et chaque message publié reste modifiable depuis le tableau de bord.

- Import et export JSON, compatibles avec Discohook et les webhooks.
- Reprise d'un message déjà envoyé par le bot, à partir de son lien.
- Compteurs de caractères, pour rester dans les limites de Discord.

### Publier et modifier

1. Dans **Modèles**, créez un modèle et remplissez l'onglet **Contenu**.
2. Dans **Publication**, choisissez le salon, puis **Enregistrer et publier**.
3. Pour corriger un message en ligne, ouvrez **Publications** et choisissez **Enregistrer et modifier ce message**.

Les mentions sont neutralisées par défaut : activez-les seulement si le message doit notifier. Dupliquer un modèle évite de repartir de zéro.

:::note[Messages d'un autre bot]
Discord ne laisse modifier que les messages envoyés par DiscordiaBot lui-même.
:::

## Commandes personnalisées

<figure class="dx-window">
  <a href="../assets/screens/customcmds.webp"><img src="../assets/screens/customcmds.webp" alt="Vos commandes, leur type et leur nombre d'usages." width="1664" height="861" loading="lazy" /></a>
<figcaption>Vos commandes, leur type et leur nombre d'usages.</figcaption>
</figure>

Créez des commandes slash ou à préfixe (`!regles`) qui répondent par un texte ou un encadré. Elles acceptent des variables et peuvent donner ou retirer un rôle. Chaque commande peut avoir un délai de réutilisation et une permission requise.

### Créer une commande

1. Choisissez un nom de 32 caractères au plus, et jusqu'à 10 autres noms.
2. Choisissez son type : **slash**, **préfixe** ou les deux. Le préfixe est `!` au départ, de 1 à 5 caractères.
3. Écrivez la réponse : 2 000 caractères de texte, ou un encadré de 4 096.
4. Dans **Options et rôles**, réglez qui peut l'utiliser, où, et à quelle fréquence.

| Option | Ce qu'elle fait |
|---|---|
| Rôles et salons autorisés | Limitent l'usage. Un message peut expliquer le refus |
| Délai de réutilisation | Par membre |
| Répondre au message | Cite le message d'origine |
| Supprimer le déclencheur | Efface le message `!commande`. Demande **Gérer les messages** |
| Réponse visible du membre seul | Commandes slash seulement |
| Réponse en message privé | Envoie la réponse en privé |
| Rôles | Ajoute, retire ou bascule un rôle |

### Variables

| Variable | Remplacée par |
|---|---|
| `{user}`, `{username}`, `{user_id}` | Mention, nom, identifiant du membre |
| `{server}`, `{channel}`, `{count}` | Serveur, salon, nombre de membres |
| `{args}`, `{arg1}` à `{arg9}` | Texte tapé après la commande, en entier ou mot par mot |
| `{random:a|b|c}` | Un choix au hasard |
| `{uses}` | Nombre d'utilisations |

Exemple, une commande `!bonjour` : `Salut {user} ! {random:Bien dormi ?|Prêt à jouer ?|Un café ?}`

Discord accepte 100 commandes slash par serveur pour un bot, commandes des modules comprises. Au-delà, utilisez le préfixe.

## Messages programmés

<figure class="dx-window">
  <a href="../assets/screens/scheduler.webp"><img src="../assets/screens/scheduler.webp" alt="Les prochains envois, à date fixe ou récurrents." width="1664" height="840" loading="lazy" /></a>
<figcaption>Les prochains envois, à date fixe ou récurrents.</figcaption>
</figure>

Envoyez une annonce à une date précise, chaque semaine ou chaque mois. Si le bot était arrêté à l'heure prévue, il rattrape l'envoi à son retour, tant que le retard reste sous la limite que vous avez fixée. L'historique garde la trace de chaque envoi.

### Fréquences

| Fréquence | Bon à savoir |
|---|---|
| Une fois | Date et heure précises |
| Chaque jour | Même heure chaque jour |
| Chaque semaine | Un ou plusieurs jours |
| Chaque mois | Le 29, 30 ou 31 devient le dernier jour des mois plus courts |
| À intervalle | De 5 minutes à 366 jours |

Les heures suivent le fuseau `TZ_NAME` et le changement d'heure. Le message peut mentionner un rôle, @here ou @everyone, et associer texte et encadré. Le rattrapage après un arrêt vaut 60 minutes au départ. Depuis la liste, vous pouvez envoyer un message tout de suite ou le suspendre. Ouvrez-le pour le dupliquer ou le supprimer.

## Alertes YouTube, Twitch et RSS

<figure class="dx-window">
  <a href="../assets/screens/alerts.webp"><img src="../assets/screens/alerts.webp" alt="Les abonnements surveillés et leur dernier contrôle." width="1664" height="840" loading="lazy" /></a>
<figcaption>Les abonnements surveillés et leur dernier contrôle.</figcaption>
</figure>

Le bot annonce les nouvelles vidéos, les lives et les articles dans le salon de votre choix. L'intervalle de contrôle est réglable, à partir de 2 minutes. YouTube et RSS fonctionnent sans clé. Twitch demande un Client ID et un Client Secret gratuits, à créer sur son portail développeur.

### Ajouter un abonnement

1. Cliquez sur **Ajouter YouTube**, **Ajouter Twitch** ou **Ajouter RSS / Atom**.
2. Indiquez la chaîne ou l'adresse du flux, le salon et la mention éventuelle.
3. Adaptez le message, 1 500 caractères au plus : `{name}`, `{title}`, `{url}`, `{game}` et `{mention}`.

| Réglage | Ce qu'il fait | Défaut |
|---|---|---|
| Intervalle de contrôle | De 2 minutes à 24 heures | 5 minutes |
| Ignorer les Shorts | YouTube seulement | Au choix |
| Modifier le message à la fin du live | Twitch seulement | Au choix |

Une vidéo de plus de 24 heures n'est pas annoncée, et un contrôle publie 5 messages au plus : ajouter une chaîne ne remplit donc pas le salon.

### Activer Twitch

1. Ouvrez la [console développeur Twitch](https://dev.twitch.tv/console/apps) et créez une application.
2. Indiquez `http://localhost` comme adresse de redirection, et la catégorie **Chat Bot** ou **Other**.
3. Copiez le Client ID et le Client Secret dans les **Réglages** du module.
