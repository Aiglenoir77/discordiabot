"""Page « Saison » d'un joueur : courbe de rang, calendrier d'activité, bilan mensuel, meilleures périodes, champions,
records, soirées et récompenses de la saison.

Fonctions pures (aucun réseau, aucune base, aucun puuid) : elles reçoivent des listes de dictionnaires simples et rendent des
dictionnaires / SVG. La couche « site » (``gather`` / ``view``) est en bas du fichier. Fuseau : celui de l'instance.

Saison : l'année civile (comme ``progress.season_start``) ; « suivi » = depuis le premier relevé ou la première partie.
Les textes sont générés par règles, avec des effectifs minimaux, et ne concluent jamais à une cause (« corrélé »).
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
from html import escape
from typing import Any, Iterable

from . import evenings, logic, progress
from discordiabot.i18n import _, lazy_gettext, localize_number

TZ = evenings.TZ
BASE = "/public/lol"
MIN_MONTH = 5     # parties minimales pour classer un mois
MIN_WEEK = 5      # … une semaine
MIN_SLOT = 8      # … un jour de la semaine / une plage horaire
SLOT_GAP = 10     # écart de winrate (points) sous lequel on ne parle pas de différence
WINDOW = 10       # fenêtre glissante de forme
MIN_POINTS = 5    # relevés minimaux pour une courbe « fournie »
MIN_PROGRESS = 10  # parties minimales pour parler de progression d'un champion (5 par moitié)
MIN_STREAK = 3
MONTHS_SHORT = evenings.MONTHS_SHORT
DAYS = evenings.DAYS
BANDS = ((lazy_gettext("Nuit"), "0 h – 6 h", 0, 6), (lazy_gettext("Matin"), "6 h – 12 h", 6, 12), (lazy_gettext("Après-midi"), "12 h – 18 h", 12, 18),
         (lazy_gettext("Soirée"), lazy_gettext("18 h – minuit"), 18, 24))
DIV_NAMES = ("IV", "III", "II", "I")
#: couleurs du calendrier (jamais de violet) : volume (4 niveaux) et winrate (défaites → victoires)
VOLUME_COLORS = ("#1c4468", "#2a6ea8", "#4fa8ff", "#a8d4ff")
WR_COLORS = ("#d4485a", "#a89a6a", "#4fa8ff")
EMPTY_CELL = "#1a2639"


# --- utilitaires -------------------------------------------------------------------------------------------
def local(ts: float) -> datetime:
    return evenings.local(ts)


def day_of(ts: float) -> date:
    return local(ts).date()


def pct(w: int, n: int) -> int:
    return int(round(100 * w / n)) if n else 0


def fr_date(d: date, year: bool = False) -> str:
    return f"{d.day} {MONTHS_SHORT[d.month - 1]}" + (f" {d.year}" if year else "")


def fr_long(d: date) -> str:
    return f"{DAYS[d.weekday()]} {d.day} {evenings.MONTHS[d.month - 1]}"


def signed(n: int | None) -> str:
    if n is None:
        return "—"
    return ("+" if n > 0 else ("−" if n < 0 else "")) + str(abs(n))


def span_txt(a: float, b: float) -> str:
    da, db = day_of(a), day_of(b)
    return fr_date(da, True) if da == db else f"{fr_date(da)} – {fr_date(db, True)}"


def play_text(seconds: float) -> str:
    h, m = divmod(int(seconds) // 60, 60)
    if h >= 48:
        return f"{h // 24} j {h % 24} h"
    return f"{h} h {m:02d}" if h else f"{m} min"


def kda_of(k: int, d: int, a: int) -> float | None:
    return None if d == 0 else round((k + a) / d, 2)


def kda_txt(k: int, d: int, a: int) -> str:
    v = kda_of(k, d, a)
    return _("parfait") if v is None else localize_number(f"{v:.2f}")


def norm_game(s: dict[str, Any]) -> dict[str, Any]:
    """Résumé ``logic.summarize`` → ligne simple de la page."""
    return {"mid": s.get("match_id") or "", "ts": float(s.get("end_ts") or 0), "win": bool(s.get("win")),
            "remake": bool(s.get("remake")), "k": int(s.get("kills") or 0), "d": int(s.get("deaths") or 0),
            "a": int(s.get("assists") or 0), "dur": int(s.get("duration") or 0), "dmg": int(s.get("damage") or 0),
            "cs": int(s.get("cs") or 0), "champ": s.get("champion") or "?", "cid": s.get("champion_id"),
            "penta": int(s.get("pentakills") or 0), "vision": int(s.get("vision") or 0),
            "kp": s.get("kill_participation")}


def played(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Parties comptées (remakes exclus), ordre chronologique."""
    return sorted((r for r in rows if not r["remake"] and r["ts"] > 0), key=lambda r: r["ts"])


# --- saisons -----------------------------------------------------------------------------------------------
def parse_season(raw: Any, now: float) -> tuple[str, int | None]:
    """(clé canonique, année) ; « suivi » → (« suivi », None). Valeur inconnue = saison actuelle."""
    cur = local(now).year
    raw = str(raw or "").strip().lower()
    if raw == "suivi":
        return "suivi", None
    if raw.isdigit() and len(raw) == 4 and 2013 <= int(raw) <= cur and int(raw) != cur:
        return raw, int(raw)
    return "actuelle", cur


def bounds(year: int | None) -> tuple[float, float]:
    if year is None:
        return 0.0, float("inf")
    return (datetime(year, 1, 1, tzinfo=TZ).timestamp(), datetime(year + 1, 1, 1, tzinfo=TZ).timestamp())


def years_available(rows: Iterable[dict[str, Any]], points: Iterable[dict[str, Any]], now: float) -> list[int]:
    ys = {local(r["ts"]).year for r in rows if r["ts"] > 0}
    ys |= {int(p["date"][:4]) for p in points if str(p.get("date") or "")[:4].isdigit()}
    ys.add(local(now).year)
    return sorted(ys, reverse=True)


def in_season(rows: Iterable[dict[str, Any]], year: int | None) -> list[dict[str, Any]]:
    lo, hi = bounds(year)
    return [r for r in rows if lo <= r["ts"] < hi]


def points_in(points: list[dict[str, Any]], year: int | None) -> list[dict[str, Any]]:
    pts = [p for p in points if progress.point_value(p) is not None]
    if year is not None:
        pts = [p for p in pts if str(p["date"]).startswith(f"{year}-")]
    return sorted(pts, key=lambda p: p["date"])


# --- totaux et mois ----------------------------------------------------------------------------------------
def totals(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    g = played(rows)
    n = len(g)
    w = sum(1 for r in g if r["win"])
    k, d, a = (sum(r[x] for r in g) for x in ("k", "d", "a"))
    dur = sum(r["dur"] for r in g)
    mins = dur / 60 if dur else 0
    return {"n": n, "wins": w, "losses": n - w, "wr": pct(w, n), "k": k, "d": d, "a": a, "kda": kda_of(k, d, a),
            "kda_txt": kda_txt(k, d, a) if n else "—", "dur": dur, "play": play_text(dur),
            "cs_min": round(sum(r["cs"] for r in g) / mins, 1) if mins else None,
            "avg_k": round(k / n, 1) if n else 0, "avg_d": round(d / n, 1) if n else 0, "avg_a": round(a / n, 1) if n else 0,
            "vision": round(sum(r["vision"] for r in g) / n, 1) if n else None}


def month_key(d: date) -> str:
    return f"{d.year}-{d.month:02d}"


def months_between(first: date, last: date) -> list[str]:
    out, y, m = [], first.year, first.month
    while (y, m) <= (last.year, last.month):
        out.append(f"{y}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def lp_net_month(points: list[dict[str, Any]], key: str) -> int | None:
    """Variation de valeur de rang sur un mois : dernier relevé du mois − dernier relevé précédent (sinon premier du mois).
    None sans relevé ou avec un seul relevé sans point de comparaison."""
    inside = [p for p in points if str(p["date"])[:7] == key]
    if not inside:
        return None
    before = [p for p in points if str(p["date"])[:7] < key]
    base = before[-1] if before else inside[0]
    if base is inside[-1]:
        return None
    return progress.point_value(inside[-1]) - progress.point_value(base)


def monthly(rows: list[dict[str, Any]], points: list[dict[str, Any]]) -> dict[str, Any]:
    """Bilan mois par mois (mois sans partie compris, du premier au dernier mois joué), meilleur et pire mois."""
    g = played(rows)
    if not g:
        return {"months": [], "best": None, "worst": None}
    keys = months_between(day_of(g[0]["ts"]), day_of(g[-1]["ts"]))
    by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in g:
        by[month_key(day_of(r["ts"]))].append(r)
    out = []
    for key in keys:
        t = totals(by.get(key, []))
        y, m = int(key[:4]), int(key[5:])
        out.append({"key": key, "label": f"{evenings.MONTHS[m - 1]} {y}", "short": MONTHS_SHORT[m - 1], "year": y, **t,
                    "lp": lp_net_month(points, key), "lp_txt": signed(lp_net_month(points, key))})
    top = max((x["n"] for x in out), default=0)
    for x in out:
        x["bar"] = pct(x["n"], top) if top else 0
    ok = [x for x in out if x["n"] >= MIN_MONTH]
    best = worst = None
    if len(ok) >= 2:
        best = max(ok, key=lambda x: (x["wr"], x["n"]))
        worst = min(ok, key=lambda x: (x["wr"], -x["n"]))
        if best["key"] == worst["key"] or best["wr"] == worst["wr"]:
            best = worst = None
    return {"months": out, "best": best, "worst": worst}


# --- calendrier de chaleur ---------------------------------------------------------------------------------
def day_counts(rows: Iterable[dict[str, Any]]) -> dict[date, dict[str, int]]:
    out: dict[date, dict[str, int]] = {}
    for r in played(rows):
        c = out.setdefault(day_of(r["ts"]), {"n": 0, "w": 0, "l": 0})
        c["n"] += 1
        c["w" if r["win"] else "l"] += 1
    return out


def cell_color(c: dict[str, int], mode: str) -> tuple[str, float]:
    if mode == "winrate":
        wr = c["w"] / c["n"]
        col = WR_COLORS[0] if wr < .4 else (WR_COLORS[1] if wr <= .6 else WR_COLORS[2])
        return col, (.6 if c["n"] == 1 else (.8 if c["n"] == 2 else 1.0))
    lvl = 0 if c["n"] <= 1 else (1 if c["n"] == 2 else (2 if c["n"] <= 4 else 3))
    return VOLUME_COLORS[lvl], 1.0


def calendar_svg(counts: dict[date, dict[str, int]], d0: date, d1: date, mode: str = "volume") -> str:
    """Calendrier façon contributions : colonnes = semaines (lundi → dimanche), lignes = jours ; couleur au volume ou au winrate."""
    if d1 < d0:
        d1 = d0
    gap, left, top = 3, 30, 22
    mon0 = d0 - timedelta(days=d0.weekday())
    weeks = (d1 - mon0).days // 7 + 1
    cell = 18 if weeks <= 26 else (14 if weeks <= 40 else 11)  # période courte : cases plus grandes
    pitch = cell + gap
    width, height = left + weeks * pitch + 4, top + 7 * pitch + 2
    total = sum(c["n"] for c in counts.values())
    days_n = len(counts)
    label = _("Calendrier d'activité : %(total)s partie%(v)s sur %(days_n)s jour%(v_2)s", total=total, v='s' if total > 1 else '', days_n=days_n, v_2='s' if days_n > 1 else '')
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
             f'class="cal-svg" role="img" aria-label="{escape(label)}" focusable="false">']
    for r, name in ((0, "lun."), (2, "mer."), (4, "ven."), (6, "dim.")):
        parts.append(f'<text x="{left - 6}" y="{top + r * pitch + cell - 1}" text-anchor="end" font-size="11" fill="#8793a8">{name}</text>')
    last_label_x = -99
    for w in range(weeks):
        wk = mon0 + timedelta(weeks=w)
        x = left + w * pitch
        first = next((wk + timedelta(days=i) for i in range(7) if (wk + timedelta(days=i)).day == 1), None)
        if (first and x - last_label_x >= 30) or (w == 0 and d0.day <= 20):
            m = (first or d0).month
            parts.append(f'<text x="{x}" y="{top - 8}" font-size="11" fill="#a9b4c7">{MONTHS_SHORT[m - 1]}</text>')
            last_label_x = x
        for i in range(7):
            d = wk + timedelta(days=i)
            if d < d0 or d > d1:
                continue
            y = top + i * pitch
            c = counts.get(d)
            if c:
                col, op = cell_color(c, mode)
                tip = _("%(fr_long)s : %(n)s partie%(v)s, %(w)s V – %(l)s D", fr_long=fr_long(d), n=c['n'], v='s' if c['n'] > 1 else '', w=c['w'], l=c['l'])
                parts.append(f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="2.5" fill="{col}" fill-opacity="{op}"><title>{escape(tip)}</title></rect>')
            else:
                parts.append(f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="2.5" fill="{EMPTY_CELL}"/>')
    parts.append("</svg>")
    return "".join(parts)


# --- séries et périodes ------------------------------------------------------------------------------------
def streaks(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Meilleure série de victoires, pire série de défaites (remakes ignorés). Chaque série : {n, start, end, first, last}."""
    best = {True: None, False: None}
    cur: list[dict[str, Any]] = []
    for r in played(rows):
        if cur and cur[-1]["win"] != r["win"]:
            cur = []
        cur.append(r)
        b = best[r["win"]]
        if b is None or len(cur) > b["n"]:
            best[r["win"]] = {"n": len(cur), "start": cur[0]["ts"], "end": cur[-1]["ts"], "first": cur[0]["mid"], "last": cur[-1]["mid"]}
    return {"win": best[True], "loss": best[False]}


def best_week(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Meilleure (et pire) semaine du lundi au dimanche, avec au moins MIN_WEEK parties."""
    wk: dict[date, list[dict[str, Any]]] = defaultdict(list)
    for r in played(rows):
        d = day_of(r["ts"])
        wk[d - timedelta(days=d.weekday())].append(r)
    cand = []
    for mon, rs in wk.items():
        if len(rs) >= MIN_WEEK:
            t = totals(rs)
            cand.append({"monday": mon, "label": f"{fr_date(mon)} – {fr_date(mon + timedelta(days=6))}", "n": t["n"],
                         "wins": t["wins"], "losses": t["losses"], "wr": t["wr"]})
    if len(cand) < 2:
        return {"best": cand[0] if cand else None, "worst": None, "weeks": len(cand)}
    best = max(cand, key=lambda x: (x["wr"], x["n"]))
    worst = min(cand, key=lambda x: (x["wr"], -x["n"]))
    return {"best": best, "worst": worst if worst["wr"] != best["wr"] else None, "weeks": len(cand)}


def slots(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Jours de la semaine et plages horaires (fuseau de l'instance). Une différence n'est énoncée qu'avec MIN_SLOT parties par
    groupe et un écart d'au moins SLOT_GAP points : simple corrélation."""
    g = played(rows)
    days: dict[int, list[bool]] = defaultdict(list)
    bands: dict[int, list[bool]] = defaultdict(list)
    for r in g:
        t = local(r["ts"])
        days[t.weekday()].append(r["win"])
        bands[next(i for i, b in enumerate(BANDS) if b[2] <= t.hour < b[3])].append(r["win"])

    def build(src: dict[int, list[bool]], names: list[str]) -> dict[str, Any]:
        items = [{"label": names[i], "n": len(src.get(i, [])), "wins": sum(src.get(i, [])),
                  "wr": pct(sum(src.get(i, [])), len(src.get(i, [])))} for i in range(len(names))]
        ok = [x for x in items if x["n"] >= MIN_SLOT]
        best = worst = None
        if len(ok) >= 2:
            b = max(ok, key=lambda x: (x["wr"], x["n"]))
            w = min(ok, key=lambda x: (x["wr"], -x["n"]))
            if b["wr"] - w["wr"] >= SLOT_GAP:
                best, worst = b, w
        return {"items": items, "best": best, "worst": worst, "peak": max((x["n"] for x in items), default=0)}
    return {"days": build(days, [d.capitalize() for d in DAYS]), "bands": build(bands, [f"{b[0]} ({b[1]})" for b in BANDS]), "n": len(g)}


def form_windows(rows: Iterable[dict[str, Any]], size: int = WINDOW) -> dict[str, Any]:
    """Meilleure et pire fenêtre glissante de ``size`` parties consécutives (égalité : la plus récente)."""
    g = played(rows)
    if len(g) < size:
        return {"best": None, "worst": None, "size": size, "n": len(g)}
    best = worst = None
    for i in range(len(g) - size + 1):
        win = g[i:i + size]
        w = sum(r["win"] for r in win)
        item = {"wins": w, "start": win[0]["ts"], "end": win[-1]["ts"], "first": win[0]["mid"], "results": [r["win"] for r in win]}
        if best is None or w >= best["wins"]:
            best = item
        if worst is None or w <= worst["wins"]:
            worst = item
    if best["wins"] == worst["wins"]:
        return {"best": None, "worst": None, "size": size, "n": len(g)}
    return {"best": best, "worst": worst, "size": size, "n": len(g)}


# --- champions ---------------------------------------------------------------------------------------------
def champions(rows: list[dict[str, Any]], all_rows: list[dict[str, Any]], months: list[str], top: int = 8) -> dict[str, Any]:
    """Top champions de la saison (parties, winrate, KDA, parties par mois), champion le plus progressé (moitié 1 → moitié 2,
    MIN_PROGRESS parties) et nouveaux champions du dernier mois joué (jamais joués avant sur la période suivie)."""
    g = played(rows)
    by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in g:
        by[r["champ"]].append(r)
    out = []
    for name, rs in by.items():
        t = totals(rs)
        per = {k: 0 for k in months}
        for r in rs:
            per[month_key(day_of(r["ts"]))] = per.get(month_key(day_of(r["ts"])), 0) + 1
        half = len(rs) // 2 if len(rs) >= MIN_PROGRESS else 0
        delta = None
        if half >= MIN_PROGRESS // 2:
            a, b = rs[:len(rs) - half], rs[len(rs) - half:]
            wa, wb = pct(sum(r["win"] for r in a), len(a)), pct(sum(r["win"] for r in b), len(b))
            delta = {"from": wa, "to": wb, "d": wb - wa, "n1": len(a), "n2": len(b)}
        out.append({"champ": name, "cid": rs[0]["cid"], "n": t["n"], "wins": t["wins"], "wr": t["wr"], "kda_txt": t["kda_txt"],
                    "months": [per.get(k, 0) for k in months], "delta": delta, "last": rs[-1]["ts"]})
    out.sort(key=lambda x: (-x["n"], -x["last"], x["champ"]))
    top_n = max((x["n"] for x in out), default=0)
    mx = max((v for x in out[:top] for v in x["months"]), default=0)
    for x in out:
        x["bar"] = pct(x["n"], top_n) if top_n else 0
        x["mmax"] = mx
    prog = [x for x in out if x["delta"] and x["delta"]["d"] >= 10]
    progressed = max(prog, key=lambda x: (x["delta"]["d"], x["n"]), default=None)
    new: list[dict[str, Any]] = []
    if g and months:
        ref = months[-1]
        first_ts: dict[str, float] = {}
        for r in played(all_rows):
            first_ts.setdefault(r["champ"], r["ts"])
        ref_start = datetime(int(ref[:4]), int(ref[5:]), 1, tzinfo=TZ).timestamp()
        tracked_before = any(r["ts"] < ref_start for r in all_rows if not r["remake"])
        if tracked_before:
            for x in out:
                if first_ts.get(x["champ"], 0) >= ref_start:
                    new.append(x)
    return {"top": out[:top], "all": len(out), "progressed": progressed,
            "new": sorted(new, key=lambda x: -x["n"])[:6], "new_month": months[-1] if months else ""}


# --- records -----------------------------------------------------------------------------------------------
def records(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Records de la saison (parties d'au moins 5 minutes, remakes exclus)."""
    g = [r for r in played(rows) if r["dur"] >= 300]
    if not g:
        return []
    out = []

    def add(key: str, label: str, r: dict[str, Any], value: str) -> None:
        out.append({"key": key, "label": label, "value": value, "mid": r["mid"], "ts": r["ts"], "champ": r["champ"], "cid": r["cid"],
                    "kda": f"{r['k']} / {r['d']} / {r['a']}", "win": r["win"], "date": fr_date(day_of(r["ts"]), True)})
    kd = [r for r in g if r["k"] + r["a"] >= 8]
    if kd:
        r = max(kd, key=lambda r: ((r["k"] + r["a"]) / max(r["d"], 1), r["k"] + r["a"], r["ts"]))
        add("kda", _("Plus gros KDA"), r, _("KDA parfait") if r["d"] == 0 else f"{kda_txt(r['k'], r['d'], r['a'])} KDA")
    r = max(g, key=lambda r: (r["k"], r["ts"]))
    if r["k"] > 0:
        add("kills", _("Plus de kills"), r, f"{r['k']} kills")
    r = max(g, key=lambda r: (r["a"], r["ts"]))
    if r["a"] > 0:
        add("assists", _("Plus d'assists"), r, f"{r['a']} assists")
    r = max(g, key=lambda r: (r["dmg"], r["ts"]))
    if r["dmg"] > 0:
        add("dmg", _("Plus de dégâts"), r, _("%(fmt_num)s dégâts", fmt_num=logic.fmt_num(r['dmg'])))
    r = max(g, key=lambda r: (r["cs"], r["ts"]))
    if r["cs"] > 0:
        add("cs", _("Plus de sbires"), r, _("%(cs)s sbires", cs=r['cs']))
    r = max(g, key=lambda r: (r["dur"], r["ts"]))
    add("long", _("Plus longue partie"), r, logic.format_duration(r["dur"]))
    wins = [r for r in g if r["win"]]
    if wins:
        r = min(wins, key=lambda r: (r["dur"], -r["ts"]))
        add("short", _("Plus courte victoire"), r, logic.format_duration(r["dur"]))
    pent = [r for r in g if r["penta"]]
    if pent:
        r = max(pent, key=lambda r: (r["penta"], r["ts"]))
        add("penta", "Pentakill", r, _("%(sum)s sur la saison", sum=sum((x['penta'] for x in pent))))
    return out


# --- courbe de rang ----------------------------------------------------------------------------------------
def level(p: dict[str, Any]) -> tuple[int, int]:
    t = str(p["tier"]).upper()
    ti = logic.TIERS.index(t)
    return ti, 0 if t in logic.APEX else logic.DIVISIONS.get(str(p.get("division") or "IV").upper(), 0)


def rank_text(p: dict[str, Any]) -> str:
    return logic.format_rank(p.get("tier"), p.get("division"), p.get("lp"))


def rank_summary(points: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Premier et dernier relevé, pic (première occurrence du maximum), variation nette de valeur de rang (= LP équivalents)
    et changements de division (promotions / rétrogradations) entre relevés consécutifs."""
    pts = [p for p in points if progress.point_value(p) is not None]
    if not pts:
        return None
    first, last = pts[0], pts[-1]
    peak = pts[0]
    for p in pts:
        if progress.point_value(p) > progress.point_value(peak):
            peak = p
    events = []
    for a, b in zip(pts, pts[1:]):
        la, lb = level(a), level(b)
        if la != lb:
            up = lb > la
            events.append({"date": b["date"], "kind": "promo" if up else "demo", "tier": la[0] != lb[0],
                           "text": f"{rank_text(a)} → {rank_text(b)}", "p": b})
    return {"first": first, "last": last, "peak": peak, "net": progress.point_value(last) - progress.point_value(first),
            "events": events, "n": len(pts)}


def _ticks(d0: date, d1: date) -> list[tuple[date, str]]:
    span = (d1 - d0).days
    out: list[tuple[date, str]] = []
    if span <= 70:
        d = d0 + timedelta(days=(7 - d0.weekday()) % 7)
        while d <= d1:
            out.append((d, fr_date(d)))
            d += timedelta(days=7)
    elif span <= 400:
        y, m = d0.year, d0.month
        while date(y, m, 1) <= d1:
            if date(y, m, 1) >= d0:
                out.append((date(y, m, 1), MONTHS_SHORT[m - 1]))
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    else:
        y, m = d0.year, ((d0.month - 1) // 3) * 3 + 1
        while date(y, m, 1) <= d1:
            if date(y, m, 1) >= d0:
                out.append((date(y, m, 1), f"{MONTHS_SHORT[m - 1]} {y}"))
            y, m = (y + 1, 1) if m > 9 else (y, m + 3)
    return out


def rank_chart_svg(points: list[dict[str, Any]], summary: dict[str, Any] | None, d0: date | None = None,
                   d1: date | None = None, width: int = 760, height: int = 320) -> str:
    """Courbe de rang : axe des paliers (Fer → Challenger) avec lignes de paliers et de divisions, relevés quotidiens,
    promotions (▲) et rétrogradations (▼), pic marqué. Chaîne vide sans relevé."""
    pts = [p for p in points if progress.point_value(p) is not None]
    if not pts or not summary:
        return ""
    vals = [progress.point_value(p) for p in pts]
    lo = max(0, (min(vals) // 100) * 100 - 100)
    hi = ((max(vals) // 100) + 1) * 100 + 100
    if hi - lo < 400:
        hi = lo + 400
    left, right, top, bottom = 64, 16, 20, 30
    iw, ih = width - left - right, height - top - bottom
    dates = [date.fromisoformat(p["date"]) for p in pts]
    d0 = min(d0 or dates[0], dates[0])
    d1 = max(d1 or dates[-1], dates[-1])
    if (d1 - d0).days < 14:
        d1 = d0 + timedelta(days=14)
    span = (d1 - d0).days

    def x(d: date) -> float:
        return left + iw * (d - d0).days / span

    def y(v: float) -> float:
        return top + ih * (1 - (v - lo) / (hi - lo))
    per100 = ih * 100 / (hi - lo)
    label = (_("Courbe de rang en solo/duo du %(fr_date)s au %(fr_date_2)s : %(rank_text)s au premier relevé, %(rank_text_2)s au dernier, pic %(rank_text_3)s", fr_date=fr_date(d0, True), fr_date_2=fr_date(d1, True), rank_text=rank_text(summary['first']), rank_text_2=rank_text(summary['last']), rank_text_3=rank_text(summary['peak'])))
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" class="rk-svg" '
             f'role="img" aria-label="{escape(label)}" focusable="false">',
             '<defs><linearGradient id="sk-fill" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#4fa8ff" stop-opacity=".28"/>'
             '<stop offset="1" stop-color="#4fa8ff" stop-opacity="0"/></linearGradient></defs>']
    for v in range(lo - lo % 100, hi + 1, 100):
        if v < lo:
            continue
        yy = y(v)
        if v % 400 == 0 and v <= 2800:
            tier = logic.TIERS[v // 400]
            parts.append(f'<line x1="{left}" x2="{width - right}" y1="{yy:.1f}" y2="{yy:.1f}" stroke="#785a28" stroke-width="1.2"/>')
            parts.append(f'<text x="{left - 8}" y="{yy + 4:.1f}" text-anchor="end" font-size="12" font-weight="700" fill="#c8aa6e">{escape(logic.tier_name(tier))}</text>')
        elif v > 2800:
            parts.append(f'<line x1="{left}" x2="{width - right}" y1="{yy:.1f}" y2="{yy:.1f}" stroke="#2a3a55" stroke-width="1" stroke-dasharray="3 5"/>')
            if per100 >= 18 and v % 200 == 0:
                parts.append(f'<text x="{left - 8}" y="{yy + 4:.1f}" text-anchor="end" font-size="11" fill="#8793a8">{v - 2800} LP</text>')
        else:
            parts.append(f'<line x1="{left}" x2="{width - right}" y1="{yy:.1f}" y2="{yy:.1f}" stroke="#2a3a55" stroke-width="1" stroke-dasharray="3 5"/>')
            if per100 >= 18:
                parts.append(f'<text x="{left - 8}" y="{yy + 4:.1f}" text-anchor="end" font-size="11" fill="#8793a8">{DIV_NAMES[(v % 400) // 100]}</text>')
    for d, lab in _ticks(d0, d1):
        xx = x(d)
        parts.append(f'<line x1="{xx:.1f}" x2="{xx:.1f}" y1="{top}" y2="{top + ih}" stroke="#1d2b44" stroke-width="1"/>')
        parts.append(f'<text x="{xx:.1f}" y="{height - 9}" text-anchor="middle" font-size="11" fill="#a9b4c7">{escape(lab)}</text>')
    co = [(x(d), y(v)) for d, v in zip(dates, vals)]
    line = " ".join(f"{a:.1f},{b:.1f}" for a, b in co)
    if len(co) > 1:
        base = top + ih
        parts.append(f'<polygon points="{co[0][0]:.1f},{base:.1f} {line} {co[-1][0]:.1f},{base:.1f}" fill="url(#sk-fill)"/>')
        parts.append(f'<polyline points="{line}" fill="none" stroke="#e0c27a" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>')
    for (cx, cy), p in zip(co, pts):
        parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="2.6" fill="#f0e6d2"><title>{escape(fr_date(date.fromisoformat(p["date"]), True))} : {escape(rank_text(p))}</title></circle>')
    for e in summary["events"]:
        d = date.fromisoformat(e["date"])
        cx, cy = x(d), y(progress.point_value(e["p"]))
        s = 7 if e["tier"] else 5.5
        if e["kind"] == "promo":
            shape = f'M{cx:.1f},{cy - s - 3:.1f} l{s:.1f},{s * 1.6:.1f} h{-2 * s:.1f} z'
            col = "#2fc47a"
        else:
            shape = f'M{cx:.1f},{cy + s + 3:.1f} l{s:.1f},{-s * 1.6:.1f} h{-2 * s:.1f} z'
            col = "#ff6b7a"
        word = "Promotion" if e["kind"] == "promo" else _("Rétrogradation")
        parts.append(f'<path d="{shape}" fill="{col}" stroke="#0b121d" stroke-width="1.2"><title>{escape(_("%(what)s le %(date)s : %(text)s", what=word, date=fr_date(d, True), text=e["text"]))}</title></path>')
    pk = summary["peak"]
    pd = date.fromisoformat(pk["date"])
    px, py = x(pd), y(progress.point_value(pk))
    parts.append(f'<path d="M{px:.1f},{py - 9:.1f} l6,9 l-6,9 l-6,-9 z" fill="#f4d58a" stroke="#0b121d" stroke-width="1.2"><title>{escape(_("Pic : %(rank)s le %(date)s", rank=rank_text(pk), date=fr_date(pd, True)))}</title></path>')
    anchor = "end" if px > width - 150 else "start"
    parts.append(f'<text x="{px + (-12 if anchor == "end" else 12):.1f}" y="{max(py - 8, 14):.1f}" text-anchor="{anchor}" font-size="12" font-weight="700" fill="#f4d58a">{escape(_("Pic · %(rank)s", rank=rank_text(pk)))}</text>')
    lx, ly = co[-1]
    parts.append(f'<rect x="{lx - 4.5:.1f}" y="{ly - 4.5:.1f}" width="9" height="9" fill="#4fa8ff" stroke="#f0e6d2" stroke-width="1.4" transform="rotate(45 {lx:.1f} {ly:.1f})"><title>{escape(_("Dernier relevé : %(rank)s", rank=rank_text(pts[-1])))}</title></rect>')
    parts.append("</svg>")
    return "".join(parts)


# --- soirées, récompenses ----------------------------------------------------------------------------------
def pick_evenings(evs: list[dict[str, Any]], limit: int = 4) -> list[dict[str, Any]]:
    """Soirées marquantes parmi celles de la saison : la plus longue, le meilleur bilan, la plus difficile (3 parties
    minimum), la plus récente. Renvoie [{ev, tags}] sans doublon."""
    if not evs:
        return []
    tags: dict[str, list[str]] = {}
    chosen: dict[str, dict[str, Any]] = {}

    def take(ev: dict[str, Any] | None, tag: str) -> None:
        if ev is not None:
            chosen.setdefault(ev["id"], ev)
            tags.setdefault(ev["id"], []).append(tag)
    take(max(evs, key=lambda e: (e["n"], e["start"])), _("La plus longue"))
    big = [e for e in evs if e["n"] >= 3]
    if big:
        take(max(big, key=lambda e: (e["winrate"], e["n"], e["start"])), _("Meilleur bilan"))
        hard = min(big, key=lambda e: (e["winrate"], -e["n"], -e["start"]))
        if hard["winrate"] < 50:
            take(hard, _("La plus difficile"))
    take(max(evs, key=lambda e: e["end"]), _("La plus récente"))
    return [{"ev": chosen[i], "tags": t} for i, t in list(tags.items())[:limit]]


def reward_rows(badges: list[dict[str, Any]], feats: list[dict[str, Any]], year: int | None) -> dict[str, Any]:
    """Badges (``unlocked_at``) et exploits (``ts``) de la période, du plus récent au plus ancien."""
    lo, hi = bounds(year)
    b = sorted((x for x in badges if lo <= float(x["unlocked_at"]) < hi), key=lambda x: -float(x["unlocked_at"]))
    f = sorted((x for x in feats if lo <= float(x["ts"]) < hi), key=lambda x: -float(x["ts"]))
    return {"badges": b, "feats": f}


# --- « À retenir » -----------------------------------------------------------------------------------------
def retenir(res: dict[str, Any]) -> list[str]:
    """Lignes rédigées par règles, jamais causales, avec effectifs minimaux. ``res`` = résultat de ``compute``."""
    t = res["totals"]
    if not t["n"]:
        return []
    out = [_("%(n)s partie%(v)s sur la période : %(wins)s V – %(losses)s D (%(wr)s %%).", n=t['n'], v='s' if t['n'] > 1 else '', wins=t['wins'], losses=t['losses'], wr=t['wr'])]
    rk = res.get("rank")
    if rk:
        pk, last = rk["peak"], rk["last"]
        gap = progress.point_value(pk) - progress.point_value(last)
        if gap >= 100:
            out.append(_("Pic en %(rank_text)s le %(fr_date)s ; le dernier relevé est %(gap)s points de rang en dessous.", rank_text=rank_text(pk), fr_date=fr_date(date.fromisoformat(pk['date']), True), gap=gap))
        else:
            out.append(_("Le dernier relevé (%(rank_text)s) est au niveau du pic de la période.", rank_text=rank_text(last)))
        if rk["n"] >= MIN_POINTS:
            sign = "+" if rk["net"] > 0 else ("−" if rk["net"] < 0 else "")
            out.append(_("Variation nette entre le premier et le dernier relevé : %(sign)s%(abs)s points de rang.", sign=sign, abs=abs(rk['net'])))
    mo = res["monthly"]
    if mo["best"]:
        b, w = mo["best"], mo["worst"]
        out.append(_("Meilleur mois : %(label)s (%(wr)s %% sur %(n)s parties) ; moins bon : %(label_2)s (%(wr_2)s %% sur %(n_2)s).", label=b['label'], wr=b['wr'], n=b['n'], label_2=w['label'], wr_2=w['wr'], n_2=w['n']))
    st = res["streaks"]["win"]
    if st and st["n"] >= MIN_STREAK:
        out.append(_("Meilleure série : %(n)s victoires de suite.", n=st['n']))
    sl = res["slots"]
    for key in ("days", "bands"):
        b = sl[key]["best"]
        if b:
            out.append(_("%(label)s est corrélé à un meilleur winrate (%(wr)s %% sur %(n)s parties) : une corrélation, pas une cause.", label=b['label'], wr=b['wr'], n=b['n']))
            break
    ch = res["champions"]["top"]
    if ch and ch[0]["n"] >= 5:
        out.append(_("Champion le plus joué : %(champ)s (%(n)s parties, %(wr)s %%).", champ=ch[0]['champ'], n=ch[0]['n'], wr=ch[0]['wr']))
    return out[:6]


# --- assemblage --------------------------------------------------------------------------------------------
def compute(inp: dict[str, Any]) -> dict[str, Any]:
    """Tout le calcul de la page à partir d'entrées simples : ``games`` (norm_game), ``points`` (relevés solo : date, tier,
    division, lp), ``evenings`` (soirées visibles du membre), ``badges``, ``feats``, ``now``, ``year`` (None = tout le suivi),
    ``cal`` (volume | winrate). Idempotent, sans effet de bord (appelable dans un thread)."""
    now, year = inp["now"], inp["year"]
    all_rows = inp["games"]
    rows = in_season(all_rows, year)
    pts_all = [p for p in inp["points"] if progress.point_value(p) is not None]
    pts = points_in(pts_all, year)
    g = played(rows)
    t = totals(rows)
    mo = monthly(rows, pts)
    keys = [m["key"] for m in mo["months"]]
    # début du suivi : premier relevé ou première partie, toutes saisons confondues
    starts = [date.fromisoformat(p["date"]) for p in pts_all][:1] + [day_of(r["ts"]) for r in played(all_rows)][:1]
    tracking = min(starts) if starts else None
    cur_year = local(now).year
    first_g = day_of(g[0]["ts"]) if g else None
    if year is None:
        cands = [d for d in (first_g, date.fromisoformat(pts[0]["date"]) if pts else None) if d]
        d0, d1 = (min(cands) if cands else local(now).date()), local(now).date()
    else:
        d0 = date(year, 1, 1)
        d1 = local(now).date() if year == cur_year else date(year, 12, 31)
        if tracking and tracking.year == year and tracking > d0:
            d0 = tracking
    summary = rank_summary(pts)
    ev_rows = [e for e in inp["evenings"] if (year is None or bounds(year)[0] <= e["start"] < bounds(year)[1])]
    res = {
        "year": year, "totals": t, "monthly": mo, "streaks": streaks(rows), "week": best_week(rows), "slots": slots(rows),
        "form": form_windows(rows), "champions": champions(rows, all_rows, keys), "records": records(rows),
        "rank": summary, "points_n": len(pts), "tracking": tracking.isoformat() if tracking else None,
        "d0": d0, "d1": d1, "evenings": pick_evenings(ev_rows), "evenings_n": len(ev_rows),
        "rewards": reward_rows(inp["badges"], inp["feats"], year),
        "cal_counts": day_counts(rows), "cal_total": len(g),
    }
    res["rank_svg"] = rank_chart_svg(pts, summary, d0, d1)
    res["cal_svg"] = {m: calendar_svg(res["cal_counts"], d0, d1, m) for m in ("volume", "winrate")} if g else {}
    res["retenir"] = retenir(res)
    return res


def season_count(rows: Iterable[dict[str, Any]], now: float) -> int:
    """Nombre de parties (remakes exclus) de la saison actuelle : compteur de l'onglet."""
    return len(played(in_season(rows, local(now).year)))


# --- couche « site » (membres et comptes masqués déjà exclus par ``Site``) -----------------------------------
async def collect(site: Any, uid: str, sel_puuid: str | None, hist_puuid: str, year: int | None, cal: str) -> dict[str, Any]:
    """Entrées de ``compute`` pour un membre : parties de la base (compte choisi ou tous), relevés de rang du compte de la fiche,
    soirées visibles (``soirees.load`` : autres membres masqués déjà exclus), badges et exploits. Aucun appel Riot."""
    from . import soirees
    m = site.module
    games = [norm_game(g["s"]) for g in site.per_user.get(uid, []) if not sel_puuid or g["puuid"] == sel_puuid]
    pts = [p for p in await m.repo.rank_history(uid, "2000-01-01", puuid=hist_puuid) if p["queue"] == "solo"]
    try:
        evs = [e for e in await soirees.load(site) if uid in e["members"]]
    except Exception:  # noqa: BLE001 — les soirées sont facultatives
        evs = []
    badges = [b for b in await m.repo.badges(uid) if b["badge"] in progress.BY_KEY]
    feats = [f for f in await m.repo.recent_feats(uid, 400, puuid=sel_puuid or None)
             if f.get("puuid") not in site.hidden_puuids]
    return {"games": games, "points": pts, "evenings": evs, "badges": badges, "feats": feats, "now": site.now, "year": year, "cal": cal}


def champ_view(site: Any, x: dict[str, Any]) -> dict[str, Any]:
    return site.champ({"champion": x["champ"], "champion_id": x.get("cid")})


def present(site: Any, res: dict[str, Any], cal: str) -> dict[str, Any]:
    """Données d'affichage : infobulles et liens de champions, cartes de soirées, libellés (aucun puuid, aucun uid)."""
    from . import soirees
    out = dict(res)
    ch = dict(res["champions"])
    ch["top"] = [dict(x, c=champ_view(site, x)) for x in ch["top"]]
    ch["new"] = [dict(x, c=champ_view(site, x)) for x in ch["new"]]
    if ch["progressed"]:
        ch["progressed"] = dict(ch["progressed"], c=champ_view(site, ch["progressed"]))
    out["champions"] = ch
    out["records"] = [dict(r, c=champ_view(site, r), url=f"{BASE}/partie/{r['mid']}") for r in res["records"]]
    out["evenings"] = [{"c": soirees.card(site, e["ev"]), "tags": e["tags"]} for e in res["evenings"]]
    rw = res["rewards"]
    out["badges"] = [dict(b, **{k: progress.BY_KEY[b["badge"]][k] for k in ("name", "emoji", "desc")},
                          tier_label=progress.TIER_LABEL.get(b["tier"] or "", ""), when=fr_date(day_of(float(b["unlocked_at"])), True))
                     for b in rw["badges"]]
    feats = []
    for f in rw["feats"][:12]:
        emoji, label, legendary = logic.FEATS.get(f["feat"], ("•", f["feat"], False))
        feats.append({"emoji": emoji, "label": label, "legendary": legendary, "detail": f.get("detail") or "",
                      "when": fr_date(day_of(float(f["ts"])), True),
                      "url": f"{BASE}/partie/{f['match_id']}" if f.get("match_id") else None})
    out["feats"] = feats
    out["feats_n"] = len(rw["feats"])
    rk = res["rank"]
    if rk:
        out["rank"] = dict(rk, first_txt=rank_text(rk["first"]), last_txt=rank_text(rk["last"]), peak_txt=rank_text(rk["peak"]),
                           first_date=fr_date(date.fromisoformat(rk["first"]["date"]), True),
                           last_date=fr_date(date.fromisoformat(rk["last"]["date"]), True),
                           peak_date=fr_date(date.fromisoformat(rk["peak"]["date"]), True), net_txt=signed(rk["net"]),
                           events=[dict(e, when=fr_date(date.fromisoformat(e["date"]), True)) for e in rk["events"]])
    out["tracking_txt"] = fr_date(date.fromisoformat(res["tracking"]), True) if res["tracking"] else ""
    st = res["streaks"]
    out["streaks"] = {k: (dict(x, when=span_txt(x["start"], x["end"]), url=f"{BASE}/partie/{x['last']}") if x else None) for k, x in st.items()}
    fm = res["form"]
    out["form"] = dict(fm, **{k: (dict(fm[k], when=span_txt(fm[k]["start"], fm[k]["end"]), url=f"{BASE}/partie/{fm[k]['first']}") if fm[k] else None) for k in ("best", "worst")})
    out["d0_txt"], out["d1_txt"] = fr_date(res["d0"], True), fr_date(res["d1"], True)
    out["cal_svg_now"] = res["cal_svg"].get(cal if cal in res["cal_svg"] else "volume", "")
    return out
