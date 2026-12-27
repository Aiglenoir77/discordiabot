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
  <div class="dx-hero-copy">
    <p class="dx-badge">Open source · AGPL-3.0</p>
    <h1>Your Discord community, run from your own machine</h1>
    <p class="dx-lead">DiscordiaBot brings moderation, engagement, support and statistics together in one bot. You set everything up in a web dashboard, and the data stays with you.</p>
    <p class="dx-actions">
      <a class="dx-btn dx-btn-main" href="getting-started/">Install DiscordiaBot</a>
      <a class="dx-btn" href="modules/">Explore the modules</a>
    </p>
    <p class="dx-note">Screenshots show the real interface with fictional demonstration data.</p>
  </div>
  <div class="dx-hero-shot">
    <figure class="dx-window">
      <a href="assets/screens/home.webp"><img src="assets/screens/home.webp" width="2040" height="1275" alt="Dashboard home: items to handle, the next seven days and server activity"></a>
    </figure>
  </div>
</section>

<ul class="dx-facts">
  <li><strong>21</strong> modules, switched on one by one</li>
  <li><strong>3</strong> player slash commands (<code>/lol</code>, <code>/eco</code>, <code>/profile</code>) with button panels</li>
  <li><strong>2</strong> languages, English and French</li>
  <li><strong>1</strong> single SQLite file on your machine</li>
</ul>

<section class="dx-row">
  <div>
    <p class="dx-kicker">Statistics</p>
    <h2>See what really happens on your server</h2>
    <p>Members, messages, voice, busy hours, liveliest channels: over 7 days, 30 days, 90 days or a year, with CSV export.</p>
    <p>Only counters are stored. Message content never enters the statistics.</p>
    <p><a class="dx-link-more" href="features/statistics/">Server statistics →</a></p>
  </div>
  <figure class="dx-window"><a href="assets/screens/stats.webp"><img loading="lazy" src="assets/screens/stats.webp" width="1664" height="1275" alt="Server statistics: 248 members, 30-day trend, messages and voice hours"></a></figure>
</section>

<section class="dx-row dx-row-alt">
  <div>
    <p class="dx-kicker">Moderation</p>
    <h2>Moderation in steps, with a record</h2>
    <p>Three AutoMod presets, French and English dictionaries, filters against scams, spam and links. Each severity level has its own actions.</p>
    <p>A tester shows what a sentence would trigger before you apply a setting. The history keeps the reason, author and source of every action.</p>
    <p><a class="dx-link-more" href="features/moderation/">Moderation and safety →</a></p>
  </div>
  <figure class="dx-window"><a href="assets/screens/automod.webp"><img loading="lazy" src="assets/screens/automod.webp" width="1664" height="1275" alt="AutoMod: Gentle, Standard and Strict presets, detections over 7 days and most triggered filters"></a></figure>
</section>

<section class="dx-row">
  <div>
    <p class="dx-kicker">Engagement</p>
    <h2>Good reasons to come back</h2>
    <p>Levels and rank cards, a server currency and shop, polls, giveaways, birthdays. Settings show their effect, such as the number of messages needed to reach a level.</p>
    <p><a class="dx-link-more" href="features/engagement/">Community engagement →</a></p>
  </div>
  <figure class="dx-window"><a href="assets/screens/levels.webp"><img loading="lazy" src="assets/screens/levels.webp" width="1664" height="1044" alt="Levels and XP: member podium, XP given and latest level-ups"></a></figure>
</section>

<section class="dx-row dx-row-alt">
  <div>
    <p class="dx-kicker">Sessions</p>
    <h2>Game nights that organise themselves</h2>
    <p>Enter a date and a game: the bot posts the announcement, handles seats and the waitlist, reminds participants, then opens the voice channel on time.</p>
    <p><a class="dx-link-more" href="features/voice-support/">Voice, sessions and support →</a></p>
  </div>
  <figure class="dx-window"><a href="assets/screens/sessions.webp"><img loading="lazy" src="assets/screens/sessions.webp" width="1664" height="1275" alt="Game sessions: weekly calendar and list of upcoming sessions with remaining seats"></a></figure>
</section>

<section class="dx-wide">
  <p class="dx-kicker">League of Legends</p>
  <h2>A League of Legends site for your community</h2>
  <p>Members link their Riot account. The bot follows their games and publishes a full site: rankings, player pages, items, runes, challenges, internal league and replays.</p>
  <div class="dx-pair">
    <figure class="dx-window"><a href="assets/screens/lol-home.webp"><img loading="lazy" src="assets/screens/lol-home.webp" width="2040" height="1275" alt="League of Legends site home: top player, records and latest games"></a></figure>
    <figure class="dx-window"><a href="assets/screens/lol-player.webp"><img loading="lazy" src="assets/screens/lol-player.webp" width="2040" height="1275" alt="Player page: rank, recent form and season progress"></a></figure>
  </div>
  <p><a class="dx-link-more" href="features/league-of-legends/">League of Legends module →</a></p>
</section>

<section class="dx-wide">
  <h2>All modules</h2>
  <p>Switch on only what you need. A turned-off module never touches your server.</p>
  <div class="dx-mods">
    <div><h3><a href="features/moderation/">Moderation and safety</a></h3><p>Actions, AutoMod, log, rules, welcome</p></div>
    <div><h3><a href="features/engagement/">Engagement</a></h3><p>Levels, economy, polls, giveaways, birthdays, self-service roles</p></div>
    <div><h3><a href="features/content/">Content</a></h3><p>Custom commands, embeds, scheduled messages, YouTube, Twitch and RSS alerts</p></div>
    <div><h3><a href="features/voice-support/">Voice and support</a></h3><p>Temporary voice channels, game sessions, music and radio, tickets</p></div>
    <div><h3><a href="features/statistics/">Statistics</a></h3><p>Activity, rankings, counter channels, CSV export</p></div>
    <div><h3><a href="features/league-of-legends/">League of Legends</a></h3><p>Profiles, recaps, items, runes, internal league, challenges, public site</p></div>
  </div>
</section>

<section class="dx-wide">
  <h2>Your members, your data, your machine</h2>
  <div class="dx-points">
    <div><h3>A single file</h3><p>Everything fits in one SQLite database that you back up and restore with two included scripts.</p></div>
    <div><h3>The right to leave</h3><p>Members export or erase their data with <code>/data export</code> and <code>/data erase</code>.</p></div>
    <div><h3>Measured access</h3><p>You choose which role opens which module. The dashboard records who changed what.</p></div>
    <div><h3>Open code</h3><p>AGPL-3.0 licence: you can read, change and share the code, and write your own modules.</p></div>
  </div>
  <p><a class="dx-link-more" href="privacy/">Privacy in detail →</a></p>
</section>

<section class="dx-end">
  <h2>Install it on your machine</h2>
  <p>The source code is public. The guide takes you from the Discord application to the first start, with Docker or Python.</p>
  <p class="dx-actions">
    <a class="dx-btn dx-btn-main" href="getting-started/">Install DiscordiaBot</a>
    <a class="dx-btn" href="https://github.com/Aiglenoir77/discordiabot">See the code on GitHub</a>
  </p>
  <p class="dx-legal">DiscordiaBot is an independent project. It is not affiliated with, endorsed or sponsored by Discord Inc. or Riot Games, Inc. <a href="privacy/#non-affiliation">Full notice</a></p>
</section>
