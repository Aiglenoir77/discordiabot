---
title: "League of Legends"
---

A full module for servers that play together: it follows the games of members who opt in and feeds a public site under your name.

<figure class="dx-window">
  <a href="../assets/screens/lol-home.webp"><img src="../assets/screens/lol-home.webp" alt="The site home: top player, records and latest games." width="2040" height="1275" loading="lazy" /></a>
<figcaption>The site home: top player, records and latest games.</figcaption>
</figure>

## Linking an account

A member types `/lol lier Name#TAG`. They can link up to five accounts, choose the main one and remove one at any time. `/lol prive` removes them from the public site, `/lol notifications` turns off their recaps.

The module needs a free Riot API key, created on the Riot Games developer portal.

### Get the Riot key

1. Sign in to the [Riot developer portal](https://developer.riotgames.com/) with a Riot account.
2. The development key shown works at once, but expires after 24 hours. It is meant for trying things out.
3. Ask for a **Personal API Key**, describing your private server. It does not expire every day.
4. Paste it in the **Settings** tab, or in `RIOT_API_KEY`, which has priority.
5. Choose your community's **game server**, then test the key.

Linked accounts are checked every 30 seconds at start. If your server has many players, space this out, up to 30 minutes.

## The public site

<figure class="dx-window">
  <a href="../assets/screens/lol-players.webp"><img src="../assets/screens/lol-players.webp" alt="Players, filterable by rank, position and activity." width="2040" height="1275" loading="lazy" /></a>
<figcaption>Players, filterable by rank, position and activity.</figcaption>
</figure>

| Page | Content |
|---|---|
| Players | Rank, favourite champions, recent form and comparison |
| Match page | Timeline, fine stats and animated replay with fight shortcuts and shareable clips |
| Player page | Season progress, games, analysis, collection (Riot challenges), feats and badges |
| Champions | Those played by the community, with win rates |
| Items | Filterable catalog, build paths, upgrades and win rates |
| Runes | The five rune trees and community picks |
| Stats | Positions, queues, days and hours, duos |
| League | Elo ranking of custom games |
| Challenges, Rotation, Patch, Clash | This week's news |

<figure class="dx-window">
  <a href="../assets/screens/lol-player.webp"><img src="../assets/screens/lol-player.webp" alt="A player's page." width="2040" height="1275" loading="lazy" /></a>
<figcaption>A player's page.</figcaption>
</figure>

<figure class="dx-window">
  <a href="../assets/screens/lol-stats.webp"><img src="../assets/screens/lol-stats.webp" alt="Community statistics." width="2040" height="1275" loading="lazy" /></a>
<figcaption>Community statistics.</figcaption>
</figure>

<figure class="dx-window">
  <a href="../assets/screens/lol-champions.webp"><img src="../assets/screens/lol-champions.webp" alt="Champions played, without their images because the demo is offline." width="2040" height="1275" loading="lazy" /></a>
<figcaption>Champions played, without their images because the demo is offline.</figcaption>
</figure>

The site is served with the dashboard, under `/public/lol`, and on a [separate port](../reverse-proxy.md) if you open it to the Internet. Enter its address in **Settings** so that the bot's messages link to it. A hidden member appears nowhere on it.

## In Discord

- **Recaps** after a game, an evening or a week, in the channel you choose. All are off by default.
- **Profiles**: `/lol profil`, `/lol game`, `/lol live`, `/analyse`.
- **Balanced teams**: `/lol equipes` splits a voice channel into two teams based on rank and position.
- **Duo search**: `/lol duo` notifies matching members.
- **Rank roles** given automatically.
- **Weekly challenges** and badges.
- **Weekly summary**: `/semaine`.

### Announcements

Each announcement is turned on in **Tracking & announcements**.

| Announcement | When | Default |
|---|---|---|
| End of match, game in progress, rank change | As games are played | Off |
| Feats | Pentakill, perfect game, win streak… | On |
| Evening recap | After 90 minutes without a game | Off |
| Weekly honours | Monday at 6 pm | Off |
| Community summary | Monday at 10 am, from 3 games | Off |
| Free rotation | Tuesday at 10 am | On |
| New patch, Clash | When they come out | On |

Start with the end of match in a dedicated channel: on an active server, it posts a lot.

### Balanced teams

`/lol equipes` gives everyone a score: 400 points per tier, 100 per division, and a base of 1,200 (Gold IV) for unranked players. Playing out of position costs points. Set yours with `/lol postes`. Two channels, blue and red, can host the teams if the bot has **Move Members**.

### Rank roles

Link a role to each of the ten tiers. The bot keeps it up to date with the member's main account. Its own role must be above.

### Duos and challenges

A `/lol duo` search stays open for 2 hours; `/lol duo-notifs` sets who wants to be mentioned. The weekly challenges pay 50, 100 or 200 coins, plus 150 when all three are completed, if the Economy module is on.

### Bets in coins

Off at start. They open for 5 minutes at the beginning of a tracked game, with bets of 10 to 500 virtual coins. A cancelled game is refunded. They need the Economy module and the game in progress announcement.

## Internal league

<figure class="dx-window">
  <a href="../assets/screens/lol-league.webp"><img src="../assets/screens/lol-league.webp" alt="The ranking for the current season." width="2040" height="1275" loading="lazy" /></a>
<figcaption>The ranking for the current season.</figcaption>
</figure>

Record the result of your custom 5v5 games with `/lol custom resultat`. The bot computes an Elo ranking specific to your server. On the 1st of each month, every score moves halfway back towards 1,000: a lead shrinks without vanishing.

| Setting | What it does | Default |
|---|---|---|
| Starting score | The same for everyone, or 700 to 1,300 depending on rank | 1,000 |
| Rate of change | Faster during the first 5 games | 48, then 32 |
| Monthly return towards 1,000 | Share of the gap kept | Half |
| Champion role | Given to the leader of the past season | None |

## Local coach, optional

If you host an Ollama server, a language model can write a short review from the figures on the Analysis page. Data goes only to the server you specify.

:::note[Riot Games]
DiscordiaBot is not endorsed by Riot Games and does not reflect its views. See the [full notice](../privacy.md#non-affiliation).
:::

You can also ask a short question in **Ask your statistics** below the review on the Analysis page: the reply stays strictly bound to the displayed calculated figures.

In **Settings**, enter the address of Ollama and the model. An answer is kept for 6 hours, and the coach writes 20 an hour at most. Without a graphics card, writing can exceed the 90-second limit: pick a small model or extend that limit, up to 300 seconds.
