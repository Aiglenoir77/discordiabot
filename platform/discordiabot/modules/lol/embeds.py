"""Embeds Discord du module League of Legends (profil, partie, récap, live, classement, équipes)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import discord

from . import logic
from discordiabot.i18n import _, ngettext, ordinal

FOOTER = "League of Legends · DiscordiaBot"


def add_link(e: discord.Embed, label: str, url: str | None) -> discord.Embed:
    """Titre cliquable + ligne « [label](url) » en fin de description ; sans effet si url est vide."""
    if url:
        e.url = url
        e.description = ((e.description + "\n") if e.description else "") + f"[{label}]({url})"
    return e


def _name(row: dict[str, Any] | None) -> str:
    if not row:
        return "?"
    if row.get("acct"):  # membre ayant plusieurs comptes : on annonce le compte joué
        return row["acct"]
    return row.get("display_name") or row.get("game_name") or "?"


def _ts(ts: float | None) -> datetime | None:
    return datetime.fromtimestamp(ts, timezone.utc) if ts else None


def _compact(n: int) -> str:
    if n >= 1_000_000:
        return logic.fmt_num(n / 1_000_000, 1) + " M"
    if n >= 10_000:
        return f"{round(n / 1000)} k"
    return logic.fmt_num(n)


def profile(data: dict[str, Any], dd: Any) -> discord.Embed:
    acc = data["account"]
    solo = logic.entry_for(data.get("entries"), logic.QUEUE_SOLO)
    flex = logic.entry_for(data.get("entries"), logic.QUEUE_FLEX)
    color = logic.TIER_COLOR.get((solo or {}).get("tier", ""), logic.ACCENT)
    platform = logic.PLATFORMS.get(data.get("platform") or "", data.get("platform") or "")
    e = discord.Embed(title=logic.format_riot_id(acc.get("gameName"), acc.get("tagLine")), color=color,
                      description=_("Niveau **%(v)s** · %(platform)s", v=data.get('level') or '?', platform=platform))
    if data.get("member_name"):
        e.set_author(name=data["member_name"], icon_url=data.get("member_avatar") or None)
    icon = dd.profile_icon(data.get("icon"))
    if icon:
        e.set_thumbnail(url=icon)
    for label, entry in ((_("Classée solo/duo"), solo), (_("Classée flexible"), flex)):
        if entry:
            value = (f"{logic.format_rank(entry.get('tier'), entry.get('rank'), entry.get('leaguePoints'), emoji=True)}"
                     f"\n{logic.format_record(entry.get('wins'), entry.get('losses'))}")
        else:
            value = _("Non classé")
        e.add_field(name=label, value=value, inline=True)
    masteries = data.get("masteries") or []
    if masteries:
        lines = [f"**{dd.champion_name(m.get('championId'))}** · niv. {m.get('championLevel', '?')} · "
                 f"{_compact(int(m.get('championPoints') or 0))} pts" for m in masteries[:3]]
        e.add_field(name=_("Meilleures maîtrises"), value="\n".join(lines), inline=False)
    recent = data.get("recent") or []
    if recent:
        lines = [logic.summary_line(s, dd.champion_name(s["champion_id"], s["champion"])) for s in recent[:5]]
        wins = sum(1 for s in recent if s["win"] and not s["remake"])
        e.add_field(name=_("Dernières parties · %(wins)s victoire%(v)s sur %(len)s", wins=wins, v='s' if wins > 1 else '', len=len(recent)),
                    value="\n".join(lines)[:1024], inline=False)
    elif data.get("recent_error"):
        e.add_field(name=_("Dernières parties"), value=data["recent_error"], inline=False)
    e.set_footer(text=FOOTER)
    return e


def match_detail(s: dict[str, Any], who: str, dd: Any) -> discord.Embed:
    champ = dd.champion_name(s["champion_id"], s["champion"])
    color = 0x99AAB5 if s["remake"] else (logic.WIN_COLOR if s["win"] else logic.LOSS_COLOR)
    e = discord.Embed(title=f"{s['result']} · {champ}", color=color,
                      description=f"**{who}** · {s['queue']}{' · ' + logic.position_name(s['position']) if s['position'] else ''}",
                      timestamp=_ts(s["end_ts"]))
    icon = dd.champion_icon(s["champion_id"], s["champion"])
    if icon:
        e.set_thumbnail(url=icon)
    e.add_field(name="KDA", value=f"{s['kills']}/{s['deaths']}/{s['assists']} · {s['kda_text']}")
    e.add_field(name="CS", value=f"{s['cs']} · {logic.fmt_num(s['cs_per_min'], 1)}/min")
    e.add_field(name=_("Dégâts aux champions"), value=logic.fmt_num(s["damage"]))
    e.add_field(name=_("Score de vision"), value=str(s["vision"]))
    e.add_field(name="Participation", value=f"{s['kill_participation']} %")
    e.add_field(name=_("Durée"), value=s["duration_text"])
    if s.get("pentakills"):
        e.add_field(name="Pentakill", value="🔥 " * min(3, s["pentakills"]), inline=False)
    e.set_footer(text=FOOTER)
    return e


def recap(match: dict[str, Any], friends: list[dict[str, Any]], dd: Any) -> discord.Embed:
    """Récap de fin de partie ; plusieurs membres liés dans la même partie → « Partie entre amis »."""
    sums = [(f, logic.summarize(match, f["puuid"])) for f in friends]
    sums = [(f, s) for f, s in sums if s]
    first = sums[0][1]
    teams = {s["team_id"] for _, s in sums}
    if first["remake"]:
        outcome, color = _("Remake"), 0x99AAB5
    elif len(teams) > 1:
        outcome, color = _("Duel entre amis"), logic.ACCENT
    else:
        outcome = _("Victoire") if first["win"] else _("Défaite")
        color = logic.WIN_COLOR if first["win"] else logic.LOSS_COLOR
    if len(sums) > 1:
        title = _("Partie entre amis · %(outcome)s", outcome=outcome)
    else:
        title = _("%(outcome)s de %(name)s", outcome=outcome, name=_name(sums[0][0])) if outcome in (_("Victoire"), _("Défaite")) else f"{outcome} · {_name(sums[0][0])}"
    e = discord.Embed(title=title, color=color, description=f"{first['queue']} · {first['duration_text']}",
                      timestamp=_ts(first["end_ts"]))
    if len(sums) == 1:
        icon = dd.champion_icon(first["champion_id"], first["champion"])
        if icon:
            e.set_thumbnail(url=icon)
    for f, s in sums:
        champ = dd.champion_name(s["champion_id"], s["champion"])
        mark = "" if len(teams) == 1 else (" 🟦" if s["win"] else " 🟥")
        value = (_("**%(kills)s/%(deaths)s/%(assists)s** · %(kda_text)s\n%(fmt_num)s CS/min · %(fmt_num_2)s dégâts · vision %(vision)s", kills=s['kills'], deaths=s['deaths'], assists=s['assists'], kda_text=s['kda_text'], fmt_num=logic.fmt_num(s['cs_per_min'], 1), fmt_num_2=logic.fmt_num(s['damage']), vision=s['vision']))
        if s.get("pentakills"):
            value += "\n🔥 Pentakill"
        e.add_field(name=f"{_name(f)} · {champ}{mark}"[:256], value=value, inline=len(sums) > 1)
    e.set_footer(text=_("Récap automatique · /lol notifications pour l'activer ou le couper"))
    return e


def _rank_text(entry: dict[str, Any] | None) -> str:
    """Entrée solo → « 🟡 Or II · 57 LP · 54 % » ; {} = non classé ; None = inconnu (« ? »)."""
    if entry is None:
        return "?"
    if not entry:
        return _("Non classé")
    text = logic.format_rank(entry.get("tier"), entry.get("rank"), entry.get("leaguePoints"), emoji=True)
    wr = logic.winrate(entry.get("wins"), entry.get("losses"))
    return text + (f" · {wr:.0f} %" if wr is not None else "")


def team_average(players: list[dict[str, Any]], ranks: dict[str, Any]) -> str:
    """Moyenne des rangs connus d'une équipe (non classés et inconnus exclus)."""
    pts = [logic.rank_points(e.get("tier"), e.get("rank"), e.get("leaguePoints"))
           for e in (ranks.get(p.get("puuid")) for p in players) if e]
    pts = [x for x in pts if x is not None]
    return logic.value_to_rank_label(round(sum(pts) / len(pts))) if pts else "?"


def live(game: dict[str, Any], friends: list[dict[str, Any]], dd: Any,
         ranks: dict[str, Any] | None = None) -> discord.Embed:
    """Carte de partie en cours : 10 joueurs par équipe, champion, rang solo et taux de victoire, membres en gras."""
    names = [_name(f) for f in friends] or ["?"]
    who = names[0] if len(names) == 1 else _("%(first)s et %(last)s", first=", ".join(names[:-1]), last=names[-1])
    queue = logic.queue_name(game.get("gameQueueConfigId"), game.get("gameMode"))
    start = int(game.get("gameStartTime") or 0) // 1000
    desc = queue + (_(" · commencée <t:%(start)s:R>", start=start) if start else "")
    e = discord.Embed(title=_("%(who)s est en partie", who=who) if len(names) == 1 else _("%(who)s sont en partie", who=who), color=logic.ACCENT, description=desc)
    friend_puuids = {f["puuid"] for f in friends}
    for team_id, label in ((100, _("🟦 Équipe bleue")), (200, _("🟥 Équipe rouge"))):
        players = [p for p in game.get("participants") or [] if p.get("teamId") == team_id]
        if not players:
            continue
        lines = []
        for p in players:
            champ = dd.champion_name(p.get("championId"))
            pname = (p.get("riotId") or "").split("#")[0] or _("Joueur")
            line = f"{champ} · {pname}"
            if ranks is not None:
                line += f" · {_rank_text(ranks.get(p.get('puuid')))}"
            lines.append(f"**▸ {line}**" if p.get("puuid") in friend_puuids else line)
        name = label + (_(" · moyenne %(team_average)s", team_average=team_average(players, ranks)) if ranks is not None else "")
        e.add_field(name=name[:256], value="\n".join(lines)[:1024], inline=False)
    if ranks is not None:
        pre = prematch_text(game, ranks)
        if pre:
            e.add_field(name=_("🔮 Chances de victoire (estimation)"), value=pre, inline=False)
    e.set_footer(text=FOOTER)
    return e


def _prematch_player(entry: dict[str, Any] | None) -> dict[str, Any]:
    if not entry:
        return {}
    wins, losses = entry.get("wins"), entry.get("losses")
    return {"pts": logic.rank_points(entry.get("tier"), entry.get("rank"), entry.get("leaguePoints")),
            "wr": logic.winrate(wins, losses), "games": int(wins or 0) + int(losses or 0)}


def prematch_text(game: dict[str, Any], ranks: dict[str, Any]) -> str | None:
    """Ligne de prédiction avant partie d'après les rangs déjà chargés ; None si les rangs manquent."""
    from . import winprob
    sides = {100: [], 200: []}
    for p in game.get("participants") or []:
        if p.get("teamId") in sides:
            sides[p["teamId"]].append(_prematch_player(ranks.get(p.get("puuid"))))
    res = winprob.prematch(sides[100], sides[200])
    if not res:
        return None
    n = round(res["blue"] / 10)
    bar = "🟦" * n + "🟥" * (10 - n)
    return (_("%(bar)s\n🟦 **%(blue)s %%** · 🟥 **%(red)s %%**\n*Estimation d'après les rangs et taux de victoire (%(known)s/%(total)s rangs connus), pas une certitude.*", bar=bar, blue=res['blue'], red=res['red'], known=res['known'], total=res['total']))


def live_ended(old: discord.Embed | None, outcome: str, duration: str, link: str | None) -> discord.Embed:
    """Annonce « en partie » modifiée à la fin : résultat, durée et lien vers le récap ; équipes conservées."""
    color = {_("Victoire"): logic.WIN_COLOR, _("Défaite"): logic.LOSS_COLOR}.get(outcome, 0x99AAB5)
    e = old.copy() if old is not None else discord.Embed()
    e.title = _("Partie terminée : %(outcome)s", outcome=outcome)
    e.colour = color
    e.description = _("Durée %(duration)s", duration=duration) + (_(" · [voir le récap](%(link)s)", link=link) if link else "")
    return e


def live_detail(game: dict[str, Any], who: str, puuid: str, dd: Any,
                ranks: dict[str, Any] | None = None) -> discord.Embed:
    e = live(game, [{"display_name": who, "puuid": puuid}], dd, ranks=ranks)
    length = int(game.get("gameLength") or 0)
    if length > 0:
        e.add_field(name=_("Durée"), value=logic.format_duration(length), inline=False)
    return e


def rank_change(row: dict[str, Any], kind: str, tier: str, division: str | None, lp: int | None) -> discord.Embed:
    label = logic.format_rank(tier, division, emoji=True)
    if kind == "promotion":
        title, color = _("📈 %(name)s passe %(label)s", name=_name(row), label=label), logic.TIER_COLOR.get(tier, logic.ACCENT)
    elif kind == "relegation":
        title, color = _("📉 %(name)s redescend en %(label)s", name=_name(row), label=label), 0x99AAB5
    else:
        title, color = _("🎯 %(name)s est classé %(label)s", name=_name(row), label=label), logic.TIER_COLOR.get(tier, logic.ACCENT)
    e = discord.Embed(title=title[:256], color=color,
                      description=_("Classée solo/duo · %(int)s LP", int=int(lp or 0)))
    e.set_footer(text=FOOTER)
    return e


def leaderboard(ranked: list[dict[str, Any]], unranked: list[dict[str, Any]], guild_name: str) -> discord.Embed:
    e = discord.Embed(title=_("Classement League of Legends · %(guild_name)s", guild_name=guild_name), color=logic.ACCENT)
    if not ranked:
        e.description = _("Aucun membre lié n'est classé en solo/duo pour l'instant.")
    else:
        medals = {1: "🥇", 2: "🥈", 3: "🥉"}
        lines = []
        for r in ranked[:20]:
            pos = medals.get(r["rank"], f"`{r['rank']:>2}`")
            wr = f" · {logic.fmt_num(r['winrate'])} %" if r["winrate"] is not None else ""
            lines.append(f"{pos} **{_name(r)}** · {logic.TIER_EMOJI.get(r['solo_tier'], '')} {r['label']} · "
                         f"{int(r.get('solo_lp') or 0)} LP{wr}")
        e.description = "\n".join(lines)[:4000]
    if unranked:
        e.add_field(name=_("Non classés"), value=", ".join(_name(r) for r in unranked[:30])[:1024], inline=False)
    e.set_footer(text=_("Classée solo/duo · /lol lier pour apparaître"))
    return e


def teams(sol: dict[str, Any], index: int, total: int) -> discord.Embed:
    e = discord.Embed(title=_("Équipes équilibrées"), color=logic.ACCENT,
                      description=_("Écart de valeur : **%(diff)s** points", diff=sol['diff'])
                                  + (_(" · postes non couverts : %(role_gaps)s", role_gaps=sol['role_gaps']) if sol.get("role_gaps") else ""))
    for key, label in (("blue", _("🟦 Équipe bleue")), ("red", _("🟥 Équipe rouge"))):
        avg = sol[f"{key}_avg"]
        lines = [f"**{p['name']}** · {p.get('label') or logic.value_to_rank_label(p['value'])}" for p in sol[key]]
        e.add_field(name=_("%(label)s · moyenne %(value_to_rank_label)s", label=label, value_to_rank_label=logic.value_to_rank_label(avg)), value="\n".join(lines)[:1024] or "—")
    e.set_footer(text=_("Répartition %(v)s sur %(total)s · non classés comptés à la valeur moyenne réglée", v=index + 1, total=total))
    return e


def weekly(stats: dict[str, Any]) -> discord.Embed:
    e = discord.Embed(title=_("Récap de la semaine · League of Legends"), color=logic.ACCENT,
                      description=_("%(games)s partie%(v)s suivie%(v)s pour %(players)s membre%(v_2)s.", games=stats['games'], v='s' if stats['games'] > 1 else '', players=stats['players'], v_2='s' if stats['players'] > 1 else ''))
    if stats.get("best_kda"):
        b = stats["best_kda"]
        e.add_field(name=_("Meilleur KDA"), value=_("<@%(user_id)s> · %(fmt_num)s (%(games)s parties)", user_id=b['user_id'], fmt_num=logic.fmt_num(b['ratio'], 2), games=b['games']))
    if stats.get("most_wins"):
        b = stats["most_wins"]
        e.add_field(name=_("Plus de victoires"), value=_("<@%(user_id)s> · %(wins)s sur %(games)s", user_id=b['user_id'], wins=b['wins'], games=b['games']))
    if stats.get("best_streak"):
        b = stats["best_streak"]
        e.add_field(name=_("Plus longue série"), value=_("<@%(user_id)s> · %(streak)s victoires d'affilée", user_id=b['user_id'], streak=b['streak']))
    e.set_footer(text=FOOTER)
    return e


def _feat_line(x: dict[str, Any]) -> str:
    return f"{x['emoji']} **{x['label']}**{_(" · légendaire") if x.get('legendary') else ''} · {x['detail']}"


def add_feats(e: discord.Embed, found: list[tuple[dict[str, Any], list[dict[str, Any]]]]) -> discord.Embed:
    """Exploits intégrés au récap de la même partie (un champ court)."""
    lines = [f"<@{f['user_id']}> · {_feat_line(x)}" for f, feats in found for x in feats]
    e.add_field(name="Exploits", value="\n".join(lines)[:1024], inline=False)
    return e


def feats(found: list[tuple[dict[str, Any], list[dict[str, Any]]]]) -> discord.Embed:
    """Embed dédié et court (récaps désactivés)."""
    legendary = any(x.get("legendary") for _, fs in found for x in fs)
    first = found[0][1][0]
    title = _("%(emoji)s %(label)s de %(name)s", emoji=first["emoji"], label=first["label"], name=_name(found[0][0])) if len(found) == 1 and len(found[0][1]) == 1 \
        else _("Exploits de la partie")
    e = discord.Embed(title=title[:256], color=0xF4C874 if legendary else logic.ACCENT,
                      description="\n".join(f"<@{f['user_id']}> · {_feat_line(x)}" for f, fs in found for x in fs)[:4000])
    e.set_footer(text=FOOTER)
    return e


def feats_overview(data: dict[str, Any], who: str) -> discord.Embed:
    """/lol exploits : compteurs et derniers exploits."""
    e = discord.Embed(title=f"Exploits · {who}"[:256], color=logic.ACCENT)
    counts = data.get("counts") or {}
    if counts:
        e.add_field(name="Compteurs", value=" · ".join(
            f"{logic.FEATS[k][0]} {logic.FEATS[k][1]} : {counts[k]}" for k in logic.FEATS if counts.get(k))[:1024],
            inline=False)
    recent = data.get("recent") or []
    if recent:
        lines = []
        for r in recent[:10]:
            emoji, label, _ignore = logic.FEATS.get(r["feat"], ("•", r["feat"], False))
            lines.append(f"{emoji} **{label}** · {_name(r)} · <t:{int(r['ts'])}:R>")
        e.add_field(name=_("Derniers exploits"), value="\n".join(lines)[:1024], inline=False)
    else:
        e.description = _("Aucun exploit pour l'instant. Le prochain pentakill est peut-être pour ce soir.")
    e.set_footer(text=FOOTER)
    return e


# --- ligue interne -------------------------------------------------------------------------------------
def _signed(v: float | None) -> str:
    if v is None:
        return ""
    v = round(v)
    return f"+{v}" if v >= 0 else str(v)


def league_result(m: dict[str, Any]) -> discord.Embed:
    from . import elo
    winner = m.get("winner")
    e = discord.Embed(title=_("🏆 Ligue interne · partie n° %(id)s", id=m['id']),
                      color=logic.WIN_COLOR if winner else logic.LOSS_COLOR,
                      description=_("Victoire de l'**%(lower)s**.", lower=elo.TEAM_LABEL[winner].split(' ', 1)[1].lower())
                      if winner in elo.TEAMS else _("Partie annulée."))
    for team in elo.TEAMS:
        lines = []
        for p in m.get(team) or []:
            elo_txt = f" · {round(p['rating_after'])} ({_signed(p.get('delta'))})" if p.get("rating_after") is not None else ""
            lines.append(f"<@{p['user_id']}>{elo_txt}")
        e.add_field(name=elo.TEAM_LABEL[team] + (_(" · victoire") if team == winner else ""),
                    value="\n".join(lines)[:1024] or "—")
    e.set_footer(text=FOOTER)
    return e


def league_podium(label: str, top: list[dict[str, Any]]) -> discord.Embed:
    medals = ["🥇", "🥈", "🥉"]
    e = discord.Embed(title=_("👑 Ligue interne · saison %(label)s terminée", label=label), color=logic.ACCENT,
                      description="\n".join(f"{medals[i]} <@{r['user_id']}> · {r['rating']} Elo · "
                                            + _("%(wins)s V / %(losses)s D", wins=r["wins"], losses=r["losses"]) for i, r in enumerate(top[:3]))
                      + _("\n\nNouvelle saison lancée : les Elo sont rapprochés de 1000."))
    e.set_footer(text=FOOTER)
    return e


def league_table(rows: list[dict[str, Any]], label: str, me: dict[str, Any] | None = None) -> discord.Embed:
    e = discord.Embed(title=_("🏆 Ligue interne · saison %(label)s", label=label), color=logic.ACCENT)
    if not rows:
        e.description = _("Aucune partie de ligue enregistrée cette saison. Lance `/lol equipes` puis enregistre le résultat.")
    else:
        e.description = "\n".join(f"**{r['rank']}.** <@{r['user_id']}> · {r['rating']} Elo · "
                                  + _("%(wins)s V / %(losses)s D", wins=r["wins"], losses=r["losses"]) for r in rows[:15])
    if me is not None:
        row = me.get("row")
        e.add_field(name=_("Mes stats"), value=(_("%(rank)s sur %(total)s · %(rating)s Elo · %(wins)s V / %(losses)s D (%(winrate)s %%)", rank=ordinal(row['rank']), total=me['total'], rating=row['rating'], wins=row['wins'], losses=row['losses'], winrate=row['winrate'])) if row
                    else _("%(rating)s Elo · aucune partie cette saison (%(career)s au total)", rating=me['rating'], career=me['career']), inline=False)
    e.set_footer(text=FOOTER)
    return e


def badges_unlocked(row: dict[str, Any], best: dict[str, str], stats: dict[str, Any]) -> discord.Embed:
    """Annonce courte des nouveaux badges d'un membre."""
    from .progress import badge_label
    lines = [badge_label(k, t, stats.get("main_champion", "") if k == "main" else "") for k, t in best.items()]
    e = discord.Embed(title=ngettext("🎖️ Nouveau badge · %(name)s", "🎖️ Nouveaux badges · %(name)s", len(lines),
                                       name=_name(row))[:256], description="\n".join(lines[:8])[:4000], color=logic.ACCENT)
    e.set_footer(text=FOOTER)
    return e


def badges_overview(who: str, items: list[dict[str, Any]], stats: dict[str, Any]) -> discord.Embed:
    """/lol badges : badges obtenus par famille et progression du catalogue."""
    from .progress import FAMILIES, TIER_LABEL
    got = [b for b in items if not b["locked"]]
    e = discord.Embed(title=f"Badges · {who}"[:256], color=logic.ACCENT,
                      description=_("%(len)s badge%(v)s sur %(len_2)s", len=len(got), v='s' if len(got) > 1 else '', len_2=len(items)))
    for fam, label in FAMILIES.items():
        mine = [b for b in got if b["family"] == fam]
        if mine:
            e.add_field(name=label, value="\n".join(
                f"{b['emoji']} **{b['name']}**" + (f" {stats.get('main_champion')}" if b["key"] == "main" else "")
                + (f" · {TIER_LABEL[b['tier']]}" if b["tier"] else "") for b in mine)[:1024], inline=True)
    if not got:
        e.description += _("\nAucun badge pour l'instant : les parties suivies et les rangs les débloquent.")
    e.set_footer(text=FOOTER)
    return e


def accounts_list(who: str, rows: list[dict[str, Any]], max_accounts: int) -> discord.Embed:
    """Comptes Riot d'un membre : principal, étiquette, rangs, visibilité sur le site public."""
    e = discord.Embed(title=_("Comptes Riot de %(who)s", who=who), color=logic.ACCENT,
                      description=_("%(len)s compte%(v)s sur %(max_accounts)s possibles", len=len(rows), v='s' if len(rows) > 1 else '', max_accounts=max_accounts))
    for r in rows:
        tier = r.get("solo_tier")
        solo = (logic.format_rank(tier, r.get("solo_division"), r.get("solo_lp"), emoji=True) if tier
                else _("Non classé"))
        flags = [x for x, on in ((_("⭐ principal"), r.get("is_main")), (_("masqué du site public"), r.get("hidden"))) if on]
        e.add_field(name=logic.account_label(r)[:256],
                    value=(_("Niveau %(v)s · solo : %(solo)s", v=r.get('summoner_level') or '?', solo=solo)
                           + (f"\n{' · '.join(flags)}" if flags else "")), inline=False)
    return e


# --- défis hebdomadaires ----------------------------------------------------------------------------------
CHALLENGE_COLOR = 0xC8AA6E


def _tier(tier: str) -> str:
    from .challenges import TIER_EMOJI, TIER_LABEL
    return f"{TIER_EMOJI.get(tier, '🎁')} {TIER_LABEL.get(tier, 'Bonus')}"


def challenges_launch(week: dict[str, Any], rewards: dict[Any, str], now: float | None = None) -> discord.Embed:
    """Annonce du lancement des défis de la semaine (3 défis, récompenses si l'économie est active)."""
    e = discord.Embed(title=_("🎯 Défis de la semaine · League of Legends"), color=CHALLENGE_COLOR,
                      description=_("Semaine du %(label)s. Fin <t:%(ts)s:F> (<t:%(ts)s:R>). Tes parties suivies comptent automatiquement.",
                                label=week.get('label', ''), ts=int(week['end_ts'])))
    for d in week["defs"]:
        gain = _("\nRécompense : **%(v)s**", v=rewards[d['slot']]) if d["slot"] in rewards else ""
        e.add_field(name=f"{_tier(d['tier'])} · {d['title']}"[:256], value=f"{d['desc']}{gain}"[:1024], inline=False)
    if 3 in rewards:
        e.add_field(name=_("🎁 Tout complété"), value=_("Bonus de **%(v)s** pour les 3 défis.", v=rewards[3]), inline=False)
    e.set_footer(text=FOOTER)
    return e


def challenges_done(row: dict[str, Any], items: list[dict[str, Any]]) -> discord.Embed:
    lines = [f"{'🎁' if i['bonus'] else '✅'} **{i['title']}** ({_tier(i['tier'])})"
             + (f" · +{i['money']}" if i.get("money") else "") for i in items]
    e = discord.Embed(title=ngettext("🎯 Défi complété · %(name)s", "🎯 Défis complétés · %(name)s", len(items), name=_name(row))[:256], description="\n".join(lines)[:4000], color=CHALLENGE_COLOR)
    e.set_footer(text=FOOTER)
    return e


def challenges_recap(week: dict[str, Any], res: dict[str, Any], names: dict[str, str],
                     rewards: dict[Any, str]) -> discord.Embed:
    """Récap de fin de semaine : qui a complété quoi."""
    e = discord.Embed(title=_("🏁 Récap des défis · semaine du %(label)s", label=week.get('label', ''))[:256], color=CHALLENGE_COLOR)
    for d in week["defs"]:
        users = res["per_slot"].get(d["slot"]) or []
        who = ", ".join(f"<@{u}>" for u in users) if users else "Personne"
        e.add_field(name=f"{_tier(d['tier'])} · {d['title']}"[:256], value=who[:1024], inline=False)
    if res["all_done"]:
        e.add_field(name=_("🎁 Tout complété"), value=", ".join(f"<@{u}>" for u in res["all_done"])[:1024], inline=False)
    e.set_footer(text=FOOTER)
    return e


def challenges_overview(who: str, week: dict[str, Any], rows: list[dict[str, Any]], rewards: dict[Any, str],
                        now: float) -> discord.Embed:
    """/lol defis : défis de la semaine avec barres de progression et temps restant."""
    from .challenges import bar, remaining_text
    done = sum(1 for r in rows if r["done"])
    e = discord.Embed(title=_("🎯 Défis de la semaine · %(who)s", who=who)[:256], color=CHALLENGE_COLOR,
                      description=_("%(done)s/%(len)s complété%(v)s · temps restant : **%(remaining_text)s**", done=done, len=len(rows), v='s' if done > 1 else '', remaining_text=remaining_text(week['end_ts'], now)))
    for r in rows:
        gain = f" · {rewards[r['slot']]}" if r["slot"] in rewards else ""
        e.add_field(name=f"{_tier(r['tier'])} · {r['title']}{' ✅' if r['done'] else ''}"[:256],
                    value=f"{r['desc']}\n`{bar(r['value'], r['goal'])}` {min(r['value'], r['goal'])}/{r['goal']}{gain}"[:1024],
                    inline=False)
    if 3 in rewards:
        e.add_field(name=_("🎁 Tout complété"), value=_("Bonus : %(reward)s", reward=rewards[3]), inline=False)
    e.set_footer(text=FOOTER)
    return e


def challenges_history(rows: list[dict[str, Any]], hall: list[tuple[str, int, int]]) -> discord.Embed:
    """/lol defis-historique : dernières semaines + séries de semaines complétées."""
    e = discord.Embed(title=_("🎯 Historique des défis"), color=CHALLENGE_COLOR)
    for w in rows[:8]:
        titles = " · ".join(f"{d['title']} ({w['done'].get(d['slot'], 0)})" for d in w["defs"])
        e.add_field(name=_("Semaine du %(label)s", label=w['label'])[:256],
                    value=(titles + "\n" + ngettext("Tout complété : %(n)s membre", "Tout complété : %(n)s membres", w['perfect']))[:1024],
                    inline=False)
    if hall:
        e.add_field(name=_("🏆 Séries de semaines complétées"),
                    value="\n".join(_("%(n)s · meilleure série %(b)s · en cours %(c)s", n=n, b=b, c=c) for n, b, c in hall[:5])[:1024],
                    inline=False)
    if not rows:
        e.description = _("Aucune semaine de défis pour l'instant.")
    e.set_footer(text=FOOTER)
    return e


def evening(d: dict[str, Any], url: str | None = None) -> discord.Embed:
    """Récap de fin de soirée : titre, participants, bilan, moment fort (sobre, sans conclusion causale)."""
    wr = d.get("winrate")
    color = logic.WIN_COLOR if (wr or 0) >= 60 else (logic.LOSS_COLOR if wr is not None and wr <= 40 else logic.ACCENT)
    e = discord.Embed(title=f"{d['title']} · {d['date']}", color=color,
                      description=_("Participants : %(names)s", names=", ".join(d["names"])))
    score = _("%(wins)s V – %(losses)s D", wins=d["wins"], losses=d["losses"]) + (f" ({wr} %)" if wr is not None else "")
    extra = f" · {d['duels']} duel{'s' if d['duels'] > 1 else ''}" if d.get("duels") else ""
    e.add_field(name=_("Bilan"), value=_("%(n)s partie%(v)s%(extra)s\n%(score)s\nKDA cumulé %(kda)s", n=d['n'], v='s' if d['n'] > 1 else '', extra=extra, score=score, kda=d['kda']), inline=True)
    e.add_field(name=_("Durée"), value=f"{d['from']} – {d['to']}\n{d['span']}", inline=True)
    if d.get("streak", 0) >= 3:
        e.add_field(name=_("Meilleure série"), value=_("%(streak)s victoires de suite", streak=d['streak']), inline=True)
    mo = d.get("moment")
    if mo:
        e.add_field(name=_("Moment fort"), value=f"{mo['name']} ({mo['champ']}, {mo['kda']} KDA)\n{mo['why']}", inline=False)
    e.set_footer(text=FOOTER)
    return add_link(e, _("Voir la soirée"), url)


def week_recap(d: dict[str, Any], url: str | None = None, ai_text: str | None = None) -> discord.Embed:
    """Résumé hebdomadaire : titre, 4 à 6 lignes rédigées par règles, MVP, progressions, soirée marquante et, s'il existe,
    bilan du coach IA (sobre, sans conclusion causale). ``d`` = ``weekly.embed_data``."""
    wr = d.get("winrate")
    color = logic.WIN_COLOR if (wr or 0) >= 60 else (logic.LOSS_COLOR if wr is not None and wr <= 40 else logic.ACCENT)
    e = discord.Embed(title=f"{d['title']} · {d['label']}", color=color, description="\n".join(f"• {x}" for x in d["lines"])[:3500])
    if d.get("mvp"):
        e.add_field(name=_("MVP de la semaine"), value=d["mvp"][:1000], inline=False)
    prog = [x for x in (f"▲ {d['climb']}" if d.get("climb") else "", f"▼ {d['fall']}" if d.get("fall") else "") if x]
    if prog:
        e.add_field(name=_("Progressions de ligue"), value="\n".join(prog)[:1000], inline=True)
    if d.get("moment"):
        e.add_field(name=_("Moment fort"), value=d["moment"][:1000], inline=True)
    if d.get("evening"):
        e.add_field(name=_("Soirée marquante"), value=d["evening"][:1000], inline=False)
    if ai_text:
        e.add_field(name=_("Bilan IA"), value=(ai_text[:900].rstrip() + _("\n*Généré par IA à partir des statistiques de la semaine.*")), inline=False)
    e.set_footer(text=FOOTER)
    return add_link(e, _("Voir la semaine"), url)
