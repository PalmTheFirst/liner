"""Jouw tags naast die van MusicBrainz leggen.

Verschillen krijgen een soort:
  'minor'      alleen schrijfwijze: hoofdletters, ’ of ', – of -, spaties, of 'feat. X' in de
               titel in plaats van bij de artiest
  'different'  echt anders (andere titel, ander nummer, ander jaar …)
  'missing'    staat niet in jouw tags, wel bij MusicBrainz
"""

import re
import unicodedata
from difflib import SequenceMatcher

_PUNCT = str.maketrans({"’": "'", "‘": "'", "`": "'", "´": "'", "“": '"', "”": '"', "–": "-", "—": "-",
                        "‐": "-", "‒": "-", "…": "...", " ": " "})


def spelling(text):
    """Vorm waarin alleen schrijfwijze-verschillen wegvallen."""
    text = unicodedata.normalize("NFC", str(text or "")).translate(_PUNCT)
    return re.sub(r"\s+", " ", text).strip().casefold()


def loose(text):
    """Nog ruimer, om nummers aan elkaar te koppelen: zonder (feat. …), [Remastered], leestekens."""
    def squash(t):
        t = unicodedata.normalize("NFKD", t)
        t = "".join(c for c in t if not unicodedata.combining(c))
        return re.sub(r"[^\w]+", "", t.replace("&", "and"))

    full = spelling(text)
    text = re.sub(r"\s*[\(\[][^\(\)\[\]]*[\)\]]", "", full)
    text = re.sub(r"\s+-\s+.*(remaster|version|mix|edit|live).*$", "", text)
    # Bestaat de titel alleen uit iets tussen haakjes, zoals '((home movie: 1994))', dan die houden.
    return squash(text) or squash(full)


def similarity(a, b):
    a, b = loose(a), loose(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def kind(ours, theirs):
    if theirs in (None, ""):
        return None  # MusicBrainz weet het niet: geen verschil melden
    if ours in (None, ""):
        return "missing"
    if str(ours) == str(theirs):
        return None
    if spelling(ours) == spelling(theirs):
        return "minor"
    return "different"


_FEAT = re.compile(r"\s*[\(\[]\s*(feat\.?|featuring|ft\.?|with)\s+([^\)\]]+)[\)\]]", re.IGNORECASE)


def feat_notation(field, ours, theirs):
    """True als het verschil alleen zit in waar 'feat. X' staat: in de titel of bij de artiest.

    Bijv. titel 'Paper Crown (feat. Beck)' + artiest 'The Black Keys' tegenover
    titel 'Paper Crown' + artiest 'The Black Keys feat. Beck'.
    """
    if not ours or not theirs:
        return False
    if field == "title":
        return bool(_FEAT.search(ours)) and spelling(_FEAT.sub("", ours)) == spelling(theirs)
    if field == "artist":
        ours_s, theirs_s = spelling(ours), spelling(theirs)
        return theirs_s.startswith(ours_s) and bool(re.match(r"\s*(feat\.?|featuring|ft\.?|&|,|and|with)\s",
                                                             theirs_s[len(ours_s):]))
    return False


def _duration_score(ours, theirs):
    if not ours or not theirs:
        return 0.5
    diff = abs(ours - theirs)
    return 1.0 if diff <= 3 else max(0.0, 1 - (diff - 3) / 12)


def match_tracks(local, remote):
    """Koppel jouw nummers aan die van MusicBrainz.

    Geeft [(jouw nummer, MusicBrainz-nummer of None, score 0–1)] in jouw volgorde.
    Titel telt het zwaarst, dan duur en positie; elk MusicBrainz-nummer hooguit één keer.
    """
    scores = []
    for i, ours in enumerate(local):
        for j, theirs in enumerate(remote):
            title = similarity(ours.get("title"), theirs.get("title"))
            same_place = (ours.get("track_no") == theirs.get("number")
                          and (ours.get("disc_no") or 1) == (theirs.get("disc") or 1))
            score = 0.6 * title + 0.25 * _duration_score(ours.get("duration"), theirs.get("length")) \
                + (0.15 if same_place else 0)
            if title >= 0.6 or (same_place and title >= 0.3):
                scores.append((score, i, j))
    scores.sort(reverse=True)
    used_local, used_remote, pairs = set(), set(), {}
    for score, i, j in scores:
        if i in used_local or j in used_remote or score < 0.5:
            continue
        used_local.add(i)
        used_remote.add(j)
        pairs[i] = (remote[j], score)
    return [(t, *pairs.get(i, (None, 0.0))) for i, t in enumerate(local)]


def _year(date):
    match = re.match(r"(\d{4})", date or "")
    return int(match.group(1)) if match else None


def release_year(rel):
    """Jaar van de eerste uitgave van een release (zoals in de vergelijking gebruikt)."""
    return _year(rel.get("first_release_date")) or _year(rel.get("date"))


def compare_album(local, rel):
    """Alle verschillen tussen jouw album (lijst nummers uit de bibliotheek) en een release.

    Geeft een dict die als JSON bewaard kan worden:
      album:    [{field, ours, theirs, kind}]           verschillen op albumniveau
      tracks:   [{ref, source, title, theirs, diffs}]   per nummer van jou
      missing:  [MusicBrainz-nummers die je niet hebt]
      extra:    [jouw nummers die niet op de release staan]
    """
    first = local[0] if local else {}
    album_artist = next((t["album_artist"] for t in local if t.get("album_artist")), None) or first.get("artist")
    year = next((t["year"] for t in local if t.get("year")), None)
    original = release_year(rel)

    album = []
    for field, ours, theirs in (
        ("album", first.get("album"), rel.get("title")),
        ("album_artist", album_artist, rel.get("artist")),
        ("year", year, original),
    ):
        k = kind(ours, theirs)
        if k:
            album.append({"field": field, "ours": ours, "theirs": theirs, "kind": k})

    pairs = match_tracks(local, rel.get("tracks") or [])
    tracks, extra, used = [], [], set()
    multi_disc = (rel.get("disc_count") or 1) > 1
    for ours, theirs, _score in pairs:
        if theirs is None:
            extra.append({"ref": ours["ref"], "source": ours["source"], "title": ours.get("title"),
                          "track_no": ours.get("track_no")})
            continue
        used.add((theirs["disc"], theirs["number"]))
        diffs = []
        checks = [("title", ours.get("title"), theirs["title"]),
                  ("track_no", ours.get("track_no"), theirs["number"])]
        if multi_disc or (ours.get("disc_no") or 1) != 1:
            checks.append(("disc_no", ours.get("disc_no"), theirs["disc"]))
        # Artiest per nummer alleen als die afwijkt van de albumartiest bij MusicBrainz.
        if theirs.get("artist") and theirs["artist"] != rel.get("artist"):
            checks.append(("artist", ours.get("artist"), theirs["artist"]))
        elif ours.get("artist") and kind(ours.get("artist"), rel.get("artist")) == "different" \
                and kind(ours.get("artist"), album_artist) == "different":
            checks.append(("artist", ours.get("artist"), rel.get("artist")))
        for field, mine, theirs_value in checks:
            k = kind(mine, theirs_value)
            if k == "different" and feat_notation(field, mine, theirs_value):
                k = "minor"
            if k:
                diffs.append({"field": field, "ours": mine, "theirs": theirs_value, "kind": k})
        tracks.append({"ref": ours["ref"], "source": ours["source"], "title": ours.get("title"),
                       "track_no": ours.get("track_no"), "disc_no": ours.get("disc_no"),
                       "mb_album": ours.get("mb_album"), "theirs": theirs, "diffs": diffs})

    missing = [t for t in rel.get("tracks") or [] if (t["disc"], t["number"]) not in used]
    return {"album": album, "tracks": tracks, "missing": missing, "extra": extra}


def summary(result):
    """(echte verschillen, alleen schrijfwijze, ontbrekend) voor het overzicht."""
    diffs = list(result["album"]) + [d for t in result["tracks"] for d in t["diffs"]]
    different = sum(1 for d in diffs if d["kind"] in ("different", "missing"))
    minor = sum(1 for d in diffs if d["kind"] == "minor")
    return different, minor, len(result["missing"])
