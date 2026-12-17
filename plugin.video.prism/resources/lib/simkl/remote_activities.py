"""Central Simkl GET /sync/activities access (shared by sync, library cache, maintenance)."""
from __future__ import annotations

import time

from resources.lib.indexers.simkl import SimklAPI
from resources.lib.modules.globals import g

_CACHE_KEY = "simkl.activities.cached_payload"
_LAST_FETCH_KEY = "simkl.activities.last_fetch"
_SESSION_TTL_SECONDS = 30

_CATALOG_ACTIVITY_SECTION = {
    "movie": "movies",
    "tv": "shows",
    "anime": "anime",
}


def get_activities_payload(*, force: bool = False) -> dict | None:
    """Return Simkl activities JSON, with a short session cache for redundant callers."""
    api = SimklAPI()
    if not api.is_authenticated():
        return None

    if not force:
        cached = g.get_runtime_setting(_CACHE_KEY)
        last = g.get_runtime_setting(_LAST_FETCH_KEY)
        if isinstance(cached, dict) and last:
            try:
                if time.time() - float(last) < _SESSION_TTL_SECONDS:
                    return cached
            except (TypeError, ValueError):
                pass

    payload = api.get_activities()
    if isinstance(payload, dict):
        g.set_runtime_setting(_CACHE_KEY, payload)
        g.set_runtime_setting(_LAST_FETCH_KEY, str(time.time()))
        return payload
    return None


