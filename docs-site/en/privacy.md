# Privacy

**The person who runs an installation is responsible for processing the data.** Everything is stored in that installation's SQLite database. Nothing is sent to the project authors.

## Data processed

| Module | Personal data | Retention |
|---|---|---|
| Levels | Discord ID, username, message count, XP, voice minutes | while the module is in use |
| Economy | ID, username, balance, transactions, purchases, games | while the module is in use |
| Statistics | ID, daily message and voice counters | adjustable, from 7 to 3650 days |
| League of Legends | ID, linked Riot accounts, ranks, followed games, badges; for each game, its 10 players | while the module is in use; `/lol delier` removes an account |
| Moderation | ID, username, sanction, moderator, reason | kept, for moderation purposes |
| AutoMod | ID, username, message excerpt | 90 days |
| Log | ID, content of edited or deleted messages, voice, roles | 30 days by default |
| Tickets | ID, username, conversation transcript | kept, as a support record |
| Birthdays | ID, username, day and month, optional year | until `/anniversaire supprimer` |
| Polls, giveaways, sessions, rules | ID, votes, entries, sign-ups, acceptance of the rules | while the module is in use, or until `/donnees effacer` |
| Dashboard | action log, access by role or member | 365 days by default |

## Members' rights

- `/donnees exporter` sends a JSON file with the member's data across all modules. Technical identifiers of Riot accounts are not included.
- `/donnees effacer` erases it after confirmation. Sanctions, tickets, internal bet stakes and other players' games are kept.
- With `PURGE_ON_LEAVE=1`, data is erased automatically when a member leaves the server.

## If you run the bot

Inform your members, give them a contact and handle requests the commands do not cover. Also follow the terms of Discord and Riot Games. This page is a template to adapt, not legal advice.

## This site

This site uses no cookies, no analytics and no resources loaded from another domain. Your browser stores the light or dark theme choice locally. The site is hosted by GitHub Pages, which may record visitors' IP addresses for security.

## Non-affiliation { #non-affiliation }

DiscordiaBot is an independent project. It is not affiliated with, endorsed or sponsored by Discord Inc. or Riot Games, Inc.

League of Legends and Riot Games are trademarks or registered trademarks of Riot Games, Inc. DiscordiaBot was created under Riot Games' "Legal Jibber Jabber" policy using assets owned by Riot Games. Riot Games does not endorse or sponsor this project.
