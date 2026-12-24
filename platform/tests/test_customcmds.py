"""Tests du module Commandes personnalisées (sans connexion Discord)."""
from __future__ import annotations

import random
from types import SimpleNamespace

import discord
import pytest
from discord import app_commands

from tests._forms import form_data
from discordiabot.modules.customcmds import logic, runner
from discordiabot.modules.customcmds.repo import CommandRepo
from discordiabot.modules.customcmds.slash import build_slash_command

GUILD_ID = 800000000000002000


def cmd_data(**kw):
    base = {
        "name": "regles", "description": "", "trigger_type": "prefix", "aliases": [], "response_type": "text",
        "content": "Lis le règlement, {user} !", "embed_title": "", "embed_description": "",
        "embed_color": "#5865F2", "embed_image_url": "", "embed_footer": "", "reply": False,
        "delete_trigger": False, "ephemeral": False, "dm": False, "add_role_ids": [], "remove_role_ids": [],
        "toggle_role_ids": [], "allowed_role_ids": [], "allowed_channel_ids": [], "cooldown_seconds": 0,
        "enabled": True,
    }
    base.update(kw)
    return base


# --- parsing ---------------------------------------------------------------------------
def test_parse_invocation_basic_and_case():
    assert logic.parse_invocation("!Regles", "!") == ("regles", "")
    assert logic.parse_invocation("!dis  bonjour   à tous ", "!") == ("dis", "bonjour   à tous")
    assert logic.parse_invocation("?x a", "?") == ("x", "a")
    assert logic.parse_invocation("RB!info", "rb!") == ("info", "")


def test_parse_invocation_rejects():
    assert logic.parse_invocation("bonjour", "!") is None
    assert logic.parse_invocation("!", "!") is None
    assert logic.parse_invocation("! regles", "!") is None
    assert logic.parse_invocation("", "!") is None


def test_split_args_and_aliases():
    assert logic.split_args(" a  b c ") == ["a", "b", "c"]
    assert logic.parse_aliases("Rules, reglement  rules;x") == ["rules", "reglement", "x"]


# --- variables -------------------------------------------------------------------------
def test_render_known_unknown_args():
    values = {"user": "<@1>", "server": "Exampleplayer", "args": "un deux trois", "uses": "5"}
    out = logic.render("{user} sur {server} : {args} / {arg2} / {arg9} / {inconnu} / {uses} / {}", values)
    assert out == "<@1> sur Exampleplayer : un deux trois / deux /  / {inconnu} / 5 / {}"


def test_render_is_safe():
    # Pas de str.format : attributs et index ne sont pas évalués, valeurs non réinterprétées.
    values = {"user": "{server}", "server": "S", "args": "{user}"}
    assert logic.render("{user.__class__} {user[0]} {0}", values) == "{user.__class__} {user[0]} {0}"
    assert logic.render("{user} {args}", values) == "{server} {user}"


def test_render_random():
    rng = random.Random(1)
    seen = {logic.render("{random:pile|face}", {}, rng=rng.choice) for _ in range(50)}
    assert seen == {"pile", "face"}
    assert logic.render("{random:seul}", {}) == "seul"
    assert logic.render("{autre:a|b}", {}) == "{autre:a|b}"


def test_context_values():
    user = SimpleNamespace(mention="<@7>", display_name="Ray", id=7)
    guild = SimpleNamespace(name="Exampleplayer", member_count=17)
    channel = SimpleNamespace(mention="<#9>")
    v = logic.context_values(user=user, guild=guild, channel=channel, args="a b", uses=3)
    assert v == {"user": "<@7>", "username": "Ray", "user_id": "7", "server": "Exampleplayer", "channel": "<#9>",
                 "count": "17", "args": "a b", "uses": "3"}


def test_build_message_text_and_embed():
    values = {"user": "<@1>", "args": "x"}
    content, embed = runner.build_message(cmd_data(content="Salut {user} {arg1}"), values)
    assert content == "Salut <@1> x" and embed is None
    content, embed = runner.build_message(cmd_data(
        response_type="embed", content="", embed_title="T {arg1}", embed_description="D",
        embed_color="#FF0000", embed_image_url="https://ex.com/a.png", embed_footer="F"), values)
    assert content is None
    assert embed.title == "T x" and embed.description == "D" and embed.colour.value == 0xFF0000
    assert embed.image.url == "https://ex.com/a.png" and embed.footer.text == "F"
    assert runner.ALLOWED_MENTIONS.everyone is False and runner.ALLOWED_MENTIONS.roles is False


# --- validation ------------------------------------------------------------------------
@pytest.mark.parametrize("name,ok", [
    ("regles", True), ("règles", True), ("cmd-2_x", True), ("a" * 32, True),
    ("", False), ("a" * 33, False), ("Regles", False), ("avec espace", False), ("emoji✨", False), ("a.b", False),
])
def test_is_valid_name(name, ok):
    assert logic.is_valid_name(name) is ok


def test_validate_conflicts():
    assert logic.validate_command(cmd_data()) == []
    errs = logic.validate_command(cmd_data(name="warn"))
    assert errs and "commande du bot" in errs[0]
    errs = logic.validate_command(cmd_data(name="ping"), bot_commands={"ping"})
    assert errs and "commande du bot" in errs[0]
    errs = logic.validate_command(cmd_data(name="info"), taken_names={"info"})
    assert errs and "autre commande" in errs[0]
    errs = logic.validate_command(cmd_data(aliases=["rank", "regles", "ok", "Pas bon"]), taken_names={"ok"})
    assert len(errs) == 4


def test_validate_limits_and_content():
    assert logic.validate_command(cmd_data(trigger_type="slash"), slash_count_other=99) == []
    errs = logic.validate_command(cmd_data(trigger_type="slash"), slash_count_other=100)
    assert any("Limite Discord" in e for e in errs)
    # désactivée : ne compte pas dans la limite
    assert logic.validate_command(cmd_data(trigger_type="slash", enabled=False), slash_count_other=100) == []
    assert logic.validate_command(cmd_data(content=""))  # réponse vide
    assert logic.validate_command(cmd_data(content="", add_role_ids=["1"])) == []  # rôle seul : ok
    assert logic.validate_command(cmd_data(response_type="embed", content=""))  # embed vide
    assert logic.validate_command(cmd_data(embed_image_url="javascript:alert(1)"))
    assert logic.validate_command(cmd_data(trigger_type="autre"))


# --- cooldown / permissions / rôles -------------------------------------------------------
def test_cooldown():
    now = [100.0]
    cd = logic.Cooldowns(clock=lambda: now[0])
    assert cd.hit(1, 10, 30) == 0
    assert cd.hit(1, 10, 30) == pytest.approx(30)
    assert cd.hit(1, 11, 30) == 0  # autre membre
    assert cd.hit(2, 10, 30) == 0  # autre commande
    now[0] += 20
    assert cd.hit(1, 10, 30) == pytest.approx(10)
    now[0] += 10
    assert cd.hit(1, 10, 30) == 0
    assert cd.hit(3, 10, 0) == 0 and cd.hit(3, 10, 0) == 0  # sans délai
    cd.reset(1)
    assert cd.remaining(1, 10, 30) == 0
    assert logic.format_seconds(5.2) == "6 s" and logic.format_seconds(90) == "1 min 30 s"


def test_check_access():
    assert logic.check_access(cmd_data(), [], 5) == "ok"
    cmd = cmd_data(allowed_channel_ids=["5"], allowed_role_ids=["100", "200"])
    assert logic.check_access(cmd, [200], 5) == "ok"
    assert logic.check_access(cmd, [200], 6) == "channel"
    assert logic.check_access(cmd, [300], 5) == "role"


def test_role_changes():
    cmd = cmd_data(add_role_ids=["1", "2"], remove_role_ids=["3", "4"], toggle_role_ids=["5", "6"])
    add, remove = logic.role_changes([2, 3, 6], cmd)
    assert add == ["1", "5"] and remove == ["3", "6"]
    assert logic.has_role_actions(cmd) and not logic.has_role_actions(cmd_data())


# --- dépôt -----------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_repo_crud(core):
    repo = CommandRepo(core.db)
    cid = await repo.create(cmd_data(aliases=["rules"], allowed_role_ids=["1"], reply=True))
    row = await repo.get(cid)
    assert row["name"] == "regles" and row["aliases"] == ["rules"] and row["reply"] is True and row["uses"] == 0
    assert (await repo.find_prefix("RULES"))["id"] == cid
    assert (await repo.find_prefix("regles"))["id"] == cid
    assert await repo.find_prefix("autre") is None
    assert await repo.increment_uses(cid) == 1 and await repo.increment_uses(cid) == 2
    await repo.update(cid, {"content": "nouveau", "trigger_type": "both"})
    assert (await repo.get(cid))["content"] == "nouveau"
    assert [r["id"] for r in await repo.slash_commands()] == [cid]
    assert await repo.taken_names() == {"regles", "rules"}
    assert await repo.taken_names(exclude_id=cid) == set()
    dup = await repo.duplicate(cid)
    copy = await repo.get(dup)
    assert copy["name"] == "regles-copie" and copy["enabled"] is False and copy["aliases"] == [] and copy["uses"] == 0
    assert (await repo.get(await repo.duplicate(cid)))["name"] == "regles-copie2"
    await repo.set_enabled(cid, False)
    assert await repo.find_prefix("regles") is None and await repo.slash_commands() == []
    await repo.delete(cid)
    assert await repo.get(cid) is None
    assert await repo.get_by_name("REGLES-COPIE") is not None


# --- commandes slash dynamiques ------------------------------------------------------------
def test_build_slash_command_introspection():
    calls = []

    async def handler(interaction, name, texte):
        calls.append((name, texte))

    cmd = build_slash_command("regles", "", handler)
    assert isinstance(cmd, app_commands.Command)
    assert cmd.name == "regles" and cmd.description == logic.DEFAULT_DESCRIPTION
    (param,) = cmd.parameters
    assert param.name == "texte" and param.required is False and param.type == discord.AppCommandOptionType.string
    assert "{args}" in param.description
    assert cmd.extras["customcmds"] is True
    assert build_slash_command("x", "d" * 150, handler).description == "d" * 100


class FakeTree:
    def __init__(self, global_names=(), guild_names=()):
        self.globals = {n: SimpleNamespace(name=n) for n in global_names}
        self.guild = {n: SimpleNamespace(name=n) for n in guild_names}

    def get_commands(self, guild=None):
        return list((self.guild if guild else self.globals).values())

    def add_command(self, cmd, guild=None, override=False):
        assert guild is not None and guild.id == GUILD_ID and override
        self.guild[cmd.name] = cmd

    def remove_command(self, name, guild=None):
        return self.guild.pop(name, None)


@pytest.mark.asyncio
async def test_registry_reconcile(core):
    module = core.modules["customcmds"]
    repo = module.repo
    a = await repo.create(cmd_data(name="aide", trigger_type="slash"))
    await repo.create(cmd_data(name="pref", trigger_type="prefix"))
    await repo.create(cmd_data(name="ping", trigger_type="both"))  # conflit avec une commande du bot
    tree = FakeTree(global_names=["warn", "ping"])
    core.bot = SimpleNamespace(tree=tree, is_ready=lambda: False)
    try:
        assert await module.slash.reconcile() is True
        assert set(tree.guild) == {"aide"} and module.slash.skipped == ["ping"]
        assert isinstance(tree.guild["aide"], app_commands.Command)
        assert module.slash.bot_command_names() == {"warn", "ping"}
        assert await module.slash.reconcile() is False  # rien n'a changé
        await repo.update(a, {"description": "Nouvelle"})
        assert await module.slash.reconcile() is True
        assert tree.guild["aide"].description == "Nouvelle"
        # bot pas connecté : appliqué au prochain démarrage
        kind, msg = await module.slash.apply()
        assert kind == "info" and "prochain démarrage" in msg
        await repo.set_enabled(a, False)
        await module.slash.reconcile()
        assert tree.guild == {}
    finally:
        core.bot = None


@pytest.mark.asyncio
async def test_registry_sync_when_connected(core):
    module = core.modules["customcmds"]
    await module.repo.create(cmd_data(name="aide", trigger_type="slash"))
    tree = FakeTree()
    core.bot = SimpleNamespace(tree=tree, is_ready=lambda: True)
    synced = []

    async def fake_sync():
        synced.append(1)
        return 7

    core.sync_commands = fake_sync
    try:
        kind, msg = await module.slash.apply()
        assert kind == "ok" and "7" in msg and synced == [1]
        assert await module.slash.apply() is None  # pas de changement → pas de resynchronisation
        assert synced == [1]
    finally:
        core.bot = None


# --- exécution (objets factices) ------------------------------------------------------------
class FakeResponder(runner.Responder):
    def __init__(self, kind="prefix"):
        self.kind = kind
        self.sent, self.notices, self.finished = [], [], None

    async def send(self, cmd, content, embed):
        self.sent.append((content, embed))

    async def notice(self, text):
        self.notices.append(text)

    async def prepare(self, cmd):
        pass

    async def finish(self, cmd, sent, summary):
        self.finished = (sent, summary)


@pytest.mark.asyncio
async def test_execute_flow(core):
    module = core.modules["customcmds"]
    cid = await module.repo.create(cmd_data(content="{user} #{uses} {arg1}", cooldown_seconds=60,
                                            allowed_role_ids=["50"], allowed_channel_ids=["9"]))
    cmd = await module.repo.get(cid)
    guild = SimpleNamespace(name="G", member_count=3)
    member = SimpleNamespace(mention="<@1>", display_name="A", id=1, roles=[SimpleNamespace(id=50)])
    outsider = SimpleNamespace(mention="<@2>", display_name="B", id=2, roles=[])
    chan = SimpleNamespace(id=9, mention="<#9>")

    async def run(user, channel=chan, kind="prefix"):
        r = FakeResponder(kind)
        await runner.execute(module, cmd, user=user, guild=guild, channel=channel, args="salut x",
                             responder=r, label="!regles")
        return r

    r = await run(member)
    assert r.sent == [("<@1> #1 salut", None)] and r.notices == []
    r = await run(member)  # délai de réutilisation
    assert r.sent == [] and "Patiente" in r.notices[0]
    await module.update_config(silent_cooldown=True)
    r = await run(member)
    assert r.notices == []
    r = await run(member, kind="slash")  # en slash il faut toujours répondre
    assert len(r.notices) == 1
    r = await run(outsider)  # rôle manquant → message configuré
    assert r.sent == [] and "<@2>" in r.notices[0]
    r = await run(member, channel=SimpleNamespace(id=10, mention="<#10>"))  # salon interdit, préfixe : silence
    assert r.sent == [] and r.notices == []
    assert (await module.repo.get(cid))["uses"] == 1


# --- web -------------------------------------------------------------------------------
FORM = {
    "name": "regles", "trigger_type": "both", "response_type": "text", "content": "Bonjour {user}",
    "aliases": "rules, reglement", "enabled": "on", "cooldown_seconds": "5", "description": "Le règlement",
    "embed_color": "#123456", "add_role_ids": "111, 222",
}


def test_web_pages_and_crud(client_factory):
    with client_factory(["customcmds"]) as c:
        r = c.get("/modules/customcmds")
        assert r.status_code == 200 and "Commandes personnalisées" in r.text and "Aucune commande" in r.text
        r = c.get("/modules/customcmds/new")
        assert r.status_code == 200 and "Nouvelle commande" in r.text and "cc-preview" in r.text

        r = c.post("/modules/customcmds/save", data=FORM, follow_redirects=False)
        assert r.status_code == 303
        page = c.get("/modules/customcmds").text
        assert "regles" in page and "créée" in page and "prochain démarrage" in page

        r = c.post("/modules/customcmds/save", data={**FORM, "name": "Autre", "aliases": "rules"})
        assert r.status_code == 400 and "déjà utilisé" in r.text
        r = c.post("/modules/customcmds/save", data={**FORM, "name": "kick", "aliases": ""})
        assert r.status_code == 400 and "commande du bot" in r.text
        r = c.post("/modules/customcmds/save", data={**FORM, "name": "mauvais nom", "aliases": ""})
        assert r.status_code == 400 and "Nom invalide" in r.text

        r = c.get("/modules/customcmds/1")
        assert r.status_code == 200 and "Bonjour {user}" in r.text
        assert "/modules/customcmds/1/duplicate" in r.text and "/modules/customcmds/1/delete" in r.text
        saved = form_data(r.text, "/modules/customcmds/save")
        assert ["111", "222"] in saved.values()   # rôles gardés, un par puce
        r = c.post("/modules/customcmds/save", data={**FORM, "id": "1", "content": "Modifié"}, follow_redirects=False)
        assert r.status_code == 303
        assert "Modifié" in c.get("/modules/customcmds/1").text

        r = c.post("/modules/customcmds/1/duplicate", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/modules/customcmds/2"
        assert "regles-copie" in c.get("/modules/customcmds").text

        r = c.post("/modules/customcmds/1/toggle", follow_redirects=False)
        assert r.status_code == 303
        assert "désactivée" in c.get("/modules/customcmds").text
        r = c.post("/modules/customcmds/1/delete", follow_redirects=False)
        assert r.status_code == 303
        page = c.get("/modules/customcmds").text
        assert "supprimée" in page and "/modules/customcmds/1\"" not in page
        assert c.get("/modules/customcmds/1", follow_redirects=False).status_code == 303


def test_web_settings(client_factory):
    with client_factory(["customcmds"]) as c:
        r = c.post("/modules/customcmds/settings",
                   data={"prefix": "?", "permission_message": "Non.", "silent_cooldown": "on"},
                   follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].endswith("#reglages")
        page = c.get("/modules/customcmds").text
        assert 'value="?"' in page and "Non." in page
        r = c.post("/modules/customcmds/settings", data={"prefix": ""}, follow_redirects=True)
        assert "Préfixe invalide" in r.text
