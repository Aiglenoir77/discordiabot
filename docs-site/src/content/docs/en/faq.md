---
title: "Frequently asked questions"
---

## Before installing

### Where is the code?

On [GitHub](https://github.com/Aiglenoir77/discordiabot), under the AGPL-3.0 licence. You can watch the repository to hear about changes.

### Is there a hosted version?

No. Each community installs its own bot, and its data stays with it.

### Does it cost anything?

No. There is no subscription and no reserved feature. You provide the machine that runs the bot.

### Can one bot manage several servers?

No, one installation matches one Discord server.

### Can I keep it alongside other bots?

Yes. Turn on only the modules you need, and avoid having two bots do the same job, such as welcome messages.

### What machine do I need?

A small server, an entry-level VPS or a 64-bit Raspberry Pi. The machine must stay on: when it stops, so does the bot.

### Do I have to open a port on my router?

No. The bot connects to Discord by itself. Opening one is only useful to publish the site or the dashboard on the Internet: see [HTTPS and public site](reverse-proxy.md).

### Docker or Python?

Docker, unless you want to change the code. Installing and updating take one command: see [Install with Docker](docker.md).

### Can I try it without creating a bot?

Yes, with the [demo](getting-started.md#try-the-demo): it uses fictional data and does not need Discord.

## Using the bot

### The bot does not give a role

Check that it has the **Manage Roles** permission and that its own role sits above the role to give, in the server settings.

### Slash commands do not appear

Check that the bot was invited with the `applications.commands` scope and that the module is on, then restart Discord.

### Why are some command names in French?

Command names follow each member's Discord language: English for a Discord in English, French for every other language. Both names run the same command. Most League of Legends commands keep one French name for everyone. The [full list](commands.md) gives the meaning of each one.

### Discord login shows "redirect_uri"

The address declared in the developer portal must be identical to `PUBLIC_URL` followed by `/auth/callback`, including protocol and port. Sign in with the backup password, then open **Setup**: the page shows the exact address to copy. See [Configuration](configuration.md#dashboard).

### Twitch alerts are not sent

Twitch needs a Client ID and a Client Secret, entered in the Alerts module settings.

### What happens if an ordinary member opens the dashboard?

Their Discord sign-in is refused, and the attempt appears on the **Sign-ins** page. Only the owner, administrators and the team listed in **Access** get in.

### What happens to a module I turn off?

Its commands and automatic actions stop. Its settings and data stay: you find them again when you turn it back on.

### Another problem?

The [Troubleshooting](troubleshooting.md) page covers failures one by one.

## Data

### What do the project authors see?

Nothing. The bot sends them no data.

### How does a member erase their data?

With `/data erase`. Sanctions and tickets are kept: the [Privacy](privacy.md) page explains which data stays.

### Where is my data?

On your machine: in the `discordiabot-data` volume with Docker, in `platform/data` with Python. Remember to [back it up](maintenance.md#back-up).
