"""Durées de conservation : journal d'audit (cœur) et historique des transactions (économie)."""
import pytest


@pytest.mark.asyncio
async def test_purge_audit(core):
    db = core.db
    await db.execute("INSERT INTO dashboard_audit(ts, action) VALUES (datetime('now', '-400 days'), 'vieux')")
    await db.execute("INSERT INTO dashboard_audit(ts, action) VALUES (datetime('now', '-10 days'), 'recent')")
    assert await db.purge_audit(0) == 0  # 0 = illimité
    assert await db.purge_audit(365) == 1
    left = [r["action"] for r in await db.fetchall("SELECT action FROM dashboard_audit WHERE action IN ('vieux', 'recent')")]
    assert left == ["recent"]


@pytest.mark.asyncio
async def test_purge_transactions_garde_les_soldes(core):
    eco = core.modules["economy"]
    await eco.repo.credit("5", 100, "test", now=1000.0)
    await core.db.execute("INSERT INTO economy_transactions(ts, user_id, delta, reason) VALUES (?, '5', 10, 'old')", (1000.0,))
    await core.db.execute("INSERT INTO economy_transactions(ts, user_id, delta, reason) VALUES (?, '5', 10, 'new')", (990000.0,))
    assert await eco.repo.purge_transactions(0, now=1_000_000.0) == 0
    n = await eco.repo.purge_transactions(2, now=1_000_000.0)
    assert n >= 1
    reasons = {r["reason"] for r in await core.db.fetchall("SELECT reason FROM economy_transactions")}
    assert "new" in reasons and "old" not in reasons
    assert await eco.repo.balance(5) == 100  # le solde ne dépend pas de l'historique
