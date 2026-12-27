# Changelog

> **Language:** [Français](CHANGELOG.md) · English · **Documentation:** [Web version](https://aiglenoir77.github.io/discordiabot/en/changelog/)

Structured release history following *Keep a Changelog* and Semantic Versioning (**SemVer**):
- **Major (`X.0.0`)**: major foundation milestone or breaking architecture change.
- **Minor (`X.Y.0`)**: backwards-compatible new features (dashboard, bot, LoL).
- **Patch (`X.Y.Z`)**: bug fixes, UI polish, security, and dependency maintenance.

## Release summary

| Version | Date | Type | Summary |
|---|---|---|---|
| [`v1.3.0`](#130---2026-12-26) | 2026-12-26 | Minor | Streamlined Discord menu with 3 player commands |
| [`v1.2.0`](#120---2026-12-26) | 2026-12-26 | Minor | Unified versioned changelog across the app and sites |
| [`v1.1.2`](#112---2026-12-26) | 2026-12-26 | Patch | LoL Items filter rail styling fix |
| [`v1.1.1`](#111---2026-12-24) | 2026-12-24 | Patch | Members page, package rename, and CI security |
| [`v1.1.0`](#110---2026-12-23) | 2026-12-23 | Minor | Dashboard 1.1, public community, Items/Runes, and Replay |
| [`v1.0.0`](#100---2026-12-22) | 2026-12-22 | Major | Initial open source release of DiscordiaBot (AGPL-3.0) |

## [1.3.0] - 2026-12-26

> **Minor : Streamlined Discord menu with 3 player commands**  
> Streamlined Discord `/` menu down to 3 player-first commands (`/lol`, `/eco`, `/profile`) powered by interactive buttons; server moderation and channel management run from the web dashboard and in-channel button panels.

### Changed

- **[Discord Bot] Discord menu reduced to 3 player commands (/lol, /eco, /profile):** Consolidated levels, birthdays, and GDPR privacy tools into /profile, wallet, shop, and mini-games into /eco, and simplified /lol to 7 player subcommands with interactive buttons on /lol profil.
- **[Dashboard] Administration and channel tools moved to the dashboard and button panels:** Removed moderation, admin, music, sessions, polls, tickets, and temp-voice slash commands in favor of the web dashboard and published in-channel button panels.


## [1.2.0] - 2026-12-26

> **Minor : Unified versioned changelog across the app and sites**  
> Structured major, minor, and patch release tracking from a single source, readable on GitHub, the web dashboard, the public LoL site, and the docs site.

### Added

- **[Dashboard] Dashboard Changelog page (/changelog):** Full release history organized by major, minor, and patch version with type and scope filters, footer link, and quick search access (Ctrl+K).
- **[Dashboard] Public community changelog page (/public/nouveautes):** When the public community page is enabled, visitors can browse recent updates directly from the footer.
- **[League of Legends] What's New page on the public LoL site (/public/lol/nouveautes):** Player-focused Hextech changelog with quick version jumps, toggle between player highlights and full release notes, footer link, and sitemap.xml indexing.
- **[Security & Infra] Bilingual single source and Zensical documentation:** Checked generation of CHANGELOG.md (fr), CHANGELOG.en.md (en), and documentation changelog pages from platform/discordiabot/releases.json.


## [1.1.2] - 2026-12-26

> **Patch : LoL Items filter rail styling fix**  
> Visual alignment of the left filter sidebar on /public/lol/objets with the rest of the Hextech public site.

### Fixed

- **[League of Legends] Filter sidebar on /public/lol/objets:** Replaced obsolete lx-chip class with lx-c, wrapped filters in the .lx-rc card with catalog counter, and improved keyboard focus and mobile touch targets.


## [1.1.1] - 2026-12-24

> **Patch : Members page, package rename, and CI security**  
> Added the admin members directory, renamed the Python package to discordiabot, and updated dependencies.

### Added

- **[Dashboard] Members directory and moderation (/members):** Full member list with search, filters, role-hierarchy-safe kick/ban actions, and optional PRESENCE_INTENT=1 for online presence status.

### Changed

- **[Security & Infra] Python package renamed to discordiabot:** Unified imports, scripts, Docker, CI, and docs under discordiabot while preserving backwards-compatible fallbacks for legacy env vars and databases.

### Security & Infrastructure

- **[Security & Infra] Dependencies and CI pipeline:** Updated discord.py, Babel, packaging, and GitHub Actions v7, pinned davey < 0.2.0 for compatibility, and documented pip-audit tracking.


## [1.1.0] - 2026-12-23

> **Minor : Dashboard 1.1, public community, Items/Runes, and Replay**  
> Major dashboard ergonomics upgrade, public community showcase, and major League of Legends portal additions.

### Added

- **[Dashboard] Redesigned home, quick search (Ctrl+K), and full demo mode:** Action items, 7-day schedule, quick navigation via Ctrl+K, module contract 1.1.0, and complete offline demo via python -m discordiabot.demo.
- **[Dashboard] Public community showcase (/public):** Optional showcase (off by default, configured in /community) sharing sessions, giveaways, leaderboards, and public links without exposing private data.
- **[League of Legends] Public Items and Runes catalogs:** /public/lol/objets and /public/lol/runes pages with filters, build trees, 4-tier rune trees, and community match statistics.
- **[League of Legends] Player Collection and Riot Challenges:** /collection tab on player profiles displaying Riot Challenges (lol-challenges-v1), tiers, and champion mastery loaded in the background.
- **[League of Legends] Interactive AI Coach and enhanced Match Replay:** Free-form stats Q&A on the Analysis page guarded by aiguard, plus match replay with objective icons, turret plates, teamfight shortcuts, and shareable ?t= clips.

### Changed

- **[Dashboard] Streamlined admin pages and redesigned docs site:** Dedicated LoL member management page (/modules/lol/member/{id}), unified navigation, and full visual redesign of the bilingual fr/en documentation site.


## [1.0.0] - 2026-12-22

> **Major : Initial open source release of DiscordiaBot (AGPL-3.0)**  
> Public release of the full community platform (21 modules, bilingual dashboard, League of Legends portal, GDPR tools, Docker, and documentation).

### Added

- **[Discord Bot] 21 built-in community modules:** Moderation, AutoMod, rules, welcome, logs, levels/XP, economy, role menus, custom commands, scheduler, temporary voice, alerts, polls, giveaways, birthdays, stats, tickets, sessions, music, embeds, and LoL.
- **[League of Legends] League of Legends tracking and public portal:** Live tracking, predictions, internal league, badges, game nights, weekly recaps, player profiles (radar, analysis, season), champion guides (abilities, stat calculator, comparator), and Open Graph previews.
- **[Dashboard] /setup wizard, fr/en i18n, and external modules:** 5-step initial setup wizard, full French/English translations, login auditing (/logins), tag-based role/channel pickers, and stable external module API.

### Security & Infrastructure

- **[Security & Infra] GDPR, network security, Docker, and CI:** /donnees export|erase commands, CSRF/SSRF protection, gitleaks, automated backups, multi-arch GHCR Docker image, and sanitized public repository export.


[1.3.0]: https://github.com/Aiglenoir77/discordiabot/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/Aiglenoir77/discordiabot/compare/v1.1.2...v1.2.0
[1.1.2]: https://github.com/Aiglenoir77/discordiabot/compare/v1.1.1...v1.1.2
[1.1.1]: https://github.com/Aiglenoir77/discordiabot/compare/v1.1.0...v1.1.1
[1.1.0]: https://github.com/Aiglenoir77/discordiabot/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/Aiglenoir77/discordiabot/releases/tag/v1.0.0
