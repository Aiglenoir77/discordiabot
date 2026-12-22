# Vocal, sessions et support

## Sessions de jeu

<figure class="dx-window" markdown="span">
[![Le calendrier de la semaine et les places restantes.](../assets/screens/sessions.webp){ loading=lazy width=1664 height=1275 }](../assets/screens/sessions.webp)
<figcaption>Le calendrier de la semaine et les places restantes.</figcaption>
</figure>

`/session créer` accepte une date écrite naturellement : « ce soir 21h », « samedi 21h », « dans 2h » ou « tous les vendredis 21h » pour une session hebdomadaire.

1. L'annonce est publiée avec ses boutons d'inscription.
2. Au-delà des places prévues, les membres rejoignent la liste d'attente et sont promus automatiquement.
3. Les inscrits reçoivent un rappel, une heure puis 15 minutes avant.
4. À l'heure dite, un salon vocal s'ouvre, puis disparaît quand il est vide.

La session peut aussi créer un événement Discord et ouvrir un fil de discussion.

## Vocaux temporaires

Un salon « Créer une Squad » suffit. Le membre qui le rejoint reçoit son propre salon vocal, qu'il gère avec un panneau de boutons ou les commandes `/voice` : renommer, limiter, verrouiller, expulser, transférer. Le salon est supprimé quand il est vide.

Le bot ne supprime que les salons qu'il a créés. Vous fixez le délai avant suppression et le nombre maximal de salons.

## Tickets de support

<figure class="dx-window" markdown="span">
[![Les tickets ouverts, l'attente et la prise en charge.](../assets/screens/tickets.webp){ loading=lazy width=1664 height=875 }](../assets/screens/tickets.webp)
<figcaption>Les tickets ouverts, l'attente et la prise en charge.</figcaption>
</figure>

Publiez un panneau avec une ou plusieurs catégories. Un clic ouvre un salon privé entre le membre et l'équipe concernée. Un membre de l'équipe prend le ticket en charge, puis le ferme avec `/ticket fermer`.

- **Transcription HTML** conservée à la fermeture, et envoyée à l'auteur si vous le souhaitez.
- **Suivi** du délai de prise en charge et de la durée moyenne.
- **Limites** par membre et par catégorie, pour éviter les doublons.

## Musique et radios

<figure class="dx-window" markdown="span">
[![Le lecteur, avec le choix du salon et de la station.](../assets/screens/music.webp){ loading=lazy width=1664 height=1200 }](../assets/screens/music.webp)
<figcaption>Le lecteur, avec le choix du salon et de la station.</figcaption>
</figure>

- **Radios** : 25 stations préréglées, classées par catégorie, et les vôtres.
- **Liens de flux** : Icecast, MP3, AAC et listes m3u ou pls.
- **Bibliothèque** : envoyez vos fichiers mp3, ogg, opus, flac, m4a ou wav. Titre, artiste et pochette sont lus automatiquement.
- **File d'attente** : pause, suivant, boucle et mélange.
- **Mode 24/7** et rôle DJ facultatifs.

Pour changer, tester ou déplacer une radio, dépliez **Modifier la station** dans l'onglet **Stations**.

Les adresses locales ou privées sont refusées, pour que le bot ne serve pas à sonder votre réseau.
