"""Muziekmappen scannen, ook op een netwerkschijf.

Alleen nieuwe of gewijzigde bestanden (andere grootte of wijzigingstijd) worden opnieuw
gelezen, zodat een tweede scan over het netwerk snel is. Is een map niet bereikbaar, dan
blijven de nummers eruit in de bibliotheek staan.
"""

import os
from concurrent.futures import ThreadPoolExecutor

from .. import tags
from . import SourceUnavailable

SOURCE = "folder"
BATCH = 200


def _walk(root, cancelled):
    for directory, dirs, files in os.walk(root, onerror=None, followlinks=False):
        if cancelled():
            return
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for name in sorted(files):
            if tags.is_audio(name) and not name.startswith("."):
                yield os.path.join(directory, name)


def _stat(path):
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_mtime, st.st_size


def _read(path, stat):
    track = tags.read(path)
    if track is None:
        return None
    track["ref"] = path
    track["mtime"], track["size"] = stat
    track["added"] = stat[0]   # alleen gebruikt bij de eerste keer (zie Library.upsert)
    return track


def scan(library, root, progress=None, cancelled=lambda: False):
    """Blokkerend. Scant één map; geeft (gelezen, ongewijzigd, verwijderd) terug.

    progress(n) wordt af en toe aangeroepen met het aantal bekeken bestanden.
    """
    root = os.path.normpath(root)
    if not os.path.isdir(root):
        raise SourceUnavailable(root)
    prefix = root.rstrip(os.sep) + os.sep
    known = {ref: v for ref, v in library.known(SOURCE).items() if ref.startswith(prefix)}
    seen = set()
    todo = []
    unchanged = 0
    for path in _walk(root, cancelled):
        stat = _stat(path)
        if stat is None:
            continue
        seen.add(path)
        old = known.get(path)
        if old and old[0] == stat[0] and old[1] == stat[1]:
            unchanged += 1
        else:
            todo.append((path, stat))
        if progress and len(seen) % 100 == 0:
            progress(len(seen))
    if cancelled():
        return 0, unchanged, 0

    # Tags lezen in een paar threads: over het netwerk wacht je vooral op de schijf.
    read = 0
    with ThreadPoolExecutor(max_workers=4, thread_name_prefix="liner-scan") as pool:
        for i in range(0, len(todo), BATCH):
            if cancelled():
                break
            chunk = todo[i:i + BATCH]
            tracks = [t for t in pool.map(lambda args: _read(*args), chunk) if t]
            library.upsert(SOURCE, tracks)
            read += len(tracks)
            if progress:
                progress(len(seen))

    # Alleen verwijderen wat écht weg is; bij een onderbroken scan niets.
    removed = [] if cancelled() or not os.path.isdir(root) else [ref for ref in known if ref not in seen]
    library.remove(SOURCE, removed)
    return read, unchanged, len(removed)
