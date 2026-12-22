"""Fuseau horaire de l'instance (``TZ_NAME``), commun à tous les calculs par jour, semaine ou heure du module."""
from __future__ import annotations

import os
from zoneinfo import ZoneInfo


def _name() -> str:
    name = (os.getenv("TZ_NAME") or "").strip() or "Europe/Paris"
    try:
        ZoneInfo(name)
    except Exception:  # noqa: BLE001 (nom inconnu : même repli que la configuration)
        return "Europe/Paris"
    return name


#: lu une fois : le module est importé après le chargement de ``.env``
NAME = _name()
TZ = ZoneInfo(NAME)
