"""Politique SSRF (docs/ssrf.md) : garde-fou des liens saisis par les membres."""
import pytest

from discordiabot.modules.music import netguard


async def _resolver_prive(host, port):
    return ["10.0.0.5"]


async def _resolver_public(host, port):
    return ["93.184.216.34"]


@pytest.mark.asyncio
@pytest.mark.parametrize("url", [
    "http://127.0.0.1/stream", "http://[::1]/x", "http://[::ffff:127.0.0.1]/x", "http://169.254.169.254/latest/meta-data",
    "http://localhost/x", "http://nas.lan/x", "http://user:pw@example.org/x", "file:///etc/passwd", "ftp://example.org/x",
    "http://0.0.0.0/x", "http://192.168.1.10:8000/x",
])
async def test_liens_dangereux_refuses(url):
    with pytest.raises(netguard.UnsafeUrl):
        await netguard.check_url(url, _resolver_public)


@pytest.mark.asyncio
async def test_nom_qui_resout_vers_une_adresse_privee_refuse():
    with pytest.raises(netguard.UnsafeUrl):
        await netguard.check_url("https://exemple.test/stream", _resolver_prive)


@pytest.mark.asyncio
async def test_lien_public_accepte():
    assert await netguard.check_url("https://radio.example.org/live", _resolver_public) == "https://radio.example.org/live"
