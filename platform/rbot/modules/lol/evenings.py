"""Mode soirée : regroupe les parties des membres en « soirées » et en tire un bilan (fonctions pures, sans réseau).

Une soirée est une série de parties jouées par un ou plusieurs membres visibles dans une même plage de jeu : deux
parties consécutives restent dans la même soirée tant que moins de ``GAP`` secondes (90 min) séparent la fin de l'une
du début de la suivante. Le fuseau est Europe/Paris ; une soirée peut déborder minuit (elle porte la date de sa
première partie). Aucun puuid ici : les membres sont désignés par leur identifiant interne (uid), converti en nom ou
en slug par la couche d'affichage.

Entrée : une « partie » par match (``{"match_id", "start", "end", "duration", "queue", "remake", "kind", "win",
"members": [{"uid", "champion", "champion_id", "k", "d", "a", "win", "score", "penta"}]}``), ``kind`` valant None
(un seul membre), "allies" (plusieurs membres dans la même équipe) ou "duel" (équipes adverses).
Les textes (titres, « À retenir ») sont générés par règles, avec des effectifs minimaux et sans conclusion causale.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any, Iterable
from zoneinfo import ZoneInfo
from rbot.i18n import _, lazy_gettext, localize_number

GAP = 90 * 60  # écart maximal (s) entre la fin d'une partie et le début de la suivante
TZ = ZoneInfo("Europe/Paris")
MIN_RULE = 3  # effectif minimal d'un groupe pour qu'une comparaison soit énoncée
TILT = 3  # défaites de suite signalées
DAYS = (lazy_gettext("lundi"), lazy_gettext("mardi"), lazy_gettext("mercredi"), lazy_gettext("jeudi"),
        lazy_gettext("vendredi"), lazy_gettext("samedi"), lazy_gettext("dimanche"))
MONTHS = (lazy_gettext("janvier"), lazy_gettext("février"), lazy_gettext("mars"), lazy_gettext("avril"),
          lazy_gettext("mai"), lazy_gettext("juin"), lazy_gettext("juillet"), lazy_gettext("août"),
          lazy_gettext("septembre"), lazy_gettext("octobre"), lazy_gettext("novembre"), lazy_gettext("décembre"))
MONTHS_SHORT = (lazy_gettext("janv."), lazy_gettext("févr."), lazy_gettext("mars"), lazy_gettext("avr."),
                lazy_gettext("mai"), lazy_gettext("juin"), lazy_gettext("juil."), lazy_gettext("août"),
                lazy_gettext("sept."), lazy_gettext("oct."), lazy_gettext("nov."), lazy_gettext("déc."))


def local(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone(TZ)


def date_label(ts: float) -> str:
    d = local(ts)
    return f"{DAYS[d.weekday()]} {d.day} {MONTHS[d.month - 1]}"


def clock(ts: float) -> str:
    d = local(ts)
    return f"{d.hour} h {d.minute:02d}"


def duration_text(seconds: float) -> str:
    m = max(0, int(round(seconds / 60)))
    return f"{m // 60} h {m % 60:02d}" if m >= 60 else f"{m} min"


def kda_value(k: int, d: int, a: int) -> float:
    return (k + a) / max(d, 1)


def kda_text(k: int, d: int, a: int) -> str:
    return _("parfait") if d == 0 and (k + a) else localize_number(f"{kda_value(k, d, a):.2f}")


# --- regroupement ---------------------------------------------------------------------------------------------
def group_sessions(games: Iterable[dict[str, Any]], gap: float = GAP) -> list[list[dict[str, Any]]]:
    """Parties chronologiques regroupées en soirées (chaque soirée : parties de la plus ancienne à la plus récente).

    Le début d'une partie est comparé à la fin la plus tardive déjà vue dans la soirée (parties qui se chevauchent
    entre membres). Résultat : soirées de la plus récente à la plus ancienne."""
    ordered = sorted(games, key=lambda g: (g["start"], g["match_id"]))
    out: list[list[dict[str, Any]]] = []
    last_end = 0.0
    for g in ordered:
        if out and g["start"] - last_end < gap:
            out[-1].append(g)
            last_end = max(last_end, g["end"])
        else:
            out.append([g])
            last_end = g["end"]
    out.reverse()
    return out


def evening_id(games: list[dict[str, Any]]) -> str:
    """Identifiant stable et opaque : date locale de la première partie + empreinte courte de son identifiant de partie
    (jamais de puuid ni d'identifiant de membre)."""
    first = min(games, key=lambda g: (g["start"], g["match_id"]))
    h = hashlib.sha1(f"soiree|{first['match_id']}".encode()).hexdigest()[:6]
    return f"{local(first['start']).strftime('%Y%m%d')}-{h}"


def valid_id(raw: Any) -> bool:
    s = str(raw or "")
    return len(s) == 15 and s[8] == "-" and s[:8].isdigit() and all(c in "0123456789abcdef" for c in s[9:])


# --- bilan ----------------------------------------------------------------------------------------------------
def _streaks(results: list[str]) -> dict[str, Any]:
    """Séries maximales sur une suite de 'W' / 'L' (autres valeurs : ignorées, sans rompre la série)."""
    best = {"W": (0, 0), "L": (0, 0)}  # (longueur, indice de début)
    cur, cur_n, cur_i = None, 0, 0
    for i, r in enumerate(results):
        if r not in ("W", "L"):
            continue
        if r == cur:
            cur_n += 1
        else:
            cur, cur_n, cur_i = r, 1, i
        if cur_n > best[r][0]:
            best[r] = (cur_n, cur_i)
    return {"win": best["W"][0], "win_from": best["W"][1], "loss": best["L"][0], "loss_from": best["L"][1]}


def _entry(g: dict[str, Any], m: dict[str, Any]) -> dict[str, Any]:
    return {**m, "match_id": g["match_id"], "index": g["index"], "start": g["start"]}


def analyse(games: list[dict[str, Any]], lp: dict[str, Any] | None = None) -> dict[str, Any]:
    """Bilan d'une soirée (parties de la plus ancienne à la plus récente). ``lp`` : {uid: {...}} déjà calculé."""
    games = sorted(games, key=lambda g: (g["start"], g["match_id"]))
    for i, g in enumerate(games, start=1):
        g["index"] = i
    start, end = games[0]["start"], max(g["end"] for g in games)
    uids: dict[str, int] = {}
    for g in games:
        for m in g["members"]:
            uids[m["uid"]] = uids.get(m["uid"], 0) + 1
    members = sorted(uids, key=lambda u: (-uids[u], u))
    played = [g for g in games if not g["remake"]]
    results = []
    for g in games:
        if g["remake"]:
            results.append("R")
        elif g["kind"] == "duel" or g["win"] is None:
            results.append("D")  # duel entre amis : ni victoire ni défaite pour la soirée
        else:
            results.append("W" if g["win"] else "L")
    wins, losses = results.count("W"), results.count("L")
    decided = wins + losses
    entries = [_entry(g, m) for g in played for m in g["members"]]
    k = sum(e["k"] for e in entries)
    d = sum(e["d"] for e in entries)
    a = sum(e["a"] for e in entries)
    streaks = _streaks(results)
    play_secs = sum(g["duration"] for g in games)

    def best(key, pool=None):
        pool = entries if pool is None else pool
        return max(pool, key=key) if pool else None

    kda_best = best(lambda e: (kda_value(e["k"], e["d"], e["a"]), e["k"], -e["index"]))
    kills_best = best(lambda e: (e["k"], kda_value(e["k"], e["d"], e["a"]), -e["index"]))
    deaths_worst = best(lambda e: (e["d"], -e["k"], -e["index"]))
    if kills_best and kills_best["k"] == 0:
        kills_best = None
    if deaths_worst and deaths_worst["d"] == 0:
        deaths_worst = None

    # classement interne : moyenne du score de performance par membre (au moins 2 parties notées si possible)
    per: dict[str, dict[str, Any]] = {}
    for e in entries:
        p = per.setdefault(e["uid"], {"uid": e["uid"], "games": 0, "wins": 0, "k": 0, "d": 0, "a": 0, "scores": [], "mvps": 0})
        p["games"] += 1
        p["k"] += e["k"]
        p["d"] += e["d"]
        p["a"] += e["a"]
        p["wins"] += 1 if e.get("win") else 0
        if e.get("score") is not None:
            p["scores"].append(e["score"])
    for p in per.values():
        p["avg"] = round(sum(p["scores"]) / len(p["scores"]), 1) if p["scores"] else None
        p["kda"] = kda_value(p["k"], p["d"], p["a"])
    ranked = [p for p in per.values() if p["avg"] is not None and len(p["scores"]) >= 2] or [p for p in per.values() if p["avg"] is not None]
    mvp = max(ranked, key=lambda p: (p["avg"], p["kda"], p["uid"])) if len(per) >= 2 and ranked else None
    boulet = None
    if mvp and len(ranked) >= 2:
        low = min(ranked, key=lambda p: (p["avg"], -p["d"], p["uid"]))
        if low["uid"] != mvp["uid"] and mvp["avg"] - low["avg"] >= 8:  # écart minimal, comme le Boulet d'une partie
            boulet = low

    # moment fort : pentakill, sinon meilleur score de performance, sinon plus gros KDA
    moment = None
    if entries:
        top = max(entries, key=lambda e: (e.get("penta", 0), e["score"] if e.get("score") is not None else -1,
                                          kda_value(e["k"], e["d"], e["a"]), e["k"], -e["index"]))
        if top.get("penta"):
            why = "Pentakill"
        elif top.get("score") is not None:
            why = _("Meilleure performance de la soirée (score %(score)s)", score=format(top['score'], ".1f")).replace(".", ",", 1)
        else:
            why = _("Plus gros KDA de la soirée")
        moment = {**top, "why": why}

    tilt = []
    run, from_i = 0, 0
    for i, r in enumerate(results):
        if r == "L":
            if run == 0:
                from_i = i
            run += 1
        elif r in ("W",):
            if run >= TILT:
                tilt.append({"from": from_i + 1, "n": run})
            run = 0
    if run >= TILT:
        tilt.append({"from": from_i + 1, "n": run})

    champs: dict[str, dict[str, Any]] = {}
    for e in entries:
        c = champs.setdefault(str(e.get("champion_id") or e["champion"]), {"champion": e["champion"], "champion_id": e.get("champion_id"), "n": 0, "wins": 0})
        c["n"] += 1
        c["wins"] += 1 if e.get("win") else 0
    queues: dict[str, int] = {}
    for g in played:
        queues[g["queue"]] = queues.get(g["queue"], 0) + 1
    allies = [g for g in played if g["kind"] == "allies"]

    # forme : V - D cumulé après chaque partie (curseur de la courbe)
    form, cur = [], 0
    for r in results:
        cur += 1 if r == "W" else (-1 if r == "L" else 0)
        form.append(cur)

    wr = round(100 * wins / decided) if decided else None
    out = {
        "id": evening_id(games), "start": start, "end": end, "date": date_label(start), "date_end": date_label(end),
        "from": clock(start), "to": clock(end), "span": end - start, "span_text": duration_text(end - start),
        "play_text": duration_text(play_secs), "overnight": local(start).date() != local(end).date(),
        "games": games, "n": len(games), "n_played": len(played), "results": results, "wins": wins, "losses": losses,
        "duels": results.count("D"), "remakes": results.count("R"), "winrate": wr, "members": members,
        "games_by_member": uids, "k": k, "d": d, "a": a, "kda": kda_value(k, d, a), "kda_txt": kda_text(k, d, a),
        "streaks": streaks, "tilt": tilt, "kda_best": kda_best, "kills_best": kills_best, "deaths_worst": deaths_worst,
        "per_member": sorted(per.values(), key=lambda p: (-(p["avg"] if p["avg"] is not None else -1), p["uid"])),
        "mvp": mvp, "boulet": boulet, "moment": moment, "form": form,
        "champions": sorted(champs.values(), key=lambda c: (-c["n"], c["champion"]))[:8],
        "queues": sorted(queues.items(), key=lambda kv: (-kv[1], kv[0])),
        "friends_games": len(allies), "solo_games": len(played) - len(allies) - sum(1 for g in played if g["kind"] == "duel"),
        "lp": lp or {},
    }
    out["titles"] = titles(out)
    out["title"] = out["titles"][0]
    out["notes"] = notes(out)
    return out


# --- titres et « À retenir » (règles, vocabulaire non causal) ------------------------------------------------------
def titles(ev: dict[str, Any]) -> list[str]:
    n, wr = ev["n_played"], ev["winrate"]
    decided = ev["wins"] + ev["losses"]
    out = []
    if decided >= 4 and wr is not None and wr >= 75:
        out.append(_("Soirée en feu"))
    if decided >= 4 and wr is not None and wr <= 25:
        out.append(_("Soirée de galère"))
    if n >= 6:
        out.append("Marathon")
    if ev["streaks"]["win"] >= 4:
        out.append(_("Série en or"))
    if ev["moment"] and ev["moment"].get("penta"):
        out.append(_("Soirée pentakill"))
    if len(ev["members"]) >= 2 and ev["friends_games"] >= 2:
        out.append(_("Soirée entre amis"))
    if not out:
        out.append(_("Soirée tranquille") if n <= 2 else _("Soirée de jeu"))
    return out


def _pct(w: int, n: int) -> int:
    return round(100 * w / n) if n else 0


def notes(ev: dict[str, Any]) -> list[str]:
    """Phrases « À retenir » : jamais sous l'effectif minimal, vocabulaire corrélatif."""
    out: list[str] = []
    played = [g for g in ev["games"] if not g["remake"] and g["kind"] != "duel" and g["win"] is not None]
    if ev["n_played"] < 4:
        out.append(_("Soirée courte (%(n_played)s partie%(v)s) : trop peu de matchs pour dégager une tendance.", n_played=ev['n_played'], v='s' if ev['n_played'] > 1 else ''))
    allies = [g for g in played if g["kind"] == "allies"]
    solo = [g for g in played if g["kind"] is None]
    if len(allies) >= MIN_RULE and len(solo) >= MIN_RULE:
        wa, ws = _pct(sum(1 for g in allies if g["win"]), len(allies)), _pct(sum(1 for g in solo if g["win"]), len(solo))
        if abs(wa - ws) >= 10:
            out.append(_("Parties entre amis (%(len)s) : %(wa)s %% de victoires, contre %(ws)s %% en solo (%(len_2)s). Les deux vont de pair, sans qu'on puisse en conclure une cause.", len=len(allies), wa=wa, ws=ws, len_2=len(solo)))
    if len(played) >= 6:
        half = len(played) // 2
        a, b = played[:half], played[half:]
        wa, wb = _pct(sum(1 for g in a if g["win"]), len(a)), _pct(sum(1 for g in b if g["win"]), len(b))
        if abs(wa - wb) >= 25:
            out.append(_("Première moitié : %(wa)s %% de victoires (%(len)s parties) ; seconde moitié : %(wb)s %% (%(len_2)s). L'écart est corrélé à l'avancée de la soirée, non attribué à une cause.", wa=wa, len=len(a), wb=wb, len_2=len(b)))
    for t in ev["tilt"]:
        out.append(_("Série de %(n)s défaites de suite à partir de la partie %(v_from)s : un enchaînement à surveiller, pas une explication.", n=t['n'], v_from=t['from']))
    if ev["streaks"]["win"] >= 3:
        out.append(_("Meilleure série : %(win)s victoires de suite à partir de la partie %(v)s.", win=ev['streaks']['win'], v=ev['streaks']['win_from'] + 1))
    if ev["mvp"]:
        out.append(_("Le classement interne s'appuie sur le score de performance moyen de chaque membre : un repère, pas un verdict."))
    if ev["lp"]:
        out.append(_("Les points de ligue viennent de relevés quotidiens : la variation couvre la période entre deux relevés, pas la seule soirée."))
    return out


# --- points de ligue (relevés quotidiens) -----------------------------------------------------------------------------
def lp_change(points: list[tuple[str, int, str]], start: float, end: float, other_days: Iterable[str] = ()) -> dict[str, Any] | None:
    """Variation de LP d'un membre autour d'une soirée à partir de relevés quotidiens ``(date ISO, valeur, libellé)``.

    On prend le dernier relevé strictement avant la date locale du début et le premier strictement après celle de la fin ;
    si le membre a joué un autre jour entre les deux (``other_days``), la variation ne dit rien de la soirée : omise."""
    d0, d1 = local(start).date().isoformat(), local(end).date().isoformat()
    before = [p for p in points if p[0] < d0]
    after = [p for p in points if p[0] > d1]
    if not before or not after:
        return None
    b, a = before[-1], after[0]
    for day in other_days:
        if b[0] < day <= a[0] and not (d0 <= day <= d1):
            return None
    return {"from": b[2], "to": a[2], "delta": a[1] - b[1], "d0": b[0], "d1": a[0]}


# --- courbe de forme (SVG) --------------------------------------------------------------------------------------------
def form_svg(form: list[int], results: list[str], width: int = 560, height: int = 150) -> str:
    """Courbe de V - D cumulé : un point par partie, ligne médiane à zéro. Texte alternatif explicite."""
    n = len(form)
    if n < 2:
        return ""
    pad_l, pad_r, pad_t, pad_b = 30, 14, 14, 24
    lo, hi = min(0, min(form)), max(0, max(form))
    if hi == lo:
        hi = lo + 1
    w, h = width - pad_l - pad_r, height - pad_t - pad_b

    def xy(i: int, v: int) -> tuple[float, float]:
        return pad_l + w * i / (n - 1), pad_t + h * (hi - v) / (hi - lo)

    pts = [xy(i, v) for i, v in enumerate(form)]
    zero = xy(0, 0)[1]
    path = " ".join(f"{'M' if i == 0 else 'L'}{x:.1f} {y:.1f}" for i, (x, y) in enumerate(pts))
    dots = "".join(
        f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="{"#4fa8ff" if r == "W" else ("#ff5d6c" if r == "L" else "#8793a8")}" stroke="#0b121d" stroke-width="1.5"/>'
        for (x, y), r in zip(pts, results))
    ticks = "".join(f'<text x="{x:.1f}" y="{height - 6}" text-anchor="middle" fill="#8793a8" font-size="11">{i + 1}</text>'
                    for i, (x, _) in enumerate(pts) if n <= 12 or i % 2 == 0)
    alt = _("Courbe de forme : écart victoires moins défaites après chaque partie, de %(v)s à %(v_2)s.", v=format(form[0], "+d"), v_2=format(form[-1], "+d"))
    return (f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="{alt}" class="ev-curve">'
            f'<line x1="{pad_l}" x2="{width - pad_r}" y1="{zero:.1f}" y2="{zero:.1f}" stroke="#2b3b58" stroke-dasharray="4 4"/>'
            f'<text x="{pad_l - 6}" y="{zero + 4:.1f}" text-anchor="end" fill="#8793a8" font-size="11">0</text>'
            f'<path d="{path}" fill="none" stroke="#c8aa6e" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round"/>'
            f'{dots}{ticks}</svg>')


def build_all(games: Iterable[dict[str, Any]], lp_for=None) -> list[dict[str, Any]]:
    """Toutes les soirées analysées (la plus récente d'abord). ``lp_for(games)`` : fonction facultative → dict LP."""
    out = []
    for sess in group_sessions(games):
        out.append(analyse(sess, lp_for(sess) if lp_for else None))
    return out
