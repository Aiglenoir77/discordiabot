---
title: "Commands"
---

DiscordiaBot exposes **3 player-focused slash commands** in Discord (`/lol`, `/eco`, `/profile`). Secondary actions live behind **interactive Discord buttons**, while server administration, moderation, and configuration live in the **web dashboard** (alongside in-channel button panels for tickets and temporary voice channels).

## League of Legends (`/lol`)

| Command | Effect | Options |
|---|---|---|
| `/lol profil` | Player card with interactive buttons (*My Riot accounts*, *Analysis*, *Badges*, *Feats*, *Challenges & News*, link to the web page) | `member?` `riot_id?` `account?` |
| `/lol partie` | Detailed breakdown of a member's latest match | `member?` |
| `/lol live` | A member's current live game | `member?` |
| `/lol equipes` | Build two balanced teams (voice channel or list of mentions) | `channel?` `members?` |
| `/lol duo` | Look for a duo partner among linked members | `role` `slot?` `queue?` |
| `/lol classement` | Server ladder (Solo/Duo rank then LP) |  |
| `/lol semaine` | Community week summary (highlights, MVP, progress, evening) |  |

Using the **My Riot accounts** button on `/lol profil`, players can link up to 5 accounts, pick a main account, unlink an account, set preferred roles, toggle public-site privacy, and configure recap or duo notifications.

## Economy & Mini-games (`/eco`)

| Command | Effect | Options |
|---|---|---|
| `/eco` | Opens your wallet (or another member's) with buttons for *Daily*, *Work*, *Shop*, *Inventory*, *Leaderboard*, *Pay*, and *Mini-games* (*Daily Quiz*, *Coinflip*, *Dice*, *Slots*, *Blackjack*, *Duel*) | `member?` |

## Server Profile (`/profile`)

| Command | Effect | Options |
|---|---|---|
| `/profile` | Shows your level / XP rank card and birthday, with buttons for *Leaderboard*, *Birthdays* (upcoming list, set or delete yours), and *My data* (JSON export or GDPR erase) | `member?` |

## Features without `/` commands

- **Moderation, Giveaways, Statistics, Music & Radio, Game Sessions, Polls:** managed from the web dashboard (`/members`, `/modules/…`) and through buttons on published Discord messages.
- **Temporary Voice Channels & Tickets:** each temporary voice channel and ticket comes with its own **in-channel button panel**.
- **Custom Commands:** administrators can still add custom slash or prefix commands from the *Custom commands* dashboard module.
