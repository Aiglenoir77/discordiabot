#!/usr/bin/env python3
"""Garde anti-fuite : échoue si un fichier public contient des données propres à une instance.

Tous les fichiers versionnés sont contrôlés ; si ``.public-files`` existe (dépôt privé), seulement ceux qu'il liste.
Cherche des identifiants Discord réels (17 à 19 chiffres hors valeurs factices connues), des marques/pseudos
et des adresses d'instance. Utilisé par ``tests/test_leak_guard.py`` (donc par la CI) ; exécutable seul :
``python scripts/check_instance_leaks.py``. Les motifs de marque sont écrits en deux morceaux pour que ce
fichier ne contienne pas lui-même les termes recherchés.
"""
from __future__ import annotations

import re
import subprocess
import sys
from fnmatch import fnmatchcase
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ID_RE = re.compile(r"(?<![0-9])[0-9]{17,19}(?![0-9])")
#: ids factices : séquences de test classiques et plages réservées aux fixtures anonymisées
FAKE_ID_RE = re.compile(r"^(?:1234567890123456\d\d|(\d)\1{16,18}|1[0-9]00000000000000\d{3}|100000000000000\d{3}|800000000000\d+|1500000000000\d+)$")
BANNED = [
    re.compile("redd" + "ington", re.I),
    re.compile("redd" + "coin", re.I),
    re.compile("mille" + "inna", re.I),
    re.compile("eagle" + "black", re.I),
    re.compile("butti" + "fant", re.I),
    re.compile("claude" + "01", re.I),
    re.compile(r"\b10\.91\.\d+\.\d+\b"),
    re.compile(r"/opt/disc" + r"ord(?![a-z])"),
]
#: adresse volontairement publique : la mesure d'audience du site, citée dans sa page de confidentialité
PUBLIC_HOST = "matomo.eagle" + "black.fr"
SKIP = {"platform/scripts/check_instance_leaks.py", "platform/tests/test_leak_guard.py"}
BINARY = {".png", ".webp", ".ttf", ".woff2", ".ico"}


def is_public(path: str, rules: list[str]) -> bool:
    def match(rule: str) -> bool:
        return path.startswith(rule) if rule.endswith("/") else fnmatchcase(path, rule) and path.count("/") == rule.count("/")

    return any(match(r) for r in rules if r[0] != "!") and not any(match(r[1:]) for r in rules if r[0] == "!")


def tracked_files() -> list[str]:
    """Fichiers versionnés publics."""
    out = subprocess.run(["git", "ls-files", "-z"], cwd=REPO, capture_output=True, text=True, check=True).stdout
    files = [p for p in out.split("\0") if p]
    listing = REPO / ".public-files"
    if not listing.exists():
        return files
    rules = [r for r in listing.read_text(encoding="utf-8").splitlines() if r and r[0] != "#"]
    return [p for p in files if is_public(p, rules)]


def scan_text(text: str) -> list[str]:
    problems = []
    text = text.replace(PUBLIC_HOST, "")
    for m in ID_RE.finditer(text):
        if not FAKE_ID_RE.match(m.group(0)):
            problems.append("id Discord réel ?")
    for rx in BANNED:
        if rx.search(text):
            problems.append(f"motif interdit /{rx.pattern}/")
    return problems


def scan() -> list[str]:
    report = []
    for rel in tracked_files():
        path = REPO / rel
        if rel in SKIP or path.suffix in BINARY or not path.exists():
            continue
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except UnicodeDecodeError:
            report.append(f"{rel}: fichier binaire inattendu")
            continue
        for no, line in enumerate(lines, 1):
            for problem in scan_text(line):
                report.append(f"{rel}:{no}: {problem}")
    return report


if __name__ == "__main__":
    found = scan()
    for item in found:
        print(item)
    print(f"{len(found)} problème(s)" if found else "OK : aucune donnée d'instance détectée")
    sys.exit(1 if found else 0)
