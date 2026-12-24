"""Sources de lecture enfichables : chaque source transforme une requête en piste jouable (Track).

Sources livrées : ``radio`` (stations préréglées), ``url`` (lien de flux libre, vérifié anti-SSRF) et
``file`` (bibliothèque musicale : fichiers envoyés depuis le tableau de bord). Pour en ajouter une,
dériver de Source et l'enregistrer dans build_sources().
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

from discordiabot.i18n import _

from . import library, logic, netguard


class SourceError(Exception):
    """La requête ne correspond à rien de jouable (message affichable)."""


@dataclass(eq=False)
class Track:
    title: str
    url_flux: str
    artwork: str | None = None
    source: str = "radio"
    station_id: int | None = None
    category: str | None = None
    homepage: str | None = None
    #: métadonnées ICY à interroger (flux réseau uniquement)
    icy: bool = True
    track_id: int | None = None
    artist: str | None = None
    album: str | None = None
    duration: float | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def is_live(self) -> bool:
        return self.source in ("radio", "url")

    @property
    def label(self) -> str:
        return f"{self.artist} – {self.title}" if self.artist else self.title


class Source(ABC):
    #: identifiant court (radio, url, file…)
    name: str = ""
    #: libellé affiché
    label: str = ""

    @abstractmethod
    async def resolve(self, query: str) -> Track:
        """Transforme une requête (id, nom, lien…) en piste. Lève SourceError sinon."""


Lookup = Callable[[str], Awaitable[dict[str, Any] | None]]


class RadioSource(Source):
    """Stations de la table music_stations, par id ou par nom."""

    name = "radio"
    label = "Radio"  # i18n: ok (identifiant interne)

    def __init__(self, lookup: Lookup):
        self.lookup = lookup

    @staticmethod
    def from_station(st: dict[str, Any]) -> Track:
        return Track(title=st["name"], url_flux=st["stream_url"], artwork=st.get("logo_url") or None,
                     source="radio", station_id=int(st["id"]) if st.get("id") is not None else None,
                     category=st.get("category"), homepage=st.get("homepage") or None)

    async def resolve(self, query: str) -> Track:
        q = str(query or "").strip()
        if not q:
            raise SourceError(_("Indique une station."))
        st = await self.lookup(q)
        if st is None:
            if logic.is_http_url(q):
                raise SourceError(_("Pour un lien de flux, utilise /radio url."))
            raise SourceError(_("Station introuvable : %(q)s", q=q[:80]))
        if not st.get("enabled", 1):
            raise SourceError(_("La station %(name)s est désactivée.", name=st["name"]))
        return self.from_station(st)


class UrlSource(Source):
    """Lien de flux libre : vérifié (anti-SSRF, type audio, listes m3u/pls, redirections bornées)."""

    name = "url"
    label = "Lien libre"  # i18n: ok (identifiant interne)

    def __init__(self, resolver: Callable[[str], Awaitable[netguard.ResolvedStream]] = netguard.resolve_stream):
        self.resolver = resolver

    async def resolve(self, query: str) -> Track:
        try:
            stream = await self.resolver(str(query or "").strip())
        except netguard.UnsafeUrl as exc:
            raise SourceError(str(exc)) from None
        return Track(title=netguard.describe(stream), url_flux=stream.url, source="url",
                     category=_("Lien libre"), extra={"original": str(query).strip(), "hls": stream.hls})


class FileSource(Source):
    """Bibliothèque musicale : titres de la table music_tracks, fichiers dans data/music/."""

    name = "file"
    label = "Bibliothèque"  # i18n: ok (identifiant interne)

    def __init__(self, folder: Path, lookup: Lookup):
        self.folder = Path(folder)
        self.lookup = lookup

    def track_from_row(self, row: dict[str, Any]) -> Track:
        try:
            path = library.resolve_in(self.folder, row["filename"])
        except library.LibraryError:
            raise SourceError(_("Fichier de la bibliothèque invalide.")) from None
        if not path.is_file():
            raise SourceError(_("Fichier manquant sur le disque : %(name)s", name=row.get("title") or row["original_name"]))
        return Track(title=row.get("title") or row.get("original_name") or _("Sans titre"), url_flux=str(path),
                     source="file", icy=False, track_id=int(row["id"]), artist=row.get("artist") or None,
                     album=row.get("album") or None, duration=row.get("duration"),
                     artwork=f"/modules/music/library/{row['id']}/cover" if row.get("cover") else None)

    async def resolve(self, query: str) -> Track:
        q = str(query or "").strip()
        ref = logic.parse_library_ref(q)
        key = str(ref[1]) if ref and ref[0] == "track" else q
        if not key:
            raise SourceError(_("Indique un titre."))
        row = await self.lookup(key)
        if row is None:
            raise SourceError(_("Titre introuvable dans la bibliothèque : %(q)s", q=q[:80]))
        return self.track_from_row(row)


def build_sources(station_lookup: Lookup, track_lookup: Lookup, music_dir: Path,
                  url_resolver: Callable[[str], Awaitable[netguard.ResolvedStream]] | None = None) -> dict[str, Source]:
    sources: list[Source] = [RadioSource(station_lookup), UrlSource(url_resolver or netguard.resolve_stream),
                             FileSource(music_dir, track_lookup)]
    return {s.name: s for s in sources}
