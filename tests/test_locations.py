"""Tests voor het herkennen van netwerkschijven en het kiezen waar wijzigingen heen gaan."""

import os
import shutil
import tempfile
import unittest

from liner.core import fixer, locations
from liner.core.library import Library


class LocationsTest(unittest.TestCase):
    def test_gvfs_smb(self):
        info = locations.describe("/run/user/1000/gvfs/smb-share:server=nas.local,share=media/Muziek/a.flac")
        self.assertEqual((info["network"], info["protocol"], info["server"], info["share"]),
                         (True, "SMB", "nas.local", "media"))

    def test_gvfs_sftp(self):
        info = locations.describe("/run/user/1000/gvfs/sftp:host=server/home/me/Music")
        self.assertEqual((info["network"], info["protocol"], info["server"]), (True, "SFTP", "server"))

    def test_local(self):
        self.assertFalse(locations.describe(tempfile.gettempdir())["network"])


class RouteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.library = Library(os.path.join(self.tmp, "library.db"))
        common = {"album": "Rumours", "album_artist": "Fleetwood Mac", "artist": "Fleetwood Mac", "disc_no": 1}
        self.library.upsert("folder", [dict(common, ref="/m/01.flac", title="Dreams", track_no=2)])
        self.library.upsert("jellyfin", [dict(common, ref="j-dreams", title="Dreams", track_no=2),
                                         dict(common, ref="j-chain", title="The Chain", track_no=7)])

    def tearDown(self):
        self.library.close()
        shutil.rmtree(self.tmp)

    def test_counterpart(self):
        self.assertEqual(self.library.counterpart("folder", "/m/01.flac", "jellyfin")["ref"], "j-dreams")
        self.assertEqual(self.library.counterpart("jellyfin", "j-dreams", "folder")["ref"], "/m/01.flac")
        self.assertIsNone(self.library.counterpart("jellyfin", "j-chain", "folder"))

    def test_routes(self):
        keys = [("folder", "/m/01.flac"), ("jellyfin", "j-chain")]
        routes, why = fixer.route(self.library, keys, "auto", jellyfin_admin=False)
        self.assertEqual(routes, {keys[0]: keys[0], keys[1]: None})
        self.assertEqual(why, {keys[1]: fixer.NOT_ADMIN})

        routes, why = fixer.route(self.library, keys, "files", jellyfin_admin=True)
        self.assertEqual(routes[keys[0]], keys[0])
        self.assertEqual(why, {keys[1]: fixer.NO_FILE})

        routes, why = fixer.route(self.library, keys, "jellyfin", jellyfin_admin=True)
        self.assertEqual(routes, {keys[0]: ("jellyfin", "j-dreams"), keys[1]: keys[1]})
        routes, why = fixer.route(self.library, keys, "jellyfin", jellyfin_admin=False)
        self.assertEqual(set(why.values()), {fixer.NOT_ADMIN})

    def test_routed_changes_and_summary(self):
        changes = {("folder", "/m/01.flac"): {"title": "Dreams", "mb_album": "x", "mb_track": "y"}}
        routes = {("folder", "/m/01.flac"): ("jellyfin", "j-dreams")}
        self.assertEqual(fixer.routed_changes(changes, routes),
                         {("jellyfin", "j-dreams"): {"title": "Dreams", "mb_album": "x", "mb_track": "y"}})
        self.assertEqual(fixer.describe_changes(changes), {"title": 1, "ids": 1})


if __name__ == "__main__":
    unittest.main()
