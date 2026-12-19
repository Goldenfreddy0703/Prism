"""SkipDB client (skipdb.tv): open data (ODbL, daily dump), TV + movies keyed by IMDb id."""
from resources.lib.database.cache import use_cache
from resources.lib.skip.common import episode_coords, get_json, imdb_id, make_segment, sort_segments

API_URL = "https://api.skipdb.tv/api/segments"

TYPE_MAP = {"intro": "intro", "recap": "recap", "outro": "credits", "preview": "preview"}


class SkipDB:
    def get_segments(self, item_information, duration=0):
        info = (item_information or {}).get("info") or {}
        imdb = imdb_id(info) if info else None
        if not imdb:
            return []
        params = {"imdb_id": imdb}
        if info.get("mediatype") != "movie":
            coords = episode_coords(info)
            if not coords:
                return []
            params["season"], params["episode"] = coords
        if duration and duration > 0:
            params["duration"] = int(round(duration))  # seconds: lets SkipDB shift times for this release
        return self._fetch_segments(**params)

    @use_cache(cache_hours=72)
    def _fetch_segments(self, **params):
        data = get_json("SkipDB", API_URL, params)
        return self._normalize((data or {}).get("segments"))

    @staticmethod
    def _normalize(raw):
        segments = []
        for key, seg_type in TYPE_MAP.items():
            entry = (raw or {}).get(key)
            if not isinstance(entry, dict):
                continue
            # out-of-range = release length differs > 15s. Start-anchored intro/recap still hold;
            # end-anchored outro/preview would land in the wrong place.
            if entry.get("match") == "out-of-range" and seg_type in ("credits", "preview"):
                continue
            # start 0 / end 0 ("confirmed none") is rejected by make_segment.
            segment = make_segment(seg_type, entry.get("start_ms"), entry.get("end_ms"), divisor=1000.0)
            if segment:
                segments.append(segment)
        return sort_segments(segments)
