"""Tests du module polls (sans Discord)."""
from __future__ import annotations

import asyncio
import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from discordiabot.modules.polls import PollError, logic
from discordiabot.modules.polls.cog import can_create
from discordiabot.modules.polls.views import VOTE_TEMPLATE, build_embed, build_view, vote_custom_id

UTC = timezone.utc
OPTS = [{"emoji": "🍕", "label": "Pizza"}, {"emoji": "", "label": "Burger"}, {"emoji": "🥗", "label": ""}]


# --- logique pure ----------------------------------------------------------------------------------
def test_parse_options():
    assert logic.parse_options_text("🍕 Pizza | Burger |  | 🥗", "|") == OPTS
    assert logic.parse_options_text("A\nB\n\n") == [{"emoji": "", "label": "A"}, {"emoji": "", "label": "B"}]
    assert logic.parse_option("Le 1er choix") == {"emoji": "", "label": "Le 1er choix"}


def test_validate_poll():
    assert logic.validate_poll("Q ?", OPTS) == []
    assert "au moins 2" in logic.validate_poll("Q ?", OPTS[:1])[0]
    assert "maximum 10" in logic.validate_poll("Q ?", [{"emoji": "", "label": str(i)} for i in range(11)])[0]
    assert "obligatoire" in logic.validate_poll("", OPTS)[0]
    assert any("double" in e for e in logic.validate_poll("Q", [{"emoji": "", "label": "A"}] * 2))


@pytest.mark.parametrize("current, idx, multiple, expected", [
    (set(), 0, False, ({0}, "added")),
    ({0}, 1, False, ({1}, "replaced")),          # unique : remplace
    ({1}, 1, False, (set(), "removed")),         # reclic : retire
    (set(), 0, True, ({0}, "added")),
    ({0}, 2, True, ({0, 2}, "added")),           # multiple : cumule
    ({0, 2}, 0, True, ({2}, "removed")),
])
def test_apply_vote(current, idx, multiple, expected):
    assert logic.apply_vote(current, idx, multiple) == expected


def test_tally_and_bars():
    votes = [{"user_id": "1", "option_index": 0}, {"user_id": "2", "option_index": 0},
             {"user_id": "2", "option_index": 1}, {"user_id": "3", "option_index": 9}]
    counts, voters = logic.tally(votes, 3)
    assert counts == [2, 1, 0] and voters == 2
    assert logic.percentages([1, 3]) == [25.0, 75.0]
    assert logic.percentages([0, 0]) == [0.0, 0.0]
    assert logic.progress_bar(0.5, 10) == "█████░░░░░"
    assert logic.progress_bar(0, 4) == "░░░░" and logic.progress_bar(1.5, 4) == "████"
    assert logic.format_pct(66.7) == "66,7 %" and logic.format_pct(50.0) == "50 %"
    lines = logic.results_lines(OPTS, [1, 3, 0], highlight_winner=True)
    assert "`███░░░░░░░░░` 25 % (1 vote)" in lines[0] and lines[1].startswith("🏆 **Burger**")
    assert "votes" in lines[1]
    assert logic.results_lines(OPTS, [1, 3, 0], show=False) == ["**🍕 Pizza**", "**Burger**", "**🥗**"]
    assert logic.winners(OPTS, [2, 2, 0]) == ["🍕 Pizza", "Burger"] and logic.winners(OPTS, [0, 0, 0]) == []


def test_vote_message():
    assert "retiré" in logic.vote_message("removed", OPTS, set(), 0, True)
    msg = logic.vote_message("added", OPTS, {0, 1}, 1, False)
    assert "Tes choix" in msg and "fin du sondage" in msg


def test_regex_and_view():
    m = re.fullmatch(VOTE_TEMPLATE, vote_custom_id(12, 3))
    assert m["id"] == "12" and m["idx"] == "3"
    assert re.fullmatch(VOTE_TEMPLATE, "rbot:poll:12") is None
    poll = {"id": 5, "question": "Q ?", "options": OPTS * 3 + [OPTS[0]], "status": "running", "live_results": 1}
    view = build_view(poll)
    assert len(view.children) == 10
    assert view.children[9].item.custom_id == "rbot:poll:5:9"
    assert view.children[2].item.label is None and str(view.children[2].item.emoji) == "🥗"


def test_embed_hidden_results():
    poll = {"id": 5, "question": "Q ?", "options": OPTS, "status": "running", "live_results": 0,
            "multiple": 1, "anonymous": 1}
    e = build_embed(poll, [{"user_id": "1", "option_index": 0}])
    assert "█" not in e.description and "à la fin" in e.description and "Choix multiple" in e.footer.text
    e = build_embed({**poll, "status": "ended"}, [{"user_id": "1", "option_index": 0}])
    assert "█" in e.description and "Terminé" in e.title


def test_can_create():
    perms = SimpleNamespace(manage_messages=False, administrator=False)
    member = SimpleNamespace(guild_permissions=perms)
    assert not can_create(member, False) and can_create(member, True)
    perms.manage_messages = True
    assert can_create(member, False)


# --- module avec faux salons -----------------------------------------------------------------------
class FakeChannel:
    def __init__(self):
        self.id = 555
        self.sent = []
        self.partial = SimpleNamespace(edit=AsyncMock(), delete=AsyncMock())

    async def send(self, *args, **kwargs):
        self.sent.append((args, kwargs))
        return SimpleNamespace(id=2000 + len(self.sent))

    def get_partial_message(self, mid):
        return self.partial


def fake_bot(core, channel):
    bot = MagicMock()
    bot.is_ready.return_value = True
    bot.get_channel.return_value = channel
    core.bot = bot


def fake_interaction(user_id=1, roles=()):
    inter = MagicMock()
    inter.user = SimpleNamespace(id=user_id, roles=[SimpleNamespace(id=r) for r in roles])
    inter.guild.get_role.return_value = SimpleNamespace(name="Membre")
    inter.response.is_done.return_value = False
    inter.response.send_message = AsyncMock()
    return inter


@pytest.fixture
async def pm(core):
    m = core.modules["polls"]
    await core.db.set_module_enabled("polls", True)
    m.refresh_delay = 0
    return m


async def _create(m, **kw):
    params = {"channel_id": "555", "question": "Pizza ou burger ?", "options": OPTS[:2], **kw}
    return await m.create(**params)


@pytest.mark.asyncio
async def test_create_requires_bot_and_valid(pm, core):
    with pytest.raises(PollError, match="hors ligne"):
        await _create(pm)
    fake_bot(core, FakeChannel())
    with pytest.raises(PollError, match="au moins 2"):
        await _create(pm, options=OPTS[:1])


@pytest.mark.asyncio
async def test_votes_unique_multiple_and_role(pm, core):
    ch = FakeChannel()
    fake_bot(core, ch)
    poll = await _create(pm, required_role_id="7")
    pid = poll["id"]
    assert poll["message_id"] == "2001"

    inter = fake_interaction(1)
    await pm.handle_vote(inter, pid, 0)
    assert "Membre" in inter.response.send_message.call_args.args[0]

    inter = fake_interaction(1, roles=[7])
    await pm.handle_vote(inter, pid, 0)
    assert "Vote enregistré" in inter.response.send_message.call_args.args[0]
    await pm.handle_vote(fake_interaction(1, roles=[7]), pid, 1)
    assert await pm.repo.user_choice(pid, 1) == {1}
    await pm.handle_vote(fake_interaction(1, roles=[7]), pid, 1)
    assert await pm.repo.user_choice(pid, 1) == set()
    await asyncio.sleep(0.01)
    assert ch.partial.edit.await_count >= 1

    multi = await _create(pm, options=OPTS, multiple=True)
    await pm.vote(multi["id"], 2, 0)
    await pm.vote(multi["id"], 2, 2)
    assert await pm.repo.user_choice(multi["id"], 2) == {0, 2}
    with pytest.raises(PollError):
        await pm.vote(multi["id"], 2, 9)


@pytest.mark.asyncio
async def test_tick_ends_polls(pm, core):
    ch = FakeChannel()
    fake_bot(core, ch)
    logs = []
    core.emit_log = AsyncMock(side_effect=lambda e, c="general": logs.append((e.title, c)))
    now = datetime.now(UTC)
    poll = await _create(pm, ends_at=now + timedelta(minutes=5), live_results=False)
    forever = await _create(pm)
    await pm.vote(poll["id"], 1, 1)
    await pm.vote(poll["id"], 2, 1)
    await pm.vote(poll["id"], 3, 0)
    assert await pm.tick(now) == 0
    assert await pm.tick(now + timedelta(minutes=6)) == 1
    assert (await pm.repo.get(poll["id"]))["status"] == "ended"
    assert (await pm.repo.get(forever["id"]))["status"] == "running"
    text = ch.sent[-1][0][0]
    assert "terminé" in text and "Burger" in text and "3 votants" in text
    embed = ch.partial.edit.call_args.kwargs["embed"]
    assert "█" in embed.description
    assert ("📊 Sondage terminé", "polls") in logs
    inter = fake_interaction(4)
    await pm.handle_vote(inter, poll["id"], 0)
    assert "clos" in inter.response.send_message.call_args.args[0]
    ok, _ = await pm.end(poll["id"])
    assert not ok


# --- web -------------------------------------------------------------------------------------------
def test_web_pages(client_factory):
    with client_factory(["polls"]) as c:
        r = c.get("/modules/polls")
        assert r.status_code == 200 and "Nouveau sondage" in r.text
        r = c.post("/modules/polls/create", data={"question": "Q ?", "channel_id": "555",
                                                    "options_text": "A\nB", "duration": "1h"})
        assert r.status_code == 422 and "hors ligne" in r.text
        r = c.post("/modules/polls/create", data={"question": "", "channel_id": "", "options_text": "A"})
        assert r.status_code == 422 and "au moins 2" in r.text and "Choisis un salon" in r.text
        r = c.post("/modules/polls/config", data={"allow_everyone": "on"}, follow_redirects=False)
        assert r.status_code == 303
        assert c.portal.call(c.core.modules["polls"].get_config)["allow_everyone"] is True


def test_web_detail_end_delete(client_factory):
    with client_factory(["polls"]) as c:
        m = c.core.modules["polls"]

        async def seed(anonymous):
            pid = await m.repo.create({"channel_id": "555", "question": "Couleur ?", "anonymous": anonymous,
                                       "options": [{"emoji": "🔴", "label": "Rouge"}, {"emoji": "", "label": "Bleu"}]})
            await m.repo.set_choice(pid, 11, {0})
            await m.repo.set_choice(pid, 12, {0})
            await m.repo.set_choice(pid, 13, {1})
            return pid

        public = c.portal.call(seed, False)
        anon = c.portal.call(seed, True)
        r = c.get(f"/modules/polls/{public}")
        assert r.status_code == 200 and "66,7 %" in r.text and "Utilisateur 11" in r.text
        r = c.get(f"/modules/polls/{anon}")
        assert "Utilisateur 11" not in r.text and "anonyme" in r.text
        r = c.post(f"/modules/polls/{public}/end")
        assert "terminé" in r.text and "Terminé" in r.text
        r = c.post(f"/modules/polls/{public}/delete")
        assert "supprimé" in r.text
        assert c.portal.call(m.repo.get, public) is None
        assert c.get("/modules/polls/9999", follow_redirects=False).status_code == 303
