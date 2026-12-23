"""Captures d'écran du site de documentation : démo hors-ligne + serveur Discord FICTIF en mémoire.

    PYTHONPATH=. python scripts/docs_screenshots.py --lang fr --out ../docs-site/fr/assets/screens [--only stats,levels]

Outil de documentation uniquement (demande ``playwright`` et ``pillow``, absents de requirements.txt). Rien n'est lu dans
``platform/data/``, aucun jeton n'est utilisé, aucune requête ne sort : le processus et le navigateur
refusent tout ce qui n'est pas la démo (127.0.0.1).
Tous les noms, messages et chiffres visibles sur les captures sont inventés.
"""
from __future__ import annotations

import argparse
import asyncio
import glob
import html
import io
import json
import os
import random
import socket
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

NAMES = ["Aurore", "Basile", "Capucine", "Dorian", "Eloïse", "Fabien", "Gaspard", "Hélia", "Isidore", "Jade", "Kenzo",
         "Lila", "Maël", "Nora", "Oscar", "Pénélope", "Quentin", "Rose", "Sacha", "Théa", "Ulysse", "Violette", "Wassim", "Zoé"]
BASE_ID = 800000000000000000
COLORS = ["#6b97ff", "#2dd4bf", "#f59e0b", "#ef6f6c", "#34d399", "#22a3ee", "#e879a6", "#94a3b8"]

TEXT = {
    "fr": {
        "guild": "Communauté Démo", "text": ["annonces", "règlement", "général", "entraide", "recherche-de-groupe", "partage-créatif",
                                             "journal"],
        "voice": ["Salon commun", "Squad de Lila", "Squad de Maël", "Concentration"], "cats": ["Informations", "Discussions", "Vocal"],
        "roles": ["Membre", "Habitué", "Vétéran", "Animation", "Modération", "Administration", "DiscordiaBot"],
        "shop": [("Rôle Mécène", "Un rôle visible dans la liste des membres", "role", 2500, "💎"),
                 ("Pseudo turquoise", "Couleur de pseudo pendant 30 jours", "color", 900, "🎨"),
                 ("Boost d'XP x1,5", "Actif pendant 24 heures", "xp_boost", 600, "⚡"),
                 ("Choix du film", "Vous choisissez le film de la soirée", "custom", 1800, "🎬")],
        "polls": [("Quel jeu pour la soirée de vendredi ?", ["Jeu coopératif", "Jeu de société", "Course", "Quiz"]),
                  ("Quel jour pour le tournoi ?", ["Samedi", "Dimanche"]),
                  ("Un salon dédié à la photo ?", ["Oui", "Non", "Sans avis"])],
        "giveaways": [("Jeu indépendant au choix", 2), ("Pack de stickers", 5), ("Rôle Mécène pendant un mois", 1)],
        "sessions": [("Soirée coopérative", "On finit la campagne", 5), ("Tournoi amical", "Équipes tirées au sort", 10),
                     ("Découverte", "Débutants bienvenus", 6), ("Quiz musical", "", 12), ("Soirée jeux de société", "", 8)],
        "tcats": [("Aide", "🛟"), ("Signalement", "🚩"), ("Partenariat", "🤝")], "panel": "Besoin d'aide ?",
        "panel_desc": "Choisissez une catégorie : un salon privé s'ouvre avec l'équipe.",
        "infr": [("warn", "Messages hors sujet répétés"), ("timeout", "Spam dans le salon général"), ("warn", "Publicité non autorisée"),
                 ("kick", "Compte publicitaire"), ("warn", "Ton agressif"), ("timeout", "Mentions répétées"), ("ban", "Lien d'arnaque")],
        "cmds": [("regles", "Rappelle les règles du serveur"), ("horaires", "Horaires des soirées"), ("reseaux", "Liens de la communauté"),
                 ("tuto", "Guide du nouveau membre")],
        "sched": [("Rappel de la soirée jeux", "weekly"), ("Message du lundi", "weekly"), ("Bilan du mois", "monthly")],
        "menu": ("Vos centres d'intérêt", "Choisissez les salons qui vous intéressent.", ["Jeux", "Cinéma", "Musique", "Photo"]),
        "feeds": [("youtube", "Chaîne de la communauté"), ("rss", "Blog du projet")],
        "embed": ("Soirée communautaire", "Rendez-vous **vendredi à 21 h** dans le salon commun.\nAu programme : jeux, quiz et bonne humeur."),
        "hits": [("links", "Lien non autorisé"), ("spam", "7 messages en 5 s"), ("caps", "92 % de majuscules"), ("invites", "Invitation externe"),
                 ("scam", "Domaine d'arnaque connu"), ("mentions", "9 mentions")],
        "rules": ("Règles de la communauté", "1. Respectez chaque membre.\n2. Pas de publicité sans accord de l'équipe.\n3. Utilisez le bon "
                  "salon pour chaque sujet.\n\nCliquez sur le bouton pour accéder au serveur.", "✅ J'accepte les règles"),
        "welcome": ("Bienvenue sur {server} !", "Bonjour {user}, vous êtes le membre n° {count}.\nPrésentez-vous quand vous voulez !"),
        "journal": [("member_join", "Arrivée de Zoé"), ("message_edit", "Message modifié par Nora dans #général"),
                    ("voice", "Lila a rejoint Squad de Lila"), ("moderation", "Avertissement : Kenzo, messages hors sujet répétés"),
                    ("tickets", "Ticket #42 ouvert par Isidore"), ("member_update", "Oscar reçoit le rôle Habitué"),
                    ("message_delete", "Message supprimé dans #entraide"), ("automod", "Lien non autorisé retiré dans #général")],
    },
    "en": {
        "guild": "Demo Community", "text": ["announcements", "rules", "general", "help", "looking-for-group", "creative-corner", "logs"],
        "voice": ["Lounge", "Lila's squad", "Maël's squad", "Focus"], "cats": ["Information", "Chat", "Voice"],
        "roles": ["Member", "Regular", "Veteran", "Events", "Moderation", "Administration", "DiscordiaBot"],
        "shop": [("Patron role", "A role shown in the member list", "role", 2500, "💎"),
                 ("Turquoise name", "Name colour for 30 days", "color", 900, "🎨"),
                 ("x1.5 XP boost", "Active for 24 hours", "xp_boost", 600, "⚡"),
                 ("Movie pick", "You choose tonight's movie", "custom", 1800, "🎬")],
        "polls": [("Which game on Friday night?", ["Co-op game", "Board game", "Racing", "Quiz"]),
                  ("Which day for the tournament?", ["Saturday", "Sunday"]), ("A photo channel?", ["Yes", "No", "No opinion"])],
        "giveaways": [("Indie game of your choice", 2), ("Sticker pack", 5), ("Patron role for a month", 1)],
        "sessions": [("Co-op night", "Finishing the campaign", 5), ("Friendly tournament", "Random teams", 10),
                     ("Discovery", "Beginners welcome", 6), ("Music quiz", "", 12), ("Board game night", "", 8)],
        "tcats": [("Help", "🛟"), ("Report", "🚩"), ("Partnership", "🤝")], "panel": "Need help?",
        "panel_desc": "Pick a category: a private channel opens with the team.",
        "infr": [("warn", "Repeated off-topic messages"), ("timeout", "Spam in the general channel"), ("warn", "Unauthorised advertising"),
                 ("kick", "Advertising account"), ("warn", "Aggressive tone"), ("timeout", "Repeated mentions"), ("ban", "Scam link")],
        "cmds": [("guidelines", "Shows the server rules"), ("schedule", "Event schedule"), ("socials", "Community links"),
                 ("tutorial", "New member guide")],
        "sched": [("Game night reminder", "weekly"), ("Monday message", "weekly"), ("Monthly review", "monthly")],
        "menu": ("Your interests", "Pick the channels you care about.", ["Games", "Movies", "Music", "Photo"]),
        "feeds": [("youtube", "Community channel"), ("rss", "Project blog")],
        "embed": ("Community night", "See you **Friday at 9 pm** in the lounge.\nGames, a quiz and good company."),
        "hits": [("links", "Link not allowed"), ("spam", "7 messages in 5 s"), ("caps", "92% capitals"), ("invites", "External invite"),
                 ("scam", "Known scam domain"), ("mentions", "9 mentions")],
        "rules": ("Community rules", "1. Respect every member.\n2. No advertising without the team's agreement.\n3. Use the right channel for "
                  "each topic.\n\nClick the button to access the server.", "✅ I accept the rules"),
        "welcome": ("Welcome to {server}!", "Hello {user}, you are member no. {count}.\nIntroduce yourself whenever you like!"),
        "journal": [("member_join", "Zoé joined"), ("message_edit", "Message edited by Nora in #general"), ("voice", "Lila joined Lila's squad"),
                    ("moderation", "Warning: Kenzo, repeated off-topic messages"), ("tickets", "Ticket #42 opened by Isidore"),
                    ("member_update", "Oscar was given the Regular role"), ("message_delete", "Message deleted in #help"),
                    ("automod", "Disallowed link removed in #general")],
    },
}

#: nom du fichier -> (adresse, onglet, sélecteur à amener en haut de l'écran)
SHOTS: dict[str, tuple[str, str, str]] = {
    "home": ("/", "", ""),
    "setup": ("/setup", "", ""),
    "extensions": ("/extensions", "", ""),
    "stats": ("/modules/stats", "", ""),
    "stats-rankings": ("/modules/stats", "classements", ""),
    "levels": ("/modules/levels", "", ""),
    "levels-ranking": ("/modules/levels", "classement", ""),
    "levels-card": ("/modules/levels", "recompenses", ""),
    "economy": ("/modules/economy", "", ""),
    "economy-shop": ("/modules/economy", "boutique", ""),
    "automod": ("/modules/automod", "", ""),
    "automod-dictionaries": ("/modules/automod", "mots", ""),
    "moderation": ("/modules/moderation", "", ""),
    "sessions": ("/modules/sessions", "", ""),
    "tickets": ("/modules/tickets", "ouverts", ""),
    "polls": ("/modules/polls", "", ""),
    "poll-detail": ("/modules/polls/1", "", ""),
    "giveaways": ("/modules/giveaways", "", ""),
    "embeds": ("/modules/embeds/1/edit", "", ""),
    "customcmds": ("/modules/customcmds", "", ""),
    "scheduler": ("/modules/scheduler", "", ""),
    "rolemenus": ("/modules/rolemenus/1", "", ""),
    "alerts": ("/modules/alerts", "", ""),
    "welcome": ("/modules/welcome", "", ""),
    "rules": ("/modules/rules", "", ""),
    "logs": ("/modules/logs", "evenements", ""),
    "music": ("/modules/music", "lecteur", ""),
    "birthdays": ("/modules/birthdays", "calendrier", ""),
    "access": ("/access", "", ""),
    "logins": ("/logins", "", ""),
    "public-levels": ("/public/levels", "", ""),
    "lol-admin": ("/modules/lol", "", ""),
    "lol-home": ("/public/lol", "", ""),
    "lol-stats": ("/public/lol/stats", "", ""),
    "lol-players": ("/public/lol/joueurs", "", ""),
    "lol-champions": ("/public/lol/champions", "", ""),
    "lol-league": ("/public/lol/ligue", "", ""),
    "lol-player": ("/public/lol/joueur/{slug}", "", ""),
}


def uid(i: int) -> int:
    return BASE_ID + i + 1


def fake_bot(t: dict, guild_id: int) -> SimpleNamespace:
    """Bot de façade : vrai objet ``discord.Guild`` construit en mémoire, aucune connexion."""
    import discord

    state = MagicMock()
    state.self_id = uid(90)
    state.member_cache_flags = discord.MemberCacheFlags.all()
    state.cache_guild_expressions = False
    state.shard_count = None
    state.store_user = lambda data, **_: discord.User(state=state, data=data)
    roles = [{"id": str(guild_id), "name": "@everyone", "position": 0}]
    palette = [0x94A3B8, 0x2DD4BF, 0x6B97FF, 0xF59E0B, 0x34D399, 0xEF6F6C, 0x22A3EE]
    roles += [{"id": str(BASE_ID + 500 + i), "name": n, "position": i + 1, "color": palette[i]} for i, n in enumerate(t["roles"])]
    for r in roles:
        r.update(permissions="0", hoist=True, managed=False, mentionable=False, color=r.get("color", 0), colors={
            "primary_color": r.get("color", 0), "secondary_color": None, "tertiary_color": None}, flags=0)
    chans = [{"id": str(BASE_ID + 300 + i), "type": 4, "name": n, "position": i} for i, n in enumerate(t["cats"])]
    chans += [{"id": str(BASE_ID + 100 + i), "type": 0, "name": n, "position": i, "parent_id": str(BASE_ID + 300 + (i > 1))}
              for i, n in enumerate(t["text"])]
    chans += [{"id": str(BASE_ID + 200 + i), "type": 2, "name": n, "position": i, "parent_id": str(BASE_ID + 302), "bitrate": 64000,
               "user_limit": 0} for i, n in enumerate(t["voice"])]
    for c in chans:
        c.update(permission_overwrites=[], nsfw=False)
    members = [{"user": {"id": str(uid(i)), "username": n.lower(), "discriminator": "0", "global_name": n, "avatar": f"{uid(i):032x}"},
                "roles": [str(BASE_ID + 500 + min(4, i % 7))], "joined_at": "2026-01-10T10:00:00+00:00", "flags": 0, "deaf": False,
                "mute": False} for i, n in enumerate(NAMES)]
    members.append({"user": {"id": str(uid(90)), "username": "discordiabot", "discriminator": "0", "global_name": "DiscordiaBot",
                             "avatar": f"{uid(90):032x}", "bot": True}, "roles": [str(BASE_ID + 506)],
                    "joined_at": "2026-01-01T10:00:00+00:00", "flags": 0, "deaf": False, "mute": False})
    guild = discord.Guild(state=state, data={"id": str(guild_id), "name": t["guild"], "member_count": 248, "roles": roles,
                                             "channels": chans, "members": members, "owner_id": str(uid(0))})
    return SimpleNamespace(
        is_ready=lambda: True, is_closed=lambda: False, get_guild=lambda i: guild, get_channel=guild.get_channel,
        get_user=lambda i: guild.get_member(i), user=guild.me, guilds=[guild], voice_clients=[], latency=0.04,
        get_cog=lambda n: None, tree=SimpleNamespace(get_commands=lambda **_: [None] * 39), wait_until_ready=lambda: asyncio.sleep(0))


async def fill(core, t: dict, now: float) -> None:
    """Remplit les modules hors League of Legends avec des données inventées et déterministes."""
    from rbot.modules.levels import logic as levels
    from rbot.web import auth

    rng, db = random.Random(11), core.db
    today = datetime.now(timezone.utc)
    iso = lambda d: d.strftime("%Y-%m-%d %H:%M:%S")

    async def add(table: str, **v) -> None:
        await db.execute(f"INSERT INTO {table}({','.join(v)}) VALUES ({','.join('?' * len(v))})",
                         tuple(json.dumps(x, ensure_ascii=False) if isinstance(x, (list, dict)) else x for x in v.values()))

    for name in core.modules:
        await db.set_module_enabled(name, True)
    await auth.ensure_schema(db)
    visits = [(0, ""), (1, ""), (None, "password"), (0, ""), (2, ""), (5, "no_rights"), (1, ""), (None, ""), (0, "")]
    for k, (i, why) in enumerate(reversed(visits)):  # adresses réservées à la documentation (RFC 5737)
        await add("web_logins", ts=iso(today - timedelta(hours=9 * (len(visits) - k))), method="password" if i is None else "discord",
                  result="refused" if why else "ok", reason=why, user_id="" if i is None else str(uid(i)),
                  name="" if i is None else NAMES[i], ip="203.0.113.77" if why else f"192.0.2.{(i or 0) + 14 + k % 2}")
    text = [str(BASE_ID + 100 + i) for i in range(len(t["text"]))]
    voice = [str(BASE_ID + 200 + i) for i in range(len(t["voice"]))]
    people = list(enumerate(NAMES))
    weight = [1 / (1 + i * 0.22) for i, _ in people]

    total = 171
    for back in range(89, -1, -1):  # trois mois d'activité : plus calme en semaine, en légère hausse
        day = (today - timedelta(days=back))
        d = day.strftime("%Y-%m-%d")
        lively = (1.5 if day.weekday() in (4, 5, 6) else 1.0) * (1.25 - back / 260)
        joins, leaves = rng.randint(0, 3), int(rng.random() < 0.55)
        total = 248 if back == 0 else min(248, total + joins - leaves)
        await add("stats_members_daily", date=d, joins=joins, leaves=leaves, total=total)
        for i, _n in people:
            n = int(rng.gauss(17, 6) * weight[i] * lively)
            if n > 0:
                await add("stats_messages_daily", date=d, channel_id=text[rng.choice([2, 2, 2, 3, 4, 5])], user_id=str(uid(i)), count=n)
            v = int(rng.gauss(55, 30) * weight[(i * 5) % len(NAMES)] * lively)
            if v > 0:
                await add("stats_voice_daily", date=d, channel_id=rng.choice(voice), user_id=str(uid(i)), minutes=v)
        for hour in range(24):
            shape = 0.05 if hour < 7 else 0.35 if hour < 12 else 0.6 if hour < 18 else 1.5 if hour < 23 else 0.7
            await add("stats_messages_hourly", date=d, hour=hour, count=max(0, int(rng.gauss(14, 4) * shape * lively)))

    for i, n in people:
        xp = int(64000 * weight[i] ** 1.5) + rng.randint(0, 900)
        await add("levels_members", user_id=str(uid(i)), username=n, avatar_url=f"https://cdn.discordapp.com/avatars/{uid(i)}/x.png",
                  xp=xp, level=levels.level_from_total_xp(xp)[0], messages=xp // 21, voice_minutes=xp // 34, last_message_ts=now - i * 900)
        await add("economy_wallets", user_id=str(uid(i)), username=n, avatar_url=f"https://cdn.discordapp.com/avatars/{uid(i)}/x.png",
                  balance=int(9200 * weight[(i * 7) % len(NAMES)]), earned=12000, daily_streak=rng.randint(0, 9), updated_ts=now)
    for k in range(7):
        i = rng.randrange(12)
        lv = levels.level_from_total_xp(int(64000 * weight[i] ** 1.5))[0]
        await add("levels_events", ts=now - k * 9000 - 1200, user_id=str(uid(i)), username=NAMES[i], old_level=lv - 1, new_level=lv)
    lv = core.modules["levels"]
    await lv.update_config(rewards=[{"level": 5, "role_id": str(BASE_ID + 501)}, {"level": 15, "role_id": str(BASE_ID + 502)}])
    for k in range(60):
        reason, amount = rng.choice([("message", 3), ("voice", 12), ("daily", 140), ("work", 95), ("levelup", 50), ("shop", -600)])
        await add("economy_transactions", ts=now - k * 5200 - 300, user_id=str(uid(rng.randrange(16))), delta=amount, reason=reason)
    for k, (name, desc, kind, price, emoji) in enumerate(t["shop"]):
        await add("economy_shop_items", name=name, description=desc, kind=kind, price=price, emoji=emoji, position=k,
                  role_id=str(BASE_ID + 502) if kind in ("role", "color") else "")

    for k, (q, opts) in enumerate(t["polls"]):
        await add("polls", channel_id=text[2], message_id=str(BASE_ID + 700 + k), question=q, options=[{"emoji": "", "label": o} for o in opts],
                  status="ended" if k == 2 else "running", ends_at_utc=(today + timedelta(days=2 - 3 * (k == 2), hours=3)).isoformat())
        for i in range(24 - 5 * k):
            await add("polls_votes", poll_id=k + 1, user_id=str(uid(i)), option_index=rng.choices(range(len(opts)), [5, 3, 2, 2][:len(opts)])[0])
    for k, (prize, winners) in enumerate(t["giveaways"]):
        done = k == 2
        await add("giveaways", channel_id=text[0], message_id=str(BASE_ID + 720 + k), prize=prize, winners_count=winners, min_level=5 * (k == 0),
                  ends_at_utc=(today + timedelta(days=-2 if done else k + 1, hours=4)).isoformat(), status="ended" if done else "running",
                  winners=[str(uid(4))] if done else [])
        for i in range(22 - 4 * k):
            await add("giveaways_entries", giveaway_id=k + 1, user_id=str(uid(i)))
    monday = (today - timedelta(days=today.weekday())).replace(hour=20, minute=0, second=0, microsecond=0)
    for k, (game, desc, slots) in enumerate(t["sessions"]):
        start = max(monday + timedelta(days=[4, 5, 2, 6, 3][k]), today.replace(hour=20, minute=0, second=0, microsecond=0) + timedelta(days=k % 2 + 1))
        await add("sessions", game=game, description=desc, starts_at_utc=start.isoformat(), slots=slots, organizer_id=str(uid(k)), channel_id=text[4],
                  status="planned", recurrence="weekly" if k == 0 else "")
        for i in range(slots - 1 - k % 3):
            await add("sessions_participants", session_id=k + 1, user_id=str(uid(i + k)), status="going", ts=today.isoformat())
    await add("tickets_panels", channel_id=text[3], message_id=str(BASE_ID + 740), title=t["panel"], description=t["panel_desc"])
    for k, (label, emoji) in enumerate(t["tcats"]):
        await add("tickets_categories", panel_id=1, label=label, emoji=emoji, staff_role_ids=[str(BASE_ID + 504)], position=k)
    for k in range(11):
        done = k > 4
        await add("tickets", number=42 - k, panel_id=1, category_id=k % 3 + 1, category_label=t["tcats"][k % 3][0], channel_id=str(BASE_ID + 760 + k),
                  author_id=str(uid(8 + k)), author_name=NAMES[8 + k], claimed_by=str(uid(1 + k % 3)) if k != 0 else "",
                  claimed_by_name=NAMES[1 + k % 3] if k != 0 else "", claimed_at=iso(today - timedelta(hours=5 * k - 1)) if k else None,
                  status="closed" if done else "open", opened_at=iso(today - timedelta(hours=5 * k + 1)),
                  closed_at=iso(today - timedelta(hours=5 * k - 7)) if done else None)
    for k, (action, reason) in reversed(list(enumerate(t["infr"]))):  # la plus ancienne d'abord : numéros croissants
        await add("moderation_infractions", ts=iso(today - timedelta(hours=19 * k + 2)), guild_id=str(core.settings.guild_id), user_id=str(uid(10 + k)),
                  user_name=NAMES[10 + k], moderator_id=str(uid(k % 2 + 1)), moderator_name=NAMES[k % 2 + 1], action=action, reason=reason,
                  duration_seconds=3600 if action == "timeout" else None, active=int(k < 3))
    from rbot import i18n
    from rbot.modules.automod import repo as automod
    with i18n.using(core.locale):
        deleted, warned = str(automod._DELETED), str(automod._SANCTIONS[0]) % {"n": 1}
    for k in range(34):
        flt, detail = t["hits"][min(5, int(rng.expovariate(0.6)))]
        i = 9 + min(12, int(rng.expovariate(0.4)))
        await add("automod_hits", ts=iso(today - timedelta(hours=4.5 * k)), user_id=str(uid(i)), user_name=NAMES[i], channel_id=text[2], filter=flt,
                  detail=detail, actions=deleted if k % 3 else f"{deleted}, {warned}", severity=1 + k % 2)
    for k, (name, desc) in enumerate(t["cmds"]):
        await add("customcmds_commands", name=name, description=desc, trigger_type="slash", response_type="embed" if k % 2 else "text", content=desc,
                  embed_title=desc, uses=128 - 31 * k)
    for k, (title, kind) in enumerate(t["sched"]):
        noon = today.replace(hour=17, minute=0, second=0, microsecond=0)
        if kind == "monthly":
            nxt = (noon.replace(day=28) + timedelta(days=4)).replace(day=1)
        else:  # vendredi puis lundi
            nxt = noon + timedelta(days=(([4, 0][k] - noon.weekday() - 1) % 7) + 1)
        await add("scheduler_messages", title=title, channel_id=text[0], content=title, schedule_type=kind, time_of_day="18:00",
                  weekdays=json.dumps([nxt.weekday()]) if kind == "weekly" else None, day_of_month=1 if kind == "monthly" else None,
                  next_run_utc=nxt.isoformat())
    name, desc, opts = t["menu"]
    await add("rolemenus_menus", name=name, title=name, description=desc, channel_id=text[1], style="buttons")
    for k, o in enumerate(opts):
        await add("rolemenus_options", menu_id=1, role_id=str(BASE_ID + 500 + k), label=o, emoji="🎮🎬🎵📷"[k], position=k)
    for k, (kind, name) in enumerate(t["feeds"]):
        await add("alerts_feeds", type=kind, source=["UC" + "x" * 22, "https://example.org/feed.xml"][k], name=name, channel_id=text[0],
                  initialized=1, last_check=today.isoformat(), error_count=5 * k, last_error="HTTP 404" if k else "")
    await db.execute("DELETE FROM dashboard_audit")
    for hours, action, detail, i in ((52, "scheduler_create", "", 3), (27, "access_rule_save", "", 0), (20, "automod_filters", "", 1),
                                     (2, "module_toggle", "giveaways -> on", 0)):
        await add("dashboard_audit", ts=iso(today - timedelta(hours=hours)), action=action, details=detail, actor=NAMES[i], actor_id=str(uid(i)))
    title, desc = t["embed"]
    await add("embeds_templates", name=title, payload={"content": "", "embeds": [{
        "title": title, "description": desc, "color": 0x2DD4BF, "footer": {"text": t["guild"]},
        "fields": [{"name": "📍", "value": t["voice"][0], "inline": True}, {"name": "🕘", "value": "21:00", "inline": True}]}]})
    title, body, button = t["rules"]
    await core.modules["rules"].update_config(channel_id=text[1], role_id=str(BASE_ID + 500), title=title, text=body, button_label=button)
    title, body = t["welcome"]
    welcome = core.modules["welcome"]  # texte de départ enregistré avant le choix de la langue : repris dans la bonne
    await welcome.update_config(join_channel_id=text[2], join_title=title, join_text=body,
                                leave_text=welcome.resolved_default_config()["leave_text"])
    await core.modules["logs"].update_config(channel_id=text[6])
    for k, (category, summary) in reversed(list(enumerate(t["journal"]))):
        await add("logs_entries", ts=iso(today - timedelta(minutes=23 * k + 4)), category=category, summary=summary)
    for i, n in people[:18]:
        await add("birthdays", user_id=uid(i), username=n, day=(i * 7) % 27 + 1, month=(i * 5) % 12 + 1)


def stay_local() -> None:
    """Refuse toute résolution de nom : le processus ne parle qu'à 127.0.0.1."""
    real = socket.getaddrinfo

    def local(host, *a, **k):
        if host not in ("127.0.0.1", "localhost", None):
            raise socket.gaierror(f"réseau coupé pendant les captures ({host})")
        return real(host, *a, **k)
    socket.getaddrinfo = local


def avatar(url: str) -> bytes:
    """Avatar fictif (initiale sur fond uni) servi à la place des images Discord."""
    from PIL import Image, ImageDraw, ImageFont

    part = url.split("/avatars/")[-1].split("/")[0]
    i = int(part) - BASE_ID - 1 if part.isdigit() else 0
    img = Image.new("RGB", (128, 128), COLORS[i % len(COLORS)])
    letter = NAMES[i][0] if 0 <= i < len(NAMES) else "D"
    ImageDraw.Draw(img).text((64, 64), letter, fill="#101418", anchor="mm", font=ImageFont.load_default(64))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


async def shoot(base: str, out: Path, lang: str, slug: str, only: set[str], theme: str) -> None:
    from PIL import Image
    from playwright.async_api import async_playwright
    from rbot.demo import DEMO_PASSWORD

    exe = sorted(glob.glob(os.path.expanduser("~/.cache/ms-playwright/chromium_headless_shell-*/*/chrome-headless-shell")))
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path=exe[-1] if exe else None)
        ctx = await browser.new_context(viewport={"width": 1360, "height": 850}, device_scale_factor=1.5, color_scheme=theme,
                                        reduced_motion="reduce", locale=lang)

        async def gate(route):
            url = route.request.url
            if url.startswith(base) or url.startswith("data:"):
                await route.continue_()
            elif "/avatars/" in url:
                await route.fulfill(body=avatar(url), content_type="image/png")
            else:
                await route.abort()
        await ctx.route("**/*", gate)
        page = await ctx.new_page()
        await page.goto(f"{base}/login?lang={lang}")
        await page.fill("input[name=password]", DEMO_PASSWORD)
        await page.keyboard.press("Enter")
        await page.wait_for_url(base + "/")
        for name, (path, tab, selector) in SHOTS.items():
            if only and name not in only:
                continue
            resp = await page.goto(base + path.format(slug=slug))
            if tab:
                await page.click(f"[data-tab='{tab}']")
            await page.wait_for_timeout(350)
            if selector:
                await page.locator(selector).first.scroll_into_view_if_needed()
            # une page courte est coupée sous son contenu plutôt que complétée par du vide
            bottom = await page.evaluate("""() => { const m = document.querySelector('main.content'); if (!m) return 850;
                return Math.max(0, ...[...m.children].map(e => e.getBoundingClientRect().bottom)); }""")
            clip = {"x": 0, "y": 0, "width": 1360, "height": min(850, max(560, int(bottom) + 36))}
            shot = Image.open(io.BytesIO(await page.screenshot(clip=clip))).convert("RGB")
            if name not in ("home", "extensions", "public-levels") and not name.startswith("lol-"):
                shot = shot.crop((376, 0, *shot.size))  # sans la barre latérale : le contenu reste lisible dans les pages
            shot.save(out / f"{name}.webp", quality=84, method=6)
            print(f"{name}:{resp.status}", end=" ", flush=True)
        await browser.close()


async def main() -> None:
    ap = argparse.ArgumentParser(description=html.unescape(__doc__.splitlines()[0]))
    ap.add_argument("--lang", choices=sorted(TEXT), default="fr")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--only", default="")
    ap.add_argument("--theme", choices=("dark", "light"), default="dark")
    ap.add_argument("--port", type=int, default=18792)
    args = ap.parse_args()
    os.environ["BRAND_NAME"] = "DiscordiaBot"
    stay_local()
    import uvicorn
    from rbot import demo
    from rbot.modules.lol import web as _lol_web  # noqa: F401  (échoue tôt si le module est absent)
    from rbot.web.app import create_app

    with tempfile.TemporaryDirectory(prefix="discordiabot-shots-") as tmp:
        core = await demo.build_core(Path(tmp), port=args.port, dashboard=False)
        await core.set_locale(args.lang)
        await fill(core, TEXT[args.lang], time.time())
        core.bot = fake_bot(TEXT[args.lang], core.settings.guild_id)
        server = uvicorn.Server(uvicorn.Config(create_app(core), host="127.0.0.1", port=args.port, log_level="warning"))
        task = asyncio.create_task(server.serve())
        while not server.started:
            await asyncio.sleep(0.1)
        args.out.mkdir(parents=True, exist_ok=True)
        try:
            import re
            import urllib.request
            read = lambda u: urllib.request.urlopen(u).read().decode()  # noqa: S310  (adresse locale)
            base = f"http://127.0.0.1:{args.port}"
            players = await asyncio.to_thread(read, base + "/public/lol/joueurs")
            slug = re.search(r"/public/lol/joueur/([\w%.~-]+)", players).group(1)
            await shoot(base, args.out, args.lang, slug, {x for x in args.only.split(",") if x}, args.theme)
        finally:
            server.should_exit = True
            await task
            await core.db.close()


if __name__ == "__main__":
    asyncio.run(main())
