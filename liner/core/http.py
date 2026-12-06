"""HTTP voor online metadata: één verzoek tegelijk per site, 429/Retry-After respecteren
en antwoorden een tijd op schijf bewaren. Overgenomen uit Gelei (webinfo.py).

Er gaan alleen namen en ID's naar buiten, nooit bestandspaden of gegevens van de gebruiker.
"""

import hashlib
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .. import APP_ID, APP_NAME, VERSION
from . import paths

# Projectpagina voor de User-Agent: MusicBrainz en Wikimedia vragen om een manier om de maker te bereiken.
PROJECT_URL = "https://github.com/PalmTheFirst/liner"

MIN_INTERVAL = 0.6   # seconden tussen verzoeken naar dezelfde host
HOST_INTERVAL = {"musicbrainz.org": 1.2}  # MusicBrainz: maximaal één verzoek per seconde
CACHE_DIR = paths.cache_dir("web")
CACHE_TTL = 30 * 86400
MISS_TTL = 7 * 86400
CACHE_VERSION = 1


def user_agent():
    extra = f"; {PROJECT_URL}" if PROJECT_URL else ""
    return f"{APP_NAME}/{VERSION} ({APP_ID}{extra})"


class RateLimited(Exception):
    def __init__(self, retry_after):
        super().__init__(f"rate limited, retry after {retry_after} s")
        self.retry_after = retry_after


_locks_guard = threading.Lock()
_host_locks = {}
_last_request = {}
_blocked_until = {}


def _host_lock(host):
    with _locks_guard:
        return _host_locks.setdefault(host, threading.Lock())


MAX_WAIT = 15  # korter dan dit wachten we gewoon af (in een achtergrondthread)


def _throttled(host, request, timeout, attempts=5):
    for attempt in range(attempts):
        with _host_lock(host):
            now = time.monotonic()
            blocked = _blocked_until.get(host, 0) - now
            if blocked > MAX_WAIT:
                raise RateLimited(int(blocked) + 1)
            wait = max(blocked, _last_request.get(host, 0) + HOST_INTERVAL.get(host, MIN_INTERVAL) - now)
            if wait > 0:
                time.sleep(wait)
            _last_request[host] = time.monotonic()
            try:
                with urllib.request.urlopen(request, timeout=timeout) as response:
                    return response.read(), response.headers.get("Content-Type", "")
            except urllib.error.HTTPError as e:
                if e.code not in (429, 503):
                    raise
                try:
                    retry = int(e.headers.get("Retry-After") or 2)
                except ValueError:
                    retry = 30
                _blocked_until[host] = time.monotonic() + retry
                if retry > MAX_WAIT or attempt == attempts - 1:
                    raise RateLimited(retry) from None
    raise RateLimited(MAX_WAIT)


def get_json(url, params=None, timeout=12):
    """Blokkerend. GET met JSON-antwoord."""
    host = urllib.parse.urlparse(url).netloc
    full = url + ("?" + urllib.parse.urlencode(params) if params else "")
    request = urllib.request.Request(full, headers={"User-Agent": user_agent(), "Accept": "application/json"})
    body, _type = _throttled(host, request, timeout)
    return json.loads(body)


def get_bytes(url, timeout=20, limit=20 * 1024 * 1024):
    """Blokkerend. Bestand downloaden (bijv. een albumhoes)."""
    host = urllib.parse.urlparse(url).netloc
    request = urllib.request.Request(url, headers={"User-Agent": user_agent()})
    body, _type = _throttled(host, request, timeout)
    return body[:limit]


def head_ok(url, timeout=12):
    request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": user_agent()})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status < 400
    except (urllib.error.URLError, OSError):
        return False


# ---------------------------------------------------------------------- cache


def _cache_path(key):
    return os.path.join(CACHE_DIR, hashlib.sha1(key.encode()).hexdigest() + ".json")


def cache_get(key):
    """(gevonden, data)."""
    try:
        with open(_cache_path(key), encoding="utf-8") as f:
            entry = json.load(f)
    except (OSError, ValueError):
        return False, None
    if entry.get("v") != CACHE_VERSION:
        return False, None
    ttl = CACHE_TTL if entry.get("data") else MISS_TTL
    if time.time() - entry.get("t", 0) > ttl:
        return False, None
    return True, entry.get("data")


def cache_put(key, data):
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        tmp = _cache_path(key) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"v": CACHE_VERSION, "t": time.time(), "data": data}, f)
        os.replace(tmp, _cache_path(key))
    except OSError:
        pass


def cached(key, fetch):
    """Resultaat van fetch() uit de cache, of ophalen en bewaren (netwerkfouten niet)."""
    hit, data = cache_get(key)
    if hit:
        return data
    data = fetch()
    cache_put(key, data)
    return data
