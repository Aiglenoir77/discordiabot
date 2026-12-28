"""Durcissement : PUBLIC_ONLY, limiteur, blocage de connexion, en-têtes, CSRF."""
from __future__ import annotations

import asyncio
import dataclasses
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from discordiabot.core import Core, discover_modules
from discordiabot.db import Database
from discordiabot.web import security
from tests.conftest import make_settings


@contextmanager
def make_client(tmp_path, login=True, peer="testclient", **overrides):
    classes = [c for c in discover_modules() if c.name in ("levels", "economy", "lol")]
    c = Core(dataclasses.replace(make_settings(tmp_path), **overrides), Database(tmp_path / "s.db"))
    asyncio.run(c.start(classes, with_bot=False))
    asyncio.run(c.db.close())
    c.db = Database(tmp_path / "s.db")
    from discordiabot.web.app import create_app
    app = create_app(c)

    @app.on_event("startup")
    async def _up():
        await c.db.connect()

    @app.on_event("shutdown")
    async def _down():
        await c.db.close()

    with TestClient(app, client=(peer, 50000)) as tc:
        if login:
            assert tc.post("/login", data={"password": "test"}, follow_redirects=False).status_code == 303
        yield tc


def test_public_only_masque_le_tableau_de_bord(tmp_path):
    with make_client(tmp_path, login=False, public_only=True) as c:
        for path in ("/login", "/auth/discord", "/access", "/modules/levels/", "/modules/economy"):
            assert c.get(path, follow_redirects=False).status_code == 404, path
        assert c.post("/login", data={"password": "test"}).status_code in (404, 405)
        assert c.get("/public/levels").status_code == 200
        r = c.get("/", follow_redirects=False)
        assert r.status_code == 302 and r.headers["location"].startswith("/public/")
        assert c.get("/static/style.css").status_code == 200
        assert c.get("/health").json() == {"ok": True}


def test_mode_normal_garde_tout(tmp_path):
    with make_client(tmp_path) as c:
        assert c.get("/", follow_redirects=False).status_code == 200
        assert c.get("/public/levels").status_code == 200


def test_limiteur_429_et_fenetre(tmp_path, monkeypatch):
    monkeypatch.setattr(security, "PUBLIC_LIMIT", 3)
    with make_client(tmp_path, login=False) as c:
        now = [1000.0]
        c.app.state.limiter.clock = lambda: now[0]
        assert [c.get("/public/levels").status_code for _ in range(3)] == [200] * 3
        r = c.get("/public/levels")
        assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1
        assert "content-security-policy" in r.headers
        now[0] += 61
        assert c.get("/public/levels").status_code == 200


def test_routes_lourdes_plus_strictes(tmp_path, monkeypatch):
    monkeypatch.setattr(security, "HEAVY_LIMIT", 2)
    with make_client(tmp_path, login=False) as c:
        codes = [c.post("/public/lol/partie/EUW1_1/charger", follow_redirects=False).status_code for _ in range(3)]
        assert codes[2] == 429 and 429 not in codes[:2]
        assert c.get("/public/levels").status_code == 200  # le seau « public » n'est pas épuisé


def test_ip_via_proxy_de_confiance(tmp_path, monkeypatch):
    monkeypatch.setattr(security, "PUBLIC_LIMIT", 2)
    with make_client(tmp_path, login=False, peer="10.0.0.5", trusted_proxy=frozenset({"10.0.0.5"})) as c:
        h = lambda ip: {"X-Forwarded-For": f"9.9.9.9, {ip}"}
        assert [c.get("/public/levels", headers=h("1.1.1.1")).status_code for _ in range(3)] == [200, 200, 429]
        assert c.get("/public/levels", headers=h("2.2.2.2")).status_code == 200  # autre client, autre quota


def test_ip_usurpee_refusee(tmp_path, monkeypatch):
    monkeypatch.setattr(security, "PUBLIC_LIMIT", 2)
    with make_client(tmp_path, login=False) as c:  # aucun proxy de confiance : X-Forwarded-For ignoré
        codes = [c.get("/public/levels", headers={"X-Forwarded-For": f"8.8.8.{i}"}).status_code for i in range(3)]
        assert codes == [200, 200, 429]
    with make_client(tmp_path, login=False, peer="6.6.6.6", trusted_proxy=frozenset({"10.0.0.5"})) as c:
        codes = [c.get("/public/levels", headers={"X-Forwarded-For": f"8.8.8.{i}"}).status_code for i in range(3)]
        assert codes == [200, 200, 429]


def test_nettoyage_memoire():
    now = [0.0]
    lim = security.Limiter(lambda: now[0])
    lim.hit("1.1.1.1", "public", 5)
    lim.login_failed("1.1.1.1")
    now[0] += 2000
    lim.sweep()
    assert not lim.hits and not lim.fails


def test_blocage_apres_5_echecs(tmp_path):
    with make_client(tmp_path, login=False) as c:
        now = [0.0]
        c.app.state.limiter.clock = lambda: now[0]
        for _ in range(5):
            assert c.post("/login", data={"password": "non"}, follow_redirects=False).status_code == 303
        r = c.post("/login", data={"password": "test"}, follow_redirects=False)  # même le bon est refusé
        assert r.status_code == 429 and "Retry-After" in r.headers
        now[0] += 901
        assert c.post("/login", data={"password": "test"}, follow_redirects=False).status_code == 303


def test_password_login_desactive(tmp_path):
    with make_client(tmp_path, login=False, password_login=False) as c:
        r = c.post("/login", data={"password": "test"}, follow_redirects=False)
        assert r.status_code == 303 and c.get("/", follow_redirects=False).status_code == 303
        assert "Ouvrir le tableau de bord" not in c.get("/login").text


def test_mot_de_passe_faible_refuse_en_mode_public(tmp_path):
    with make_client(tmp_path, login=False, public_port=8791) as c:  # « test » : trop court
        c.post("/login", data={"password": "test"})
        assert c.get("/", follow_redirects=False).status_code == 303
    with make_client(tmp_path, login=False, public_port=8791, dashboard_password="un-long-mot-de-passe") as c:
        assert c.post("/login", data={"password": "un-long-mot-de-passe"}, follow_redirects=False).status_code == 303
        assert c.get("/", follow_redirects=False).status_code == 200


def test_en_tetes_de_securite(tmp_path):
    with make_client(tmp_path, public_url="https://bot.exemple.fr") as c:
        for path in ("/", "/public/levels", "/inexistant", "/health"):
            h = c.get(path).headers
            assert "script-src 'self'" in h["content-security-policy"] and "frame-ancestors 'none'" in h["content-security-policy"]
            assert h["x-content-type-options"] == "nosniff" and h["x-frame-options"] == "DENY"
            assert h["referrer-policy"] == "strict-origin-when-cross-origin"
            assert "camera=()" in h["permissions-policy"]
            assert h["strict-transport-security"].startswith("max-age=")
    with make_client(tmp_path) as c:  # http : pas de HSTS
        assert "strict-transport-security" not in c.get("/").headers


def test_csrf_origine(tmp_path):
    with make_client(tmp_path) as c:
        bad = c.post("/logout", headers={"Origin": "https://evil.example"}, follow_redirects=False)
        assert bad.status_code == 403
        assert c.post("/logout", headers={"Origin": "null"}, follow_redirects=False).status_code == 403
        assert c.get("/", follow_redirects=False).status_code == 200  # toujours connecté
        ok = c.post("/logout", headers={"Origin": "http://testserver"}, follow_redirects=False)
        assert ok.status_code == 303


def test_images_locales_comptees_a_part():
    """Une page de détail charge ~100 icônes : elles ne doivent pas épuiser la limite des pages (429)."""
    from discordiabot.web import security

    assert security.is_asset("GET", "/public/lol/icone/item/3089.png")
    assert security.is_asset("GET", "/public/lol/static/Cinzel.woff2")
    assert not security.is_asset("GET", "/public/lol/partie/EUW1_1")
    assert not security.is_asset("POST", "/public/lol/icone/item/3089.png")
    assert not security.is_asset("GET", "/modules/lol/icone/item/1.png")
    assert security.ASSET_LIMIT >= 500


# --- Site public : HSTS / cookie Secure selon PUBLIC_SITE_URL, uniquement si la requête est arrivée en HTTPS ---
SITE = "https://lol.example.org"
PROXY = frozenset({"127.0.0.1"})
HSTS = "strict-transport-security"


def _pub(tmp_path, peer="127.0.0.1", **kw):
    base = dict(public_only=True, public_site_url=SITE, trusted_proxy=PROXY)
    return make_client(tmp_path, login=False, peer=peer, **{**base, **kw})


def test_hsts_site_public_derriere_proxy_https(tmp_path):
    with _pub(tmp_path) as c:
        h = c.get("/health", headers={"X-Forwarded-Proto": "https"}).headers
        assert h[HSTS] == "max-age=31536000"  # ni includeSubDomains ni preload par défaut
        assert "preload" not in h[HSTS]
        # accès direct en http (LAN) : pas de HSTS, pas de redirection forcée
        r = c.get("/public/levels", follow_redirects=False)
        assert r.status_code == 200 and HSTS not in r.headers
        assert HSTS not in c.get("/health", headers={"X-Forwarded-Proto": "http"}).headers


def test_hsts_sous_domaines_sur_option(tmp_path):
    with _pub(tmp_path, public_site_hsts_subdomains=True) as c:
        h = c.get("/health", headers={"X-Forwarded-Proto": "https"}).headers
        assert h[HSTS] == "max-age=31536000; includeSubDomains"


def test_hsts_xforwardedproto_usurpe_ignore(tmp_path):
    # pair direct qui n'est pas un proxy de confiance : l'en-tête n'a aucune valeur
    with _pub(tmp_path, peer="192.0.2.50") as c:
        assert HSTS not in c.get("/health", headers={"X-Forwarded-Proto": "https"}).headers


def test_hsts_site_url_http_ou_absente(tmp_path):
    with _pub(tmp_path, public_site_url="http://192.0.2.10:8791") as c:
        assert HSTS not in c.get("/health", headers={"X-Forwarded-Proto": "https"}).headers
    # sans PUBLIC_SITE_URL : comportement historique (dérivé de public_url, http ici : rien)
    with _pub(tmp_path, public_site_url="") as c:
        assert HSTS not in c.get("/health", headers={"X-Forwarded-Proto": "https"}).headers


def test_dashboard_inchange_par_public_site_url(tmp_path):
    # tableau de bord LAN en http : jamais de HSTS, même avec PUBLIC_SITE_URL et un X-Forwarded-Proto
    with make_client(tmp_path, peer="127.0.0.1", trusted_proxy=PROXY, public_site_url=SITE,
                     public_site_hsts_subdomains=True) as c:
        assert HSTS not in c.get("/", headers={"X-Forwarded-Proto": "https"}).headers
        cookies = list(c.cookies.jar)
        assert cookies and not any(ck.secure for ck in cookies)
        assert dataclasses.replace(make_settings(tmp_path)).oauth_redirect_uri == "http://localhost:8790/auth/callback"
    # tableau de bord avec PUBLIC_URL https : règle historique conservée (HSTS avec includeSubDomains)
    with make_client(tmp_path, public_url="https://bot.exemple.fr", public_site_url=SITE) as c:
        assert c.get("/").headers[HSTS] == "max-age=31536000; includeSubDomains"


def test_cookie_secure_seulement_si_https():
    from starlette.applications import Starlette
    from starlette.middleware.sessions import SessionMiddleware
    from starlette.responses import PlainTextResponse
    from starlette.routing import Route

    async def home(request):
        request.session["x"] = 1
        return PlainTextResponse("ok")

    app = Starlette(routes=[Route("/", home)])
    app.add_middleware(SessionMiddleware, secret_key="k" * 32, session_cookie="discordiabot_session", https_only=False)
    app.add_middleware(security.SecureCookieMiddleware, trusted=PROXY)
    with TestClient(app, client=("127.0.0.1", 1)) as c:
        assert "secure" in c.get("/", headers={"X-Forwarded-Proto": "https"}).headers["set-cookie"].lower()
        assert "secure" not in c.get("/").headers["set-cookie"].lower()
    with TestClient(app, client=("10.0.0.9", 1)) as c:  # pair non fiable : jamais Secure
        assert "secure" not in c.get("/", headers={"X-Forwarded-Proto": "https"}).headers["set-cookie"].lower()


def test_site_public_monte_le_cookie_secure_et_l_origine(tmp_path):
    with _pub(tmp_path) as c:
        names = [m.cls.__name__ for m in c.app.user_middleware]
        assert "SecureCookieMiddleware" in names
    with _pub(tmp_path, public_site_url="") as c:
        assert "SecureCookieMiddleware" not in [m.cls.__name__ for m in c.app.user_middleware]
    with make_client(tmp_path, public_site_url=SITE) as c:  # dashboard : pas de wrapper
        assert "SecureCookieMiddleware" not in [m.cls.__name__ for m in c.app.user_middleware]


# --- Sondes /ready ---
def test_ready_public(tmp_path):
    with _pub(tmp_path) as c:
        r = c.get("/ready")
        assert r.status_code == 200 and r.json()["ok"] is True and "bot" not in r.json()
        assert c.get("/health").json() == {"ok": True}  # inchangé


def test_ready_public_base_en_panne(tmp_path):
    with _pub(tmp_path) as c:
        async def boom(*a, **k):
            raise RuntimeError("chemin secret /opt/x")
        c.app.state.core.db.fetchone = boom
        r = c.get("/ready")
        assert r.status_code == 503 and r.json() == {"ok": False, "failing": ["db"]}
        assert "secret" not in r.text


def test_ready_dashboard(tmp_path, monkeypatch):
    with make_client(tmp_path, login=False) as c:
        r = c.get("/ready")  # sans authentification ; pas de bot dans les tests
        assert r.status_code == 503 and r.json() == {"ok": False, "failing": ["bot"]}
        assert c.get("/health").json() == {"ok": True, "connected": False}
        monkeypatch.setattr(Core, "connected", property(lambda self: True))
        r = c.get("/ready")
        assert r.status_code == 200 and r.json() == {"ok": True, "db": True, "bot": True}


def test_is_https_fallback_hote_public_seulement_via_proxy_de_confiance():
    from discordiabot.web.security import is_https
    trusted = frozenset({"10.0.0.2"})
    def scope(peer, host, extra=()):
        return {"scheme": "http", "client": (peer, 1234), "headers": [(b"host", host.encode()), *extra]}
    assert is_https(scope("10.0.0.2", "lol.exemple.fr"), trusted, "lol.exemple.fr")
    assert not is_https(scope("10.0.0.2", "autre.fr"), trusted, "lol.exemple.fr")
    assert not is_https(scope("192.168.1.5", "lol.exemple.fr"), trusted, "lol.exemple.fr")  # pas un proxy de confiance
    assert not is_https(scope("10.0.0.2", "lol.exemple.fr", [(b"x-forwarded-proto", b"http")]), trusted, "lol.exemple.fr")
    assert not is_https(scope("10.0.0.2", "lol.exemple.fr"), trusted, "")


def test_static_cache_control_and_gzip(tmp_path):
    with make_client(tmp_path, login=False) as c:
        r_css = c.get("/static/style.css?v=11", headers={"Accept-Encoding": "gzip"})
        assert r_css.status_code == 200
        assert "immutable" in r_css.headers.get("cache-control", "")
        assert r_css.headers.get("content-encoding") == "gzip"

        r_font = c.get("/static/fonts/InterVariable.woff2")
        assert r_font.status_code == 200
        assert "immutable" in r_font.headers.get("cache-control", "")

        r_plain = c.get("/static/fluid.js")
        assert r_plain.status_code == 200
        assert r_plain.headers.get("cache-control") == "public, max-age=86400"


def test_matomo_desactive_par_defaut(tmp_path):
    with make_client(tmp_path) as c:
        for path in ("/", "/public/levels", "/public/lol", "/public/lol/stats"):
            r = c.get(path)
            assert r.status_code == 200
            assert "matomo.js" not in r.text
            assert "matomo.php" not in r.text


def test_matomo_public_csp_et_navigation_fluide(tmp_path):
    murl = "https://matomo.example.org/sub"
    with make_client(tmp_path, matomo_url=murl, matomo_site_id=7) as c:
        r_lol = c.get("/public/lol")
        assert r_lol.status_code == 200
        csp = r_lol.headers["content-security-policy"]
        assert "script-src 'self' 'unsafe-inline' https://matomo.example.org" in csp
        assert "connect-src 'self' https://matomo.example.org" in csp
        assert "https://matomo.example.org" in csp.split("img-src ")[1].split(";")[0]
        assert "matomo.example.org/sub" in r_lol.text
        assert '["setSiteId", 7]' in r_lol.text
        assert '["disableCookies"]' in r_lol.text
        assert 'addEventListener("lx:swap"' in r_lol.text
        # Le script Matomo doit être injecté après window.__lxRec=false pour survivre aux échanges fluides.
        assert r_lol.text.index("window.__lxRec=false") < r_lol.text.index("__dbMatomo")

        assert c.post("/community", data={"enabled": "on"}, follow_redirects=True).status_code == 200
        for pub_path in ("/public/lol/stats", "/public/lol/champions", "/public/levels", "/public", "/public/nouveautes"):
            rp = c.get(pub_path)
            assert rp.status_code == 200
            assert "__dbMatomo" in rp.text

        # Le tableau de bord et /login restent hors suivi par défaut.
        assert "__dbMatomo" not in c.get("/").text
        assert "__dbMatomo" not in c.get("/login").text


def test_matomo_options_cookies_et_tableau_de_bord(tmp_path):
    with make_client(tmp_path, matomo_url="https://matomo.example.org", matomo_site_id=2,
                     matomo_cookies=True, matomo_track_dashboard=True) as c:
        r_home = c.get("/")
        assert r_home.status_code == 200
        assert "__dbMatomo" in r_home.text
        assert '["disableCookies"]' not in r_home.text
