"""Icônes au trait du tableau de bord, dessinées en 24 × 24 et insérées dans la page (aucune dépendance externe).

Un module choisit la sienne avec ``glyph = "<nom>"`` ; sans ``glyph`` connu, son emoji ``icon`` est affiché.
"""
from __future__ import annotations

from typing import Any

from markupsafe import Markup, escape

ICONS: dict[str, str] = {
    "bolt": "M13 3 5 14h6l-1 7 8-11h-6z",
    "home": "M4 11 12 4l8 7v8a1 1 0 0 1-1 1h-4v-6H9v6H5a1 1 0 0 1-1-1z",
    "pad": "M7 8h10a4 4 0 0 1 4 4l.5 4a2.3 2.3 0 0 1-4.2 1.4L15.5 15h-7l-1.8 2.4A2.3 2.3 0 0 1 2.5 16L3 12a4 4 0 0 1 4-4zM8 10.5v3M6.5 12h3M16 11.5h.01",
    "plus": "M12 5v14M5 12h14",
    "shield": "M12 3 5 6v5c0 4.5 3 8 7 10 4-2 7-5.5 7-10V6z",
    "filter": "M4 6h16M7 12h10M10 18h4",
    "star": "m12 4 2.4 5 5.6.7-4 3.9 1 5.4-5-2.7L7 19l1-5.4-4-3.9 5.6-.7z",
    "cake": "M5 20v-7h14v7zM5 16c2 1.5 3 1.5 4.7 0 1.6 1.5 3 1.5 4.6 0 1.7 1.5 2.7 1.5 4.7 0M12 13V9M12 6V4",
    "gift": "M4 9h16v4H4zM6 13v7h12v-7M12 9v11M12 9C9 9 7.5 7.5 8 6s3-1.5 4 3c1-4.5 3.5-4.5 4-3s-1 3-4 3z",
    "clock": "M12 7.5V12l3 2M12 3.5a8.5 8.5 0 1 0 0 17 8.5 8.5 0 0 0 0-17z",
    "bell": "M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15zM10 21h4",
    "calendar": "M5 6h14v14H5zM5 10h14M9 4v4M15 4v4",
    "ticket": "M4 7h16v3.5a1.5 1.5 0 0 0 0 3V17H4v-3.5a1.5 1.5 0 0 0 0-3zM14 7v10",
    "chart": "M5 20V11M12 20V4M19 20v-6",
    "sliders": "M4 8h9M17 8h3M4 16h3M11 16h9M15 6v4M9 14v4",
    "puzzle": "M5 9h4a2 2 0 1 1 4 0h4v4a2 2 0 1 1 0 4v3H5z",
    "lock": "M6 11h12v9H6zM9 11V8a3 3 0 0 1 6 0v3",
    "door": "M13 4h6v16h-6M4 12h10M11 9l3 3-3 3",
    "check": "m5 12.5 4.5 4.5L19 7.5",
    "menu": "M4 7h16M4 12h16M4 17h16",
    "hash": "M9 4 7 20M17 4l-2 16M4 9h16M3.5 15h16",
    "book": "M5 5a2 2 0 0 1 2-2h12v15H7a2 2 0 0 0-2 2zM5 20a2 2 0 0 0 2 1h12v-3M9 7h6M9 11h6",
    "user-plus": "M10 4.5a3.5 3.5 0 1 1 0 7 3.5 3.5 0 0 1 0-7zM3.5 20a6.5 6.5 0 0 1 13 0M19 8v6M16 11h6",
    "list": "M9 6h11M9 12h11M9 18h11M4.5 6h.01M4.5 12h.01M4.5 18h.01",
    "coin": "M12 3.5a8.5 8.5 0 1 0 0 17 8.5 8.5 0 0 0 0-17zM12 7.5 15.5 12 12 16.5 8.5 12z",
    "tag": "M4 4h8l8 8-8 8-8-8zM8 8h.01",
    "poll": "M4 5h10v3H4zM4 10.5h16v3H4zM4 16h7v3H4z",
    "terminal": "M4 5h16v14H4zM8 10l2.5 2L8 14M13 15h3",
    "layout": "M4 5h16v14H4zM8 5v14M11.5 9.5h5M11.5 13h5",
    "search": "M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13zM15.5 15.5 20 20",
    "inbox": "M4 13 6.5 5h11L20 13v6H4zM4 13h4.5l1.5 2.5h4l1.5-2.5H20",
    "trophy": "M8 4h8v6a4 4 0 0 1-8 0zM8 6H4.5c0 3 1.2 4.5 3.7 5M16 6h3.5c0 3-1.2 4.5-3.7 5M12 14v5M8.5 20h7",
    "users": "M9 5a3.2 3.2 0 1 1 0 6.4A3.2 3.2 0 0 1 9 5zM3 19a6 6 0 0 1 12 0M16 5.3a3.2 3.2 0 0 1 0 5.8M17.5 13.6A6 6 0 0 1 21 19",
    "cart": "M3 5h2.5l2 10h10L20 8H6.2M9 19h.01M16 19h.01",
    "receipt": "M6 4h12v16l-2-1.5-2 1.5-2-1.5-2 1.5-2-1.5L6 20zM9 9h6M9 13h6",
    "send": "M20 4 4 11l6 2.5L12.5 20zM20 4 10 13.5",
    "flag": "M6 21V4M6 5h11l-2 3.5 2 3.5H6",
    "globe": "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM3.6 9h16.8M3.6 15h16.8M12 3a13 13 0 0 1 0 18M12 3a13 13 0 0 0 0 18",
    "target": "M12 3.5a8.5 8.5 0 1 0 0 17 8.5 8.5 0 0 0 0-17zM12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 12h.01",
    "radio": "M4 10h16v10H4zM7 10l10-5M8.5 13a2 2 0 1 0 0 4 2 2 0 0 0 0-4zM14 14h3M14 17h3",
    "disc": "M12 3.5a8.5 8.5 0 1 0 0 17 8.5 8.5 0 0 0 0-17zM12 9.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z",
    "speaker": "M5 10v4h3l5 4V6l-5 4zM16.5 9a4 4 0 0 1 0 6M19 6.5a8 8 0 0 1 0 11",
    "music": "M9 18V6l10-2v12M9 18a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0zM19 16a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0z",
}


def icon(name: str) -> Markup:
    """SVG décoratif : le texte voisin (ou un ``aria-label``) porte le sens."""
    return Markup('<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="{}"/></svg>').format(ICONS[name])


def module_icon(module: Any, glyph: str = "") -> Markup:
    """Icône d'un module (ou ``glyph`` s'il est connu) ; l'emoji ``icon`` sert de repli."""
    for name in (glyph, getattr(module, "glyph", "")):
        if name in ICONS:
            return icon(name)
    return escape(getattr(module, "icon", "") or "")
