"""Chargement, validation et mise en forme du journal des versions (``releases.json``)."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
RELEASES_FILE = HERE / "releases.json"
SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

KINDS = {
    "major": {"fr": "Majeure", "en": "Major"},
    "minor": {"fr": "Mineure", "en": "Minor"},
    "patch": {"fr": "Sous-mineure", "en": "Patch"},
}
CATEGORIES = {
    "added": {"fr": "Ajouté", "en": "Added"},
    "changed": {"fr": "Modifié", "en": "Changed"},
    "fixed": {"fr": "Corrigé", "en": "Fixed"},
    "security": {"fr": "Sécurité & Technique", "en": "Security & Infrastructure"},
}
SCOPES = {
    "platform": {"fr": "Tableau de bord", "en": "Dashboard"},
    "bot": {"fr": "Bot Discord", "en": "Discord Bot"},
    "lol": {"fr": "League of Legends", "en": "League of Legends"},
    "infra": {"fr": "Sécurité & Infra", "en": "Security & Infra"},
}
CATEGORY_ORDER = ("added", "changed", "fixed", "security")


def _pick(text_map: dict[str, str] | str, lang: str) -> str:
    if isinstance(text_map, str):
        return text_map
    return text_map.get(lang) or text_map.get("fr") or next(iter(text_map.values()), "")


def expected_kind(version: str) -> str:
    """Déduit le type SemVer (major, minor, patch) d'une version X.Y.Z."""
    m = SEMVER_RE.match(version)
    if not m:
        raise ValueError(f"Version SemVer invalide : {version!r}")
    major, minor, patch = (int(x) for x in m.groups())
    if patch > 0:
        return "patch"
    if minor > 0:
        return "minor"
    if major >= 1:
        return "major"
    return "minor"


def _semver_tuple(version: str) -> tuple[int, int, int]:
    m = SEMVER_RE.match(version)
    if not m:
        raise ValueError(f"Version SemVer invalide : {version!r}")
    return tuple(int(x) for x in m.groups())  # type: ignore[return-value]


def validate_data(data: dict[str, Any], core_version: str | None = None) -> list[str]:
    """Contrôle la cohérence SemVer, les traductions fr/en et l'ordre chronologique."""
    errors: list[str] = []
    releases = data.get("releases") or []
    if not releases:
        return ["Aucune version publiée dans releases.json."]
    seen: set[str] = set()
    prev_tuple: tuple[int, int, int] | None = None
    for idx, rel in enumerate(releases):
        ver = str(rel.get("version", ""))
        if ver in seen:
            errors.append(f"Version en double : {ver}")
        seen.add(ver)
        try:
            vt = _semver_tuple(ver)
            if prev_tuple is not None and vt >= prev_tuple:
                errors.append(f"Ordre SemVer invalide : {ver} doit être inférieur à la version précédente.")
            prev_tuple = vt
            if rel.get("kind") != expected_kind(ver):
                errors.append(f"{ver} : kind={rel.get('kind')!r} attendu={expected_kind(ver)!r}")
        except ValueError as exc:
            errors.append(str(exc))
        if not DATE_RE.match(str(rel.get("date", ""))):
            errors.append(f"{ver or idx} : date invalide ({rel.get('date')!r})")
        for field in ("title", "summary"):
            val = rel.get(field) or {}
            if not val.get("fr") or not val.get("en"):
                errors.append(f"{ver}.{field} : traduction fr/en manquante")
        for e_idx, entry in enumerate(rel.get("entries") or []):
            if entry.get("category") not in CATEGORIES:
                errors.append(f"{ver}.entries[{e_idx}] : catégorie invalide")
            if entry.get("scope") not in SCOPES:
                errors.append(f"{ver}.entries[{e_idx}] : portée invalide")
            for field in ("label", "detail"):
                val = entry.get(field) or {}
                if not val.get("fr") or not val.get("en"):
                    errors.append(f"{ver}.entries[{e_idx}].{field} : traduction fr/en manquante")
    if core_version and releases[0].get("version") != core_version:
        errors.append(f"__version__ ({core_version}) diffère de la dernière version ({releases[0].get('version')})")
    return errors


@lru_cache(maxsize=1)
def load_raw() -> dict[str, Any]:
    return json.loads(RELEASES_FILE.read_text(encoding="utf-8"))


def _localize_release(rel: dict[str, Any], lang: str, *, scope: str | None = None,
                      public_lol_only: bool = False) -> dict[str, Any] | None:
    entries = []
    for entry in rel.get("entries") or []:
        if public_lol_only and not entry.get("public_lol"):
            continue
        if scope and entry.get("scope") != scope:
            continue
        entries.append({
            "category": entry["category"],
            "category_label": _pick(CATEGORIES[entry["category"]], lang),
            "scope": entry["scope"],
            "scope_label": _pick(SCOPES[entry["scope"]], lang),
            "public_lol": bool(entry.get("public_lol")),
            "label": _pick(entry["label"], lang),
            "detail": _pick(entry["detail"], lang),
        })
    if not entries and (scope or public_lol_only):
        return None
    grouped = []
    for cat in CATEGORY_ORDER:
        items = [e for e in entries if e["category"] == cat]
        if items:
            grouped.append({"category": cat, "label": _pick(CATEGORIES[cat], lang), "entries": items})
    return {
        "version": rel["version"],
        "anchor": f"v{rel['version'].replace('.', '-')}",
        "kind": rel["kind"],
        "kind_label": _pick(KINDS[rel["kind"]], lang),
        "date": rel["date"],
        "title": _pick(rel["title"], lang),
        "summary": _pick(rel["summary"], lang),
        "entries": entries,
        "groups": grouped,
    }


def releases_view(lang: str = "fr", *, kind: str | None = None, scope: str | None = None,
                  public_lol_only: bool = False) -> dict[str, Any]:
    """Données prêtes pour les gabarits web (tableau de bord, site LoL et page publique)."""
    code = "en" if str(lang).startswith("en") else "fr"
    raw = load_raw()
    out: list[dict[str, Any]] = []
    for rel in raw.get("releases") or []:
        if kind and rel.get("kind") != kind:
            continue
        item = _localize_release(rel, code, scope=scope, public_lol_only=public_lol_only)
        if item is not None:
            out.append(item)
    latest = raw["releases"][0]["version"] if raw.get("releases") else ""
    return {
        "latest": latest,
        "releases": out,
        "kinds": [(k, _pick(v, code)) for k, v in KINDS.items()],
        "scopes": [(k, _pick(v, code)) for k, v in SCOPES.items()],
        "repository": raw.get("repository", ""),
        "docs_url": raw.get("docs_url", ""),
    }


def _gh_anchor(version: str, date: str) -> str:
    return f"#{version.replace('.', '')}---{date}"


def render_github_markdown(lang: str = "fr", data: dict[str, Any] | None = None) -> str:
    """Génère CHANGELOG.md (fr) ou CHANGELOG.en.md (en) optimisé pour GitHub."""
    code = "en" if str(lang).startswith("en") else "fr"
    raw = data or load_raw()
    repo = raw.get("repository", "https://github.com/Aiglenoir77/discordiabot")
    docs = raw.get("docs_url", "https://aiglenoir77.github.io/discordiabot/")
    lines: list[str] = []
    if code == "fr":
        lines.extend([
            "# Journal des versions (Changelog)",
            "",
            f"> **Langue :** Français · [English](CHANGELOG.en.md) · **Documentation :** [Version web]({docs}changelog/)",
            "",
            "Suivi structuré selon *Keep a Changelog* et le versionnage sémantique (**SemVer**) :",
            "- **Majeure (`X.0.0`)** : refonte, nouveau socle ou évolution structurante du contrat.",
            "- **Mineure (`X.Y.0`)** : nouvelles fonctionnalités rétrocompatibles (tableau de bord, bot, LoL).",
            "- **Sous-mineure / Correctif (`X.Y.Z`)** : corrections, ajustements d'ergonomie, sécurité et maintenance.",
            "",
            "## Sommaire des versions",
            "",
            "| Version | Date | Type | Résumé |",
            "|---|---|---|---|",
        ])
    else:
        lines.extend([
            "# Changelog",
            "",
            f"> **Language:** [Français](CHANGELOG.md) · English · **Documentation:** [Web version]({docs}en/changelog/)",
            "",
            "Structured release history following *Keep a Changelog* and Semantic Versioning (**SemVer**):",
            "- **Major (`X.0.0`)**: major foundation milestone or breaking architecture change.",
            "- **Minor (`X.Y.0`)**: backwards-compatible new features (dashboard, bot, LoL).",
            "- **Patch (`X.Y.Z`)**: bug fixes, UI polish, security, and dependency maintenance.",
            "",
            "## Release summary",
            "",
            "| Version | Date | Type | Summary |",
            "|---|---|---|---|",
        ])

    releases = raw.get("releases") or []
    for rel in releases:
        ver, dt = rel["version"], rel["date"]
        kind = _pick(KINDS[rel["kind"]], code)
        title = _pick(rel["title"], code)
        lines.append(f"| [`v{ver}`]({_gh_anchor(ver, dt)}) | {dt} | {kind} | {title} |")

    unrel = raw.get("unreleased") or {}
    unrel_entries = unrel.get("entries") or []
    if unrel_entries:
        lines.extend(["", "## [Non publié]" if code == "fr" else "## [Unreleased]", ""])
        if (unrel.get("summary") or {}).get(code):
            lines.extend([f"> {unrel['summary'][code]}", ""])
        for cat in CATEGORY_ORDER:
            items = [e for e in unrel_entries if e["category"] == cat]
            if not items:
                continue
            lines.extend([f"### {_pick(CATEGORIES[cat], code)}", ""])
            for e in items:
                sc = _pick(SCOPES[e["scope"]], code)
                lines.append(f"- **[{sc}] {_pick(e['label'], code)} :** {_pick(e['detail'], code)}")
            lines.append("")

    for rel in releases:
        loc = _localize_release(rel, code)
        assert loc is not None
        lines.extend([
            "",
            f"## [{loc['version']}] - {loc['date']}",
            "",
            f"> **{loc['kind_label']} : {loc['title']}**  ",
            f"> {loc['summary']}",
            "",
        ])
        for grp in loc["groups"]:
            lines.extend([f"### {grp['label']}", ""])
            for item in grp["entries"]:
                sep = " :" if code == "fr" else ":"
                lines.append(f"- **[{item['scope_label']}] {item['label']}{sep}** {item['detail']}")
            lines.append("")

    if releases:
        lines.append("")
        for idx, rel in enumerate(releases):
            ver = rel["version"]
            if idx + 1 < len(releases):
                prev_ver = releases[idx + 1]["version"]
                lines.append(f"[{ver}]: {repo}/compare/v{prev_ver}...v{ver}")
            else:
                lines.append(f"[{ver}]: {repo}/releases/tag/v{ver}")
    return "\n".join(lines).rstrip() + "\n"


def render_docs_markdown(lang: str = "fr", data: dict[str, Any] | None = None) -> str:
    """Génère docs-site/fr/changelog.md ou docs-site/en/changelog.md pour Zensical."""
    code = "en" if str(lang).startswith("en") else "fr"
    raw = data or load_raw()
    releases = raw.get("releases") or []
    lines: list[str] = []
    if code == "fr":
        lines.extend([
            "---",
            "title: Nouveautés (Changelog)",
            "description: Historique détaillé des versions majeures, mineures et sous-mineures de DiscordiaBot.",
            "---",
            "",
            "# Journal des versions",
            "",
            "DiscordiaBot suit le versionnage sémantique (**SemVer**) : **Majeure** (`X.0.0`), **Mineure** (`X.Y.0`) et **Sous-mineure** (`X.Y.Z`).",
            "",
            "| Version | Date | Type | Titre |",
            "|---|---|---|---|",
        ])
    else:
        lines.extend([
            "---",
            "title: Changelog",
            "description: Detailed history of major, minor, and patch releases of DiscordiaBot.",
            "---",
            "",
            "# Changelog",
            "",
            "DiscordiaBot follows Semantic Versioning (**SemVer**): **Major** (`X.0.0`), **Minor** (`X.Y.0`), and **Patch** (`X.Y.Z`).",
            "",
            "| Version | Date | Type | Title |",
            "|---|---|---|---|",
        ])

    for rel in releases:
        ver, dt = rel["version"], rel["date"]
        kind = _pick(KINDS[rel["kind"]], code)
        title = _pick(rel["title"], code)
        lines.append(f"| [`v{ver}`](#v{ver.replace('.', '-')}) | {dt} | {kind} | {title} |")

    for rel in releases:
        loc = _localize_release(rel, code)
        assert loc is not None
        lines.extend([
            "",
            f"## v{loc['version']} · {loc['date']} {{#v{loc['version'].replace('.', '-')}}}",
            "",
            f'!!! info "{loc["kind_label"]} : {loc["title"]}"',
            f"    {loc['summary']}",
            "",
        ])
        for grp in loc["groups"]:
            lines.extend([f"### {grp['label']}", ""])
            for item in grp["entries"]:
                sep = " :" if code == "fr" else ":"
                lines.append(f"- **[{item['scope_label']}] {item['label']}{sep}** {item['detail']}")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"
