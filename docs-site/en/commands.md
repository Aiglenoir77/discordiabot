# Commands

DiscordiaBot has 96 slash commands. A command only works when its module is on. Options followed by `?` are optional. 

The names below are those of a Discord in English. With any other Discord language, members see the French names, for example `/anniversaire définir` for `/birthday set`: the French page of this list gives them all.

The **Discord permission** column gives the permission asked for at start. You can change it, or limit a command to a role or a channel, under **Server Settings > Integrations**.

## Moderation

| Command | Effect | Options | Discord permission |
|---|---|---|---|
| `/warn` | Warn a member | `member` `reason` | Time out members |
| `/timeout` | Temporarily time out a member (28 days max) | `member` `duration` `reason?` | Time out members |
| `/untimeout` | Lift a member's timeout | `member` `reason?` | Time out members |
| `/kick` | Kick a member from the server | `member` `reason?` | Kick members |
| `/ban` | Ban a user from the server | `member` `reason?` `delete_messages?` | Ban members |
| `/unban` | Revoke a user's ban | `user_id` `reason?` | Ban members |
| `/clear` | Delete recent messages (less than 14 days old) | `count` `member?` | Manage messages |
| `/infractions` | Show a member's moderation history | `member` | Time out members |
| `/slowmode` | Set the channel slow mode (0 to disable it) | `seconds` | Manage channels |

## Levels and XP

| Command | Effect | Options | Discord permission |
|---|---|---|---|
| `/rank` | Show a member's rank card. | `member?` |  |
| `/leaderboard` | Show the top 10 most active members. |  |  |
| `/xp` | Add, remove or set a member's XP. | `action` `member` `amount` | Manage server |

## Economy and mini-games

| Command | Effect | Options | Discord permission |
|---|---|---|---|
| `/balance` | Show your balance (or a member's). | `member?` |  |
| `/pay` | Send coins to a member. | `member` `amount` |  |
| `/coins-leaderboard` | The 10 richest members. |  |  |
| `/daily` | Claim your daily reward (streak bonus). |  |  |
| `/work` | Work to earn coins. |  |  |
| `/shop` | Open the server's shop. |  |  |
| `/inventory` | Your active purchases. |  |  |
| `/coinflip` | Bet on heads or tails. | `bet` `choice` |  |
| `/dice` | Roll two dice against the bot: the highest total wins. | `bet` |  |
| `/slots` | Try your luck at the slot machine. | `bet` |  |
| `/blackjack` | A hand of blackjack against the dealer. | `bet` |  |
| `/duel` | Challenge a member: the winner takes both bets. | `member` `bet` |  |
| `/daily-quiz` | Today's gaming question: one answer per member. |  |  |
| `/coins` | Give, remove or set a member's balance. | `action` `member` `amount` | Manage server |

## Polls

| Command | Effect | Options |
|---|---|---|
| `/poll create` | Create a button poll in this channel | `question` `options` `duration?` `multiple?` `anonymous?` `live_results?` `required_role?` |
| `/poll end` | Close a poll now | `id` |

## Giveaways

| Command | Effect | Options | Discord permission |
|---|---|---|---|
| `/giveaway start` | Start a giveaway | `prize` `duration` `winners?` `channel?` `required_role?` | Manage server |
| `/giveaway end` | End a giveaway now and draw the winners | `id` | Manage server |
| `/giveaway reroll` | Draw new winners for an ended giveaway | `id` `count?` | Manage server |
| `/giveaway cancel` | Cancel a running giveaway (no draw) | `id` | Manage server |
| `/giveaway list` | List running giveaways |  | Manage server |

## Birthdays

| Command | Effect | Options |
|---|---|---|
| `/birthday set` | Save your birthday | `day` `month` `year?` |
| `/birthday delete` | Delete your birthday |  |
| `/birthday view` | See a member's birthday | `member?` |
| `/birthday upcoming` | The server's next 10 birthdays |  |
| `/birthday admin-set` | (Moderation) Save a member's birthday | `member` `day` `month` `year?` |

## Game sessions

| Command | Effect | Options |
|---|---|---|
| `/session create` | Schedule a game session | `game` `when` `seats?` `description?` `role?` `duration?` |
| `/session list` | Upcoming game sessions |  |
| `/session me` | My upcoming sessions |  |
| `/session cancel` | Cancel a session (organizer or moderator) | `session` `series?` |

## Temporary voice channels

| Command | Effect | Options |
|---|---|---|
| `/voice rename` | Rename your temporary voice channel | `name` |
| `/voice limit` | Limit the number of seats (0 = unlimited) | `seats` |
| `/voice lock` | Lock your channel (nobody else can enter) |  |
| `/voice unlock` | Unlock your channel |  |
| `/voice kick` | Kick a member from your channel | `member` |
| `/voice transfer` | Transfer ownership of your channel | `member` |
| `/voice claim` | Claim the channel if its owner has left |  |

## Music and radio

| Command | Effect | Options |
|---|---|---|
| `/radio play` | Start a radio in your voice channel | `station` |
| `/radio url` | Play an audio stream link (Icecast, MP3, m3u, pls…) | `link` |
| `/radio stop` | Stop the radio and free the voice channel |  |
| `/radio volume` | Set the radio volume (0 to 150) | `level` |
| `/radio info` | Show the current radio with its controls |  |
| `/radio list` | List the available stations |  |
| `/music play` | Play a track or a playlist from the library (added to the queue) | `title` |
| `/music queue` | Show the queue |  |
| `/music next` | Skip to the next track |  |
| `/music pause` | Pause playback |  |
| `/music resume` | Resume playback |  |
| `/music loop` | Repeat the track, the queue, or nothing | `mode?` |
| `/music shuffle` | Shuffle the upcoming tracks |  |

## Tickets

| Command | Effect | Options |
|---|---|---|
| `/ticket close` | Close this ticket (transcript, then channel deletion) | `reason?` |
| `/ticket add` | Add a member to this ticket (staff) | `member` |
| `/ticket remove` | Remove a member from this ticket (staff) | `member` |
| `/ticket rename` | Rename this ticket's channel (staff) | `name` |

## Statistics

| Command | Effect | Options |
|---|---|---|
| `/stats` | Summary of server activity over the last 7 days. |  |

## League of Legends

| Command | Effect | Options |
|---|---|---|
| `/lol custom resultat` | Record the result of an internal league game | `winner` `game?` |
| `/lol lier` | Link a Riot account (Name#TAG) to your Discord profile (up to 5) | `riot_id` `etiquette?` |
| `/lol principal` | Choose your main Riot account | `riot_id` |
| `/lol delier` | Remove one of your linked Riot accounts | `riot_id?` |
| `/lol comptes` | A member's linked Riot accounts, ranks and main account | `member?` |
| `/lol recharger` | Administrators: reload the history of recorded games | `member?` |
| `/lol importer` | Moderators: import the latest missing games (no announcement) | `member?` `count?` |
| `/lol notifications` | Turn automatic recaps of your games on or off | `activer` |
| `/lol prive` | Hide or show your profile (or an account) on the public site | `riot_id?` |
| `/lol postes` | Set your preferred positions (for the team balancer) | `principal?` `secondaire?` |
| `/lol duo` | Look for a duo partner among linked members | `poste` `creneau?` `queue?` |
| `/lol duo-notifs` | Be mentioned when a duo request matches you | `activer` |
| `/lol profil` | League of Legends profile of a member or a Riot ID | `member?` `riot_id?` `compte?` |
| `/lol game` | A member's last detailed game | `member?` |
| `/lol live` | A member's current game | `member?` |
| `/lol exploits` | Latest feats and counters (pentas, perfect games…) | `member?` |
| `/lol badges` | A member's badges and achievements | `member?` |
| `/lol classement` | Server ranking (solo/duo rank then LP) |  |
| `/lol equipes` | Form two balanced teams (voice channel or member list) | `channel?` `members?` |
| `/lol ligue` | Internal league ranking and your stats | `member?` |
| `/lol defis` | Challenges of the week and your progress | `member?` |
| `/lol defis-historique` | Challenges of past weeks and streaks of completed weeks |  |
| `/lol rotation` | Free champions of the week |  |
| `/lol patch` | Latest patch: official notes and summary of changes |  |
| `/lol clash` | Next Clash weekend and community teams |  |
| `/analyse` | LoL: a member's play analysis (radar, style, strength, image and link) | `member?` `periode?` |
| `/semaine` | LoL: community week summary (review, MVP, progress, evening) |  |

## Personal data

| Command | Effect | Options |
|---|---|---|
| `/data export` | Get a copy of your data (JSON file) |  |
| `/data erase` | Erase your personal data (levels, economy, LoL…) |  |
