# League of Legends

A full module for servers that play together: it follows the games of members who opt in and feeds a public site under your name.

<figure class="dx-window" markdown="span">
[![The site home: top player, records and latest games.](../assets/screens/lol-home.webp){ loading=lazy width=2040 height=1275 }](../assets/screens/lol-home.webp)
<figcaption>The site home: top player, records and latest games.</figcaption>
</figure>

## Linking an account

A member types `/lol lier Name#TAG`. They can link up to five accounts, choose the main one and remove one at any time. `/lol prive` removes them from the public site, `/lol notifications` turns off their recaps.

The module needs a free Riot API key, created on the Riot Games developer portal.

## The public site

<figure class="dx-window" markdown="span">
[![Players, filterable by rank, position and activity.](../assets/screens/lol-players.webp){ loading=lazy width=2040 height=1275 }](../assets/screens/lol-players.webp)
<figcaption>Players, filterable by rank, position and activity.</figcaption>
</figure>

| Page | Content |
|---|---|
| Players | Rank, favourite champions, recent form and comparison |
| Player page | Season progress, games, analysis, feats and badges |
| Champions | Those played by the community, with win rates |
| Stats | Positions, queues, days and hours, duos |
| League | Elo ranking of custom games |
| Challenges, Rotation, Patch, Clash | This week's news |

<figure class="dx-window" markdown="span">
[![A player's page.](../assets/screens/lol-player.webp){ loading=lazy width=2040 height=1275 }](../assets/screens/lol-player.webp)
<figcaption>A player's page.</figcaption>
</figure>

<figure class="dx-window" markdown="span">
[![Community statistics.](../assets/screens/lol-stats.webp){ loading=lazy width=2040 height=1275 }](../assets/screens/lol-stats.webp)
<figcaption>Community statistics.</figcaption>
</figure>

<figure class="dx-window" markdown="span">
[![Champions played, without their images because the demo is offline.](../assets/screens/lol-champions.webp){ loading=lazy width=2040 height=1275 }](../assets/screens/lol-champions.webp)
<figcaption>Champions played, without their images because the demo is offline.</figcaption>
</figure>

## In Discord

- **Recaps** after each game, in the channel you choose. Evening and weekly summaries are off by default.
- **Profiles**: `/lol profil`, `/lol partie`, `/lol live`, `/analyse`.
- **Balanced teams**: `/lol equipes` splits a voice channel into two teams based on rank and position.
- **Duo search**: `/lol duo` notifies matching members.
- **Rank roles** given automatically.
- **Weekly challenges** and badges.
- **Weekly summary**: `/semaine`.

## Internal league

<figure class="dx-window" markdown="span">
[![The ranking for the current season.](../assets/screens/lol-league.webp){ loading=lazy width=2040 height=1275 }](../assets/screens/lol-league.webp)
<figcaption>The ranking for the current season.</figcaption>
</figure>

Record the result of your custom 5v5 games with `/lol custom resultat`. The bot computes an Elo ranking specific to your server, reset every month.

## Local coach, optional

If you host an Ollama server, a language model can write a short review from the figures on the Analysis page. Data goes only to the server you specify.

!!! info "Riot Games"
    DiscordiaBot is not endorsed by Riot Games and does not reflect its views. See the [full notice](../privacy.md#non-affiliation).
