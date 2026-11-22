"""Albumhoezen: uit de bron zelf, anders online. Overgenomen uit Gelei (artwork.py).

Volgorde: ingebedde hoes → cover.jpg/folder.jpg in de map → Jellyfin → online
(Cover Art Archive via het MusicBrainz-ID, dan Deezer en iTunes). Er gaan alleen
album- en artiestnamen of MusicBrainz-ID's naar buiten.
"""

import os
import re
import urllib.error

from . import http, tags


def _norm(text):
    text = re.sub(r"\s*[\(\[].*?[\)\]]", "", text or "")
    text = text.lower().replace("&", "and")
    return re.sub(r"[^\w]", "", text)


def _cover_art_archive(release_group, release):
    for kind, mbid in (("release-group", release_group), ("release", release)):
        if mbid:
            url = f"https://coverartarchive.org/{kind}/{mbid}/front-500"
            if http.head_ok(url):
                return url
    return None


def _deezer(name, artist):
    data = http.get_json("https://api.deezer.com/search/album", {"q": f"{name} {artist}", "limit": 10})
    for hit in data.get("data") or []:
        if _norm(hit.get("title")) == _norm(name) and \
                (not artist or _norm((hit.get("artist") or {}).get("name")) == _norm(artist)):
            return hit.get("cover_xl") or hit.get("cover_big")
    return None


def _itunes(name, artist):
    data = http.get_json("https://itunes.apple.com/search",
                         {"term": f"{artist} {name}", "entity": "album", "limit": 10})
    for hit in data.get("results") or []:
        if _norm(hit.get("collectionName")) == _norm(name) and \
                (not artist or _norm(hit.get("artistName")) == _norm(artist)):
            art = hit.get("artworkUrl100")
            return art.replace("100x100bb", "600x600bb") if art else None
    return None


def online_url(album):
    """Blokkerend. URL van een hoes voor dit album (dict uit Library.albums()), of None."""
    name, artist = album.get("album"), album.get("artist") or ""
    if not name and not album.get("mb_release_group") and not album.get("mb_album"):
        return None

    def fetch():
        url = _cover_art_archive(album.get("mb_release_group"), album.get("mb_album"))
        for finder in (_deezer, _itunes):
            if url or not name:
                break
            try:
                url = finder(name, artist)
            except (urllib.error.URLError, OSError, ValueError):
                continue
        return url

    ident = album.get("mb_release_group") or album.get("mb_album") or f"{_norm(artist)}/{_norm(name)}"
    return http.cached(f"art:album:{ident}", fetch)


def local_cover(path):
    """Blokkerend. Bytes van de hoes bij een lokaal bestand, of None."""
    data = tags.embedded_cover(path)
    if data:
        return data
    cover = tags.folder_cover(os.path.dirname(path))
    if cover:
        try:
            with open(cover, "rb") as f:
                return f.read()
        except OSError:
            return None
    return None
