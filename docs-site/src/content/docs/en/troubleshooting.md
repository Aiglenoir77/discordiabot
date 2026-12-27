---
title: "Troubleshooting"
---

Start with the **Setup** page of the dashboard: it checks live that the bot is present, its permissions, the place of its role, the log and Discord sign-in. Then read the [logs](maintenance.md#read-the-logs).

## Starting up

### The dashboard does not open

1. Test from the machine itself: `curl -s http://127.0.0.1:8790/health`.
2. No answer: the bot is stopped. Look at `docker compose logs` or `journalctl -u discordiabot`.
3. An answer here, but nothing from another computer: the port only listens on the machine. See [Open the dashboard from another computer](docker.md#network-access).
4. `port is already allocated`: another program uses port 8790. Change `WEB_PORT` in `.env`.

### The bot stays offline on Discord

| Cause | Solution |
|---|---|
| `DISCORD_TOKEN` is empty | Fill it in, then run `docker compose up -d` |
| Token refused | Create a new one with **Reset Token** in the [portal](discord-app.md) |
| Intents refused | Turn on **Server Members** and **Message Content** in the **Bot** tab |
| Bot not on the server | **Invite the bot** button on the **Setup** page |
| Wrong `GUILD_ID` | Copy the ID again with Developer Mode |

In all these cases, the dashboard stays reachable with the backup password.

### I changed `.env` but nothing happens

With Docker, `restart` does not read this file again. Run `docker compose up -d`. With Python, restart the service.

## Signing in to the dashboard

### Discord shows "redirect_uri"

The address declared in **OAuth2 > Redirects** must be identical to `PUBLIC_URL` followed by `/auth/callback`, down to the character: `http` or `https`, name, port, no trailing slash. Copy the one shown on the **Setup** page, save in the portal, then try again.

### "Staff only" with my Discord account

Signing in worked, but this account has no rights. The owner or an administrator must link a role or a member to modules on the [Access](dashboard.md#giving-access-to-the-team) page. Someone who is not on the server is always refused.

### Too many attempts

Five wrong passwords in 10 minutes block the address for 15 minutes. If the whole team is blocked at once, `TRUSTED_PROXY` is not set: the bot mistakes everyone for the proxy.

### Signing in keeps sending me back to the start

`PUBLIC_URL` starts with `https://` while you open the address over `http://`: the browser then refuses the session cookie. Open the exact address in `PUBLIC_URL`, or correct that value.

## On Discord

### Slash commands do not appear

1. The bot must have been invited with the `applications.commands` scope. You can open the invite link again without kicking it.
2. The module must be active in **Extensions**.
3. Restart Discord: it keeps the old list in memory.
4. Check **Server Settings > Integrations**: a command can be limited there to a role or a channel.

### The bot does not give a role

It needs the **Manage Roles** permission, and its own role must be [above the role to give](discord-app.md#5-place-the-bots-role). A role managed by another integration cannot be given.

### The bot does not write in a channel

Open the channel's permissions and check **View Channel**, **Send Messages** and **Embed Links** for the bot's role. A private channel's permissions win over the server's.

### A member does not receive direct messages

They have probably turned off direct messages from the server. The bot cannot get around that choice; the sanction, announcement or reminder is still recorded.

### AutoMod lets a message through

Try the sentence in the **Tester** tab. By default, members with the **Manage Messages** permission are exempt: test with an ordinary account. Also check the filter's exempt channels and roles.

### A command answers twice

Two copies of the bot run with the same token, for example a Python installation and a container. Stop one of them.

## Modules

### The radio does not start

Join a voice channel first, then check the **Connect** and **Speak** permissions. In the **Stations** tab, unfold the station and test the feed: a radio address can change. Local addresses are always refused.

### An alert is not sent

Look at the **History** tab of the Alerts module. YouTube and RSS feeds take 5 to 15 minutes to update on their own side. Twitch needs a valid Client ID and Client Secret.

### League of Legends no longer updates

A Riot development key expires after 24 hours. In the **Settings** tab, test the key, then ask for a **Personal API Key** on the Riot portal, which does not expire every day.

### A counter channel is late

This is normal: Discord limits renames to two per 10 minutes and per channel.

## Ask for help

Open an [issue on GitHub](https://github.com/Aiglenoir77/discordiabot/issues) with the version you use, what you expected, what happened and the last useful lines of the log. First remove tokens, passwords, IDs and IP addresses. A security flaw is reported in private: see the repository's `SECURITY.md` file.
