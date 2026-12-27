---
title: "Privacy"
---

**The person who runs an installation is responsible for processing the data.** Everything is stored in that installation's SQLite database. Nothing is sent to the project authors.

## Data processed

| Module | Personal data | Retention |
|---|---|---|
| Levels | Discord ID, username, message count, XP, voice minutes | while the module is in use |
| Economy | ID, username, balance, transactions, purchases, games | while the module is in use |
| Statistics | ID, daily message and voice counters | adjustable, from 7 to 3650 days |
| League of Legends | ID, linked Riot accounts, ranks, followed games, badges; for each game, its 10 players | while the module is in use; *Unlink* in `/lol profil` |
| Moderation | ID, username, sanction, moderator, reason | kept, for moderation purposes |
| AutoMod | ID, username, message excerpt | 90 days |
| Log | ID, content of edited or deleted messages, voice, roles | 30 days by default |
| Tickets | ID, username, conversation transcript | kept, as a support record |
| Birthdays | ID, username, day and month, optional year | until deleted from `/profile` |
| Polls, giveaways, sessions, rules | ID, votes, entries, sign-ups, acceptance of the rules | while the module is in use, or until erased from `/profile` |
| Dashboard | action log, access by role or member | 365 days by default |
| Dashboard sign-ins | IP address, date, result; ID and username with Discord | 30 days |

## Members' rights

- From `/profile` → **My data** → **Export (JSON)**, the bot sends a JSON file with the member's data across all modules. Technical identifiers of Riot accounts are not included.
- From `/profile` → **My data** → **Erase my data**, the bot erases them after confirmation. Sanctions, tickets, dashboard sign-ins (30 days at most), internal bet stakes and other players' games are kept.
- With `PURGE_ON_LEAVE=1`, data is erased automatically when a member leaves the server.

## If you run the bot

The web server's technical log and your backups may also contain IP addresses: how long they are kept depends on your machine.

Inform your members, give them a contact and handle requests the commands do not cover. Also follow the terms of Discord and Riot Games. This page is a template to adapt, not legal advice.

## This site

This site sets no cookies. It measures its audience with Matomo, an open source tool installed on the project's own server (`matomo.eagleblack.fr`). Your browser sends it the address and title of the pages you open, the site you came from, the external links and downloads you click, the time of the visit and technical details such as your screen size. As with any connection, that server also receives your IP address and your browser's name. An ad blocker can stop this measurement without affecting the site. The bot and its dashboard do not include this tool.

Your browser stores the light or dark theme choice locally. The site is hosted by GitHub Pages, which may record visitors' IP addresses for security.

<a id="non-affiliation"></a>

## Non-affiliation
DiscordiaBot is an independent project. It is not affiliated with, endorsed or sponsored by Discord Inc. or Riot Games, Inc.

League of Legends and Riot Games are trademarks or registered trademarks of Riot Games, Inc. DiscordiaBot was created under Riot Games' "Legal Jibber Jabber" policy using assets owned by Riot Games. Riot Games does not endorse or sponsor this project.
