"""Muziek van een Jellyfin-server (10.9 of nieuwer). Afgeleid van de client in Gelei."""

import json as jsonlib
import socket
import urllib.error
import urllib.request
from datetime import UTC, datetime
from urllib.parse import urlencode

from ... import APP_NAME, VERSION
from ...i18n import _
from . import SourceUnavailable

SOURCE = "jellyfin"
TICKS_PER_SECOND = 10_000_000
PAGE = 500


class AuthError(Exception):
    pass


class ServerNotFound(Exception):
    pass


class ServerError(Exception):
    def __init__(self, status):
        super().__init__(f"HTTP {status}")
        self.status = status


class JellyfinClient:
    def __init__(self, server, device_id, token=None, user_id=None):
        self.server = server.rstrip("/")
        self.device_id = device_id
        self.device_name = socket.gethostname() or "Liner"
        self.token = token
        self.user_id = user_id

    @classmethod
    def from_config(cls, config):
        info = config.get("jellyfin")
        if not info or not info.get("token"):
            return None
        return cls(info["server"], config.device_id(), info["token"], info["user_id"])

    @classmethod
    def discover(cls, address, device_id):
        """Zoek uit op welke URL de server bereikbaar is (zonder http:// of poort kan ook)."""
        address = address.strip().rstrip("/")
        if not address:
            raise ServerNotFound(_("Vul een serveradres in."))
        if "://" in address:
            candidates = [address]
        else:
            host = address.split("/")[0]
            candidates = [f"https://{address}", f"http://{address}"]
            if ":" not in host:
                candidates.insert(1, f"http://{host}:8096{address[len(host):]}")
        for url in candidates:
            client = cls(url, device_id)
            try:
                info = client._request("GET", "/System/Info/Public", timeout=5)
            except (OSError, ServerError, AuthError, ValueError):
                continue   # niet bereikbaar of geen Jellyfin: volgende adres proberen
            if isinstance(info, dict) and info.get("Id"):
                return client, info
        raise ServerNotFound(_("Geen Jellyfin-server gevonden op “{address}”.").format(address=address))

    def _auth_header(self):
        value = (f'MediaBrowser Client="{APP_NAME}", Device="{self.device_name}", '
                 f'DeviceId="{self.device_id}", Version="{VERSION}"')
        if self.token:
            value += f', Token="{self.token}"'
        return value

    def _request(self, method, path, params=None, json=None, timeout=20):
        url = self.server + path
        if params:
            url += "?" + urlencode({k: v for k, v in params.items() if v is not None})
        headers = {"Authorization": self._auth_header(), "Accept": "application/json"}
        data = None
        if json is not None:
            data = jsonlib.dumps(json).encode()
            headers["Content-Type"] = "application/json"
        elif method == "POST":
            data = b""
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = response.read()
                content_type = response.headers.get("Content-Type", "")
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise AuthError() from None
            raise ServerError(e.code) from None
        if body and "json" in content_type:
            return jsonlib.loads(body)
        return None

    def authenticate(self, username, password):
        data = self._request("POST", "/Users/AuthenticateByName", json={"Username": username, "Pw": password})
        if not data:
            raise ServerError(0)   # geen antwoord: geen Jellyfin-server
        self.token = data["AccessToken"]
        self.user_id = data["User"]["Id"]
        return data

    def logout(self):
        self._request("POST", "/Sessions/Logout")

    def audio_items(self, start=0, limit=PAGE):
        return self._request("GET", "/Items", {
            "userId": self.user_id, "recursive": "true", "includeItemTypes": "Audio",
            "fields": "ProviderIds,MediaSources,DateCreated", "enableImages": "false", "enableUserData": "true",
            "startIndex": start, "limit": limit, "sortBy": "SortName",
        }) or {}

    def is_admin(self):
        """Mag deze gebruiker metadata aanpassen? (Alleen beheerders kunnen dat in Jellyfin.)"""
        me = self._request("GET", "/Users/Me") or {}
        return bool((me.get("Policy") or {}).get("IsAdministrator"))

    def items(self, ids):
        """Nummers opnieuw ophalen (in dezelfde vorm als audio_items)."""
        found = []
        ids = list(ids)
        for i in range(0, len(ids), 100):
            page = self._request("GET", "/Items", {
                "userId": self.user_id, "ids": ",".join(ids[i:i + 100]),
                "fields": "ProviderIds,MediaSources,DateCreated", "enableImages": "false", "enableUserData": "true",
            }) or {}
            found += page.get("Items") or []
        return found

    def item(self, item_id):
        """Het volledige item, zoals de server het bij aanpassen terug wil krijgen."""
        return self._request("GET", f"/Items/{item_id}", {"userId": self.user_id})

    def update_item(self, item_id, item):
        """Metadata van een item aanpassen. Vereist een beheerdersaccount; wijzigt de server."""
        self._request("POST", f"/Items/{item_id}", json=item)

    def lyrics(self, item_id):
        """Songtekst die de server heeft ({'Lyrics': [{'Text', 'Start'}]}), of None."""
        try:
            return self._request("GET", f"/Audio/{item_id}/Lyrics")
        except ServerError:
            return None

    def artist_image_url(self, name, size=480):
        from urllib.parse import quote
        return f"{self.server}/Artists/{quote(name, safe='')}/Images/Primary/0?" + urlencode(
            {"fillWidth": size, "fillHeight": size, "quality": 90})

    def mark_played(self, item_id):
        """Telt één keer afspelen op de server (afspeelaantal en datum)."""
        self._request("POST", f"/UserPlayedItems/{item_id}", {"userId": self.user_id})

    def stream_url(self, item_id):
        """Het originele bestand, zonder transcoderen; GStreamer speelt het zelf af."""
        return f"{self.server}/Audio/{item_id}/stream?" + urlencode(
            {"static": "true", "deviceId": self.device_id, "api_key": self.token})

    def image_url(self, item_id, size=480):
        return f"{self.server}/Items/{item_id}/Images/Primary?" + urlencode(
            {"fillWidth": size, "fillHeight": size, "quality": 90})


def _track(item):
    ids = item.get("ProviderIds") or {}
    source = (item.get("MediaSources") or [{}])[0]
    audio = next((s for s in source.get("MediaStreams") or [] if s.get("Type") == "Audio"), {})
    return {
        "ref": item["Id"],
        "title": item.get("Name"),
        "artist": (item.get("Artists") or [None])[0],
        "album": item.get("Album"),
        "album_artist": item.get("AlbumArtist"),
        "track_no": item.get("IndexNumber"),
        "disc_no": item.get("ParentIndexNumber"),
        "year": item.get("ProductionYear"),
        "genre": (item.get("Genres") or [None])[0],
        "duration": (item.get("RunTimeTicks") or 0) / TICKS_PER_SECOND,
        "codec": (audio.get("Codec") or source.get("Container") or "").upper() or None,
        "bitrate": audio.get("BitRate") or source.get("Bitrate"),
        "sample_rate": audio.get("SampleRate"),
        "bit_depth": audio.get("BitDepth"),
        "mb_track": ids.get("MusicBrainzTrack"),
        "mb_album": ids.get("MusicBrainzAlbum"),
        "mb_release_group": ids.get("MusicBrainzReleaseGroup"),
        "mb_artist": ids.get("MusicBrainzAlbumArtist") or ids.get("MusicBrainzArtist"),
        "mtime": None,
        "size": source.get("Size"),
        "art": item.get("AlbumId"),
        "play_count": (item.get("UserData") or {}).get("PlayCount") or 0,
        "last_played": _timestamp((item.get("UserData") or {}).get("LastPlayedDate")),
        "added": _timestamp(item.get("DateCreated")),
    }


def _timestamp(text):
    """'2024-05-01T12:34:56.1234567Z' → seconden sinds 1970, of None."""
    if not text:
        return None
    try:
        return datetime.fromisoformat(text[:19]).replace(tzinfo=UTC).timestamp()
    except ValueError:
        return None


def sync(library, client, progress=None, cancelled=lambda: False):
    """Blokkerend. Haalt alle nummers op; geeft (aantal, verwijderd) terug."""
    seen = set()
    start = 0
    try:
        while not cancelled():
            page = client.audio_items(start)
            items = page.get("Items") or []
            tracks = [_track(i) for i in items if i.get("Id")]
            library.upsert(SOURCE, tracks)
            seen.update(t["ref"] for t in tracks)
            start += len(items)
            if progress:
                progress(start)
            if not items or start >= (page.get("TotalRecordCount") or 0):
                break
    except (TimeoutError, urllib.error.URLError, ConnectionError) as e:
        raise SourceUnavailable(client.server) from e
    if cancelled():
        return len(seen), 0
    removed = [ref for ref in library.known(SOURCE) if ref not in seen]
    library.remove(SOURCE, removed)
    return len(seen), len(removed)
