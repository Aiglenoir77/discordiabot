"""Logique pure du module polls (aucun appel Discord ni base) : options, votes, barres de résultats."""
from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from typing import Any

from discordiabot.i18n import _, lazy_gettext, localize_number, ngettext
from discordiabot.modules.giveaways.logic import UTC, parse_utc, to_iso, unix  # noqa: F401 (réexportés)
from discordiabot.modules.moderation.logic import DurationError, parse_duration  # noqa: F401
from discordiabot.modules.rolemenus.logic import parse_emoji

MIN_OPTIONS = 2
MAX_OPTIONS = 10
MAX_QUESTION = 256
MAX_LABEL = 80
MAX_DURATION_SECONDS = 30 * 86400
BAR_WIDTH = 12

STATUS_LABELS = {"running": lazy_gettext("En cours"), "ended": lazy_gettext("Terminé")}


# --- options --------------------------------------------------------------------------------------
def parse_option(text: str) -> dict[str, str]:
    """« 🍕 Pizza » → {"emoji": "🍕", "label": "Pizza"} ; sans emoji en tête → emoji vide."""
    raw = (text or "").strip()
    first, _, rest = raw.partition(" ")
    if rest.strip() and parse_emoji(first) is not None:
        return {"emoji": first, "label": rest.strip()}
    if parse_emoji(raw) is not None:  # emoji seul
        return {"emoji": raw, "label": ""}
    return {"emoji": "", "label": raw}


def parse_options_text(text: str, sep: str | None = None) -> list[dict[str, str]]:
    """Options séparées par « | » (Discord) ou une par ligne (web, ``sep=None``)."""
    parts = (text or "").split(sep) if sep else (text or "").splitlines()
    return [parse_option(p) for p in parts if p.strip()]


def validate_poll(question: str, options: Sequence[dict[str, str]]) -> list[str]:
    errors = []
    q = (question or "").strip()
    if not q:
        errors.append(_("La question est obligatoire."))
    elif len(q) > MAX_QUESTION:
        errors.append(_("La question dépasse %(max)s caractères.", max=MAX_QUESTION))
    if len(options) < MIN_OPTIONS:
        errors.append(_("Il faut au moins %(min)s options.", min=MIN_OPTIONS))
    elif len(options) > MAX_OPTIONS:
        errors.append(_("Trop d'options : %(n)s (maximum %(max)s).", n=len(options), max=MAX_OPTIONS))
    seen = set()
    for i, opt in enumerate(options, start=1):
        label = opt.get("label", "")
        if not label and not opt.get("emoji"):
            errors.append(_("Option %(i)s : vide.", i=i))
        if len(label) > MAX_LABEL:
            errors.append(_("Option %(i)s : le libellé dépasse %(max)s caractères.", i=i, max=MAX_LABEL))
        key = (opt.get("emoji", ""), label.lower())
        if key in seen:
            errors.append(_("Option %(i)s : en double.", i=i))
        seen.add(key)
    return errors


def load_options(value: Any) -> list[dict[str, str]]:
    if isinstance(value, str):
        try:
            value = json.loads(value or "[]")
        except ValueError:
            return []
    return [{"emoji": str(o.get("emoji") or ""), "label": str(o.get("label") or "")}
            for o in (value or []) if isinstance(o, dict)]


def option_text(opt: dict[str, str], index: int) -> str:
    text = " ".join(p for p in (opt.get("emoji", ""), opt.get("label", "")) if p)
    return text or _("Option %(n)s", n=index + 1)


# --- votes ----------------------------------------------------------------------------------------
def apply_vote(current: Iterable[int], index: int, multiple: bool) -> tuple[set[int], str]:
    """Nouveau choix du votant après un clic sur ``index`` : (ensemble d'options, action).

    action ∈ {"added", "removed", "replaced"}. Choix unique : recliquer retire, autre option remplace.
    Choix multiple : chaque clic bascule l'option."""
    cur = set(current)
    if index in cur:
        cur.discard(index)
        return cur, "removed"
    if multiple:
        cur.add(index)
        return cur, "added"
    action = "replaced" if cur else "added"
    return {index}, action


def tally(votes: Iterable[dict[str, Any] | tuple[Any, int]], n_options: int) -> tuple[list[int], int]:
    """(nombre de votes par option, nombre de votants distincts)."""
    counts = [0] * n_options
    voters = set()
    for v in votes:
        user_id, idx = (v["user_id"], v["option_index"]) if isinstance(v, dict) else v
        if 0 <= int(idx) < n_options:
            counts[int(idx)] += 1
            voters.add(str(user_id))
    return counts, len(voters)


def percentages(counts: Sequence[int]) -> list[float]:
    """Part de chaque option dans le total des votes (0 si aucun vote)."""
    total = sum(counts)
    return [round(100 * c / total, 1) if total else 0.0 for c in counts]


def progress_bar(fraction: float, width: int = BAR_WIDTH) -> str:
    fraction = max(0.0, min(1.0, fraction))
    filled = int(round(fraction * width))
    return "█" * filled + "░" * (width - filled)


def format_pct(p: float) -> str:
    return (f"{p:.0f}" if float(p).is_integer() else localize_number(f"{p:.1f}")) + " %"


def results_lines(options: Sequence[dict[str, str]], counts: Sequence[int], *, show: bool = True,
                  highlight_winner: bool = False) -> list[str]:
    """Une ligne par option, avec barre et pourcentage si ``show``."""
    pcts = percentages(counts)
    top = max(counts) if counts and highlight_winner and sum(counts) else None
    lines = []
    for i, opt in enumerate(options):
        name = option_text(opt, i)
        if top is not None and counts[i] == top:
            name = f"🏆 **{name}**"
        else:
            name = f"**{name}**"
        if show:
            c = counts[i] if i < len(counts) else 0
            votes_text = ngettext("%(n)s vote", "%(n)s votes", c)
            lines.append(f"{name}\n`{progress_bar(pcts[i] / 100)}` {format_pct(pcts[i])} ({votes_text})")
        else:
            lines.append(name)
    return lines


def winners(options: Sequence[dict[str, str]], counts: Sequence[int]) -> list[str]:
    if not counts or not sum(counts):
        return []
    top = max(counts)
    return [option_text(o, i) for i, o in enumerate(options) if counts[i] == top]


def vote_message(action: str, options: Sequence[dict[str, str]], choice: set[int], index: int,
                 live: bool) -> str:
    name = option_text(options[index], index)
    if action == "removed":
        text = _("➖ Vote retiré pour « %(name)s ».", name=name)
    elif action == "replaced":
        text = _("🔄 Vote modifié : tu as maintenant choisi « %(name)s ».", name=name)
    else:
        text = _("✅ Vote enregistré pour « %(name)s ».", name=name)
    if len(choice) > 1:
        text += _("\nTes choix : ") + ", ".join(f"« {option_text(options[i], i)} »" for i in sorted(choice))
    if not live:
        text += _("\n🙈 Les résultats seront visibles à la fin du sondage.")
    return text
