"""Tests voor het lezen van songteksten (zonder netwerk)."""

import os
import tempfile
import unittest

from liner.core import lyrics

LRC = """[ar:Band]
[00:01.00]Eerste regel
[00:05.50]Tweede regel
[00:09.00]Derde regel
[00:12.25][00:30.00]Refrein
"""


class LyricsTest(unittest.TestCase):
    def test_parse_lrc(self):
        lines = lyrics.parse_lrc(LRC)
        self.assertEqual(lines[0], (1.0, "Eerste regel"))
        self.assertEqual([t for t, _s in lines].count(12.25) + [t for t, _s in lines].count(30.0), 2)

    def test_from_text_synced_and_plain(self):
        self.assertTrue(lyrics.from_text(LRC, "file")["synced"])
        plain = lyrics.from_text("een\ntwee\ndrie\nvier\n", "file")
        self.assertFalse(plain["synced"])
        self.assertIsNone(lyrics.from_text("www.lyrics.com\n", "file"))

    def test_lrc_next_to_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "01 Nummer.flac")
            open(path, "wb").close()
            with open(os.path.join(tmp, "01 Nummer.lrc"), "w", encoding="utf-8") as f:
                f.write(LRC)
            result = lyrics._from_file({"ref": path})
            self.assertEqual(result["source"], "file")
            self.assertTrue(result["synced"])


if __name__ == "__main__":
    unittest.main()
