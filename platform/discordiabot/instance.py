"""Valeurs propres à une instance (IDs de salons/rôles Discord) lues hors dépôt.

Source, par ordre de priorité : variable d'environnement ``INSTANCE_<CLE>`` puis fichier JSON
``platform/instance.json`` (chemin modifiable via ``INSTANCE_FILE``). Fichier absent ou clé absente = valeur
vide : le module concerné reste simplement non configuré (rien n'est codé en dur dans le dépôt).
Ces valeurs ne servent que de défauts initiaux ; la configuration enregistrée depuis le tableau de bord prime.
"""
from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent


@lru_cache(maxsize=1)
def _data() -> dict[str, Any]:
    path = Path(os.getenv("INSTANCE_FILE") or str(ROOT / "instance.json"))
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _get(key: str) -> Any:
    env = os.getenv(f"INSTANCE_{key}")
    return env if env is not None else _data().get(key)


def instance_id(key: str) -> str:
    """Identifiant Discord (salon, rôle, catégorie) sous forme de chaîne ; vide si absent ou invalide."""
    value = _get(key)
    text = str(value).strip() if value is not None else ""
    return text if text.isdigit() else ""


def instance_ids(key: str) -> list[str]:
    """Liste d'identifiants Discord (JSON : liste ; variable d'environnement : séparés par des virgules)."""
    value = _get(key)
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, (list, tuple)):
        return []
    out = [str(v).strip() for v in value]
    return [v for v in out if v.isdigit()]
