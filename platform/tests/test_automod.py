"""Tests du module AutoMod (sans connexion Discord)."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import copy
import re

import discord
import pytest

from discordiabot.modules.automod import MODULE, engine
from discordiabot.modules.automod.engine import (
    AutomodState, check_message, count_emojis, domain_allowed, extract_invite_codes, extract_urls,
    find_banned_word, merge_config, normalize_text, plan_actions,
)
from discordiabot.modules.automod.web import run_test

from _forms import form_data

GUILD = 800000000000002000
MOD_ROLE = 1500000000000006000


def cfg_only(fid: str, **options) -> dict:
    """Config avec un seul filtre actif."""
    cfg = merge_config({})
    for f in cfg["filters"].values():
        f["enabled"] = False
    cfg["filters"][fid]["enabled"] = True
    cfg["filters"][fid].update(options)
    return cfg


def check(content: str, cfg: dict, *, state=None, now=0.0, attachments=0, mentions=None, **kw):
    return check_message(content, attachments, mentions, 1, now, state or AutomodState(), cfg, **kw)


def filters_of(violations) -> list[str]:
    return [v.filter for v in violations]


# --- normalisation ------------------------------------------------------------------------
@pytest.mark.parametrize("raw, expected", [
    ("Ça PUE", "ca pue"), ("3l3ph4nt", "elephant"), ("@$$", "ass"), ("Éèêë", "eeee"),
    ("5al0p3", "salope"), ("7rès", "tres"), ("ŒUF", "oeuf"),
])
def test_normalize_text(raw, expected):
    assert normalize_text(raw) == expected


def test_normalize_without_leet():
    assert normalize_text("H3llo É", leet=False) == "h3llo e"


def test_join_spaced_letters_and_collapse():
    assert engine.join_spaced_letters("t es un c o n") == "t es un con"
    assert engine.join_spaced_letters("tu as a b") == "tu as a b"
    assert engine.collapse_repeats("fuuuuck") == "fuck"


# --- mots interdits -----------------------------------------------------------------------
WORDS = ["ass", "connard", "fils de pute", "pute*"]


@pytest.mark.parametrize("text, expected", [
    ("espèce de connard", "connard"),
    ("CONNARD", "connard"),
    ("c.o.n.n.a.r.d", "connard"),
    ("c-o-n-n-a-r-d !", "connard"),
    ("c0nn4rd", "connard"),
    ("cooooonnnnard", "connard"),
    ("c o n n a r d", "connard"),
    ("kiss my @$$", "ass"),
    ("ass", "ass"),
    ("A.S.S", "ass"),
    ("fils  de   pute", "fils de pute"),
    ("fils.de.pute", "fils de pute"),
    ("putes", "pute*"),
    ("connärd", "connard"),
])
def test_banned_words_detected(text, expected):
    assert find_banned_word(text, WORDS) == expected


@pytest.mark.parametrize("text", [
    "quelle classe", "tu as raison", "pas sûr", "la passion", "assez", "en classe de 5e",
    "dispute", "connaissance", "rien à signaler", "",
])
def test_banned_words_false_positives(text):
    assert find_banned_word(text, WORDS) is None


def test_banned_words_substring_mode():
    assert find_banned_word("quelle classe", ["ass"], whole_word=False) == "ass"
    assert find_banned_word("quelle classe", ["ass"], whole_word=True) is None


def test_banned_words_bypass_disabled():
    assert find_banned_word("c0nnard", ["connard"], bypass=False) is None
    assert find_banned_word("c.o.n.n.a.r.d", ["connard"], bypass=False) is None
    assert find_banned_word("Connard", ["connard"], bypass=False) == "connard"


def test_banned_word_with_accent_in_list():
    assert find_banned_word("ENCULÉ", ["enculé"]) == "enculé"
    assert find_banned_word("encule", ["enculé"]) == "enculé"


def test_banned_word_ignores_mentions():
    assert find_banned_word("<@1234> salut", ["1234"]) is None


def test_words_filter_through_engine():
    cfg = cfg_only("words", words=["connard"])
    v = check("t'es un c0nnard", cfg)
    assert filters_of(v) == ["words"] and "connard" in v[0].detail
    assert check("bonjour", cfg) == []


def test_words_empty_list_never_matches():
    assert check("n'importe quoi", cfg_only("words", words=[])) == []


# --- liens --------------------------------------------------------------------------------
def test_extract_urls_variants():
    urls = extract_urls("va sur https://www.Exemple.com/page?x=1, puis <https://evil.ru> et site.fr/abc")
    hosts = [u.host for u in urls]
    assert hosts == ["exemple.com", "evil.ru", "site.fr"]


@pytest.mark.parametrize("text", ["fichier.txt", "ok.bon", "3.14", "a.b", "image.png", "moi@mail"])
def test_extract_urls_no_false_positive(text):
    assert extract_urls(text) == []


def test_extract_url_userinfo_and_port():
    (u,) = extract_urls("http://user@evil.com:8080/x")
    assert u.host == "evil.com"


@pytest.mark.parametrize("url, ok", [
    ("https://youtube.com/watch?v=1", True),
    ("https://www.youtube.com/watch?v=1", True),
    ("https://m.youtube.com/watch", True),
    ("https://youtu.be/abc", True),
    ("https://clips.twitch.tv/x", True),
    ("https://tenor.com/view/x", True),
    ("https://discord.com/channels/1/2/3", True),
    ("https://discord.com/invite/abc", False),
    ("https://youtube.com.evil.ru/x", False),
    ("https://notyoutube.com/x", False),
    ("https://evil.ru", False),
])
def test_domain_allowed(url, ok):
    (u,) = extract_urls(url)
    assert domain_allowed(u, engine.DEFAULT_ALLOWED_DOMAINS) is ok


def test_links_filter():
    cfg = cfg_only("links")
    assert check("regarde https://youtu.be/xyz", cfg) == []
    v = check("regarde https://evil.ru/free-nitro", cfg)
    assert filters_of(v) == ["links"] and "evil.ru" in v[0].detail
    assert filters_of(check("va sur arnaque.xyz", cfg)) == ["links"]
    assert check("pas de lien ici. Fin.", cfg) == []


def test_links_filter_leaves_invites_to_invite_filter():
    cfg = merge_config({})
    cfg["filters"]["links"]["enabled"] = True
    v = check("discord.gg/abcdef", cfg)
    assert filters_of(v) == ["invites"]


# --- invitations --------------------------------------------------------------------------
@pytest.mark.parametrize("text, codes", [
    ("rejoins discord.gg/abc123", ["abc123"]),
    ("https://discord.com/invite/XyZ-9", ["XyZ-9"]),
    ("https://discordapp.com/invite/old", ["old"]),
    ("discord . gg / espace", ["espace"]),
    ("www.discord.gg/www", ["www"]),
    ("dsc.gg/court", ["court"]),
    ("https://discord.com/channels/1/2", []),
    ("discord est bien", []),
])
def test_extract_invite_codes(text, codes):
    assert extract_invite_codes(text) == codes


def test_invite_filter_own_server_allowed():
    cfg = cfg_only("invites")
    assert check("discord.gg/maison", cfg, own_invite_codes={"maison"}) == []
    assert filters_of(check("discord.gg/autre", cfg, own_invite_codes={"maison"})) == ["invites"]


def test_invite_filter_own_not_allowed_when_option_off():
    cfg = cfg_only("invites", allow_own=False)
    assert filters_of(check("discord.gg/maison", cfg, own_invite_codes={"maison"})) == ["invites"]


# --- majuscules ---------------------------------------------------------------------------
def test_caps_filter():
    cfg = cfg_only("caps")
    assert filters_of(check("ARRÊTEZ DE CRIER SVP", cfg)) == ["caps"]
    assert check("OK MDR", cfg) == []  # trop court
    assert check("Bonjour Tout Le Monde, Ça Va ?", cfg) == []
    assert check("<@123456> <@123456> salut toi", cfg) == []


def test_caps_ignores_mentions_and_urls_in_length():
    cfg = cfg_only("caps")
    assert check("LOL https://exemple.com/AAAAAAAAAAAAAAA", cfg) == []


def test_caps_threshold_config():
    cfg = cfg_only("caps", percent=50, min_length=5)
    assert filters_of(check("HELLO world", cfg)) == ["caps"]  # 50 %


# --- mentions -----------------------------------------------------------------------------
def test_mass_mentions():
    cfg = cfg_only("mentions", max_mentions=5)
    many = " ".join(f"<@{i}>" for i in range(100, 105))
    assert filters_of(check(many, cfg)) == ["mentions"]
    assert check("<@1> <@2> <@&3> salut", cfg) == []
    assert filters_of(check("<@1> <@1> <@1> <@&2> <@&2>", cfg)) == ["mentions"]  # répétitions comptées


def test_mentions_known_count_from_discord():
    cfg = cfg_only("mentions", max_mentions=5)
    assert filters_of(check("salut", cfg, mentions=6)) == ["mentions"]


def test_everyone_here():
    cfg = cfg_only("mentions")
    assert filters_of(check("@everyone venez", cfg)) == ["mentions"]
    assert filters_of(check("coucou @here", cfg)) == ["mentions"]
    assert check("@everyone venez", cfg_only("mentions", block_everyone=False)) == []


# --- spam / flood -------------------------------------------------------------------------
def test_flood_with_simulated_clock():
    cfg = cfg_only("spam", duplicates=False)
    state = AutomodState()
    results = [check(f"msg {i}", cfg, state=state, now=i * 0.8, message_id=i, channel_id=9) for i in range(5)]
    assert all(r == [] for r in results[:4])
    assert filters_of(results[4]) == ["spam"]
    assert len(results[4][0].related) == 4


def test_flood_slow_messages_ok():
    cfg = cfg_only("spam", duplicates=False)
    state = AutomodState()
    for i in range(20):
        assert check(f"msg {i}", cfg, state=state, now=i * 1.5) == []


def test_flood_per_member():
    cfg = cfg_only("spam", duplicates=False)
    state = AutomodState()
    for i in range(8):
        v = check_message(f"m{i}", 0, None, i % 2, i * 0.3, state, cfg)  # 2 membres en alternance
        assert v == [] if i < 8 else True
    assert len(state.messages) == 2


def test_flood_related_not_repeated():
    cfg = cfg_only("spam", duplicates=False)
    state = AutomodState()
    out = [check(f"x{i}", cfg, state=state, now=i * 0.1, message_id=i, channel_id=9) for i in range(6)]
    assert len(out[4][0].related) == 4
    assert out[5][0].related == []  # déjà signalés


def test_edit_does_not_count_for_flood():
    cfg = cfg_only("spam", duplicates=False)
    state = AutomodState()
    for i in range(10):
        assert check(f"m{i}", cfg, state=state, now=0.1 * i, track=False) == []
    assert not state.messages


def test_duplicates():
    cfg = cfg_only("spam")
    state = AutomodState()
    assert check("Achetez mes NFT", cfg, state=state, now=0) == []
    assert check("achetez  mes nft", cfg, state=state, now=10) == []
    v = check("Achetez mes NFT", cfg, state=state, now=20)
    assert filters_of(v) == ["spam"] and "répété" in v[0].detail


def test_duplicates_outside_window():
    cfg = cfg_only("spam")
    state = AutomodState()
    for t in (0, 20, 40):
        assert check("salut", cfg, state=state, now=t) == []


def test_duplicates_disabled():
    cfg = cfg_only("spam", duplicates=False)
    state = AutomodState()
    for t in (0, 5, 10):
        assert check("salut", cfg, state=state, now=t) == []


def test_state_cleanup():
    state = AutomodState()
    cfg = cfg_only("spam")
    check("a", cfg, state=state, now=0)
    state.cleanup(now=10_000)
    assert not state.messages


# --- emojis / zalgo -----------------------------------------------------------------------
def test_count_emojis():
    assert count_emojis("😀😀👍🏽 👨‍👩‍👧 🇫🇷 <:pog:123> <a:dance:456> ❤️ 1️⃣") == 9
    assert count_emojis("aucun emoji ici :)") == 0


def test_emoji_filter():
    cfg = cfg_only("emojis", max_emojis=10)
    assert filters_of(check("😀" * 10, cfg)) == ["emojis"]
    assert check("😀" * 9, cfg) == []


def test_zalgo():
    cfg = cfg_only("emojis")
    assert filters_of(check("z̷̢̛a̴̢̛l̷̢̛g̸o̵", cfg)) == ["emojis"]
    assert check("Ça été très éprouvant, Việt Nam", cfg) == []
    assert check("z̷̢̛a̴̢̛l̷̢̛g̸o̵", cfg_only("emojis", zalgo=False)) == []


# --- pièces jointes / spoilers --------------------------------------------------------------
def test_attachments_filter():
    cfg = cfg_only("attachments")
    assert filters_of(check("", cfg, attachments=5)) == ["attachments"]
    assert check("", cfg, attachments=4) == []


def test_spoilers_filter():
    cfg = cfg_only("attachments", max_spoilers=3)
    assert filters_of(check("||a|| ||b|| ||c||", cfg)) == ["attachments"]
    assert check("||a|| ||b||", cfg) == []
    assert check("||a|| ||b|| ||c||", cfg_only("attachments")) == []  # 0 = ignoré


# --- exemptions ---------------------------------------------------------------------------
def test_global_role_exemption_default_moderator():
    cfg = cfg_only("caps")
    cfg["exempt_roles"] = [str(MOD_ROLE)]
    assert check("ARRÊTEZ DE CRIER SVP", cfg, role_ids=[MOD_ROLE]) == []


def test_manage_messages_exemption_option():
    cfg = cfg_only("caps")
    assert check("ARRÊTEZ DE CRIER SVP", cfg, can_manage=True) == []
    cfg["exempt_manage_messages"] = False
    assert filters_of(check("ARRÊTEZ DE CRIER SVP", cfg, can_manage=True)) == ["caps"]


def test_global_channel_exemption_and_thread_parent():
    cfg = cfg_only("caps")
    cfg["exempt_channels"] = ["77"]
    assert check("ARRÊTEZ DE CRIER SVP", cfg, channel_id=77) == []
    assert check("ARRÊTEZ DE CRIER SVP", cfg, channel_id=5, parent_id=77) == []
    assert filters_of(check("ARRÊTEZ DE CRIER SVP", cfg, channel_id=5)) == ["caps"]


def test_per_filter_exemptions():
    cfg = merge_config({})
    cfg["filters"]["caps"]["enabled"] = True
    cfg["filters"]["caps"]["exempt_roles"] = ["42"]
    cfg["filters"]["invites"]["exempt_channels"] = ["8"]
    text = "DISCORD.GG/AUTRESERVEUR VENEZ TOUS"
    assert filters_of(check(text, cfg)) == ["invites", "caps"]
    assert filters_of(check(text, cfg, role_ids=[42])) == ["invites"]
    assert filters_of(check(text, cfg, channel_id=8)) == ["caps"]


def test_disabled_filter_never_fires():
    cfg = merge_config({})
    for f in cfg["filters"].values():
        f["enabled"] = False
    assert check("@everyone discord.gg/x ARRÊTEZ DE CRIER SVP " + "😀" * 20, cfg, attachments=9) == []


# --- config et plan d'actions ---------------------------------------------------------------
def test_merge_config_deep():
    cfg = merge_config({"filters": {"caps": {"percent": 90}}, "inconnu": 1})
    assert cfg["filters"]["caps"]["percent"] == 90
    assert cfg["filters"]["caps"]["min_length"] == 10
    assert cfg["exempt_roles"] == []
    assert "inconnu" not in cfg
    assert cfg["filters"]["links"]["allowed_domains"] == engine.DEFAULT_ALLOWED_DOMAINS


def test_merge_config_drops_unknown_actions():
    cfg = merge_config({"filters": {"caps": {"actions": ["delete", "nuke"]}}})
    assert cfg["filters"]["caps"]["actions"] == ["delete"]


def test_plan_actions_combines_and_cooldown():
    from discordiabot.modules.moderation.logic import parse_duration

    cfg = merge_config({})
    cfg["filters"]["invites"]["actions"] = ["delete", "notify", "warn", "timeout"]
    cfg["filters"]["invites"]["timeout_duration"] = "1h"
    cfg["filters"]["caps"]["actions"] = ["notify", "timeout"]
    vs = [engine.Violation("invites", "x"), engine.Violation("caps", "y")]
    state = AutomodState()
    plan = plan_actions(vs, cfg, parse_duration, state, user=1, now=0)
    assert plan.delete and len(plan.notify_rules) == 2
    assert [v.filter for v in plan.warn] == ["invites"]
    assert plan.timeout == 3600 and plan.timeout_filter == "invites"
    again = plan_actions(vs, cfg, parse_duration, state, user=1, now=10)
    assert again.delete and not again.warn and again.timeout is None  # cooldown
    later = plan_actions(vs, cfg, parse_duration, state, user=1, now=40)
    assert later.warn


def test_plan_actions_bad_duration_fallback():
    from discordiabot.modules.moderation.logic import parse_duration

    cfg = merge_config({})
    cfg["filters"]["caps"]["actions"] = ["timeout"]
    cfg["filters"]["caps"]["timeout_duration"] = "n'importe"
    plan = plan_actions([engine.Violation("caps", "y")], cfg, parse_duration)
    assert plan.timeout == 600


def test_render_notify():
    assert engine.render_notify("{user} : {rule}", "<@1>", ["a", "b"]) == "<@1> : a ; b"


def test_parse_helpers():
    assert engine.parse_id_list(["1, 2", "<@&3>", "x", "2"]) == ["1", "2", "3"]
    assert engine.parse_lines("a\nA\n\n b \r\nc") == ["a", "b", "c"]


def test_run_test_helper():
    cfg = merge_config({})
    assert [v.filter for v in run_test(cfg, "spam", repeat=6)] == ["spam"]
    assert run_test(cfg, "bonjour") == []


# --- intégration avec Discord factice ------------------------------------------------------
class FakeChannel:
    def __init__(self, id_=500):
        self.id = id_
        self.parent_id = None
        self.mention = f"<#{id_}>"
        self.send = AsyncMock()
        self.partial_deleted: list[int] = []
        self.manage = False

    def permissions_for(self, member):
        return SimpleNamespace(manage_messages=self.manage, administrator=False)

    def get_partial_message(self, mid):
        ch = self

        class P:
            async def delete(self_inner):
                ch.partial_deleted.append(mid)
        return P()


class FakeMember(SimpleNamespace):
    def __str__(self):
        return self.name


def fake_member(id_=42, roles=(), top=1):
    return FakeMember(id=id_, bot=False, mention=f"<@{id_}>", name=f"membre{id_}",
                      roles=[SimpleNamespace(id=r) for r in roles], top_role=SimpleNamespace(position=top),
                      timeout=AsyncMock(), kick=AsyncMock(), send=AsyncMock())


def fake_message(content, member=None, channel=None, guild=None, mid=1, attachments=0):
    guild = guild or SimpleNamespace(id=GUILD, name="RF", me=SimpleNamespace(id=777, mention="<@777>",
                                                                          top_role=SimpleNamespace(position=50)),
                                     ban=AsyncMock(), vanity_url_code=None)
    return SimpleNamespace(id=mid, content=content, author=member or fake_member(), channel=channel or FakeChannel(),
                           guild=guild, webhook_id=None, attachments=[object()] * attachments,
                           raw_mentions=[], raw_role_mentions=[], delete=AsyncMock())


async def _enable(core, *names):
    for n in names:
        await core.db.set_module_enabled(n, True)


async def test_module_ignores_when_disabled(core):
    mod = core.modules["automod"]
    msg = fake_message("discord.gg/autre")
    assert await mod.handle_message(msg) == []
    msg.delete.assert_not_awaited()


async def test_module_ignores_bots_webhooks_other_guild(core):
    mod = core.modules["automod"]
    await _enable(core, "automod")
    bot_msg = fake_message("discord.gg/autre")
    bot_msg.author.bot = True
    assert await mod.handle_message(bot_msg) == []
    hook = fake_message("discord.gg/autre")
    hook.webhook_id = 1
    assert await mod.handle_message(hook) == []
    other = fake_message("discord.gg/autre", guild=SimpleNamespace(id=1, name="x", me=None))
    assert await mod.handle_message(other) == []


async def test_module_invite_delete_notify_log(core, monkeypatch):
    mod = core.modules["automod"]
    await _enable(core, "automod")
    logged = []
    monkeypatch.setattr(core, "emit_log", AsyncMock(side_effect=lambda e, c="general": logged.append((e, c))))
    msg = fake_message("rejoignez discord.gg/autre")
    v = await mod.handle_message(msg)
    assert [x.filter for x in v] == ["invites"]
    msg.delete.assert_awaited_once()
    msg.channel.send.assert_awaited_once()
    args, kwargs = msg.channel.send.call_args
    assert "<@42>" in args[0] and kwargs["delete_after"] == 5
    assert any(c == "automod" for _, c in logged)
    rows = await mod.repo.recent()
    assert rows[0]["filter"] == "invites" and "message supprimé" in rows[0]["actions"]
    assert "avertissement ignoré" in rows[0]["actions"]  # modération inactive


async def test_module_exempt_manage_messages(core):
    mod = core.modules["automod"]
    await _enable(core, "automod")
    ch = FakeChannel()
    ch.manage = True
    assert await mod.handle_message(fake_message("discord.gg/autre", channel=ch)) == []


async def test_module_exempt_moderator_role(core):
    mod = core.modules["automod"]
    await _enable(core, "automod")
    cfg = await mod.settings()
    cfg["exempt_roles"] = [str(MOD_ROLE)]
    await mod.set_config(cfg)
    msg = fake_message("discord.gg/autre", member=fake_member(roles=[MOD_ROLE]))
    assert await mod.handle_message(msg) == []


async def test_module_edit_is_checked(core):
    mod = core.modules["automod"]
    await _enable(core, "automod")
    msg = fake_message("discord.gg/autre")
    v = await mod.handle_message(msg, edited=True)
    assert [x.filter for x in v] == ["invites"]
    rows = await mod.repo.recent()
    assert "modifié" in rows[0]["detail"]


async def test_module_own_invite_resolved_via_bot(core):
    mod = core.modules["automod"]
    await _enable(core, "automod")
    core.bot = SimpleNamespace(fetch_invite=AsyncMock(return_value=SimpleNamespace(guild=SimpleNamespace(id=GUILD))))
    try:
        assert await mod.handle_message(fake_message("discord.gg/maison")) == []
        assert await mod.handle_message(fake_message("discord.gg/maison")) == []
        core.bot.fetch_invite.assert_awaited_once()  # cache
    finally:
        core.bot = None


async def test_module_never_raises(core):
    mod = core.modules["automod"]
    await _enable(core, "automod")
    msg = fake_message("discord.gg/autre")
    msg.delete = AsyncMock(side_effect=discord.Forbidden(MagicMock(status=403), "non"))
    msg.channel.send = AsyncMock(side_effect=RuntimeError("boum"))
    v = await mod.handle_message(msg)
    assert [x.filter for x in v] == ["invites"]
    broken = SimpleNamespace(guild=SimpleNamespace(id=GUILD), author=None)
    assert await mod.handle_message(broken) == []


async def test_flood_deletes_burst_and_timeouts(core):
    mod = core.modules["automod"]
    await _enable(core, "automod")
    member, ch = fake_member(), FakeChannel()
    for i in range(5):
        await mod.handle_message(fake_message(f"msg {i}", member=member, channel=ch, mid=100 + i))
    assert sorted(ch.partial_deleted) == [100, 101, 102, 103]
    member.timeout.assert_awaited_once()
    assert member.timeout.call_args.args[0].total_seconds() == 300
    # Rafale suivante : la sanction n'est pas réappliquée (cooldown)
    await mod.handle_message(fake_message("msg 6", member=member, channel=ch, mid=106))
    member.timeout.assert_awaited_once()


async def test_warn_and_escalation_with_moderation(core):
    mod = core.modules["automod"]
    moderation = core.modules["moderation"]
    await _enable(core, "automod", "moderation")
    cfg = await mod.settings()
    cfg["filters"]["caps"].update(enabled=True, actions=["delete", "warn"])
    await mod.set_config(cfg)
    member = fake_member(top=1)
    texts = ["ARRÊTEZ DE CRIER SVP", "JE CRIE ENCORE PLUS FORT", "ET UNE TROISIÈME FOIS"]
    for i, t in enumerate(texts):
        mod.state.sanctions.clear()  # contourne le délai anti-répétition entre deux sanctions
        await mod.handle_message(fake_message(t, member=member, mid=i))
    rows = await moderation.repo.list(user=str(member.id))
    actions = sorted(r["action"] for r in rows)
    assert actions == ["timeout", "warn", "warn", "warn"]
    assert all(r["source"] == "auto" for r in rows)
    assert all(r["moderator_id"] == "777" for r in rows)
    member.timeout.assert_awaited_once()  # palier par défaut : 3 avertissements → exclusion 1 h
    assert member.timeout.call_args.args[0].total_seconds() == 3600
    hits = await mod.repo.recent()
    assert "palier de 3 avertissements" in hits[0]["actions"]


async def test_escalation_respects_moderation_exempt_roles(core):
    mod = core.modules["automod"]
    moderation = core.modules["moderation"]
    await _enable(core, "automod", "moderation")
    await moderation.update_config(exempt_roles=["55"],
                                   escalation=[{"warns": 1, "action": "kick", "duration": ""}])
    member = fake_member(roles=[55])
    guild = fake_message("").guild
    note = await mod.warn(guild, member, engine.Violation("caps", "x"))
    assert "exempté" in note
    member.kick.assert_not_awaited()


async def test_escalation_kick(core):
    mod = core.modules["automod"]
    moderation = core.modules["moderation"]
    await _enable(core, "automod", "moderation")
    await moderation.update_config(escalation=[{"warns": 1, "action": "kick", "duration": ""}])
    member = fake_member()
    guild = fake_message("").guild
    note = await mod.warn(guild, member, engine.Violation("caps", "x"))
    assert "expulsion" in note
    member.kick.assert_awaited_once()


async def test_kick_action_recorded(core):
    mod = core.modules["automod"]
    await _enable(core, "automod", "moderation")
    cfg = await mod.settings()
    cfg["filters"]["mentions"]["actions"] = ["delete", "kick"]
    await mod.set_config(cfg)
    member = fake_member()
    await mod.handle_message(fake_message("@everyone free nitro", member=member))
    member.kick.assert_awaited_once()
    rows = await core.modules["moderation"].repo.list(user=str(member.id))
    assert [r["action"] for r in rows] == ["kick"]


async def test_log_embed_contents():
    msg = fake_message("discord.gg/x")
    e = MODULE.log_embed(msg, [engine.Violation("invites", "Invitation : discord.gg/x")], ["message supprimé"])
    assert "Invitations" in e.title
    names = [f.name for f in e.fields]
    assert names[:4] == ["Membre", "Salon", "Détection", "Actions"]


async def test_hit_repo_stats(core):
    repo = core.modules["automod"].repo
    for f in ("caps", "caps", "links"):
        await repo.add(user_id=1, user_name="a", channel_id=2, filter=f, detail="d", content="x" * 500,
                       actions=["message supprimé"])
    assert await repo.stats() == {"caps": 2, "links": 1}
    rows = await repo.recent(filter="links")
    assert len(rows) == 1
    assert len((await repo.recent())[0]["content_excerpt"]) <= 300


# --- web ----------------------------------------------------------------------------------
def test_web_page(client_factory):
    with client_factory(["automod"]) as c:
        r = c.get("/modules/automod")
        assert r.status_code == 200
        for txt in ("AutoMod", "Testeur", "Mots interdits", "Invitations Discord", "Dernières détections",
                    "Détections · 7 jours", "youtube.com", "Vue d'ensemble", "Dictionnaires", "Filtres",
                    "Mots personnalisés", "Exemptions", "Journal", "Standard", "Bienveillant", "Strict"):
            assert txt in r.text
        assert "module Modération est inactif" in r.text


def test_web_tester(client_factory):
    with client_factory(["automod"]) as c:
        r = c.post("/modules/automod/test", data={"content": "rejoignez discord.gg/abc", "repeat": "1"})
        assert r.status_code == 200
        assert "1 filtre déclenché" in r.text and "discord.gg/abc" in r.text
        r = c.post("/modules/automod/test", data={"content": "bonjour à tous"})
        assert "Aucun filtre déclenché" in r.text
        r = c.post("/modules/automod/test", data={"content": "spam", "repeat": "8"})
        assert "Spam / flood" in r.text and "filtre déclenché" in r.text
        r = c.post("/modules/automod/test", data={"content": "", "attachments": "abc", "repeat": "-3"})
        assert r.status_code == 200


def test_web_save_filter(client_factory):
    with client_factory(["automod"]) as c:
        r = c.post("/modules/automod/filters/caps", data={"enabled": "on", "percent": "500", "min_length": "x",
                                                          "action_notify": "on", "action_timeout": "on",
                                                          "timeout_duration": "1h", "exempt_roles": "1, 2",
                                                          "exempt_channels": "3"}, follow_redirects=False)
        assert r.status_code == 303
        r = c.post("/modules/automod/words", data={"custom_word": ["connard|2|mot"], "bulk_words": "fils de pute;3"},
                   follow_redirects=False)
        assert r.status_code == 303
        mod = c.core.modules["automod"]
        cfg = c.portal.call(mod.settings)
        caps = cfg["filters"]["caps"]
        assert caps["percent"] == 100 and caps["min_length"] == 12  # valeur invalide : réglage actuel conservé
        assert caps["actions"] == ["notify", "timeout"] and caps["timeout_duration"] == "1h"
        assert caps["exempt_roles"] == ["1", "2"] and caps["exempt_channels"] == ["3"]
        assert [w["terme"] for w in cfg["filters"]["words"]["custom_words"]] == ["connard", "fils de pute"]
        r = c.post("/modules/automod/test", data={"content": "c0nnard"})
        assert "Mots interdits" in r.text


def test_web_save_filter_bad_duration_and_unknown(client_factory):
    with client_factory(["automod"]) as c:
        r = c.post("/modules/automod/filters/caps", data={"action_timeout": "on", "timeout_duration": "bof"})
        assert r.status_code == 200 and "Durée invalide" in r.text
        r = c.post("/modules/automod/filters/nope", data={})
        assert "Filtre inconnu" in r.text
        r = c.post("/modules/automod/filters/words", data={})
        assert "Filtre inconnu" in r.text


def test_web_global_settings_and_journal(client_factory):
    with client_factory(["automod"]) as c:
        r = c.post("/modules/automod/settings", data={"exempt_roles": "9", "notify_template": "{user} stop ({rule})"})
        assert r.status_code == 200
        assert "Réglages généraux" in r.text and "{user} stop ({rule})" in r.text
        mod = c.core.modules["automod"]
        c.portal.call(lambda: mod.repo.add(user_id=5, user_name="Bob", channel_id=1, filter="caps",
                                           detail="80 % de majuscules", content="SALUT", actions="message supprimé"))
        r = c.get("/modules/automod")
        assert "Bob" in r.text and "80 % de majuscules" in r.text
        r = c.get("/modules/automod?filter=links")
        assert "80 % de majuscules" not in r.text
        r = c.get("/modules/automod?filter=caps")
        assert "80 % de majuscules" in r.text
        r = c.get("/modules/automod?user=5")
        assert "80 % de majuscules" in r.text
        r = c.get("/modules/automod?user=6")
        assert "80 % de majuscules" not in r.text


def test_web_with_moderation(client_factory):
    with client_factory(["automod", "moderation"]) as c:
        r = c.get("/modules/automod")
        assert r.status_code == 200
        assert c.get("/modules/moderation").status_code == 200


# ==========================================================================================
# Dictionnaires intégrés
# ==========================================================================================
from discordiabot.modules.automod import dictionaries as dico  # noqa: E402

STD = engine.default_config()


def words_hits(text: str, cfg: dict | None = None) -> list:
    """Détections du filtre mots + arnaques avec la config Standard (ou fournie)."""
    return [v for v in check(text, cfg or STD) if v.filter in ("words", "scam")]


def test_dictionary_files_are_well_formed():
    cats = dico.load_categories()
    assert list(cats) == ["insults_fr", "insults_en", "hate_fr", "hate_en", "sexual_fr", "sexual_en",
                          "harassment", "scam"]
    expected = {"insults_fr": {1, 2}, "insults_en": {1, 2}, "hate_fr": {3}, "hate_en": {3}, "sexual_fr": {2, 3},
                "sexual_en": {2, 3}, "harassment": {3}, "scam": {3}}
    keys = set()
    for cid, cat in cats.items():
        assert len(cat.entries) >= 20, cid
        assert cat.title and cat.rule and cat.description
        assert {e.severity for e in cat.entries} <= expected[cid], cid
        for e in cat.entries:
            assert e.mode in dico.MODES and e.term.strip()
            assert e.key not in keys, e.key
            keys.add(e.key)
            for form in e.forms:
                assert dico.term_words(form), form
    assert sum(len(c.entries) for c in cats.values()) >= 230
    assert {"marques", "appats", "officiels"} <= set(cats["scam"].extra)


@pytest.mark.parametrize("text, category, severity", [
    ("t'es qu'un con", "insults_fr", 1),
    ("ferme ta gueule", "insults_fr", 1),
    ("espèce de c0nn4rd", "insults_fr", 2),
    ("fils.de.pute", "insults_fr", 2),
    ("NTM", "insults_fr", 2),
    ("va te faire encuuuler", "insults_fr", 2),
    ("you're a dumbass", "insults_en", 1),
    ("fuck you", "insults_en", 2),
    ("what an a$$hole", "insults_en", 2),
    ("sale pédé", "hate_fr", 3),
    ("retourne dans ton pays", "hate_fr", 3),
    ("les femmes à la cuisine", "hate_fr", 3),
    ("n1gg3r", "hate_en", 3),
    ("f a g g o t", "hate_en", 3),
    ("envoie tes nudes", "sexual_fr", 3),
    ("regarde ce porno", "sexual_fr", 2),
    ("send nudes", "sexual_en", 3),
    ("va te pendre", "harassment", 3),
    ("suicide-toi", "harassment", 3),
    ("kys", "harassment", 3),
    ("k.y.s", "harassment", 3),
    ("just kill urself", "harassment", 3),
])
def test_dictionary_categories_detected(text, category, severity):
    (v,) = words_hits(text)
    assert v.filter == "words" and v.category == category and v.severity == severity
    assert v.hits and v.matched and v.term


@pytest.mark.parametrize("text", [
    "nitro gratuit pour tout le monde", "FREE NITRO here", "free steam gift", "@everyone airdrop live",
    "I accidentally reported your account", "j'ai signalé ton compte par erreur", "free robux",
    "https://dlscord-gift.com/claim", "https://discorcl.com/xyz", "va sur steamcommunlty.ru/trade",
    "https://steamcommunity-gift.ru/a", "https://free-discord-nitro.xyz/a", "https://d1scord.com/gift",
    "https://steamcommunity.com.evil.ru/id/x",
])
def test_scam_detected(text):
    vs = words_hits(text)
    assert [v.filter for v in vs] == ["scam"]
    assert vs[0].severity == 3 and vs[0].term


@pytest.mark.parametrize("text", [
    "https://discord.com/channels/1/2", "https://discord.gift/AbCd", "https://steamcommunity.com/id/moi",
    "https://store.steampowered.com/app/730", "https://discordbotlist.com/bots", "https://www.steamgifts.com",
    "regardez https://youtu.be/xyz",
])
def test_scam_official_domains_not_flagged(text):
    assert words_hits(text) == []


# Phrases saines courantes : aucune détection en Standard (le plus large).
SAFE_FR = [
    "je suis content de te voir", "attends une seconde", "la classe ce clip", "on va analyser la game",
    "l'assassin est dans la maison", "je l'ai tué en un headshot", "on se fait défoncer à chaque round",
    "il m'a niqué ma ranked", "putain le boss est trop dur", "c'est de la merde ce patch", "quel bordel ce lobby",
    "je suis en retard, désolé", "le bassin d'Arcachon", "il a mis sa salopette", "une dispute avec mon frère",
    "c'est une connerie ce matchmaking", "je pars au Niger cet été", "le PDG d'Ubisoft", "gg ez noob",
    "on l'a massacré en 1v1", "je vais te tuer en duel", "j'ai la crève depuis lundi", "concours de skins",
    "la constitution française", "connexion perdue", "contenu du DLC", "Comic-Con c'était top",
    "je me suis attardé sur la map", "tu as raison", "assez joué pour ce soir", "la passion du jeu",
    "le moteur est bridé à 60 fps", "une tapette à mouches", "il a violé le règlement du tournoi",
    "on lance une partie de valo ?", "bon appétit les gars", "le cocktail était bon", "Scunthorpe United",
]
SAFE_EN = [
    "that was a classic play", "nice assessment", "I killed him with a headshot", "we got destroyed",
    "this game is shit lol", "what the fuck was that", "fucking hell", "skill issue", "cocktail party",
    "the therapist said", "grape juice", "Pakistan vs India", "Nigeria won", "spicy take", "cumulative score",
    "pros and cons", "sob story", "fagot of wood", "Dick Grayson is Nightwing", "raccoon city", "Scunthorpe",
    "Middlesex", "bitcoin price is up", "the cocoon", "a bite to eat",
]


@pytest.mark.parametrize("text", SAFE_FR + SAFE_EN)
def test_no_false_positives(text):
    assert words_hits(text) == [], text


def test_gaming_tolerance_is_documented():
    desc = dico.load_categories()["insults_fr"].description
    assert "tolérés" in desc and "défoncer" in desc and "niquer" in desc


def test_builtin_whitelist_scunthorpe_with_substring_word():
    cfg = copy.deepcopy(STD)
    cfg["filters"]["words"]["custom_words"] = [{"terme": "cunt", "gravite": 2, "mode": "sous-chaîne"},
                                               {"terme": "anal", "gravite": 2, "mode": "sous-chaîne"}]
    assert words_hits("Scunthorpe United", cfg) == []
    assert words_hits("une analyse parfaite", cfg) == []
    assert words_hits("xxcuntxx", cfg)[0].term == "cunt"


def test_custom_whitelist_wins_over_dictionaries():
    cfg = copy.deepcopy(STD)
    assert words_hits("c'est con", cfg)
    cfg["filters"]["words"]["whitelist"] = ["con"]
    assert words_hits("c'est con", cfg) == []
    assert words_hits("connard", cfg)  # mot exact seulement
    cfg["filters"]["words"]["whitelist"] = ["kikoo"]
    cfg["filters"]["words"]["custom_words"] = [{"terme": "koo", "gravite": 1, "mode": "sous-chaîne"}]
    assert words_hits("salut kikoo", cfg) == []
    assert words_hits("kookie", cfg)


def test_disabled_entries():
    cfg = copy.deepcopy(STD)
    assert words_hits("connard", cfg)
    cfg["disabled_entries"] = ["insults_fr:connard"]
    assert words_hits("connard", cfg) == []
    assert words_hits("connasse", cfg)
    cfg["disabled_entries"] = ["scam:free nitro"]
    assert words_hits("free nitro", cfg) == []


def test_min_severity_and_categories():
    cfg = copy.deepcopy(STD)
    cfg["filters"]["words"]["min_severity"] = 3
    cfg["filters"]["words"]["custom_words"] = [{"terme": "tryhard", "gravite": 1, "mode": "mot"}]
    assert words_hits("connard", cfg) == []
    assert words_hits("kys", cfg)[0].severity == 3
    (v,) = words_hits("sale tryhard", cfg)  # les mots personnalisés s'appliquent toujours
    assert v.category == dico.CUSTOM and v.severity == 1
    cfg["filters"]["words"]["categories"]["harassment"] = False
    assert words_hits("kys", cfg) == []


def test_bypass_option_off():
    cfg = copy.deepcopy(STD)
    cfg["filters"]["words"]["detect_bypass"] = False
    assert words_hits("c0nnard", cfg) == []
    assert words_hits("Connard", cfg)


def test_most_severe_hit_reported_first():
    (v,) = words_hits("connard, va te pendre")
    assert v.severity == 3 and v.category == "harassment"
    assert {h.category for h in v.hits} == {"harassment", "insults_fr"}


def test_mask_and_parse_custom_word():
    assert dico.mask("connard") == "c*****d"
    assert dico.mask("fils de pute") == "f**s d* p**e"
    assert dico.mask("tg") == "t*"
    assert dico.parse_custom_word("pute*") == {"terme": "pute", "gravite": 2, "mode": "préfixe"}
    assert dico.parse_custom_word("*nul*")["mode"] == "sous-chaîne"
    assert dico.parse_custom_word("tryhard;3") == {"terme": "tryhard", "gravite": 3, "mode": "mot"}
    assert dico.parse_custom_word("x;9")["gravite"] == 3
    assert dico.parse_custom_word("  ;2") is None


def test_matcher_is_cached_and_recompiled_on_change():
    cfg = copy.deepcopy(STD)
    m1 = engine.matcher_for(cfg)
    assert engine.matcher_for(copy.deepcopy(cfg)) is m1
    cfg["filters"]["words"]["custom_words"] = [{"terme": "nouveau", "gravite": 1, "mode": "mot"}]
    assert engine.matcher_for(cfg) is not m1


def test_performance_1000_messages():
    import time

    msgs = ["salut tout le monde, on lance une partie ce soir ?", "gg ez on les a défoncés",
            "je l'ai tué en un headshot, trop fort", "https://youtube.com/watch?v=abc regarde ce clip",
            "il m'a niqué ma ranked ce bouffon", "Bon, je vais manger, à plus tard les gars"]
    state = AutomodState()
    engine.matcher_for(STD)  # compilation hors mesure (faite au chargement en production)
    t = time.perf_counter()
    for i in range(1000):
        check_message(f"{msgs[i % len(msgs)]} {i}", 0, None, i % 25, i * 0.2, state, STD)
    assert time.perf_counter() - t < 1.0


# ==========================================================================================
# Préréglages et actions par gravité
# ==========================================================================================
import copy  # noqa: E402


@pytest.mark.parametrize("pid", engine.PRESET_IDS)
def test_presets_apply_and_state(pid):
    cfg = engine.apply_preset(merge_config({}), pid)
    assert engine.preset_state(cfg) == (pid, pid)
    assert engine.preset_diff(cfg, pid) == []
    cfg["filters"]["caps"]["percent"] = 99
    cfg["filters"]["caps"]["enabled"] = True
    assert engine.preset_state(cfg) == ("custom", pid)


def test_default_config_is_standard():
    assert engine.preset_state(engine.default_config()) == ("standard", "standard")


def test_standard_preset_matches_spec():
    p = engine.apply_preset(merge_config({}), "standard")
    sa = p["filters"]["words"]["severity_actions"]
    assert sa["1"]["actions"] == ["delete", "notify"]
    assert sa["2"]["actions"] == ["delete", "warn"]
    assert sa["3"]["actions"] == ["delete", "warn", "timeout"] and sa["3"]["timeout_duration"] == "1h"
    assert p["filters"]["scam"]["actions"] == ["delete", "timeout"] and p["filters"]["scam"]["timeout_duration"] == "1d"
    assert all(p["filters"]["words"]["categories"].values())


def test_gentle_preset_tolerates_insults():
    cfg = engine.apply_preset(merge_config({}), "gentle")
    assert words_hits("connard", cfg) == []
    assert words_hits("kys", cfg)
    assert words_hits("free nitro", cfg)


def test_preset_keeps_custom_words_and_exemptions():
    cfg = merge_config({})
    cfg["filters"]["words"]["custom_words"] = [{"terme": "tryhard", "gravite": 2, "mode": "mot"}]
    cfg["exempt_roles"] = ["9"]
    cfg["filters"]["links"]["allowed_domains"] = ["exemple.fr"]
    out = engine.apply_preset(cfg, "strict")
    assert out["filters"]["words"]["custom_words"] == cfg["filters"]["words"]["custom_words"]
    assert out["exempt_roles"] == ["9"] and out["filters"]["links"]["allowed_domains"] == ["exemple.fr"]
    assert out["filters"]["links"]["enabled"] and out["preset"] == "strict"


def test_preset_diff_labels():
    cfg = engine.apply_preset(merge_config({}), "standard")
    diff = engine.preset_diff(cfg, "strict")
    labels = [d["label"] for d in diff]
    assert "Filtre « Liens »" in labels
    assert any(d["label"].startswith("Gravité 2") and "Exclusion" in d["after"] for d in diff)
    assert any(d["label"] == "Arnaques & hameçonnage : actions" and d["after"] == "Supprimer, Expulsion"
               for d in diff)


@pytest.mark.parametrize("text, expected", [
    ("t'es con", {"delete": True, "notify": True, "warn": 0, "timeout": None}),
    ("connard", {"delete": True, "notify": False, "warn": 1, "timeout": None}),
    ("kys", {"delete": True, "notify": False, "warn": 1, "timeout": 3600}),
    ("free nitro", {"delete": True, "notify": False, "warn": 0, "timeout": 86400}),
])
def test_actions_by_severity_standard(text, expected):
    from discordiabot.modules.moderation.logic import parse_duration

    vs = words_hits(text)
    plan = plan_actions(vs, STD, parse_duration)
    assert plan.delete is expected["delete"]
    assert bool(plan.notify_rules) is expected["notify"]
    assert len(plan.warn) == expected["warn"]
    assert plan.timeout == expected["timeout"]


def test_notify_rule_depends_on_category():
    (v,) = words_hits("sale pédé")
    assert "haineux" in v.rule
    (v,) = words_hits("free nitro")
    assert "arnaque" in v.rule


def test_describe_actions():
    (v,) = words_hits("kys")
    assert engine.describe_actions(v, STD) == ["Supprimer", "Avertissement", "Exclusion 1h"]


# ==========================================================================================
# Migration douce de l'ancienne configuration (production)
# ==========================================================================================
LEGACY = {"exempt_roles": ["1500000000000006000"], "exempt_channels": [], "exempt_manage_messages": True,
          "notify_template": "⚠️ {user}, {rule}.", "filters": {
              "words": {"enabled": True, "actions": ["delete", "notify"], "timeout_duration": "10m",
                        "exempt_roles": [], "exempt_channels": [], "words": [], "whole_word": True,
                        "detect_bypass": True},
              "links": {"enabled": False, "actions": ["delete", "notify"], "timeout_duration": "10m",
                        "exempt_roles": [], "exempt_channels": [],
                        "allowed_domains": ["youtube.com", "youtu.be", "twitch.tv", "tenor.com", "giphy.com",
                                            "discord.com/channels"]},
              "invites": {"enabled": True, "actions": ["delete", "notify", "warn"], "timeout_duration": "10m",
                          "exempt_roles": [], "exempt_channels": [], "allow_own": True},
              "caps": {"enabled": False, "actions": ["delete", "notify"], "timeout_duration": "10m",
                       "exempt_roles": [], "exempt_channels": [], "percent": 70, "min_length": 10},
              "mentions": {"enabled": True, "actions": ["delete", "warn"], "timeout_duration": "10m",
                           "exempt_roles": [], "exempt_channels": [], "max_mentions": 5, "block_everyone": True},
              "spam": {"enabled": True, "actions": ["delete", "timeout"], "timeout_duration": "5m",
                       "exempt_roles": [], "exempt_channels": [], "max_messages": 5, "interval": 5,
                       "duplicates": True, "max_duplicates": 3, "duplicate_interval": 30},
              "emojis": {"enabled": False, "actions": ["delete", "notify"], "timeout_duration": "10m",
                         "exempt_roles": [], "exempt_channels": [], "max_emojis": 10, "zalgo": True,
                         "zalgo_marks": 3},
              "attachments": {"enabled": False, "actions": ["delete"], "timeout_duration": "10m",
                              "exempt_roles": [], "exempt_channels": [], "max_attachments": 5,
                              "max_spoilers": 0}}}


def test_legacy_config_keeps_behaviour():
    cfg = merge_config(copy.deepcopy(LEGACY))
    w = cfg["filters"]["words"]
    assert not any(w["categories"].values())
    assert cfg["filters"]["scam"]["enabled"] is False
    assert all(sa["actions"] == ["delete", "notify"] for sa in w["severity_actions"].values())
    assert cfg["notify_template"] == "⚠️ {user}, {rule}."
    assert cfg["filters"]["links"]["allowed_domains"] == LEGACY["filters"]["links"]["allowed_domains"]
    assert cfg["filters"]["links"]["exempt_channels"] == []
    assert engine.preset_state(cfg) == ("custom", "")
    assert "words" not in w and "whole_word" not in w
    # aucune nouvelle détection : mêmes résultats qu'avant
    for text in ("connard", "free nitro", "kys"):
        assert check(text, cfg) == []
    assert filters_of(check("rejoins discord.gg/abc", cfg)) == ["invites"]


def test_legacy_words_become_custom_words():
    legacy = copy.deepcopy(LEGACY)
    legacy["filters"]["words"]["words"] = ["connard", "pute*", "fils de pute"]
    legacy["filters"]["words"]["actions"] = ["delete", "timeout"]
    legacy["filters"]["words"]["timeout_duration"] = "1h"
    cfg = merge_config(legacy)
    cw = cfg["filters"]["words"]["custom_words"]
    assert [(w["terme"], w["mode"]) for w in cw] == [("connard", "mot"), ("pute", "préfixe"),
                                                    ("fils de pute", "mot")]
    (v,) = check("des putes", cfg)
    assert v.category == dico.CUSTOM
    assert engine.actions_for(v, cfg) == (["delete", "timeout"], "1h")


def test_legacy_substring_mode_migrated():
    legacy = copy.deepcopy(LEGACY)
    legacy["filters"]["words"].update(words=["ass"], whole_word=False)
    cfg = merge_config(legacy)
    assert cfg["filters"]["words"]["custom_words"] == [{"terme": "ass", "gravite": 2, "mode": "sous-chaîne"}]
    assert check("classe", cfg) == []  # liste blanche intégrée
    assert check("bypass", cfg)


async def test_hits_table_migration(tmp_path):
    from discordiabot.db import Database
    from discordiabot.modules.automod.repo import HitRepo, migrate

    db = Database(tmp_path / "old.db")
    await db.connect()
    await db.executescript("CREATE TABLE automod_hits (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL,"
                           " user_id TEXT NOT NULL, user_name TEXT NOT NULL DEFAULT '', channel_id TEXT NOT NULL"
                           " DEFAULT '', filter TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '', content_excerpt"
                           " TEXT NOT NULL DEFAULT '', actions TEXT NOT NULL DEFAULT '');")
    await db.execute("INSERT INTO automod_hits(ts, user_id, filter) VALUES ('2026-01-01 00:00:00', '1', 'caps')")
    await migrate(db)
    await migrate(db)  # idempotent
    repo = HitRepo(db)
    await repo.add(user_id=2, user_name="b", channel_id=3, filter="words", detail="d", content="x",
                   actions="message supprimé", category="hate_fr", severity=3, term="x")
    rows = await repo.recent()
    assert rows[0]["category"] == "hate_fr" and rows[0]["severity"] == 3 and rows[1]["category"] == ""
    await db.close()


async def test_repo_summary_and_tops(core):
    repo = core.modules["automod"].repo
    await repo.add(user_id=1, user_name="a", channel_id=2, filter="words", detail="d", content="x",
                   actions="message supprimé, avertissement n° 3", category="insults_fr", severity=2, term="t")
    await repo.add(user_id=1, user_name="a", channel_id=2, filter="caps", detail="d", content="x",
                   actions="message supprimé")
    await repo.add(user_id=5, user_name="e", channel_id=2, filter="scam", detail="d", content="x",
                   actions="message supprimé, exclusion de 1 j", category="scam", severity=3, term="t")
    s = await repo.summary()
    assert s == {"hits": 3, "users": 2, "deleted": 3, "sanctions": 2}
    tops = await repo.top_users()
    assert tops[0]["user_id"] == "1" and tops[0]["n"] == 2 and tops[1]["max_sev"] == 3
    src = await repo.top_sources()
    assert {(r["filter"], r["category"]) for r in src} == {("words", "insults_fr"), ("caps", ""), ("scam", "scam")}
    assert len(await repo.recent(category="scam")) == 1 and len(await repo.recent(user="1")) == 2


# ==========================================================================================
# Module : application avec les dictionnaires
# ==========================================================================================
async def test_module_dictionary_hit_severity3_warn_and_timeout(core):
    mod = core.modules["automod"]
    await _enable(core, "automod", "moderation")
    member = fake_member()
    msg = fake_message("va te pendre", member=member)
    vs = await mod.handle_message(msg)
    assert [v.filter for v in vs] == ["words"]
    msg.delete.assert_awaited_once()
    member.timeout.assert_awaited_once()
    assert member.timeout.call_args.args[0].total_seconds() == 3600
    rows = await mod.repo.recent()
    assert rows[0]["category"] == "harassment" and rows[0]["severity"] == 3 and rows[0]["term"] == "va te pendre"
    infr = await core.modules["moderation"].repo.list(user=str(member.id))
    assert sorted(r["action"] for r in infr) == ["timeout", "warn"]


async def test_module_scam_timeout_one_day(core):
    mod = core.modules["automod"]
    await _enable(core, "automod")
    member = fake_member()
    await mod.handle_message(fake_message("claim : https://dlscord-gift.com/x", member=member))
    member.timeout.assert_awaited_once()
    assert member.timeout.call_args.args[0].total_seconds() == 86400


async def test_module_severity1_notifies_only(core):
    mod = core.modules["automod"]
    await _enable(core, "automod")
    member = fake_member()
    msg = fake_message("ta gueule", member=member)
    await mod.handle_message(msg)
    msg.delete.assert_awaited_once()
    args, _ = msg.channel.send.call_args
    assert "insultes" in args[0]
    member.timeout.assert_not_awaited()


async def test_module_gaming_message_untouched(core):
    mod = core.modules["automod"]
    await _enable(core, "automod")
    msg = fake_message("il m'a niqué ma ranked, on s'est fait défoncer")
    assert await mod.handle_message(msg) == []
    msg.delete.assert_not_awaited()


async def test_module_legacy_config_in_db(core):
    mod = core.modules["automod"]
    await _enable(core, "automod")
    await mod.set_config(copy.deepcopy(LEGACY))
    assert await mod.handle_message(fake_message("connard")) == []
    cfg = await mod.settings()
    assert cfg["filters"]["invites"]["enabled"] and not cfg["filters"]["scam"]["enabled"]


async def test_module_setup_migrates_and_precompiles(core):
    cols = {r["name"] for r in await core.db.fetchall("PRAGMA table_info(automod_hits)")}
    assert {"category", "severity", "term"} <= cols
    assert not hasattr(core.modules["automod"], "db")


def test_log_embed_colour_by_severity():
    msg = fake_message("x")
    grave = MODULE.log_embed(msg, [engine.Violation("words", "d", severity=3, category="hate_fr")], [])
    light = MODULE.log_embed(msg, [engine.Violation("words", "d", severity=1, category="insults_fr")], [])
    assert grave.color != light.color


# ==========================================================================================
# AutoMod natif de Discord (objets factices)
# ==========================================================================================
def test_native_keywords():
    kws = dico.native_keywords(STD["filters"]["words"], [])
    assert 100 < len(kws) <= 1000 and all(len(k) <= 60 for k in kws)
    assert "kys" in kws and "faggot*" in kws and "va te pendre" in kws
    assert "connard" not in kws  # gravité 2 : pas synchronisé
    assert not any("nitro" in k for k in kws)  # arnaques : gérées par le bot
    w = copy.deepcopy(STD["filters"]["words"])
    w["custom_words"] = [{"terme": "tryhard", "gravite": 1, "mode": "mot"},
                         {"terme": "nul", "gravite": 1, "mode": "sous-chaîne"}]
    w["whitelist"] = ["kys"]
    kws = dico.native_keywords(w, ["hate_en:faggot"])
    assert kws[:2] == ["tryhard", "*nul*"] and "kys" not in kws and "faggot*" not in kws
    assert dico.native_allow_list(w) == ["kys"]
    w["categories"] = {c: False for c in w["categories"]}
    w["custom_words"] = [{"terme": f"mot{i}", "gravite": 1, "mode": "mot"} for i in range(1200)]
    assert len(dico.native_keywords(w)) == 1000


class FakeRule:
    def __init__(self, id_, **kw):
        self.id = id_
        self.kw = kw
        self.edit = AsyncMock(return_value=None)
        self.delete = AsyncMock()


class FakeGuild:
    def __init__(self):
        self.id = GUILD
        self.rules: dict[int, FakeRule] = {}
        self.created: list[dict] = []
        self._next = 900

    async def create_automod_rule(self, **kw):
        self._next += 1
        self.created.append(kw)
        self.rules[self._next] = FakeRule(self._next, **kw)
        return self.rules[self._next]

    async def fetch_automod_rule(self, rule_id):
        if rule_id not in self.rules:
            raise discord.NotFound(MagicMock(status=404, reason="Not Found"), "inconnue")
        return self.rules[rule_id]


async def test_native_sync_create_update_delete(core):
    mod = core.modules["automod"]
    guild = FakeGuild()
    ok, msg = await mod.native_sync(guild)
    assert ok and "mots-clés" in msg
    (kw,) = guild.created
    assert kw["name"] == "DiscordiaBot – mots interdits" and kw["enabled"] is True
    assert kw["trigger"].type == discord.AutoModRuleTriggerType.keyword
    assert "kys" in kw["trigger"].keyword_filter and len(kw["trigger"].keyword_filter) <= 1000
    assert kw["actions"][0].type == discord.AutoModRuleActionType.block_message
    assert [o.id for o in kw["exempt_roles"]] == []
    native = (await mod.settings())["native"]
    assert native["keyword_rule_id"] == "901" and native["keyword_count"] > 0 and native["synced_at"]
    # Deuxième clic : mise à jour de la même règle, pas de doublon
    ok, _ = await mod.native_sync(guild)
    assert ok and len(guild.created) == 1
    guild.rules[901].edit.assert_awaited_once()
    # Règle mentions de masse optionnelle
    cfg = await mod.settings()
    cfg["native"].update(mention_enabled=True, mention_limit=7)
    await mod.set_config(cfg)
    ok, _ = await mod.native_sync(guild)
    assert ok and guild.created[-1]["trigger"].type == discord.AutoModRuleTriggerType.mention_spam
    assert guild.created[-1]["trigger"].mention_limit == 7
    mention_id = int((await mod.settings())["native"]["mention_rule_id"])
    # Désactiver / réactiver
    ok, msg = await mod.native_set_enabled(guild, False)
    assert ok and (await mod.settings())["native"]["enabled"] is False
    guild.rules[901].edit.assert_awaited_with(enabled=False, reason="Tableau de bord DiscordiaBot")
    # Mentions décochées : la règle est supprimée au prochain clic
    cfg = await mod.settings()
    cfg["native"]["mention_enabled"] = False
    await mod.set_config(cfg)
    await mod.native_sync(guild)
    guild.rules[mention_id].delete.assert_awaited_once()
    assert (await mod.settings())["native"]["mention_rule_id"] == ""
    # Suppression
    ok, _ = await mod.native_delete(guild)
    assert ok
    guild.rules[901].delete.assert_awaited_once()
    assert (await mod.settings())["native"]["keyword_rule_id"] == ""


async def test_native_sync_recreates_deleted_rule(core):
    mod = core.modules["automod"]
    await mod.update_config(native={**(await mod.settings())["native"], "keyword_rule_id": "123"})
    guild = FakeGuild()
    ok, _ = await mod.native_sync(guild)
    assert ok and len(guild.created) == 1


async def test_native_sync_errors(core):
    mod = core.modules["automod"]
    guild = FakeGuild()
    guild.create_automod_rule = AsyncMock(side_effect=discord.Forbidden(MagicMock(status=403), "non"))
    ok, msg = await mod.native_sync(guild)
    assert not ok and "Gérer le serveur" in msg
    assert (await mod.settings())["native"]["last_error"]
    cfg = await mod.settings()
    cfg["filters"]["words"]["categories"] = {c: False for c in cfg["filters"]["words"]["categories"]}
    await mod.set_config(cfg)
    ok, msg = await mod.native_sync(FakeGuild())
    assert not ok and "Aucun terme" in msg
    ok, msg = await mod.native_set_enabled(FakeGuild(), True)
    assert not ok and "synchronisez" in msg


# ==========================================================================================
# Web : onglets, préréglages, dictionnaires, mots, exemptions
# ==========================================================================================
def _cfg(c):
    return c.portal.call(c.core.modules["automod"].settings)


@pytest.mark.parametrize("names", [["automod"], ["automod", "moderation"]])
def test_web_tabs_render(client_factory, names):
    with client_factory(names) as c:
        r = c.get("/modules/automod")
        assert r.status_code == 200
        for tab in ("vue", "filtres", "mots", "testeur", "journal"):
            assert f'data-tab="{tab}"' in r.text and f'data-tab-panel="{tab}"' in r.text
        assert "Explorateur" in r.text and "c*****d" in r.text and 'data-clear="connard"' in r.text
        assert "Ajouter le préréglage gaming" in r.text and "medal.tv" in r.text
        assert "AutoMod natif de Discord" in r.text and "Bot hors ligne" in r.text
        assert "Préréglage « Standard » en place" in r.text
        assert "module Modération est inactif" in r.text  # Modération absente ou désactivée par défaut
        if "moderation" in names:
            c.post("/modules/moderation/toggle")
            assert "module Modération est inactif" not in c.get("/modules/automod").text
        assert "font-weight" not in r.text and "uppercase" not in r.text and "#" not in r.text.split("<style>")[1].split("</style>")[0]


def test_web_preset_preview_and_apply(client_factory):
    with client_factory(["automod"]) as c:
        r = c.get("/modules/automod?apercu=strict")
        assert "Aperçu du préréglage « Strict »" in r.text and "Appliquer le préréglage" in r.text
        assert 'data-default="vue"' in r.text and "Filtre « Liens »" in r.text
        r = c.post("/modules/automod/preset/strict")
        assert "Préréglage « Strict » appliqué" in r.text
        cfg = _cfg(c)
        assert cfg["preset"] == "strict" and cfg["filters"]["links"]["enabled"]
        r = c.post("/modules/automod/filters/caps", data={"enabled": "on", "percent": "90", "action_delete": "on"})
        assert "Personnalisé, à partir du préréglage « Strict »" in r.text
        assert "Préréglage inconnu" in c.post("/modules/automod/preset/nope").text


def test_web_save_dictionaries(client_factory):
    with client_factory(["automod"]) as c:
        all_keys = [e.key for cat in dico.load_categories().values() for e in cat.entries]
        on = [k for k in all_keys if k != "insults_fr:connard"]
        r = c.post("/modules/automod/dictionaries", data={
            "words_enabled": "on", "cat_insults_fr": "on", "cat_harassment": "on", "min_severity": "2",
            "detect_bypass": "on", "sev2_action_delete": "on", "sev2_action_timeout": "on", "sev2_timeout": "2h",
            "sev1_timeout": "", "sev3_timeout": "1d", "sev3_action_kick": "on", "entries_present": "1",
            "entry_on": on})
        assert "Dictionnaires enregistrés" in r.text
        cfg = _cfg(c)
        w = cfg["filters"]["words"]
        assert w["categories"]["insults_fr"] and w["categories"]["harassment"] and not w["categories"]["hate_fr"]
        assert w["min_severity"] == 2
        assert w["severity_actions"]["2"] == {"actions": ["delete", "timeout"], "timeout_duration": "2h"}
        assert w["severity_actions"]["1"] == {"actions": [], "timeout_duration": "10m"}
        assert cfg["disabled_entries"] == ["insults_fr:connard"]
        r = c.post("/modules/automod/test", data={"content": "connard ! connasse"})
        assert "connasse" in r.text and "Forme reconnue" in r.text
        r = c.post("/modules/automod/dictionaries", data={"sev1_action_timeout": "on", "sev1_timeout": "bof"})
        assert "Gravité 1" in r.text and "Durée invalide" in r.text


def test_web_filters_form(client_factory):
    with client_factory(["automod"]) as c:
        r = c.post("/modules/automod/filters", data={
            "links__present": "1", "links__enabled": "on", "links__action_delete": "on",
            "links__allowed_domains": ["https://www.YouTube.com/", "medal.tv", "pas un domaine", "medal.tv"],
            "scam__present": "1", "scam__enabled": "on", "scam__phrases": "on", "scam__action_delete": "on",
            "scam__action_kick": "on", "scam__timeout_duration": "1d", "notify_template": "{user} : {rule}"})
        assert "Filtres enregistrés" in r.text
        cfg = _cfg(c)
        assert cfg["filters"]["links"]["allowed_domains"] == ["youtube.com", "medal.tv"]
        assert cfg["filters"]["scam"]["actions"] == ["delete", "kick"] and cfg["filters"]["scam"]["domains"] is False
        assert cfg["notify_template"] == "{user} : {rule}"
        assert cfg["filters"]["caps"]["enabled"]  # non présent dans le formulaire : inchangé
        r = c.post("/modules/automod/filters", data={"caps__present": "1", "caps__action_timeout": "on",
                                                     "caps__timeout_duration": "jamais"})
        assert "Majuscules" in r.text and "Durée invalide" in r.text
        c.post("/modules/automod/domains/gaming")
        assert "twitch.tv" in _cfg(c)["filters"]["links"]["allowed_domains"]


def test_web_custom_words_and_whitelist(client_factory):
    with client_factory(["automod"]) as c:
        r = c.post("/modules/automod/words", data={
            "custom_word": ["tryhard|1|mot", "noob|3|préfixe", "bad|9|bizarre", "tryhard|2|mot"],
            "bulk_words": "kikoo\nrageux;3\n*nul*\n\n", "bulk_severity": "1",
            "whitelist": ["con", "Con", "analyse*"]})
        assert "Mots personnalisés enregistrés (6 mots, 2 autorisés)" in r.text and "Import : 3 lignes traitées" in r.text
        w = _cfg(c)["filters"]["words"]
        assert w["custom_words"] == [
            {"terme": "tryhard", "gravite": 1, "mode": "mot"}, {"terme": "noob", "gravite": 3, "mode": "préfixe"},
            {"terme": "bad", "gravite": 3, "mode": "mot"}, {"terme": "kikoo", "gravite": 1, "mode": "mot"},
            {"terme": "rageux", "gravite": 3, "mode": "mot"}, {"terme": "nul", "gravite": 1, "mode": "sous-chaîne"}]
        assert w["whitelist"] == ["con", "analyse*"]
        r = c.get("/modules/automod")
        assert "tryhard|1|mot" in r.text and 'value="analyse*"' in r.text
        r = c.post("/modules/automod/test", data={"content": "gros noobs"})
        assert "Mots personnalisés" in r.text and "noobs" in r.text


def test_web_exemptions(client_factory):
    with client_factory(["automod"]) as c:
        r = c.get("/modules/automod")
        assert "Exempter le salon" not in r.text  # déjà exempté par défaut (nouvelle installation)
        r = c.post("/modules/automod/exemptions", data={
            "exempt_roles": ["11", "<@&12>"], "exempt_channels": "13", "links__present": "1",
            "links__exempt_channels": [], "caps__present": "1", "caps__exempt_roles": "14"})
        assert "Exemptions enregistrées" in r.text
        cfg = _cfg(c)
        assert cfg["exempt_roles"] == ["11", "12"] and cfg["exempt_channels"] == ["13"]
        assert cfg["exempt_manage_messages"] is False
        assert cfg["filters"]["caps"]["exempt_roles"] == ["14"] and cfg["filters"]["links"]["exempt_channels"] == []
        r = c.post("/modules/automod/exempt-clips", data={"channel_id": "999"})
        assert "exempté" in r.text
        assert _cfg(c)["filters"]["links"]["exempt_channels"] == ["999"]


def test_web_native_requires_bot(client_factory):
    with client_factory(["automod"]) as c:
        r = c.post("/modules/automod/native/sync", data={"mention_enabled": "on", "mention_limit": "99"})
        assert "Le bot est hors ligne" in r.text
        native = _cfg(c)["native"]
        assert native["mention_enabled"] is True and native["mention_limit"] == 50
        assert "Action inconnue" in c.post("/modules/automod/native/nope").text
        assert "hors ligne" in c.post("/modules/automod/native/delete").text


def test_web_tester_shows_dictionary_details(client_factory):
    with client_factory(["automod", "moderation"]) as c:
        r = c.post("/modules/automod/test", data={"content": "t'es un c0nn4rd, free nitro https://dlscord-gift.com"})
        assert 'data-default="testeur"' in r.text
        for txt in ("Insultes &amp; grossièretés · FR", "connard", "Forme reconnue", "Gravité 2",
                    "Arnaques &amp; hameçonnage", "dlscord-gift.com", "Exclusion 1d", "Avertissement"):
            assert txt in r.text, txt


def test_web_anciennes_adresses(client_factory):
    """Les anciens onglets (#dictionnaires, #exemptions) restent des blocs, sans identifiant en double."""
    with client_factory(["automod"]) as c:
        html = c.get("/modules/automod").text
        assert re.findall(r'data-tab="(\w+)"', html) == ["vue", "filtres", "mots", "testeur", "journal"]
        parts = re.split(r'<div data-tab-panel="(\w+)"[^>]*>', html)
        panels = dict(zip(parts[1::2], parts[2::2]))
        for old, tab in {"dictionnaires": "mots", "gravite": "mots", "explorateur": "mots", "natif": "mots",
                         "exemptions": "filtres", "f-links": "filtres", "reglages-caps": "filtres"}.items():
            assert f'id="{old}"' in panels[tab], old
        ids = re.findall(r'\sid="([^"]+)"', html)
        assert len(ids) == len(set(ids))
        assert panels["filtres"].count('class="btn primary"') == 1


def test_web_formulaires_complets_sans_perte(client_factory):
    """Enregistrer un onglet tel qu'il est affiché ne change aucun réglage, et chaque onglet garde les siens."""
    with client_factory(["automod"]) as c:
        mod = c.core.modules["automod"]
        cfg = _cfg(c)
        cfg.update(exempt_roles=["11"], exempt_channels=["12"], notify_template="{user} non")
        cfg["filters"]["caps"].update(exempt_roles=["13"])
        cfg["filters"]["words"].update(exempt_channels=["14"], whitelist=["con"],
                                       custom_words=[{"terme": "tryhard", "gravite": 1, "mode": "mot"}])
        cfg["disabled_entries"] = ["insults_fr:connard"]
        c.portal.call(mod.set_config, cfg)
        before = _cfg(c)
        for action, done in (("filters", "Filtres enregistrés"), ("words", "Filtre des mots enregistré (1 mot, 1 autorisé)")):
            data = form_data(c.get("/modules/automod").text, f"/modules/automod/{action}")
            assert done in c.post(f"/modules/automod/{action}", data=data).text
            assert _cfg(c) == before, action
        data = form_data(c.get("/modules/automod").text, "/modules/automod/words")
        data["words__exempt_channels"] = ["15"]
        data["sev2_action_timeout"], data["sev2_timeout"] = ["on"], ["bof"]
        assert "Durée invalide" in c.post("/modules/automod/words", data=data).text and _cfg(c) == before
        data["sev2_timeout"] = ["2h"]
        c.post("/modules/automod/words", data=data)
        after = _cfg(c)
        assert after["filters"]["words"]["exempt_channels"] == ["15"]
        assert after["filters"]["words"]["severity_actions"]["2"]["timeout_duration"] == "2h"
        assert after["exempt_roles"] == ["11"] and after["filters"]["caps"] == before["filters"]["caps"]
