# Server statistics

<figure class="dx-window" markdown="span">
[![Members, messages, voice and active members over the chosen period.](../assets/screens/stats.webp){ loading=lazy width=1664 height=1275 }](../assets/screens/stats.webp)
<figcaption>Members, messages, voice and active members over the chosen period.</figcaption>
</figure>

The dashboard shows activity over 7 days, 30 days, 90 days or a year:

- member count over time, joins and leaves;
- messages and voice minutes per day;
- a heatmap by day and hour, to pick the right time for an announcement;
- channel and member rankings.

<figure class="dx-window" markdown="span">
[![The most active channels and members.](../assets/screens/stats-rankings.webp){ loading=lazy width=1664 height=1275 }](../assets/screens/stats-rankings.webp)
<figcaption>The most active channels and members.</figcaption>
</figure>

All data for the period can be exported as CSV. In Discord, `/stats` sums up the last 7 days.

## Counter channels

A voice channel can show a server value in its name, for example "Members: 248". Variables: `{members}`, `{humans}`, `{bots}`, `{online}`, `{boosts}` and `{voice}`. Updates happen at most every 10 minutes, because Discord limits renames.

## What is stored

Only counters: a day, a channel, a member, a number. This module never reads message content. Bots and the AFK channel are excluded. You choose how long data is kept, from 7 days to 10 years.
