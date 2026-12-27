---
title: "Vocal, sessions et support"
---

## Sessions de jeu

<figure class="dx-window">
  <a href="../assets/screens/sessions.webp"><img src="../assets/screens/sessions.webp" alt="Les prochaines sessions et leurs places restantes, puis la semaine." width="1664" height="1275" loading="lazy" /></a>
<figcaption>Les prochaines sessions et leurs places restantes, puis la semaine.</figcaption>
</figure>

`/session créer` accepte une date écrite naturellement : « ce soir 21h », « samedi 21h », « dans 2h » ou « tous les vendredis 21h » pour une session hebdomadaire.

1. L'annonce est publiée avec ses boutons d'inscription.
2. Au-delà des places prévues, les membres rejoignent la liste d'attente et sont promus automatiquement.
3. Les inscrits reçoivent un rappel 15 minutes avant. Un second, une heure avant, peut être activé.
4. À l'heure dite, un salon vocal s'ouvre, puis disparaît quand il est vide.

La session peut aussi créer un événement Discord et ouvrir un fil de discussion.

### Créer une session

`/session créer jeu:Valorant quand:demain 20:30 places:5`, ou le bouton **Créer une session** du tableau de bord. Formes acceptées : « ce soir 21h », « demain 20:30 », « 05/12 21h », « samedi 21h », « dans 2h », « tous les vendredis 21h ».

| Réglage | Ce qu'il fait | Défaut |
|---|---|---|
| Places | De 2 à 50 | 5 |
| Durée | En minutes | 120 |
| Rappels | 15 minutes avant, 1 heure avant | Le premier seulement |
| Où rappeler | Message privé et salon | Les deux |
| Salon vocal | Créé à l'heure dite, supprimé une fois vide | Actif |
| Fil de discussion | Ouvert sous l'annonce | Actif |
| Événement Discord | Visible en haut du serveur. Demande **Gérer les événements** | Coupé |
| Rôle requis | Réserve la création de sessions à un rôle | Aucun |

L'onglet **Jeux** contient douze jeux courants ; ajoutez les vôtres avec leur couleur et leur vignette. **Historique** garde les 30 dernières sessions. La liste d'attente ne reçoit pas de rappel, tant que la personne n'a pas obtenu de place. `/session annuler` accepte aussi d'arrêter toute une série.

## Vocaux temporaires

Un salon « Créer une Squad » suffit. Le membre qui le rejoint reçoit son propre salon vocal, qu'il gère avec un panneau de boutons ou les commandes `/voice` : renommer, limiter, verrouiller, expulser, transférer. Le salon est supprimé quand il est vide.

Le bot ne supprime que les salons qu'il a créés. Vous fixez le délai avant suppression et le nombre maximal de salons.

### Mise en route

1. Donnez au bot **Gérer les salons**, **Gérer les rôles** et **Déplacer des membres**.
2. Dans **Hubs**, créez un hub ou associez un salon vocal existant.
3. Choisissez la catégorie des salons créés et leur nom, par exemple `🎮│Squad de {username}`. Variables : `{username}`, `{count}`, `{game}`.
4. Rejoignez le hub : votre salon doit s'ouvrir et vous y déplacer.

| Réglage | Ce qu'il fait | Défaut |
|---|---|---|
| Places par défaut | De 1 à 99, 0 pour illimité | Réglé par hub |
| Débit | En kbit/s, 0 pour celui de Discord. Plafonné par le niveau de boost | 0 |
| Délai avant suppression | Après le départ du dernier membre | Immédiat |
| Délai entre deux créations | Par membre | 30 s |
| Salons par membre | Nombre simultané | 1 |
| Salons au total | 0 pour illimité | 15 |
| Transfert automatique | Un autre membre devient propriétaire quand le premier part | Actif |
| Panneau de boutons | Publié dans le salon créé | Actif |

Si le propriétaire est parti, un membre présent reprend le salon avec `/voice claim`.

## Tickets de support

<figure class="dx-window">
  <a href="../assets/screens/tickets.webp"><img src="../assets/screens/tickets.webp" alt="Les tickets à prendre en charge d'abord, puis ceux déjà suivis." width="1664" height="1274" loading="lazy" /></a>
<figcaption>Les tickets à prendre en charge d'abord, puis ceux déjà suivis.</figcaption>
</figure>

Publiez un panneau avec une ou plusieurs catégories. Un clic ouvre un salon privé entre le membre et l'équipe concernée. Un membre de l'équipe prend le ticket en charge, puis le ferme avec `/ticket fermer`.

- **Tableau de bord** : les tickets à prendre en charge d'abord, le plus ancien en tête, avec un lien vers le salon et la fermeture en un clic.
- **Transcription HTML** conservée à la fermeture, et envoyée à l'auteur si vous le souhaitez.
- **Suivi** du délai de prise en charge et de la durée moyenne.
- **Limites** par membre et par catégorie, pour éviter les doublons.

### Mise en route

1. Créez un rôle d'équipe et une catégorie Discord pour les tickets.
2. Vérifiez que le bot y a : **Gérer les salons**, **Gérer les permissions**, **Voir les salons**, **Envoyer des messages**, **Voir les anciens messages**, **Joindre des fichiers** et **Intégrer des liens**.
3. Dans **Panneaux**, créez un panneau, avec des **boutons** ou un **menu déroulant**.
4. Dans **Catégories**, ajoutez un motif : support, signalement, partenariat…
5. Publiez, puis ouvrez un ticket avec un compte ordinaire.

### Une catégorie de ticket

| Champ | Ce qu'il fait |
|---|---|
| Rôles de l'équipe | Voient et traitent ces tickets |
| Nom du salon | `ticket-{number}-{username}` au départ. Aussi : `{user_id}`, `{category}` |
| Message d'accueil | Vide : texte par défaut. Variables : `{user}`, `{username}`, `{category}`, `{number}` |
| Questions à l'ouverture | Jusqu'à 5, courtes ou longues, obligatoires ou non |

Un panneau accepte 25 catégories. Les questions font gagner du temps : pour un signalement, demandez par exemple le pseudo concerné et le lien du message.

### Réglages

| Réglage | Ce qu'il fait | Défaut |
|---|---|---|
| Tickets par membre | Par catégorie | 1 |
| Délai entre deux tickets | Par membre | 60 s |
| Mentionner l'équipe | À l'ouverture | Actif |
| À la fermeture | Supprimer le salon, ou l'archiver en retirant l'accès à l'auteur | Supprimer, après 5 s |
| Salon des transcriptions | Copie HTML pour l'équipe | Aucun |
| Transcription en privé | Envoyée à l'auteur du ticket | Actif |

L'équipe ajoute quelqu'un avec `/ticket ajouter`, le retire avec `/ticket retirer` et renomme le salon avec `/ticket renommer`. **Voir tous les tickets** retrouve les anciens.

## Musique et radios

<figure class="dx-window">
  <a href="../assets/screens/music.webp"><img src="../assets/screens/music.webp" alt="Le lecteur, avec le choix du salon et de la station." width="1664" height="1200" loading="lazy" /></a>
<figcaption>Le lecteur, avec le choix du salon et de la station.</figcaption>
</figure>

- **Radios** : 25 stations préréglées, classées par catégorie, et les vôtres.
- **Liens de flux** : Icecast, MP3, AAC et listes m3u ou pls.
- **Bibliothèque** : envoyez vos fichiers mp3, ogg, opus, flac, m4a ou wav. Titre, artiste et pochette sont lus automatiquement.
- **File d'attente** : pause, suivant, boucle et mélange.
- **Mode 24/7** et rôle DJ facultatifs.

Pour changer, tester ou déplacer une radio, dépliez **Modifier la station** dans l'onglet **Stations**.

Les adresses locales ou privées sont refusées, pour que le bot ne serve pas à sonder votre réseau.

### Écouter

1. Rejoignez un salon vocal.
2. Tapez `/radio jouer` et choisissez une station, ou `/musique jouer` pour un fichier de la bibliothèque.
3. Le message du bot affiche les commandes : pause, volume, arrêt.

`/radio url` lit un lien de flux. Les sites comme YouTube ou Spotify ne sont pas des flux audio et ne sont pas pris en charge.

### Réglages

| Réglage | Ce qu'il fait | Défaut |
|---|---|---|
| Rôle DJ | Donne accès aux commandes de lecture | Aucun |
| Liens libres | Qui peut utiliser `/radio url` : tout le monde, DJ et modérateurs, modérateurs seuls | DJ et modérateurs |
| Volume de départ | De 0 à 150 | 20 |
| Quitter un salon vide | Délai en minutes, 0 pour partir aussitôt | 2 min |
| Mode 24/7 | Reste dans un salon avec une station | Coupé |
| Titre en cours | Lu dans le flux quand la radio l'envoie, toutes les 10 à 600 s | 30 s |
| Taille d'un fichier | De 1 à 2 048 Mo | 50 Mo |

Derrière nginx, `client_max_body_size` doit être au moins égal à cette taille : voir [HTTPS et site public](../reverse-proxy.md). N'envoyez que des morceaux que vous avez le droit de diffuser.
