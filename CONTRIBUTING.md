# Contribuer à DiscordiaBot

Merci de votre aide ! Le projet est sous licence AGPL-3.0 : toute contribution est publiée sous la même licence.

## Avant de commencer
1. Ouvrez une issue (bug, idée) ou commentez une issue existante pour éviter le travail en double.
2. Une PR = un sujet, petite et vérifiable. Supprimer le superflu avant d'ajouter ; corriger la cause plutôt que le symptôme.
3. Aucun secret, aucun identifiant de serveur ou de membre réel, aucune donnée d'instance dans le code, les tests ou les captures.

## Environnement
Python 3.14, dépendances dans `platform/requirements.txt` et `platform/requirements-dev.txt` :

```bash
cd platform
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest -q -p no:cacheprovider      # aucun appel réseau Discord/Riot : tout est simulé
python scripts/i18n.py check --require en    # catalogues de traduction à jour et complets
python scripts/i18n.py lint                  # aucun texte français hors _() dans les modules traduits
python scripts/check_instance_leaks.py       # aucune donnée d'instance
```

La CI exécute ces contrôles plus `ruff` (erreurs réelles) ; la PR doit être verte (l'audit des dépendances est informatif).

## Conventions
- **Modules** : un dossier `discordiabot/modules/<nom>/` avec `MODULE = MaClasse` ; voir [docs/writing-a-module.md](docs/writing-a-module.md) et `examples/hello`.
- **Textes** : le texte français du code sert d'identifiant de traduction ; tout texte visible passe par `_()` (Python) ou
  `{{ _('…') }}` (gabarits), avec le catalogue anglais complet. `python scripts/i18n.py update` met les catalogues à jour.
- **Web** : CSP stricte, aucune ressource externe (polices, scripts, images distantes).
- **Tests** : un seul `pytest` à la fois, jamais d'écriture dans `platform/data/`, jamais d'appel réel à Riot, Discord ou Ollama.
- **Données personnelles** : un module qui stocke des données de membres déclare ses tables dans `member_data` (voir `docs/privacy.md`).
- **Commits** : message court à l'impératif ; pas de push direct sur `main`, tout passe par une PR.

## Signaler une faille
Pas d'issue publique : voir `SECURITY.md`.
