import pytest


@pytest.mark.asyncio
async def test_core_starts_and_registers_modules(core):
    for name, module in core.modules.items():
        row = await core.db.get_module_row(name)
        assert row is not None
        cfg = await module.get_config()
        assert set(module.default_config) <= set(cfg)


def test_login_required(client):
    client.post("/logout")
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_home_and_module_pages(client):
    assert client.get("/").status_code == 200
    for name in client.core.modules:
        r = client.get(f"/modules/{name}")
        assert r.status_code == 200, name
        r = client.post(f"/modules/{name}/toggle", follow_redirects=False)
        assert r.status_code == 303


def test_bad_password(client):
    client.post("/logout")
    r = client.post("/login", data={"password": "nope"}, follow_redirects=False)
    assert r.headers["location"] == "/login"
