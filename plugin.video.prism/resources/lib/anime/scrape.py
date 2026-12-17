"""Anime torrent scraper context for a4kScrapers."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from resources.lib.anime.coordinates import (
    menu_episode_number_from_episode,
    menu_season_from_episode,
)
from resources.lib.discover.normalize import _int_or_none
from resources.lib.simkl.field_map import tvdb_from_episode


def is_anime_item(ep_info: dict[str, Any], item_info: dict[str, Any] | None) -> bool:
    """True when the episode should use anime torrent scraper filters."""
    item_info = item_info or {}
    if ep_info.get("catalog") == "anime" or item_info.get("catalog") == "anime":
        return True
    for key in ("mal_id", "mal_show_id", "anidb_id", "anilist_id", "kitsu_id"):
        if ep_info.get(key):
            return True
    genres = ep_info.get("genre", [])
    if not isinstance(genres, list):
        genres = [genres] if genres else []
    for genre in genres:
        genre_lower = str(genre).lower()
        if "anime" in genre_lower:
            return True
        if "animation" in genre_lower:
            country = (ep_info.get("country_origin") or "").upper()
            if country in ("JP", "JPN", "JAPAN", "CN", "CHN", "CHINA"):
                return True
    return False


@dataclass(frozen=True)
class ScrapeCoords:
    menu_season: int | None
    menu_episode: int | None
    cour_season: int | None
    cour_episode: int | None
    tvdb_season: int | None
    tvdb_episode: int | None


def _episode_fallback_num(ep_info: dict[str, Any]) -> int | None:
    return _first_int(ep_info.get("number"), ep_info.get("episode"))


def resolve_scrape_coordinates(
    ep_info: dict[str, Any],
    show_info: dict[str, Any] | None = None,
) -> ScrapeCoords:
    """TVDB menu vs Simkl cour coordinates for a4k ``simple_info`` (not display ``season``)."""
    show_info = show_info or {}
    if not isinstance(ep_info, dict):
        return ScrapeCoords(None, None, None, None, None, None)

    menu_season = _int_or_none(ep_info.get("menu_season"))
    if menu_season is None:
        menu_season = menu_season_from_episode(ep_info)

    menu_episode = _int_or_none(ep_info.get("menu_episode"))
    if menu_episode is None:
        menu_episode = menu_episode_number_from_episode(ep_info, menu_season)

    tvdb_season, tvdb_episode = tvdb_from_episode(ep_info)
    if menu_season is None and tvdb_season is not None:
        menu_season = 1 if int(tvdb_season) == 0 else int(tvdb_season)

    cour_episode = _first_int(ep_info.get("anime_episode"))
    if cour_episode is None:
        cour_episode = _episode_fallback_num(ep_info)

    cour_season = _first_int(ep_info.get("anime_season"))
    if cour_season is None and is_anime_item(ep_info, ep_info):
        from resources.lib.anime.display_season import (
            anime_show_detail_from_meta,
            detail_resolve_source,
            resolve_kodi_anime_season,
        )

        parent = ep_info.get("show_info") if isinstance(ep_info.get("show_info"), dict) else show_info
        if anime_show_detail_from_meta(parent):
            resolve_src = detail_resolve_source(parent)
            cour_season = resolve_kodi_anime_season(resolve_src, tvdb_menu_season=menu_season)
        elif cour_episode is not None and ep_info.get("type") != "special":
            cour_season = _first_int(ep_info.get("season"))

    return ScrapeCoords(
        menu_season=menu_season,
        menu_episode=menu_episode,
        cour_season=cour_season,
        cour_episode=cour_episode,
        tvdb_season=tvdb_season,
        tvdb_episode=tvdb_episode,
    )


def stamp_menu_coordinates_if_missing(info: dict[str, Any], show_info: dict[str, Any] | None = None) -> None:
    """Persist menu bucket before ``apply_anime_kodi_display_numbers`` overwrites ``season``."""
    if not isinstance(info, dict) or not is_anime_item(info, info):
        return
    if info.get("menu_season") is not None and info.get("menu_episode") is not None:
        return
    coords = resolve_scrape_coordinates(info, show_info)
    if coords.menu_season is not None:
        info.setdefault("menu_season", int(coords.menu_season))
    if coords.menu_episode is not None:
        info.setdefault("menu_episode", int(coords.menu_episode))


def _first_int(*values: Any) -> int | None:
    for value in values:
        parsed = _int_or_none(value)
        if parsed is not None:
            return parsed
    return None


def _status_value(ep_info: dict[str, Any], show_info: dict[str, Any] | None) -> str:
    for source in (ep_info, show_info or {}):
        status = source.get("status")
        if status:
            return str(status)
    return ""


def build_anime_simple_info_fields(
    ep_info: dict[str, Any],
    item_info: dict[str, Any] | None,
    show_info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return extra simple_info keys for anime scrapers (empty dict for non-anime)."""
    item_info = item_info or {}
    if not is_anime_item(ep_info, item_info):
        return {}

    show_info = show_info or ep_info.get("show_info") if isinstance(ep_info.get("show_info"), dict) else show_info
    if not isinstance(show_info, dict):
        show_info = item_info.get("_parent_show_info") or {}

    from resources.lib.anime.franchise_parts import apply_franchise_parts_to_simple_info

    apply_franchise_parts_to_simple_info(ep_info, show_info)

    show_ids = show_info.get("ids") if isinstance(show_info.get("ids"), dict) else {}
    ep_ids = ep_info.get("ids") if isinstance(ep_info.get("ids"), dict) else {}

    fields: dict[str, Any] = {}
    coords = resolve_scrape_coordinates(ep_info, show_info)

    for flat_key, sources in (
        ("mal_id", (ep_info, show_info, ep_ids, show_ids)),
        ("anidb_id", (ep_info, show_info, ep_ids, show_ids)),
        ("anilist_id", (ep_info, show_info, ep_ids, show_ids)),
        ("kitsu_id", (ep_info, show_info, ep_ids, show_ids)),
        ("tvdb_id", (ep_info, show_info, ep_ids, show_ids)),
        ("simkl_id", (ep_info, show_info, ep_ids, show_ids)),
    ):
        value = None
        for source in sources:
            if not isinstance(source, dict):
                continue
            if flat_key == "mal_id":
                value = source.get("mal_id") or source.get("mal") or source.get("mal_show_id")
            elif flat_key == "simkl_id":
                value = source.get("simkl_id") or source.get("simkl")
            else:
                value = source.get(flat_key)
            if value is not None:
                break
        if value is not None:
            fields[flat_key] = value

    status = _status_value(ep_info, show_info)
    if status:
        fields["status"] = status

    duration = ep_info.get("duration") or show_info.get("duration")
    if duration is not None:
        fields["duration"] = duration

    if coords.cour_season is not None:
        fields["alternative_season"] = str(coords.cour_season)
    if coords.cour_episode is not None:
        fields["alternative_episode"] = str(coords.cour_episode)
        fields["simkl_episode_number"] = str(coords.cour_episode)

    tvdb_menu_season = coords.tvdb_season
    if tvdb_menu_season is None and isinstance(show_info, dict):
        mapped = show_info.get("mapped_tvdb_seasons")
        if isinstance(mapped, list) and mapped:
            first = _int_or_none(mapped[0])
            if first is not None:
                tvdb_menu_season = 1 if int(first) == 0 else int(first)
    if tvdb_menu_season is not None:
        bucket = 1 if int(tvdb_menu_season) == 0 else int(tvdb_menu_season)
        fields["thetvdb_season"] = str(bucket)

    for key in ("anime_part", "tvdb_part"):
        value = show_info.get(key) if isinstance(show_info, dict) else None
        if value is None:
            value = ep_info.get(key)
        if value is not None:
            fields[key] = str(int(value))
    tvdb_part = fields.get("tvdb_part")
    if tvdb_part is not None:
        fields["thetvdb_part"] = tvdb_part

    return fields


__all__ = [
    "ScrapeCoords",
    "build_anime_simple_info_fields",
    "is_anime_item",
    "resolve_scrape_coordinates",
    "stamp_menu_coordinates_if_missing",
]