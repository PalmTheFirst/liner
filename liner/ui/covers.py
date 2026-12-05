"""Albumhoezen laden als kleine plaatjes, met een cache op schijf.

Een netwerkschijf of server hoeft zo maar één keer per album gelezen te worden.
"""

import hashlib
import os
import time
import urllib.request
from collections import OrderedDict

from gi.repository import Gdk, GdkPixbuf, Gio, GLib

from ..core import artwork, http, paths
from . import look
from .utils import image_pool, run_async

SIZE = 400
MEMORY = 250           # aantal plaatjes in het geheugen
MISS_TTL = 86400       # na een dag opnieuw proberen als er geen hoes was
CACHE_DIR = paths.cache_dir("covers")


class Covers:
    def __init__(self, app):
        self.app = app
        self._memory = OrderedDict()
        self._looks = OrderedDict()
        self._pending = {}

    def _path(self, album):
        return os.path.join(CACHE_DIR, hashlib.sha1(album["album_key"].encode()).hexdigest())

    def get(self, album, callback):
        """callback(Gdk.Texture) op de GTK-thread, alleen als er een hoes is."""
        key = album["album_key"]
        if key in self._memory:
            self._memory.move_to_end(key)
            callback(self._memory[key])
            return
        if key in self._pending:
            self._pending[key].append(callback)
            return
        self._pending[key] = [callback]

        def work():
            # Het PNG uitpakken gebeurt hier, niet op de GTK-thread: anders hapert het scrollen
            # door het albumraster, omdat elke nieuwe tegel een paar milliseconden kost.
            path = self._load(dict(album))
            return Gdk.Texture.new_from_filename(path) if path else None

        def done(texture):
            callbacks = self._pending.pop(key, [])
            if texture is None:
                return
            self._memory[key] = texture
            while len(self._memory) > MEMORY:
                self._memory.popitem(last=False)
            for cb in callbacks:
                cb(texture)

        run_async(work, on_done=done, on_error=lambda _e: self._pending.pop(key, None), pool=image_pool)

    @staticmethod
    def artist_source(artist):
        """Een artiest (dict uit Library.artists) als bron voor get() en get_look()."""
        return {"album_key": "artist:" + artist["name"].casefold(), "kind": "artist", "name": artist["name"],
                "on_jellyfin": artist.get("on_jellyfin")}

    def forget(self):
        self._memory.clear()
        self._looks.clear()

    def get_look(self, album, callback):
        """callback((wazige texture, accent of None)) op de GTK-thread, als er een hoes is."""
        key = album["album_key"]
        if key in self._looks:
            callback(self._looks[key])
            return
        waiting = self._pending.setdefault("look:" + key, [])
        waiting.append(callback)
        if len(waiting) > 1:
            return

        def work():
            path = self._load(dict(album))
            return look.analyse(path) if path else None

        def done(result):
            callbacks = self._pending.pop("look:" + key, [])
            if result:
                self._looks[key] = result
                for cb in callbacks:
                    cb(result)

        run_async(work, on_done=done, on_error=lambda _e: self._pending.pop("look:" + key, None), pool=image_pool)

    def remote(self, url, callback):
        """Een afbeelding van internet (bijv. een artiestfoto van Deezer) als Gdk.Texture."""
        if not url:
            return
        if url in self._memory:
            callback(self._memory[url])
            return

        def work():
            request = urllib.request.Request(url, headers={"User-Agent": http.user_agent()})
            with urllib.request.urlopen(request, timeout=15) as response:
                return Gdk.Texture.new_from_bytes(GLib.Bytes.new(response.read()))

        def done(texture):
            self._memory[url] = texture
            while len(self._memory) > MEMORY:
                self._memory.popitem(last=False)
            callback(texture)

        run_async(work, on_done=done, on_error=lambda _e: None, pool=image_pool)

    # ---------------------------------------------------------- achtergrond

    def _load(self, album):
        base = self._path(album)
        png, miss = base + ".png", base + ".none"
        if os.path.exists(png):
            return png
        try:
            if time.time() - os.path.getmtime(miss) < MISS_TTL:
                return None
        except OSError:
            pass
        data = self._fetch(album)
        os.makedirs(CACHE_DIR, exist_ok=True)
        if data and self._save_thumbnail(data, png):
            return png
        with open(miss, "w"):
            pass
        return None

    def _fetch(self, album):
        if album.get("kind") == "artist":
            return self._fetch_artist(album)
        if album.get("first_file"):
            data = artwork.local_cover(album["first_file"])
            if data:
                return data
        client = self.app.jellyfin
        if album.get("jellyfin_art") and client:
            try:
                request = urllib.request.Request(client.image_url(album["jellyfin_art"], SIZE),
                                                 headers={"Authorization": client._auth_header()})
                with urllib.request.urlopen(request, timeout=15) as response:
                    return response.read()
            except OSError:
                pass
        if self.app.config.get("online_artwork", True):
            url = artwork.online_url(album)
            if url:
                try:
                    return http.get_bytes(url)
                except OSError:
                    return None
        return None

    def _fetch_artist(self, artist):
        """Foto van een artiest: van Jellyfin, anders van Deezer (de juiste naamgenoot)."""
        client = self.app.jellyfin
        if artist.get("on_jellyfin") and client:
            try:
                request = urllib.request.Request(client.artist_image_url(artist["name"], SIZE),
                                                 headers={"Authorization": client._auth_header()})
                with urllib.request.urlopen(request, timeout=15) as response:
                    return response.read()
            except OSError:
                pass
        if self.app.config.get("online_artwork", True):
            from ..core import discover

            ours = {artwork._norm(a["album"]) for a in self.app.library.artist_albums(artist["name"])}
            hit = discover._deezer_artist(artist["name"], ours)
            url = hit and (hit.get("picture_xl") or hit.get("picture_big"))
            if url:
                try:
                    return http.get_bytes(url)
                except OSError:
                    return None
        return None

    @staticmethod
    def _save_thumbnail(data, path):
        try:
            stream = Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(data))
            pixbuf = GdkPixbuf.Pixbuf.new_from_stream_at_scale(stream, SIZE, SIZE, True, None)
            tmp = path + ".tmp"
            pixbuf.savev(tmp, "png", [], [])
            os.replace(tmp, path)
            return True
        except (GLib.Error, OSError):
            return False
