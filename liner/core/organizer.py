"""Muziekmappen ordenen als Artiest → Album → nummers.

    Muziek/
      Charlie Parr/
        (2024) Little Sun [24bit-48kHz] FLAC/
          01. Little Sun.flac
          01. Little Sun.lrc
          cover.jpg

Bij meer dan één schijf: '1-01. Titel.flac'. De namen komen uit de tags (maak die dus eerst
gelijk aan MusicBrainz via Controle).

Wat er naast de muziek in een albummap staat (hoezen, scans, .cue, .log …) gaat mee; een
.lrc-bestand met dezelfde naam als een nummer krijgt de nieuwe naam van dat nummer. Mappen die
leeg achterblijven worden opgeruimd. Bestanden die niet duidelijk bij één album horen blijven
staan.

Elke verplaatsing wordt eerst in een logboek gezet (organize-*.json in de datamap), zodat
alles ook na een crash ongedaan gemaakt kan worden. Puur Python, géén GTK.
"""

import json
import os
import re
import shutil
import time
from collections import Counter, defaultdict

from . import paths, tags
from .library import album_key

SOURCE = "folder"
MAX_NAME = 120                                # per map- of bestandsnaam (SMB/Windows kunnen niet veel langer)
_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')   # mag niet in namen op Windows/SMB
LOSSLESS_EXT = {".flac", ".wav", ".aif", ".aiff", ".ape", ".wv", ".alac", ".dsf"}


# ------------------------------------------------------------------- namen


def safe(name, fallback="Onbekend"):
    """Map- of bestandsnaam die overal werkt (ook op een Windows- of SMB-schijf)."""
    name = _FORBIDDEN.sub(lambda m: {"/": "-", "\\": "-", ":": " -", "?": "", "*": "", '"': "'",
                                     "<": "(", ">": ")", "|": "-"}.get(m.group(), ""), str(name or ""))
    name = re.sub(r"\s+", " ", name).strip().rstrip(". ")
    if len(name) > MAX_NAME:
        name = name[:MAX_NAME].rstrip(". ")
    if name in ("", ".", ".."):
        name = fallback
    return name


def quality_label(tracks, ext):
    """'[24bit-96kHz]' voor lossless, '[320kbps]' voor mp3/aac/…; leeg als het onbekend is."""
    if ext.lower() in LOSSLESS_EXT:
        pairs = Counter((t.get("bit_depth"), t.get("sample_rate")) for t in tracks
                        if t.get("bit_depth") and t.get("sample_rate"))
        if not pairs:
            return ""
        bits, rate = pairs.most_common(1)[0][0]
        return f"[{bits}bit-{rate / 1000:g}kHz]"
    rates = Counter(_kbps(t.get("bitrate")) for t in tracks if t.get("bitrate"))
    return f"[{rates.most_common(1)[0][0]}kbps]" if rates else ""


def _kbps(bitrate):
    return bitrate // 1000 if bitrate > 10_000 else bitrate


def album_folder(tracks):
    """'(2024) Little Sun [24bit-48kHz] FLAC'."""
    first = tracks[0]
    album = next((t["album"] for t in tracks if t.get("album")), None) or "Onbekend album"
    year = next((t["year"] for t in tracks if t.get("year")), None)
    ext = Counter(os.path.splitext(t["ref"])[1].lower() for t in tracks).most_common(1)[0][0] or ".?"
    parts = [f"({year})" if year else "", album, quality_label(tracks, ext), ext.lstrip(".").upper()]
    return safe(" ".join(p for p in parts if p), fallback=safe(first.get("album")))


def artist_folder(tracks):
    name = next((t["album_artist"] for t in tracks if t.get("album_artist")), None) or \
        next((t["artist"] for t in tracks if t.get("artist")), None)
    return safe(name, fallback="Onbekende artiest")


def track_file(track, multi_disc):
    """'01. Titel.flac' of '1-01. Titel.flac'."""
    ext = os.path.splitext(track["ref"])[1].lower()
    title = track.get("title") or os.path.splitext(os.path.basename(track["ref"]))[0]
    number = track.get("track_no")
    if number and multi_disc:
        prefix = f"{track.get('disc_no') or 1}-{number:02d}. "
    elif number:
        prefix = f"{number:02d}. "
    else:
        prefix = ""
    return safe(prefix + title, fallback="Nummer")[:MAX_NAME - len(ext)] + ext


# ------------------------------------------------------------------- plannen


def _inside(path, root):
    return os.path.commonpath([os.path.abspath(path), root]) == root


def plan(library, root, adjust=None):
    """Wat er waarheen gaat, zonder iets te verplaatsen.

    adjust(track) → track: de namen zoals ze worden ná het gelijk maken met MusicBrainz
    (zie OrganizePage); zonder adjust gelden de tags zoals ze nu zijn.

    Geeft een dict:
      albums:   [{key, title, artist, old_dirs, new_dir, moves: [(oud, nieuw)], extras: [(oud, nieuw)]}]
                (alleen albums waar iets verandert)
      left:     [bestanden die blijven staan omdat niet duidelijk is bij welk album ze horen]
      skipped:  [mappen met muziek zonder album- of artiesttag; die blijven staan]
      unchanged: aantal albums dat al goed staat
    """
    root = os.path.abspath(root)
    tracks = [t for t in library.tracks_in(SOURCE, root) if _inside(t["ref"], root)]
    if adjust:
        tracks = [adjust(dict(t)) for t in tracks]
    by_album = defaultdict(list)
    for t in tracks:
        by_album[album_key(t.get("album"), t.get("album_artist"), t.get("artist"))].append(t)

    # Welke albums zitten er in welke map? Een map met muziek van meer albums is 'gedeeld'.
    dir_albums = defaultdict(set)
    for key, items in by_album.items():
        for t in items:
            dir_albums[os.path.dirname(t["ref"])].add(key)

    audio = {os.path.abspath(t["ref"]) for t in tracks}
    audio_stems = {os.path.splitext(p)[0] for p in audio}
    targets = {}            # nieuw pad → oud pad (om botsingen te vinden)
    albums, unchanged, claimed, skipped = [], 0, set(), []

    for key, items in sorted(by_album.items(), key=lambda kv: kv[0]):
        # Zonder album- of artiesttag weten we niet waar het heen moet: laten staan.
        if not any(t.get("album") for t in items) or not any(t.get("album_artist") or t.get("artist")
                                                              for t in items):
            skipped.append(os.path.commonpath([os.path.dirname(t["ref"]) for t in items]))
            continue
        items.sort(key=lambda t: (t.get("disc_no") or 1, t.get("track_no") or 10_000, t["ref"]))
        multi_disc = len({t.get("disc_no") or 1 for t in items}) > 1
        new_dir = os.path.join(root, artist_folder(items), album_folder(items))
        moves = []
        for t in items:
            target = _unique(os.path.join(new_dir, track_file(t, multi_disc)), t["ref"], targets)
            moves.append((t["ref"], target))
            lrc_old = os.path.splitext(t["ref"])[0] + ".lrc"
            if os.path.isfile(lrc_old):
                moves.append((lrc_old, _unique(os.path.splitext(target)[0] + ".lrc", lrc_old, targets)))
                claimed.add(os.path.abspath(lrc_old))

        # De albummap: de gezamenlijke bovenmap van de nummers (bijv. 'Album/' boven 'CD1/' en 'CD2/').
        album_dir = os.path.commonpath([os.path.dirname(t["ref"]) for t in items])
        extras = []
        own = all(dir_albums[d] <= {key} for d in dir_albums if _inside(d, album_dir))
        if own and album_dir != root and _inside(album_dir, root):
            for dirpath, _dirs, files in os.walk(album_dir):
                for name in files:
                    old = os.path.abspath(os.path.join(dirpath, name))
                    if old in audio or old in claimed:
                        continue
                    if os.path.splitext(name)[1].lower() == ".lrc" and os.path.splitext(old)[0] in audio_stems:
                        continue   # al geregeld bij het nummer
                    rel = os.path.relpath(old, album_dir)
                    extras.append((old, _unique(os.path.join(new_dir, rel), old, targets)))
                    claimed.add(old)

        changes = [(a, b) for a, b in moves + extras if os.path.abspath(a) != os.path.abspath(b)]
        if not changes:
            unchanged += 1
            continue
        albums.append({
            "key": key,
            "title": next((t["album"] for t in items if t.get("album")), None),
            "artist": artist_folder(items),
            "old_dirs": sorted({os.path.dirname(t["ref"]) for t in items}),
            "new_dir": new_dir,
            "moves": moves,
            "extras": extras,
        })

    # Wat er verder nog in de oude mappen staat (bijv. scans boven 'Disc 1/' en 'Disc 2/' die
    # elk een eigen album zijn), blijft staan.
    left = []
    tops = set()
    for a in albums:
        for d in a["old_dirs"]:
            rel = os.path.relpath(d, root)
            if rel != ".":
                tops.add(os.path.join(root, rel.split(os.sep)[0]))
    for top in tops:
        for dirpath, _dirs, files in os.walk(top):
            for name in files:
                path = os.path.abspath(os.path.join(dirpath, name))
                if path not in audio and path not in claimed:
                    left.append(path)
    # Lege mappen die er al stonden (bijv. van een eerdere ordening) ook opruimen.
    empty = []
    for dirpath, dirs, files in os.walk(root, topdown=False):
        if os.path.abspath(dirpath) != root and not files and all(
                os.path.join(dirpath, d) in empty for d in dirs):
            empty.append(dirpath)
    empty = [d for d in empty if not any(_inside(d, e) and d != e for e in empty)]   # alleen de bovenste
    return {"root": root, "albums": albums, "left": sorted(left), "unchanged": unchanged,
            "skipped": sorted(skipped), "empty": sorted(empty)}


def _unique(target, source, targets):
    """Geen twee bestanden op dezelfde plek: anders ' (2)', ' (3)' … erachter."""
    base, ext = os.path.splitext(target)
    n = 1
    while True:
        taken = targets.get(target.casefold())
        exists = os.path.exists(target) and not _same(target, source)
        if (taken is None or taken == source) and not exists:
            targets[target.casefold()] = source
            return target
        n += 1
        target = f"{base} ({n}){ext}"


def _same(a, b):
    """Hetzelfde bestand? (Op een schijf zonder hoofdlettergevoeligheid is 'a.flac' ook 'A.flac'.)"""
    try:
        return os.path.samefile(a, b)
    except OSError:
        return os.path.abspath(a) == os.path.abspath(b)


# ---------------------------------------------------------------- uitvoeren


def journal_dir():
    return paths.data_dir()


def last_journal():
    """Pad van het laatste logboek dat nog ongedaan gemaakt kan worden, of None."""
    try:
        names = sorted(n for n in os.listdir(journal_dir()) if n.startswith("organize-") and n.endswith(".json"))
    except OSError:
        return None
    return os.path.join(journal_dir(), names[-1]) if names else None


def execute(library, the_plan, progress=None, cancelled=lambda: False, tag_undo=None):
    """Blokkerend. Verplaatst alles volgens het plan en werkt de bibliotheek bij.

    tag_undo: als vooraf tags zijn aangepast (fixer.apply), het plan om die terug te zetten;
    het komt in het logboek, zodat 'ongedaan maken' ook de tags terugzet.
    Geeft (verplaatst, mislukt [(pad, fout)], pad van het logboek, achtergebleven mappen) terug.
    """
    root = the_plan["root"]
    moves = [(a, b) for album in the_plan["albums"] for a, b in album["moves"] + album["extras"]
             if os.path.abspath(a) != os.path.abspath(b)]
    journal = os.path.join(journal_dir(), time.strftime("organize-%Y%m%d-%H%M%S.json"))
    os.makedirs(journal_dir(), exist_ok=True)
    done, failed = [], []
    old_dirs = {os.path.dirname(a) for a, _b in moves} | set(the_plan.get("empty") or [])

    # Eerst naar een tijdelijke naam als het doel nu nog door een ander bestand bezet is
    # (bijv. '01. A.flac' en '02. B.flac' die van plek wisselen).
    sources = {os.path.abspath(a) for a, _b in moves}
    staged = []
    for a, b in moves:
        if os.path.abspath(b) in sources:
            tmp = a + ".liner-tmp"
            staged.append((a, tmp, b))
        else:
            staged.append((a, None, b))

    def save():
        with open(journal + ".tmp", "w", encoding="utf-8") as f:
            json.dump({"root": root, "moves": done,
                       "tags": [[source, ref, fields] for (source, ref), fields in (tag_undo or {}).items()]},
                      f, ensure_ascii=False, indent=1)
        os.replace(journal + ".tmp", journal)

    second = []
    for n, (a, tmp, b) in enumerate(staged):
        if cancelled():
            break
        if progress:
            progress(n, len(staged))
        try:
            if tmp:
                _move(a, tmp)
                done.append([a, tmp])
                second.append((tmp, b, a))
            else:
                _move(a, b)
                done.append([a, b])
            save()
        except OSError as e:
            failed.append((a, str(e)))
    for tmp, b, original in second:
        try:
            _move(tmp, b)
            done[next(i for i, d in enumerate(done) if d[1] == tmp)] = [original, b]
            save()
        except OSError as e:
            failed.append((original, str(e)))

    if tag_undo and not done:
        save()   # alleen tags aangepast: toch een logboek, om ze terug te kunnen zetten
    _update_library(library, [(a, b) for a, b in done])
    remaining = _remove_empty(old_dirs, root)
    if not done and not tag_undo and os.path.exists(journal):
        os.remove(journal)
    return len(done), failed, journal if (done or tag_undo) else None, remaining


def undo(library, journal, progress=None):
    """Blokkerend. Alles uit een logboek terugzetten; geeft (teruggezet, mislukt) terug."""
    with open(journal, encoding="utf-8") as f:
        data = json.load(f)
    root, moves = data["root"], data["moves"]
    tags = {(source, ref): fields for source, ref, fields in data.get("tags") or []}
    done, failed = [], []
    new_dirs = {os.path.dirname(b) for _a, b in moves}
    for n, (a, b) in enumerate(reversed(moves)):
        if progress:
            progress(n, len(moves))
        try:
            _move(b, a)
            done.append((b, a))
        except OSError as e:
            failed.append((b, str(e)))
    _update_library(library, done)
    _remove_empty(new_dirs, root)
    if tags:
        # Pas na het terugzetten van de bestanden: de tags horen bij de oude paden.
        from . import fixer
        _count, tag_failed, _redo = fixer.apply(library, None, tags)
        failed += [(ref, message) for _source, ref, message in tag_failed]
    if not failed:
        os.replace(journal, journal + ".undone")
    return len(done), failed


def _move(a, b):
    if os.path.exists(b) and not _same(a, b):
        raise FileExistsError(f"{b} bestaat al")
    os.makedirs(os.path.dirname(b), exist_ok=True)
    try:
        os.rename(a, b)
    except OSError:
        shutil.move(a, b)   # andere schijf of een netwerkmap die geen rename kent


def _update_library(library, moves):
    """Nieuwe paden in de bibliotheek; luistergegevens en albumcontroles blijven bewaard."""
    audio = [(a, b) for a, b in moves if tags.is_audio(b)]
    library.move_refs(SOURCE, audio)


def _remove_empty(dirs, root, attempts=3):
    """Mappen die leeg zijn geraakt opruimen, van diep naar ondiep, nooit de hoofdmap zelf.

    Een netwerkschijf meldt een map soms nog even als niet leeg: dan een paar keer opnieuw.
    Geeft de lege mappen terug die toch zijn blijven staan.
    """
    candidates = set()
    for d in dirs:
        while d and _inside(d, root) and os.path.abspath(d) != os.path.abspath(root):
            candidates.add(d)
            d = os.path.dirname(d)
    # Ook lege submappen (een lege 'Scans' houdt anders de bovenliggende map vast).
    for d in list(candidates):
        for dirpath, _dirs, _files in os.walk(d):
            candidates.add(dirpath)
    stuck = []
    for d in sorted(candidates, key=len, reverse=True):
        for attempt in range(attempts):
            try:
                if not os.path.isdir(d) or os.listdir(d):
                    break   # al weg, of er staat nog iets in dat blijft
                os.rmdir(d)
                break
            except OSError:
                if attempt == attempts - 1:
                    stuck.append(d)
                else:
                    time.sleep(0.7)
    return stuck
