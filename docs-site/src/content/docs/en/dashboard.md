---
title: "Dashboard"
---

Every setting goes through a web interface, on a computer or a phone. There is no configuration file to edit in daily use.

<figure class="dx-window">
  <a href="assets/screens/home.webp"><img src="assets/screens/home.webp" alt="The home page: items to handle, the next seven days and server activity." width="2040" height="1275" loading="lazy" /></a>
<figcaption>The home page: items to handle, the next seven days and server activity.</figcaption>
</figure>

## Reading the home page

- **To handle**: unanswered tickets, a scheduled message that was not sent, a broken feed, a surge of messages flagged by AutoMod. Each line leads to the page that fixes it, and the menu shows the number of items next to the module.
- **Coming up**: sessions, giveaway endings, birthdays and scheduled messages of the next seven days.
- **Messages over the last seven days**: compared with the week before, if the Statistics module is on.
- **Latest team changes**: visible to the owner and administrators.

People only see the modules they have access to.

## Quick search

Press `Ctrl+K` (or `⌘K` on Mac, `/`, or the **Search…** button in the menu) to open the quick jump palette. Type a word like "birthday", "DJ role" or "counter" to jump straight to the matching tab or setting. Search only shows pages your account has access to.

## Choosing your extensions

The **Extensions** page lists every module by section: games, server, community, content, voice and support, analytics. A switch turns each one on or off, and its settings are kept. The menu only shows active extensions.

To begin, turn on three or four modules, set them up, then add the next ones. An order that works well: Welcome, Rules, Moderation, AutoMod and Log, then engagement. The [permissions table](discord-app.md#permissions) shows what each module asks for.

## Set up a game extension

Every game page uses the same five tabs, so the same settings are always in the same place:

| Tab | Content |
| --- | --- |
| Overview | Extension status, what needs your attention, latest matches |
| Members | Linked accounts, hidden accounts |
| Tracking & announcements | Channels, announcements to turn on, rank roles |
| Competition | Team balancer, internal league, challenges |
| Settings | Game key, limits and maintenance |

<figure class="dx-window">
  <a href="assets/screens/lol-admin.webp"><img src="assets/screens/lol-admin.webp" alt="The League of Legends dashboard page: status, pending tasks and latest matches." width="2040" height="1275" loading="lazy" /></a>
<figcaption>The League of Legends dashboard page: status, pending tasks and latest matches.</figcaption>
</figure>

## Signing in

- **With Discord**: the bot checks that the person is a member of the server and reads their roles again every 10 minutes.
- **With a password**: a backup access of at least 12 characters that grants full rights. It can be disabled.

A session lasts 14 days in the same browser. Five wrong passwords in 10 minutes block the address for 15 minutes.

| Person | With Discord | With the password |
|---|---|---|
| Owner, administrators | All modules | All modules |
| Team listed in **Access** | Their modules | All modules, if they know the password |
| Ordinary member | Refused | All modules, if they know the password |
| Someone outside the server | Refused | All modules, if they know the password |

So keep the password as a backup, and give the team access through Discord. See [how to turn it on](discord-app.md#discord-sign-in).

## Giving access to the team

<figure class="dx-window">
  <a href="assets/screens/access.webp"><img src="assets/screens/access.webp" alt="Full access, Discord login, language and team access." width="1664" height="1275" loading="lazy" /></a>
<figcaption>Full access, Discord login, language and team access.</figcaption>
</figure>

The server owner and administrators open every module. For everyone else, you link a role or a member to a list of modules. A Moderator preset opens moderation, AutoMod, the log, tickets, giveaways, polls and sessions.

The **Log** tab records actions made from the dashboard, for 365 days by default.

1. Open **Access** and choose a role, or a member's ID.
2. Tick their modules, or **all modules**, including those added later.
3. Save. The person signs in with Discord and sees only their modules.

Rights from several roles add up. Saving a role again replaces its list. A role removed on Discord stops opening the dashboard within 10 minutes.

## Member directory

The **Members** page (`/members`), accessible to managers and moderators with access to **Moderation**, lists all server members with search, filters (role, voice channel, timed-out, humans/bots) and guarded **Kick** or **Ban** actions (role hierarchy checks, optional reason, optional DM and `📋│logs` entry).

To also display each member's online/offline status, enable *Presence Intent* in the Discord developer portal and set `PRESENCE_INTENT=1` in `.env`.

## Following sign-ins

<figure class="dx-window">
  <a href="assets/screens/logins.webp"><img src="assets/screens/logins.webp" alt="Sign-ins over the last 30 days, with refused attempts." width="1664" height="1275" loading="lazy" /></a>
<figcaption>Sign-ins over the last 30 days, with refused attempts.</figcaption>
</figure>

The **Sign-ins** page, for the owner and administrators only, shows who signed in, when and from which IP address, along with refused attempts and the reason. You can read it by date, by person or by address. Each row is erased automatically after 30 days.

Behind a reverse proxy, set `TRUSTED_PROXY`: without it, every visit seems to come from the proxy.

What about an unknown attempt? A single refusal is not serious: the door stayed closed. If a **successful** sign-in surprises you, change `DASHBOARD_PASSWORD`, give `SECRET_KEY` a new value to close every session, then restart the bot. The command `openssl rand -hex 32` produces one.

## Language

You choose the server language, English or French. Each visitor can change the language of their own interface, and the bot's private replies follow the member's Discord language.

Commands follow the same rule: a member whose Discord is in English sees `/birthday set`, the others `/anniversaire définir`. See the [command list](commands.md).

## Public pages

<figure class="dx-window">
  <a href="assets/screens/public-community.webp"><img src="assets/screens/public-community.webp" alt="The public community page: upcoming sessions, giveaways, leaderboards and active links." width="2040" height="1275" loading="lazy" /></a>
<figcaption>The public community page: upcoming sessions, giveaways, leaderboards and active links.</figcaption>
</figure>

The **Public page** (`/public`), disabled by default, is configured from **Public page** (`/community`) in the sidebar: short tagline, optional Discord invite link and visible blocks without private data.

The levels leaderboard, the economy leaderboard and the League of Legends site can be viewed without signing in. They can be served on a separate port that gives no access to the dashboard: see `PUBLIC_PORT` in the [configuration](configuration.md#public-site).
