"""IntroDB.app client: open data (ODbL, daily dump), TV + movies keyed by IMDb id."""
from resources.lib.database.cache import use_cache
from resources.lib.skip.common import episode_coords, get_json, imdb_id, make_segment, sort_segments

API_URL = "https://api.introdb.app/segments"

TYPE_MAP = {"intro": "intro", "recap": "recap", "outro": "credits"}


class IntroDBApp:
    def get_segments(self, item_information, duration=0):
        info = (item_information or {}).get("info") or {}
        imdb = imdb_id(info) if info else None
        if not imdb:
            return []
        params = {"imdb_id": imdb}
        if info.get("mediatype") == "movie":
            params["is_movie"] = "true"  # required for movies, else "Invalid query params"
        else:
            coords = episode_coords(info)
            if not coords:
                return []
            params["season"], params["episode"] = coords
        return self._fetch_segments(**params)

    @use_cache(cache_hours=72)
    def _fetch_segments(self, **params):
        data = get_json("IntroDB.app", API_URL, params)
        return self._normalize(data) if data and "error" not in data else []

    @staticmethod
    def _normalize(data):
        segments = []
        for key, seg_type in TYPE_MAP.items():
            entry = data.get(key)
            if isinstance(entry, dict):
                segment = make_segment(seg_type, entry.get("start_sec"), entry.get("end_sec"))
                if segment:
                    segments.append(segment)

        # Never let a credits skip jump over a post-credits scene.
        post = data.get("post_credits")
        post_start = post.get("start_sec") if isinstance(post, dict) else None
        if post_start:
            for segment in segments:
                if segment["type"] == "credits" and (segment["end"] is None or segment["end"] > post_start):
                    if post_start > segment["start"]:
                        segment["end"] = float(post_start)
        return sort_segments(segments)
