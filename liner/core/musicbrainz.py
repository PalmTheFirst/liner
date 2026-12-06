"""Albums opzoeken op MusicBrainz (musicbrainz.org/doc/MusicBrainz_API).

Heeft een album al een MusicBrainz-ID (uit de tags of van Jellyfin), dan wordt die release
gebruikt. Anders zoekt Liner op albumtitel en artiest, haalt de beste kandidaten op en kiest
de release waarvan de nummers (titels, volgorde en duur) het best bij jouw album passen.

MusicBrainz staat één verzoek per seconde toe (zie http.HOST_INTERVAL); antwoorden worden
30 dagen bewaard, dus een tweede keer vergelijken gaat zonder netwerk.
"""

import re
import urllib.error

from . import http
from .compare import match_tracks, similarity

API = "https://musicbrainz.org/ws/2"
SITE = "https://musicbrainz.org"
SEARCH_LIMIT = 15
LOOKUPS = 4          # zoveel kandidaten worden in detail bekeken
INC = "recordings+artist-credits+release-groups+media"

_LUCENE = re.compile(r'([+\-&|!(){}\[\]^"~*?:\\/])')


def _lucene(text):
    return _LUCENE.sub(r"\\\1", text or "")


def _get(path, **params):
    params["fmt"] = "json"
    key = f"mb:{path}?" + "&".join(f"{k}={v}" for k, v in sorted(params.items()))
    return http.cached(key, lambda: http.get_json(f"{API}/{path}", params))


def credit(artist_credit):
    """'Artiest feat. Ander' uit een MusicBrainz artist-credit.

    Met de vaste naam van elke artiest, niet de naam zoals die op deze release staat: op
    'How to Catch a Falling Knife' staat bijvoorbeeld 'gigi', maar de artiest heet 'Gigi Perez'.
    Zo komen alle albums van een artiest onder dezelfde naam (net als Picards 'standardize
    artist names').
    """
    return "".join(((c.get("artist") or {}).get("name") or c.get("name") or "") + (c.get("joinphrase") or "")
                   for c in artist_credit or [])


def _summary(release):
    """Korte beschrijving van een release (ook voor de keuzelijst met andere versies)."""
    media = release.get("media") or []
    formats = sorted({m.get("format") for m in media if m.get("format")})
    group = release.get("release-group") or {}
    return {
        "id": release["id"],
        "title": release.get("title"),
        "artist": credit(release.get("artist-credit")),
        "date": release.get("date") or "",
        "country": release.get("country") or "",
        "format": " + ".join(formats),
        "track_count": sum(m.get("track-count") or len(m.get("tracks") or []) for m in media)
        or release.get("track-count") or 0,
        "status": release.get("status") or "",
        "release_group": group.get("id"),
        "first_release_date": group.get("first-release-date") or "",
        "type": group.get("primary-type") or "",
        "url": f"{SITE}/release/{release['id']}",
    }


def release(release_id):
    """Blokkerend. Volledige release met alle nummers, of None."""
    try:
        data = _get(f"release/{release_id}", inc=INC)
    except urllib.error.HTTPError as e:
        if e.code in (400, 404):
            return None
        raise
    if not data or not data.get("id"):
        return None
    info = _summary(data)
    info["tracks"] = []
    for medium in data.get("media") or []:
        for track in medium.get("tracks") or []:
            recording = track.get("recording") or {}
            info["tracks"].append({
                "disc": medium.get("position") or 1,
                "number": track.get("position"),
                "title": track.get("title") or recording.get("title"),
                "artist": credit(track.get("artist-credit") or recording.get("artist-credit")),
                "length": (track.get("length") or recording.get("length") or 0) / 1000,
                "recording": recording.get("id"),
                "id": track.get("id"),
            })
    info["disc_count"] = len(data.get("media") or [])
    return info


def _query(album, artist, exact):
    def term(field, text):
        if exact:
            return f'{field}:"{_lucene(text)}"'
        words = [_lucene(w) for w in re.findall(r"\w+", text or "")]
        return f"{field}:({' '.join(words)})" if words else ""
    return " AND ".join(p for p in (term("release", album), artist and term("artist", artist)) if p)


def _search(album, artist):
    """Eerst precies zoeken; lukt dat niet, dan ruimer (bijv. 'ACDC' ↔ 'AC/DC', 'b/w' ↔ '/')."""
    cleaned = _clean_title(album)
    if artist and cleaned.casefold().startswith(artist.casefold()):   # 'Pink Floyd -The Piper …'
        cleaned = cleaned[len(artist):].strip(" -–:") or cleaned
    attempts = [(album, artist, True)]
    if cleaned != album:
        attempts.append((cleaned, artist, True))
    attempts += [(cleaned, artist, False), (cleaned, None, True)]
    for title, who, exact in attempts:
        query = _query(title, who, exact)
        if not query:
            continue
        releases = (_get("release", query=query, limit=SEARCH_LIMIT) or {}).get("releases") or []
        # Bij ruim zoeken alleen resultaten die echt op de titel lijken.
        releases = [r for r in releases if exact and who or similarity(r.get("title"), title) >= 0.6]
        if releases:
            return releases
    return []


def _group_releases(group_id):
    data = _get("release", **{"release-group": group_id, "inc": "media", "limit": 50})
    return (data or {}).get("releases") or []


_EDITION = re.compile(r"\s*[\(\[][^\)\]]*(edition|deluxe|remaster|expanded|bonus|version|anniversary|disc|cd|"
                      r"\d{4})[^\)\]]*[\)\]]", re.IGNORECASE)


def _clean_title(title):
    """'Album (Deluxe Edition) [Disc 1] [2018]' → 'Album' voor het zoeken."""
    text = _EDITION.sub("", title or "")
    text = re.sub(r"\s+\d+(st|nd|rd|th)$", "", text.strip(), flags=re.IGNORECASE)   # 'Album 40th'
    return text.strip(" -") or title


def _prefilter(candidates, album, artist, local_count):
    """Snelle rangschikking op naam en aantal nummers, vóór de detail-opvraag."""
    def score(r):
        info = _summary(r)
        s = 0.45 * similarity(info["title"], album) + 0.25 * similarity(info["artist"], artist)
        count = info["track_count"]
        s += 0.2 if count == local_count else 0.1 if count and abs(count - local_count) <= 2 else 0
        s += 0.05 if info["status"] == "Official" else 0
        s += 0.05 * (r.get("score", 100) / 100)
        return s

    ranked = sorted(candidates, key=score, reverse=True)
    # Niet vier keer bijna dezelfde persing: per (titel, aantal nummers) één kandidaat vooraan.
    seen, unique, rest = set(), [], []
    for r in ranked:
        info = _summary(r)
        key = (info["title"].casefold() if info["title"] else "", info["track_count"])
        (rest if key in seen else unique).append(r)
        seen.add(key)
    return unique + rest


def fit(local_tracks, rel, album=None, artist=None):
    """Hoe zeker is het dat dit de release van jouw nummers is? 0–100.

    Vooral: passen de nummers die je hébt (titel, plek, duur), en kloppen album- en artiestnaam.
    Hoe compleet je album is, telt maar een beetje mee (om bij gelijke stand de release te kiezen
    die het best past): ook van een album waarvan je maar één nummer hebt, wil je de juiste namen.
    """
    if not rel or not rel["tracks"] or not local_tracks:
        return 0
    pairs = match_tracks(local_tracks, rel["tracks"])
    matched = [p for p in pairs if p[1] is not None]
    ours = sum(p[2] for p in matched) / len(local_tracks)            # jouw nummers die erop staan
    complete = len(matched) / len(rel["tracks"])                      # hoeveel van de release je hebt
    name_part = 1.0
    if album is not None:
        name_part = 0.7 * similarity(rel["title"], album) + 0.3 * similarity(rel["artist"], artist or "")
    return round(100 * (0.62 * ours + 0.28 * name_part + 0.10 * complete))


def find(local_tracks, album, artist, mb_album=None, mb_release_group=None, chosen=None):
    """Blokkerend. Beste release voor jouw album.

    Geeft (release of None, zekerheid 0–100, kandidaten) terug. chosen is een release-ID
    die de gebruiker zelf heeft gekozen; die wint altijd.
    """
    candidates = []
    for release_id in (chosen, mb_album):
        if release_id:
            rel = release(release_id)
            if rel:
                summaries = [_summary_of(rel)]
                if rel.get("release_group"):
                    summaries += [_summary(r) for r in _group_releases(rel["release_group"]) if r["id"] != rel["id"]]
                return rel, 100 if release_id == chosen else max(90, fit(local_tracks, rel)), summaries

    if mb_release_group:
        candidates = _group_releases(mb_release_group)
    if not candidates and album:
        candidates = _search(album, artist)
    if not candidates:
        return None, 0, []

    ranked = _prefilter(candidates, album or "", artist or "", len(local_tracks))
    best, best_score = None, -1
    for candidate in ranked[:LOOKUPS]:
        rel = release(candidate["id"])
        score = fit(local_tracks, rel, album, artist)
        if score > best_score:
            best, best_score = rel, score
        if score >= 97:
            break
    return best, max(best_score, 0), [_summary(r) for r in ranked]


def _summary_of(rel):
    return {k: v for k, v in rel.items() if k not in ("tracks", "disc_count")}
