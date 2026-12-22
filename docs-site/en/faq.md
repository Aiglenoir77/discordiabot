# Frequently asked questions

## Before installing

### When will the code be available?

It will be published on [GitHub](https://github.com/Aiglenoir77/discordiabot) under the AGPL-3.0 licence. No date has been announced. You can watch the repository to be notified.

### Is there a hosted version?

No. Each community installs its own bot, and its data stays with it.

### Does it cost anything?

No. There is no subscription and no reserved feature. You provide the machine that runs the bot.

### Can one bot manage several servers?

No, one installation matches one Discord server.

### Can I keep it alongside other bots?

Yes. Turn on only the modules you need, and avoid having two bots do the same job, such as welcome messages.

## Using the bot

### The bot does not give a role

Check that it has the **Manage Roles** permission and that its own role sits above the role to give, in the server settings.

### Slash commands do not appear

Check that the bot was invited with the `applications.commands` scope and that the module is on, then restart Discord.

### Why are some command names in French?

Command names are the same on every server and some are French. Discord shows their description in English when your Discord is in English. The [full list](commands.md) gives the meaning of each one.

### Discord login shows "redirect_uri"

The address declared in the developer portal must be identical to `PUBLIC_URL` followed by `/auth/callback`, including protocol and port. Sign in with the backup password, then open **Setup**: the page shows the exact address to copy. See [Configuration](configuration.md#dashboard).

### Twitch alerts are not sent

Twitch needs a Client ID and a Client Secret, entered in the Alerts module settings.

## Data

### What do the project authors see?

Nothing. The bot sends them no data.

### How does a member erase their data?

With `/donnees effacer`. Sanctions and tickets are kept: the [Privacy](privacy.md) page explains which data stays.
