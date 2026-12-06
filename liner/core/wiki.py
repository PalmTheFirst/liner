"""Achtergrondinformatie over artiesten, albums en nummers van Wikipedia. Overgenomen uit Gelei (webinfo.py).

Albums en artiesten worden via hun MusicBrainz-ID (uit de tags of van Jellyfin) op Wikidata
opgezocht, zodat het juiste artikel gevonden wordt. Voor nummers (en albums of artiesten zonder ID)
wordt op Wikipedia gezocht en alleen een resultaat geaccepteerd waarvan titel en beschrijving kloppen.
Met een Nederlandse interface gaat de Nederlandse Wikipedia voor als die genoeg te vertellen heeft,
anders de Engelse; met een andere interface de Engelse.

Er gaan alleen titels, namen en MusicBrainz-ID's naar buiten. Resultaten worden 30 dagen bewaard
(zie http.py). Puur Python, géén GTK.
"""

import re

from .. import i18n
from ..i18n import _
from . import http


def language_name(code):
    return {"nl": _("Nederlands"), "en": _("Engels")}.get(code, code)


LANGS = ("nl", "en")

# Secties die vertellen hóe en waaróm iets gemaakt is.
_SECTION_WORDS = {
    "album": ("background", "achtergrond", "recording", "opname", "writing", "conception", "concept",
              "development", "production", "productie", "inspiration", "inspiratie", "composition",
              "music and lyrics", "themes", "thema", "ontstaan", "geschiedenis"),
    "track": ("background", "achtergrond", "writing", "composition", "lyrics", "tekst", "meaning",
              "betekenis", "inspiration", "inspiratie", "recording", "opname", "ontstaan", "music and lyrics"),
    "artist": (),
}
_SKIP_WORDS = ("reception", "receptie", "track listing", "tracklist", "personnel", "bezetting", "charts",
               "hitnoteringen", "references", "bronnen", "external links", "externe links", "see also",
               "zie ook", "notes", "certifications", "release history", "accolades", "discography",
               "discografie", "awards")

_ARTIST_WORDS = ("band", "singer", "musician", "rapper", "group", "duo", "trio", "songwriter", "artist",
                 "composer", "dj", "producer", "zanger", "zangeres", "muzikant", "groep", "componist",
                 "rockband", "popgroep", "orchestra", "ensemble")
_ALBUM_WORDS = ("album", "ep", "compilation", "soundtrack", "verzamelalbum", "livealbum", "mixtape")
_TRACK_WORDS = ("song", "single", "nummer", "lied", "track", "instrumental")

RateLimited = http.RateLimited


def _get_json(url, **params):
    params.setdefault("format", "json")
    return http.get_json(url, params)


# ----------------------------------------------------------------- opzoeken


def _norm(text):
    text = re.sub(r"\s*[\(\[].*?[\)\]]", "", text or "")       # (Remastered 2011), [Live] …
    text = re.sub(r"\s+-\s+.*$", "", text)                       # "Titel - Remastered"
    text = re.sub(r"[^\w\s]", "", text.lower().replace("&", "and"))
    return re.sub(r"\s+", " ", text).strip()


def _sitelinks_for_id(prop, value):
    """{'nl': titel, 'en': titel} via een ID-eigenschap (MusicBrainz) op Wikidata."""
    result = _get_json("https://www.wikidata.org/w/api.php", action="query", list="search",
                       srsearch=f"haswbstatement:{prop}={value}", srlimit=1)
    hits = result.get("query", {}).get("search", [])
    if not hits:
        return {}
    qid = hits[0]["title"]
    entity = _get_json("https://www.wikidata.org/w/api.php", action="wbgetentities", ids=qid,
                       props="sitelinks", sitefilter="nlwiki|enwiki")
    links = entity.get("entities", {}).get(qid, {}).get("sitelinks", {})
    return {site[:2]: link["title"] for site, link in links.items()}


def _search(lang, query, title, artist, kind_words):
    """Zoek een artikel en accepteer het alleen als titel én beschrijving kloppen."""
    result = _get_json(f"https://{lang}.wikipedia.org/w/api.php", action="query", generator="search",
                       gsrsearch=query, gsrlimit=6, prop="description|extracts", exintro=1,
                       explaintext=1, exsentences=2, exlimit="max", formatversion=2)
    pages = sorted(result.get("query", {}).get("pages", []), key=lambda p: p.get("index", 99))
    want_title, want_artist = _norm(title), _norm(artist)
    for page in pages:
        if _norm(page.get("title")) != want_title:
            continue
        about = _norm((page.get("description") or "") + " " + (page.get("extract") or ""))
        if not any(re.search(rf"\b{w}\b", about) for w in kind_words):
            continue
        if want_artist and want_artist not in about:
            continue
        return page["title"]
    return None


def _article(lang, title):
    """(titel, url, platte tekst, {taal: titel}) of None."""
    result = _get_json(f"https://{lang}.wikipedia.org/w/api.php", action="query",
                       prop="extracts|info|langlinks", inprop="url", explaintext=1, lllimit="max",
                       titles=title, redirects=1, formatversion=2)
    pages = result.get("query", {}).get("pages", [])
    if not pages or pages[0].get("missing"):
        return None
    page = pages[0]
    links = {link["lang"]: link["title"] for link in page.get("langlinks", []) if link.get("lang") in LANGS}
    return page.get("title"), page.get("fullurl"), page.get("extract") or "", links


def _paragraphs(text):
    return [p.strip() for p in re.split(r"\n+", text) if len(p.strip()) > 1]


def _split_sections(extract):
    """(intro, [(niveau, kop, tekst)]) uit platte Wikipedia-tekst met == koppen ==."""
    parts = re.split(r"^(={2,})\s*(.+?)\s*={2,}\s*$", extract, flags=re.MULTILINE)
    intro = parts[0]
    sections = []
    for i in range(1, len(parts) - 2, 3):
        sections.append((len(parts[i]), parts[i + 1], parts[i + 2]))
    return intro, sections


def _wanted_sections(sections, kind):
    words = _SECTION_WORDS[kind]
    if not words:
        return []
    wanted, current = [], None
    for level, heading, text in sections:
        h = heading.lower()
        if level == 2:
            current = None
            if any(w in h for w in words) and not any(re.search(rf"\b{w}\b", h) for w in _SKIP_WORDS):
                current = {"title": heading, "paragraphs": []}
                wanted.append(current)
        if current is not None:
            if level > 2 and text.strip():
                current["paragraphs"].append(f"§{heading}")  # subkop
            current["paragraphs"].extend(_paragraphs(text))
    for section in wanted:
        # Subkoppen zonder tekst eronder weghalen.
        paras = section["paragraphs"]
        section["paragraphs"] = [p for i, p in enumerate(paras)
                                 if not (p.startswith("§") and (i + 1 == len(paras) or paras[i + 1].startswith("§")))]
    return [s for s in wanted if any(not p.startswith("§") for p in s["paragraphs"])][:4]


def _build(lang, title, kind):
    """(info, langlinks) voor één artikel."""
    article = _article(lang, title)
    if not article:
        return None, {}
    real_title, url, extract, links = article
    intro, sections = _split_sections(extract)
    lead = _paragraphs(intro)
    if not lead:
        return None, links
    info = {
        "lang": lang,
        "title": real_title,
        "url": url,
        "summary": lead[:4],
        "sections": _wanted_sections(sections, kind),
    }
    return info, links


def _good_enough(info, kind):
    if not info:
        return False
    rich = len(" ".join(info["summary"])) >= 350
    return rich if kind == "artist" else bool(info["sections"] or rich)


def _prefers_dutch():
    return i18n.current_language == "nl"


def _key(key):
    """Cachesleutel per interfacetaal (de artikelkeuze hangt ervan af)."""
    return f"wiki:{key}@{i18n.current_language}"


def _choose(links, kind):
    """Nederlands als dat artikel genoeg inhoud heeft, anders Engels.

    Met een niet-Nederlandse interface: Engels, en Nederlands alleen als er niets anders is.
    """
    nl = en = None
    if not _prefers_dutch():
        if links.get("en"):
            en, _more = _build("en", links["en"], kind)
        if not en and links.get("nl"):
            nl, _more = _build("nl", links["nl"], kind)
        return en or nl
    if links.get("nl"):
        nl, more = _build("nl", links["nl"], kind)
        links = {**more, **links}
        if _good_enough(nl, kind):
            return nl
    if links.get("en"):
        en, _more = _build("en", links["en"], kind)
    if en and nl and kind != "artist" and not en["sections"] and len(" ".join(nl["summary"])) >= 200:
        return nl
    return en or nl


def _choose_from_en(title, kind):
    """Gevonden via de Engelse zoekfunctie: Nederlands alleen als dat beter is."""
    en, links = _build("en", title, kind)
    if not _prefers_dutch():
        return en
    if links.get("nl") and not (en and en["sections"]):
        nl, _more = _build("nl", links["nl"], kind)
        if _good_enough(nl, kind) or not en:
            return nl
    return en


# --------------------------------------------------------------------- publiek
#
# Alle drie blokkerend (in een achtergrondthread aanroepen). Resultaat: None of
# {"lang", "title", "url", "summary": [alinea's], "sections": [{"title", "paragraphs"}]}.


def artist_info(name, mbid=None):
    # Tags kunnen meerdere ID's bevatten ("id1; id2"): de eerste is de hoofdartiest.
    mbid = re.split(r"[;/,\s]+", mbid.strip())[0] if mbid else None

    def fetch():
        links = _sitelinks_for_id("P434", mbid) if mbid else {}
        if not links and name:
            found = _search("en", f'"{name}" musician OR band OR singer', name, "", _ARTIST_WORDS)
            return _choose_from_en(found, "artist") if found else None
        return _choose(links, "artist") if links else None

    return http.cached(_key(f"artist:{mbid or _norm(name)}"), fetch)


def album_info(name, artist, release_group=None, release=None):
    def fetch():
        links = {}
        if release_group:
            links = _sitelinks_for_id("P436", release_group)
        if not links and release:
            links = _sitelinks_for_id("P5813", release)
        if not links and name:
            found = _search("en", f'"{_norm(name)}" {artist} album', name, artist, _ALBUM_WORDS)
            return _choose_from_en(found, "album") if found else None
        return _choose(links, "album") if links else None

    return http.cached(_key(f"album:{release_group or release or _norm(artist) + '/' + _norm(name)}"), fetch)


def track_info(title, artist):
    def fetch():
        if not title or not artist:
            return None
        found = _search("en", f'"{_norm(title)}" {artist} song', title, artist, _TRACK_WORDS)
        return _choose_from_en(found, "track") if found else None

    return http.cached(_key(f"track:{_norm(artist)}/{_norm(title)}"), fetch)
