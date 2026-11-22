"""Een album uit je bibliotheek vergelijken met MusicBrainz en de uitkomst bewaren."""

import time

from . import compare, musicbrainz


def check_album(library, album_key):
    """Blokkerend (netwerk). Geeft een dict met release, zekerheid, kandidaten en verschillen.

    Zonder gevonden release is 'release' None.
    """
    tracks = library.album_tracks(album_key)
    if not tracks:
        return None
    first = tracks[0]
    album = next((t["album"] for t in tracks if t.get("album")), None)
    artist = next((t["album_artist"] for t in tracks if t.get("album_artist")), None) or first.get("artist")
    mb_album = next((t["mb_album"] for t in tracks if t.get("mb_album")), None)
    mb_group = next((t["mb_release_group"] for t in tracks if t.get("mb_release_group")), None)
    saved = library.check(album_key) or {}

    rel, confidence, candidates = musicbrainz.find(tracks, album, artist, mb_album, mb_group, saved.get("chosen"))
    result = {"album_key": album_key, "release": None, "confidence": confidence, "candidates": candidates,
              "chosen": saved.get("chosen"), "comparison": None}
    if rel:
        comparison = compare.compare_album(tracks, rel)
        result["release"] = {k: v for k, v in rel.items() if k != "tracks"}
        result["release"]["tracks"] = rel["tracks"]
        result["comparison"] = comparison
        different, minor, missing = compare.summary(comparison)
    else:
        different = minor = missing = None
    library.save_check(album_key, rel["id"] if rel else None, confidence, different, minor, missing, time.time())
    return result
