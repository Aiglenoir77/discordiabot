# Module d'exemple « hello »

Le plus petit module complet pour DiscordiaBot : une commande slash `/hello`, une page d'administration, une table SQLite et une
migration de schéma. Il n'utilise que l'API stable (`discordiabot.api`) et les aides web du cœur.

## Charger le module

**Par dossier** (sans installation) : dans le `.env` du bot,

```
DISCORDIABOT_EXTRA_MODULES=/chemin/vers/examples/hello
```

(le dossier qui contient le sous-dossier `hello/`). **Par paquet pip** (entry point `discordiabot.modules`) :

```
pip install ./examples/hello
```

Redémarrez le bot : le module apparaît dans le tableau de bord, groupe « Exemples », **désactivé par défaut** avec un bandeau
« module tiers non audité ». Activez-le pour que `/hello` réponde. `DISCORDIABOT_ALLOWED_MODULES=hello` restreint la liste des modules tiers
acceptés.

## À copier pour votre propre module

- `name` (`[a-z0-9_]{2,32}`), `title`, `version` (semver), `requires_core` (plage compatible avec `discordiabot.__version__`).
- Tables préfixées par `<nom>_` (obligatoire pour un module tiers) ; `schema` = version 0, `migrations` = évolutions ordonnées.
- `cog()` pour Discord, `router()` pour le tableau de bord (gabarits dans `templates/<nom>/`), `public_router()` pour une page publique.
- Un module qui lève une erreur au chargement, au démarrage ou au montage de ses routes est ignoré sans bloquer le bot.

## Tester

`discordiabot.testing.make_core(tmp_path, [HelloModule])` crée un `Core` sans connexion Discord avec une base temporaire. Voir
`platform/tests/test_example_hello.py`.

Un module tiers s'exécute avec tous les droits du bot : n'installez que du code que vous avez lu.
