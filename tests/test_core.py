"""Tests voor de kern (zonder GTK). Draaien: python3 -m unittest discover tests

Maakt een paar korte FLAC-bestanden met GStreamer (gst-launch-1.0) en tagt ze met mutagen.
"""

import os
import shutil
import subprocess
import tempfile
import unittest

from mutagen.flac import FLAC

from liner.core import tags
from liner.core.config import Config
from liner.core.library import Library
from liner.core.sources import SourceUnavailable, folder

HAVE_GST = shutil.which("gst-launch-1.0") is not None


def make_flac(path, **fields):
    subprocess.run(["gst-launch-1.0", "-q", "audiotestsrc", "num-buffers=20", "!", "audioconvert", "!",
                    "flacenc", "!", "filesink", f"location={path}"], check=True)
    audio = FLAC(path)
    for key, value in fields.items():
        audio[key] = value
    audio.save()


@unittest.skipUnless(HAVE_GST, "gst-launch-1.0 ontbreekt")
class FolderScanTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.music = os.path.join(self.tmp, "Muziek")
        album = os.path.join(self.music, "Artiest", "Album")
        os.makedirs(album)
        make_flac(os.path.join(album, "01.flac"), title="Een", artist="Artiest", album="Album",
                  tracknumber="1/2", date="1999-05-01", musicbrainz_albumid="abc")
        make_flac(os.path.join(album, "02.flac"), title="Twee", artist="Artiest", album="Album",
                  tracknumber="2/2", albumartist="Artiest")
        self.library = Library(os.path.join(self.tmp, "library.db"))

    def tearDown(self):
        self.library.close()
        shutil.rmtree(self.tmp)

    def test_tags(self):
        track = tags.read(os.path.join(self.music, "Artiest", "Album", "01.flac"))
        self.assertEqual(track["title"], "Een")
        self.assertEqual(track["track_no"], 1)
        self.assertEqual(track["year"], 1999)
        self.assertEqual(track["codec"], "FLAC")
        self.assertEqual(track["mb_album"], "abc")

    def test_scan_groups_album_and_is_incremental(self):
        self.assertEqual(folder.scan(self.library, self.music), (2, 0, 0))
        albums = self.library.albums()
        self.assertEqual(len(albums), 1)
        self.assertEqual(albums[0]["tracks"], 2)
        titles = [t["title"] for t in self.library.album_tracks(albums[0]["album_key"])]
        self.assertEqual(titles, ["Een", "Twee"])
        # Tweede scan: niets opnieuw gelezen.
        self.assertEqual(folder.scan(self.library, self.music), (0, 2, 0))
        # Bestand weg → uit de bibliotheek.
        os.remove(os.path.join(self.music, "Artiest", "Album", "02.flac"))
        self.assertEqual(folder.scan(self.library, self.music), (0, 1, 1))

    def test_unavailable_folder_keeps_library(self):
        folder.scan(self.library, self.music)
        os.rename(self.music, self.music + "-weg")  # netwerkschijf niet aangekoppeld
        with self.assertRaises(SourceUnavailable):
            folder.scan(self.library, self.music)
        self.assertEqual(self.library.count(), 2)

    def test_remove_folder(self):
        folder.scan(self.library, self.music)
        self.library.remove_under("folder", self.music + "-anders")
        self.assertEqual(self.library.count(), 2)
        self.library.remove_under("folder", self.music)
        self.assertEqual(self.library.count(), 0)


class ConfigTest(unittest.TestCase):
    def test_folders(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Config(os.path.join(tmp, "config.json"))
            config.add_folders(["/mnt/nas/Muziek/", "/mnt/nas/Muziek", "/home/x/Music"])
            self.assertEqual(Config(config.path).folders, ["/mnt/nas/Muziek", "/home/x/Music"])


if __name__ == "__main__":
    unittest.main()
