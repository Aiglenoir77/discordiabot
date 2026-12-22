# Commands

DiscordiaBot has 96 slash commands. A command only works when its module is on. Options followed by `?` are optional. Command names are the same in both languages; Discord shows their description in English when your Discord is in English.

## Moderation

| Command | Effect | Options | Discord permission |
|---|---|---|---|
| `/warn` | Warn a member | `membre` `raison` | Time out members |
| `/timeout` | Temporarily time out a member (28 days max) | `membre` `duree` `raison?` | Time out members |
| `/untimeout` | Lift a member's timeout | `membre` `raison?` | Time out members |
| `/kick` | Kick a member from the server | `membre` `raison?` | Kick members |
| `/ban` | Ban a user from the server | `membre` `raison?` `jours?` | Ban members |
| `/unban` | Revoke a user's ban | `user_id` `raison?` | Ban members |
| `/clear` | Delete recent messages (less than 14 days old) | `nombre` `membre?` | Manage messages |
| `/infractions` | Show a member's moderation history | `membre` | Time out members |
| `/slowmode` | Set the channel slow mode (0 to disable it) | `secondes` | Manage channels |

## Levels and XP

| Command | Effect | Options | Discord permission |
|---|---|---|---|
| `/rank` | Show a member's rank card. | `membre?` |  |
| `/leaderboard` | Show the top 10 most active members. |  |  |
| `/xp` | Add, remove or set a member's XP. | `action` `membre` `quantite` | Manage server |

## Economy and mini-games

| Command | Effect | Options | Discord permission |
|---|---|---|---|
| `/solde` | Show your balance (or a member's). | `membre?` |  |
| `/payer` | Send coins to a member. | `membre` `montant` |  |
| `/classement-coins` | The 10 richest members. |  |  |
| `/daily` | Claim your daily reward (streak bonus). |  |  |
| `/work` | Work to earn coins. |  |  |
| `/boutique` | Open the server's shop. |  |  |
| `/inventaire` | Your active purchases. |  |  |
| `/pile-ou-face` | Bet on heads or tails. | `mise` `choix` |  |
| `/des` | Roll two dice against the bot: the highest total wins. | `mise` |  |
| `/machine-a-sous` | Try your luck at the slot machine. | `mise` |  |
| `/blackjack` | A hand of blackjack against the dealer. | `mise` |  |
| `/duel` | Challenge a member: the winner takes both bets. | `membre` `mise` |  |
| `/defi-du-jour` | Today's gaming question: one answer per member. |  |  |
| `/coins` | Give, remove or set a member's balance. | `action` `membre` `montant` | Manage server |

## Polls

| Command | Effect | Options |
|---|---|---|
| `/sondage créer` | Create a button poll in this channel | `question` `options` `duree?` `multiple?` `anonyme?` `resultats_direct?` `role_requis?` |
| `/sondage terminer` | Close a poll now | `id` |

## Giveaways

| Command | Effect | Options | Discord permission |
|---|---|---|---|
| `/giveaway start` | Start a giveaway | `prix` `duree` `gagnants?` `salon?` `role_requis?` | Manage server |
| `/giveaway end` | End a giveaway now and draw the winners | `id` | Manage server |
| `/giveaway reroll` | Draw new winners for an ended giveaway | `id` `nombre?` | Manage server |
| `/giveaway cancel` | Cancel a running giveaway (no draw) | `id` | Manage server |
| `/giveaway list` | List running giveaways |  | Manage server |

## Birthdays

| Command | Effect | Options |
|---|---|---|
| `/anniversaire définir` | Save your birthday | `jour` `mois` `annee?` |
| `/anniversaire supprimer` | Delete your birthday |  |
| `/anniversaire voir` | See a member's birthday | `membre?` |
| `/anniversaire prochains` | The server's next 10 birthdays |  |
| `/anniversaire admin-définir` | (Moderation) Save a member's birthday | `membre` `jour` `mois` `annee?` |

## Game sessions

| Command | Effect | Options |
|---|---|---|
| `/session créer` | Schedule a game session | `jeu` `quand` `places?` `description?` `role?` `duree?` |
| `/session liste` | Upcoming game sessions |  |
| `/session moi` | My upcoming sessions |  |
| `/session annuler` | Cancel a session (organizer or moderator) | `session` `serie?` |

## Temporary voice channels

| Command | Effect | Options |
|---|---|---|
| `/voice rename` | Rename your temporary voice channel | `nom` |
| `/voice limit` | Limit the number of seats (0 = unlimited) | `places` |
| `/voice lock` | Lock your channel (nobody else can enter) |  |
| `/voice unlock` | Unlock your channel |  |
| `/voice kick` | Kick a member from your channel | `membre` |
| `/voice transfer` | Transfer ownership of your channel | `membre` |
| `/voice claim` | Claim the channel if its owner has left |  |

## Music and radio

| Command | Effect | Options |
|---|---|---|
| `/radio jouer` | Start a radio in your voice channel | `station` |
| `/radio url` | Play an audio stream link (Icecast, MP3, m3u, pls…) | `lien` |
| `/radio stop` | Stop the radio and free the voice channel |  |
| `/radio volume` | Set the radio volume (0 to 150) | `niveau` |
| `/radio info` | Show the current radio with its controls |  |
| `/radio liste` | List the available stations |  |
| `/musique jouer` | Play a track or a playlist from the library (added to the queue) | `titre` |
| `/musique file` | Show the queue |  |
| `/musique suivant` | Skip to the next track |  |
| `/musique pause` | Pause playback |  |
| `/musique reprendre` | Resume playback |  |
| `/musique boucle` | Repeat the track, the queue, or nothing | `mode?` |
| `/musique melanger` | Shuffle the upcoming tracks |  |

## Tickets

| Command | Effect | Options |
|---|---|---|
| `/ticket fermer` | Close this ticket (transcript, then channel deletion) | `raison?` |
| `/ticket ajouter` | Add a member to this ticket (staff) | `membre` |
| `/ticket retirer` | Remove a member from this ticket (staff) | `membre` |
| `/ticket renommer` | Rename this ticket's channel (staff) | `nom` |

## Statistics

| Command | Effect | Options |
|---|---|---|
| `/stats` | Summary of server activity over the last 7 days. |  |

## League of Legends

| Command | Effect | Options |
|---|---|---|
| `/lol custom resultat` | Record the result of an internal league game | `gagnant` `partie?` |
| `/lol lier` | Link a Riot account (Name#TAG) to your Discord profile (up to 5) | `riot_id` `etiquette?` |
| `/lol principal` | Choose your main Riot account | `riot_id` |
| `/lol delier` | Remove one of your linked Riot accounts | `riot_id?` |
| `/lol comptes` | A member's linked Riot accounts, ranks and main account | `membre?` |
| `/lol recharger` | Administrators: reload the history of recorded games | `membre?` |
| `/lol importer` | Moderators: import the latest missing games (no announcement) | `membre?` `nombre?` |
| `/lol notifications` | Turn automatic recaps of your games on or off | `activer` |
| `/lol prive` | Hide or show your profile (or an account) on the public site | `riot_id?` |
| `/lol postes` | Set your preferred positions (for the team balancer) | `principal?` `secondaire?` |
| `/lol duo` | Look for a duo partner among linked members | `poste` `creneau?` `file?` |
| `/lol duo-notifs` | Be mentioned when a duo request matches you | `activer` |
| `/lol profil` | League of Legends profile of a member or a Riot ID | `membre?` `riot_id?` `compte?` |
| `/lol partie` | A member's last detailed game | `membre?` |
| `/lol live` | A member's current game | `membre?` |
| `/lol exploits` | Latest feats and counters (pentas, perfect games…) | `membre?` |
| `/lol badges` | A member's badges and achievements | `membre?` |
| `/lol classement` | Server ranking (solo/duo rank then LP) |  |
| `/lol equipes` | Form two balanced teams (voice channel or member list) | `salon?` `membres?` |
| `/lol ligue` | Internal league ranking and your stats | `membre?` |
| `/lol defis` | Challenges of the week and your progress | `membre?` |
| `/lol defis-historique` | Challenges of past weeks and streaks of completed weeks |  |
| `/lol rotation` | Free champions of the week |  |
| `/lol patch` | Latest patch: official notes and summary of changes |  |
| `/lol clash` | Next Clash weekend and community teams |  |
| `/analyse` | LoL: a member's play analysis (radar, style, strength, image and link) | `membre?` `periode?` |
| `/semaine` | LoL: community week summary (review, MVP, progress, evening) |  |

## Personal data

| Command | Effect | Options |
|---|---|---|
| `/donnees exporter` | Get a copy of your data (JSON file) |  |
| `/donnees effacer` | Erase your personal data (levels, economy, LoL…) |  |
