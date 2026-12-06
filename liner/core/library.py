"""De bibliotheek: alle nummers uit alle bronnen in één SQLite-database.

Elk nummer hoort bij een bron ('folder' of 'jellyfin') en heeft binnen die bron een
verwijzing (ref): het pad van het bestand, of het item-ID op de Jellyfin-server.
Staat hetzelfde album in meerdere bronnen, dan toont Liner het één keer; bij dubbele
nummers gaat het lokale bestand voor.
"""

import os
import sqlite3
import threading

from . import paths

COLUMNS = ("title", "artist", "album", "album_artist", "track_no", "disc_no", "year", "genre",
           "duration", "codec", "bitrate", "sample_rate", "bit_depth",
           "mb_track", "mb_album", "mb_release_group", "mb_artist",
           "mtime", "size", "art")
# Luistergegevens: bij Jellyfin komen ze van de server, bij mappen houdt Liner ze zelf bij.
STATS = ("play_count", "last_played", "added")

FORGOTTEN_AFTER = 45 * 86400   # 'lang niet gehoord' na zoveel seconden


def album_key(album, album_artist, artist):
    """Groepeersleutel: albumartiest (of artiest) + albumtitel, zonder hoofdletters."""
    who = (album_artist or artist or "").strip().casefold()
    return f"{who}\x1f{(album or '').strip().casefold()}"


def _sort_text(text):
    text = (text or "").strip().casefold()
    for prefix in ("the ", "de ", "het "):
        if text.startswith(prefix):
            return text[len(prefix):]
    return text


class Library:
    def __init__(self, path=None):
        self.path = os.path.abspath(path or os.path.join(paths.data_dir(), "library.db"))
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock, self._db:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute(f"CREATE TABLE IF NOT EXISTS tracks (id INTEGER PRIMARY KEY, source TEXT NOT NULL, "
                             f"ref TEXT NOT NULL, {', '.join(COLUMNS)}, album_key TEXT, UNIQUE (source, ref))")
            self._db.execute("CREATE INDEX IF NOT EXISTS tracks_album ON tracks (album_key)")
            existing = {r["name"] for r in self._db.execute("PRAGMA table_info(tracks)")}
            for column in STATS:
                if column not in existing:
                    self._db.execute(f"ALTER TABLE tracks ADD COLUMN {column}")
            # Uitkomst van de laatste vergelijking met MusicBrainz per album.
            self._db.execute("CREATE TABLE IF NOT EXISTS checks (album_key TEXT PRIMARY KEY, release_id TEXT, "
                             "confidence INTEGER, different INTEGER, minor INTEGER, missing INTEGER, "
                             "chosen TEXT, checked REAL)")

    def close(self):
        with self._lock:
            self._db.close()

    # ---------------------------------------------------------------- schrijven

    def known(self, source):
        """{ref: (mtime, size)} voor een bron; om ongewijzigde bestanden over te slaan."""
        with self._lock:
            rows = self._db.execute("SELECT ref, mtime, size FROM tracks WHERE source = ?", (source,))
            return {r["ref"]: (r["mtime"], r["size"]) for r in rows}

    def upsert(self, source, tracks):
        """tracks: lijst met dicts die minstens 'ref' bevatten.

        Luistergegevens die niet worden meegegeven (None) blijven staan; 'added' wordt alleen
        de eerste keer gezet.
        """
        names = ("source", "ref", *COLUMNS, "album_key", *STATS)
        sql = (f"INSERT INTO tracks ({', '.join(names)}) VALUES ({', '.join('?' * len(names))}) "
               f"ON CONFLICT (source, ref) DO UPDATE SET "
               + ", ".join(f"{c} = excluded.{c}" for c in (*COLUMNS, "album_key"))
               + ", play_count = COALESCE(excluded.play_count, play_count)"
               + ", last_played = COALESCE(excluded.last_played, last_played)"
               + ", added = COALESCE(added, excluded.added)")
        rows = []
        for t in tracks:
            key = album_key(t.get("album"), t.get("album_artist"), t.get("artist"))
            rows.append((source, t["ref"], *(t.get(c) for c in COLUMNS), key, *(t.get(c) for c in STATS)))
        with self._lock, self._db:
            self._db.executemany(sql, rows)

    def remove(self, source, refs):
        refs = list(refs)
        with self._lock, self._db:
            for i in range(0, len(refs), 500):
                chunk = refs[i:i + 500]
                self._db.execute(f"DELETE FROM tracks WHERE source = ? AND ref IN ({', '.join('?' * len(chunk))})",
                                 (source, *chunk))

    def remove_under(self, source, prefix):
        """Alle nummers van een bron onder een map (als de gebruiker een map verwijdert)."""
        prefix = prefix.rstrip("/\\")
        with self._lock, self._db:
            self._db.execute("DELETE FROM tracks WHERE source = ? AND (ref = ? OR substr(ref, 1, ?) IN (?, ?))",
                             (source, prefix, len(prefix) + 1, prefix + "/", prefix + "\\"))

    def clear_source(self, source):
        with self._lock, self._db:
            self._db.execute("DELETE FROM tracks WHERE source = ?", (source,))

    # ------------------------------------------------------------------- lezen

    def count(self):
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM tracks").fetchone()[0]

    def albums(self):
        """Eén dict per album, gesorteerd op artiest en jaar."""
        sql = """
            SELECT album_key,
                   MAX(album) AS album,
                   COALESCE(MAX(album_artist), MAX(artist)) AS artist,
                   MIN(year) AS year,
                   COUNT(*) AS tracks,
                   GROUP_CONCAT(DISTINCT source) AS sources,
                   MIN(CASE WHEN source = 'folder' THEN ref END) AS first_file,
                   MAX(CASE WHEN source = 'jellyfin' THEN art END) AS jellyfin_art,
                   MAX(mb_release_group) AS mb_release_group,
                   MAX(mb_album) AS mb_album,
                   MAX(added) AS added,
                   COALESCE(SUM(play_count), 0) AS plays,
                   MAX(last_played) AS last_played
            FROM tracks GROUP BY album_key
        """
        with self._lock:
            albums = [dict(r) for r in self._db.execute(sql)]
        albums.sort(key=lambda a: (not a["album"], _sort_text(a["artist"]), a["year"] or 0, _sort_text(a["album"])))
        return albums

    def album_tracks(self, key):
        with self._lock:
            rows = [dict(r) for r in self._db.execute("SELECT * FROM tracks WHERE album_key = ?", (key,))]
        # Dubbelen (zelfde schijf, nummer en titel) maar één keer; lokaal gaat voor.
        rows.sort(key=lambda t: t["source"] != "folder")
        seen, unique = set(), []
        for t in rows:
            ident = (t["disc_no"] or 1, t["track_no"], (t["title"] or "").casefold())
            if ident in seen:
                continue
            seen.add(ident)
            unique.append(t)
        unique.sort(key=lambda t: (t["disc_no"] or 1, t["track_no"] or 10_000, _sort_text(t["title"])))
        return unique

    # -------------------------------------------------------------- controles

    def save_check(self, key, release_id, confidence, different, minor, missing, checked):
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO checks (album_key, release_id, confidence, different, minor, missing, checked) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (album_key) DO UPDATE SET release_id = excluded.release_id, "
                "confidence = excluded.confidence, different = excluded.different, minor = excluded.minor, "
                "missing = excluded.missing, checked = excluded.checked",
                (key, release_id, confidence, different, minor, missing, checked))

    def choose_release(self, key, release_id):
        """De gebruiker kiest zelf de juiste release (None = weer automatisch)."""
        with self._lock, self._db:
            self._db.execute("INSERT INTO checks (album_key, chosen) VALUES (?, ?) "
                             "ON CONFLICT (album_key) DO UPDATE SET chosen = excluded.chosen", (key, release_id))

    def move_check(self, old_key, new_key):
        """Albumtitel of -artiest aangepast: de gekozen release gaat mee naar de nieuwe sleutel."""
        if old_key == new_key:
            return
        with self._lock, self._db:
            self._db.execute("DELETE FROM checks WHERE album_key = ? AND EXISTS "
                             "(SELECT 1 FROM checks WHERE album_key = ?)", (new_key, old_key))
            self._db.execute("UPDATE checks SET album_key = ? WHERE album_key = ?", (new_key, old_key))

    def tracks_in(self, source, folder):
        """Alle nummers van een bron onder een map."""
        prefix = folder.rstrip("/\\")
        with self._lock:
            rows = self._db.execute("SELECT * FROM tracks WHERE source = ? AND substr(ref, 1, ?) IN (?, ?)",
                                    (source, len(prefix) + 1, prefix + "/", prefix + "\\"))
            return [dict(r) for r in rows]

    def move_refs(self, source, moves):
        """Bestanden zijn verplaatst: [(oud pad, nieuw pad)]. Luistergegevens blijven staan."""
        with self._lock, self._db:
            for old, new in moves:
                self._db.execute("DELETE FROM tracks WHERE source = ? AND ref = ? AND ? != ?", (source, new, old, new))
                self._db.execute("UPDATE tracks SET ref = ? WHERE source = ? AND ref = ?", (new, source, old))

    def counterpart(self, source, ref, other):
        """Hetzelfde nummer in een andere bron (bijv. het bestand bij een Jellyfin-item), of None.

        Gekoppeld op album, schijf, tracknummer en titel; lukt dat niet, dan op album en titel.
        """
        track = self.find(source, ref)
        if not track:
            return None
        with self._lock:
            rows = [dict(r) for r in self._db.execute(
                "SELECT * FROM tracks WHERE source = ? AND album_key = ?", (other, track["album_key"]))]
        title = (track["title"] or "").casefold()
        exact = [r for r in rows if (r["disc_no"] or 1) == (track["disc_no"] or 1)
                 and r["track_no"] == track["track_no"] and (r["title"] or "").casefold() == title]
        if len(exact) == 1:
            return exact[0]
        loose = [r for r in rows if (r["title"] or "").casefold() == title]
        return loose[0] if len(loose) == 1 else None

    def find(self, source, ref):
        with self._lock:
            row = self._db.execute("SELECT * FROM tracks WHERE source = ? AND ref = ?", (source, ref)).fetchone()
        return dict(row) if row else None

    def check(self, key):
        with self._lock:
            row = self._db.execute("SELECT * FROM checks WHERE album_key = ?", (key,)).fetchone()
        return dict(row) if row else None

    def checks(self):
        with self._lock:
            return {r["album_key"]: dict(r) for r in self._db.execute("SELECT * FROM checks")}

    # -------------------------------------------------------------- luisteren

    def track(self, track_id):
        with self._lock:
            row = self._db.execute("SELECT * FROM tracks WHERE id = ?", (track_id,)).fetchone()
        return dict(row) if row else None

    def record_play(self, track_id, when):
        """Eén keer beluisterd (aangeroepen als een nummer voor een groot deel gespeeld is)."""
        with self._lock, self._db:
            self._db.execute("UPDATE tracks SET play_count = COALESCE(play_count, 0) + 1, last_played = ? "
                             "WHERE id = ?", (when, track_id))

    def top_tracks(self, limit=12):
        with self._lock:
            rows = self._db.execute("SELECT * FROM tracks WHERE play_count > 0 "
                                    "ORDER BY play_count DESC, last_played DESC LIMIT ?", (limit,))
            return [dict(r) for r in rows]

    def recent_tracks(self, limit=12):
        with self._lock:
            rows = self._db.execute("SELECT * FROM tracks WHERE last_played IS NOT NULL "
                                    "ORDER BY last_played DESC LIMIT ?", (limit,))
            return [dict(r) for r in rows]

    def top_artists(self, limit=8):
        """[(naam, MusicBrainz-ID, gewicht)]: meest beluisterd, of anders de meeste nummers."""
        sql = """
            SELECT COALESCE(album_artist, artist) AS name, MAX(mb_artist) AS mbid,
                   COALESCE(SUM(play_count), 0) AS plays, COUNT(*) AS tracks
            FROM tracks WHERE COALESCE(album_artist, artist) IS NOT NULL
            GROUP BY lower(COALESCE(album_artist, artist))
        """
        with self._lock:
            rows = [dict(r) for r in self._db.execute(sql)]
        played = any(r["plays"] for r in rows)
        rows.sort(key=lambda r: (r["plays"], r["tracks"]) if played else (r["tracks"], 0), reverse=True)
        return [(r["name"], r["mbid"], r["plays"] if played else r["tracks"]) for r in rows[:limit]]

    def artist_names(self):
        with self._lock:
            rows = self._db.execute("SELECT DISTINCT COALESCE(album_artist, artist) FROM tracks")
            return {r[0] for r in rows if r[0]}

    def home(self, now, limit=16):
        """Alles voor de startpagina in één keer: {recent, added, forgotten, never}."""
        albums = [a for a in self.albums() if a["album"]]
        recent = sorted((a for a in albums if a["last_played"]), key=lambda a: a["last_played"], reverse=True)
        added = sorted((a for a in albums if a["added"]), key=lambda a: a["added"], reverse=True)
        forgotten = sorted((a for a in albums if a["last_played"] and now - a["last_played"] > FORGOTTEN_AFTER),
                           key=lambda a: a["plays"], reverse=True)
        never = [a for a in albums if not a["plays"]]
        return {"recent": recent[:limit], "added": added[:limit], "forgotten": forgotten[:limit], "never": never}

    # --------------------------------------------------------------- artiesten

    def artists(self):
        """Eén dict per albumartiest: naam, MusicBrainz-ID, albums, nummers, keer beluisterd."""
        sql = """
            SELECT MAX(COALESCE(album_artist, artist)) AS name, MAX(mb_artist) AS mbid,
                   COUNT(DISTINCT album_key) AS albums, COUNT(*) AS tracks,
                   COALESCE(SUM(play_count), 0) AS plays,
                   MAX(CASE WHEN source = 'jellyfin' THEN 1 ELSE 0 END) AS on_jellyfin
            FROM tracks WHERE COALESCE(album_artist, artist) IS NOT NULL
            GROUP BY lower(COALESCE(album_artist, artist))
        """
        with self._lock:
            rows = [dict(r) for r in self._db.execute(sql)]
        rows.sort(key=lambda a: _sort_text(a["name"]))
        return rows

    def artist(self, name):
        key = (name or "").casefold()
        return next((a for a in self.artists() if a["name"].casefold() == key), None)

    def artist_albums(self, name):
        key = (name or "").casefold()
        albums = [a for a in self.albums() if (a["artist"] or "").casefold() == key]
        albums.sort(key=lambda a: (-(a["year"] or 0), _sort_text(a["album"])))
        return albums

    def artist_tracks(self, name, limit=None):
        """Alle nummers van (of met) deze artiest, meest beluisterd eerst."""
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM tracks WHERE lower(COALESCE(album_artist, artist)) = lower(?) OR lower(artist) = lower(?) "
                "ORDER BY COALESCE(play_count, 0) DESC, last_played DESC, album, disc_no, track_no",
                (name, name))
            tracks = [dict(r) for r in rows]
        return tracks[:limit] if limit else tracks
