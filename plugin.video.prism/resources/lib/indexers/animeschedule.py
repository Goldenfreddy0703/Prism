"""AnimeSchedule.net: weekly raw/sub/dub airing times (its terms ask for a visible credit, see calendar window)."""
from __future__ import annotations

import re

from resources.lib.database.cache import use_cache
from resources.lib.database.keys import get_client_secret
from resources.lib.modules.globals import g
from resources.lib.net.http_sessions import get_http_sessions

_BASE_URL = "https://animeschedule.net/api/v3"


def _get(path: str, **params):
    token = get_client_secret("AnimeSchedule")  # the application token
    if not token:
        return None
    try:
        response = get_http_sessions().session_for("animeschedule").get(
            f"{_BASE_URL}{path}", params=params, headers={"Authorization": f"Bearer {token}"}, timeout=10
        )
        if response.status_code == 200:
            return response.json()
        g.log(f"AnimeSchedule HTTP {response.status_code}: {path}", "warning")
    except Exception:
        g.log_stacktrace()
    return None


@use_cache(cache_hours=6)
def get_anime_timetable(year: int, week: int) -> list[dict]:
    data = _get("/timetables", year=year, week=week, tz="UTC")
    return data if isinstance(data, list) else []


def mal_id_for_route(route: str) -> int | None:
    data = _get(f"/anime/{route}")
    url = ((data or {}).get("websites") or {}).get("mal") or ""
    match = re.search(r"/anime/(\d+)", url)
    return int(match.group(1)) if match else None
