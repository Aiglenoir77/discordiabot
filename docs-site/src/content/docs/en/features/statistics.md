---
title: "Server statistics"
---

<figure class="dx-window">
  <a href="../assets/screens/stats.webp"><img src="../assets/screens/stats.webp" alt="Members, messages, voice and active members over the chosen period." width="1664" height="1275" loading="lazy" /></a>
<figcaption>Members, messages, voice and active members over the chosen period.</figcaption>
</figure>

The dashboard shows activity over 7 days, 30 days, 90 days or a year:

- member count over time, joins and leaves;
- messages and voice minutes per day;
- a heatmap by day and hour, to pick the right time for an announcement;
- channel and member rankings.

<figure class="dx-window">
  <a href="../assets/screens/stats-rankings.webp"><img src="../assets/screens/stats-rankings.webp" alt="The most active channels and members." width="1664" height="1275" loading="lazy" /></a>
<figcaption>The most active channels and members.</figcaption>
</figure>

All data for the period can be exported as CSV. In Discord, `/stats` sums up the last 7 days.

## Counter channels

A voice channel can show a server value in its name, for example "Members: 248". Variables: `{members}`, `{humans}`, `{bots}`, `{online}`, `{boosts}` and `{voice}`. Updates happen at most every 10 minutes, because Discord limits renames.

### Create a counter

1. Give the bot **Manage Channels**.
2. In **Counter channels**, choose a category and a template, for example `👥 Members: {members}`, or pick an existing voice channel.
3. The name changes at the next update.

| Variable | Value |
|---|---|
| `{members}`, `{humans}`, `{bots}` | All members, without bots, bots only |
| `{online}` | Members online |
| `{boosts}` | Server boosts |
| `{voice}` | People in voice |

To keep members from joining it, remove the **Connect** permission from @everyone in that channel.

## What is stored

Only counters: a day, a channel, a member, a number. This module never reads message content. Bots and the AFK channel are excluded. You choose how long data is kept, from 7 days to 10 years.

Data is kept for 365 days at start. Figures begin when the module is turned on: Discord does not provide past activity.
