---
title: "Voice, sessions and support"
---

## Game sessions

<figure class="dx-window">
  <a href="../assets/screens/sessions.webp"><img src="../assets/screens/sessions.webp" alt="The weekly calendar and the remaining seats." width="1664" height="1275" loading="lazy" /></a>
<figcaption>The weekly calendar and the remaining seats.</figcaption>
</figure>

`/session create` accepts dates written naturally in French, such as « ce soir 21h », « samedi 21h », « dans 2h » or « tous les vendredis 21h » for a weekly session.

1. The announcement is posted with its sign-up buttons.
2. Once seats run out, members join the waitlist and are promoted automatically.
3. Registered members get a reminder 15 minutes before. A second one, an hour before, can be turned on.
4. On time, a voice channel opens, then disappears when it is empty.

The session can also create a Discord event and open a thread.

### Create a session

Use `/session create`, or the **Create a session** button in the dashboard. In a command, the date is written in French, or as an exact date: "ce soir 21h" (tonight at 9 pm), "demain 20:30" (tomorrow), "05/12 21h" (5 December), "samedi 21h" (Saturday), "dans 2h" (in 2 hours), "tous les vendredis 21h" (every Friday).

| Setting | What it does | Default |
|---|---|---|
| Slots | From 2 to 50 | 5 |
| Duration | In minutes | 120 |
| Reminders | 15 minutes before, 1 hour before | The first one only |
| Where to remind | Direct message and channel | Both |
| Voice channel | Created on time, deleted once empty | On |
| Discussion thread | Opened under the announcement | On |
| Discord event | Shown at the top of the server. Needs **Manage Events** | Off |
| Required role | Reserves session creation for a role | None |

The **Games** tab holds twelve common games; add your own with their colour and thumbnail. **History** keeps the last 30 sessions. People on the waiting list get no reminder until they get a slot. `/session cancel` can also stop a whole series.

## Temporary voice channels

One "create" channel is enough. The member who joins it gets their own voice channel, managed with a button panel or the `/voice` commands: rename, limit, lock, kick, transfer. The channel is deleted when it is empty.

The bot only deletes channels it created. You set the delay before deletion and the maximum number of channels.

### Getting started

1. Give the bot **Manage Channels**, **Manage Roles** and **Move Members**.
2. In **Hubs**, create a hub or link an existing voice channel.
3. Choose the category of the created channels and their name, for example `🎮│{username}'s squad`. Variables: `{username}`, `{count}`, `{game}`.
4. Join the hub: your channel should open and move you into it.

| Setting | What it does | Default |
|---|---|---|
| Default slots | From 1 to 99, 0 for unlimited | Set per hub |
| Bitrate | In kbit/s, 0 for Discord's own. Capped by the boost level | 0 |
| Delay before deletion | After the last member leaves | Immediate |
| Delay between two creations | Per member | 30 s |
| Channels per member | At the same time | 1 |
| Channels in total | 0 for unlimited | 15 |
| Automatic transfer | Another member becomes the owner when the first one leaves | On |
| Button panel | Posted in the created channel | On |

If the owner has left, a member who is there takes over the channel with `/voice claim`.

## Support tickets

<figure class="dx-window">
  <a href="../assets/screens/tickets.webp"><img src="../assets/screens/tickets.webp" alt="Open tickets, waiting time and who handles them." width="1664" height="1274" loading="lazy" /></a>
<figcaption>Open tickets, waiting time and who handles them.</figcaption>
</figure>

Publish a panel with one or more categories. A click opens a private channel between the member and the right team. A team member claims the ticket, then closes it with `/ticket close`.

- **Dashboard**: tickets waiting for the team come first, oldest at the top, with a link to the channel and one-click closing.
- **HTML transcript** kept on closing, and sent to the author if you want.
- **Tracking** of the time to claim and the average duration.
- **Limits** per member and per category, to avoid duplicates.

### Getting started

1. Create a team role and a Discord category for tickets.
2. Check that the bot has these there: **Manage Channels**, **Manage Permissions**, **View Channels**, **Send Messages**, **Read Message History**, **Attach Files** and **Embed Links**.
3. In **Panels**, create a panel, with **buttons** or a **dropdown menu**.
4. In **Categories**, add a reason: support, report, partnership…
5. Publish, then open a ticket with an ordinary account.

### A ticket category

| Field | What it does |
|---|---|
| Staff roles | See and handle these tickets |
| Channel name | `ticket-{number}-{username}` at start. Also: `{user_id}`, `{category}` |
| Welcome message | Empty: default text. Variables: `{user}`, `{username}`, `{category}`, `{number}` |
| Opening questions | Up to 5, short or long, required or not |

A panel accepts 25 categories. Questions save time: for a report, ask for example for the name concerned and the message link.

### Settings

| Setting | What it does | Default |
|---|---|---|
| Tickets per member | Per category | 1 |
| Delay between two tickets | Per member | 60 s |
| Mention the team | On opening | On |
| On closing | Delete the channel, or archive it by removing the author's access | Delete, after 5 s |
| Transcript channel | HTML copy for the team | None |
| Transcript by direct message | Sent to the ticket's author | On |

The team adds someone with `/ticket add`, removes them with `/ticket remove` and renames the channel with `/ticket rename`. **See all tickets** finds the older ones.

## Music and radio

<figure class="dx-window">
  <a href="../assets/screens/music.webp"><img src="../assets/screens/music.webp" alt="The player, with the choice of channel and station." width="1664" height="1176" loading="lazy" /></a>
<figcaption>The player, with the choice of channel and station.</figcaption>
</figure>

- **Radio**: 25 preset stations sorted by category, plus your own.
- **Stream links**: Icecast, MP3, AAC and m3u or pls playlists.
- **Library**: upload your mp3, ogg, opus, flac, m4a or wav files. Title, artist and cover are read automatically.
- **Queue**: pause, next, loop and shuffle.
- **24/7 mode** and DJ role, both optional.

To edit, test or move a radio, expand **Edit the station** in the **Stations** tab.

Local or private addresses are refused, so the bot cannot be used to probe your network.

### Listen

1. Join a voice channel.
2. Type `/radio play` and choose a station, or `/music play` for a file from the library.
3. The bot's message shows the controls: pause, volume, stop.

`/radio url` plays a stream link. Sites such as YouTube or Spotify are not audio streams and are not supported.

### Settings

| Setting | What it does | Default |
|---|---|---|
| DJ role | Gives access to the playback controls | None |
| Free links | Who can use `/radio url`: everyone, DJs and moderators, moderators only | DJs and moderators |
| Starting volume | From 0 to 150 | 20 |
| Leave an empty channel | Delay in minutes, 0 to leave at once | 2 min |
| 24/7 mode | Stays in a channel with a station | Off |
| Current track | Read from the stream when the radio sends it, every 10 to 600 s | 30 s |
| File size | From 1 to 2,048 MB | 50 MB |

Behind nginx, `client_max_body_size` must be at least that size: see [HTTPS and public site](../reverse-proxy.md). Upload only tracks you have the right to broadcast.
