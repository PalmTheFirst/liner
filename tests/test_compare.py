"""Tests voor het vergelijken met MusicBrainz (zonder netwerk)."""

import unittest

from liner.core.compare import compare_album, feat_notation, kind, match_tracks, similarity, summary
from liner.core.musicbrainz import _clean_title


def local(n, title, **extra):
    return {"ref": f"r{n}", "source": "folder", "title": title, "track_no": n, "disc_no": 1,
            "duration": 200 + n, "artist": "Band", "album_artist": "Band", "album": "Plaat", "year": 2020,
            **extra}


def remote(n, title, **extra):
    return {"disc": 1, "number": n, "title": title, "length": 200 + n, "artist": "Band", **extra}


RELEASE = {"title": "Plaat", "artist": "Band", "first_release_date": "2020-03-01", "disc_count": 1}


class CompareTest(unittest.TestCase):
    def test_kinds(self):
        self.assertIsNone(kind("Dreams", "Dreams"))
        self.assertEqual(kind("Don't Stop", "Don’t Stop"), "minor")
        self.assertEqual(kind("On The Game", "On the Game"), "minor")
        self.assertEqual(kind("Dreams (2001 Remaster)", "Dreams"), "different")
        self.assertEqual(kind(None, "Dreams"), "missing")
        self.assertIsNone(kind("Dreams", None))

    def test_feat_notation(self):
        self.assertTrue(feat_notation("title", "Paper Crown (feat. Beck)", "Paper Crown"))
        self.assertTrue(feat_notation("artist", "The Black Keys", "The Black Keys feat. Beck"))
        self.assertFalse(feat_notation("title", "Paper Crown (Live)", "Paper Crown"))

    def test_matching_ignores_order_and_brackets(self):
        ours = [local(1, "((home movie: 1994))"), local(2, "Heat Waves"), local(3, "Tangerine")]
        theirs = [remote(1, "((home movie: 1994))"), remote(2, "Tangerine", length=203),
                  remote(3, "Heat Waves", length=202)]
        pairs = match_tracks(ours, theirs)
        self.assertEqual([p[1]["title"] if p[1] else None for p in pairs],
                         ["((home movie: 1994))", "Heat Waves", "Tangerine"])

    def test_compare_album(self):
        ours = [local(1, "Intro"), local(2, "Dreams (2001 Remaster)"), local(3, "Don't Stop"),
                local(9, "Bonus")]
        rel = dict(RELEASE, tracks=[remote(1, "Intro"), remote(2, "Dreams"), remote(3, "Don’t Stop"),
                                    remote(4, "Songbird")])
        result = compare_album(ours, rel)
        self.assertEqual(result["album"], [])
        self.assertEqual([m["title"] for m in result["missing"]], ["Songbird"])
        self.assertEqual([e["title"] for e in result["extra"]], ["Bonus"])
        self.assertEqual(summary(result), (1, 1, 1))  # 1 echte titel, 1 schrijfwijze, 1 ontbreekt

    def test_year_uses_first_release(self):
        ours = [local(1, "Intro", year=2017)]
        result = compare_album(ours, dict(RELEASE, first_release_date="1977-02-04", tracks=[remote(1, "Intro")]))
        self.assertEqual(result["album"], [{"field": "year", "ours": 2017, "theirs": 1977, "kind": "different"}])

    def test_similarity_and_titles(self):
        self.assertEqual(similarity("AC/DC", "ACDC"), 1.0)
        self.assertEqual(_clean_title("The Piper At The Gates Of Dawn 40th [Disc 1]"), "The Piper At The Gates Of Dawn")
        self.assertEqual(_clean_title("words of prey [2018]"), "words of prey")
        self.assertEqual(_clean_title("Rumours"), "Rumours")


if __name__ == "__main__":
    unittest.main()


class CreditAndFitTest(unittest.TestCase):
    def test_canonical_artist_name(self):
        from liner.core.musicbrainz import credit
        self.assertEqual(credit([{"name": "gigi", "artist": {"name": "Gigi Perez"}, "joinphrase": ""}]), "Gigi Perez")
        self.assertEqual(credit([{"name": "The Black Keys", "artist": {"name": "The Black Keys"}, "joinphrase": " feat. "},
                                 {"name": "Beck", "artist": {"name": "Beck"}}]), "The Black Keys feat. Beck")

    def test_single_track_of_album_is_still_confident(self):
        from liner.core.musicbrainz import fit
        rel = {"title": "Words of Prey", "artist": "Dead Man's Eyes",
               "tracks": [{"disc": 1, "number": n, "title": f"Song {n}", "length": 200} for n in range(1, 10)]}
        rel["tracks"][6]["title"] = "two dozen eyes"
        mine = [{"title": "two dozen eyes", "track_no": 7, "disc_no": 1, "duration": 200}]
        self.assertGreaterEqual(fit(mine, rel, "words of prey [2018]", "dead man's eyes"), 85)
        other = dict(rel, title="Something Else", artist="Somebody")
        self.assertLess(fit(mine, other, "words of prey [2018]", "dead man's eyes"), 85)
