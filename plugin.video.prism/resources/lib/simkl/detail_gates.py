"""The one 'needs Simkl detail?' policy: pure checks, no Kodi / HTTP imports.

Rule: once ``simkl_detail_checked`` is set and the row has a title and poster, never refetch;
per-catalog gaps (anime season/plot) come from ``simkl.catalog.CATALOG_RULES``.
"""
from __future__ import annotations

from resources.lib.simkl.catalog import catalog_rule, info_catalog


def row_info_art(item: dict) -> tuple[dict, dict]:
    blob = item.get("simkl_object") if isinstance(item.get("simkl_object"), dict) else {}
    info = blob.get("info") if isinstance(blob.get("info"), dict) else {}
    if not info and isinstance(item.get("info"), dict):
        info = item["info"]
    art = blob.get("art") if isinstance(blob.get("art"), dict) else {}
    if not art and isinstance(item.get("art"), dict):
        art = item["art"]
    return info, art


def anime_title_slots_need_detail(info: dict) -> bool:
    """True when an anime show/movie row has no English title yet (Simkl detail sets ``title_en``)."""
    if not isinstance(info, dict) or not catalog_rule(info_catalog(info), "english_title_slot"):
        return False
    if (info.get("mediatype") or "").lower() in ("episode", "season"):
        return False
    return not info.get("title_en")


def anime_film_totals_missing(info: dict) -> bool:
    """True when an anime film or special still needs detail's totals: without them its list row
    opens a one-row menu instead of playing (single_episode.py)."""
    if not isinstance(info, dict) or info.get("simkl_detail_checked") or info.get("total_specials") is not None:
        return False
    return info_catalog(info) == "anime" and info.get("anime_type") not in (None, "tv")


def sync_row_list_paint_ready(item: dict) -> bool:
    if not isinstance(item, dict):
        return False
    info, art = row_info_art(item)
    title = info.get("title") or item.get("title")
    poster = art.get("poster") or art.get("thumb") or info.get("poster")
    return bool(title and poster)


def has_simkl_owned_metadata(info: dict) -> bool:
    if not isinstance(info, dict) or not info:
        return False
    genres = info.get("genre") or info.get("genres")
    if genres:
        return True
    return any(str(key).startswith("rating.") for key in info)


def simkl_detail_plot_missing(item: dict) -> bool:
    """True when a row still lacks overview/plot (genre retry / detail wave)."""
    if not isinstance(item, dict):
        return True
    info, _ = row_info_art(item)
    return not (info.get("plot") or info.get("overview"))


def _simkl_preferred_list_row(item: dict) -> tuple[dict, dict, str] | None:
    """(info, art, art_profile) when row is list-ready and Simkl owns artwork; else None."""
    if not isinstance(item, dict) or not sync_row_list_paint_ready(item):
        return None
    info, art = row_info_art(item)
    from resources.lib.meta.artwork import artwork_profile_for_row, preferred_art_scope
    from resources.lib.meta.provider_settings import simkl_artwork_preferred_for_scope

    profile = artwork_profile_for_row(item)
    scope = preferred_art_scope(profile)
    if not simkl_artwork_preferred_for_scope(scope):
        return None
    return info, art, profile


def simkl_clearlogo_needed(item: dict) -> bool:
    """True when Simkl is the art source and a detail fetch may supply ``logo`` (not on CDN/list rows)."""
    ctx = _simkl_preferred_list_row(item)
    if not ctx:
        return False
    info, art, profile = ctx
    if info.get("simkl_detail_checked") and not (art.get("clearlogo") or art.get("tvshow.clearlogo")):
        return False
    if art.get("clearlogo") or art.get("tvshow.clearlogo"):
        return False

    from resources.lib.meta.artwork import PROFILE_ANIME_MOVIE, PROFILE_ANIME_SERIES, PROFILE_MOVIE
    from resources.lib.meta.provider_settings import art_option_enabled

    if profile == PROFILE_ANIME_MOVIE:
        return art_option_enabled("anime.clearlogo", "anime_movie")
    if profile == PROFILE_ANIME_SERIES:
        return art_option_enabled("anime.clearlogo", "anime_series")
    if profile == PROFILE_MOVIE:
        return art_option_enabled("movies.clearlogo", "movie")
    return art_option_enabled("tvshows.clearlogo", "tvshow")


def anime_display_season_detail_needed(item: dict) -> bool:
    """True when GET /anime/{id} is still needed for cour ``season`` / alt titles (list/browse)."""
    if not isinstance(item, dict):
        return False
    info, _ = row_info_art(item)
    if not catalog_rule(info_catalog(info), "no_season_meta"):
        return False
    mt = str(info.get("mediatype") or "").lower()
    if mt not in ("tvshow", "show", "episode", "season"):
        return False
    if not info.get("simkl_detail_checked"):
        return True
    from resources.lib.discover.normalize import _int_or_none

    if _int_or_none(info.get("season")) is not None:
        return False
    if not info.get("alt_titles"):
        return True
    return False


def simkl_fanart_needed(item: dict) -> bool:
    """True when Simkl is the art source and detail ``relations`` may supply missing fanart."""
    ctx = _simkl_preferred_list_row(item)
    if not ctx:
        return False
    info, art, profile = ctx
    if info.get("simkl_detail_checked") and not art.get("fanart"):
        return False
    if art.get("fanart"):
        return False

    from resources.lib.meta.artwork import PROFILE_ANIME_MOVIE, PROFILE_ANIME_SERIES, PROFILE_MOVIE
    from resources.lib.meta.provider_settings import art_limit

    if profile == PROFILE_ANIME_MOVIE:
        return art_limit("anime.fanart_limit", "anime") > 0
    if profile == PROFILE_ANIME_SERIES:
        return art_limit("anime.fanart_limit", "anime") > 0
    if profile == PROFILE_MOVIE:
        return art_limit("movies.fanart_limit", "movie") > 0
    return art_limit("tvshows.fanart_limit", "tvshow") > 0


def simkl_detail_needed(item: dict) -> bool:
    """True when a row still needs GET /movies|tv|anime/{id} before list paint."""
    if not isinstance(item, dict):
        return True
    info, _art = row_info_art(item)
    if not sync_row_list_paint_ready(item):
        return True
    if info.get("simkl_detail_checked"):
        # Detail already fetched: whatever is still missing (plot, English title...) Simkl does not have.
        return False
    if simkl_detail_plot_missing(item):
        return True
    if anime_film_totals_missing(info):
        return True
    if anime_title_slots_need_detail(info):
        return True
    if simkl_clearlogo_needed(item):
        return True
    if simkl_fanart_needed(item):
        return True
    if anime_display_season_detail_needed(item):
        return True
    return False


def _row_cast(item: dict) -> list:
    if not isinstance(item, dict):
        return []
    cast = item.get("cast")
    if isinstance(cast, list) and cast:
        return cast
    blob = item.get("simkl_object") if isinstance(item.get("simkl_object"), dict) else {}
    nested = blob.get("cast")
    return nested if isinstance(nested, list) else []


def simkl_detail_needed_for_episode_parent(item: dict) -> bool:
    """Parent rows for episode menus: title + poster only.

    Simkl often has no show plot (e.g. upcoming anime); do not block library episode
    menus on plot — full browse / watchlist still uses simkl_detail_needed.
    """
    if not isinstance(item, dict):
        return True
    return not sync_row_list_paint_ready(item)


def simkl_detail_needed_for_episode_parent_meta(item: dict) -> bool:
    """Poster, cast, and Simkl-owned fields. Show plot alone does not force a refetch."""
    if not isinstance(item, dict):
        return True
    if simkl_detail_needed_for_episode_parent(item):
        return True
    info, _art = row_info_art(item)
    if info.get("simkl_detail_checked"):
        # Detail already fetched: Simkl has no more cast/genres/English title to give.
        return False
    if not _row_cast(item):
        return True
    if anime_title_slots_need_detail(info):
        return True
    return not has_simkl_owned_metadata(info)


def simkl_detail_needed_reasons_for_episode_parent(item: dict) -> list[str]:
    """Why episode-parent warm still wants Simkl detail (plot excluded); mirrors the _meta gate."""
    if not isinstance(item, dict):
        return ["not_dict"]
    reasons: list[str] = []
    info, art = row_info_art(item)
    if not sync_row_list_paint_ready(item):
        if not (info.get("title") or item.get("title")):
            reasons.append("missing_title")
        poster = art.get("poster") or art.get("thumb") or info.get("poster")
        if not poster:
            reasons.append("missing_poster")
    if not _row_cast(item):
        reasons.append("no_cast")
    if not has_simkl_owned_metadata(info):
        reasons.append("no_simkl_owned_meta")
    if anime_title_slots_need_detail(info):
        reasons.append("anime_en_title_slot")
    if info.get("simkl_detail_checked"):
        reasons.append("detail_checked")
    return reasons or ["ok"]


def simkl_detail_needed_reasons(item: dict) -> list[str]:
    """Diagnostic labels for why simkl_detail_needed is true."""
    if not isinstance(item, dict):
        return ["not_dict"]
    reasons: list[str] = []
    if not sync_row_list_paint_ready(item):
        info, art = row_info_art(item)
        if not (info.get("title") or item.get("title")):
            reasons.append("missing_title")
        poster = art.get("poster") or art.get("thumb") or info.get("poster")
        if not poster:
            reasons.append("missing_poster")
        return reasons
    info, _ = row_info_art(item)
    if info.get("simkl_detail_checked"):
        return ["ok"]
    if simkl_detail_plot_missing(item):
        reasons.append("missing_plot")
    if anime_title_slots_need_detail(info):
        reasons.append("anime_en_title_slot")
    if not has_simkl_owned_metadata(info):
        reasons.append("missing_simkl_owned_meta")
    if simkl_clearlogo_needed(item):
        reasons.append("missing_clearlogo")
    if simkl_fanart_needed(item):
        reasons.append("missing_fanart")
    if anime_display_season_detail_needed(item):
        reasons.append("missing_anime_display_season")
    return reasons or ["ok"]
