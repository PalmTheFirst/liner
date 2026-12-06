"""Verschillen met MusicBrainz overnemen: tags gelijk maken aan de gekozen release.

Werkwijze:
  1. options(result) zet de uitkomst van checker.check_album om in een lijst met mogelijke
     wijzigingen; elke wijziging heeft een id, zodat de interface ze apart kan aanvinken.
  2. plan(result, gekozen ids) maakt daar per nummer één lijst met nieuwe waarden van.
  3. apply(...) schrijft ze weg: in het bestand zelf (mutagen) of op de Jellyfin-server
     (alleen met een beheerdersaccount), en leest de nummers daarna opnieuw in.
     Het geeft ook een plan terug waarmee alles weer ongedaan gemaakt kan worden.

Puur Python, géén GTK.
"""

import os

from . import compare
from .library import album_key
from .tags import attach_easy, open_easy

# Velden van Liner → sleutels in mutagen's 'easy'-tags (ID3, MP4, Vorbis/FLAC gebruiken dezelfde namen).
TAG_KEYS = {
    "title": "title",
    "artist": "artist",
    "album": "album",
    "album_artist": "albumartist",
    "track_no": "tracknumber",
    "disc_no": "discnumber",
    "year": "date",
    "mb_album": "musicbrainz_albumid",
    "mb_release_group": "musicbrainz_releasegroupid",
    "mb_track": "musicbrainz_trackid",          # zoals Picard: de opname (recording)
    "mb_release_track": "musicbrainz_releasetrackid",
}
TEXT_FIELDS = ("title", "artist", "album", "album_artist")
ID_FIELDS = ("mb_album", "mb_release_group", "mb_track", "mb_release_track")


class WriteError(Exception):
    pass


# ------------------------------------------------------------------ plannen


def options(result):
    """Alle mogelijke wijzigingen voor een album.

    [{id, scope: 'album'|'track', field, ours, theirs, kind, track (bij 'track'), refs: [(source, ref)]}]
    Plus één optie 'ids' om de MusicBrainz-ID's van de release in de tags te zetten.
    """
    comparison = result["comparison"]
    release = result["release"]
    tracks = comparison["tracks"]
    every = [(t["source"], t["ref"]) for t in tracks] + [(e["source"], e["ref"]) for e in comparison["extra"]]
    found = []
    for d in comparison["album"]:
        found.append({"id": f"album:{d['field']}", "scope": "album", "field": d["field"], "ours": d["ours"],
                      "theirs": d["theirs"], "kind": d["kind"], "refs": every})
    for t in tracks:
        for d in t["diffs"]:
            found.append({"id": f"track:{t['source']}:{t['ref']}:{d['field']}", "scope": "track", "field": d["field"],
                          "ours": d["ours"], "theirs": d["theirs"], "kind": d["kind"], "track": t,
                          "refs": [(t["source"], t["ref"])]})
    # MusicBrainz-ID's (en wat er verder aan tags ontbreekt): dan vindt Liner (en Jellyfin,
    # Picard …) later meteen de juiste release.
    if tracks and any(not t.get("mb_album") or t.get("mb_album") != release["id"] for t in tracks):
        found.append({"id": "album:ids", "scope": "album", "field": "ids", "ours": None,
                      "theirs": release["id"], "kind": "missing", "refs": [(t["source"], t["ref"]) for t in tracks]})
    return found


def plan(result, chosen):
    """{(source, ref): {veld: nieuwe waarde}} voor de aangevinkte wijzigingen (ids)."""
    chosen = set(chosen)
    release = result["release"]
    comparison = result["comparison"]
    by_ref = {(t["source"], t["ref"]): t for t in comparison["tracks"]}
    all_options = options(result)
    # Velden met een verschil: daar beslist de gebruiker zelf (aangevinkt of niet).
    album_diffs = {o["field"] for o in all_options if o["scope"] == "album"}
    track_diffs = {(o["refs"][0], o["field"]) for o in all_options if o["scope"] == "track"}
    multi_disc = (release.get("disc_count") or 1) > 1
    changes = {}
    for option in all_options:
        if option["id"] not in chosen:
            continue
        for key in option["refs"]:
            fields = changes.setdefault(key, {})
            if option["field"] != "ids":
                fields[option["field"]] = option["theirs"]
                continue
            fields["mb_album"] = release["id"]
            if release.get("release_group"):
                fields["mb_release_group"] = release["release_group"]
            theirs = (by_ref.get(key) or {}).get("theirs") or {}
            if theirs.get("recording"):
                fields["mb_track"] = theirs["recording"]
            if theirs.get("id"):
                fields["mb_release_track"] = theirs["id"]
            # Tags die nu ontbreken (bijv. een titel die alleen in de bestandsnaam staat) ook
            # invullen. Waar geen verschil is, is de waarde gelijk aan MusicBrainz: dan is
            # opnieuw schrijven onschuldig.
            year = compare.release_year(release)
            for field, value in (("album", release.get("title")), ("album_artist", release.get("artist")),
                                 ("year", year)):
                if value and field not in album_diffs:
                    fields.setdefault(field, value)
            for field, value in (("title", theirs.get("title")), ("track_no", theirs.get("number")),
                                 ("disc_no", theirs.get("disc") if multi_disc else None)):
                if value and (key, field) not in track_diffs:
                    fields.setdefault(field, value)
    return changes


# ------------------------------------------------------------------- waarheen

# Waar Liner de wijzigingen opslaat (instelling 'write_target'):
#   auto      in het bestand als Liner dat kan bereiken (lokaal of op een netwerkschijf), anders in Jellyfin
#   files     alleen in de muziekbestanden zelf (blijvend; elke speler ziet het)
#   jellyfin  alleen in de database van de Jellyfin-server (de bestanden blijven zoals ze zijn)
TARGETS = ("auto", "files", "jellyfin")

# Waarom een nummer niet aangepast kan worden met het gekozen doel.
NO_FILE = "no_file"            # Liner kent alleen het Jellyfin-item, niet het bestand
NO_JELLYFIN = "no_jellyfin"    # het nummer staat niet (herkenbaar) in Jellyfin
NOT_ADMIN = "not_admin"        # Jellyfin vereist een beheerdersaccount


def route(library, keys, target, jellyfin_admin):
    """Per nummer (source, ref) het echte doel: {sleutel: (source, ref) of None}, {sleutel: reden}."""
    routed, why = {}, {}
    for key in keys:
        source, ref = key
        if target == "auto":
            if source == "folder":
                routed[key] = key
            elif jellyfin_admin:
                routed[key] = key
            else:
                routed[key], why[key] = None, NOT_ADMIN
            continue
        want = "folder" if target == "files" else "jellyfin"
        if source == want:
            found = key
        else:
            other = library.counterpart(source, ref, want)
            found = (want, other["ref"]) if other else None
        if found is None:
            routed[key], why[key] = None, NO_FILE if want == "folder" else NO_JELLYFIN
        elif want == "jellyfin" and not jellyfin_admin:
            routed[key], why[key] = None, NOT_ADMIN
        else:
            routed[key] = found
    return routed, why


def routed_changes(changes, routes):
    """Het plan met de sleutels van het echte doel; wat niet kan, valt weg."""
    out = {}
    for key, fields in changes.items():
        target = routes.get(key)
        if target is not None:
            out.setdefault(target, {}).update(fields)
    return out


def describe_changes(changes):
    """Hoe vaak elk veld verandert: {veld: aantal} (de MusicBrainz-ID's tellen samen als 'ids')."""
    counts = {}
    for fields in changes.values():
        seen = set()
        for field in fields:
            name = "ids" if field in ID_FIELDS else field
            if name not in seen:
                counts[name] = counts.get(name, 0) + 1
                seen.add(name)
    return counts


# ---------------------------------------------------------------- bestanden


def _set(easy, key, value):
    """Eén easy-tag zetten; False als dit bestandstype die tag niet kent."""
    try:
        if value in (None, ""):
            if key in easy:
                del easy[key]
        else:
            easy[key] = [str(value)]
        return True
    except (KeyError, ValueError, TypeError):
        return False


def _with_total(old, number):
    """Tracknummer '3/12' blijft in dezelfde vorm: '4/12'."""
    old = (old or [""])[0] if isinstance(old, list) else (old or "")
    if "/" in str(old):
        return f"{number}/{str(old).split('/', 1)[1]}"
    return str(number)


def read_fields(path, fields):
    """De huidige waarden in het bestand (voor 'ongedaan maken')."""
    try:
        easy = open_easy(path)
    except Exception as e:  # noqa: BLE001
        raise WriteError(str(e)) from e
    if easy is None:
        raise WriteError("unsupported file")
    old = {}
    for field in fields:
        values = easy.easy_tags.get(TAG_KEYS[field]) if easy.easy_tags is not None else None
        old[field] = values[0] if values else None
    return old


def write_file(path, fields):
    """Tags in een bestand aanpassen. fields: {veld: waarde}; None = tag weghalen."""
    try:
        easy = open_easy(path)
        if easy is not None and easy.tags is None:
            easy.add_tags()
            attach_easy(easy)
    except Exception as e:  # noqa: BLE001
        raise WriteError(str(e)) from e
    if easy is None:
        raise WriteError("unsupported file")
    tags = easy.easy_tags
    skipped = []
    for field, value in fields.items():
        key = TAG_KEYS[field]
        if field in ("track_no", "disc_no") and isinstance(value, int):
            value = _with_total(tags.get(key), value)   # bij ongedaan maken staat er al '3/12'

        if not _set(tags, key, value):
            # Bijv. MP4 kent geen release-group-ID: overslaan, het belangrijkste staat er wel in.
            if field in ID_FIELDS:
                continue
            skipped.append(field)
    if skipped:
        raise WriteError(f"cannot write {', '.join(skipped)}")
    try:
        easy.save()
    except Exception as e:  # noqa: BLE001 - alleen-lezen, schijf weg …
        raise WriteError(str(e)) from e


# ------------------------------------------------------------------ jellyfin


def _jellyfin_fields(item, fields):
    """Een volledig Jellyfin-item (BaseItemDto) aanpassen; geeft het aangepaste item terug."""
    item = dict(item)
    if "title" in fields:
        item["Name"] = fields["title"]
    if "album" in fields:
        item["Album"] = fields["album"]
    if "album_artist" in fields:
        name = fields["album_artist"]
        item["AlbumArtist"] = name
        item["AlbumArtists"] = [{"Name": name}]
    if "artist" in fields:
        name = fields["artist"]
        item["Artists"] = [name]
        item["ArtistItems"] = [{"Name": name}]
    if "track_no" in fields:
        item["IndexNumber"] = fields["track_no"]
    if "disc_no" in fields:
        item["ParentIndexNumber"] = fields["disc_no"]
    if "year" in fields:
        item["ProductionYear"] = fields["year"]
    ids = dict(item.get("ProviderIds") or {})
    for field, key in (("mb_album", "MusicBrainzAlbum"), ("mb_release_group", "MusicBrainzReleaseGroup"),
                       ("mb_release_track", "MusicBrainzTrack")):
        if fields.get(field):
            ids[key] = fields[field]
    item["ProviderIds"] = ids
    return item


_JELLYFIN_FROM_ITEM = {
    "title": lambda i: i.get("Name"),
    "album": lambda i: i.get("Album"),
    "album_artist": lambda i: i.get("AlbumArtist"),
    "artist": lambda i: (i.get("Artists") or [None])[0],
    "track_no": lambda i: i.get("IndexNumber"),
    "disc_no": lambda i: i.get("ParentIndexNumber"),
    "year": lambda i: i.get("ProductionYear"),
    "mb_album": lambda i: (i.get("ProviderIds") or {}).get("MusicBrainzAlbum"),
    "mb_release_group": lambda i: (i.get("ProviderIds") or {}).get("MusicBrainzReleaseGroup"),
    "mb_release_track": lambda i: (i.get("ProviderIds") or {}).get("MusicBrainzTrack"),
    "mb_track": lambda i: None,   # Jellyfin bewaart de opname-ID niet apart
}


# ------------------------------------------------------------------ toepassen


def apply(library, client, changes, progress=None):
    """Blokkerend. Wijzigingen wegschrijven en de bibliotheek bijwerken.

    Geeft (gelukt, mislukt, ongedaan) terug:
      gelukt:   aantal nummers
      mislukt:  [(source, ref, foutmelding)]
      ongedaan: plan in dezelfde vorm als changes, om alles terug te zetten
    """
    done, failed, undo = 0, [], {}
    jellyfin_refs = []
    for n, ((source, ref), fields) in enumerate(changes.items()):
        if progress:
            progress(n, len(changes))
        try:
            if source == "folder":
                undo[(source, ref)] = read_fields(ref, fields)
                write_file(ref, fields)
                _reread(library, ref)
            elif source == "jellyfin":
                if client is None:
                    raise WriteError("Jellyfin is not connected")
                item = client.item(ref)
                undo[(source, ref)] = {f: _JELLYFIN_FROM_ITEM[f](item) for f in fields}
                client.update_item(ref, _jellyfin_fields(item, fields))
                jellyfin_refs.append(ref)
            else:
                raise WriteError(f"unknown source {source}")
            done += 1
        except Exception as e:  # noqa: BLE001 - per nummer melden, de rest gaat door
            undo.pop((source, ref), None)
            failed.append((source, ref, str(e)))
    if jellyfin_refs:
        from .sources import jellyfin as jellyfin_source
        library.upsert("jellyfin", [jellyfin_source._track(i) for i in client.items(jellyfin_refs)])
    return done, failed, undo


def _reread(library, path):
    """Een bestand opnieuw inlezen nadat de tags zijn aangepast."""
    from .sources import folder

    stat = os.stat(path)
    track = folder._read(path, (stat.st_mtime, stat.st_size))
    if track:
        library.upsert(folder.SOURCE, [track])


def new_album_key(library, changes, old_key):
    """De albumsleutel na de wijzigingen (die verandert als albumtitel of -artiest anders wordt)."""
    for (source, ref) in changes:
        track = library.find(source, ref)
        if track:
            return album_key(track.get("album"), track.get("album_artist"), track.get("artist"))
    return old_key
