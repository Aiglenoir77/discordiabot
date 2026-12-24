"""Parties en cours des comptes liés : instantané du suivi (spectator-v5) et page publique « En direct ».

Le suivi du bot mémorise chaque partie en cours (cache mémoire + table lol_live_cache) à chaque passage ; la page
publique ne lit QUE ce cache : jamais d'appel Riot depuis une requête. Les puuid restent dans le cache (rangs,
appartenance) mais ne sortent jamais dans le HTML : ``build`` ne renvoie que des libellés et des liens.
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from . import logic, matchview, predictions, ranks, winprob
from discordiabot.i18n import _, localize_number

if TYPE_CHECKING:
    from .public import Site

#: une partie non revue depuis ce délai (secondes) quitte le cache
TTL = 600.0
#: nombre de passages du suivi sans revoir la partie (par membre) avant de la retirer
MISS_PASSES = 1
#: la carte « Partie terminée » reste affichée ce nombre de secondes ; la fin est guettée DROP_KEEP secondes
ENDED_SHOW = 300.0
DROP_KEEP = 1200.0
MAX_GAMES = 12
MAX_PLAYERS = 10
#: estimation : écart de rang moyen (points, 400 par palier) → probabilité de l'équipe bleue
EST_SCALE = 700.0
EST_MIN, EST_MAX = 35, 65


def game_key(game: dict[str, Any], platform: str) -> str:
    """Identifiant de partie au format des parties terminées (« EUW1_123 »)."""
    pf = str(game.get("platformId") or platform or "").upper()
    return f"{pf}_{game.get('gameId')}"


def snapshot(game: dict[str, Any], platform: str, members: list[str], now: float) -> dict[str, Any]:
    """Partie spectator-v5 → instantané compact (rien d'autre n'est conservé : ni clé d'observation ni mastery)."""
    players = []
    for p in (game.get("participants") or [])[:MAX_PLAYERS]:
        perks = p.get("perks") if isinstance(p.get("perks"), dict) else {}
        ids = [i for i in (perks.get("perkIds") or []) if isinstance(i, int)]
        players.append({"u": str(p.get("puuid") or ""), "c": p.get("championId"), "t": p.get("teamId"),
                        "r": str(p.get("riotId") or "")[:40], "s": [p.get("spell1Id"), p.get("spell2Id")],
                        "k": ids[0] if ids else None, "ps": perks.get("perkStyle"), "ss": perks.get("perkSubStyle")})
    bans = [[b.get("championId"), b.get("teamId")] for b in (game.get("bannedChampions") or [])
            if isinstance(b, dict) and b.get("championId") not in (None, -1)][:10]
    return {"id": game_key(game, platform), "pf": platform, "q": game.get("gameQueueConfigId"),
            "m": str(game.get("gameMode") or ""), "st": int(game.get("gameStartTime") or 0),
            "ln": int(game.get("gameLength") or 0), "seen": now, "mem": {m: 0 for m in members},
            "bans": bans, "pl": players}


class LiveCache:
    """Cache mémoire des parties en cours (+ parties tout juste disparues), reflet de lol_live_cache."""

    def __init__(self) -> None:
        self.games: dict[str, dict[str, Any]] = {}
        #: parties disparues : id → {"snap", "dropped", "ended_at"} (ended_at posé quand la partie terminée apparaît)
        self.drops: dict[str, dict[str, Any]] = {}
        self.loaded = False

    async def load(self, repo: Any, now: float) -> None:
        if self.loaded:
            return
        self.loaded = True
        try:
            for snap in await repo.live_rows():
                self.games.setdefault(str(snap.get("id")), snap)
        except Exception:  # noqa: BLE001 — table absente ou ligne illisible : cache vide
            pass
        await self.sweep(repo, now)

    async def seen(self, repo: Any, snap: dict[str, Any], now: float) -> None:
        """Le suivi vient de voir cette partie en cours (compte lié `snap['mem']` présent)."""
        old = self.games.get(snap["id"])
        if old:  # les membres déjà connus sont conservés, leurs compteurs de passages remis à zéro pour ceux revus
            snap["mem"] = {**{k: v for k, v in old.get("mem", {}).items() if k not in snap["mem"]}, **snap["mem"]}
        self.games[snap["id"]] = snap
        self.drops.pop(snap["id"], None)
        await repo.live_save(snap["id"], snap, now)

    async def missed(self, repo: Any, puuid: str, current: str | None, now: float) -> None:
        """Passage du suivi sur ce compte : il n'est (plus) dans la partie `current` → compteur d'absences."""
        for gid, snap in list(self.games.items()):
            mem = snap.get("mem") or {}
            if puuid in mem and gid != current:
                mem[puuid] = int(mem[puuid]) + 1
        await self.sweep(repo, now)

    async def sweep(self, repo: Any, now: float) -> None:
        for gid, snap in list(self.games.items()):
            mem = snap.get("mem") or {}
            gone = bool(mem) and all(int(v) >= MISS_PASSES for v in mem.values())
            if gone or now - float(snap.get("seen") or 0) > TTL:
                self.games.pop(gid, None)
                self.drops[gid] = {"snap": snap, "dropped": now, "ended_at": None}
                try:
                    await repo.live_delete(gid)
                except Exception:  # noqa: BLE001
                    pass
        for gid, d in list(self.drops.items()):
            if now - d["dropped"] > DROP_KEEP:
                self.drops.pop(gid, None)

    def active(self, now: float) -> list[dict[str, Any]]:
        """Parties encore valides (lecture seule : l'expiration réelle se fait au passage du suivi)."""
        return sorted((s for s in self.games.values() if now - float(s.get("seen") or 0) <= TTL),
                      key=lambda s: -float(s.get("seen") or 0))


def elapsed(snap: dict[str, Any], now: float) -> int:
    """Durée de jeu (secondes) à `now` : depuis gameStartTime si connu, sinon durée relevée + temps écoulé."""
    start = int(snap.get("st") or 0) / 1000
    if start > 0 and start <= now + 60:
        return max(0, int(now - start))
    return max(0, int(snap.get("ln") or 0) + int(now - float(snap.get("seen") or now)))


def clock(seconds: int) -> str:
    seconds = max(0, int(seconds))
    h, rest = divmod(seconds, 3600)
    return f"{h}:{rest // 60:02d}:{rest % 60:02d}" if h else f"{rest // 60:02d}:{rest % 60:02d}"


def estimate(blue: int | None, red: int | None) -> int | None:
    """Avantage estimé de l'équipe bleue (% entier), d'après l'écart de rang moyen ; logistique bornée 35–65 %.
    None si l'une des équipes n'a aucun rang connu."""
    if blue is None or red is None:
        return None
    p = 100 / (1 + math.exp(-(blue - red) / EST_SCALE))
    return int(round(min(EST_MAX, max(EST_MIN, p))))


def _rank_view(entry: dict[str, Any] | None) -> dict[str, Any]:
    """entry : {"tier","div","lp","w","l"} ou None (inconnu) → affichage."""
    if entry is None:
        return {**ranks.display(None, known=False), "lp": None, "wr": None, "pts": None, "known": False}
    tier = (entry.get("tier") or "").upper()
    d = ranks.display(tier, entry.get("div"), entry.get("lp"))
    wr = logic.winrate(entry.get("w"), entry.get("l"))
    pts = logic.rank_points(tier, entry.get("div"), entry.get("lp"))
    return {**d, "tier": tier, "lp": entry.get("lp") if tier in logic.TIERS else None,
            "wr": None if wr is None else round(wr), "pts": pts, "known": True,
            "games": int(entry.get("w") or 0) + int(entry.get("l") or 0)}


def _entry(puuid: str, rows: dict[str, dict[str, Any]], cached: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    """Rang solo connu d'un joueur (compte lié visible : sa ligne ; sinon cache des rangs) ou None (inconnu)."""
    row = rows.get(puuid)
    if row is not None:
        known = row.get("rank_updated_at") is not None or row.get("solo_tier")
        return ({"tier": row.get("solo_tier") or "", "div": row.get("solo_division"), "lp": row.get("solo_lp"),
                 "w": row.get("solo_wins"), "l": row.get("solo_losses")} if known else None)
    c = cached.get(puuid)
    return ({"tier": c.get("tier") or "", "div": c.get("division"), "lp": c.get("lp"),
             "w": c.get("wins"), "l": c.get("losses")} if c else None)


def _avg(views: list[dict[str, Any]]) -> tuple[int | None, str]:
    pts = [v["pts"] for v in views if v.get("pts") is not None]
    if not pts:
        return None, "?"
    avg = round(sum(pts) / len(pts))
    return avg, logic.value_to_rank_label(avg)


def _part(site: "Site", p: dict[str, Any]) -> dict[str, Any]:
    """Faux participant au format du détail de partie, pour réutiliser les sorts et runes existants."""
    s = p.get("s") or [None, None]
    perks = {"p": [p.get("ps"), p.get("k")], "s": [p.get("ss")]} if p.get("k") else {}
    return {"summoner1Id": s[0] if len(s) > 0 else None, "summoner2Id": s[1] if len(s) > 1 else None, "perks": perks}


def _spells_runes(site: "Site", p: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    try:
        part = _part(site, p)
        spells = [{"name": x["name"], "icon": x["icon"]} for x in matchview._spells(site, part)]
        runes = [{"name": x["name"], "icon": x["icon"], "title": x["title"]} for x in matchview._runes(site, part)]
        return spells, runes
    except Exception:  # noqa: BLE001 — donnée incomplète : pas d'icônes
        return [], []


def _team_view(site: "Site", snap: dict[str, Any], team: int, owners: dict[str, str], hidden: set[str],
               cached: dict[str, dict[str, Any]], rows: dict[str, dict[str, Any]],
               bank: dict[str, str] | None = None) -> dict[str, Any]:
    players, views = [], []
    for p in snap.get("pl") or []:
        if p.get("t") != team:
            continue
        puuid = p.get("u") or ""
        champ = site.champ({"champion_id": p.get("c"), "champion": ""}, bank)
        spells, runes = _spells_runes(site, p)
        is_hidden = puuid in hidden
        uid = owners.get(puuid)
        member = site.player(uid) if uid and uid in site.by_uid else None
        if is_hidden:
            rank = _rank_view(None)
            name = _("Joueur masqué")
        else:
            entry = _entry(puuid, rows, cached)
            rank = _rank_view(entry)
            name = p.get("r") or _("Joueur")
        views.append(rank)
        players.append({"champ": champ, "spells": spells, "runes": runes, "name": name, "rank": rank,
                        "member": ({"name": member["name"], "url": member["url"]} if member and not is_hidden else None)})
    avg, label = _avg(views)
    return {"players": players, "avg": avg, "avg_label": label, "views": views}


def _bans(site: "Site", snap: dict[str, Any], team: int, bank: dict[str, str] | None = None) -> list[dict[str, Any]]:
    return [site.champ({"champion_id": c, "champion": ""}, bank) for c, t in snap.get("bans") or [] if t == team]


def _kfmt(n: int) -> str:
    return localize_number(f"{int(n):,}")


def result(site: "Site", match_id: str, owners: dict[str, str], hidden: set[str] | frozenset[str] = frozenset()) -> dict[str, Any]:
    """Résultat d'une partie terminée, lu dans la partie enregistrée (lol_matches) : équipes gagnante/perdante, kills et or
    par équipe, durée finale, résultat de chaque membre visible. ``state`` : « win » (vainqueur connu), « remake » ou
    « unknown » (données absentes ou incomplètes : message neutre). Aucun puuid dans le résultat."""
    data = (getattr(site, "_data", None) or {}).get(match_id) or {}
    info = data.get("info") or {}
    parts = [p for p in info.get("participants") or [] if isinstance(p, dict)]
    res: dict[str, Any] = {"state": "unknown", "winner": None, "label": "", "detail": _("Résultat en cours de récupération."),
                           "duration": "", "members": [], "blue": None, "red": None}
    if not parts:
        return res
    stats = {}
    for tid, side in ((100, "blue"), (200, "red")):
        mine = [p for p in parts if p.get("teamId") == tid]
        kills, gold = sum(int(p.get("kills") or 0) for p in mine), sum(int(p.get("goldEarned") or 0) for p in mine)
        stats[side] = {"kills": kills, "gold": gold, "gold_txt": _kfmt(gold), "win": None,
                       "name": _("Équipe bleue") if side == "blue" else _("Équipe rouge")}
    wins = {t.get("teamId"): t.get("win") for t in info.get("teams") or [] if isinstance(t, dict) and t.get("win") is not None}
    for tid, side in ((100, "blue"), (200, "red")):
        if tid in wins:
            stats[side]["win"] = bool(wins[tid])
        else:
            vals = [p.get("win") for p in parts if p.get("teamId") == tid and p.get("win") is not None]
            if vals:
                stats[side]["win"] = bool(vals[0])
    res.update(blue=stats["blue"], red=stats["red"], duration=logic.format_duration(logic.duration_seconds(info)))
    mem = []
    seen: set[str] = set()
    for p in parts:
        uid = owners.get(p.get("puuid") or "")
        if uid and uid in site.by_uid and uid not in seen and p.get("puuid") not in hidden:
            seen.add(uid)
            mem.append({"name": site.player(uid)["name"], "win": bool(p.get("win"))})
    if any(p.get("gameEndedInEarlySurrender") for p in parts):
        res.update(state="remake", detail=_("Partie annulée (remake) : aucun vainqueur."), members=[{**m, "win": None} for m in mem])
        return res
    b, r = stats["blue"]["win"], stats["red"]["win"]
    winner = "blue" if b is True and r is not True else ("red" if r is True and b is not True else None)
    if winner is None and b is False and r is None:
        winner = "red"
    if winner is None and r is False and b is None:
        winner = "blue"
    if winner is None:
        return res
    loser = "red" if winner == "blue" else "blue"
    stats[winner]["win"], stats[loser]["win"] = True, False
    res.update(state="win", winner=winner, members=mem,
               label=_("VICTOIRE DE L'ÉQUIPE BLEUE") if winner == "blue" else _("VICTOIRE DE L'ÉQUIPE ROUGE"), detail="")
    return res


async def build(site: "Site", cache: LiveCache, now: float) -> dict[str, Any]:
    """Données de la page : parties en cours (membres masqués exclus), parties tout juste terminées, 5 dernières
    parties de la communauté. Aucun puuid, aucun identifiant Discord dans le résultat."""
    from . import public
    m = site.module
    await cache.load(m.repo, now)
    owners = {r["puuid"]: r["user_id"] for r in site.visible_accounts if r["user_id"] in site.by_uid}
    rows = {r["puuid"]: r for r in site.visible_accounts}
    known_matches = {g["match_id"] for g in site.games}
    games = []
    bank: dict[str, str] = {}
    snaps = cache.active(now)
    outsiders = [p["u"] for s in snaps[:MAX_GAMES] for p in s.get("pl") or []
                 if p.get("u") and p["u"] not in rows and p["u"] not in site.hidden_puuids]
    try:
        cached = await m.repo.get_ranks(outsiders)
    except Exception:  # noqa: BLE001 — les rangs ne doivent jamais casser la page
        cached = {}
    for snap in snaps:
        if len(games) >= MAX_GAMES:
            break
        present = [p["u"] for p in snap.get("pl") or [] if p.get("u") in owners]
        if not present:
            continue  # que des comptes masqués (ou plus liés) : la partie n'apparaît pas
        card = _card(site, snap, owners, cached, rows, now, bank)
        games.append(card)
        if card.get("pre"):  # mesure : la prédiction affichée est conservée puis jugée à la fin de la partie
            await predictions.record_live(m.repo, snap, card["pre"], now)
    await predictions.resolve_pending(m.repo, now)
    ended = []
    for gid, d in list(cache.drops.items()):
        snap = d["snap"]
        mid = snap["id"]
        if mid not in known_matches or not any(p.get("u") in owners for p in snap.get("pl") or []):
            continue
        if d.get("ended_at") is None:
            d["ended_at"] = now
        if now - d["ended_at"] > ENDED_SHOW:
            continue
        card = _card(site, snap, owners, cached, rows, now, bank)
        card.update(ended=True, url=f"{public.BASE}/partie/{mid}", res=result(site, mid, owners, hidden=site.hidden_puuids))
        ended.append(card)
    recent = []
    feed, _ = public._feed(site, 1)
    for g in feed[:5]:
        champ = site.champ(g, bank, role=logic.position_name(g.get("position")), level=g.get("level"),
                           kda=(int(g.get("kills") or 0), int(g.get("deaths") or 0), int(g.get("assists") or 0)))
        recent.append({"p": g["p"], "champ": champ, "state": g["state"], "result": g["result"], "when": g["when"],
                       "queue": g.get("queue") or "", "url": g["url"], "badge": g.get("badge")})
    site.warm()
    return {"games": games, "ended": ended, "recent": recent, "now": int(now), "bank": bank}


def _card(site: "Site", snap: dict[str, Any], owners: dict[str, str], cached: dict[str, dict[str, Any]],
          rows: dict[str, dict[str, Any]], now: float, bank: dict[str, str] | None = None) -> dict[str, Any]:
    from . import public
    hidden = site.hidden_puuids
    blue = _team_view(site, snap, 100, owners, hidden, cached, rows, bank)
    red = _team_view(site, snap, 200, owners, hidden, cached, rows, bank)
    uids = {owners[p["u"]] for p in snap.get("pl") or [] if p.get("u") in owners}
    pre = winprob.prematch(blue.pop("views"), red.pop("views"))  # rangs déjà en cache : aucun appel Riot
    secs = elapsed(snap, now)
    qname = logic.queue_name(snap.get("q"), snap.get("m"))
    mode = public.mode_of(snap.get("q"))
    return {"key": str(snap.get("id") or ""), "queue": qname, "mode": mode, "elapsed": secs, "clock": clock(secs), "blue": blue, "red": red,
            "bans_blue": _bans(site, snap, 100, bank), "bans_red": _bans(site, snap, 200, bank),
            "friends": len(uids) > 1, "badge": _("Partie entre amis") if len(uids) > 1 else None,
            "pre": pre, "odds": pre["blue"] if pre else None, "ended": False, "url": None}


#: au plus un jugement de fond toutes les N secondes (les passages du suivi sont rapprochés)
JUDGE_EVERY = 20.0


async def predict(repo: Any, snap: dict[str, Any]) -> dict[str, Any] | None:
    """Prédiction d'avant-partie d'un instantané, d'après les rangs DÉJÀ connus (comptes liés, cache des rangs) : aucun
    appel Riot. Mêmes règles que la page : un joueur masqué compte comme inconnu ; une partie sans aucun membre visible
    n'a pas de prédiction."""
    everyone = await repo.all()
    hidden_users, hidden_accounts = await repo.hidden_ids(), await repo.hidden_puuids()
    hidden = {r["puuid"] for r in everyone if r["user_id"] in hidden_users or r["puuid"] in hidden_accounts}
    rows = {r["puuid"]: r for r in everyone if r["puuid"] not in hidden}
    pl = [p for p in snap.get("pl") or [] if p.get("t") in (100, 200)]
    if not any(p.get("u") in rows for p in pl):
        return None
    outsiders = [p["u"] for p in pl if p.get("u") and p["u"] not in rows and p["u"] not in hidden]
    try:
        cached = await repo.get_ranks(outsiders)
    except Exception:  # noqa: BLE001
        cached = {}
    teams: dict[int, list[dict[str, Any]]] = {100: [], 200: []}
    for p in pl:
        u = p.get("u") or ""
        teams[p["t"]].append(_rank_view(None if u in hidden else _entry(u, rows, cached)))
    return winprob.prematch(teams[100], teams[200])


async def track_prediction(repo: Any, snap: dict[str, Any], now: float) -> bool:
    """Enregistre ou met à jour la prédiction de la partie en cours (une ligne par partie, figée une fois jugée). Jamais
    de prédiction rétroactive : une partie déjà terminée en base n'est ni créée ni modifiée."""
    try:
        if await repo.has_match(str(snap.get("id") or "")):
            return False
        pre = await predict(repo, snap)
        if not pre:
            return False
        await predictions.record_live(repo, snap, pre, now)
        return True
    except Exception:  # noqa: BLE001 — une mesure ne doit jamais casser le suivi
        return False


async def judge_background(module: Any, now: float, force: bool = False) -> int:
    """Juge les prédictions dont la partie terminée est en base (sans dépendre d'une visite) ; limité dans le temps."""
    last = getattr(module, "_pred_judged_at", None)
    if not force and last is not None and now - last < JUDGE_EVERY:
        return 0
    module._pred_judged_at = now
    return await predictions.resolve_pending(module.repo, now)


async def record(module: Any, row: dict[str, Any], game: dict[str, Any] | None, now: float) -> None:
    """Appelé par le suivi pour un compte lié contrôlé : met à jour le cache (ne lève jamais)."""
    try:
        cache = module.live_cache
        repo = module.repo
        await cache.load(repo, now)
        puuid, platform = row["puuid"], row["platform"]
        if game and game.get("gameId"):
            players = {p.get("puuid") for p in game.get("participants") or []}
            tracked = [r["puuid"] for r in await repo.all() if r["puuid"] in players]
            snap = snapshot(game, platform, tracked or [puuid], now)
            await cache.seen(repo, snap, now)
            # rangs des autres joueurs : chargement de fond plafonné (ranks.py), jamais depuis une requête
            others = [p for p in players if p and p not in tracked]
            if others:
                ranks.loader(module).spawn("live_" + snap["id"], platform, others)
            await cache.missed(repo, puuid, snap["id"], now)
            await track_prediction(repo, snap, now)  # mesure continue : sans attendre une visite de la page
        else:
            await cache.missed(repo, puuid, None, now)
        await judge_background(module, now)
    except Exception:  # noqa: BLE001
        import logging
        logging.getLogger("discordiabot.lol").exception("lol : cache des parties en cours")  # i18n: ok (motif, clé ou journal)
