"""Client Ollama asynchrone (aiohttp) pour le coach IA.

- Seul le serveur configuré (``ollama_url``) est joint ; aucune autre destination, aucune redirection suivie.
- Jamais d'exception vers l'appelant : tout renvoie un ``Result`` dont ``status`` dit ce qui s'est passé.
- Modèle principal, puis modèle de secours si le principal échoue ou dépasse le délai.
- Le mode « réflexion » est désactivé (``think: false``) et les balises ``<think>`` éventuelles sont retirées.
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import re
import socket
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import aiohttp
from discordiabot.i18n import _, lazy_gettext

DEFAULTS: dict[str, Any] = {
    "ai_enabled": False,
    "ollama_url": "",
    "ollama_model": "qwen3:30b-a3b-instruct-2507-q4_K_M",
    "ollama_fallback_model": "gemma4:e4b",
    "ai_timeout_s": 90,
    "ai_cache_hours": 6,
    "ai_max_per_hour": 20,
    "ai_max_tokens": 600,
    "ai_temperature": 0.3,
}
TIMEOUT_RANGE = (5, 300)
MODEL_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@-]{0,79}$")
_LABEL = re.compile(r"^(?!-)[A-Za-z0-9_-]{1,63}(?<!-)$")
MAX_BODY = 2_000_000
_THINK = re.compile(r"<think(?:ing)?>.*?</think(?:ing)?>", re.S | re.I)
_THINK_OPEN = re.compile(r"<think(?:ing)?>.*\Z", re.S | re.I)
_THINK_CLOSE = re.compile(r"\A.*?</think(?:ing)?>", re.S | re.I)

STATUS_TEXT = {
    "ok": lazy_gettext("Bilan généré."),
    "disabled": lazy_gettext("Le coach IA n'est pas activé."),
    "no_url": lazy_gettext("Aucune adresse de serveur Ollama n'est configurée."),
    "bad_url": lazy_gettext("L'adresse du serveur Ollama est invalide."),
    "unreachable": lazy_gettext("Le serveur Ollama est injoignable."),
    "timeout": lazy_gettext("Le serveur Ollama n'a pas répondu à temps."),
    "bad_response": lazy_gettext("Le serveur Ollama a renvoyé une réponse inutilisable."),
    "empty": lazy_gettext("Le modèle n'a produit aucun texte."),
}


@dataclass
class Result:
    status: str
    text: str = ""
    model: str = ""
    duration_ms: int = 0
    detail: str = ""
    models: tuple[str, ...] = ()


def validate_url(raw: Any) -> tuple[str, str]:
    """(adresse normalisée, erreur). Vide + erreur vide = non configurée. http/https seulement, sans identifiants,
    sans chemin ni paramètres ; un hôte donné par adresse IP doit être privé (jamais une adresse publique, jamais
    link-local) ; un nom est accepté s'il est syntaxiquement valide (la résolution est vérifiée à l'appel : toutes les adresses doivent être privées)."""
    s = str(raw or "").strip()
    if not s:
        return "", ""
    if len(s) > 200 or any(ord(c) < 33 or ord(c) == 127 for c in s):
        return "", _("Adresse invalide.")
    try:
        u = urlsplit(s)
        port = u.port
    except ValueError:
        return "", _("Adresse invalide.")
    if u.scheme not in ("http", "https"):
        return "", _("Seuls http:// et https:// sont acceptés.")
    if u.username is not None or u.password is not None or "@" in u.netloc:
        return "", _("Pas d'identifiants dans l'adresse.")
    if u.query or u.fragment or u.path not in ("", "/"):
        return "", _("L'adresse doit se limiter à l'hôte et au port.")
    host = (u.hostname or "").strip(".").lower()
    if not host:
        return "", _("Hôte manquant.")
    if port is not None and not 1 <= port <= 65535:
        return "", _("Port invalide.")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        if len(host) > 253 or not all(_LABEL.match(p) for p in host.split(".")):
            return "", _("Nom d'hôte invalide.")
    else:
        if ip.is_global or ip.is_multicast or ip.is_unspecified or ip.is_link_local:
            return "", _("Seule une adresse privée est acceptée.")
    netloc = f"[{host}]" if ":" in host else host
    return f"{u.scheme}://{netloc}" + (f":{port}" if port else ""), ""


def clean_text(raw: str) -> str:
    """Retire les balises de réflexion (fermées, ouvertes sans fin, ou fermeture orpheline) et les espaces superflus."""
    t = _THINK.sub("", raw or "")
    t = _THINK_OPEN.sub("", t)
    t = _THINK_CLOSE.sub("", t) if re.search(r"</think(?:ing)?>", t, re.I) else t
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def settings(cfg: dict[str, Any]) -> dict[str, Any]:
    """Réglages normalisés (bornes appliquées) à partir de la configuration du module."""
    def num(key: str, lo: float, hi: float, kind: type = int) -> Any:
        try:
            v = kind(cfg.get(key, DEFAULTS[key]))
        except (TypeError, ValueError):
            v = kind(DEFAULTS[key])
        return max(lo, min(hi, v))
    url, err = validate_url(cfg.get("ollama_url"))
    return {"enabled": bool(cfg.get("ai_enabled")), "url": url, "url_error": err,
            "model": str(cfg.get("ollama_model") or "").strip(), "fallback": str(cfg.get("ollama_fallback_model") or "").strip(),
            "timeout": num("ai_timeout_s", *TIMEOUT_RANGE), "cache_hours": num("ai_cache_hours", 1, 168),
            "max_per_hour": num("ai_max_per_hour", 1, 500), "max_tokens": num("ai_max_tokens", 100, 2000),
            "temperature": num("ai_temperature", 0.0, 1.0, float)}


async def _read(resp: aiohttp.ClientResponse) -> bytes:
    buf = bytearray()
    async for chunk in resp.content.iter_chunked(65536):
        buf += chunk
        if len(buf) > MAX_BODY:
            raise ValueError(_("réponse trop volumineuse"))
    return bytes(buf)


def _forbidden_ip(ip: "ipaddress.IPv4Address | ipaddress.IPv6Address") -> bool:
    """Vrai pour une adresse que le coach ne doit jamais joindre : publique, multicast, non spécifiée, link-local
    (y compris l'IPv4 encapsulée dans une IPv6 « ::ffff:a.b.c.d »)."""
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    return ip.is_global or ip.is_multicast or ip.is_unspecified or ip.is_link_local


async def _resolves(url: str) -> bool:
    """Vrai si l'hôte se résout ET que toutes ses adresses sont acceptables (privées/boucle locale). Un nom qui pointe
    vers une adresse publique, link-local ou multicast est refusé comme une IP littérale."""
    host = urlsplit(url).hostname or ""
    try:
        return not _forbidden_ip(ipaddress.ip_address(host))
    except ValueError:
        pass
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError:
        return False
    addrs = {i[4][0].split("%")[0] for i in infos}
    if not addrs:
        return False
    try:
        return not any(_forbidden_ip(ipaddress.ip_address(a)) for a in addrs)
    except ValueError:
        return False


async def _request(method: str, url: str, path: str, timeout: float, body: dict[str, Any] | None = None) -> tuple[str, Any]:
    """(statut, JSON). Statuts : ok, unreachable, timeout, bad_response. Aucune redirection, aucun proxy d'environnement."""
    try:
        if not await asyncio.wait_for(_resolves(url), min(timeout, 10)):
            return "unreachable", None
        to = aiohttp.ClientTimeout(total=timeout, connect=min(5.0, timeout))
        async with aiohttp.ClientSession(timeout=to, trust_env=False) as sess:
            async def go() -> tuple[str, Any]:
                async with sess.request(method, url + path, json=body, allow_redirects=False) as resp:
                    raw = await _read(resp)
                    if resp.status != 200:
                        return "bad_response", resp.status
                    try:
                        return "ok", json.loads(raw.decode("utf-8", "replace"))
                    except ValueError:
                        return "bad_response", None
            return await asyncio.wait_for(go(), timeout + 2)
    except (asyncio.TimeoutError, TimeoutError):
        return "timeout", None
    except (aiohttp.ClientError, OSError, ValueError):
        return "unreachable", None
    except Exception:  # noqa: BLE001 — le client ne lève jamais vers l'appelant
        return "bad_response", None


async def tags(url_raw: Any, timeout: float = 8.0) -> Result:
    """Lecture seule : GET /api/tags, liste des modèles installés."""
    url, err = validate_url(url_raw)
    if err:
        return Result("bad_url", detail=err)
    if not url:
        return Result("no_url")
    st, data = await _request("GET", url, "/api/tags", timeout)
    if st != "ok":
        return Result(st, detail=f"HTTP {data}" if isinstance(data, int) else "")
    names = tuple(str(m.get("name") or m.get("model")) for m in (data or {}).get("models", []) if isinstance(m, dict)
                  and (m.get("name") or m.get("model")))
    return Result("ok", models=names)


async def _chat_one(url: str, model: str, system: str, user: str, s: dict[str, Any]) -> Result:
    body = {"model": model, "stream": False, "think": False,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "options": {"temperature": s["temperature"], "num_predict": s["max_tokens"]}}
    import time
    t0 = time.monotonic()
    st, data = await _request("POST", url, "/api/chat", s["timeout"], body)
    ms = int((time.monotonic() - t0) * 1000)
    if st != "ok":
        return Result(st, model=model, duration_ms=ms, detail=f"HTTP {data}" if isinstance(data, int) else "")
    msg = (data or {}).get("message") if isinstance(data, dict) else None
    content = msg.get("content") if isinstance(msg, dict) else None
    if not isinstance(content, str):
        return Result("bad_response", model=model, duration_ms=ms)
    text = clean_text(content)
    return Result("ok" if text else "empty", text=text, model=model, duration_ms=ms)


async def chat(cfg: dict[str, Any], system: str, user: str) -> Result:
    """Une demande de bilan : modèle principal, puis modèle de secours si échec ou délai dépassé. Ne lève jamais."""
    try:
        s = settings(cfg)
        if not s["enabled"]:
            return Result("disabled")
        if s["url_error"]:
            return Result("bad_url", detail=s["url_error"])
        if not s["url"]:
            return Result("no_url")
        models = [m for m in (s["model"], s["fallback"]) if m and MODEL_OK.match(m)]
        models = list(dict.fromkeys(models))
        if not models:
            return Result("bad_response", detail=_("aucun modèle configuré"))
        last = Result("unreachable")
        for model in models:
            last = await _chat_one(s["url"], model, system, user, s)
            if last.status == "ok":
                return last
        return last
    except Exception:  # noqa: BLE001
        return Result("bad_response")
