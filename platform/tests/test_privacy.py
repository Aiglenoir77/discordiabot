"""Droits RGPD : export et effacement des données d'un membre dans tous les modules."""
import json

import pytest

UID, OTHER = 424242, 515151


async def _seed(db):
    for uid in (UID, OTHER):
        await db.execute("INSERT INTO levels_members(user_id, username, xp) VALUES (?, 'n', 10)", (str(uid),))
        await db.execute("INSERT INTO moderation_infractions(ts, guild_id, user_id, action) VALUES ('2026-01-01', '1', ?, 'warn')",
                         (str(uid),))
        await db.execute("INSERT INTO lol_accounts(puuid, user_id, linked_at) VALUES (?, ?, 1)", (f"puuid-{uid}", str(uid)))
        await db.execute("INSERT INTO lol_rank_cache(puuid, queue, fetched_at) VALUES (?, 'solo', 1)", (f"puuid-{uid}",))


async def _count(db, sql, *p):
    return (await db.fetchone(sql, p))["n"]


@pytest.mark.asyncio
async def test_export_sans_puuid_et_sans_donnees_des_autres(core):
    await _seed(core.db)
    data = await core.export_member(UID)
    assert data["levels"]["levels_members"][0]["user_id"] == str(UID)
    assert len(data["levels"]["levels_members"]) == 1
    assert data["moderation"]["moderation_infractions"][0]["action"] == "warn"
    raw = json.dumps(data)
    assert "puuid" not in raw and str(OTHER) not in raw
    assert data["lol"]["lol_accounts"]


@pytest.mark.asyncio
async def test_effacement_conserve_la_moderation_et_les_autres_membres(core):
    await _seed(core.db)
    report = await core.erase_member(UID)
    assert report["levels"] == {"levels_members": 1}
    assert report["lol"]["lol_accounts"] == 1 and report["lol"]["lol_rank_cache"] == 1
    assert "moderation" not in report
    db = core.db
    assert await _count(db, "SELECT COUNT(*) n FROM levels_members WHERE user_id = ?", str(UID)) == 0
    assert await _count(db, "SELECT COUNT(*) n FROM lol_rank_cache WHERE puuid = ?", f"puuid-{UID}") == 0
    assert await _count(db, "SELECT COUNT(*) n FROM moderation_infractions WHERE user_id = ?", str(UID)) == 1
    # l'autre membre n'est pas touché
    assert await _count(db, "SELECT COUNT(*) n FROM levels_members WHERE user_id = ?", str(OTHER)) == 1
    assert await _count(db, "SELECT COUNT(*) n FROM lol_rank_cache WHERE puuid = ?", f"puuid-{OTHER}") == 1
    assert await _count(db, "SELECT COUNT(*) n FROM dashboard_audit WHERE action = 'rgpd.effacement'") == 1
    assert list(await core.export_member(UID)) == ["moderation"]


@pytest.mark.asyncio
async def test_member_data_declarations_valides(core):
    """Chaque table déclarée existe et possède ses colonnes d'identifiant."""
    for module in core.modules.values():
        for table, columns in module.member_data.items():
            cols = {r["name"] for r in await core.db.fetchall(f"PRAGMA table_info({table})")}
            assert cols, (module.name, table)
            assert set(columns) <= cols, (module.name, table, columns)
        assert set(module.member_keep) <= set(module.member_data), module.name


def test_commande_donnees_en_deux_langues():
    from discordiabot import i18n
    from discordiabot.privacy import PrivacyCog
    from discordiabot.profile_cog import ProfileCog
    assert PrivacyCog.__dict__.get("group") is None
    assert [c.name for c in ProfileCog(None).get_app_commands()] == ["profil"]
    with i18n.using("en"):
        assert "Effacer" not in i18n.gettext("Effacer définitivement")


class _Guild:
    def __init__(self, id):
        self.id = id


class _Member:
    def __init__(self, id, guild_id):
        self.id, self.guild = id, _Guild(guild_id)


@pytest.mark.asyncio
async def test_purge_au_depart_desactivee_par_defaut_puis_activee(core):
    from dataclasses import replace

    from discordiabot.privacy import PrivacyCog
    await _seed(core.db)
    cog = PrivacyCog(core)
    assert core.settings.purge_on_leave is False
    await cog.on_member_remove(_Member(UID, core.settings.guild_id))
    assert await _count(core.db, "SELECT COUNT(*) n FROM levels_members WHERE user_id = ?", str(UID)) == 1
    core.settings = replace(core.settings, purge_on_leave=True)
    await cog.on_member_remove(_Member(UID, core.settings.guild_id + 1))  # autre serveur : ignoré
    assert await _count(core.db, "SELECT COUNT(*) n FROM levels_members WHERE user_id = ?", str(UID)) == 1
    await cog.on_member_remove(_Member(UID, core.settings.guild_id))
    assert await _count(core.db, "SELECT COUNT(*) n FROM levels_members WHERE user_id = ?", str(UID)) == 0
    assert await _count(core.db, "SELECT COUNT(*) n FROM levels_members WHERE user_id = ?", str(OTHER)) == 1
