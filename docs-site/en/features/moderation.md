# Moderation and safety

Five modules cover a member's path, from arrival to a possible sanction: welcome, rules, automatic monitoring, sanctions and the log.

## AutoMod

<figure class="dx-window" markdown="span">
[![The current preset, activity over the last 7 days and the most triggered filters.](../assets/screens/automod.webp){ loading=lazy width=1664 height=1275 }](../assets/screens/automod.webp)
<figcaption>The current preset, activity over the last 7 days and the most triggered filters.</figcaption>
</figure>

Pick a preset to start, then adjust each filter. The **Filters** tab fits on one page: one row per filter, a switch, and detailed settings that unfold when you need them. A single button saves everything.

| Preset | Behaviour |
|---|---|
| Gentle | Blocks hate, harassment, sexual content and scams. Swearing is allowed. |
| Standard | All dictionaries, with stepped actions. Scams lead to a one-day timeout. |
| Strict | Links filtered, actions from severity 1, scammers kicked. |

**What the filters recognise**

- banned words, including spellings meant to dodge the filter (swapped digits, spaced or repeated letters);
- scams and phishing, including domains that imitate Discord and Steam;
- links, Discord invites, capitals, mass mentions, spam, emojis and attachments.

<figure class="dx-window" markdown="span">
[![French and English dictionaries, custom words and allowed words.](../assets/screens/automod-dictionaries.webp){ loading=lazy width=1664 height=1275 }](../assets/screens/automod-dictionaries.webp)
<figcaption>French and English dictionaries, custom words and allowed words.</figcaption>
</figure>

Each term has a severity from 1 to 3, and each severity has its actions: delete, warn in the channel, give a warning, time out or kick. In the **Banned words** tab, you can disable a single term, add your own and exempt channels or roles.

!!! tip "Try before you apply"
    The **Tester** tab analyses a sentence with your settings and shows what would trigger, without touching the server.

The dictionaries deliberately tolerate mild exclamations and gaming vocabulary. Detections are kept for 90 days.

## Sanctions and history

<figure class="dx-window" markdown="span">
[![The history: member, action, reason, moderator and source.](../assets/screens/moderation.webp){ loading=lazy width=1664 height=1241 }](../assets/screens/moderation.webp)
<figcaption>The history: member, action, reason, moderator and source.</figcaption>
</figure>

- **Full history**: filter by member or action, revoke a warning, add an internal note.
- **Automatic sanctions**: at a given number of warnings, the bot times out, kicks or bans. Revoked warnings do not count.
- **Direct message** to the member, from a template you can edit.
- **Exempt roles**, which never receive an automatic sanction.

Commands: `/warn`, `/timeout`, `/untimeout`, `/kick`, `/ban`, `/unban`, `/clear`, `/slowmode`, `/infractions`. Each one requires the matching Discord permission.

## Server log

<figure class="dx-window" markdown="span">
[![Latest events, filterable by category.](../assets/screens/logs.webp){ loading=lazy width=1664 height=1001 }](../assets/screens/logs.webp)
<figcaption>Latest events, filterable by category.</figcaption>
</figure>

The log posts to the channel you choose: joins and leaves, edited or deleted messages, roles and nicknames, voice activity, channels, invites, bans. It also receives events from the other modules. Each category can be switched separately and channels can be ignored. History is kept for 30 days by default.

## Rules and acceptance

<figure class="dx-window" markdown="span">
[![Preview of the rules, as they will appear in Discord.](../assets/screens/rules.webp){ loading=lazy width=1664 height=840 }](../assets/screens/rules.webp)
<figcaption>Preview of the rules, as they will appear in Discord.</figcaption>
</figure>

Write the rules, choose the role, publish. The member clicks the button, gets the role and enters the server. An edit updates the message already posted. The **Acceptances** tab lists who accepted.

## Welcome and departures

<figure class="dx-window" markdown="span">
[![Join and leave messages, with their variables.](../assets/screens/welcome.webp){ loading=lazy width=1664 height=1275 }](../assets/screens/welcome.webp)
<figcaption>Join and leave messages, with their variables.</figcaption>
</figure>

The join message can be plain text or a box with the member's avatar. You can add a direct message, a leave message and roles given on arrival. A button sends a test message.

Available variables: `{user}` (mention), `{username}` (name), `{server}` (server) and `{count}` (number of members).
