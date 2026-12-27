---
title: "Écrire un module"
---

Un module ajoute des fonctions à DiscordiaBot : commandes slash, page du tableau de bord, page publique, tables SQLite. Le plus petit
exemple complet est `examples/hello` ; ce guide en résume le contrat. Seul `discordiabot.api` est stable : ce qui n'y est pas réexporté peut changer.

## 1. Squelette

```python
from discordiabot.api import Module

class MonModule(Module):
    name = "mon_module"                # [a-z0-9_]{2,32}, = nom du dossier
    title = "Mon module"
    description = "Une phrase pour la page Extensions."
    icon = "🎮"
    group = "Jeux"                     # rubrique : Serveur, Communauté, Jeux, Contenu, Vocal & support, Analyse, ou la vôtre
    bot_permissions = ("manage_roles",)   # permissions Discord utiles, vérifiées par la page Configuration (noms discord.py)
    version = "1.0.0"                  # semver
    requires_core = ">=1,<2"           # plage compatible avec discordiabot.__version__
    default_config = {"message": "Salut {user} !"}
    schema = "CREATE TABLE IF NOT EXISTS mon_module_items (id INTEGER PRIMARY KEY, user_id TEXT NOT NULL);"
    migrations = ("ALTER TABLE mon_module_items ADD COLUMN note TEXT;",)   # évolutions ordonnées, jamais modifiées après publication
    member_data = {"mon_module_items": ("user_id",)}                       # données personnelles (voir §5)

    def cog(self): ...            # discord.py : événements et commandes slash
    def router(self): ...         # FastAPI, monté sous /modules/<nom> (connexion exigée)
    def public_router(self): ...  # facultatif, monté sous /public/<nom> (sans connexion)

MODULE = MonModule
```

`validate()` contrôle ce contrat au chargement : un module invalide ou qui lève une erreur est ignoré, le bot démarre quand même.

## 2. Charger un module tiers

- dossier : `DISCORDIABOT_EXTRA_MODULES=/chemin/qui/contient/mon_module` ;
- paquet pip : entry point du groupe `discordiabot.modules` ;
- `DISCORDIABOT_ALLOWED_MODULES=a,b` restreint la liste acceptée.

Un module tiers est **désactivé par défaut**, ses tables doivent être préfixées par `<nom>_`, et il s'exécute avec tous les droits du bot.

## 3. Base de données et configuration

- `self.core.db` : `execute`, `fetchone`, `fetchall` (SQLite asynchrone) ; `schema` = version 0, `migrations` ensuite.
- `await self.get_config()` / `update_config(**changes)` : configuration JSON fusionnée avec `default_config`.
- Un texte venant d'un formulaire n'est jamais passé à `str.format` (utiliser `replace`).

### En-tête des pages

Trois macros de `_macros.html` donnent le même en-tête partout, avec l'icône du module (`glyph`) :

- `ui.module_header(module, enabled)` : page principale, avec l'interrupteur ;
- `ui.sub_header(module, titre, aide, enabled)` : formulaire ou fiche, avec le lien de retour ;
- `ui.page_header(glyphe, titre, aide)` : page sans module.

```html
{% call ui.sub_header(module, "Modifier l'événement", enabled=enabled) %}
  <button class="btn primary" form="evenement">Enregistrer</button>
{% endcall %}
```

### Page d'un jeu : cinq onglets communs

Un module de jeu reprend les cinq onglets communs avec la macro `game_tabs`, et fournit les cinq panneaux :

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

Une adresse comme `/modules/monjeu#ligue` ouvre l'onglet qui contient le bloc `id="ligue"`, puis défile jusqu'à lui. Les macros `toggle_row`, `channel_row`, `status_row` et `link_row` dessinent les lignes de réglage et d'état.

### Accueil du tableau de bord

Un module peut alimenter l'accueil. Tout est facultatif, avec `from discordiabot.api import HomeEvent, HomePanel, HomeTask` :

| Méthode | Ce qu'elle affiche |
| --- | --- |
| `home_tasks()` | Des `HomeTask` : un point à traiter, avec son bouton. Leur nombre devient le repère du menu |
| `home_events()` | Des `HomeEvent` : ce qui arrive dans les sept jours |
| `home_panel()` | Un `HomePanel` : une carte dessinée par un gabarit du module |
| `home_facts()` | De courts textes sous le nom de la communauté |

`glyph` choisit une icône du menu dans `discordiabot/web/icons.py` ; sans lui, l'emoji `icon` s'affiche. `home_action = (texte, adresse)` ajoute un bouton en haut de l'accueil.

```python
async def home_tasks(self):
    late = await self.repo.late()
    return [HomeTask(_("Défi « %(name)s » sans vainqueur", name=c["name"]), level="warn",
                     href=f"/modules/mygame#c{c['id']}", action=_("Choisir le vainqueur")) for c in late]
```

Ces méthodes ne sont appelées que si le module est actif et ouvert à la personne connectée. Limitez-les à quelques requêtes SQL : après trois secondes, ou en cas d'erreur, l'accueil s'affiche sans elles.

## 4. Traductions (fr/en)

Le texte français du code sert d'identifiant ; le catalogue anglais est complet.

- Python : `from discordiabot.i18n import _, ngettext, lazy_gettext` ; `lazy_gettext` pour les constantes de module (`title`, `description`).
- Gabarits : `{{ _('Texte') }}`, `ngettext` pour les pluriels.
- Créez `locales/` dans le dossier du module, puis `python scripts/i18n.py update --init en` ; complétez le `.po` anglais et vérifiez avec
  `i18n.py check --require en`. Le domaine de traduction est le nom du module.
- Réponses éphémères dans la langue du membre (`self.member_locale(interaction)`), messages publiés et journaux du staff dans celle du serveur
  (`self.server_locale()`).

## 5. Données personnelles

Déclarez dans `member_data` chaque table qui contient un identifiant de membre (`{table: (colonne, …)}`). Elles sont alors incluses dans
`/donnees exporter` et `/donnees effacer`. Gardez une table à l'effacement seulement avec une raison valable (`member_keep`, à documenter dans
votre politique). Pour une logique particulière, surchargez `export_member` / `erase_member`.

## 6. Tester

`discordiabot.testing.make_core(tmp_path, [MonModule])` crée un `Core` sans connexion Discord, avec une base temporaire (voir
`platform/tests/test_example_hello.py`). Aucun appel réseau réel dans les tests.
