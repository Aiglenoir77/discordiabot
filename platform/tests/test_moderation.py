"""Tests du module Modération (sans connexion Discord)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from tests._forms import form_data
from discordiabot.modules.moderation import MODULE
from discordiabot.modules.moderation import logic
from discordiabot.modules.moderation.cog import ModerationCog
from discordiabot.modules.moderation.logic import (
    DurationError, check_target, format_duration, next_escalation, normalize_steps, parse_duration,
)

GUILD = 800000000000002000


# --- parse_duration ----------------------------------------------------------------------
@pytest.mark.parametrize("text, expected", [
    ("10m", 600), ("2h", 7200), ("1d", 86400), ("1w", 604800), ("1h30m", 5400),
    ("1H30M", 5400), (" 1h 30m ", 5400), ("45s", 45), ("2j", 172800), ("1sem", 604800),
    ("90min", 5400), ("15", 900), ("1d12h", 129600), ("28d", 28 * 86400), ("4w", 28 * 86400),
    ("2heures", 7200), ("3jours", 259200),
])
def test_parse_duration_ok(text, expected):
    assert parse_duration(text) == expected


@pytest.mark.parametrize("text, fragment", [
    ("", "vide"), (None, "vide"), ("abc", "invalide"), ("10x", "Unité inconnue"), ("h", "invalide"),
    ("1h-30m", "invalide"), ("0m", "supérieure à zéro"), ("29d", "trop longue"), ("5w", "trop longue"),
    ("1.5h", "invalide"),
])
def test_parse_duration_errors(text, fragment):
    with pytest.raises(DurationError) as exc:
        parse_duration(text)
    assert fragment in str(exc.value)


def test_parse_duration_without_max():
    assert parse_duration("60d", max_seconds=None) == 60 * 86400


@pytest.mark.parametrize("seconds, expected", [
    (5400, "1 h 30 min"), (60, "1 min"), (45, "45 s"), (86400, "1 j"), (90061, "1 j 1 h 1 min 1 s"),
    (0, "—"), (None, "—"), (604800, "7 j"), (3600, "1 h"),
])
def test_format_duration(seconds, expected):
    assert format_duration(seconds) == expected


# --- hiérarchie ------------------------------------------------------------------------------
BASE = dict(actor_id=1, target_id=2, owner_id=99, actor_top=10, target_top=5, bot_top=20)


def test_check_target_ok():
    assert check_target(**BASE) is None
    assert logic.can_moderate(**BASE)


@pytest.mark.parametrize("changes, fragment", [
    ({"target_id": 1}, "toi-même"),
    ({"target_id": 99}, "propriétaire"),
    ({"target_is_bot": True}, "bot"),
    ({"target_top": 10}, "supérieur ou égal au tien"),
    ({"target_top": 15}, "supérieur ou égal au tien"),
    ({"bot_top": 5}, "au mien"),
    ({"actor_id": 99, "target_top": 30}, "au mien"),
])
def test_check_target_refused(changes, fragment):
    err = check_target(**{**BASE, **changes})
    assert err and fragment in err
    assert not logic.can_moderate(**{**BASE, **changes})


def test_owner_bypasses_hierarchy_but_not_bot():
    assert check_target(**{**BASE, "actor_id": 99, "target_top": 15}) is None


def test_non_member_target_skips_hierarchy():
    assert check_target(**{**BASE, "target_top": None, "bot_top": 0}) is None


# --- paliers ---------------------------------------------------------------------------------
def test_default_escalation():
    steps = logic.DEFAULT_ESCALATION
    assert next_escalation(1, steps) is None
    assert next_escalation(3, steps)["action"] == "timeout"
    assert next_escalation(3, steps)["duration_seconds"] == 3600
    assert next_escalation(4, steps) is None
    assert next_escalation(5, steps)["action"] == "kick"
    assert next_escalation(6, steps) is None
    assert next_escalation(0, []) is None and next_escalation(3, None) is None


def test_next_escalation_ignores_invalid_and_picks_most_severe():
    steps = [{"warns": 2, "action": "timeout", "duration": "1h"},
             {"warns": 2, "action": "ban"},
             {"warns": 3, "action": "explode"},
             {"warns": 4, "action": "timeout", "duration": "nimporte"}]
    assert next_escalation(2, steps)["action"] == "ban"
    assert next_escalation(3, steps) is None
    assert next_escalation(4, steps) is None


def test_normalize_steps():
    steps = normalize_steps([{"warns": "5", "action": "kick", "duration": "2h"},
                             {"warns": 3, "action": "timeout", "duration": "1h30m"}])
    assert [s["warns"] for s in steps] == [3, 5]
    assert steps[0]["duration_seconds"] == 5400
    assert steps[1]["duration"] == "" and steps[1]["duration_seconds"] == 0


@pytest.mark.parametrize("raw, fragment", [
    ([{"warns": "x", "action": "kick"}], "invalide"),
    ([{"warns": 0, "action": "kick"}], "au moins 1"),
    ([{"warns": 2, "action": "mute"}], "action inconnue"),
    ([{"warns": 2, "action": "timeout", "duration": ""}], "Palier 1"),
    ([{"warns": 2, "action": "timeout", "duration": "30d"}], "trop longue"),
    ([{"warns": 2, "action": "kick"}, {"warns": 2, "action": "ban"}], "Deux paliers"),
])
def test_normalize_steps_errors(raw, fragment):
    with pytest.raises(ValueError) as exc:
        normalize_steps(raw)
    assert fragment in str(exc.value)


# --- divers --------------------------------------------------------------------------------
def test_render_dm():
    text = logic.render_dm("{server} | {action} | {reason} | {duration} | {inconnu} {", server="RF",
                           action="timeout", reason=None, duration=5400)
    assert text == "RF | Exclusion temporaire | Aucune raison précisée | 1 h 30 min | {inconnu} {"
    assert "Exampleplayer" in logic.render_dm(None, server="Exampleplayer", action="warn", reason="spam")


def test_is_exempt_and_ids():
    assert logic.is_exempt([1, 2], ["2"])
    assert not logic.is_exempt([1, 2], ["3", ""])
    assert not logic.is_exempt([1], None)
    assert logic.parse_id_list(["12, 34", "56", "abc", "12"]) == ["12", "34", "56"]
    assert logic.parse_id_list(None) == [] and logic.parse_id_list("7 8") == ["7", "8"]
    assert len(logic.audit_reason("mod", "x" * 600)) == 512


# --- dépôt -----------------------------------------------------------------------------------
async def _add(repo, user_id="10", action="warn", **kw):
    params = dict(guild_id=GUILD, user_id=user_id, user_name=f"user{user_id}", moderator_id="1",
                  moderator_name="mod", action=action, reason="r")
    params.update(kw)
    return await repo.add(**params)


async def test_repo_add_count_revoke(core):
    repo = core.modules["moderation"].repo
    now = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)
    a = await _add(repo)
    await _add(repo)
    t = await _add(repo, action="timeout", duration_seconds=3600, now=now)
    await _add(repo, user_id="11")
    assert await repo.count_active_warns(GUILD, "10") == 2
    row = await repo.get(t)
    assert row["expires_at"] == "2026-01-01 13:00:00" and row["source"] == "discord"
    assert await repo.revoke(a) is True
    assert await repo.revoke(a) is False
    assert await repo.revoke(9999) is False
    assert await repo.count_active_warns(GUILD, "10") == 1
    await repo.deactivate(GUILD, "10", "timeout")
    assert (await repo.get(t))["active"] == 0


async def test_repo_list_filters_and_stats(core):
    repo = core.modules["moderation"].repo
    old = datetime.now(timezone.utc) - timedelta(days=40)
    for i in range(30):
        await _add(repo, user_id=str(100 + i % 3))
    await _add(repo, user_id="555", user_name="Bobby", action="ban")
    await _add(repo, action="kick", now=old)
    assert await repo.count() == 32
    assert len(await repo.list(limit=25)) == 25
    assert len(await repo.list(limit=25, offset=25)) == 7
    assert await repo.count(action="ban") == 1
    assert await repo.count(user="bob") == 1
    assert await repo.count(user="100") == 10
    rows = await repo.list(user="555")
    assert rows[0]["user_name"] == "Bobby"
    stats = await repo.stats(days=30)
    assert stats == {"warn": 30, "ban": 1}


# --- module : escalade ------------------------------------------------------------------
async def test_module_escalation(core):
    module = core.modules["moderation"]
    for _ in range(2):
        await _add(module.repo)
    assert await module.escalation_for(GUILD, "10") == (2, None)
    await _add(module.repo)
    count, step = await module.escalation_for(GUILD, "10")
    assert count == 3 and step["action"] == "timeout" and step["duration_seconds"] == 3600
    await module.update_config(escalation=[{"warns": 3, "action": "ban", "duration": ""}])
    assert (await module.escalation_for(GUILD, "10"))[1]["action"] == "ban"


async def test_module_dm_text(core):
    module = core.modules["moderation"]
    txt = await module.dm_text(server="RF", action="warn", reason="spam")
    assert "RF" in txt and "spam" in txt
    await module.update_config(dm_enabled=False)
    assert await module.dm_text(server="RF", action="warn", reason="spam") is None
    user = SimpleNamespace(send=AsyncMock())
    assert await module.send_dm(user, server="RF", action="warn", reason="x") is False
    assert await module.send_dm(user, server="RF", action="warn", reason="x", force=True) is True


# --- cog (introspection et appels simulés) ------------------------------------------------
def test_cog_commands_declared(core):
    cog = core.modules["moderation"].cog()
    cmds = {c.name: c for c in cog.get_app_commands()}
    assert set(cmds) == {"warn", "timeout", "untimeout", "kick", "ban", "unban", "clear", "infractions",
                         "slowmode"}
    assert cmds["ban"].default_permissions.ban_members
    assert cmds["kick"].default_permissions.kick_members
    assert cmds["clear"].default_permissions.manage_messages
    assert cmds["warn"].default_permissions.moderate_members
    assert all(c.guild_only for c in cmds.values())
    assert cmds["timeout"].get_parameter("duree").display_name == "durée"
    import discord
    from discord import app_commands

    tree = app_commands.CommandTree(discord.Client(intents=discord.Intents.none()))
    for c in cmds.values():
        payload = c.to_dict(tree)  # sérialisable pour la synchronisation
        assert payload["name"] == c.name and payload["description"]


def _fake(id_, top=1, bot=False, roles=()):
    return SimpleNamespace(id=id_, bot=bot, mention=f"<@{id_}>", top_role=SimpleNamespace(position=top),
                           roles=[SimpleNamespace(id=r) for r in roles], send=AsyncMock(),
                           timeout=AsyncMock(), kick=AsyncMock())


def _interaction(core, actor):
    guild = SimpleNamespace(id=GUILD, owner_id=99, name="RF", me=_fake(777, top=50), ban=AsyncMock())
    response = SimpleNamespace(is_done=MagicMock(return_value=False), send_message=AsyncMock(),
                               defer=AsyncMock())
    inter = SimpleNamespace(guild=guild, user=actor, response=response, followup=SimpleNamespace(send=AsyncMock()))

    async def defer(**kw):
        response.is_done.return_value = True
    response.defer.side_effect = defer
    return inter


def _last_text(inter):
    for m in (inter.followup.send, inter.response.send_message):
        if m.await_args:
            return m.await_args.args[0]
    return None


async def test_warn_command_escalates(core):
    module = core.modules["moderation"]
    cog = ModerationCog(module)
    core.emit_log = AsyncMock()
    actor, target = _fake(1, top=10), _fake(2, top=2)

    inter = _interaction(core, actor)
    await cog.warn.callback(cog, inter, target, "spam")
    assert "module Modération est désactivé" in _last_text(inter)

    await core.db.set_module_enabled("moderation", True)
    for i in range(3):
        inter = _interaction(core, actor)
        await cog.warn.callback(cog, inter, target, f"spam {i}")
    assert "Sanction automatique (3 avertissements)" in _last_text(inter)
    target.timeout.assert_awaited_once()
    assert target.timeout.await_args.args[0] == timedelta(hours=1)
    rows = await module.repo.list(user="2")
    assert [r["action"] for r in rows] == ["timeout", "warn", "warn", "warn"]
    assert rows[0]["source"] == "auto" and rows[0]["moderator_id"] == "777"
    assert core.emit_log.await_count == 4
    assert core.emit_log.await_args.args[1] == "moderation"
    assert target.send.await_count >= 3  # MP à chaque avertissement + sanction

    # Refus : sur soi-même
    inter = _interaction(core, actor)
    await cog.warn.callback(cog, inter, actor, "x")
    assert "toi-même" in _last_text(inter)


async def test_warn_exempt_role(core):
    module = core.modules["moderation"]
    await core.db.set_module_enabled("moderation", True)
    await module.update_config(exempt_roles=["42"],
                               escalation=[{"warns": 1, "action": "kick", "duration": ""}])
    core.emit_log = AsyncMock()
    cog = ModerationCog(module)
    target = _fake(3, roles=[42])
    inter = _interaction(core, _fake(1, top=10))
    await cog.warn.callback(cog, inter, target, "spam")
    assert "exempté" in _last_text(inter)
    target.kick.assert_not_awaited()


async def test_timeout_bad_duration(core):
    await core.db.set_module_enabled("moderation", True)
    cog = ModerationCog(core.modules["moderation"])
    target = _fake(2)
    inter = _interaction(core, _fake(1, top=10))
    await cog.timeout.callback(cog, inter, target, "40d", None)
    assert "trop longue" in _last_text(inter)
    target.timeout.assert_not_awaited()


# --- web ---------------------------------------------------------------------------------
def test_web_page_and_settings(client):
    r = client.get("/modules/moderation")
    assert r.status_code == 200 and "Sanctions automatiques" in r.text
    data = {
        "dm_enabled": "on", "dm_template": "Salut {action}",
        "step_warns": ["2", "4", ""], "step_action": ["timeout", "ban", "timeout"],
        "step_duration": ["30m", "", ""], "exempt_roles": "123, 456",
    }
    r = client.post("/modules/moderation/settings", data=data, follow_redirects=False)
    assert r.status_code == 303
    r = client.get("/modules/moderation")
    assert "Réglages de modération enregistrés" in r.text
    assert 'value="30m"' in r.text and form_data(r.text, "/modules/moderation/settings#reglages")["exempt_roles"] == ["123", "456"] and "Salut {action}" in r.text


def test_web_settings_invalid(client):
    data = {"step_warns": ["2"], "step_action": ["timeout"], "step_duration": ["abc"]}
    client.post("/modules/moderation/settings", data=data)
    r = client.get("/modules/moderation")
    assert "Paliers non enregistrés" not in r.text  # flash déjà consommé par la redirection suivie
    r = client.post("/modules/moderation/settings", data=data, follow_redirects=False)
    r = client.get("/modules/moderation")
    assert "Paliers non enregistrés" in r.text
    assert 'value="1h"' in r.text  # config par défaut conservée


def test_web_add_revoke_filter(client):
    r = client.post("/modules/moderation/add", data={"user_id": "1234", "user_name": "Alice", "kind": "warn",
                                                     "reason": "insultes"}, follow_redirects=False)
    assert r.status_code == 303
    client.post("/modules/moderation/add", data={"user_id": "5678", "kind": "note", "reason": "à surveiller"})
    client.post("/modules/moderation/add", data={"user_id": "abc", "kind": "warn", "reason": "x"},
                follow_redirects=False)
    r = client.get("/modules/moderation")
    assert "Identifiant du membre invalide" in r.text
    assert "insultes" in r.text and "à surveiller" in r.text and "Web" in r.text

    r = client.get("/modules/moderation", params={"user": "alice"})
    assert "insultes" in r.text and "à surveiller" not in r.text
    r = client.get("/modules/moderation", params={"action": "note"})
    assert "insultes" not in r.text and "à surveiller" in r.text

    r = client.post("/modules/moderation/1/revoke", follow_redirects=False)
    assert r.status_code == 303
    r = client.get("/modules/moderation")
    assert "Avertissement n° 1 révoqué" in r.text and "Révoqué" in r.text
    client.post("/modules/moderation/1/revoke")
    client.post("/modules/moderation/999/revoke", follow_redirects=False)
    r = client.get("/modules/moderation")
    assert "introuvable" in r.text


def test_web_pagination(client):
    for i in range(30):
        client.post("/modules/moderation/add", data={"user_id": str(i + 1), "kind": "warn", "reason": f"r{i}"},
                    follow_redirects=False)
    r = client.get("/modules/moderation")
    assert "Page 1 / 2" in r.text and "Suivant" in r.text
    r = client.get("/modules/moderation", params={"page": 2})
    assert "Page 2 / 2" in r.text and "Précédent" in r.text
    assert "Avertissement : <strong>30</strong>" in r.text


def test_upcoming_step():
    steps = [{"warns": 3, "action": "timeout", "duration": "1h"}, {"warns": 5, "action": "kick"}]
    assert logic.upcoming_step(1, steps)["warns"] == 3
    assert logic.upcoming_step(3, steps)["action"] == "kick"
    assert logic.upcoming_step(5, steps) is None


def test_web_warned_members_first(client):
    for uid, name, n in (("11", "Alice", 1), ("22", "Bob", 2)):
        for _i in range(n):
            client.post("/modules/moderation/add", data={"user_id": uid, "user_name": name, "kind": "warn", "reason": "x"},
                        follow_redirects=False)
    page = client.get("/modules/moderation").text
    block = page[page.index("Membres avertis"):page.index("30 derniers jours")]
    assert block.index("Bob") < block.index("Alice") and "2 avertissements" in block and "À 3 : " in block
    # une entrée révoquée ne compte plus ; un filtre va droit à l'historique
    client.post("/modules/moderation/1/revoke", follow_redirects=False)
    page = client.get("/modules/moderation").text
    assert "Alice" not in page[page.index("Membres avertis"):page.index("30 derniers jours")]
    assert "Membres avertis" not in client.get("/modules/moderation", params={"user": "22"}).text


def test_web_add_returns_to_history(client):
    r = client.post("/modules/moderation/add", data={"user_id": "1", "kind": "note", "reason": "x"}, follow_redirects=False)
    assert r.headers["location"].endswith("#historique")
