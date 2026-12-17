"""Anime menu season/episode coordinates (TVDB buckets from Simkl episode meta)."""
from __future__ import annotations

from typing import Any


def menu_season_from_episode(episode: dict[str, Any] | None) -> int | None:
    if not isinstance(episode, dict):
        return None
    from resources.lib.simkl.field_map import anime_menu_season

    try:
        return int(anime_menu_season(episode))
    except (TypeError, ValueError):
        return None


def menu_episode_number_from_episode(
    episode: dict[str, Any] | None,
    menu_season: int | None = None,
) -> int | None:
    if not isinstance(episode, dict):
        return None
    from resources.lib.discover.normalize import _int_or_none
    from resources.lib.simkl.field_map import anime_menu_episode_number

    if menu_season is None:
        menu_season = menu_season_from_episode(episode)
    if menu_season is None:
        menu_season = 1
    fallback = _int_or_none(episode.get("number")) or _int_or_none(episode.get("episode"))
    try:
        value = anime_menu_episode_number(episode, int(menu_season), fallback)
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def anime_storage_coords(info: dict[str, Any]) -> tuple[int, int] | None:
    """``episodes.season`` / ``number`` for anime sync — menu buckets, not cour display."""
    if not isinstance(info, dict):
        return None
    if info.get("type") == "special" or info.get("episode_type") == "special":
        from resources.lib.discover.normalize import _int_or_none

        ep_num = _int_or_none(info.get("menu_episode"))
        if ep_num is None:
            ep_num = _int_or_none(info.get("anime_episode"))
        if ep_num is None:
            ep_num = _int_or_none(info.get("episode"))
        if ep_num is None:
            ep_num = _int_or_none(info.get("number"))
        if ep_num is None:
            return None
        return 0, int(ep_num)
    menu_season = info.get("menu_season")
    if menu_season is None:
        menu_season = menu_season_from_episode(info)
    if menu_season is None:
        return None
    menu_ep = info.get("menu_episode")
    if menu_ep is None:
        menu_ep = menu_episode_number_from_episode(info, int(menu_season))
    if menu_ep is None:
        return None
    return int(menu_season), int(menu_ep)


def episode_history_coords(info: dict[str, Any]) -> tuple[int, int]:
    """Simkl history API season/number for an anime episode menu row."""
    season = info.get("season")
    episode = info.get("episode") or info.get("number")
    if info.get("tvdb_season") is not None:
        tvdb_season = int(info["tvdb_season"])
        season = 1 if tvdb_season == 0 else tvdb_season
    if info.get("tvdb_episode") is not None:
        episode = info.get("tvdb_episode")
    return int(season or 1), int(episode or 0)
