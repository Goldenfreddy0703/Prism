"""Shared HTTP + id + segment helpers for the skip-segment clients."""
import threading
import time

from resources.lib.modules.globals import g

TIMEOUT = 8
MAX_COOLDOWN = 3600
DEFAULT_COOLDOWN = 300

_lock = threading.Lock()
_sessions = {}
_cooldown_until = {}

# Episodes carry the parent show's external ids under these keys (see field_map / simkl_sync).
_EPISODE_SHOW_ID_KEYS = {
    "tmdb_id": ("tmdb_show_id", "tvshow.tmdb_id"),
    "tvdb_id": ("tvdb_show_id", "tvshow.tvdb_id"),
    "imdb_id": ("tvshow.imdb_id", "imdb_show_id"),
}


def info_id(info, key):
    """Resolve an id, preferring the parent show id for episodes."""
    if info.get("mediatype") == "episode":
        for show_key in _EPISODE_SHOW_ID_KEYS.get(key, ()):
            value = info.get(show_key)
            if value:
                return value
    return info.get(key)


def positive_int(value):
    """int(value) when it is > 0, else None."""
    try:
        number = int(str(value).strip())
    except (ValueError, TypeError):
        return None
    return number if number > 0 else None


def imdb_id(info):
    value = str(info_id(info, "imdb_id") or "").strip()
    return value if value.startswith("tt") and value[2:].isdigit() else None


def episode_coords(info):
    """(season, episode) for an episode, None when unusable. Season 0 = specials."""
    try:
        season = int(info.get("season"))
    except (ValueError, TypeError):
        return None
    episode = positive_int(info.get("episode"))
    if season < 0 or episode is None:
        return None
    return season, episode


def make_segment(seg_type, start, end, divisor=1.0):
    """Validated {"type","start","end"} in seconds, or None.

    intro/recap: end required, null start = 0. credits/preview: start required and > 0
    (0/null is how the databases say "none"), null end = end of media.
    """
    try:
        start = None if start is None else float(start) / divisor
        end = None if end is None else float(end) / divisor
    except (ValueError, TypeError):
        return None
    if seg_type in ("intro", "recap"):
        if end is None:
            return None
        start = start or 0.0
    elif not start:
        return None
    if end is not None and end <= start:
        return None
    return {"type": seg_type, "start": start, "end": end}


def sort_segments(segments):
    segments.sort(key=lambda s: s["start"] if s.get("start") is not None else 0)
    return segments


def _session(source):
    with _lock:
        session = _sessions.get(source)
        if session is None:
            import requests
            from requests.adapters import HTTPAdapter
            from urllib3 import Retry

            session = requests.Session()
            retries = Retry(total=2, backoff_factor=0.1, status_forcelist=[500, 502, 503, 504, 520, 521, 522, 524])
            session.mount("https://", HTTPAdapter(max_retries=retries, pool_maxsize=4))
            session.headers.update({"Accept": "application/json", "User-Agent": f"{g.ADDON_NAME} Kodi Addon"})
            _sessions[source] = session
        return session


def retry_seconds(headers, body):
    """Cooldown from a 429: body retry_after or reset headers, in seconds, capped."""
    values = [(body or {}).get("retry_after") if isinstance(body, dict) else None]
    headers = headers or {}
    values += [headers.get(h) for h in ("Retry-After", "X-UsageLimit-Reset", "X-RateLimit-Reset")]
    for value in values:
        try:
            seconds = float(value)
        except (ValueError, TypeError):
            continue
        if seconds > 1e9:  # an epoch timestamp, not a delta
            seconds -= time.time()
        return min(max(seconds, 1.0), MAX_COOLDOWN)
    return DEFAULT_COOLDOWN


def get_json(source, url, params):
    """GET JSON. {} on 404 (no data), None on error / rate limit / cooldown."""
    if time.time() < _cooldown_until.get(source, 0):
        g.log(f"{source}: skipping request, rate limited", "debug")
        return None
    import requests

    try:
        response = _session(source).get(url, params=params, timeout=TIMEOUT)
    except requests.exceptions.RequestException as error:
        g.log(f"{source} request error: {error}", "warning")
        return None
    try:
        body = response.json()
    except ValueError:
        body = None
    if response.status_code == 404:
        return {}
    if response.status_code == 429:
        seconds = retry_seconds(response.headers, body)
        with _lock:
            _cooldown_until[source] = time.time() + seconds
        g.log(f"{source}: rate limited (429), cooling down {int(seconds)}s", "warning")
        return None
    if response.status_code not in (200, 201) or not isinstance(body, dict):
        g.log(f"{source} returned HTTP {response.status_code}", "warning")
        return None
    return body
