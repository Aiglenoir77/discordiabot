"""Page Analyse d'un joueur : résumé rédigé, sommaire, pastilles d'échantillon, données de la carte à partager.

Fonctions PURES (ni réseau, ni base). Tout texte est produit par des règles à partir de chiffres déjà calculés : jamais de
cause avancée, jamais de chiffre arrondi à l'avantage du joueur. Voir ``profile.py`` pour les notes.
"""
from __future__ import annotations

from typing import Any

from . import analytics, profile as prof
from discordiabot.i18n import _, lazy_gettext, localize_number, ngettext

#: sommaire : (ancre, libellé court)
SECTIONS = (("resume", lazy_gettext("Résumé")), ("coach", lazy_gettext("Coach IA")), ("evolution", lazy_gettext("Évolution")), ("comparaison", lazy_gettext("Comparaison")), ("radar", lazy_gettext("Profil")),
            ("axes", lazy_gettext("Axes")), ("fines", lazy_gettext("Stats fines")), ("observations", "Observations"), ("lane", "Lane"), ("chaleur", lazy_gettext("Cartes")),
            ("builds", "Builds"), ("duels", lazy_gettext("Duels")), ("maitrise", lazy_gettext("Maîtrise")), ("methode", lazy_gettext("Méthode")))


def num(v: float | int | None, dec: int = 0, signed: bool = False) -> str:
    """Nombre à la française (virgule, espace fine) ; ``n/d`` si absent."""
    if v is None:
        return "n/d"
    out = f"{v:+,.{dec}f}" if signed else f"{v:,.{dec}f}"
    return localize_number(out).replace("-", "−")


def plural(n: int, one: str, many: str | None = None) -> str:
    return one if n in (0, 1) else (many or one + "s")


def toc(show_compare: bool) -> list[dict[str, str]]:
    return [{"id": i, "label": lbl} for i, lbl in SECTIONS if show_compare or i != "comparaison"]


def sample(n: int, detail: str = "", unit: str | None = None) -> dict[str, Any]:
    """Pastille d'échantillon d'une section : effectif, niveau (ok / low / none) et précision éventuelle."""
    level = "none" if n <= 0 else ("low" if n < prof.LOW_SAMPLE else "ok")
    return {"n": n, "level": level, "text": (f"{n} {plural(n, unit)}" if unit else ngettext("%(n)s partie", "%(n)s parties", n)) + (f" · {detail}" if detail else "")}


def scope_text(n: int, queue: str, champion: str) -> str:
    base = _("%(n)s dernière%(v)s partie%(v)s", n=n, v='s' if n > 1 else '')
    extra = []
    if queue != "all":
        extra.append(prof.QUEUE_LABELS[queue].lower())
    if champion:
        extra.append(champion)
    return base + (f" ({', '.join(extra)})" if extra else "")


def tldr(name: str, pf: dict[str, Any], evo: dict[str, Any] | None, queue: str, champion: str,
         obs: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """« En 10 secondes » : 4 à 6 phrases par règles. ``ok`` faux quand il y a trop peu de parties (une seule phrase,
    sans note). Les chiffres sont ceux de la page ; aucune cause n'est avancée."""
    n = pf["games"]
    b = pf["banner"]
    lines: list[dict[str, str]] = []
    if pf["insufficient"]:
        lines.append({"k": "form", "text": (_("%(n)s partie%(v)s exploitable%(v)s sur %(scope_text)s : il en faut au moins %(min_games)s pour un résumé fiable.", n=n, v='s' if n > 1 else '', scope_text=scope_text(pf['requested'], queue, champion), min_games=pf['min_games'])) if n else
                      _("Aucune partie exploitable sur %(scope_text)s.", scope_text=scope_text(pf['requested'], queue, champion))})
        return {"ok": False, "lines": lines}
    kda = _("parfait") if b["kda"] is None else num(b["kda"], 2)
    lines.append({"k": "form", "text": _("Sur %(scope_text)s : %(wins)s %(plural)s et %(losses)s %(plural_2)s (%(winrate)s %% de victoires), KDA %(kda)s.", scope_text=scope_text(n, queue, champion), wins=b['wins'], plural=ngettext("victoire", "victoires", b['wins']), losses=b['losses'], plural_2=ngettext("défaite", "défaites", b['losses']), winrate=b['winrate'], kda=kda)
                  + (_(" Poste le plus joué : %(label)s (%(games)s %(plural)s).", label=b['role']['label'], games=b['role']['games'], plural=ngettext("partie", "parties", b['role']['games'])) if b.get("role") else "")})
    if evo and evo["available"]:
        wr, kd = evo["winrate"], evo["kda"]
        bits = []
        if wr["delta"] is not None:
            bits.append(_("taux de victoires %(num)s points (%(prev)s %% → %(cur)s %%)", num=num(wr['delta'], 0 if float(wr['delta']).is_integer() else 1, True), prev=wr['prev'], cur=wr['cur']))
        if kd["delta"] is not None:
            bits.append(f"KDA {num(kd['prev'], 2)} → {num(kd['cur'], 2)}")
        moves = []
        if evo["best"]:
            moves.append(_("plus forte hausse : %(label)s (%(num)s)", label=evo['best']['label'], num=num(evo['best']['delta'], 0, True)))
        if evo["worst"]:
            moves.append(_("plus forte baisse : %(label)s (%(num)s)", label=evo['worst']['label'], num=num(evo['worst']['delta'], 0, True)))
        lines.append({"k": "trend", "text": _("Face aux %(prev_games)s parties précédentes : ", prev_games=evo['prev_games']) + ", ".join(bits + moves)
                      + _(". Ce sont des écarts mesurés entre deux périodes, pas une explication.")})
    elif evo and evo.get("reason"):
        lines.append({"k": "trend", "text": _("Évolution : ") + evo["reason"]})
    s, w = pf.get("strong"), pf.get("weak")
    if s:
        lines.append({"k": "strong", "text": _("Point fort : %(label)s, %(score)s/100 ", label=s['label'], score=s['score'])
                      + (_("(%(gap)s points au-dessus des adversaires).", gap=s['gap']) if s["gap"] > 0 else _("(proche de la référence)."))})
    if w:
        lines.append({"k": "weak", "text": _("À travailler : %(label)s, %(score)s/100 ", label=w['label'], score=w['score'])
                      + (_("(%(v)s points sous les adversaires).", v=-w['gap']) if w["gap"] < 0 else _("(aucun axe sous la référence)."))})
    for o in (obs or [])[:2]:
        lines.append({"k": "obs", "text": _("À noter : %(text)s", text=o['text'])})
    if pf.get("style"):
        lines.append({"k": "style", "text": _("Style de jeu : %(name)s. %(reason)s", name=pf['style']['name'], reason=pf['style']['reason'])})
    return {"ok": True, "lines": lines}


def reasons(*, lane_games: int, games: int, obj_games: int, heat_games: int, heat_recent: int,
            backfilling: bool, fine_games: int | None = None) -> dict[str, str]:
    """Pour chaque donnée manquante, comment elle se remplit (texte prêt à afficher ; vide si rien ne manque)."""
    out: dict[str, str] = {}
    how_tl = (_("Le rattrapage de fond charge les chronologies manquantes, quelques parties à la fois, dans la limite du budget Riot") if backfilling else _("Les chronologies se chargent à l'ouverture de la page d'une partie ou par le rattrapage de fond")) + _(" ; les prochaines parties recevront la leur dès leur enregistrement.")
    if games and lane_games < games:
        out["lane"] = _("%(v)s partie%(v_2)s sans chronologie. ", v=games - lane_games, v_2='s' if games - lane_games > 1 else '') + how_tl
    if games and obj_games < games:
        out["objectives"] = (_("%(v)s partie%(v_2)s sans détail d'objectifs : il se charge à l'ouverture de la page d'une partie ou par le rattrapage de fond.", v=games - obj_games, v_2='s' if games - obj_games > 1 else ''))
    if fine_games is not None and games and fine_games < games:
        miss = games - fine_games
        out["fines"] = (_("%(miss)s partie%(v)s sans statistiques fines : stockées à l'ancien format ou jamais chargées en détail, elles sont rechargées une seule fois par le rattrapage de fond (dans la limite du budget Riot) ou à l'ouverture de leur page.", miss=miss, v='s' if miss > 1 else ''))
    if heat_recent and heat_games < heat_recent:
        out["heat"] = (_("%(v)s partie%(v_2)s sans chronologie avec positions. Les anciennes chronologies ne sont pas rechargées : seules les prochaines parties enregistrées alimenteront les cartes.", v=heat_recent - heat_games, v_2='s' if heat_recent - heat_games > 1 else ''))
    return out


# --- carte à partager ------------------------------------------------------------------------------------------------
def card_data(name: str, pf: dict[str, Any], queue: str, champ_icons: dict[str, bytes | None] | None = None) -> dict[str, Any]:
    """Données de ``card.render_analysis_card`` : tout vient du profil déjà calculé (aucun puuid)."""
    champ_icons = champ_icons or {}
    rd = pf["radar"]
    b = pf["banner"]
    return {"name": name, "rank": (b.get("rank") or {}).get("text") or _("Non classé"), "tier": (b.get("rank") or {}).get("tier"),
            "queue": prof.QUEUE_LABELS.get(queue, ""), "games": pf["games"], "winrate": b["winrate"], "kda": b["kda"],
            "axes": [{"label": a["label"], "score": a["score"]} for a in rd["axes"]] if rd else [],
            "style": (pf.get("style") or {}).get("name"), "strong": pf.get("strong"), "weak": pf.get("weak"),
            "champions": [{"name": c["champion"], "games": c["games"], "winrate": c["winrate"], "icon": champ_icons.get(c["champion"])}
                          for c in b["champions"][:3]],
            "insufficient": pf["insufficient"], "min_games": pf["min_games"]}


def kda_label(v: float | None) -> str:
    return _("parfait") if v is None else num(v, 2)


__all__ = ["SECTIONS", "num", "toc", "sample", "scope_text", "tldr", "reasons", "card_data", "analytics"]
