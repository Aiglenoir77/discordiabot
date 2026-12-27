---
title: "Create the Discord application"
---

Discord asks you to register every bot on its developer portal. Allow about ten minutes. At the end you will have a **token**, a **server ID** and a bot sitting on your server.

## 1. Create the application

1. Open the [developer portal](https://discord.com/developers/applications) with the Discord account that will keep control of the bot.
2. Click **New Application**, give it a name and confirm. That name becomes the bot's name on the server.
3. In **General Information**, add an icon and a description if you like.

## 2. Get the token

1. Open the **Bot** tab.
2. Click **Reset Token**, then copy the token. Discord shows it only once.
3. Paste it into your `.env` file, on the `DISCORD_TOKEN=` line.

:::danger[The token is a password]
Whoever has it controls your bot. Never paste it in a channel, a screenshot or a GitHub issue. If someone saw it, click **Reset Token** again: the old one stops working at once. Put the new one in `.env` and restart the bot.
:::

## 3. Turn on the intents

Still in the **Bot** tab, under **Privileged Gateway Intents**, turn on:

| Intent | Why |
|---|---|
| **Server Members** | Joins and leaves, roles, birthdays, dashboard access |
| **Message Content** | AutoMod, prefix commands, message log |

The **Presence** intent is not needed. Save with **Save Changes**. Without these two intents, Discord refuses the bot's connection.

## 4. Invite the bot

The easiest way is to start DiscordiaBot, then open the **Setup** page of the dashboard: the **Invite the bot** button already holds the right permissions, worked out from the active modules.

To build the link by hand, open **OAuth2**, then **URL Generator**:

1. tick the `bot` and `applications.commands` scopes;
2. tick the permissions you need, using the table below;
3. open the resulting link and pick your server. You need the **Manage Server** permission there.

<a id="permissions"></a>

## Permissions by module
Every installation needs four permissions: **View Channels**, **Send Messages**, **Embed Links** and **Read Message History**. The rest depends on what you turn on.

| Module | Extra permissions |
|---|---|
| AutoMod and Moderation | Manage Messages, Timeout Members, Kick Members, Ban Members |
| Levels, Birthdays, Rules, Welcome, League of Legends | Manage Roles |
| Self-service roles | Manage Roles, Add Reactions |
| Log | View Audit Log |
| Game sessions | Manage Channels, Create Public Threads |
| Temporary voice channels | Manage Channels, Manage Roles, Move Members |
| Tickets | Manage Channels, Manage Roles, Attach Files |
| Music and radio | Connect, Speak |

Avoid the **Administrator** permission: no module asks for it, and it makes a leaked token far more serious.

## 5. Place the bot's role

Discord does not let a bot give a role placed above its own. In **Server Settings > Roles**, drag the bot's role above every role it has to manage: Member role, level rewards, self-service roles, rank roles.

## 6. Find the server ID

1. In Discord, open **User Settings > Advanced** and turn on **Developer Mode**.
2. Right-click your server's name, then **Copy Server ID**.
3. Paste that number into `.env`, on the `GUILD_ID=` line.

<a id="discord-sign-in"></a>

## 7. Sign in to the dashboard with Discord, optional
Each team member can sign in with their Discord account, with no shared password.

1. In the portal, open **OAuth2** and copy **Client ID** and **Client Secret** into `.env`:

    ```ini
    DISCORD_CLIENT_ID=application-id
    DISCORD_CLIENT_SECRET=application-secret
    PUBLIC_URL=http://192.0.2.10:8790
    ```

2. `PUBLIC_URL` is the address you type in the browser, with no trailing slash.
3. In **Redirects**, add exactly `PUBLIC_URL` followed by `/auth/callback`. Here: `http://192.0.2.10:8790/auth/callback`.
4. Save, then restart the bot.

The **Setup** page shows the exact address to copy and checks that Discord knows it.

Next: [install with Docker](docker.md) or [install with Python](getting-started.md).
