# Voice, sessions and support

## Game sessions

<figure class="dx-window" markdown="span">
[![The weekly calendar and the remaining seats.](../assets/screens/sessions.webp){ loading=lazy width=1664 height=1275 }](../assets/screens/sessions.webp)
<figcaption>The weekly calendar and the remaining seats.</figcaption>
</figure>

`/session créer` accepts dates written naturally in French, such as « ce soir 21h », « samedi 21h », « dans 2h » or « tous les vendredis 21h » for a weekly session.

1. The announcement is posted with its sign-up buttons.
2. Once seats run out, members join the waitlist and are promoted automatically.
3. Participants get a reminder one hour and then 15 minutes before.
4. On time, a voice channel opens, then disappears when it is empty.

The session can also create a Discord event and open a thread.

## Temporary voice channels

One "create" channel is enough. The member who joins it gets their own voice channel, managed with a button panel or the `/voice` commands: rename, limit, lock, kick, transfer. The channel is deleted when it is empty.

The bot only deletes channels it created. You set the delay before deletion and the maximum number of channels.

## Support tickets

<figure class="dx-window" markdown="span">
[![Open tickets, waiting time and who handles them.](../assets/screens/tickets.webp){ loading=lazy width=1664 height=875 }](../assets/screens/tickets.webp)
<figcaption>Open tickets, waiting time and who handles them.</figcaption>
</figure>

Publish a panel with one or more categories. A click opens a private channel between the member and the right team. A team member claims the ticket, then closes it with `/ticket fermer`.

- **HTML transcript** kept on closing, and sent to the author if you want.
- **Tracking** of the time to claim and the average duration.
- **Limits** per member and per category, to avoid duplicates.

## Music and radio

<figure class="dx-window" markdown="span">
[![The player, with the choice of channel and station.](../assets/screens/music.webp){ loading=lazy width=1664 height=1176 }](../assets/screens/music.webp)
<figcaption>The player, with the choice of channel and station.</figcaption>
</figure>

- **Radio**: 25 preset stations sorted by category, plus your own.
- **Stream links**: Icecast, MP3, AAC and m3u or pls playlists.
- **Library**: upload your mp3, ogg, opus, flac, m4a or wav files. Title, artist and cover are read automatically.
- **Queue**: pause, next, loop and shuffle.
- **24/7 mode** and DJ role, both optional.

To edit, test or move a radio, expand **Edit the station** in the **Stations** tab.

Local or private addresses are refused, so the bot cannot be used to probe your network.
