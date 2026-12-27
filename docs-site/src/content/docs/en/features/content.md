---
title: "Content and announcements"
---

Write, schedule and publish from the browser, without writing JSON.

## Embed builder

<figure class="dx-window">
  <a href="../assets/screens/embeds.webp"><img src="../assets/screens/embeds.webp" alt="The editor and its preview, updated as you type." width="1664" height="1275" loading="lazy" /></a>
<figcaption>The editor and its preview, updated as you type.</figcaption>
</figure>

Compose a message with text, boxes, fields, images and link buttons. The preview follows Discord's dark theme. A template can be posted several times, and each posted message stays editable from the dashboard.

- JSON import and export, compatible with Discohook and webhooks.
- Editing of a message the bot already sent, from its link.
- Character counters, to stay within Discord's limits.

### Publish and edit

1. In **Templates**, create a template and fill in the **Content** tab.
2. In **Publishing**, choose the channel, then **Save and publish**.
3. To correct a message already online, open **Posts** and choose **Save and edit this message**.

Mentions are neutralised by default: turn them on only if the message must notify people. Duplicating a template saves starting from scratch.

:::note[Another bot's messages]
Discord only lets DiscordiaBot edit messages it sent itself.
:::

## Custom commands

<figure class="dx-window">
  <a href="../assets/screens/customcmds.webp"><img src="../assets/screens/customcmds.webp" alt="Your commands, their type and their number of uses." width="1664" height="840" loading="lazy" /></a>
<figcaption>Your commands, their type and their number of uses.</figcaption>
</figure>

Create slash or prefix commands (`!rules`) that reply with text or a box. They accept variables and can give or remove a role. Each command can have a cooldown and a required permission.

### Create a command

1. Choose a name of 32 characters at most, and up to 10 other names.
2. Choose its type: **slash**, **prefix** or both. The prefix is `!` at start, from 1 to 5 characters.
3. Write the answer: 2,000 characters of text, or a box of 4,096.
4. In **Options and roles**, set who can use it, where, and how often.

| Option | What it does |
|---|---|
| Allowed roles and channels | Limit its use. A message can explain the refusal |
| Reuse delay | Per member |
| Reply to the message | Quotes the original message |
| Delete the trigger | Erases the `!command` message. Needs **Manage Messages** |
| Answer visible to the member only | Slash commands only |
| Answer by direct message | Sends the answer in private |
| Roles | Adds, removes or toggles a role |

### Variables

| Variable | Replaced by |
|---|---|
| `{user}`, `{username}`, `{user_id}` | Member's mention, name, ID |
| `{server}`, `{channel}`, `{count}` | Server, channel, number of members |
| `{args}`, `{arg1}` to `{arg9}` | Text typed after the command, whole or word by word |
| `{random:a|b|c}` | A random choice |
| `{uses}` | Number of uses |

Example, a `!hello` command: `Hi {user}! {random:Slept well?|Ready to play?|Coffee?}`

Discord accepts 100 slash commands per server for a bot, module commands included. Beyond that, use the prefix.

## Scheduled messages

<figure class="dx-window">
  <a href="../assets/screens/scheduler.webp"><img src="../assets/screens/scheduler.webp" alt="Upcoming messages, one-time or recurring." width="1664" height="840" loading="lazy" /></a>
<figcaption>Upcoming messages, one-time or recurring.</figcaption>
</figure>

Send an announcement at a precise date, every week or every month. If the bot was off at that time, it catches up when it returns, as long as the delay stays within the limit you set. The history keeps a record of each send.

### Frequencies

| Frequency | Good to know |
|---|---|
| Once | Exact date and time |
| Every day | Same time each day |
| Every week | One or more days |
| Every month | The 29th, 30th or 31st becomes the last day of shorter months |
| At an interval | From 5 minutes to 366 days |

Times follow the `TZ_NAME` time zone and daylight saving. The message can mention a role, @here or @everyone, and combine text and a box. Catching up after a stop is limited to 60 minutes at start. From the list, you can send a message right away or pause it. Open it to duplicate or delete it.

## YouTube, Twitch and RSS alerts

<figure class="dx-window">
  <a href="../assets/screens/alerts.webp"><img src="../assets/screens/alerts.webp" alt="Monitored subscriptions and their last check." width="1664" height="840" loading="lazy" /></a>
<figcaption>Monitored subscriptions and their last check.</figcaption>
</figure>

The bot announces new videos, streams and articles in the channel you choose. The check interval can be set, from 2 minutes up. YouTube and RSS work without a key. Twitch needs a free Client ID and Client Secret, created on its developer portal.

### Add a subscription

1. Click **Add YouTube**, **Add Twitch** or **Add RSS / Atom**.
2. Enter the channel or feed address, the Discord channel and an optional mention.
3. Adapt the message, 1,500 characters at most: `{name}`, `{title}`, `{url}`, `{game}` and `{mention}`.

| Setting | What it does | Default |
|---|---|---|
| Check interval | From 2 minutes to 24 hours | 5 minutes |
| Ignore Shorts | YouTube only | Up to you |
| Edit the message when the stream ends | Twitch only | Up to you |

A video older than 24 hours is not announced, and a check posts 5 messages at most: adding a channel therefore does not flood yours.

### Turn on Twitch

1. Open the [Twitch developer console](https://dev.twitch.tv/console/apps) and create an application.
2. Enter `http://localhost` as the redirect address, and the **Chat Bot** or **Other** category.
3. Copy the Client ID and Client Secret into the module's **Settings**.
