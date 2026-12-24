"""Pages web du module Musique & radios : Lecteur, Stations, Bibliothèque, Réglages."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from discordiabot.i18n import _, format_number, lazy_gettext, ngettext
from discordiabot.web.deps import flash, form_bool, redirect, render

from . import icy, library, logic
from .module import MusicError, check_audio_stack

if TYPE_CHECKING:
    from .module import MusicModule

BASE = "/modules/music"
log = logging.getLogger("discordiabot.music")
MAX_FILES_PER_UPLOAD = 50


def build_router(module: "MusicModule") -> APIRouter:
    router = APIRouter()
    core = module.core

    def voice_channels() -> list[dict[str, Any]]:
        return [c for c in core.all_channels() if c["type"] in ("voice", "stage_voice")]

    def back(tab: str):
        return redirect(f"{BASE}#{tab}")

    @router.get("")
    async def index(request: Request):
        stations = await module.repo.list()
        cfg = await module.get_config()
        tracks = await module.repo.list_tracks()
        for t in tracks:
            t["length"] = library.format_length(t["duration"])
            t["size_mb"] = format_number(round(t["size"] / 1048576, 1))
        playlists = await module.repo.list_playlists()
        for p in playlists:
            p["tracks"] = await module.repo.playlist_tracks(p["id"])
        return render(
            request, "music/index.html",
            module=module, enabled=await module.is_enabled(), cfg=cfg, connected=core.connected,
            state=module.state_dict(), stations=stations, groups=logic.group_by_category(stations),
            active_groups=logic.group_by_category([s for s in stations if s["enabled"]]),
            categories=logic.CATEGORIES, voice_channels=voice_channels(), channels=core.text_channels(),
            roles=core.roles(), audio_problem=check_audio_stack(), tracks=tracks, playlists=playlists,
            history=await module.repo.list_history(), loop_labels=logic.LOOP_LABELS,
            free_url_modes=logic.FREE_URL_MODES, extensions=library.ALLOWED_EXTENSIONS,
        )

    @router.get("/state")
    async def state():
        return JSONResponse(module.state_dict())

    # --- lecteur ---------------------------------------------------------------------------------
    @router.post("/play")
    async def play(request: Request):
        form = await request.form()
        try:
            track = await module.web_play(form.get("channel_id"), form.get("station_id"))
        except MusicError as exc:
            flash(request, str(exc), "error")
            return back("lecteur")
        except Exception:
            log.exception("Lancement depuis le web")
            flash(request, _("Lancement de la radio impossible."), "error")
            return back("lecteur")
        await core.db.audit("music_play", track.title)
        flash(request, _("Radio lancée : %(title)s.", title=track.title))
        return back("lecteur")

    @router.post("/play-url")
    async def play_url(request: Request):
        form = await request.form()
        try:
            track = await module.web_play_url(form.get("channel_id"), form.get("url"))
        except MusicError as exc:
            flash(request, str(exc), "error")
            return back("lecteur")
        except Exception:
            log.exception("Lien libre depuis le web")
            flash(request, _("Lecture du lien impossible."), "error")
            return back("lecteur")
        await core.db.audit("music_play_url", track.url_flux)
        flash(request, _("Lien lancé : %(title)s.", title=track.title))
        return back("lecteur")

    @router.post("/history/{entry_id}/save")
    async def save_history(request: Request, entry_id: int):
        entry = await module.repo.get_history(entry_id)
        if not entry:
            flash(request, _("Lien introuvable dans l'historique."), "error")
            return back("lecteur")
        try:
            data = logic.validate_station(entry["title"] or entry["url"], logic.DEFAULT_CATEGORY, entry["url"])
        except logic.ValidationError as exc:
            flash(request, str(exc), "error")
            return back("lecteur")
        await module.repo.add(data)
        await core.db.audit("music_station_add", f"historique {data['name']}")
        flash(request, _("Station ajoutée : %(name)s (catégorie %(cat)s).", name=data["name"],
                      cat=logic.DEFAULT_CATEGORY))
        return back("lecteur")

    @router.post("/stop")
    async def stop(request: Request):
        if module.state is None:
            flash(request, _("Aucune lecture en cours."), "info")
            return back("lecteur")
        try:
            await module.stop(reason=lazy_gettext("arrêtée depuis le tableau de bord"))
        except Exception:
            log.exception("Arrêt depuis le web")
            flash(request, _("Arrêt de la lecture impossible."), "error")
            return back("lecteur")
        await core.db.audit("music_stop", "")
        flash(request, _("Lecture arrêtée."))
        return back("lecteur")

    @router.post("/volume")
    async def volume(request: Request):
        form = await request.form()
        try:
            vol = await module.set_volume(form.get("volume"))
        except MusicError as exc:
            flash(request, str(exc), "error")
            return back("lecteur")
        flash(request, _("Volume réglé à %(vol)s %%.", vol=vol))
        return back("lecteur")

    # --- file d'attente --------------------------------------------------------------------------
    @router.post("/queue/{action}")
    async def queue_action(request: Request, action: str):
        form = await request.form()
        try:
            if action == "next":
                nxt = await module.skip()
                msg = (_("Titre suivant : %(label)s.", label=nxt.label) if nxt
                       else _("Fin de la file d'attente."))
            elif action == "pause":
                msg = _("Lecture en pause.") if await module.set_paused(None) else _("Lecture reprise.")
            elif action == "loop":
                mode = await module.set_loop(str(form.get("mode") or "") or None)
                msg = f"{logic.LOOP_LABELS[mode]}."
            elif action == "shuffle":
                n = await module.shuffle()
                msg = ngettext("%(n)s titre à venir mélangé.", "%(n)s titres à venir mélangés.", n)
            elif action == "clear":
                n = await module.clear_upcoming()
                msg = ngettext("%(n)s titre retiré de la file.", "%(n)s titres retirés de la file.", n)
            elif action == "remove":
                item = await module.remove_from_queue(logic.parse_int(form.get("pos"), -1, -1, 10_000))
                msg = _("Retiré de la file : %(label)s.", label=item.label)
            elif action == "move":
                await module.move_in_queue(logic.parse_int(form.get("pos"), -1, -1, 10_000),
                                           "up" if form.get("dir") == "up" else "down")
                return back("lecteur")
            else:
                raise MusicError(_("Action inconnue."))
        except MusicError as exc:
            flash(request, str(exc), "error")
            return back("lecteur")
        flash(request, msg)
        return back("lecteur")

    # --- stations --------------------------------------------------------------------------------
    def station_form(form: Any) -> dict[str, str]:
        return logic.validate_station(form.get("name"), form.get("category"), form.get("stream_url"),
                                      form.get("homepage"), form.get("logo_url"))

    @router.post("/stations/add")
    async def add_station(request: Request):
        form = await request.form()
        try:
            data = station_form(form)
        except logic.ValidationError as exc:
            flash(request, str(exc), "error")
            return back("stations")
        sid = await module.repo.add(data)
        await core.db.audit("music_station_add", f"{sid} {data['name']}")
        flash(request, _("Station ajoutée : %(name)s.", name=data["name"]))
        return back("stations")

    @router.post("/stations/{station_id}")
    async def edit_station(request: Request, station_id: int):
        if not await module.repo.get(station_id):
            flash(request, _("Station introuvable."), "error")
            return back("stations")
        form = await request.form()
        try:
            data = station_form(form)
        except logic.ValidationError as exc:
            flash(request, str(exc), "error")
            return back(f"station-{station_id}")
        await module.repo.update(station_id, data)
        await core.db.audit("music_station_edit", f"{station_id} {data['name']}")
        flash(request, _("Station enregistrée : %(name)s.", name=data["name"]))
        return back(f"station-{station_id}")

    @router.post("/stations/{station_id}/toggle")
    async def toggle_station(request: Request, station_id: int):
        st = await module.repo.get(station_id)
        if not st:
            flash(request, _("Station introuvable."), "error")
            return back("stations")
        await module.repo.set_enabled(station_id, not st["enabled"])
        flash(request, _("%(name)s désactivée.", name=st["name"]) if st["enabled"]
              else _("%(name)s activée.", name=st["name"]))
        return back("stations")

    @router.post("/stations/{station_id}/move")
    async def move_station(request: Request, station_id: int):
        form = await request.form()
        await module.repo.move(station_id, "up" if form.get("dir") == "up" else "down")
        return back(f"station-{station_id}")

    @router.post("/stations/{station_id}/delete")
    async def delete_station(request: Request, station_id: int):
        st = await module.repo.get(station_id)
        if not st:
            flash(request, _("Station introuvable."), "error")
            return back("stations")
        await module.repo.delete(station_id)
        await core.db.audit("music_station_delete", f"{station_id} {st['name']}")
        flash(request, _("Station supprimée : %(name)s.", name=st["name"]))
        return back("stations")

    @router.post("/stations/{station_id}/test")
    async def test_station(request: Request, station_id: int):
        st = await module.repo.get(station_id)
        if not st:
            flash(request, _("Station introuvable."), "error")
            return back("stations")
        res = await icy.probe_stream(st["stream_url"])
        parts = [f"HTTP {res['status']}" if res["status"] else None, res["content_type"] or None,
                 f"« {res['title']} »" if res.get("title") else None]
        detail = " · ".join(p for p in parts if p)
        if res["ok"]:
            flash(request, _("%(name)s : flux joignable (%(detail)s).", name=st["name"], detail=detail))
        else:
            flash(request, _("%(name)s : flux injoignable (%(detail)s).", name=st["name"],
                          detail=res["error"] or detail), "error")
        return back(f"station-{station_id}")

    # --- bibliothèque ----------------------------------------------------------------------------
    @router.post("/library/upload")
    async def upload(request: Request):
        cfg = await module.get_config()
        max_mb = logic.parse_int(cfg.get("max_upload_mb"), 50, 1, 2048)
        declared = logic.parse_int(request.headers.get("content-length"), 0, 0, 10**12)
        if declared > (max_mb * MAX_FILES_PER_UPLOAD + 1) * 1024 * 1024:
            flash(request, _("Envoi trop volumineux (maximum %(mb)s Mo par fichier).", mb=max_mb), "error")
            return back("bibliotheque")
        form = await request.form(max_files=MAX_FILES_PER_UPLOAD)
        files = [f for f in form.getlist("files") if hasattr(f, "filename") and f.filename]
        if not files:
            flash(request, _("Aucun fichier reçu."), "error")
            return back("bibliotheque")
        added, errors = [], []
        for f in files:
            name = library.safe_display_name(f.filename)
            try:
                row = await module.import_upload(f.filename, f.file)
                added.append(row["title"])
            except library.LibraryError as exc:
                errors.append(_("%(name)s : %(err)s", name=name, err=exc))
            except Exception:
                log.exception("Import de %s", name)
                errors.append(_("%(name)s : erreur inattendue", name=name))
            finally:
                await f.close()
        if added:
            await core.db.audit("music_upload", ", ".join(added)[:500])
            flash(request, ngettext("%(n)s titre ajouté à la bibliothèque.", "%(n)s titres ajoutés à la bibliothèque.",
                           len(added)))
        for e in errors[:10]:
            flash(request, e, "error")
        return back("bibliotheque")

    @router.get("/library/{track_id}/cover")
    async def cover(track_id: int):
        row = await module.repo.get_track(track_id)
        path = module.cover_path(row) if row else None
        if path is None:
            raise HTTPException(status_code=404)
        return FileResponse(path, headers={"Cache-Control": "private, max-age=86400"})

    @router.post("/library/play")
    async def play_library(request: Request):
        form = await request.form()
        ref = str(form.get("ref") or "")
        try:
            action, n = await module.web_play_library(form.get("channel_id"), ref, replace=form_bool(form, "replace"))
        except MusicError as exc:
            flash(request, str(exc), "error")
            return back("bibliotheque")
        await core.db.audit("music_library_play", ref)
        flash(request, ngettext("%(n)s titre ajouté à la file.", "%(n)s titres ajoutés à la file.", n)
              if action == "added" else
              ngettext("Lecture lancée (%(n)s titre dans la file).", "Lecture lancée (%(n)s titres dans la file).", n))
        return back("lecteur" if action == "started" else "bibliotheque")

    @router.post("/library/{track_id}")
    async def edit_track(request: Request, track_id: int):
        row = await module.repo.get_track(track_id)
        if not row:
            flash(request, _("Titre introuvable."), "error")
            return back("bibliotheque")
        form = await request.form()
        title = logic.clean_text(form.get("title"), 200) or row["title"]
        await module.repo.update_track(track_id, title, logic.clean_text(form.get("artist"), 200),
                                       logic.clean_text(form.get("album"), 200))
        flash(request, _("Titre enregistré : %(title)s.", title=title))
        return back("bibliotheque")

    @router.post("/library/{track_id}/delete")
    async def delete_track(request: Request, track_id: int):
        row = await module.delete_track(track_id)
        if row is None:
            flash(request, _("Titre introuvable."), "error")
            return back("bibliotheque")
        await core.db.audit("music_track_delete", f"{track_id} {row['title']}")
        flash(request, _("Titre supprimé : %(title)s.", title=row["title"]))
        return back("bibliotheque")

    @router.post("/library/{track_id}/to-playlist")
    async def to_playlist(request: Request, track_id: int):
        form = await request.form()
        row = await module.repo.get_track(track_id)
        pl = await module.repo.get_playlist(form.get("playlist_id"))
        if not row or not pl:
            flash(request, _("Titre ou liste introuvable."), "error")
            return back("bibliotheque")
        await module.repo.add_to_playlist(pl["id"], track_id)
        flash(request, _("%(title)s ajouté à « %(name)s ».", title=row["title"], name=pl["name"]))
        return back("bibliotheque")

    # --- listes de lecture ---------------------------------------------------------------------------
    @router.post("/playlists/create")
    async def create_playlist(request: Request):
        form = await request.form()
        name = logic.clean_text(form.get("name"), 80)
        if not name:
            flash(request, _("Donnez un nom à la liste de lecture."), "error")
            return back("bibliotheque")
        await module.repo.create_playlist(name)
        flash(request, _("Liste créée : %(name)s.", name=name))
        return back("bibliotheque")

    @router.post("/playlists/{playlist_id}/rename")
    async def rename_playlist(request: Request, playlist_id: int):
        form = await request.form()
        name = logic.clean_text(form.get("name"), 80)
        if not name or not await module.repo.get_playlist(playlist_id):
            flash(request, _("Nom invalide ou liste introuvable."), "error")
            return back("bibliotheque")
        await module.repo.rename_playlist(playlist_id, name)
        flash(request, _("Liste renommée : %(name)s.", name=name))
        return back("bibliotheque")

    @router.post("/playlists/{playlist_id}/delete")
    async def delete_playlist(request: Request, playlist_id: int):
        pl = await module.repo.get_playlist(playlist_id)
        if not pl:
            flash(request, _("Liste introuvable."), "error")
            return back("bibliotheque")
        await module.repo.delete_playlist(playlist_id)
        flash(request, _("Liste supprimée : %(name)s (les titres restent dans la bibliothèque).", name=pl["name"]))
        return back("bibliotheque")

    @router.post("/playlists/items/{item_id}/remove")
    async def remove_item(request: Request, item_id: int):
        await module.repo.remove_playlist_item(item_id)
        flash(request, _("Titre retiré de la liste."))
        return back("bibliotheque")

    @router.post("/playlists/items/{item_id}/move")
    async def move_item(request: Request, item_id: int):
        form = await request.form()
        await module.repo.move_playlist_item(item_id, "up" if form.get("dir") == "up" else "down")
        return back("bibliotheque")

    # --- réglages --------------------------------------------------------------------------------
    @router.post("/settings")
    async def save_settings(request: Request):
        form = await request.form()

        def ident(key: str) -> str:
            v = str(form.get(key) or "").strip()
            return v if v.isdigit() else ""

        free = str(form.get("free_urls") or "dj")
        cfg = await module.update_config(
            dj_role_id=ident("dj_role_id"),
            dj_only=form_bool(form, "dj_only"),
            free_urls=free if free in logic.FREE_URL_MODES else "dj",
            leave_after=logic.parse_int(form.get("leave_after"), 2, 0, 120),
            default_volume=logic.clamp_volume(form.get("default_volume"), 50),
            always_on=form_bool(form, "always_on"),
            always_on_channel_id=ident("always_on_channel_id"),
            always_on_station_id=ident("always_on_station_id"),
            announce_channel_id=ident("announce_channel_id"),
            icy_enabled=form_bool(form, "icy_enabled"),
            icy_interval=logic.parse_int(form.get("icy_interval"), 30, 10, 600),
            max_upload_mb=logic.parse_int(form.get("max_upload_mb"), 50, 1, 2048),
        )
        await core.db.audit("music_settings", "réglages")
        if cfg["always_on"] and not cfg["always_on_channel_id"]:
            flash(request, _("Réglages enregistrés. Choisissez un salon pour activer le mode 24/7."), "info")
        elif cfg["always_on"] and core.connected and await module.is_enabled() and module.state is None:
            err = await module.start_always_on()
            flash(request, _("Réglages enregistrés, mais le mode 24/7 n'a pas démarré : %(err)s", err=err) if err
                  else _("Réglages enregistrés, mode 24/7 démarré."), "error" if err else "ok")
        else:
            flash(request, _("Réglages enregistrés."))
        return back("reglages")

    return router
