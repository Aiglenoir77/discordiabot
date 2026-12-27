#!/usr/bin/env python3
"""Génère et contrôle les fichiers CHANGELOG.md, CHANGELOG.en.md et docs-site/*/changelog.md depuis releases.json."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

PLATFORM = Path(__file__).resolve().parent.parent
REPO = PLATFORM.parent
sys.path.insert(0, str(PLATFORM))

import discordiabot  # noqa: E402
from discordiabot import changelog  # noqa: E402


def targets() -> dict[Path, str]:
    raw = changelog.load_raw()
    return {
        REPO / "CHANGELOG.md": changelog.render_github_markdown("fr", raw),
        REPO / "CHANGELOG.en.md": changelog.render_github_markdown("en", raw),
        REPO / "docs-site" / "src" / "content" / "docs" / "changelog.md": changelog.render_docs_markdown("fr", raw),
        REPO / "docs-site" / "src" / "content" / "docs" / "en" / "changelog.md": changelog.render_docs_markdown("en", raw),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Synchronise ou contrôle les journaux de versions.")
    parser.add_argument("action", choices=("write", "check"), default="check", nargs="?")
    args = parser.parse_args(argv)

    raw = changelog.load_raw()
    errors = changelog.validate_data(raw, discordiabot.__version__)
    if errors:
        for err in errors:
            print(f"ERREUR releases.json : {err}", file=sys.stderr)
        return 1

    files = targets()
    if args.action == "write":
        for path, content in files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
            print(f"écrit : {path.relative_to(REPO)}")
        return 0

    stale = [path for path, expected in files.items() if not path.exists() or path.read_text(encoding="utf-8") != expected]
    if stale:
        for path in stale:
            print(f"DÉSynchronisé : {path.relative_to(REPO)} (lancer python scripts/changelog.py write)", file=sys.stderr)
        return 1
    print(f"OK : {len(files)} fichiers changelog à jour (v{discordiabot.__version__}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
