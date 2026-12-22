---
title: Home
description: DiscordiaBot brings moderation, engagement, support and statistics together in one open source Discord bot, with a web dashboard hosted on your own machine.
hide:
  - navigation
  - toc
  - path
  - footer
---

<section class="dx-hero">
  <h1>Your Discord community, run from your own machine</h1>
  <p class="dx-lead">DiscordiaBot brings moderation, engagement, support and statistics together in one bot. You set everything up in a web dashboard, and the data stays with you.</p>
  <p class="dx-actions">
    <a class="dx-btn dx-btn-main" href="modules/">See the features</a>
    <a class="dx-btn" href="getting-started/">Prepare the installation</a>
  </p>
  <figure class="dx-window">
    <a href="assets/screens/home.webp"><img src="assets/screens/home.webp" width="2040" height="1275" alt="Dashboard home: member count, active modules and one card per module with its switch"></a>
  </figure>
  <p class="dx-note">Every screenshot on this site shows the real interface, filled with fictional members and figures.</p>
</section>

<ul class="dx-facts">
  <li><strong>21</strong> modules, switched on one by one</li>
  <li><strong>96</strong> slash commands, subcommands included</li>
  <li><strong>2</strong> languages, English and French</li>
  <li><strong>1</strong> database file, on your machine</li>
</ul>

<section class="dx-row">
  <div>
    <h2>See what really happens on your server</h2>
    <p>Members, messages, voice, busy hours, liveliest channels: over 7 days, 30 days, 90 days or a year, with CSV export.</p>
    <p>Only counters are stored. Message content never enters the statistics.</p>
    <p><a href="features/statistics/">Server statistics</a></p>
  </div>
  <figure class="dx-window"><a href="assets/screens/stats.webp"><img loading="lazy" src="assets/screens/stats.webp" width="1664" height="1275" alt="Server statistics: 248 members, 30-day trend, messages and voice hours"></a></figure>
</section>

<section class="dx-row dx-row-alt">
  <div>
    <h2>Moderation in steps, with a record</h2>
    <p>Three AutoMod presets, French and English dictionaries, filters against scams, spam and links. Each severity level has its own actions.</p>
    <p>A tester shows what a sentence would trigger before you apply a setting. The history keeps the reason, author and source of every action.</p>
    <p><a href="features/moderation/">Moderation and safety</a></p>
  </div>
  <figure class="dx-window"><a href="assets/screens/automod.webp"><img loading="lazy" src="assets/screens/automod.webp" width="1664" height="1275" alt="AutoMod: Gentle, Standard and Strict presets, detections over 7 days and most triggered filters"></a></figure>
</section>

<section class="dx-row">
  <div>
    <h2>Good reasons to come back</h2>
    <p>Levels and rank cards, a server currency and shop, polls, giveaways, birthdays. Settings show their effect, such as the number of messages needed to reach a level.</p>
    <p><a href="features/engagement/">Community engagement</a></p>
  </div>
  <figure class="dx-window"><a href="assets/screens/levels.webp"><img loading="lazy" src="assets/screens/levels.webp" width="1664" height="1104" alt="Levels and XP: member podium, XP given and latest level-ups"></a></figure>
</section>

<section class="dx-row dx-row-alt">
  <div>
    <h2>Game nights that organise themselves</h2>
    <p>Enter a date and a game: the bot posts the announcement, handles seats and the waitlist, reminds participants, then opens the voice channel on time.</p>
    <p><a href="features/voice-support/">Voice, sessions and support</a></p>
  </div>
  <figure class="dx-window"><a href="assets/screens/sessions.webp"><img loading="lazy" src="assets/screens/sessions.webp" width="1664" height="1275" alt="Game sessions: weekly calendar and list of upcoming sessions with remaining seats"></a></figure>
</section>

<section class="dx-wide">
  <h2>A League of Legends site for your community</h2>
  <p>Members link their Riot account. The bot follows their games and publishes a full site: rankings, player pages, champions, internal league and records.</p>
  <div class="dx-pair">
    <figure class="dx-window"><a href="assets/screens/lol-home.webp"><img loading="lazy" src="assets/screens/lol-home.webp" width="2040" height="1275" alt="League of Legends site home: top player, records and latest games"></a></figure>
    <figure class="dx-window"><a href="assets/screens/lol-player.webp"><img loading="lazy" src="assets/screens/lol-player.webp" width="2040" height="1275" alt="Player page: rank, recent form and season progress"></a></figure>
  </div>
  <p><a href="features/league-of-legends/">League of Legends module</a></p>
</section>

<section class="dx-wide">
  <h2>All modules</h2>
  <p>Switch on only what you need. A module that is off no longer acts on your server.</p>
  <div class="dx-mods">
    <div><h3><a href="features/moderation/">Moderation and safety</a></h3><p>Sanctions, AutoMod, log, rules, welcome</p></div>
    <div><h3><a href="features/engagement/">Engagement</a></h3><p>Levels, economy, polls, giveaways, birthdays, self-service roles</p></div>
    <div><h3><a href="features/content/">Content</a></h3><p>Custom commands, embeds, scheduled messages, YouTube, Twitch and RSS alerts</p></div>
    <div><h3><a href="features/voice-support/">Voice and support</a></h3><p>Temporary voice channels, game sessions, music and radio, tickets</p></div>
    <div><h3><a href="features/statistics/">Statistics</a></h3><p>Activity, rankings, counter channels, CSV export</p></div>
    <div><h3><a href="features/league-of-legends/">League of Legends</a></h3><p>Profiles, recaps, internal league, challenges, public site</p></div>
  </div>
</section>

<section class="dx-wide">
  <h2>Your members, your data, your machine</h2>
  <div class="dx-points">
    <div><h3>A single file</h3><p>Everything fits in one SQLite database that you back up and restore with two included scripts.</p></div>
    <div><h3>The right to leave</h3><p>Members export or erase their data with <code>/donnees exporter</code> and <code>/donnees effacer</code>.</p></div>
    <div><h3>Measured access</h3><p>You choose which role opens which module. The dashboard records who changed what.</p></div>
    <div><h3>Open code</h3><p>AGPL-3.0 licence: you will be able to read, change and share the code, and write your own modules.</p></div>
  </div>
  <p><a href="privacy/">Privacy in detail</a></p>
</section>

<section class="dx-end">
  <h2>The code is coming soon</h2>
  <p>This site presents DiscordiaBot before its source code opens. The installation is already documented, so you can prepare it.</p>
  <p class="dx-actions">
    <a class="dx-btn dx-btn-main" href="getting-started/">Prepare the installation</a>
    <a class="dx-btn" href="https://github.com/Aiglenoir77/discordiabot">Follow the project on GitHub</a>
  </p>
  <p class="dx-legal">DiscordiaBot is an independent project. It is not affiliated with, endorsed or sponsored by Discord Inc. or Riot Games, Inc. <a href="privacy/#non-affiliation">Full notice</a></p>
</section>
