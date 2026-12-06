"""Tests voor het overnemen van MusicBrainz-gegevens (core/fixer.py).

Schrijft in tijdelijke FLAC-, MP3- en Ogg-bestanden (gemaakt met GStreamer) en praat met een
nagebootste Jellyfin-server op 127.0.0.1; er gaat niets naar een echte server.
"""

import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import ClassVar

import mutagen

from liner.core import fixer
from liner.core.library import Library, album_key
from liner.core.sources import folder
from liner.core.sources.jellyfin import JellyfinClient

HAVE_GST = shutil.which("gst-launch-1.0") is not None

ENCODERS = {".flac": ["flacenc"], ".mp3": ["lamemp3enc", "!", "id3v2mux"], ".ogg": ["vorbisenc", "!", "oggmux"]}


def make_audio(path, **fields):
    ext = os.path.splitext(path)[1]
    subprocess.run(["gst-launch-1.0", "-q", "audiotestsrc", "num-buffers=20", "!", "audioconvert", "!",
                    *ENCODERS[ext], "!", "filesink", f"location={path}"], check=True)
    audio = mutagen.File(path, easy=True)
    if audio.tags is None:
        audio.add_tags()
    for key, value in fields.items():
        audio[key] = value
    audio.save()


RELEASE = {"id": "rel-1", "release_group": "rg-1", "title": "Right Album", "artist": "AC/DC"}


def result_for(library, key):
    """Een vergelijking zoals checker.check_album die maakt, met vaste verschillen."""
    tracks = library.album_tracks(key)
    by_title = {t["title"]: t for t in tracks}
    first, second = by_title["Lets Go"], by_title["Second"]
    return {
        "release": RELEASE,
        "comparison": {
            "album": [{"field": "album", "ours": "Wrong Album", "theirs": "Right Album", "kind": "different"},
                      {"field": "album_artist", "ours": "ACDC", "theirs": "AC/DC", "kind": "different"},
                      {"field": "year", "ours": 2017, "theirs": 1977, "kind": "different"}],
            "tracks": [
                {"ref": first["ref"], "source": first["source"], "title": "Lets Go", "track_no": 1,
                 "theirs": {"recording": "rec-1", "id": "trk-1", "number": 1, "disc": 1, "title": "Let’s Go"},
                 "diffs": [{"field": "title", "ours": "Lets Go", "theirs": "Let’s Go", "kind": "different"}]},
                {"ref": second["ref"], "source": second["source"], "title": "Second", "track_no": 3,
                 "theirs": {"recording": "rec-2", "id": "trk-2", "number": 2, "disc": 1, "title": "Second"},
                 "diffs": [{"field": "track_no", "ours": 3, "theirs": 2, "kind": "different"}]},
            ],
            "missing": [], "extra": [],
        },
    }


@unittest.skipUnless(HAVE_GST, "gst-launch-1.0 ontbreekt")
class FileFixTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.library = Library(os.path.join(self.tmp, "library.db"))

    def tearDown(self):
        self.library.close()
        shutil.rmtree(self.tmp)

    def _album(self, ext):
        album = os.path.join(self.tmp, ext.strip("."))
        os.makedirs(album)
        make_audio(os.path.join(album, "01" + ext), title="Lets Go", artist="ACDC", album="Wrong Album",
                   albumartist="ACDC", tracknumber="1/9", date="2017-03-04")
        make_audio(os.path.join(album, "02" + ext), title="Second", artist="ACDC", album="Wrong Album",
                   albumartist="ACDC", tracknumber="3/9", date="2017-03-04")
        folder.scan(self.library, album)
        return album_key("Wrong Album", "ACDC", "ACDC")

    def _roundtrip(self, ext):
        key = self._album(ext)
        result = result_for(self.library, key)
        options = fixer.options(result)
        ids = {o["id"] for o in options}
        self.assertIn("album:ids", ids)
        changes = fixer.plan(result, ids)
        done, failed, undo = fixer.apply(self.library, None, changes)
        self.assertEqual((done, failed), (2, []))

        # In de bestanden en (opnieuw ingelezen) in de bibliotheek.
        new_key = fixer.new_album_key(self.library, changes, key)
        self.assertEqual(new_key, album_key("Right Album", "AC/DC", "ACDC"))
        tracks = {t["title"]: t for t in self.library.album_tracks(new_key)}
        self.assertEqual(set(tracks), {"Let’s Go", "Second"})
        self.assertEqual(tracks["Second"]["track_no"], 2)
        self.assertEqual(tracks["Let’s Go"]["year"], 1977)
        self.assertEqual(tracks["Let’s Go"]["mb_album"], "rel-1")
        easy = mutagen.File(tracks["Second"]["ref"], easy=True)
        self.assertEqual(easy["tracknumber"], ["2/9"])   # het totaal blijft staan
        self.assertEqual(easy["albumartist"], ["AC/DC"])

        # Ongedaan maken zet alles terug zoals het was.
        done, failed, _redo = fixer.apply(self.library, None, undo)
        self.assertEqual((done, failed), (2, []))
        easy = mutagen.File(tracks["Second"]["ref"], easy=True)
        self.assertEqual(easy["tracknumber"], ["3/9"])
        self.assertEqual(easy["date"], ["2017-03-04"])
        self.assertEqual(easy["album"], ["Wrong Album"])
        self.assertNotIn("musicbrainz_albumid", easy)
        self.assertEqual(len(self.library.album_tracks(key)), 2)

    def test_flac(self):
        self._roundtrip(".flac")

    @unittest.skipUnless(shutil.which("gst-inspect-1.0") and subprocess.run(
        ["gst-inspect-1.0", "lamemp3enc"], capture_output=True, check=False).returncode == 0, "lamemp3enc ontbreekt")
    def test_mp3(self):
        self._roundtrip(".mp3")

    def test_ogg(self):
        self._roundtrip(".ogg")

    def test_only_chosen_options(self):
        key = self._album(".flac")
        result = result_for(self.library, key)
        changes = fixer.plan(result, {f"track:folder:{result['comparison']['tracks'][0]['ref']}:title"})
        self.assertEqual(list(changes.values()), [{"title": "Let’s Go"}])

    def test_read_only_file_is_reported(self):
        key = self._album(".flac")
        result = result_for(self.library, key)
        path = result["comparison"]["tracks"][0]["ref"]
        os.chmod(path, 0o444)
        try:
            done, failed, undo = fixer.apply(self.library, None, {("folder", path): {"title": "X"}})
        finally:
            os.chmod(path, 0o644)
        if os.geteuid() == 0:
            self.skipTest("root mag alles schrijven")
        self.assertEqual(done, 0)
        self.assertEqual(len(failed), 1)
        self.assertEqual(undo, {})


class FakeJellyfin(BaseHTTPRequestHandler):
    items: ClassVar[dict] = {}
    posted: ClassVar[list] = []

    def log_message(self, format, *args):   # zelfde namen als in BaseHTTPRequestHandler
        pass

    def _send(self, data):
        body = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/Users/Me"):
            return self._send({"Policy": {"IsAdministrator": True}})
        if self.path.startswith("/Items/"):
            return self._send(self.items[self.path.split("?")[0].split("/")[2]])
        if self.path.startswith("/Items?"):
            return self._send({"Items": list(self.items.values())})
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        item_id = self.path.split("?")[0].split("/")[2]
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).posted.append((item_id, data))
        self.items[item_id] = data
        self.send_response(204)
        self.end_headers()


class JellyfinFixTest(unittest.TestCase):
    def setUp(self):
        FakeJellyfin.items = {"j1": {"Id": "j1", "Name": "Lets Go", "Album": "Wrong Album", "AlbumArtist": "ACDC",
                                     "AlbumArtists": [{"Name": "ACDC", "Id": "a"}], "Artists": ["ACDC"],
                                     "ArtistItems": [{"Name": "ACDC", "Id": "a"}], "IndexNumber": 1,
                                     "ProductionYear": 2017, "Genres": ["Rock"], "ProviderIds": {"Foo": "bar"}}}
        FakeJellyfin.posted = []
        self.server = HTTPServer(("127.0.0.1", 0), FakeJellyfin)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.client = JellyfinClient(f"http://127.0.0.1:{self.server.server_port}", "dev", "tok", "user")
        self.tmp = tempfile.mkdtemp()
        self.library = Library(os.path.join(self.tmp, "library.db"))

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.library.close()
        shutil.rmtree(self.tmp)

    def test_update_keeps_other_fields_and_undo(self):
        self.assertTrue(self.client.is_admin())
        changes = {("jellyfin", "j1"): {"title": "Let’s Go", "album_artist": "AC/DC", "year": 1977,
                                        "mb_album": "rel-1"}}
        done, failed, undo = fixer.apply(self.library, self.client, changes)
        self.assertEqual((done, failed), (1, []))
        item_id, sent = FakeJellyfin.posted[-1]
        self.assertEqual(item_id, "j1")
        self.assertEqual(sent["Name"], "Let’s Go")
        self.assertEqual(sent["AlbumArtist"], "AC/DC")
        self.assertEqual(sent["AlbumArtists"], [{"Name": "AC/DC"}])
        self.assertEqual(sent["ProductionYear"], 1977)
        self.assertEqual(sent["Genres"], ["Rock"])                   # niet weggegooid
        self.assertEqual(sent["ProviderIds"], {"Foo": "bar", "MusicBrainzAlbum": "rel-1"})
        self.assertEqual(self.library.find("jellyfin", "j1")["title"], "Let’s Go")

        done, failed, _redo = fixer.apply(self.library, self.client, undo)
        self.assertEqual((done, failed), (1, []))
        restored = FakeJellyfin.items["j1"]
        self.assertEqual((restored["Name"], restored["AlbumArtist"], restored["ProductionYear"]),
                         ("Lets Go", "ACDC", 2017))


if __name__ == "__main__":
    unittest.main()


def make_wav(path, **frames):
    """WAV met (optioneel) een ID3-tag, zoals de bestanden van Trash Panda: album en artiest, geen titel."""
    from mutagen.id3 import TALB, TDRC, TPE1
    from mutagen.wave import WAVE
    subprocess.run(["gst-launch-1.0", "-q", "audiotestsrc", "num-buffers=5", "!", "audioconvert", "!",
                    "audio/x-raw,format=S16LE", "!", "wavenc", "!", "filesink", f"location={path}"], check=True)
    if frames:
        audio = WAVE(path)
        audio.add_tags()
        kinds = {"album": TALB, "artist": TPE1, "date": TDRC}
        for key, value in frames.items():
            audio.tags.add(kinds[key](encoding=3, text=[value]))
        audio.save()


@unittest.skipUnless(HAVE_GST, "gst-launch-1.0 ontbreekt")
class WaveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.library = Library(os.path.join(self.tmp, "library.db"))

    def tearDown(self):
        self.library.close()
        shutil.rmtree(self.tmp)

    def test_filename_parsing(self):
        from liner.core.tags import from_filename
        self.assertEqual(from_filename("01 γένεσις"), (None, 1, "γένεσις"))
        self.assertEqual(from_filename("07. Sijah"), (None, 7, "Sijah"))
        self.assertEqual(from_filename("10 - ἀταραξία"), (None, 10, "ἀταραξία"))
        self.assertEqual(from_filename("2-03 Track"), (2, 3, "Track"))
        self.assertEqual(from_filename("Untitled"), (None, None, "Untitled"))
        self.assertEqual(from_filename("1999"), (None, None, "1999"))

    def test_id3_in_wav_is_read_and_written(self):
        from mutagen.wave import WAVE

        from liner.core import tags
        path = os.path.join(self.tmp, "01 γένεσις.wav")
        make_wav(path, album="The Starclimber", artist="Trash Panda", date="2018")
        track = tags.read(path)
        self.assertEqual((track["album"], track["artist"], track["year"]), ("The Starclimber", "Trash Panda", 2018))
        self.assertEqual((track["track_no"], track["title"]), (1, "γένεσις"))   # uit de bestandsnaam

        folder.scan(self.library, self.tmp)
        done, failed, undo = fixer.apply(self.library, None, {("folder", path): {
            "title": "Genesis", "track_no": 1, "album_artist": "Trash Panda", "mb_album": "rel-9"}})
        self.assertEqual((done, failed), (1, []))
        raw = WAVE(path).tags
        self.assertEqual(str(raw["TIT2"]), "Genesis")
        self.assertEqual(str(raw["TRCK"]), "1")
        self.assertEqual(str(raw["TALB"]), "The Starclimber")                 # bestaande tags blijven staan
        self.assertEqual(self.library.find("folder", path)["title"], "Genesis")

        fixer.apply(self.library, None, undo)
        raw = WAVE(path).tags
        self.assertNotIn("TIT2", raw)
        self.assertEqual(tags.read(path)["title"], "γένεσις")

    def test_wav_without_any_tags(self):
        from liner.core import tags
        path = os.path.join(self.tmp, "03 Floating Circus.wav")
        make_wav(path)
        self.assertEqual(tags.read(path)["title"], "Floating Circus")
        fixer.write_file(path, {"album": "The Starclimber", "artist": "Trash Panda"})
        track = tags.read(path)
        self.assertEqual((track["album"], track["artist"], track["track_no"]), ("The Starclimber", "Trash Panda", 3))
