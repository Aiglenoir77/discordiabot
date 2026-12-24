"""Tests LoL : fiches champions, phases 2 à 5, résumé IA, lot J."""
from __future__ import annotations

from lol_support import *  # noqa: F401,F403

def test_champdata_clean_text_safe():
    ct = champdata.clean_text
    assert ct("A<br>B<br/><br>C") == "A\nB\n\nC"
    assert ct("<font color='#f00'>rouge</font> <b>gras</b>") == "rouge gras"
    assert ct("{{ e1 }} puis {{ e2 }} et {{ inconnu }} fin", [None, "40/80", "0"]) == "40/80 puis et fin"
    assert ct("Coût : {{ cost }} / {{ cooldown }}", extra={"cost": "50", "cooldown": "9"}) == "Coût : 50 / 9"
    out = ct('<script>alert(1)</script><img src=x onerror=alert(1)>&lt;b&gt;x')
    assert "<script" not in out and "<img" not in out and "onerror" not in out.replace("alert(1)", "")
    assert ct("@Effect1Amount@ dégâts (+ )") == "dégâts"
    assert ct(None) == "" and len(ct("mot " * 1000, limit=50)) <= 51
    assert champdata.unresolved("{{ totaldamage }}") and not champdata.unresolved("{{ e1 }}", [None, "5"])
    assert champdata.paragraphs("a\n\nb\n") == ["a", "b"]


def test_champdata_parse_full_normalizes():
    champs = champdata.parse_full(_full_fixture())
    assert set(champs) == {"Ahri", "Yone"}  # id invalide, entrée non dict et fiche sans PV ignorées
    a = champs["Ahri"]
    assert a["name"] == "Ahri" and a["title"] == "Renarde à neuf queues" and a["partype"] == "Mana" and a["tags"] == ["Mage", "Assassin"]
    assert a["info"] == {"attack": 3, "defense": 4, "magic": 8, "difficulty": 5}
    assert a["stats"]["hp"] == 590 and a["stats"]["attackspeed"] == 0.668 and a["stats"]["armorperlevel"] == 4.2 and a["stats"]["crit"] == 0
    assert a["blurb"] == "Courte histoire." and "<" not in a["lore"] and "Ahri est une Vastaya." in a["lore"]
    assert a["passive"] == {"name": "Vol essentiel", "desc": "Récupère des PV.", "img": "Ahri_SoulEater2"}
    assert [s["slot"] for s in a["spells"]] == ["Q", "W", "E", "R"]
    q = a["spells"][0]
    assert q["cooldown"] == "7/6/5" and q["cost"] == "55" and q["range"] == "900" and q["maxrank"] == 5 and q["img"] == "AhriQ"
    assert q["desc"] == "Inflige des dégâts.\nDeuxième ligne." and q["tip_ok"] is False
    assert "40/80 dégâts" in q["tip"] and "{{" not in q["tip"] and "<" not in q["tip"]
    assert [(s["num"], s["name"], s["chromas"]) for s in a["skins"]] == [(0, "Apparence de base", 0), (1, "Ahri dynastique", 1), (2, "Ahri de minuit", 0)]
    assert a["ally"] == ["Astuce alliée."] and a["enemy"] == ["Astuce ennemie."]
    assert champs["Yone"]["spells"] == [] and champs["Yone"]["info"]["attack"] == 8
    assert champdata.parse_full(None) == {} and champdata.parse_full({"data": []}) == {}
    assert champdata.image_keys(a) == [("passive", "Ahri_SoulEater2"), ("spell", "AhriQ"), ("spell", "AhriW"), ("spell", "AhriE"),
                                       ("spell", "AhriR"), ("skin", "Ahri_1"), ("skin", "Ahri_2")]
    assert len(champdata.image_keys(a, max_skins=1)) == 6


async def test_champdata_cache_refresh_atomic(tmp_path):
    raw = _full_fixture()
    calls = []

    class Dd:
        directory, version, http = tmp_path, "16.24.1", object()

        async def _json(self, url):
            calls.append(url)
            return raw
    dd = Dd()
    cf = champdata.ChampFull(dd)
    assert not cf.ready and cf.stale and cf.get("Ahri") is None  # aucun cache : rien n'est téléchargé à la lecture
    assert calls == []
    assert cf.schedule_refresh() and cf.loading and not cf.schedule_refresh()  # en fond, une seule tâche
    await cf.task
    assert calls == ["https://ddragon.leagueoflegends.com/cdn/16.24.1/data/fr_FR/championFull.json"]
    f = tmp_path / "champs_full_fr.json"
    assert f.is_file() and not list(tmp_path.glob("*.tmp")) and cf.get("Ahri")["name"] == "Ahri" and not cf.stale
    cf2 = champdata.ChampFull(dd)  # relu depuis le disque, sans réseau
    assert cf2.ready and cf2.version == "16.24.1" and cf2.get("Yone") and len(calls) == 1
    dd.version = "16.25.1"  # nouvelle version : rafraîchissement
    assert cf2.stale
    assert await cf2.refresh() and len(calls) == 2 and cf2.version == "16.25.1"
    for bad in ("{pas du json", json.dumps({"schema": 1, "v": "1", "champs": {}}), json.dumps({"schema": 9, "v": "1", "champs": {"A": {}}}),
                json.dumps({"schema": 1, "v": "1", "champs": {"A": {"id": "A"}}})):
        f.write_text(bad)
        assert not champdata.ChampFull(dd).load_disk(), bad
    raw["data"] = {"X": "y"}  # réponse inutilisable : le cache disque n'est pas écrasé
    f.write_text(json.dumps({"schema": 1, "v": "1", "champs": champdata.parse_full(_full_fixture())}))
    cf3 = champdata.ChampFull(dd)
    assert await cf3.refresh(force=True) and cf3.error and cf3.get("Ahri")
    assert champdata.ChampFull(SimpleNamespace(directory=None, version="", http=None)).schedule_refresh() is False


async def test_champ_images_spell_passive_skin_capped(tmp_path):
    assert {"spell", "passive", "skin", "skinload"} <= set(lol_assets.KINDS)
    from discordiabot.modules.lol.riot import DDRAGON
    assert lol_assets.cdn_url("16.24.1", "spell", "AhriQ") == f"{DDRAGON}/cdn/16.24.1/img/spell/AhriQ.png"
    assert lol_assets.cdn_url("16.24.1", "passive", "Ahri_SoulEater2") == f"{DDRAGON}/cdn/16.24.1/img/passive/Ahri_SoulEater2.png"
    assert lol_assets.cdn_url("16.24.1", "skin", "Ahri_1") == f"{DDRAGON}/cdn/img/champion/splash/Ahri_1.jpg"
    assert lol_assets.cdn_url("16.24.1", "skinload", "Ahri_1") == f"{DDRAGON}/cdn/img/champion/loading/Ahri_1.jpg"
    for kind, name in (("skin", "../Ahri_1"), ("skin", "Ahri/1"), ("passive", ""), ("spell", "a" * 41)):
        assert lol_assets.asset_file(tmp_path, kind, name, must_exist=False) is None
    http = _FakeImgHttp()
    cache = lol_assets.ImageCache(SimpleNamespace(directory=tmp_path, version="16.24.1", http=http, champions={}))
    keys = champdata.image_keys(champdata.parse_full(_full_fixture())["Ahri"])
    assert cache.schedule_capped(keys, 3) == 3  # plafonné : jamais tout en bloc
    await cache.wait()
    assert (tmp_path / "img" / "passive" / "Ahri_SoulEater2.png").read_bytes() == PNG
    assert (tmp_path / "img" / "spell" / "AhriQ.png").is_file() and not (tmp_path / "img" / "spell" / "AhriE.png").exists()
    assert cache.schedule_capped(keys, 50) == len(keys) - 3
    await cache.wait()
    assert (tmp_path / "img" / "skin" / "Ahri_1.jpg").read_bytes() == JPG and cache.errors == 0
    assert any(u.endswith("/cdn/img/champion/splash/Ahri_2.jpg") for u in http.urls)

    class Bad:  # fichier corrompu (trop petit / mauvais en-tête) : rejeté, rien d'écrit
        async def get(self, url, headers):
            return 200, {"content-type": "image/jpeg"}, b"<html>oops</html>"
    c2 = lol_assets.ImageCache(SimpleNamespace(directory=tmp_path, version="1", http=Bad(), champions={}))
    c2.schedule([("skin", "Zed_3")])
    await c2.wait()
    assert c2.errors == 1 and not (tmp_path / "img" / "skin" / "Zed_3.jpg").exists()


def test_champion_page_without_community_data(client_factory, tmp_path, monkeypatch):
    """Un champion Data Dragon jamais joué : fiche Riot complète (200) ; seul un id inconnu de Data Dragon donne 404."""
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        dd = mod.dd
        dd.directory, dd.version, dd._loaded = tmp_path / "dd", "", True  # version vide : aucun téléchargement possible
        dd.champions = {"103": {"id": "Ahri", "name": "Ahri"}, "777": {"id": "Yone", "name": "Yone"}}
        for k in ("_champfull", "_champdata", "_tipdata"):
            dd.__dict__.pop(k, None)
        base = "/public/lol/champion/"
        r = c.get(base + "Yone")  # cache absent : état « en cours », jamais un 404 ni un appel réseau
        assert r.status_code == 200 and "Yone" in r.text and "en cours de chargement" in r.text and "Jamais joué par la communauté" in r.text
        for bad in ("Inconnu", "Zed", "..%2Fmeta", "x" * 60):
            assert c.get(base + bad).status_code == 404, bad
        full = champdata.parse_full(_full_fixture())
        (tmp_path / "dd").mkdir(exist_ok=True)
        (tmp_path / "dd" / "champs_full_fr.json").write_text(json.dumps({"schema": 1, "v": "16.24.1", "champs": full}))
        for kind, name, ext in (("splash", "Ahri", "jpg"), ("skin", "Ahri_1", "jpg"), ("spell", "AhriQ", "png"), ("passive", "Ahri_SoulEater2", "png")):
            d = tmp_path / "dd" / "img" / kind
            d.mkdir(parents=True, exist_ok=True)
            (d / f"{name}.{ext}").write_bytes(JPG if ext == "jpg" else PNG)
        dd.__dict__.pop("_champfull", None)  # relecture du cache disque fraîchement écrit
        t = c.get(base + "Ahri").text  # pas de partie en base : fiche Riot seule
        for needle in ("Renarde à neuf queues", "Mage, Assassin", "Mana", "Lire la suite", "Ahri est une Vastaya.", "data-sk", "Ahri dynastique",
                       "/public/lol/icone/skin/Ahri_1.jpg", "/public/lol/icone/spell/AhriQ.png", "/public/lol/icone/passive/Ahri_SoulEater2.png",
                       'aria-valuenow="8"', "Points de vie", "590", "Jamais joué par la communauté"):
            assert needle in t, needle
        assert "<script>alert(1)</script>" not in t and "%2F" not in t
        for tab in ("builds", "runes", "joueurs", "parties", "confrontations"):
            assert c.get(f"{base}Ahri?onglet={tab}").status_code == 200, tab
        lst = c.get("/public/lol/champions").text
        assert "Tous les champions" in lst and 'href="/public/lol/champion/Yone"' in lst and "data-ac-q" in lst
        assert c.get("/public/lol/icone/skin/Ahri_1.jpg").status_code == 200 and c.get("/public/lol/icone/skin/Ahri_9.jpg").status_code == 404


async def test_champion_flags_rotation_and_patch():
    from discordiabot.modules.lol import public as pub

    async def hist(n):
        return [{"week": "2025-12-09", "label": "9 déc.", "start_ts": NOW - 2 * 86400, "level": 10, "regular": [103, 64], "newbies": [22]}]

    async def patch():
        return {"short": "16.24", "summary": {"champions": {"new": ["Yone"], "changed": [
            {"key": "103", "name": "Ahri", "stats": ["PV 590 → 600"], "spells": ["Recharge de Q 7 → 6"]}]}}}
    mod = SimpleNamespace(dd=SimpleNamespace(champions={"103": {"id": "Ahri", "name": "Ahri"}, "22": {"id": "Ashe", "name": "Ashe"},
                                                        "777": {"id": "Yone", "name": "Yone"}, "5": {"id": "Zed", "name": "Zed"}}),
                          rotation_history=hist, patch_latest=patch)
    site = SimpleNamespace(module=mod, cfg={}, now=NOW)
    f = await pub._champ_flags(site, {"name": "Ahri"}, "Ahri")
    assert f["rotation"] == {"label": "9 déc.", "newbies": False}
    assert f["patch"]["version"] == "16.24" and [d["dir"] for d in f["patch"]["diffs"]] == ["up", "up"] and not f["patch"]["new"]
    assert (await pub._champ_flags(site, {"name": "Ashe"}, "Ashe"))["rotation"]["newbies"] is True
    assert (await pub._champ_flags(site, {"name": "Yone"}, "Yone"))["patch"]["new"] is True
    z = await pub._champ_flags(site, {"name": "Zed"}, "Zed")
    assert z == {"rotation": None, "patch": None}
    site.now = NOW + 30 * 86400  # rotation trop ancienne : pas de badge « cette semaine »
    assert (await pub._champ_flags(site, {"name": "Ahri"}, "Ahri"))["rotation"] is None
    site.cfg = {"rotation_enabled": False, "patch_enabled": False}
    assert await pub._champ_flags(site, {"name": "Ahri"}, "Ahri") == {"rotation": None, "patch": None}


# --- phase 2 : compétences (tableaux par rang), calculateur de statistiques, ordre de montée communautaire ----
def test_champdata_split_burn_and_rank_table():
    sb = champdata.split_burn
    assert sb("7/6/5", 3) == ["7", "6", "5"] and sb("900", 3) == ["900"] * 3 and sb("", 2) == ["", ""]
    assert sb("7/6", 5) == ["7", "6", "", "", ""] and sb("1/2/3/4/5/6", 5) == ["1", "2", "3", "4", "5"]  # jamais inventé
    assert sb("12/11.5/<b>", 3) == ["12", "11.5", ""] and sb(None, 0) == [""] and len(sb("1", 99)) == 7
    t = champdata.rank_table({"maxrank": 3, "cooldown": "120/100/80", "cost": "100", "range": "self"})
    assert [r["cooldown"] for r in t["rows"]] == ["120", "100", "80"] and t["rows"][0]["range"] == "Personnelle"
    assert t["cols"] == {"cooldown": True, "cost": True, "range": True} and t["maxrank"] == 3
    z = champdata.rank_table({"maxrank": 5, "cooldown": "0", "cost": "0", "range": "25000"})
    assert z["cols"] == {"cooldown": False, "cost": False, "range": True} and z["rows"][0]["range"] == "Globale"
    d = champdata.rank_table({"maxrank": 2, "cooldown": "5,5/4.5", "cost": "40/50", "range": "0"})
    assert d["rows"][1]["cooldown"] == "4,5" and d["cols"]["range"] is False
    assert champdata.rank_table({})["maxrank"] == 5


def test_champdata_level_formulas():
    g = champdata.growth
    assert g(1) == 0 and abs(g(18) - 17 * (0.7025 + 0.0175 * 17)) < 1e-9 and abs(g(18) - 17) < 1e-9
    assert g(0) == 0 and g(99) == g(18)  # bornes
    st = {"hp": 590, "hpperlevel": 104, "armor": 21, "armorperlevel": 4.2, "attackspeed": 0.668, "attackspeedperlevel": 2.2,
          "attackrange": 550, "movespeed": 330}
    defs = {d[0]: d for d in champdata.STAT_DEFS}
    for key in defs:  # niveau 1 = valeur de base, pour toutes les statistiques
        assert champdata.stat_value(st, defs[key], 1) == champdata._num(st.get(defs[key][3]))
    assert champdata.stat_value(st, defs["hp"], 18) == 590 + 104 * 17 * (0.7025 + 0.0175 * 17) == 2358
    assert abs(champdata.stat_value(st, defs["armor"], 9) - (21 + 4.2 * 8 * (0.7025 + 0.0175 * 8))) < 1e-9
    assert abs(champdata.attackspeed_at(0.668, 2.2, 18) - 0.668 * (1 + 2.2 * 17 * (0.7025 + 0.0175 * 17) / 100)) < 1e-9
    assert champdata.stat_value(st, defs["attackrange"], 18) == 550 and champdata.stat_value(st, defs["movespeed"], 7) == 330  # sans croissance
    assert champdata.round_half_up(2.5) == 3 and champdata.round_half_up(0.1 + 0.2, 1) == 0.3 and champdata.round_half_up(1.005, 2) == 1.01
    assert champdata.fr_num(2.5, 1) == "2,5" and champdata.fr_num(590.0) == "590" and champdata.fr_num(0.9180, 3) == "0,918" and champdata.fr_num(-0.0001, 1) == "0"
    assert champdata.fr_num(12.04, 1) == "12"


def test_champdata_population_and_compare():
    champs = champdata.parse_full(_full_fixture())
    champs["Viego"] = dict(champs["Ahri"], id="Viego", stats=dict(champs["Ahri"]["stats"], mp=10000))
    pop = champdata.population(champs)
    assert len(pop["hp"]) == 3 and len(pop["mp"]) == 1  # Yone sans ressource, Viego (10000) factice : exclus des comparaisons
    assert champdata.has_resource({"mp": 418}) and not champdata.has_resource({"mp": 0}) and not champdata.has_resource({"mp": 10000})
    vals = [100, 200, 300, 400, 500]
    c = champdata.compare(vals, 400)
    assert (c["lower"], c["higher"], c["mean"], c["max"], c["n"]) == (60, 20, 300, 500, 5)
    assert champdata.compare_text("de PV", c) == "Plus de PV que 60 % des champions"
    assert champdata.compare_text("de PV", champdata.compare(vals, 150)) == "Moins de PV que 80 % des champions"
    assert champdata.compare_text("de PV", champdata.compare([5, 5], 5)) == "Identique pour tous les champions"
    assert champdata.compare([], 1)["n"] == 0 and champdata.compare_text("x", champdata.compare([], 1)) == ""
    assert champdata.compare([10.04, 10.2], 10.0, 1)["lower"] == 0  # comparaison à l'arrondi d'affichage


def test_builds_community_order():
    from discordiabot.modules.lol import builds as bl
    seq_a = "QWEQQRQEQEREEWWRWW"
    seq_b = "QEWQQRQWQWRWWEERE E".replace(" ", "")
    g = lambda s, win, ch="Ahri", tl=True: {"mid": "x", "champion": ch, "win": win, "tl": tl, "skills": s, "items": []}  # noqa: E731
    games = [g(seq_a, True), g(seq_a, False), g(seq_a, True), g(seq_b, False), g(seq_a[:10], True), g(seq_a, True, "Zed"), g("", True, tl=False)]
    o = bl.community_order(games, "Ahri")
    assert o["games"] == 6 and o["with_data"] == 5 and o["priority"]["games"] == 4 and o["seq"] == seq_a and o["seq_games"] == 3
    assert o["priority"]["key"] == "Q > E > W" and o["priority"]["winrate"] == 75 and o["opening"]["key"] == "QWEQQR"
    empty = bl.community_order([g("", True, tl=False)], "Ahri")
    assert empty["seq"] == "" and empty["priority"] is None and empty["games"] == 1 and empty["with_data"] == 0
    none = bl.community_order([], "Ahri")
    assert none["seq"] == "" and none["games"] == 0


def test_champion_skill_and_stat_tabs(client_factory, tmp_path, monkeypatch):
    """Onglets Compétences et Statistiques : rendu sans JS, absence de données, échappement, navigation."""
    import re
    import time
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        dd = mod.dd
        dd.directory, dd.version, dd._loaded = tmp_path / "dd", "", True
        dd.champions = {"103": {"id": "Ahri", "name": "Ahri"}, "777": {"id": "Yone", "name": "Yone"}}
        for k in ("_champfull", "_champdata", "_tipdata"):
            dd.__dict__.pop(k, None)
        base = "/public/lol/champion/"
        for tab in ("competences", "statistiques"):  # cache Riot absent : état « en cours », jamais d'erreur
            r = c.get(f"{base}Yone?onglet={tab}")
            assert r.status_code == 200 and "en cours de chargement" in r.text, tab
        full = champdata.parse_full(_full_fixture())
        full["Ahri"]["ally"] = ["Combo <script>alert(2)</script> & <b>gras</b>"]
        full["Ahri"]["spells"][0]["name"] = "Orbe <img src=x onerror=alert(3)>"
        full["Ahri"]["spells"][0]["desc"] = "Texte <script>alert(4)</script>"
        full["Ahri"]["enemy"] = []
        (tmp_path / "dd").mkdir(exist_ok=True)
        (tmp_path / "dd" / "champs_full_fr.json").write_text(json.dumps({"schema": 1, "v": "16.24.1", "champs": full}))
        for kind, name, ext in (("spell", "AhriQ", "png"), ("passive", "Ahri_SoulEater2", "png")):
            d = tmp_path / "dd" / "img" / kind
            d.mkdir(parents=True, exist_ok=True)
            (d / f"{name}.{ext}").write_bytes(PNG)
        dd.__dict__.pop("_champfull", None)
        t0 = time.perf_counter()
        sp = c.get(f"{base}Ahri?onglet=competences")
        assert sp.status_code == 200 and time.perf_counter() - t0 < 2
        t = sp.text
        for needle in ('id="sp-p"', 'id="sp-q"', 'id="sp-w"', 'id="sp-e"', 'id="sp-r"', "Vol essentiel", "Passif", "Active", "Ultime",
                       "Récupération (s)", "<td>7</td>", "<td>6</td>", "<td>5</td>", "<td>900</td>", "Rang maximum", "/public/lol/icone/spell/AhriQ.png",
                       "/public/lol/icone/passive/Ahri_SoulEater2.png", "Pas encore d'ordre de montée", "Jouer avec Ahri", "Jouer contre Ahri",
                       "Riot ne fournit pas de conseil adverse", "data-spk=\"q\"", "?onglet=statistiques"):
            assert needle in t, needle
        assert "&lt;script&gt;alert(2)" in t and "<script>alert(2)" not in t and "<script>alert(4)" not in t
        assert "<img src=x" not in t and "Orbe" in t  # le nom d'une compétence est du texte brut, jamais du HTML
        assert t.count('class="sp"') == 5 and PUUID_A not in t
        st = c.get(f"{base}Ahri?onglet=statistiques")
        assert st.status_code == 200
        s = st.text
        for needle in ("Points de vie", "590", "2358", "Niveau 1", "Niveau 18", "Comment c'est calculé", "0,7025 + 0,0175 × (n − 1)",
                       'id="sc-data"', "data-sc", "Résistance magique", "0,668", "0,918", "des champions", 'type="range"', 'min="1" max="18"',
                       "Régénération des PV par 5 s"):
            assert needle in s, needle
        conf = json.loads(re.search(r'id="sc-data">(.*?)</script>', s, re.S).group(1))
        assert [x["k"] for x in conf["s"]][:2] == ["hp", "mp"] and conf["s"][0]["pop"][0][0] in (590, 620) and conf["s"][5]["m"] == "as"
        assert "<section class=\"hx-panel\" id=\"calculateur\" data-sc " in s and "class=\"hx-panel sc-on" not in s  # classe ajoutée par le JS seulement : sans JS, niveaux 1 et 18 visibles
        # champion sans ressource ni communauté : fiche toujours complète (Yone n'est pas dans le cache réduit → en cours)
        for tab in ("builds", "runes", "joueurs", "parties", "confrontations"):
            assert c.get(f"{base}Ahri?onglet={tab}").status_code == 200, tab
        v = c.get(f"{base}Ahri").text
        assert "?onglet=competences#sp-q" in v and "?onglet=statistiques" in v and "Compétences" in v and "Statistiques" in v
        assert c.get(f"{base}Ahri?onglet=competences&niveau=zz").status_code == 200


def test_champstats_duration_damage_patch_fine():
    from discordiabot.modules.lol import champstats as cs
    rows = [_cr(0, True, 600), _cr(1, False, 1200), _cr(2, True, 1499), _cr(3, False, 1500), _cr(4, True, 2399), _cr(5, True, 2400)]
    curve = cs.duration_curve(rows)
    assert [b["label"] for b in curve] == ["0-20 min", "20-25 min", "25-30 min", "30-35 min", "35-40 min", "40 min et +"]
    assert [b["games"] for b in curve] == [1, 2, 1, 0, 1, 1]  # 1200 s = tranche 20-25, 1500 s = 25-30, 2400 s = 40+
    assert curve[1]["winrate"] == 50 and curve[3]["winrate"] is None and all(b["low"] for b in curve)
    # composition des dégâts : somme exacte de 100, parties sans détail ignorées
    mix = cs.damage_mix([_cr(0, dmix=(100, 100, 100)), _cr(1, dmix=(100, 100, 100)), _cr(2)])
    assert sum(p["pct"] for p in mix["parts"]) == 100 and mix["games"] == 2 and mix["of"] == 3 and mix["low"]
    assert cs.damage_mix([_cr(0)])["known"] is False
    # patchs : exact puis estimé, inconnus comptés à part
    rr = [_cr(0, version="16.22"), _cr(1, version="16.24"), _cr(2, version="16.24", win=False), _cr(3, version=""), _cr(4, version="", end_ts=10)]
    ev = cs.patch_evolution(rr, [(1_700_000_000, "16.23")])
    assert [p["patch"] for p in ev["points"]] == ["16.22", "16.23", "16.24"] and ev["est"] == 1 and ev["unknown"] == 1
    assert next(p for p in ev["points"] if p["patch"] == "16.24")["winrate"] == 50 and ev["points"][0]["low"]
    assert cs.estimate_patch(5, [(10, "a")]) == ""
    # diffs de patch : le champion visé seulement, le plus récent d'abord
    sums = [{"new": "16.23.1", "champions": {"changed": [{"key": "103", "stats": ["PV 1 → 2"], "spells": []}, {"key": "1", "stats": ["x"], "spells": []}]}},
            {"new": "16.24.1", "champions": {"changed": [{"key": "103", "stats": [], "spells": ["Q recharge 7 → 6"]}]}}, {"new": "16.24.1", "champions": {"changed": []}}]
    ch = cs.changes_for("103", sums)
    assert [c["patch"] for c in ch] == ["16.24", "16.23"] and ch[1]["lines"] == ["PV 1 → 2"] and cs.changes_for("9", sums) == []
    # statistiques fines : effectif minimal, moyennes sur les seules parties détaillées
    few = [_cr(i, fine={"soloKills": 2.0}) for i in range(4)]
    assert cs.fine_means(few)["enough"] is False and cs.fine_means(few)["items"] == []
    ok = cs.fine_means([_cr(i, fine={"soloKills": 2.0, "epicMonsterSteals": 1.0 if i == 0 else 0.0}) for i in range(5)] + [_cr(9)])
    assert ok["enough"] and ok["games"] == 5 and next(x for x in ok["items"] if x["key"] == "soloKills")["mean"] == 2.0
    assert next(x for x in ok["items"] if x["key"] == "epicMonsterSteals")["total"] == 1
    # records : meilleure partie, lien par identifiant de partie, aucun puuid
    rec = cs.records([_cr(0, k=3, d=0, a=1), _cr(1, k=9, d=4, a=1, damage=50000)])
    assert {r["key"]: r["mid"] for r in rec} == {"kda": "EUW1_0", "kills": "EUW1_1", "damage": "EUW1_1"} and "acct" not in rec[0]
    assert cs.records([]) == []


def test_champstats_roles_duels_takeaways_timeline():
    from discordiabot.modules.lol import champstats as cs
    rows = [_cr(i, win=i < 6, role="MIDDLE", opp=("238", "Zed"), allies=(("412", "Thresh"),)) for i in range(7)] + \
           [_cr(10 + i, win=i < 1, role="TOP", dur=2500) for i in range(5)] + [_cr(20, role="")]
    roles = cs.role_performance(rows)
    assert [r["role"] for r in roles] == ["MIDDLE", "TOP"] and roles[0]["games"] == 7 and roles[0]["low"] and roles[1]["winrate"] == 20
    d = cs.duel_table(rows, sort="parties")
    assert d["opponents"][0]["games"] == 7 and d["opponents"][0]["winrate"] == 86 and d["sort"] == "parties" and cs.duel_table(rows, sort="zzz")["sort"] == "winrate"
    assert cs.duel_table(rows[:2])["opponents"] == [] and cs.duel_table(rows[:2])["mates"] == []  # sous 3 parties : rien
    sp = cs.single_spells(rows)
    assert {x["id"] for x in sp} == {4, 14} and sp[0]["games"] == 13
    # « À retenir » : jamais d'affirmation sous 5 parties, vocabulaire « corrélé »
    assert cs.takeaways(rows[:3]) == [] and cs.takeaways([]) == []
    tk = cs.takeaways(rows, {"champion": "Thresh", "games": 7, "winrate": 86}, {"names": ["A", "B"], "games": 6, "winrate": 50})
    assert {t["key"] for t in tk} == {"role", "duration", "mate", "build"} and all("corrélé" in t["text"] or "plus joué" in t["text"] for t in tk)
    assert cs.takeaways(rows, {"champion": "Thresh", "games": 4, "winrate": 86}) and all(t["key"] != "mate" for t in cs.takeaways(rows, {"champion": "T", "games": 4, "winrate": 9}))
    # chronologie : avance d'or, premier dragon, baron, pics de puissance
    tl = {"f": [[[0, 0, 1, 0]] * 10] * 3, "e": [{"t": 400, "k": "dragon", "tm": 100}, {"t": 1300, "k": "baron", "tm": 100}],
          "bu": {"1": [[300, 3089], [700, 3020], [900, 3157], [1000, 3135]]}}
    assert cs.objectives_from_timeline(tl, 100, 1800) == {"first_dragon": True, "baron": True}
    assert cs.objectives_from_timeline(tl, 200, 1800) == {"first_dragon": False, "baron": False}
    assert cs.objectives_from_timeline(tl, 100, 600)["baron"] is None and cs.objectives_from_timeline({}, 100)["first_dragon"] is None
    assert cs.power_spikes(tl, 1, [3089, 3020, 3157], lambda i: i != 3020) == [5.0, 15.0]
    items = [{"win": True, "team": 100, "duration": 1800, "tl": tl, "lane": {"gold_diff15": 500, "first_tower_got": True}, "pid": 1, "finals": [3089, 3157]},
             {"win": False, "team": 100, "duration": 1800, "tl": tl, "lane": {"gold_diff15": -400, "first_tower_got": False}, "pid": 1, "finals": [3089]},
             {"win": False, "team": 100, "duration": 1800, "tl": tl, "lane": {"gold_diff15": None}, "pid": 1, "finals": []}]
    ts = cs.timeline_stats(items, lambda i: True)
    g = {x["key"]: x for x in ts["gold"]["groups"]}
    assert ts["games"] == 3 and ts["gold"]["n"] == 2 and g["ahead"]["winrate"] == 100 and g["behind"]["winrate"] == 0
    assert ts["objectives"][0]["known"] == 2 and ts["spikes"]["first"]["n"] == 2 and ts["spikes"]["first"]["median"] == 5.0 and ts["spikes"]["second"]["n"] == 1


def test_champion_analyse_tab(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed_stats_site(c)
    with client_factory(["lol"]) as c:
        r = c.get("/public/lol/champion/Ahri?onglet=analyse")
        assert r.status_code == 200
        for label in ("Performance par poste", "Courbe de victoire selon la durée", "Dégâts et rythme", "Builds et sorts d'invocateur",
                      "Duels et synergies", "Évolution par patch", "Statistiques fines", "Records du champion", "À retenir", "parties"):
            assert label in r.text, label
        assert "Mordekaiser" not in r.text and "Caché" not in r.text  # membre masqué exclu
        assert PUUID_A not in r.text and PUUID_B not in r.text and PUUID_C not in r.text and "puuid" not in r.text.lower()
        assert 'href="/public/lol/champion/Ahri?onglet=analyse' not in "" and c.get("/public/lol/champion/Ahri?onglet=analyse&tri=nom").status_code == 200
        assert c.get("/public/lol/champion/Ahri?onglet=analyse&tri=%27%22").status_code == 200
        vue = c.get("/public/lol/champion/Ahri").text
        assert "À retenir" in vue and "Analyse" in vue


def test_champlist_pure_helpers():
    assert champlist.norm("Kai'Sa") == "kaisa" and champlist.norm("Rénéta Glasc") == "renetaglasc" and champlist.norm(None) == ""
    st = champlist.parse({"classe": "Mage", "ressource": "Mana", "difficulte": "9-9", "filtre": "x", "tri": "zzz", "vue": "liste",
                          "q": "  a   b  " + "x" * 90, "ordre": "n"}, {"mana"})
    assert st["classe"] == "Mage" and st["ressource"] == "mana" and st["difficulte"] == "" and st["filtre"] == "" and st["tri"] == "nom"
    assert st["vue"] == "grille" and st["ordre"] == "" and st["q"].startswith("a b xxx") and len(st["q"]) <= champlist.SEARCH_MAX
    assert champlist.parse({"classe": "<x>"}, None)["classe"] == ""
    # ordre égal au sens par défaut : non conservé ; tri changé : l'ordre est remis à zéro
    assert champlist.parse({"tri": "pv", "ordre": "desc"})["ordre"] == "" and champlist.parse({"tri": "pv", "ordre": "asc"})["ordre"] == "asc"
    st = champlist.parse({"classe": "Tank", "q": "a b", "vue": "tableau", "tri": "pv", "ordre": "asc"})
    assert champlist.qs(st) == "?q=a+b&classe=Tank&tri=pv&ordre=asc&vue=tableau" and champlist.qs(st, tri="nom") == "?q=a+b&classe=Tank&vue=tableau"
    assert champlist.qs(champlist.parse({}), classe="") == "?"
    rows = [{"nrm": n, "name": n, "hp": h, "games": g, "winrate": w, "diff": None, "ad": None, "ms": None, "range": None, "tags": []}
            for n, h, g, w in (("b", 600, 0, None), ("a", None, 3, 50), ("c", 700, 9, 40), ("d", 700, 1, 90))]
    names = lambda tri, **k: [r["nrm"] for r in champlist.order(rows, champlist.parse({"tri": tri, **k}))]  # noqa: E731
    assert names("pv") == ["c", "d", "b", "a"] and names("pv", ordre="asc") == ["b", "c", "d", "a"]  # valeur absente toujours en dernier
    assert names("parties") == ["c", "a", "d", "b"] and names("winrate") == ["d", "a", "c", "b"] and names("nom") == ["a", "b", "c", "d"]
    # mêmes formules que la fiche : valeurs au niveau demandé = champdata.stat_value, arrondis identiques
    full = champdata.parse_full(_full_fixture())
    full["Yone"]["stats"].update(hp=620, hpperlevel=95, armor=33, armorperlevel=4, attackspeed=0.625, attackspeedperlevel=2.5)
    rows = {r["k"]: r for r in champlist.compare_stats(full["Ahri"], full["Yone"], 11)}
    d_hp = next(d for d in champdata.STAT_DEFS if d[0] == "hp")
    assert rows["hp"]["a"] == champdata.fr_num(champdata.stat_value(full["Ahri"]["stats"], d_hp, 11)) == "1503"
    assert rows["hp"]["b"] == "1454" and rows["hp"]["best"] == "a" and rows["hp"]["pct"] == "3 %"
    assert rows["attackrange"]["best"] == "a" and rows["movespeed"]["best"] == "a"
    assert rows["mp"]["best"] == "" and not rows["mp"]["cmp"]  # ressources différentes (mana / impulsion) : jamais comparées
    assert champlist.level_of("99") == 18 and champlist.level_of("0") == 1 and champlist.level_of("x") == 18 and champlist.level_of(None) == 18
    # la fiche et le comparateur partagent la même source JavaScript des formules, sans la dupliquer
    import pathlib
    tdir = pathlib.Path(lol_public.__file__).parent / "templates" / "lol"
    shared = (tdir / "public_statcalc_js.html").read_text("utf-8")
    assert "0.7025+0.0175*k" in shared
    for name in ("public_champion.html", "public_compare.html"):
        t = (tdir / name).read_text("utf-8")
        assert "0.7025" not in t and "public_statcalc_js.html" in t and "LXCalc" in t, name


def test_champions_list_filters_sort_search_views(client_factory, tmp_path, monkeypatch):
    import time
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed_stats_site(c)
    with client_factory(["lol"]) as c:
        _phase4_setup(c, tmp_path, monkeypatch)
        get = lambda q="": c.get("/public/lol/champions" + q)  # noqa: E731
        t0 = time.perf_counter()
        base = get()
        assert base.status_code == 200 and time.perf_counter() - t0 < 2
        t = base.text
        assert sorted(_cl_visible(t)) == ["ahri", "garen", "mordekaiser", "yone", "zed"] and "<b data-cl-n>5</b>" in t
        assert "Tous les champions" in t and "data-ac-q" in t and 'method="get"' in t and 'name="q"' in t  # recherche sans JavaScript
        assert "Gratuit cette semaine" in t and "Modifié au dernier patch" in t and "Nouveau" in t and "Meilleurs joueurs" in t
        assert PUUID_A not in t and PUUID_C not in t
        # membre masqué : ses parties ne comptent pas, son champion reste « jamais joué »
        assert _re.search(r'data-n="mordekaiser"[^>]*data-g="0"', t) and "Caché" not in t
        # classe, ressource, difficulté, statut : rendu serveur (lignes filtrées marquées hidden), compteur à jour
        assert _cl_visible(get("?classe=Mage").text) == ["ahri"] and _cl_visible(get("?classe=Fighter").text) == ["garen", "yone"]
        assert _cl_visible(get("?ressource=mana").text) == ["ahri"] and _cl_visible(get("?ressource=impulsion").text) == ["yone"]
        assert _cl_visible(get("?ressource=aucune").text) == ["garen"] and len(_cl_visible(get("?ressource=inconnue").text)) == 5
        assert _cl_visible(get("?difficulte=8-10").text) == ["yone"] and _cl_visible(get("?difficulte=1-3").text) == ["garen"]
        assert _cl_visible(get("?difficulte=4-7").text) == ["ahri"]
        assert _cl_visible(get("?filtre=gratuit").text) == ["ahri"] and _cl_visible(get("?filtre=patch").text) == ["ahri", "yone"]
        assert "ahri" in _cl_visible(get("?filtre=joue").text) and "yone" not in _cl_visible(get("?filtre=joue").text)
        assert "ahri" not in _cl_visible(get("?filtre=jamais").text) and "yone" in _cl_visible(get("?filtre=jamais").text)
        r = get("?classe=Fighter&difficulte=1-3")
        assert _cl_visible(r.text) == ["garen"] and "<b data-cl-n>1</b>" in r.text and "Aucun champion ne correspond" in r.text  # message présent mais masqué
        assert 'class="muted cl-none"' in r.text and 'class="muted cl-none on"' in get("?q=zzzz").text
        # recherche insensible aux accents et à la casse, sans JavaScript
        assert _cl_visible(get("?q=%C3%82HRI").text) == ["ahri"] and _cl_visible(get("?q=y+one").text) == ["yone"]
        assert _cl_visible(get("?q=" + "x" * 500).text) == []
        # tri : valeurs validées, valeurs absentes en dernier, sens par défaut puis inversé
        order = lambda q: _re.findall(r'<li data-cl-i data-n="([a-z0-9]*)"', get(q).text)  # noqa: E731
        assert order("?tri=nom") == ["ahri", "garen", "mordekaiser", "yone", "zed"]
        assert order("?tri=pv")[:3] == ["garen", "yone", "ahri"] and order("?tri=pv&ordre=asc")[:3] == ["ahri", "yone", "garen"]
        assert order("?tri=difficulte")[:3] == ["garen", "ahri", "yone"] and order("?tri=parties")[0] == "ahri"
        assert order("?tri=%3Cx%3E") == order("?tri=nom") and "<x>" not in get("?tri=%3Cx%3E&q=%3Cx%3E").text
        # les paramètres sont conservés dans les liens des puces (classe, tri, vue) et la puce active se désactive au clic
        t = get("?classe=Mage&tri=pv&vue=grille&filtre=gratuit").text
        assert 'href="?classe=Tank&amp;filtre=gratuit&amp;tri=pv"' in t and 'href="?filtre=gratuit&amp;tri=pv"' in t
        assert 'href="?classe=Mage&amp;filtre=gratuit&amp;tri=pv&amp;vue=tableau"' in t and 'aria-current="true"' in t
        # vue tableau : colonnes triables, défilement dans son cadre
        r = get("?vue=tableau&tri=pv")
        assert '<table class="cl-t">' in r.text and 'aria-sort="descending"' in r.text and "PV niv. 1" in r.text and "Winrate" in r.text
        assert 'href="?tri=pv&amp;ordre=asc&amp;vue=tableau"' in r.text and "cl-scroll" in r.text and '<ul class="cl-grid"' not in r.text
        assert '<ul class="cl-grid"' in get("?vue=liste").text
        # liens vers la fiche et vers le comparateur
        assert 'href="/public/lol/champion/Yone"' in t or 'href="/public/lol/champion/Yone"' in get().text
        assert "/public/lol/champions/comparer" in get().text


def test_champions_compare_page(client_factory, tmp_path, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed_stats_site(c)
    with client_factory(["lol"]) as c:
        _phase4_setup(c, tmp_path, monkeypatch)
        base = "/public/lol/champions/comparer"
        r = c.get(base)
        assert r.status_code == 200 and 'name="a"' in r.text and 'name="b"' in r.text and "Choisissez deux champions" in r.text
        assert c.get("/public/lol/champions").status_code == 200 and c.get("/public/lol/champion/Ahri").status_code == 200  # routes voisines intactes
        r = c.get(f"{base}?a=Ahri&b=Yone&niveau=11")
        assert r.status_code == 200
        t = r.text
        d_hp = next(d for d in champdata.STAT_DEFS if d[0] == "hp")
        st = champdata.parse_full(_full_fixture())
        assert champdata.fr_num(champdata.stat_value(st["Ahri"]["stats"], d_hp, 11)) in t  # mêmes formules que la fiche
        for needle in ('data-k="hp"', 'data-k="armor"', "class=\"win\"", "Statistiques", "Compétences", "au rang maximal", 'id="cp-data"',
                       "LXCalc", 'href="/public/lol/champion/Ahri"', 'href="/public/lol/champion/Yone"', "Échanger", "Renarde à neuf queues", "Difficulté 5/10",
                       'value="11"'):
            assert needle in t, needle
        assert 'href="?a=Yone&amp;b=Ahri&amp;niveau=11"' in t and t.count("0.7025") == 1
        assert "n'a pas encore été joué" in t  # Yone : aucune partie suivie
        assert PUUID_A not in t and PUUID_B not in t and PUUID_C not in t
        # niveau borné ; nom saisi (accents, casse) accepté
        assert 'value="18"' in c.get(f"{base}?a=ahri&b=yone&niveau=99").text and 'value="1"' in c.get(f"{base}?a=Ahri&b=Yone&niveau=0").text
        assert c.get(f"{base}?a=AHRI&b=Yone").status_code == 200
        # deux champions joués : comparaison communautaire et duel direct (effectif minimal)
        t = c.get(f"{base}?a=Ahri&b=Garen").text
        assert "Récup. 5 s" in t and "Winrate" in t and "CS/min" in t and "Confrontations directes" in t and ("Pas assez de confrontations" in t or "victoire" in t)
        # champion inconnu : 404 sobre, formulaire conservé, aucune injection
        r = c.get(f"{base}?a=Ahri&b=Zzz%3Cscript%3E")
        assert r.status_code == 404 and "Champion inconnu" in r.text and "<script>alert" not in r.text and 'name="b"' in r.text
        assert c.get(f"{base}?a=Mordekaiser&b=Ahri").status_code == 200  # champion Data Dragon sans fiche Riot : message propre
        assert "pas encore chargées" in c.get(f"{base}?a=Mordekaiser&b=Ahri").text
        assert c.get(f"{base}?a={'x' * 5000}").status_code == 404


def test_champion_page_patch_card_and_compare_link_and_patch_links(client_factory, tmp_path, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed_stats_site(c)
    with client_factory(["lol"]) as c:
        _phase4_setup(c, tmp_path, monkeypatch)

        data = {"short": "16.24", "version": "16.24.1", "url": None, "yours": [], "summary": {"champions": {"new": [], "changed": [
            {"key": "103", "name": "Ahri", "stats": ["PV de base 590 → 600", "Armure par niveau 4,2 → 4"], "spells": ["Recharge de Orbe d'illusion 7 → 6"]},
            {"key": "999", "name": "Inconnu", "stats": ["PV 1 → 2"], "spells": []}]}, "items": {"new": [], "changed": []}}}
        monkeypatch.setattr(LolModule, "patch_view", lambda self, now=None, compute=False: _async_value(data))
        monkeypatch.setattr(LolModule, "patch_latest", lambda self: _async_value(data))
        t = c.get("/public/lol/champion/Ahri").text
        assert 'id="patch-champion"' in t and "Statistiques" in t and "Compétences" in t and "Armure par niveau" in t and "Recharge de Orbe" in t
        assert "Tout le patch" in t and "/public/lol/champions/comparer?a=Ahri" in t and "Comparer avec" in t
        p = c.get("/public/lol/patch")
        assert p.status_code == 200 and 'href="/public/lol/champion/Ahri"' in p.text and "Inconnu" in p.text
        assert 'href="/public/lol/champion/Inconnu"' not in p.text  # champion absent de Data Dragon : pas de lien mort


def test_champion_ai_summary_flow(client_factory, tmp_path, monkeypatch):
    from discordiabot.modules.lol import coach, champai
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed_stats_site(c)
    calls: list = []
    with client_factory(["lol"]) as c:
        mod = _champ_ai_setup(c, tmp_path)
        _fake_chat(monkeypatch, calls, text=_champ_ai_text(None) + "Communauté : 24 parties.\n")
        base = "/public/lol/champion/Ahri"
        t = c.get(base).text
        assert 'id="resume-ia"' in t and "Le résumé IA n'est pas activé" in t and "Générer le résumé IA" not in t
        assert c.post(base + "/resume-ia", follow_redirects=False).status_code == 303 and calls == []  # désactivé : aucun appel

        async def cfg(**kw):
            await mod.update_config(**kw)
        c.portal.call(lambda: cfg(**_coach_cfg(ai_max_per_hour=2)))
        for _ in range(3):
            t = c.get(base).text
        assert "Générer le résumé IA" in t and 'action="/public/lol/champion/Ahri/resume-ia"' in t and calls == []  # jamais au GET
        for tab in ("competences", "analyse", "builds"):
            assert 'id="resume-ia"' not in c.get(f"{base}?onglet={tab}").text
        assert c.get(base + "/resume-ia/etat?k=zzz").status_code == 404
        r = c.post(base + "/resume-ia", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].endswith("?onglet=vue#resume-ia")
        t = _wait_coach(c, mod, base)
        assert len(calls) == 1 and "Généré par IA" in t and "modèle gros" in t and "un mage mobile" in t
        system, user = calls[0]
        assert system == champai.SYSTEM and "puuid" not in user.lower() and PUUID_A not in user and PUUID_B not in user
        facts = json.loads(user.split("\n", 1)[1])
        assert facts["champion"] == "Ahri" and facts["communaute"]["parties"] == 24 and "Caché" not in user and "Exampleplayer" not in user and "Keen" not in user
        assert "<script>" not in user and facts["competences"][0]["touche"] == "Passif" and len(facts["competences"]) == 5
        keys = coach_keys(c, mod)
        assert len(keys) == 1 and keys[0].startswith("champ:Ahri:") and PUUID_A not in keys[0]
        # cache : un second POST ne rappelle pas le modèle ; sondage JSON en lecture seule
        c.post(base + "/resume-ia")
        _wait_coach(c, mod, base)
        assert len(calls) == 1
        j = c.get(base + f"/resume-ia/etat?k={keys[0]}")
        assert j.status_code == 200 and j.json()["state"] == "ready" and j.json()["groups"][0]["lb"] == "Identité"
        assert c.get(f"/public/lol/champion/Mordekaiser/resume-ia/etat?k={keys[0]}").status_code == 404  # clé d'un autre champion
        assert len(calls) == 1
        # membre masqué : aucune statistique communautaire dans les faits (effectif 0)
        c.post("/public/lol/champion/Mordekaiser/resume-ia")
        _wait_coach(c, mod, "/public/lol/champion/Mordekaiser")
        mf = json.loads(calls[1][1].split("\n", 1)[1])
        assert "communaute" not in mf and "Caché" not in calls[1][1] and len(calls) == 2
        # limite horaire partagée avec le coach joueur (2 par heure) : plus d'appel
        c.post(base + "/resume-ia")
        assert len(calls) == 2
        assert c.post("/public/lol/champion/Inconnu/resume-ia").status_code == 404
        assert c.post(base + "/resume-ia", headers={"origin": "http://evil.example"}).status_code == 403


def test_champion_ai_invalid_numbers_lines_and_escape(client_factory, tmp_path, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed_stats_site(c)
    calls: list = []
    with client_factory(["lol"]) as c:
        mod = _champ_ai_setup(c, tmp_path)
        base = "/public/lol/champion/Ahri"

        async def cfg(**kw):
            await mod.update_config(**kw)
        c.portal.call(lambda: cfg(**_coach_cfg()))
        # nombre étranger : la ligne fautive est retirée, les autres restent ; consignes recopiées filtrées (<think> : voir ollama.clean_text)
        _fake_chat(monkeypatch, calls, text="Règles strictes : ne rien inventer.\nIdentité : mage mobile.\n"
                   "Kit : 777 dégâts garantis.\nConseils de jeu : patience. Mobilité.\nContre lui : esquivez.\n")
        c.post(base + "/resume-ia")
        t = _wait_coach(c, mod, base)
        assert "mage mobile" in t and "777" not in t and "Règles strictes" not in t and "esquivez" in t
        assert len(calls) == 1
        # tout est faux : deux essais puis message neutre, rien en cache
        c.portal.call(lambda: coach_clear(mod))
        calls.clear()
        _fake_chat(monkeypatch, calls, text="Identité : 777.\nKit : 888.\nContre lui : 999.")
        c.post(base + "/resume-ia")
        t = _wait_coach(c, mod, base)
        assert len(calls) == 2 and "pas pu être vérifié" in t and "777" not in t and coach_keys(c, mod) == []
        # texte HTML : échappé à l'affichage
        calls.clear()
        _fake_chat(monkeypatch, calls, text='Identité : <script>alert(1)</script> mage.\nKit : <img src=x onerror=a()> distance.\nContre lui : esquivez.')
        c.post(base + "/resume-ia")
        t = _wait_coach(c, mod, base)
        assert "<script>alert(1)</script>" not in t and "&lt;script&gt;" in t and "<img src=x" not in t


def test_champion_ai_facts_pure():
    from discordiabot.modules.lol import champai
    c = champdata.parse_full(_full_fixture())["Ahri"]
    rows = [{"win": i % 2 == 0, "k": 5, "d": 2, "a": 7, "cs_min": 6.1, "role": "MIDDLE", "dmg_min": 600, "vision": 20, "vision_min": 0.5,
             "kp": 60, "duration": 1800, "penta": 0, "quadra": 0} for i in range(9)]
    f = champai.build_facts(c, ["Mage"], rows)
    assert "communaute" not in f and f["classes"] == ["Mage"] and f["notes_sur_10"]["magie"] == 8
    f2 = champai.build_facts(c, ["Mage"], rows + [dict(rows[0])])
    assert f2["communaute"]["parties"] == 10 and f2["communaute"]["postes"][0]["poste"]
    assert champai.key_of("Ahri", f) != champai.key_of("Ahri", f2) and champai.KEY_RE.match(champai.key_of("Ahri", f2))


def test_champion_pending_riot_cache_page_and_compare(client_factory, tmp_path, monkeypatch):
    """Phase 6 (c) : cache championFull non chargé -> fiche « en cours » propre (200, sans carte IA), « Comparer avec… » intact."""
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        mod = c.core.modules["lol"]
        dd = mod.dd
        dd.directory, dd.version, dd._loaded = tmp_path / "dd", "", True
        dd.champions = {"103": {"id": "Ahri", "name": "Ahri"}, "777": {"id": "Yone", "name": "Yone"}}
        for k in ("_champfull", "_champdata", "_tipdata"):
            dd.__dict__.pop(k, None)
        c.portal.call(lambda: mod.update_config(**_coach_cfg()))
        r = c.get("/public/lol/champion/Yone")
        t = r.text
        assert r.status_code == 200 and "Données Riot en cours de chargement" in t and 'id="resume-ia"' not in t
        assert 'href="/public/lol/champions/comparer?a=Yone"' in t
        for tab in ("vue", "competences", "statistiques", "builds"):
            assert c.get(f"/public/lol/champion/Yone?onglet={tab}").status_code == 200, tab
        assert c.get("/public/lol/champions/comparer?a=Yone").status_code == 200
        r = c.get("/public/lol/champions/comparer?a=Yone&b=Ahri")
        assert r.status_code == 200 and "pas encore chargées" in r.text
        assert c.post("/public/lol/champion/Yone/resume-ia").status_code == 404  # pas de faits : rien à générer


async def test_tracking_records_prediction_without_any_visit(lol):
    from discordiabot.modules.lol import live
    await _linked(lol, 111, PUUID_A, "Exampleplayer")
    await _rank_member(lol)
    row = (await lol.repo.all())[0]
    assert await lol.repo.pred_rows() == []
    # rangs adverses encore inconnus : pas de prédiction (aucune équipe rouge classée)
    await live.record(lol, row, _live_game(7001, (PUUID_A,)), NOW)
    assert await lol.repo.pred_rows() == []
    await _drain_rank_loader(lol)
    await _foe_ranks(lol, which=(5,))
    calls = len(lol.fake.calls)
    await live.track_prediction(lol.repo, lol.live_cache.games["EUW1_7001"], NOW + 10)
    assert len(lol.fake.calls) == calls  # aucun appel Riot : rangs et snapshots déjà chargés
    rows = await lol.repo.pred_rows()
    assert len(rows) == 1 and rows[0]["game_id"] == "EUW1_7001" and rows[0]["formula"] == "pre-v1"
    assert rows[0]["resolved_at"] is None and 35 <= rows[0]["blue_pct"] <= 65 and rows[0]["blue_pct"] + rows[0]["red_pct"] == 100
    assert PUUID_A not in json.dumps(rows) and "foe-" not in json.dumps(rows)
    first = rows[0]["blue_pct"]
    # mise à jour : un rang adverse de plus, toujours une seule ligne
    await _foe_ranks(lol, tier="PLATINUM", which=(6, 7))
    await live.record(lol, row, _live_game(7001, (PUUID_A,)), NOW + 20)
    rows = await lol.repo.pred_rows()
    assert len(rows) == 1 and rows[0]["blue_pct"] < first and rows[0]["game_id"] == "EUW1_7001"


async def test_tracking_judges_in_background_then_freezes(lol):
    from discordiabot.modules.lol import live
    await _linked(lol, 111, PUUID_A, "Exampleplayer")
    await _rank_member(lol, tier="EMERALD", div="I")
    row = (await lol.repo.all())[0]
    await _foe_ranks(lol, tier="SILVER", which=(5, 6, 7))
    await live.record(lol, row, _live_game(7001, (PUUID_A,)), NOW)
    r0 = (await lol.repo.pred_rows())[0]
    assert r0["blue_pct"] > 50 and r0["resolved_at"] is None
    # partie terminée enregistrée : le prochain passage du suivi (sans visite) juge ; le favori bleu a gagné
    players = [participant(PUUID_A, 103, "Ahri", 100, True, 1, 5, 1)] + [
        participant(f"z{i}", 1 + i, f"C{i}", 100 if i < 4 else 200, i < 4, 1, 1, 1) for i in range(9)]
    m = logic.trim_match(match("EUW1_7001", end_offset=30, players=players))
    await lol.repo.save_match("EUW1_7001", m, logic.match_end_ts(m["info"]), NOW)
    await live.record(lol, row, None, NOW + 100)
    r = (await lol.repo.pred_rows())[0]
    assert r["winner"] == "blue" and r["correct"] == 1 and r["resolved_at"] == NOW + 100
    # figée : ni un nouveau passage, ni la partie revue ne la modifient ; pas de doublon
    await _foe_ranks(lol, tier="MASTER", which=(5, 6, 7))
    await live.record(lol, row, _live_game(7001, (PUUID_A,)), NOW + 200)
    rows = await lol.repo.pred_rows()
    assert len(rows) == 1 and rows[0]["blue_pct"] == r0["blue_pct"] and rows[0]["correct"] == 1


async def test_tracking_remake_and_even_prediction_not_counted(lol):
    from discordiabot.modules.lol import live, predictions as pr
    for gid, a, b in ((8001, 50, 50), (8002, 60, 40)):
        await lol.repo.pred_upsert(pr.make_record(f"EUW1_{gid}", {"blue": a, "red": b, "known": 4, "total": 10}, [1], [2], NOW))
    even = logic.trim_match(match("EUW1_8001", end_offset=30))
    await lol.repo.save_match("EUW1_8001", even, logic.match_end_ts(even["info"]), NOW)
    players = [participant(PUUID_A, 103, "Ahri", 100, False, 0, 0, 0, gameEndedInEarlySurrender=True)] + [
        participant(f"y{i}", 1 + i, f"C{i}", 100 if i < 4 else 200, False, 0, 0, 0, gameEndedInEarlySurrender=True) for i in range(9)]
    rem = logic.trim_match(match("EUW1_8002", end_offset=30, players=players))
    await lol.repo.save_match("EUW1_8002", rem, logic.match_end_ts(rem["info"]), NOW)
    assert await live.judge_background(lol, NOW + 50, force=True) == 2
    rows = {r["game_id"]: r for r in await lol.repo.pred_rows()}
    assert rows["EUW1_8001"]["correct"] is None and rows["EUW1_8001"]["resolved_at"]
    assert rows["EUW1_8002"]["correct"] is None and rows["EUW1_8002"]["winner"] == "remake"
    acc = pr.accuracy(list(rows.values()))
    assert acc["n"] == 0 and acc["skipped"] == 2 and acc["recorded"] == 2 and acc["pct"] is None
    assert pr.status_line(acc) == "2 prédictions enregistrées, 0 jugée"


async def test_tracking_hidden_member_and_finished_game_get_no_prediction(lol):
    from discordiabot.modules.lol import live
    await _linked(lol, 111, PUUID_A, "Exampleplayer")
    await _rank_member(lol)
    row = (await lol.repo.all())[0]
    await _foe_ranks(lol, which=(5, 6))
    await lol.toggle_private(111)  # seul membre suivi masqué : la partie n'a pas de prédiction
    await live.record(lol, row, _live_game(7001, (PUUID_A,)), NOW)
    assert await lol.repo.pred_rows() == []
    await lol.toggle_private(111)
    # partie déjà terminée en base : jamais de prédiction rétroactive
    m = logic.trim_match(match("EUW1_7001", end_offset=30))
    await lol.repo.save_match("EUW1_7001", m, logic.match_end_ts(m["info"]), NOW)
    await live.record(lol, row, _live_game(7001, (PUUID_A,)), NOW + 60)
    assert await lol.repo.pred_rows() == []


def test_stats_precision_state_and_admin_line(client_factory, monkeypatch):
    monkeypatch.delenv("RIOT_API_KEY", raising=False)
    with client_factory(["lol"]) as c:
        pass
    _seed_stats_site(c, 12)

    async def seed():
        await c.core.db.connect()
        repo = c.core.modules["lol"].repo
        from discordiabot.modules.lol import predictions as pr
        for i in range(2):
            await repo.pred_upsert(pr.make_record(f"EUW1_p{i}", {"blue": 58, "red": 42, "known": 8, "total": 10}, [1], [2], NOW))
        await c.core.db.close()
    asyncio.run(seed())
    with client_factory(["lol"]) as c:
        t = c.get("/public/lol/stats").text
        assert "2</b> prédictions enregistrées, <b>0</b> jugée" in t and "Pas encore de prédiction jugée" in t and "20 parties jugées" in t
        a = c.get("/modules/lol").text
        assert "2 prédictions enregistrées, 0 jugée" in a and "Qualité des textes IA" in a


def test_aiguard_skill_names_keys_and_whitelist():
    from discordiabot.modules.lol import aiguard as g
    f = _ahri_facts()
    assert g.sentence_problems("Q — Orbe d'illusion inflige 40 dégâts.", f) == []          # nom correct, bonne touche
    assert g.sentence_problems("Utilisez Assaut spirituel (R) pour fuir.", f) == []
    bad = g.sentence_problems("Utilisez W — Assaut spirituel pour fuir.", f)               # mauvaise touche
    assert bad and "Assaut spirituel".casefold() in bad[0] and "R" in bad[0]
    assert g.sentence_problems("Gardez Feu de renard (E) pour la fin.", f)                 # mauvaise touche, nom après
    inv = g.sentence_problems("Q — Rafale spirituelle touche tout.", f)                    # nom inventé
    assert inv and "absent des faits" in inv[0]
    assert g.sentence_problems("E — Il charme la cible.", f) == []                         # phrase ordinaire, pas un nom
    assert g.sentence_problems("Employez « Tempête de lames » souvent.", f)                # nom entre guillemets inconnu
    assert g.sentence_problems("Employez « Charme » souvent.", f) == []
    uni = {"Garen", "Assaut de lumière"}
    assert g.sentence_problems("Évitez Garen.", f, uni) and g.sentence_problems("Ahri reste mobile.", f, {"Ahri"}) == []


def test_aiguard_sentence_split_keeps_block_and_drops_copied_instructions():
    from discordiabot.modules.lol import aiguard as g
    f = _ahri_facts()
    text = ("Identité : Une mage mobile. Elle utilise W — Assaut spirituel pour fuir.\n"
            "Kit : R — Assaut spirituel bondit 3 fois. Q — Orbe d'illusion inflige 999 dégâts.\n"
            "Règles strictes : n'utilise que les faits.\n"
            "Conseils : Je dois respecter les règles. Un champion différent par semaine.\n"
            "Contre lui : Attendez Charme (E) avant d'engager.")
    out, removed = g.clean(text, f)
    assert out.splitlines() == ["Identité : Une mage mobile.", "Kit : R — Assaut spirituel bondit 3 fois.",
                                "Contre lui : Attendez Charme (E) avant d'engager."]
    reasons = " | ".join(why for _, why in removed)
    assert "consigne recopiée" in reasons and "formule vague" in reasons and "999" in reasons and len(removed) == 5
    assert "Assaut spirituel" in g.correction(removed) or "assaut spirituel" in g.correction(removed)


async def test_coach_sentence_validation_regenerates_once_with_precise_correction(lol, monkeypatch):
    from discordiabot.modules.lol import coach
    await lol.update_config(**_coach_cfg(ai_temperature=0.9))
    facts = _ahri_facts()
    seen: list = []
    poor = "Identité : Elle utilise W — Assaut spirituel.\nKit : Q — Rafale spirituelle."
    good = "Identité : Une mage mobile.\nKit : R — Assaut spirituel bondit 3 fois.\nConseils : Gardez Charme (E) en réserve."
    _fake_sequence(monkeypatch, [poor, good], seen)
    svc = coach.of(lol)
    assert await svc.generate("champ:Ahri:" + "a" * 24, "champ:Ahri", facts, spec={"min_keep": 2}) == "ok"
    assert len(seen) == 2 and seen[0][0] == 0.2 and seen[1][0] == 0.2          # température basse, config en base inchangée
    assert (await lol.get_config())["ai_temperature"] == 0.9
    assert "Correction" in seen[1][1] and "Assaut spirituel".casefold() in seen[1][1].casefold() and "Rafale spirituelle" in seen[1][1]
    row = await lol.repo.ai_get("champ:Ahri:" + "a" * 24)
    assert row["text"] == good and row["regens"] == 1 and row["removed"] == 0
    q = await lol.repo.ai_quality()
    assert q["n"] == 1 and q["regens"] == 1 and q["clean"] == 0


async def test_coach_keeps_good_sentences_without_regeneration(lol, monkeypatch):
    from discordiabot.modules.lol import coach
    await lol.update_config(**_coach_cfg())
    seen: list = []
    text = ("Identité : Une mage mobile. Elle utilise W — Assaut spirituel pour fuir.\nKit : Q — Orbe d'illusion inflige 40 dégâts.\n"
            "Conseils : Gardez Charme (E) en réserve.")
    _fake_sequence(monkeypatch, [text], seen)
    assert await coach.of(lol).generate("champ:Ahri:" + "b" * 24, "champ:Ahri", _ahri_facts(), spec={"min_keep": 2}) == "ok"
    assert len(seen) == 1                                                    # un bloc n'est pas perdu pour une phrase fausse
    row = await lol.repo.ai_get("champ:Ahri:" + "b" * 24)
    assert row["removed"] == 1 and row["regens"] == 0 and "Assaut spirituel" not in row["text"]
    assert row["text"].splitlines()[0] == "Identité : Une mage mobile."


async def test_coach_too_little_left_twice_gives_neutral_message(lol, monkeypatch):
    from discordiabot.modules.lol import coach
    await lol.update_config(**_coach_cfg())
    seen: list = []
    _fake_sequence(monkeypatch, ["Identité : Une mage.\nKit : Q — Rafale spirituelle.\nConseils : W — Tempête d'âme."], seen)
    assert await coach.of(lol).generate("champ:Ahri:" + "c" * 24, "champ:Ahri", _ahri_facts(), spec={"min_keep": 2}) == "invalid"
    assert len(seen) == 2 and await lol.repo.ai_get("champ:Ahri:" + "c" * 24) is None


def test_champai_facts_label_each_skill_with_key_and_prompt_demands_it():
    from discordiabot.modules.lol import champai, champdata
    c = champdata.parse_full(_full_fixture())["Ahri"]
    f = champai.build_facts(c, ["Mage"], [])
    assert [s["etiquette"].split(" — ")[0] for s in f["competences"]] == ["Passif", "Q", "W", "E", "R"]
    assert f["competences"][1]["etiquette"] == "Q — " + f["competences"][1]["nom"] and f["competences"][0]["touche"] == "Passif"
    assert "touche puis le nom" in champai.SYSTEM and "etiquette" in champai.SYSTEM and "Exemple de style" in champai.SYSTEM
    assert "valeur" in __import__("discordiabot.modules.lol.coach", fromlist=["SYSTEM"]).SYSTEM
    assert champai.universe({"Ahri": c}) >= {"Ahri"}
