"""Simkl public CDN — trending, DVD, calendar JSON (no user auth)."""
from __future__ import annotations

import json
from functools import cached_property
from urllib import parse

from resources.lib.database.cache import use_cache
from resources.lib.indexers.simkl import SimklAPI
from resources.lib.modules.globals import g

SIMKL_CDN_BASE = "https://data.simkl.in"
# Trending and DVD files change on a daily cycle. Keep the download for a day
# so discover lists reuse it instead of pulling the full catalog again.
TRENDING_CACHE_HOURS = 24


def cache_hours_for_path(path: str) -> int:
    if path.startswith("/discover/trending/") or path.startswith("/discover/dvd/"):
        return TRENDING_CACHE_HOURS
    return 1


class SimklCDN:
    def __init__(self):
        self._simkl = SimklAPI()

    @cached_property
    def _query(self) -> str:
        return parse.urlencode(self._simkl._cdn_query())

    def build_url(self, path: str) -> str:
        if not path.startswith("/"):
            path = "/" + path
        q = self._query
        return f"{SIMKL_CDN_BASE}{path}?{q}" if q else f"{SIMKL_CDN_BASE}{path}"

    @use_cache(cache_hours=1)
    def fetch_json(self, path: str):
        url = self.build_url(path)
        try:
            response = self._simkl.session.get(url, timeout=60)
            if response.status_code != 200:
                g.log(f"Simkl CDN HTTP {response.status_code}: {path}", "warning")
                return None
            return response.json()
        except Exception:
            g.log_stacktrace()
            return None

    def trending_list(self, catalog: str, window: str, size: int = 500):
        """
        Prefer trending_combined() + slice — one HTTP fetch covers movies/tv/anime.
        Kept for API compatibility; does not issue per-category CDN calls.
        """
        slug = {"movie": "movies", "tv": "tv", "anime": "anime"}.get(catalog, catalog)
        data = self.trending_combined(window, size)
        if not isinstance(data, dict):
            return []
        items = data.get(slug)
        return items if isinstance(items, list) else []

    def trending_dvd(self, size: int = 500):
        path = f"/discover/dvd/releases_{size}.json"
        data = self.fetch_json(path, cache_hours=cache_hours_for_path(path))
        return data if isinstance(data, list) else []

    def trending_combined(self, window: str, size: int = 500):
        """Combined file with movies/tv/anime keys."""
        path = f"/discover/trending/{window}_{size}.json"
        return self.fetch_json(path, cache_hours=cache_hours_for_path(path))

    def calendar_bundle(self, catalog: str) -> dict:
        """Simkl calendar v2: {calendar: [...], metadata: {simkl_id: {...}}}."""
        paths = {
            "movie": "/calendar/v2/movie_release.json",
            "tv": "/calendar/v2/tv.json",
            "anime": "/calendar/v2/anime.json",
        }
        path = paths.get(catalog)
        if not path:
            return {"calendar": [], "metadata": {}}
        data = self.fetch_json(path)
        if isinstance(data, dict) and isinstance(data.get("calendar"), list):
            metadata = data.get("metadata")
            return {
                "calendar": data["calendar"],
                "metadata": metadata if isinstance(metadata, dict) else {},
            }
        if isinstance(data, list):
            return {"calendar": data, "metadata": {}}
        return {"calendar": [], "metadata": {}}

    def calendar_list(self, catalog: str) -> list:
        """Flatten v2 calendar bundle into legacy row dicts (calendar entry + show metadata)."""
        from resources.lib.calendar.simkl_calendar import merge_v2_calendar_rows

        bundle = self.calendar_bundle(catalog)
        return merge_v2_calendar_rows(
            bundle.get("calendar") or [],
            bundle.get("metadata") or {},
            catalog,
        )
