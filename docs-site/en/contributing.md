# Contributing

!!! info "Source code to be published soon"
    The code is not public yet. This page describes how things will work once it opens.

Thank you for helping! The project is AGPL-3.0: every contribution is published under the same licence.

1. Open an issue (bug, idea) or comment on an existing one to avoid duplicate work.
2. One pull request = one topic, small and verifiable. Remove the superfluous before adding; fix the cause, not the symptom.
3. No secret, no real server or member identifier, no instance data in code, tests or screenshots.

```bash
cd platform
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest -q -p no:cacheprovider      # no Discord/Riot network call: everything is simulated
python scripts/i18n.py check --require en    # translation catalogues up to date and complete
python scripts/i18n.py lint                  # no French text outside _() in translated modules
python scripts/check_instance_leaks.py       # no instance data
```

Conventions: strict CSP with no external resource; every visible text goes through `_()` with a complete English catalogue; tests never
write to `platform/data/`. Security issues: use GitHub's private vulnerability reporting, never a public issue (see `SECURITY.md`).
