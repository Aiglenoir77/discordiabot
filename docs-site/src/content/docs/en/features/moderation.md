---
title: "Moderation and safety"
---

Five modules cover a member's path, from arrival to a possible sanction: welcome, rules, automatic monitoring, sanctions and the log.

## AutoMod

<figure class="dx-window">
  <a href="../assets/screens/automod.webp"><img src="../assets/screens/automod.webp" alt="Activity over the last 7 days, the most triggered filters and the current preset." width="1664" height="1275" loading="lazy" /></a>
<figcaption>Activity over the last 7 days, the most triggered filters and the current preset.</figcaption>
</figure>

Pick a preset to start, then adjust each filter. The **Filters** tab fits on one page: one row per filter with its actions, a switch, and settings that unfold when you click the row. A single button saves everything.

| Preset | Behaviour |
|---|---|
| Gentle | Blocks hate, harassment, sexual content and scams. Swearing is allowed. |
| Standard | All dictionaries, with stepped actions. Scams lead to a one-day timeout. |
| Strict | Links filtered, actions from severity 1, scammers kicked. |

**What the filters recognise**

- banned words, including spellings meant to dodge the filter (swapped digits, spaced or repeated letters);
- scams and phishing, including domains that imitate Discord and Steam;
- links, Discord invites, capitals, mass mentions, spam, emojis and attachments.

<figure class="dx-window">
  <a href="../assets/screens/automod-dictionaries.webp"><img src="../assets/screens/automod-dictionaries.webp" alt="French and English dictionaries, custom words and allowed words." width="1664" height="1275" loading="lazy" /></a>
<figcaption>French and English dictionaries, custom words and allowed words.</figcaption>
</figure>

Each term has a severity from 1 to 3, and each severity has its actions: delete, warn in the channel, give a warning, time out or kick. In the **Banned words** tab, you can disable a single term, add your own and exempt channels or roles.

:::tip[Try before you apply]
The **Tester** tab analyses a sentence with your settings and shows what would trigger, without touching the server.
:::

The dictionaries deliberately tolerate mild exclamations and gaming vocabulary. Detections are kept for 90 days.

### Getting started

1. In **Extensions**, turn on **AutoMod** and **Moderation**. The "Warning" action needs the second one.
2. Give the bot the **Manage Messages** and **Timeout Members** permissions and, depending on your sanctions, **Kick** or **Ban Members**.
3. In the **Overview**, choose **Standard**. The **See the changes** button shows what the preset modifies before applying it.
4. Open **Tester** and try a few sentences typical of your server.
5. Watch the **Log** tab for a few days, then relax the filters that are too sensitive.

### Filters and their starting values

| Filter | Triggers when | At start | Actions |
|---|---|---|---|
| Scams & phishing | Known scam link or wording | On | Delete, one-day timeout |
| Discord invites | Invite to another server | On | Delete, warn in the channel, warning |
| Capitals | 70% capitals, from 12 letters | On | Delete, warn in the channel |
| Mass mentions | 6 mentions, or @everyone and @here | On | Delete, warning |
| Spam / flood | 5 messages in 5 s, or 3 identical messages in 30 s | On | Delete, 5-minute timeout |
| Mass emojis / zalgo | 12 emojis, or distorted text | On | Delete, warn in the channel |
| Links | Any link that is not allowed | Off | Delete, warn in the channel |
| Mass attachments / spoilers | 5 files | Off | Delete |

The notice shown in the channel disappears after 5 seconds. Its text accepts `{user}` and `{rule}`.

### Severity of banned words

| Severity | Starting actions |
|---|---|
| 1 | Delete, warn in the channel |
| 2 | Delete, warning |
| 3 | Delete, warning, one-hour timeout |

For a word of your own, choose its severity and how to look for it: **whole word**, **start of a word** or **anywhere**. Prefer the whole word: "anywhere" also triggers on longer words that contain it. The **Add the gaming preset** button allows common player vocabulary in one go.

### Who is not filtered

- bots and webhooks, always;
- members with the **Manage Messages** permission, by default;
- the roles and channels under **General exemptions**, and those exempted filter by filter. A thread follows its parent channel.

### Discord's native rule

**Create the native rule** copies the severity 3 terms into Discord's built-in AutoMod, which blocks the message before it is shown. It accepts 1,000 words at most. This rule complements the module and stays active if the bot is stopped.

## Sanctions and history

<figure class="dx-window">
  <a href="../assets/screens/moderation.webp"><img src="../assets/screens/moderation.webp" alt="Warned members with the next sanction, then the history." width="1664" height="1275" loading="lazy" /></a>
<figcaption>Warned members with the next sanction, then the history.</figcaption>
</figure>

- **Warned members**: the most warned first, with the next automatic sanction.
- **Full history**: click a member to see only their record, filter by action, revoke a warning, add an internal note.
- **Automatic sanctions**: at a given number of warnings, the bot times out, kicks or bans. Revoked warnings do not count.
- **Direct message** to the member, from a template you can edit.
- **Exempt roles**, which never receive an automatic sanction.

Commands: `/warn`, `/timeout`, `/untimeout`, `/kick`, `/ban`, `/unban`, `/clear`, `/slowmode`, `/infractions`. Each one requires the matching Discord permission.

### Settings

| Setting | What it does | Default |
|---|---|---|
| Direct message to the member | Tells the sanctioned person. Variables: `{server}`, `{action}`, `{reason}`, `{duration}` | On |
| Automatic sanctions | Action when the member reaches exactly this number of active warnings, four steps at most | 3: one-hour timeout; 5: kick |
| Exempt roles | Never get an automatic sanction | None |

### Day to day

- **Warn**: `/warn member:@Name reason:Insults`. The reason is required.
- **Time out**: `/timeout member:@Name duration:1h`. Discord limits timeouts to 28 days.
- **Clean a channel**: `/clear`, with the number of messages. Discord refuses bulk deletion beyond 14 days.
- **Review a record**: `/infractions member:@Name`, or the **History** tab.

The **Add an entry** tab records a warning or an **internal note**, visible to the team only. It does nothing on Discord: to time out or ban, use the command.

:::note[Role hierarchy]
The bot cannot sanction the server owner, nor a member whose role is above its own.
:::

## Server log

<figure class="dx-window">
  <a href="../assets/screens/logs.webp"><img src="../assets/screens/logs.webp" alt="Latest events, day by day, with a search box and a category filter." width="1664" height="1007" loading="lazy" /></a>
<figcaption>Latest events, day by day, with a search box and a category filter.</figcaption>
</figure>

The log posts to the channel you choose: joins and leaves, edited or deleted messages, roles and nicknames, voice activity, channels, invites, bans. It also receives events from the other modules. Each category can be switched separately and channels can be ignored. History is kept for 30 days by default.

The page opens on **Events**, grouped by day. Search for a word or for the ID of a member or channel, or click a member's name to see only what concerns them.

### Getting started

1. Create a private channel, visible to the team and the bot.
2. In **Settings**, choose it as the **log channel**.
3. Click **Send a test log**.
4. Give the bot the **View Audit Log** permission, so that it can say who made a change.

### Settings

| Setting | What it does | Default |
|---|---|---|
| Server events | 10 categories, turned on one by one or all together | All on |
| Module events | Actions from the other extensions: tickets, giveaways, AutoMod… | All on |
| Keep history | Number of days in the dashboard | 30 days |
| Ignore bots | Leaves out the activity of other bots | On |
| Ignored channels | Choose a channel in the list, then **Add channel** | The log channel, always |

## Rules and acceptance

<figure class="dx-window">
  <a href="../assets/screens/rules.webp"><img src="../assets/screens/rules.webp" alt="The rules and their preview, updated as you type." width="1664" height="1275" loading="lazy" /></a>
<figcaption>The rules and their preview, updated as you type.</figcaption>
</figure>

Write the rules, choose the role, publish. The member clicks the button, gets the role and enters the server. An edit updates the message already posted. The **Acceptances** tab lists who accepted.

### Getting started

1. Create a **Member** role and place it below the bot's role.
2. In the server permissions, remove **@everyone**'s access to the channels you want to protect, and give it to the **Member** role. Keep the rules channel visible to everyone.
3. Write the text, 4,096 characters at most, and check the preview beside it.
4. Choose the channel, the role and the button label, 80 characters at most.
5. Click **Publish the rules**, then test with an ordinary account.

One option removes the role if the member clicks a second time. To publish a new message instead of editing the old one, clear the **Published message id** field, under **After the click, and published message**.

:::caution[Members already there]
Give the role to current members before closing the channels, otherwise they lose access until they accept.
:::

## Welcome and departures

<figure class="dx-window">
  <a href="../assets/screens/welcome.webp"><img src="../assets/screens/welcome.webp" alt="The join message and its preview." width="1664" height="1146" loading="lazy" /></a>
<figcaption>The join message and its preview.</figcaption>
</figure>

The join message can be plain text or a box with the member's avatar. You can add a direct message, a leave message and roles given on arrival. Each has its own tab, with a preview that follows your changes. **Save and test** posts a test message in the welcome channel.

Available variables: `{user}` (mention), `{username}` (name), `{server}` (server) and `{count}` (number of members).

### Settings

| Setting | What it does | Default |
|---|---|---|
| Welcome message | Channel, text and format: box or plain text | On |
| Departure message | Announces that a member left | Off |
| Direct message | Sent to the new member, if they accept direct messages | Off |
| Roles given on arrival | Given at once, without acceptance | None |
| Ignore bots | No message when a bot joins | On |

:::tip[With the Rules module]
If a role opens the server after the rules are accepted, do not add it to the arrival roles: it would be given too early.
:::
