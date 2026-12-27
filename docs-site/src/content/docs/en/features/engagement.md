---
title: "Community engagement"
---

Six modules that get members involved. Each one works on its own.

## Levels and XP

<figure class="dx-window">
  <a href="../assets/screens/levels.webp"><img src="../assets/screens/levels.webp" alt="The podium, XP given and latest level-ups." width="1664" height="1044" loading="lazy" /></a>
<figcaption>The podium, XP given and latest level-ups.</figcaption>
</figure>

Members earn XP by writing and, if you want, in voice. A message earns XP only once per cooldown, which makes spam pointless. In voice, XP does not count for a member who is alone, deafened or in the AFK channel.

| Suggested pace | XP per message | Cooldown |
|---|---|---|
| Classic | 15 to 25 | 60 s |
| Fast | 25 to 40 | 45 s |
| Relaxed | 10 to 15 | 90 s |

- **Reward roles** at each milestone, stacked or replaced by the highest.
- **Multipliers** per role and channel, up to ×10, and temporary events at ×1.5, ×2 or ×3.
- **Simulator**: turns your settings into a number of messages or hours in voice.
- **Level-up announcements**, with several messages picked at random.

<figure class="dx-window">
  <a href="../assets/screens/levels-card.webp"><img src="../assets/screens/levels-card.webp" alt="The rank card is customised with an instant preview." width="1664" height="1275" loading="lazy" /></a>
<figcaption>The rank card is customised with an instant preview.</figcaption>
</figure>

In the dashboard, the **Settings** tab covers earnings and announcements, and **Rewards and card** covers roles and the card. Start an XP boost from the **Overview** tab.

The card shown by `/rank` accepts an accent colour, six backgrounds and your own image. The leaderboard can also be published on a web page that needs no login.

<figure class="dx-window">
  <a href="../assets/screens/public-levels.webp"><img src="../assets/screens/public-levels.webp" alt="The public leaderboard, to share with your members." width="2040" height="1275" loading="lazy" /></a>
<figcaption>The public leaderboard, to share with your members.</figcaption>
</figure>

### Getting started

1. Turn the module on, then give the bot **Manage Roles** if you plan rewards.
2. In **Settings**, choose a pace and where announcements go: **current channel**, **fixed channel**, **direct message** or **disabled**.
3. Exclude command and bot channels.
4. In **Rewards and card**, link your roles to levels.

### Settings

| Setting | What it does | Default |
|---|---|---|
| XP per message | Drawn between two values, once per delay | 15 to 25, every 60 s |
| Voice XP | Per minute, from two people | 10 |
| Multipliers | From 0 to 10. The highest role multiplier applies, then the channel's | ×1 |
| Boosted XP | ×1.5, ×2 or ×3 for 2 h, 24 h, 48 h or a week | None |
| Keep previous reward roles | Stacks roles instead of keeping the highest | No |
| Excluded channels and roles | No XP earned. Threads follow their channel | None |

The announcement text accepts `{user}`, `{username}`, `{level}` and `{xp}`.

### How much XP for a level?

Going from level *n* to the next takes `5n² + 50n + 100` XP. Reaching level 20 means 23,850 XP, or about 1,193 counted messages or 40 hours of voice.

### Correct and export

`/xp` adds, removes or sets a member's XP. The **Edit** button in the **Leaderboard** tab does the same, and can reset that member to zero. The leaderboard exports to CSV. A full reset, in the **Danger zone**, asks you to type `RESET`: make a [backup](../maintenance.md#back-up) first.

## Economy and mini-games

<figure class="dx-window">
  <a href="../assets/screens/economy.webp"><img src="../assets/screens/economy.webp" alt="Currency in circulation, richest members and latest transactions." width="1664" height="1275" loading="lazy" /></a>
<figcaption>Currency in circulation, richest members and latest transactions.</figcaption>
</figure>

A virtual currency, with the name and symbol you choose. It has no real value and cannot be bought.

- **Earnings**: messages, voice, `/daily` with a streak bonus, `/work`, level-ups.
- **Shop**: roles, name colours, XP boosts and items the team hands out.
- **Mini-games**: coin flip, dice, slots, blackjack and duel, with minimum and maximum bets. They are off by default.
- **Daily challenge**: one gaming question, one answer per member.
- **Safeguards**: payment tax, minimum account age and daily sending limit.

Amounts are set in the **Earnings** tab, with a simulator that estimates what an active member earns per day. The **Games and challenges** tab brings together mini-games, the daily challenge and its question bank.

<figure class="dx-window">
  <a href="../assets/screens/economy-shop.webp"><img src="../assets/screens/economy-shop.webp" alt="The shop: price, stock and status of each item." width="1664" height="840" loading="lazy" /></a>
<figcaption>The shop: price, stock and status of each item.</figcaption>
</figure>

### Starting earnings

| Source | Amount | Frequency |
|---|---|---|
| Messages | 1 to 3 | Every 60 s |
| Voice | 1 per minute | From two people |
| `/daily` | 100, plus 20 per streak day | Once a day, streak counted up to 7 days |
| `/work` | 60 to 140 | Every 4 h |
| Level-up | 50 per level | At each level |
| Daily quiz | 150 | Once a day |

With these values, a very active member earns about 600 coins a day. Use that figure to set your prices.

### Shop items

| Type | What the member gets |
|---|---|
| Permanent role | A role, with no time limit |
| Temporary role | A role removed after 1 to 365 days |
| Name colour | A colour role |
| Personal XP boost | A multiplier from 1.1 to 5, for 1 to 720 hours |
| Custom item | Anything you like: the team hands it over |

Each item has a price and, if you like, a stock, a limit per member and a required role. Two ideas to start: a name colour for 1,500 coins and a 7-day VIP role for 2,500. For custom items, choose a team channel: purchases to hand over are posted there.

### Mini-games

| Game | Bets | Delay |
|---|---|---|
| Heads or tails, dice | 10 to 500 | 10 s |
| Slot machine | 10 to 300 | 15 s |
| Blackjack | 20 to 1,000 | 20 s |
| Duel | 10 to 1,000 | 30 s, with 60 s to accept |

The house edge, from 0 to 20%, starts at 3%. You can limit games to certain channels; with none chosen, they are allowed everywhere.

### Payments between members

`/pay` is on, with no tax. The Discord account must be at least 7 days old and a member sends 5,000 coins a day at most. All three values can be changed: they limit accounts created to pile up earnings.

## Polls

<figure class="dx-window">
  <a href="../assets/screens/poll-detail.webp"><img src="../assets/screens/poll-detail.webp" alt="Details of a running poll." width="1664" height="879" loading="lazy" /></a>
<figcaption>Details of a running poll.</figcaption>
</figure>

From 2 to 10 options, single or multiple choice, anonymous or not, results shown live or at the end. A poll can be limited to a role and close at a set date. Create one from the web or with `/poll create`.

### Options

| Setting | What it does | Default |
|---|---|---|
| Duration or end date | Closes automatically. Empty: closed by hand | Empty |
| Multiple choice | Several answers per member | No |
| Anonymous vote | Does not show who voted for what | Yes |
| Live results | Otherwise they appear when the poll closes | Yes |
| Required role | Reserves voting for a role | None |
| Open to everyone | Any member can create a poll. Otherwise **Manage Messages** is needed | No |

Example: `/poll create question:Which game tonight? options:Valorant | Minecraft | Rocket League duration:2h`. Options are separated by a `|` bar, and an emoji placed first appears on the button. `/poll end` closes early.

## Giveaways

<figure class="dx-window">
  <a href="../assets/screens/giveaways.webp"><img src="../assets/screens/giveaways.webp" alt="Running giveaways." width="1664" height="840" loading="lazy" /></a>
<figcaption>Running giveaways.</figcaption>
</figure>

Members join with a button. You can require a role, a level or a minimum account age, and give extra chances to some roles. The draw happens on time, and you can draw new winners.

### Run a draw

1. **New giveaway** tab, or `/giveaway start`.
2. Enter the prize, the number of winners (1 at start) and the duration: `30m`, `1h30m`, `2d` or `1w`. A duration replaces the end date.
3. Add a required role, a minimum level or a minimum account age if needed. Conditions are checked when the member enters.
4. Give extra chances to certain roles: each bonus role adds one entry.

At the end, the bot draws the winners among the entries. `/giveaway reroll` draws a new winner if someone does not come forward. `/giveaway cancel` stops without a draw. These commands need **Manage Server**.

## Birthdays

<figure class="dx-window">
  <a href="../assets/screens/birthdays.webp"><img src="../assets/screens/birthdays.webp" alt="The calendar of saved birthdays." width="1664" height="840" loading="lazy" /></a>
<figcaption>The calendar of saved birthdays.</figcaption>
</figure>

Members save their date with `/birthday set`. The year is optional: without it, the age is never announced. The bot posts at the time you choose and can give a role for the day.

### Settings

| Setting | What it does | Default |
|---|---|---|
| Announcement time | In the bot's time zone. If the bot was stopped, it catches up the same day | 09:00 |
| Role of the day | Given for the day | None |
| Show age | Only if the member entered their year | Yes |
| Direct message | Adds a private note | No |

The message accepts `{user}`, `{username}`, `{age}` and `{server}`. The team can save a date in the **Add** tab or with `/birthday admin-set`. A member who left is no longer announced.

## Self-service roles

<figure class="dx-window">
  <a href="../assets/screens/rolemenus.webp"><img src="../assets/screens/rolemenus.webp" alt="A role menu: the roles offered and a preview of the message." width="1664" height="1275" loading="lazy" /></a>
<figcaption>A role menu: the roles offered and a preview of the message.</figcaption>
</figure>

Members pick their roles with buttons, a dropdown or reactions. Single mode allows only one at a time, and a menu can offer up to 25 roles.

### Create a menu

1. Place the bot's role above every role offered.
2. Create a menu. In the **Offered roles** tab, choose its channel and add the roles, each with an emoji.
3. In **Message**, choose the style (**buttons**, **dropdown menu** or **reactions**), the title and the text. The preview follows your changes.
4. In **Rules**, choose a mode, then publish.

| Mode | Behaviour |
|---|---|
| Normal | One click gives the role, a second removes it |
| Single | Only one role from the menu at a time |
| Verification | Gives the role, with no way to remove it |
| Removal | Only removes the role |

A menu accepts 25 roles, or 20 with reactions. You can limit the number of roles per member and require a role to use it.

:::note[After a change]
The published message does not change by itself: click **Update the message**. In single mode with reactions, the bot needs **Manage Messages** to remove the previous reaction.
:::
