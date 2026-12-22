# Contribuer

!!! info "Code source bientôt publié"
    Le code n'est pas encore public. Cette page décrit le fonctionnement prévu à son ouverture.

Merci de votre aide ! Le projet est sous AGPL-3.0 : toute contribution est publiée sous la même licence.

1. Ouvrez une issue (bug, idée) ou commentez une issue existante pour éviter le travail en double.
2. Une PR = un sujet, petite et vérifiable. Supprimer le superflu avant d'ajouter ; corriger la cause plutôt que le symptôme.
3. Aucun secret, aucun identifiant de serveur ou de membre réel, aucune donnée d'instance dans le code, les tests ou les captures.

```bash
cd platform
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest -q -p no:cacheprovider      # aucun appel réseau Discord/Riot : tout est simulé
python scripts/i18n.py check --require en    # catalogues de traduction à jour et complets
python scripts/i18n.py lint                  # aucun texte français hors _() dans les modules traduits
python scripts/check_instance_leaks.py       # aucune donnée d'instance
```

Conventions : CSP stricte sans ressource externe ; tout texte visible passe par `_()` avec le catalogue anglais complet ; les tests n'écrivent
jamais dans `platform/data/`. Failles de sécurité : signalement privé GitHub, jamais une issue publique (voir `SECURITY.md`).
