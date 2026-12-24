"""Captures d'écran du site de documentation : démo hors-ligne + serveur Discord FICTIF en mémoire.

    PYTHONPATH=. python scripts/docs_screenshots.py --lang fr --out ../docs-site/fr/assets/screens [--only stats,levels]

Outil de documentation uniquement (demande ``playwright`` et ``pillow``, absents de requirements.txt). Rien n'est lu dans
``platform/data/``, aucun jeton n'est utilisé, aucune requête ne sort : le processus et le navigateur
refusent tout ce qui n'est pas la démo (127.0.0.1).
Tous les noms, messages et chiffres visibles sur les captures sont inventés.
"""
from __future__ import annotations

import argparse
import asyncio
import glob
import html
import io
import os
import socket
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from discordiabot.demo import BASE_ID, DEMO_PASSWORD, DEMO_TEXT as TEXT, NAMES, uid  # noqa: E402

COLORS = ["#6b97ff", "#2dd4bf", "#f59e0b", "#ef6f6c", "#34d399", "#22a3ee", "#e879a6", "#94a3b8"]

#: nom du fichier -> (adresse, onglet, sélecteur à amener en haut de l'écran)
SHOTS: dict[str, tuple[str, str, str]] = {
    "home": ("/", "", ""),
    "setup": ("/setup", "", ""),
    "extensions": ("/extensions", "", ""),
    "stats": ("/modules/stats", "", ""),
    "stats-rankings": ("/modules/stats", "classements", ""),
    "levels": ("/modules/levels", "", ""),
    "levels-ranking": ("/modules/levels", "classement", ""),
    "levels-card": ("/modules/levels", "recompenses", ""),
    "economy": ("/modules/economy", "", ""),
    "economy-shop": ("/modules/economy", "boutique", ""),
    "automod": ("/modules/automod", "", ""),
    "automod-dictionaries": ("/modules/automod", "mots", ""),
    "moderation": ("/modules/moderation", "", ""),
    "sessions": ("/modules/sessions", "", ""),
    "tickets": ("/modules/tickets", "ouverts", ""),
    "polls": ("/modules/polls", "", ""),
    "poll-detail": ("/modules/polls/1", "", ""),
    "giveaways": ("/modules/giveaways", "", ""),
    "embeds": ("/modules/embeds/1/edit", "", ""),
    "customcmds": ("/modules/customcmds", "", ""),
    "scheduler": ("/modules/scheduler", "", ""),
    "rolemenus": ("/modules/rolemenus/1", "", ""),
    "alerts": ("/modules/alerts", "", ""),
    "welcome": ("/modules/welcome", "", ""),
    "rules": ("/modules/rules", "", ""),
    "logs": ("/modules/logs", "evenements", ""),
    "music": ("/modules/music", "lecteur", ""),
    "birthdays": ("/modules/birthdays", "calendrier", ""),
    "access": ("/access", "", ""),
    "logins": ("/logins", "", ""),
    "public-community": ("/public", "", ""),
    "public-levels": ("/public/levels", "", ""),
    "lol-admin": ("/modules/lol", "", ""),
    "lol-home": ("/public/lol", "", ""),
    "lol-stats": ("/public/lol/stats", "", ""),
    "lol-players": ("/public/lol/joueurs", "", ""),
    "lol-champions": ("/public/lol/champions", "", ""),
    "lol-league": ("/public/lol/ligue", "", ""),
    "lol-player": ("/public/lol/joueur/{slug}", "", ""),
}


def stay_local() -> None:
    """Refuse toute résolution de nom : le processus ne parle qu'à 127.0.0.1."""
    real = socket.getaddrinfo

    def local(host, *a, **k):
        if host not in ("127.0.0.1", "localhost", None):
            raise socket.gaierror(f"réseau coupé pendant les captures ({host})")
        return real(host, *a, **k)
    socket.getaddrinfo = local


def avatar(url: str) -> bytes:
    """Avatar fictif (initiale sur fond uni) servi à la place des images Discord."""
    from PIL import Image, ImageDraw, ImageFont

    part = url.split("/avatars/")[-1].split("/")[0]
    i = int(part) - BASE_ID - 1 if part.isdigit() else 0
    img = Image.new("RGB", (128, 128), COLORS[i % len(COLORS)])
    letter = NAMES[i][0] if 0 <= i < len(NAMES) else "D"
    ImageDraw.Draw(img).text((64, 64), letter, fill="#101418", anchor="mm", font=ImageFont.load_default(64))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


async def shoot(base: str, out: Path, lang: str, slug: str, only: set[str], theme: str) -> None:
    from PIL import Image
    from playwright.async_api import async_playwright
    exe = sorted(glob.glob(os.path.expanduser("~/.cache/ms-playwright/chromium_headless_shell-*/*/chrome-headless-shell")))
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path=exe[-1] if exe else None)
        ctx = await browser.new_context(viewport={"width": 1360, "height": 850}, device_scale_factor=1.5, color_scheme=theme,
                                        reduced_motion="reduce", locale=lang)

        async def gate(route):
            url = route.request.url
            if url.startswith(base) or url.startswith("data:"):
                await route.continue_()
            elif "/avatars/" in url:
                await route.fulfill(body=avatar(url), content_type="image/png")
            else:
                await route.abort()
        await ctx.route("**/*", gate)
        page = await ctx.new_page()
        await page.goto(f"{base}/login?lang={lang}")
        await page.fill("input[name=password]", DEMO_PASSWORD)
        await page.keyboard.press("Enter")
        await page.wait_for_url(base + "/")
        for name, (path, tab, selector) in SHOTS.items():
            if only and name not in only:
                continue
            resp = await page.goto(base + path.format(slug=slug))
            if tab:
                await page.click(f"[data-tab='{tab}']")
            await page.wait_for_timeout(350)
            if selector:
                await page.locator(selector).first.scroll_into_view_if_needed()
            # une page courte est coupée sous son contenu plutôt que complétée par du vide
            bottom = await page.evaluate("""() => { const m = document.querySelector('main.content'); if (!m) return 850;
                return Math.max(0, ...[...m.children].map(e => e.getBoundingClientRect().bottom)); }""")
            clip = {"x": 0, "y": 0, "width": 1360, "height": min(850, max(560, int(bottom) + 36))}
            shot = Image.open(io.BytesIO(await page.screenshot(clip=clip))).convert("RGB")
            if name not in ("home", "extensions", "public-community", "public-levels") and not name.startswith("lol-"):
                shot = shot.crop((376, 0, *shot.size))  # sans la barre latérale : le contenu reste lisible dans les pages
            shot.save(out / f"{name}.webp", quality=84, method=6)
            print(f"{name}:{resp.status}", end=" ", flush=True)
        await browser.close()


async def main() -> None:
    ap = argparse.ArgumentParser(description=html.unescape(__doc__.splitlines()[0]))
    ap.add_argument("--lang", choices=sorted(TEXT), default="fr")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--only", default="")
    ap.add_argument("--theme", choices=("dark", "light"), default="dark")
    ap.add_argument("--port", type=int, default=18792)
    args = ap.parse_args()
    os.environ["BRAND_NAME"] = "DiscordiaBot"
    stay_local()
    import uvicorn
    from discordiabot import demo
    from discordiabot.modules.lol import web as _lol_web  # noqa: F401  (échoue tôt si le module est absent)
    from discordiabot.web.app import create_app

    with tempfile.TemporaryDirectory(prefix="discordiabot-shots-") as tmp:
        core = await demo.build_core(Path(tmp), port=args.port, dashboard=True, lang=args.lang, avatar_urls=True)
        server = uvicorn.Server(uvicorn.Config(create_app(core), host="127.0.0.1", port=args.port, log_level="warning"))
        task = asyncio.create_task(server.serve())
        while not server.started:
            await asyncio.sleep(0.1)
        args.out.mkdir(parents=True, exist_ok=True)
        try:
            import re
            import urllib.request
            read = lambda u: urllib.request.urlopen(u).read().decode()  # noqa: S310  (adresse locale)
            base = f"http://127.0.0.1:{args.port}"
            players = await asyncio.to_thread(read, base + "/public/lol/joueurs")
            slug = re.search(r"/public/lol/joueur/([\w%.~-]+)", players).group(1)
            await shoot(base, args.out, args.lang, slug, {x for x in args.only.split(",") if x}, args.theme)
        finally:
            server.should_exit = True
            await task
            await core.db.close()


if __name__ == "__main__":
    asyncio.run(main())
