"""AniSkip client: anime OP/ED/recap times keyed by MAL id + episode."""
from resources.lib.database.cache import use_cache
from resources.lib.modules.globals import g
from resources.lib.skip.common import get_json, make_segment, positive_int, sort_segments

API_BASE = "https://api.aniskip.com/v2"

# AniSkip skip types -> Prism segment types. Dedicated types win over their "mixed" variants.
SKIP_TYPE_MAP = {
    "op": "intro",
    "mixed-op": "intro",
    "ed": "credits",
    "mixed-ed": "credits",
    "recap": "recap",
}

REQUEST_TYPES = ("op", "ed", "recap", "mixed-op", "mixed-ed")

# Shift ED times when this file's length differs from the submission's by up to this many seconds.
ED_SHIFT_MAX = 15.0


def _is_anime(info):
    from resources.lib.simkl.catalog import has_anime_id

    return info.get("catalog") == "anime" or has_anime_id(info)


def _resolve_mal_id(info):
    """Resolve the anime's MAL id, looking up the parent show row when the episode lacks it."""
    for key in ("mal_id", "mal_show_id", "tvshow.mal_id"):
        value = positive_int(info.get(key))
        if value:
            return value

    show_id = info.get("simkl_show_id") or (info.get("simkl_id") if info.get("mediatype") != "episode" else None)
    if not show_id:
        return None
    try:
        from resources.lib.database.session import get_sync_database

        show = get_sync_database().get_show(show_id)
        show_info = (show or {}).get("info") if isinstance(show, dict) else None
        if show_info:
            return positive_int(show_info.get("mal_id"))
    except Exception:
        g.log_stacktrace()
    return None


class AniSkip:
    def get_segments(self, item_information, duration=0):
        """[{"type","start","end"}] in seconds; [] when not anime, unidentifiable, no data or on error."""
        info = (item_information or {}).get("info") or {}
        # AniSkip is episode-keyed; anime movies fall through to the other sources.
        if not info or info.get("mediatype") == "movie" or not _is_anime(info):
            return []

        mal_id = _resolve_mal_id(info)
        episode = positive_int(info.get("episode") if info.get("episode") is not None else info.get("number"))
        if not (mal_id and episode):
            g.log(f"AniSkip: unresolved mal_id/episode (mal={mal_id}, ep={episode})", "debug")
            return []

        g.log(f"AniSkip: querying mal_id={mal_id} episode={episode}", "debug")
        # Raw results are cached per episode; the length match below depends on this file.
        return self._normalize(self._fetch_segments(mal_id=mal_id, episode=episode), duration)

    @use_cache(cache_hours=72)
    def _fetch_segments(self, mal_id, episode):
        query = [("types", t) for t in REQUEST_TYPES] + [("episodeLength", 0)]
        data = get_json("AniSkip", f"{API_BASE}/skip-times/{mal_id}/{episode}", query)
        if not data or not data.get("found"):
            return []
        return data.get("results") or []

    @classmethod
    def _normalize(cls, results, duration=0):
        by_type = {}
        for entry in results or []:
            if not isinstance(entry, dict):
                continue
            seg_type = SKIP_TYPE_MAP.get(entry.get("skipType"))
            interval = entry.get("interval") or {}
            segment = seg_type and make_segment(seg_type, interval.get("startTime"), interval.get("endTime"))
            if not segment:
                continue
            segment["mixed"] = str(entry.get("skipType", "")).startswith("mixed")
            segment["length"] = float(entry.get("episodeLength") or 0)
            existing = by_type.get(seg_type)
            if existing is None or cls._is_better(segment, existing, duration):
                by_type[seg_type] = segment

        segments = []
        for segment in by_type.values():
            mixed, length = segment.pop("mixed"), segment.pop("length")
            diff = (duration - length) if (duration and length) else 0
            # ED sits relative to the end of the file; OP/recap are anchored to the start.
            if segment["type"] == "credits" and 1.0 <= abs(diff) <= ED_SHIFT_MAX:
                segment["start"] += diff
                if segment["end"] is not None:
                    segment["end"] += diff
            segments.append(segment)
        return sort_segments(segments)

    @staticmethod
    def _is_better(candidate, existing, duration=0):
        # Dedicated beats mixed; then the submission timed against the closest file length; then longer.
        if existing["mixed"] != candidate["mixed"]:
            return not candidate["mixed"]
        if duration:
            far = float("inf")
            c_gap = abs(candidate["length"] - duration) if candidate["length"] else far
            e_gap = abs(existing["length"] - duration) if existing["length"] else far
            if c_gap != e_gap:
                return c_gap < e_gap
        return AniSkip._duration(candidate) > AniSkip._duration(existing)

    @staticmethod
    def _duration(segment):
        end = segment.get("end")
        return (end - (segment.get("start") or 0)) if end is not None else 0
