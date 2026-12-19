"""TheIntroDB v4 client (TV, movies, anime; keyed by tvdb, also tmdb / imdb)."""
from resources.lib.database.cache import use_cache
from resources.lib.skip.common import episode_coords, get_json, imdb_id, info_id, make_segment, positive_int, sort_segments

API_URL = "https://api.theintrodb.org/v4/media"

SEGMENT_TYPES = ("intro", "recap", "credits", "preview")


class IntroDB:
    def get_segments(self, item_information, duration=0):
        """[{"type","start","end"}] in seconds; [] when unidentifiable, no data or on error."""
        params = self._build_params((item_information or {}).get("info") or {}, duration)
        return self._fetch_segments(**params) if params else []

    @staticmethod
    def _build_params(info, duration):
        if not info:
            return None
        # v4 is keyed by tvdb; tmdb / imdb are resolved server-side.
        tvdb_id = positive_int(info_id(info, "tvdb_id"))
        tmdb_id = positive_int(info_id(info, "tmdb_id"))
        imdb = imdb_id(info)
        if tvdb_id:
            params = {"tvdb_id": tvdb_id}
        elif tmdb_id:
            params = {"tmdb_id": tmdb_id}
        elif imdb:
            params = {"imdb_id": imdb}
        else:
            return None

        if info.get("mediatype") != "movie":
            # TheIntroDB stores episodes in TVDB default order; Simkl anime numbering can differ.
            from resources.lib.simkl.field_map import tvdb_from_episode

            season, number = tvdb_from_episode(info)
            coords = (season, number) if season is not None and positive_int(number) else episode_coords(info)
            if not coords:
                return None
            params["season"], params["episode"] = coords
            # Episode-level TVDB id pins the exact record (server prefers it over season/episode).
            episode_tvdb = positive_int((info.get("ids") or {}).get("tvdb"))
            if episode_tvdb and tvdb_id and episode_tvdb != tvdb_id:
                params["tvdb_episode_id"] = episode_tvdb

        if duration and duration > 0:
            params["duration_ms"] = int(round(duration)) * 1000  # whole seconds: stable cache key
        return params

    @use_cache(cache_hours=72)
    def _fetch_segments(self, **params):
        data = get_json("TheIntroDB", API_URL, dict(params, details="true"))
        if data is None and "tvdb_episode_id" in params:
            # A stale/wrong episode id is a 400, not a fallback: retry on season/episode alone.
            data = get_json("TheIntroDB", API_URL, dict(params, details="true", tvdb_episode_id=None))
        if not data or "error" in data:
            return []
        return self._normalize(data)

    @classmethod
    def _normalize(cls, data):
        segments = []
        for segment_type in SEGMENT_TYPES:
            best = cls._pick_best(data.get(segment_type), segment_type)
            if best is not None:
                segments.append(best)
        return sort_segments(segments)

    @staticmethod
    def _pick_best(raw_segments, segment_type):
        """Highest confidence, then most submissions (details=true fields)."""
        if not isinstance(raw_segments, list):
            return None
        best = None
        best_score = -1.0
        for raw in raw_segments:
            if not isinstance(raw, dict):
                continue
            segment = make_segment(segment_type, raw.get("start_ms"), raw.get("end_ms"), divisor=1000.0)
            if segment is None:
                continue
            confidence = raw.get("confidence")
            confidence = 0.5 if confidence is None else float(confidence)
            score = confidence + (raw.get("submission_count") or 1) * 0.001
            if score > best_score:
                best_score = score
                best = segment
        return best
