"""Prédictions d'avant-partie mesurées : stockage, résultat et précision (fonctions pures + quelques accès base).

Chaque prédiction affichée sur la page « En direct » est conservée dans ``lol_predictions`` (une ligne par partie, mise
à jour tant que la partie n'est pas terminée). Quand la partie terminée est en base (match-v5), le résultat est
enregistré et la prédiction est jugée : « juste » si l'équipe annoncée favorite (> 50 %) a gagné. Une prédiction à
50/50 n'a pas de favori et une partie annulée (remake) n'a pas de vainqueur : ni l'une ni l'autre ne compte.

Aucun appel Riot, aucun puuid : seuls les identifiants de champions de chaque équipe sont conservés.
"""
from __future__ import annotations

from typing import Any, Iterable

from . import winprob
from discordiabot.i18n import _

#: sous ce nombre de parties jugées, la précision n'est qu'indicative (avertissement affiché)
SMALL_SAMPLE = 20
#: tranches de calibration : pourcentage du favori (bornes basse incluse, haute exclue, sauf la dernière)
BINS = ((50, 55), (55, 60), (60, 65))
FORMULA = winprob.PRE_VERSION


def favorite(blue: Any, red: Any) -> str | None:
    """« blue » / « red » (équipe favorite) ou None si 50/50 ou données invalides."""
    try:
        b, r = float(blue), float(red)
    except (TypeError, ValueError):
        return None
    if b > r:
        return "blue"
    if r > b:
        return "red"
    return None


def make_record(game_id: str, pre: dict[str, Any] | None, blue_champs: Iterable[Any], red_champs: Iterable[Any],
                now: float, formula: str = FORMULA) -> dict[str, Any] | None:
    """Ligne à stocker pour une prédiction affichée ; None sans prédiction ou sans identifiant de partie."""
    if not pre or not game_id:
        return None
    try:
        blue, red = int(pre["blue"]), int(pre["red"])
    except (KeyError, TypeError, ValueError):
        return None
    ids = lambda xs: [int(x) for x in xs if isinstance(x, int) and x > 0]  # noqa: E731
    return {"game_id": str(game_id), "blue_pct": blue, "red_pct": red, "known": int(pre.get("known") or 0),
            "total": int(pre.get("total") or 0), "formula": formula, "blue": ids(blue_champs), "red": ids(red_champs),
            "ts": float(now)}


def winner_of(data: dict[str, Any] | None) -> str | None:
    """« blue » / « red » (vainqueur d'une partie match-v5), « remake » (partie annulée) ou None (inconnu)."""
    info = (data or {}).get("info") or {}
    parts = [p for p in info.get("participants") or [] if isinstance(p, dict)]
    if not parts:
        return None
    if any(p.get("gameEndedInEarlySurrender") for p in parts):
        return "remake"
    wins: dict[Any, bool] = {t.get("teamId"): bool(t["win"]) for t in info.get("teams") or []
                             if isinstance(t, dict) and t.get("win") is not None}
    for tid in (100, 200):
        if tid not in wins:
            vals = [p.get("win") for p in parts if p.get("teamId") == tid and p.get("win") is not None]
            if vals:
                wins[tid] = bool(vals[0])
    b, r = wins.get(100), wins.get(200)
    if b is True and r is not True:
        return "blue"
    if r is True and b is not True:
        return "red"
    if b is False and r is None:
        return "red"
    if r is False and b is None:
        return "blue"
    return None


def judge(blue_pct: Any, red_pct: Any, winner: str | None) -> int | None:
    """1 si le favori a gagné, 0 s'il a perdu, None sans favori, sans vainqueur ou en cas de remake."""
    fav = favorite(blue_pct, red_pct)
    if fav is None or winner not in ("blue", "red"):
        return None
    return 1 if fav == winner else 0


def _fav_pct(row: dict[str, Any]) -> float:
    return float(max(row.get("blue_pct") or 0, row.get("red_pct") or 0))


def accuracy(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Précision mesurée sur les prédictions JUGÉES (``correct`` 0 ou 1).

    ``n`` parties jugées, ``correct`` justes, ``pct`` (% entier, None sans partie), ``small`` (n < 20), ``bins`` :
    une entrée par tranche de pourcentage du favori (50-55, 55-60, 60-65 ; la dernière inclut 65) avec ``n``,
    ``correct``, ``observed`` (% de victoires du favori) et ``expected`` (moyenne des pourcentages annoncés),
    ``recorded`` (prédictions enregistrées, jugées ou non), ``pending`` (prédictions pas encore jugées), ``skipped`` (50/50 ou remake, non comptés)."""
    judged, pending, skipped = [], 0, 0
    for r in rows:
        if r.get("correct") in (0, 1):
            judged.append(r)
        elif r.get("resolved_at"):
            skipped += 1
        else:
            pending += 1
    n = len(judged)
    ok = sum(1 for r in judged if r["correct"] == 1)
    bins = []
    for i, (lo, hi) in enumerate(BINS):
        last = i == len(BINS) - 1
        sel = [r for r in judged if lo <= _fav_pct(r) < hi or (last and _fav_pct(r) == hi)]
        good = sum(1 for r in sel if r["correct"] == 1)
        bins.append({"lo": lo, "hi": hi, "label": f"{lo}-{hi} %", "n": len(sel), "correct": good,
                     "observed": round(100 * good / len(sel)) if sel else None,
                     "expected": round(sum(_fav_pct(r) for r in sel) / len(sel), 1) if sel else None,
                     "small": len(sel) < 5})
    return {"recorded": n + pending + skipped, "n": n, "correct": ok, "pct": round(100 * ok / n) if n else None, "small": n < SMALL_SAMPLE,
            "min": SMALL_SAMPLE, "bins": bins, "pending": pending, "skipped": skipped,
            "formulas": sorted({str(r.get("formula") or "") for r in judged if r.get("formula")})}


# --- accès base (jamais d'exception vers l'appelant) -----------------------------------------------------------------
async def record_live(repo: Any, snap: dict[str, Any], pre: dict[str, Any] | None, now: float) -> None:
    """Stocke / met à jour la prédiction affichée pour une partie en cours (instantané du suivi)."""
    try:
        pl = snap.get("pl") or []
        rec = make_record(snap.get("id") or "", pre, [p.get("c") for p in pl if p.get("t") == 100],
                          [p.get("c") for p in pl if p.get("t") == 200], now)
        if rec:
            await repo.pred_upsert(rec)
    except Exception:  # noqa: BLE001 — une mesure ne doit jamais casser la page
        pass


async def resolve_pending(repo: Any, now: float) -> int:
    """Juge les prédictions dont la partie terminée est en base ; renvoie le nombre de lignes mises à jour."""
    done = 0
    try:
        for row in await repo.pred_pending():
            data = await repo.get_match(row["game_id"])
            winner = winner_of(data) if data else None
            if winner is None:
                continue
            await repo.pred_resolve(row["game_id"], winner, judge(row["blue_pct"], row["red_pct"], winner), now)
            done += 1
    except Exception:  # noqa: BLE001
        pass
    return done


def status_line(acc: dict[str, Any]) -> str:
    """Phrase d'état « X prédictions enregistrées, Y jugées » (+ précision quand il y en a une)."""
    rec, n = int(acc.get("recorded") or 0), int(acc.get("n") or 0)
    txt = _("%(rec)s prédiction%(v)s enregistrée%(v)s, %(n)s jugée%(v_2)s", rec=rec, v='s' if rec > 1 else '', n=n, v_2='s' if n > 1 else '')
    if acc.get("pct") is not None:
        txt += _(", précision %(pct)s %%", pct=acc['pct']) + (_(" (échantillon petit)") if acc.get("small") else "")
    return txt


async def report(repo: Any, now: float) -> dict[str, Any]:
    """Précision à afficher dans Stats (résout d'abord les parties terminées)."""
    await resolve_pending(repo, now)
    try:
        rows = await repo.pred_rows()
    except Exception:  # noqa: BLE001
        rows = []
    return accuracy(rows)
