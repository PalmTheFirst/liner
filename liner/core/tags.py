"""Tags en geluidskwaliteit uit muziekbestanden lezen (met mutagen)."""

import base64
import os
import re

import mutagen
from mutagen.easyid3 import EasyID3
from mutagen.flac import Picture
from mutagen.id3 import ID3

AUDIO_EXTENSIONS = {".mp3", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".mp4", ".aac", ".alac",
                    ".wav", ".aif", ".aiff", ".ape", ".wv", ".wma", ".mpc", ".dsf"}
COVER_NAMES = ("cover", "folder", "front", "album", "albumart")
COVER_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")

# Vorbis/FLAC-namen; EasyID3 en EasyMP4 gebruiken dezelfde sleutels.
_MB_KEYS = {
    "mb_track": "musicbrainz_trackid",
    "mb_album": "musicbrainz_albumid",
    "mb_release_group": "musicbrainz_releasegroupid",
    "mb_artist": "musicbrainz_artistid",
}


def is_audio(name):
    return os.path.splitext(name)[1].lower() in AUDIO_EXTENSIONS


def _first(tags, *keys):
    if not tags:
        return None
    for key in keys:
        try:
            value = tags.get(key)
        except (KeyError, ValueError):
            continue
        if isinstance(value, list):
            value = value[0] if value else None
        if value not in (None, ""):
            return str(value).strip()
    return None


def _number(text):
    """'3', '3/12', '03 of 12' → 3."""
    match = re.match(r"\s*(\d+)", text or "")
    return int(match.group(1)) if match else None


def _year(text):
    match = re.search(r"(\d{4})", text or "")
    return int(match.group(1)) if match else None


def open_easy(path):
    """Het bestand met 'easy'-tags (title, artist, album …), voor elk formaat.

    mutagen kent geen easy-modus voor ID3 in WAV en AIFF; dan geeft het gewone ID3-frames
    (TIT2, TPE1 …) terug. Die worden hier in dezelfde easy-weergave gezet als bij MP3, zodat
    lezen en schrijven overal op dezelfde manier werkt. Opslaan gaat via file.save().
    """
    file = mutagen.File(path, easy=True)
    if file is not None:
        attach_easy(file)
    return file


def attach_easy(file):
    """file.easy_tags zetten (opnieuw na file.add_tags())."""
    if isinstance(file.tags, ID3) and not isinstance(file.tags, EasyID3):
        view = EasyID3()
        # Dezelfde frames; file.save() schrijft ze weg. (Privé-attribuut van EasyID3: er is geen
        # openbare manier om een EasyID3 om een bestaande ID3-tag te zetten.)
        view._EasyID3__id3 = file.tags  # pyright: ignore[reportAttributeAccessIssue]
        file.easy_tags = view
    else:
        file.easy_tags = file.tags


# '01 Titel', '01. Titel', '01 - Titel', '1-01 Titel' (schijf-nummer)
_FILENAME = re.compile(r"^\s*(?:(\d{1,2})[-.](?=\d))?(\d{1,3})(?:\s*[.\-_)]\s*|\s+)(.+)$")


def from_filename(name):
    """(schijf, nummer, titel) uit een bestandsnaam zonder extensie, of (None, None, naam)."""
    match = _FILENAME.match(name)
    if not match:
        return None, None, name
    disc, number, title = match.groups()
    return (int(disc) if disc else None), int(number), title.strip()


def read(path):
    """Tags en kwaliteit van één bestand als dict, of None als het geen leesbaar audiobestand is."""
    try:
        easy = open_easy(path)
    except Exception:  # noqa: BLE001 - kapotte bestanden overslaan
        return None
    if easy is None:
        return None
    tags = easy.easy_tags
    info = easy.info
    name = os.path.splitext(os.path.basename(path))[0]
    # Zonder titel of tracknummer in de tags: uit de bestandsnaam ('01 Titel.wav').
    file_disc, file_number, file_title = from_filename(name)
    track = {
        "title": _first(tags, "title") or file_title,
        "artist": _first(tags, "artist"),
        "album": _first(tags, "album"),
        "album_artist": _first(tags, "albumartist", "album artist", "album_artist"),
        "track_no": _number(_first(tags, "tracknumber")) or file_number,
        "disc_no": _number(_first(tags, "discnumber")) or file_disc,
        "year": _year(_first(tags, "date", "originaldate", "year")),
        "genre": _first(tags, "genre"),
        "duration": float(getattr(info, "length", 0) or 0),
        "codec": _codec(easy, path),
        "bitrate": int(getattr(info, "bitrate", 0) or 0) or None,
        "sample_rate": int(getattr(info, "sample_rate", 0) or 0) or None,
        "bit_depth": int(getattr(info, "bits_per_sample", 0) or 0) or None,
    }
    for column, key in _MB_KEYS.items():
        track[column] = _first(tags, key)
    return track


def _codec(file, path):
    kind = type(file).__name__.replace("Easy", "")
    mapping = {"MP3": "MP3", "FLAC": "FLAC", "OggVorbis": "Vorbis", "OggOpus": "Opus", "MP4": "AAC",
               "WAVE": "WAV", "AIFF": "AIFF", "MonkeysAudio": "APE", "WavPack": "WavPack", "ASF": "WMA",
               "Musepack": "Musepack", "DSF": "DSD"}
    codec = mapping.get(kind) or os.path.splitext(path)[1].lstrip(".").upper()
    if codec == "AAC" and getattr(file.info, "codec", "").startswith("alac"):
        codec = "ALAC"
    return codec


def embedded_cover(path):
    """Bytes van de ingebedde albumhoes, of None."""
    try:
        file = mutagen.File(path)
    except Exception:  # noqa: BLE001
        return None
    if file is None:
        return None
    pictures = getattr(file, "pictures", None)  # FLAC
    if pictures:
        front = [p for p in pictures if p.type == 3]
        return (front or pictures)[0].data
    tags = file.tags
    if tags is None:
        return None
    if hasattr(tags, "getall"):  # ID3
        frames = tags.getall("APIC")
        if frames:
            front = [f for f in frames if f.type == 3]
            return (front or frames)[0].data
    covers = tags.get("covr") if hasattr(tags, "get") else None  # MP4
    if covers:
        return bytes(covers[0])
    blocks = tags.get("metadata_block_picture") if hasattr(tags, "get") else None  # Ogg
    if blocks:
        try:
            return Picture(base64.b64decode(blocks[0])).data
        except (ValueError, TypeError):
            return None
    return None


def folder_cover(directory):
    """Pad van cover.jpg / folder.png / … in deze map, of None."""
    try:
        names = os.listdir(directory)
    except OSError:
        return None
    by_lower = {n.lower(): n for n in names}
    for stem in COVER_NAMES:
        for ext in COVER_EXTENSIONS:
            if stem + ext in by_lower:
                return os.path.join(directory, by_lower[stem + ext])
    return None


def embedded_lyrics(path):
    """Songtekst die in het bestand zelf staat (tekst, mogelijk in LRC-vorm), of None."""
    try:
        file = mutagen.File(path)
    except Exception:  # noqa: BLE001
        return None
    tags = getattr(file, "tags", None) if file is not None else None
    if not tags:
        return None
    if hasattr(tags, "getall"):  # ID3
        frames = tags.getall("USLT")
        return frames[0].text if frames and frames[0].text.strip() else None
    for key in ("lyrics", "LYRICS", "unsyncedlyrics", "UNSYNCEDLYRICS", "\xa9lyr"):
        try:
            value = tags.get(key)
        except (KeyError, ValueError):
            continue
        if isinstance(value, list):
            value = value[0] if value else None
        if value and str(value).strip():
            return str(value)
    return None
