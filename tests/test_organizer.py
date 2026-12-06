"""Tests voor het ordenen van muziekmappen (core/organizer.py), in een tijdelijke map."""

import os
import shutil
import subprocess
import tempfile
import unittest

import mutagen

from liner.core import organizer
from liner.core.library import Library
from liner.core.sources import folder

HAVE_GST = shutil.which("gst-launch-1.0") is not None


def make_flac(path, **fields):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    subprocess.run(["gst-launch-1.0", "-q", "audiotestsrc", "num-buffers=5", "!", "audioconvert", "!",
                    "audio/x-raw,format=S16LE", "!", "flacenc", "!", "filesink", f"location={path}"], check=True)
    audio = mutagen.File(path, easy=True)
    for key, value in fields.items():
        audio[key] = value
    audio.save()


def touch(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w").close()


def inventory(root):
    return sorted(os.path.relpath(os.path.join(d, f), root) for d, _ds, fs in os.walk(root) for f in fs)


@unittest.skipUnless(HAVE_GST, "gst-launch-1.0 ontbreekt")
class OrganizeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.root = os.path.join(self.tmp, "Muziek")
        old = os.environ.get("XDG_DATA_HOME")
        os.environ["XDG_DATA_HOME"] = os.path.join(self.tmp, "data")
        self.addCleanup(lambda: os.environ.__setitem__("XDG_DATA_HOME", old) if old else
                        os.environ.pop("XDG_DATA_HOME", None))
        a = os.path.join(self.root, "ACDC - The Razors Edge [Vinyl 24-192] [1990]")
        make_flac(os.path.join(a, "01 thunder.flac"), title="Thunderstruck", artist="AC/DC", albumartist="AC/DC",
                  album="The Razors Edge", tracknumber="1", date="1990")
        make_flac(os.path.join(a, "02 guns.flac"), title="Fire Your Guns", artist="AC/DC", albumartist="AC/DC",
                  album="The Razors Edge", tracknumber="2", date="1990")
        touch(os.path.join(a, "01 thunder.lrc"))
        touch(os.path.join(a, "folder.jpg"))
        touch(os.path.join(a, "Scans", "back.jpg"))
        b = os.path.join(self.root, "Album: Two/CD1")      # ':' mag niet op SMB/Windows
        make_flac(os.path.join(b, "a.flac"), title="What? / Why", artist="X", album="Album: Two", tracknumber="1",
                  discnumber="1")
        make_flac(os.path.join(self.root, "Album: Two", "CD2", "b.flac"), title="B", artist="X",
                  album="Album: Two", tracknumber="1", discnumber="2")
        make_flac(os.path.join(self.root, "untagged", "x.flac"))
        self.library = Library(os.path.join(self.tmp, "library.db"))
        folder.scan(self.library, self.root)

    def tearDown(self):
        self.library.close()
        shutil.rmtree(self.tmp)

    def test_plan_names(self):
        plan = organizer.plan(self.library, self.root)
        targets = {os.path.relpath(b, self.root) for a in plan["albums"] for _x, b in a["moves"] + a["extras"]}
        self.assertIn("AC-DC/(1990) The Razors Edge [16bit-44.1kHz] FLAC/01. Thunderstruck.flac", targets)
        self.assertIn("AC-DC/(1990) The Razors Edge [16bit-44.1kHz] FLAC/01. Thunderstruck.lrc", targets)
        self.assertIn("AC-DC/(1990) The Razors Edge [16bit-44.1kHz] FLAC/Scans/back.jpg", targets)
        self.assertIn("X/Album - Two [16bit-44.1kHz] FLAC/1-01. What - Why.flac", targets)
        self.assertIn("X/Album - Two [16bit-44.1kHz] FLAC/2-01. B.flac", targets)
        self.assertEqual([os.path.basename(d) for d in plan["skipped"]], ["untagged"])

    def test_execute_and_undo(self):
        before = inventory(self.root)
        self.library.record_play(self.library.tracks_in("folder", self.root)[0]["id"], 1.0)
        plan = organizer.plan(self.library, self.root)
        moved, failed, journal, stuck = organizer.execute(self.library, plan)
        self.assertEqual(stuck, [])
        self.assertEqual(failed, [])
        self.assertEqual(moved, 7)   # 4 nummers, 1 songtekst, 2 afbeeldingen
        self.assertEqual(len(inventory(self.root)), len(before))
        self.assertEqual(sorted(os.listdir(self.root)), ["AC-DC", "X", "untagged"])  # oude mappen opgeruimd
        tracks = self.library.tracks_in("folder", self.root)
        self.assertTrue(all(os.path.exists(t["ref"]) for t in tracks))
        self.assertEqual(sum(t["play_count"] or 0 for t in tracks), 1)            # luistergegevens bewaard
        self.assertEqual(organizer.plan(self.library, self.root)["albums"], [])   # tweede keer: niets te doen
        self.assertEqual(organizer.last_journal(), journal)

        count, failed = organizer.undo(self.library, journal)
        self.assertEqual((count, failed), (7, []))
        self.assertEqual(inventory(self.root), before)
        self.assertIsNone(organizer.last_journal())
        self.assertTrue(all(os.path.exists(t["ref"]) for t in self.library.tracks_in("folder", self.root)))

    def test_existing_empty_folders_are_cleaned(self):
        os.makedirs(os.path.join(self.root, "1978 - Toto"))
        os.makedirs(os.path.join(self.root, "Old", "Scans"))
        plan = organizer.plan(self.library, self.root)
        self.assertEqual(sorted(os.path.relpath(d, self.root) for d in plan["empty"]), ["1978 - Toto", "Old"])
        _moved, failed, _journal, stuck = organizer.execute(self.library, plan)
        self.assertEqual((failed, stuck), ([], []))
        self.assertFalse(os.path.exists(os.path.join(self.root, "1978 - Toto")))
        self.assertFalse(os.path.exists(os.path.join(self.root, "Old")))

    def test_tags_fixed_first_are_undone_too(self):
        from liner.core import fixer
        path = next(t["ref"] for t in self.library.tracks_in("folder", self.root) if t["title"] == "Fire Your Guns")
        fixes = {("folder", path): {"title": "Fire Your Guns!", "year": 1991}}
        _n, failed, tag_undo = fixer.apply(self.library, None, fixes)
        self.assertEqual(failed, [])

        def adjust(track):
            track.update(fixes.get(("folder", track["ref"]), {}))
            return track

        plan = organizer.plan(self.library, self.root, adjust)
        targets = {os.path.basename(b) for a in plan["albums"] for _x, b in a["moves"]}
        self.assertIn("02. Fire Your Guns!.flac", targets)
        _moved, failed, journal, _stuck = organizer.execute(self.library, plan, tag_undo=tag_undo)
        self.assertEqual(failed, [])

        _count, failed = organizer.undo(self.library, journal)
        self.assertEqual(failed, [])
        self.assertEqual(mutagen.File(path, easy=True)["title"], ["Fire Your Guns"])   # tag ook terug
        self.assertEqual(mutagen.File(path, easy=True)["date"], ["1990"])


if __name__ == "__main__":
    unittest.main()
