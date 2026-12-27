---
title: "Writing a module"
---

A module adds features to DiscordiaBot: slash commands, a dashboard page, a public page, SQLite tables. The smallest complete example is
`examples/hello`; this guide summarises the contract. Only `discordiabot.api` is stable: anything not re-exported there may change.

## 1. Skeleton

```python
from discordiabot.api import Module

class MyModule(Module):
    name = "my_module"                 # [a-z0-9_]{2,32}, same as the folder name
    title = "My module"
    description = "One sentence for the Extensions page."
    icon = "🎮"
    group = "Jeux"                     # section, by its internal name: Serveur, Communauté, Jeux (games), Contenu, Vocal & support, Analyse, or yours
    bot_permissions = ("manage_roles",)   # Discord permissions it needs, checked by the Setup page (discord.py names)
    version = "1.0.0"                  # semver
    requires_core = ">=1,<2"           # range compatible with discordiabot.__version__
    default_config = {"message": "Hi {user}!"}
    schema = "CREATE TABLE IF NOT EXISTS my_module_items (id INTEGER PRIMARY KEY, user_id TEXT NOT NULL);"
    migrations = ("ALTER TABLE my_module_items ADD COLUMN note TEXT;",)   # ordered, never edited once published
    member_data = {"my_module_items": ("user_id",)}                       # personal data (see section 5)

    def cog(self): ...            # discord.py: events and slash commands
    def router(self): ...         # FastAPI, mounted under /modules/<name> (login required)
    def public_router(self): ...  # optional, mounted under /public/<name> (no login)

MODULE = MyModule
```

`validate()` checks this contract at load time: an invalid module, or one that raises, is skipped and the bot still starts.

## 2. Loading a third-party module

- folder: `DISCORDIABOT_EXTRA_MODULES=/path/containing/my_module`;
- pip package: an entry point in the `discordiabot.modules` group;
- `DISCORDIABOT_ALLOWED_MODULES=a,b` restricts the accepted list.

A third-party module is **disabled by default**, its tables must be prefixed with `<name>_`, and it runs with all the bot's rights.

## 3. Database and configuration

- `self.core.db`: `execute`, `fetchone`, `fetchall` (async SQLite); `schema` is version 0, `migrations` come after.
- `await self.get_config()` / `update_config(**changes)`: JSON configuration merged with `default_config`.
- Text that comes from a form is never passed to `str.format` (use `replace`).

### Page header

Three macros in `_macros.html` give every page the same header, with the module's icon (`glyph`):

- `ui.module_header(module, enabled)`: main page, with the switch;
- `ui.sub_header(module, title, hint, enabled)`: form or detail page, with the back link;
- `ui.page_header(glyph, title, hint)`: page without a module.

```html
{% call ui.sub_header(module, "Edit the event", enabled=enabled) %}
  <button class="btn primary" form="event">Save</button>
{% endcall %}
```

### Game page: five shared tabs

A game module reuses the five shared tabs through the `game_tabs` macro, and provides the five panels:

```html
{% import "_macros.html" as ui %}
{{ ui.module_header(module, enabled) }}
{{ ui.game_tabs(module.name, members=12, todo=2) }}
<div data-tab-panel="apercu">…</div>
<div data-tab-panel="membres">…</div>
<div data-tab-panel="suivi">…</div>
<div data-tab-panel="competition">…</div>
<div data-tab-panel="reglages">…</div>
```

An address such as `/modules/mygame#ligue` opens the tab holding the `id="ligue"` block, then scrolls to it. The `toggle_row`, `channel_row`, `status_row` and `link_row` macros draw setting and status rows.

### Dashboard home page

A module can feed the home page. Everything is optional, with `from discordiabot.api import HomeEvent, HomePanel, HomeTask`:

| Method | What it shows |
| --- | --- |
| `home_tasks()` | `HomeTask` objects: an item to handle, with its button. Their number becomes the menu marker |
| `home_events()` | `HomeEvent` objects: what happens in the next seven days |
| `home_panel()` | One `HomePanel`: a card drawn by a template of the module |
| `home_facts()` | Short texts under the community name |

`glyph` picks a menu icon from `discordiabot/web/icons.py`; without it, the `icon` emoji is shown. `home_action = (text, address)` adds a button at the top of the home page.

```python
async def home_tasks(self):
    late = await self.repo.late()
    return [HomeTask(_("Défi « %(name)s » sans vainqueur", name=c["name"]), level="warn",
                     href=f"/modules/mygame#c{c['id']}", action=_("Choisir le vainqueur")) for c in late]
```

These methods are called only when the module is on and open to the signed-in person. Keep them to a few SQL queries: after three seconds, or on an error, the home page is shown without them.

## 4. Translations (fr/en)

The French text in the code is the message identifier; the English catalogue is complete.

- Python: `from discordiabot.i18n import _, ngettext, lazy_gettext`; use `lazy_gettext` for module constants (`title`, `description`).
- Templates: `{{ _('Text') }}`, `ngettext` for plurals.
- Create `locales/` in the module folder, run `python scripts/i18n.py update --init en`, fill in the English `.po` file and check with
  `i18n.py check --require en`. The translation domain is the module name.
- Ephemeral replies use the member's language (`self.member_locale(interaction)`); published messages and staff logs use the server's
  (`self.server_locale()`).

## 5. Personal data

Declare in `member_data` every table that holds a member identifier (`{table: (column, ...)}`). They are then included in
`/data export` and `/data erase`. Keep a table on erasure only for a valid reason (`member_keep`, to be documented in your
policy). For special logic, override `export_member` / `erase_member`.

## 6. Testing

`discordiabot.testing.make_core(tmp_path, [MyModule])` creates a `Core` without a Discord connection and with a temporary database (see
`platform/tests/test_example_hello.py`). Tests never make real network calls.
