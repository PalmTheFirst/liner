"""Advies: nieuwe artiesten op basis van wat je het meest luistert. Overgenomen uit Gelei.

Voor je meest beluisterde artiesten worden vergelijkbare artiesten gezocht bij Deezer (ook
kleine artiesten, met foto's) en ListenBrainz (open data van MetaBrainz, op MusicBrainz-ID).
Artiesten die beide bronnen noemen of bij meerdere favorieten passen, komen eerst.
Artiesten die al in je bibliotheek staan vallen weg. Er gaan alleen artiestnamen en
MusicBrainz-ID's naar buiten.
"""

import re
import urllib.parse

from . import http
from .artwork import _norm

LISTENBRAINZ = "https://labs.api.listenbrainz.org/similar-artists/json"
LB_ALGORITHM = "session_based_days_7500_session_300_contribution_5_threshold_10_limit_100_filter_True_skip_30"
LB_PER_SEED = 6
SEEDS = 8
RESULTS = 18


def _deezer_artist(name, our_albums):
    """De Deezer-artiest die bij deze naam hoort; bij naamgenoten degene met jouw albums."""
    def fetch():
        data = http.get_json("https://api.deezer.com/search/artist", {"q": name, "limit": 10})
        hits = [h for h in data.get("data") or [] if _norm(h.get("name")) == _norm(name)]
        hits.sort(key=lambda h: h.get("nb_fan") or 0, reverse=True)
        if len(hits) <= 1 or not our_albums:
            return hits[0] if hits else None
        for hit in hits[:4]:
            theirs = http.get_json(f"https://api.deezer.com/artist/{hit['id']}/albums", {"limit": 100})
            if our_albums & {_norm(a.get("title")) for a in theirs.get("data") or []}:
                return hit
        return hits[0]

    return http.cached(f"deezer:artist:{_norm(name)}", fetch)


def _listenbrainz(mbid):
    if not mbid:
        return []
    try:
        data = http.get_json(LISTENBRAINZ, {"artist_mbids": mbid, "algorithm": LB_ALGORITHM})
    except Exception:  # noqa: BLE001 - ListenBrainz is een extra bron
        return []
    return [row.get("name") for row in data if isinstance(row, dict) and row.get("name")] \
        if isinstance(data, list) else []


def _deezer_by_name(name):
    data = http.get_json("https://api.deezer.com/search/artist", {"q": name, "limit": 10})
    hits = [h for h in data.get("data") or [] if _norm(h.get("name")) == _norm(name)]
    return max(hits, key=lambda h: h.get("nb_fan") or 0) if hits else None


def suggest(library):
    """Blokkerend. [{'id','name','picture','because': [namen], 'link'}], beste eerst."""
    seeds = library.top_artists(SEEDS)
    if not seeds:
        return []
    owned = {_norm(n) for n in library.artist_names()}
    albums_by_artist = {}
    for album in library.albums():
        albums_by_artist.setdefault(_norm(album["artist"]), set()).add(_norm(album["album"]))
    key = "suggest:" + "|".join(_norm(n) for n, _m, _w in seeds)

    def fetch():
        scores, info = {}, {}
        top = max(w for _n, _m, w in seeds) or 1

        def add(hit, because, weight, rank, source):
            k = _norm(hit.get("name"))
            entry = info.setdefault(k, {
                "id": hit["id"], "name": hit.get("name"),
                "picture": hit.get("picture_xl") or hit.get("picture_big"),
                "because": [], "sources": [],
                "link": hit.get("link") or f"https://www.deezer.com/artist/{hit['id']}"})
            if because not in entry["because"]:
                entry["because"].append(because)
            if source not in entry["sources"]:
                entry["sources"].append(source)
            scores[k] = scores.get(k, 0) + (weight / top) * (1 - rank / 30)

        for name, mbid, weight in seeds:
            match = _deezer_artist(name, albums_by_artist.get(_norm(name), set()))
            if match:
                related = http.get_json(f"https://api.deezer.com/artist/{match['id']}/related", {"limit": 25})
                for rank, hit in enumerate(related.get("data") or []):
                    if _norm(hit.get("name")) not in owned:
                        add(hit, name, weight, rank, "Deezer")
            lb = [n for n in _listenbrainz(mbid) if _norm(n) not in owned]
            for rank, lb_name in enumerate(lb[:LB_PER_SEED * 2]):
                k = _norm(lb_name)
                if k in info:
                    add({"id": info[k]["id"], "name": info[k]["name"]}, name, weight, rank, "ListenBrainz")
                elif rank < LB_PER_SEED:
                    hit = _deezer_by_name(lb_name)
                    if hit:
                        add(hit, name, weight, rank, "ListenBrainz")

        for k, entry in info.items():
            if len(entry["sources"]) > 1:
                scores[k] += 0.3
        ordered = sorted(info.values(), key=lambda e: scores[_norm(e["name"])], reverse=True)
        # Eerst wie bij meerdere favorieten past, daarna om de beurt per favoriet.
        result = [e for e in ordered if len(e["because"]) > 1 or len(e["sources"]) > 1][:RESULTS // 3]
        chosen = {e["id"] for e in result}
        per_seed = {n: [e for e in ordered if e["because"][0] == n] for n, _m, _w in seeds}
        while len(result) < RESULTS and any(per_seed.values()):
            for n, _m, _w in seeds:
                queue = per_seed.get(n) or []
                while queue and queue[0]["id"] in chosen:
                    queue.pop(0)
                if queue and len(result) < RESULTS:
                    entry = queue.pop(0)
                    result.append(entry)
                    chosen.add(entry["id"])
        return result

    return http.cached(key, fetch)


def artist_albums(artist_id):
    """Blokkerend. Albums en EP's van een Deezer-artiest, nieuwste eerst."""
    data = http.cached(f"deezer:albums:{artist_id}",
                       lambda: http.get_json(f"https://api.deezer.com/artist/{artist_id}/albums", {"limit": 50}))
    order = {"album": 0, "ep": 1, "compile": 2, "single": 3}
    items = sorted((data or {}).get("data") or [], key=lambda a: a.get("release_date") or "", reverse=True)
    items.sort(key=lambda a: order.get(a.get("record_type"), 2))
    seen, result = set(), []
    for album in items:
        title = re.sub(r"\s*[\(\[](deluxe|remaster|expanded|bonus)[^\)\]]*[\)\]]", "", album.get("title") or "",
                       flags=re.IGNORECASE)
        if _norm(title) in seen:
            continue
        seen.add(_norm(title))
        result.append({"title": album.get("title"), "year": (album.get("release_date") or "")[:4],
                       "type": album.get("record_type"), "cover": album.get("cover_big") or album.get("cover_medium"),
                       "link": album.get("link")})
    return result


def bandcamp_url(name):
    return "https://bandcamp.com/search?" + urllib.parse.urlencode({"q": name, "item_type": "b"})


def related(library, name):
    """Blokkerend. Artiesten die op deze artiest lijken (Deezer), met 'owned' als je ze al hebt."""
    owned = {_norm(n): n for n in library.artist_names()}
    ours = {_norm(a["album"]) for a in library.artist_albums(name)}

    def fetch():
        match = _deezer_artist(name, ours)
        if not match:
            return []
        data = http.get_json(f"https://api.deezer.com/artist/{match['id']}/related", {"limit": 20})
        return [{"id": h["id"], "name": h.get("name"), "picture": h.get("picture_xl") or h.get("picture_big"),
                 "link": h.get("link") or f"https://www.deezer.com/artist/{h['id']}", "because": [name]}
                for h in data.get("data") or []]

    result = http.cached(f"related:{_norm(name)}", fetch) or []
    for entry in result:
        entry["owned"] = owned.get(_norm(entry["name"]))
    # Wat je al hebt eerst: daar kun je direct naartoe.
    result.sort(key=lambda e: not e["owned"])
    return result
