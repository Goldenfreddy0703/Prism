"""Shared mark watched / unwatched logic for Simkl Manager and Kodi native menu bridge."""
from __future__ import annotations

import time
from contextlib import contextmanager

from resources.lib.database.session import get_sync_database
from resources.lib.modules.globals import g
from resources.lib.simkl.library_status import (
    _library_info,
    apply_local_library_status,
    apply_local_status_after_watch,
    drop_local_status_after_unwatch,
)
from resources.lib.simkl.payloads import info_to_history_payload
from resources.lib.simkl.statuses import resolved_watched_status_from_response


def _set_show_watch_edit_cooldown(show_id: int) -> None:
    """Skip immediate Simkl /sync/watched reconcile after a local watch edit."""
    g.set_runtime_setting(f"episode_watch_refresh_cooldown_{int(show_id)}", str(int(time.time())))


def finish_library_action(
    item_information: dict,
    *,
    refresh_container: bool = True,
    refresh_show_hub: bool = True,
    refresh_season_menu: bool = True,
) -> None:
    """Refresh visible lists after a watch-state edit."""
    from resources.lib.simkl.library_list_sync import mark_library_catalog_verified
    from resources.lib.simkl.statuses import library_hub_catalog

    info = _library_info(item_information)
    hub_catalog = library_hub_catalog(info)
    mark_library_catalog_verified(hub_catalog)
    if refresh_show_hub and hub_catalog in ("tv", "anime", "movie"):
        from resources.lib.meta.list_pipeline import get_list_store

        get_list_store("library").forget_items(hub_catalog if hub_catalog != "movie" else "movie")
    clear_watch_paint_caches(item_information)
    show_id = _get_show_id(item_information)
    mediatype = (info.get("mediatype") or "").lower()
    if show_id is not None and mediatype in ("tvshow", "season", "episode"):
        from resources.lib.simkl.menu_parent_refresh import (
            schedule_parent_folder_refresh,
            schedule_season_list_folder_refresh,
        )

        if refresh_show_hub:
            schedule_parent_folder_refresh(int(show_id))
        if refresh_season_menu:
            schedule_season_list_folder_refresh(int(show_id))
    if refresh_container:
        refreshed = g.refresh_visible_container()
        if not refreshed:
            g.container_refresh()
    g.trigger_widget_refresh(if_playing=False)


def clear_watch_paint_caches(item_information: dict) -> None:
    """Drop cached paint rows touched by a watch-state edit (manual toggle or playback)."""
    from resources.lib.meta.paint_cache import invalidate_item_caches

    info = _library_info(item_information)
    show_id = _get_show_id(item_information)
    mediatype = (info.get("mediatype") or "").lower()
    invalidate_item_caches(
        info.get("simkl_id"),
        mediatype=mediatype,
        show_id=show_id if mediatype in ("tvshow", "season", "episode") else None,
        drop_display=info.get("simkl_id") is not None,
    )


def _simkl_api():
    from resources.lib.indexers.simkl import SimklAPI

    return SimklAPI()


def _history_success(response, key: str) -> bool:
    if not response:
        return False
    added = response.get("added") or {}
    if isinstance(added.get(key), int) and added[key] > 0:
        return True
    if isinstance(added.get(key), list) and added[key]:
        return True
    if added.get("statuses"):
        return True
    return bool(added.get("episodes") or added.get("shows") or added.get("movies"))


def _remove_success(response, key: str) -> bool:
    if not response:
        return False
    deleted = response.get("deleted") or response.get("removed") or {}
    if not isinstance(deleted, dict):
        return False
    if isinstance(deleted.get(key), int) and deleted[key] > 0:
        return True
    for bucket in ("episodes", "shows", "movies", "anime"):
        val = deleted.get(bucket)
        if isinstance(val, int) and val > 0:
            return True
        if isinstance(val, list) and val:
            return True
    return False


def _episode_mark_coords(item_information: dict) -> tuple[int, int, int] | None:
    """Resolve (show_id, season, episode) for local DB watch columns (anime TVDB buckets)."""
    info = _watch_info(item_information)
    show_id = _get_show_id(item_information)
    if show_id is None:
        return None
    db = get_sync_database()
    from resources.lib.simkl.watch_coords import resolve_episode_mark_targets

    targets = resolve_episode_mark_targets(db, int(show_id), info)
    if targets:
        season, episode = targets[0]
        return int(show_id), int(season), int(episode)
    season = info.get("season")
    episode = info.get("episode")
    if episode is None:
        episode = info.get("number")
    if season is None or episode is None:
        return None
    return int(show_id), int(season), int(episode)


def _get_show_id(item_information: dict) -> int | None:
    from resources.lib.simkl.ids import parent_show_simkl_id, show_id_from_info, show_id_from_item

    if isinstance(item_information, dict):
        sid = show_id_from_item(item_information)
        if sid is not None:
            return int(sid)
    info = _watch_info(item_information)
    if not isinstance(info, dict):
        return None
    mediatype = (info.get("mediatype") or "").lower()
    if mediatype == "tvshow":
        raw = info.get("simkl_id")
        return int(raw) if raw is not None else None
    sid = parent_show_simkl_id(info)
    if sid is not None:
        return int(sid)
    return show_id_from_info(info)


def _season_mark_coords(item_information: dict) -> tuple[int, int] | None:
    info = _watch_info(item_information)
    show_id = _get_show_id(item_information)
    if show_id is None:
        return None
    db = get_sync_database()
    from resources.lib.simkl.watch_coords import resolve_db_season_number

    season = resolve_db_season_number(db, int(show_id), info)
    if season is None and info.get("season") is not None:
        season = int(info["season"])
    if season is None and info.get("tvdb_season") is not None:
        season = int(info["tvdb_season"]) or 1
    if season is None:
        return None
    return int(show_id), int(season)


def _season_is_display_folder(item_information: dict) -> bool:
    """Anime season menu folders (no storage ``menu_season``) own every regular episode."""
    return _watch_info(item_information).get("menu_season") is None


def _watch_info(item_or_full: dict) -> dict:
    return _library_info(item_or_full)


def _capture_watch_snapshots(item_information: dict, mediatype: str) -> tuple[int | None, int | None, dict | None, dict | None]:
    """Return (show_id, season, show_snapshot, season_snapshot) before a watch edit."""
    from resources.lib.simkl.watch_refresh_policy import season_watch_snapshot, show_watch_snapshot

    show_id = _get_show_id(item_information)
    if show_id is None:
        return None, None, None, None
    show_id = int(show_id)
    mediatype = (mediatype or "").lower()
    if mediatype == "episode":
        coords = _episode_mark_coords(item_information)
        if coords is None:
            return show_id, None, show_watch_snapshot(show_id), None
        _, season, _number = coords
        return show_id, season, show_watch_snapshot(show_id), season_watch_snapshot(show_id, season)
    if mediatype == "season":
        season_coords = _season_mark_coords(item_information)
        if season_coords is None:
            return show_id, None, show_watch_snapshot(show_id), None
        _, season = season_coords
        return show_id, season, show_watch_snapshot(show_id), season_watch_snapshot(show_id, season)
    if mediatype == "tvshow":
        return show_id, None, show_watch_snapshot(show_id), None
    return show_id, None, None, None


def _apply_episode_watch_local(db, item_information: dict, *, watched: bool) -> bool:
    """Update sync DB episode rows for a watch toggle (TV: one row; anime: menu + cour stub)."""
    show_id = _get_show_id(item_information)
    if show_id is None:
        return False
    info = _watch_info(item_information)
    from resources.lib.simkl.watch_coords import resolve_episode_mark_targets

    targets = resolve_episode_mark_targets(db, int(show_id), info)
    if not targets:
        return False
    catalog = db.show_catalog(int(show_id)) or "tv"
    if watched:
        from resources.lib.simkl.episode_catalog_sync import ensure_following_episode_rows

        ensure_following_episode_rows(db, int(show_id), *targets[0])
    for season, number in targets:
        if catalog == "anime":
            db.ensure_anime_watch_stub_row(int(show_id), int(season), int(number))
        if watched:
            db.mark_episode_watched(int(show_id), int(season), int(number))
        else:
            db.mark_episode_unwatched(int(show_id), int(season), int(number))
    return True


def _deferred_refresh_flags_after_edit(
    item_information: dict,
    mediatype: str,
    show_before: dict | None,
    season_before: dict | None,
    season: int | None,
) -> tuple[bool, bool]:
    from resources.lib.simkl.watch_refresh_policy import (
        deferred_drilldown_refresh_flags,
        season_watch_snapshot,
        show_watch_snapshot,
    )

    show_id = _get_show_id(item_information)
    if show_id is None:
        return True, True
    show_after = show_watch_snapshot(int(show_id))
    season_after = None
    if season is not None:
        season_after = season_watch_snapshot(int(show_id), int(season))
    flags = deferred_drilldown_refresh_flags(
        mediatype=mediatype,
        show_before=show_before,
        show_after=show_after,
        season_before=season_before,
        season_after=season_after,
    )
    return flags


@contextmanager
def _busy_spinner(enabled: bool):
    """Kodi busy spinner for the blocking part of a user-initiated watch edit."""
    if enabled:
        g.show_busy_dialog()
    try:
        yield
    finally:
        if enabled:
            g.close_busy_dialog()


def _notify(string_id: int) -> None:
    g.notification(
        f"{g.ADDON_NAME}: {g.get_language_string(30286)}",
        g.get_language_string(string_id),
    )


def _write_mark_watched(item_information: dict, info: dict, mediatype: str, *, silent: bool):
    """Simkl /sync/history + local watch flags. Returns ``(ok, simkl_response)``."""
    if mediatype == "season":
        season_coords = _season_mark_coords(item_information)
        if season_coords is None:
            return False, None
        get_sync_database().mark_season_watched(
            season_coords[0], season_coords[1], 1, whole_folder=_season_is_display_folder(item_information)
        )

    response = _simkl_api().add_to_history(info_to_history_payload(info))
    api_ok = (
        _history_success(response, "shows")
        or _history_success(response, "anime")
        or _history_success(response, "movies")
    )

    if mediatype == "movie":
        if not _history_success(response, "movies"):
            if not silent:
                _notify(30287)
            return False, response
        from resources.lib.simkl.library_status import ensure_library_row

        ensure_library_row(info)
        get_sync_database().mark_movie_watched(info["simkl_id"])
    elif mediatype == "season":
        if not api_ok:
            g.log(
                "Simkl history did not confirm season watch; local episode flags were updated",
                "info",
            )
    else:
        if not api_ok:
            if not silent:
                _notify(30287)
            return False, response
        if mediatype == "episode":
            if not _apply_episode_watch_local(get_sync_database(), item_information, watched=True):
                return False, response
        elif mediatype == "tvshow":
            get_sync_database().mark_show_watched(info["simkl_id"], 1)
    return True, response


def _write_mark_unwatched(item_information: dict, info: dict, mediatype: str, *, silent: bool) -> bool:
    """Simkl /sync/history/remove + local watch flags."""
    if mediatype == "season":
        season_coords = _season_mark_coords(item_information)
        if season_coords is None:
            return False
        # Local flags first: the season unwatch stands even if Simkl's reply is unclear.
        get_sync_database().mark_season_watched(
            season_coords[0], season_coords[1], 0, whole_folder=_season_is_display_folder(item_information)
        )

    response = _simkl_api().remove_from_history(info_to_history_payload(info))

    if mediatype == "movie":
        if not _remove_success(response, "movies"):
            if not silent:
                _notify(30287)
            return False
        get_sync_database().mark_movie_unwatched(info["simkl_id"])
    elif mediatype != "season":
        if not _remove_success(response, "episodes"):
            if not silent:
                _notify(30287)
            return False
        if mediatype == "episode":
            if not _apply_episode_watch_local(get_sync_database(), item_information, watched=False):
                return False
        elif mediatype == "tvshow":
            get_sync_database().mark_show_watched(info["simkl_id"], 0)
    return True


def apply_mark_watched(
    item_information: dict,
    *,
    silent: bool = False,
    refresh: bool = True,
) -> bool:
    """
    Mark item watched via Simkl API and local sync DB.
    Returns True when the local DB was updated successfully.
    """
    info = _watch_info(item_information)
    mediatype = (info.get("mediatype") or "").lower()
    if not mediatype or info.get("simkl_id") is None:
        return False

    # Spinner while Simkl is contacted; the result toast fires as soon as Simkl confirms
    # and the local watch flags are written. Status / list bookkeeping (which can fetch
    # Simkl metadata) runs after the toast.
    with _busy_spinner(not silent):
        _show_id_pre, season_pre, show_before, season_before = _capture_watch_snapshots(
            item_information, mediatype
        )
        ok, response = _write_mark_watched(item_information, info, mediatype, silent=silent)
    if not ok:
        return False

    show_id = _get_show_id(item_information)
    if show_id is not None and mediatype in ("tvshow", "episode", "season"):
        _set_show_watch_edit_cooldown(int(show_id))
    if not silent:
        _notify(30288)

    resolved = resolved_watched_status_from_response(response, info)
    if resolved:
        apply_local_library_status(item_information, resolved, touch_last_watched=True)
    else:
        apply_local_status_after_watch(item_information)

    if show_id is not None and mediatype in ("tvshow", "episode"):
        try:
            get_sync_database().refresh_show_episode_watch_state(int(show_id), force=True)
        except Exception:
            g.log_stacktrace()

    refresh_show_hub, refresh_season_menu = _deferred_refresh_flags_after_edit(
        item_information,
        mediatype,
        show_before,
        season_before,
        season_pre,
    )

    if mediatype == "episode":
        from resources.lib.simkl.watch_state import episode_play_count

        show_id = _get_show_id(item_information)
        play_count = episode_play_count(
            get_sync_database(),
            int(show_id) if show_id is not None else None,
            info,
            item=item_information,
        )
        item_information["play_count"] = play_count
        if isinstance(item_information.get("info"), dict):
            item_information["info"]["playcount"] = play_count

    if refresh:
        finish_library_action(
            item_information,
            refresh_container=refresh,
            refresh_show_hub=refresh_show_hub,
            refresh_season_menu=refresh_season_menu,
        )

    return True


def apply_mark_unwatched(
    item_information: dict,
    *,
    silent: bool = False,
    refresh: bool = True,
) -> bool:
    """Mark item unwatched via Simkl API and local sync DB."""
    info = _watch_info(item_information)
    mediatype = (info.get("mediatype") or "").lower()
    if not mediatype or info.get("simkl_id") is None:
        return False

    with _busy_spinner(not silent):
        _show_id_pre, season_pre, show_before, season_before = _capture_watch_snapshots(
            item_information, mediatype
        )
        ok = _write_mark_unwatched(item_information, info, mediatype, silent=silent)
    if not ok:
        return False

    show_id = _get_show_id(item_information)
    if show_id is not None and mediatype in ("tvshow", "episode", "season"):
        _set_show_watch_edit_cooldown(int(show_id))
    if not silent:
        _notify(30289)

    get_sync_database().remove_bookmark(info["simkl_id"])
    if mediatype in ("tvshow", "season", "episode"):
        from resources.lib.simkl.statuses import current_simkl_status

        prior_status = current_simkl_status(info)
        if prior_status == "completed":
            apply_local_library_status(item_information, "watching")
    drop_local_status_after_unwatch(item_information)
    refresh_show_hub, refresh_season_menu = _deferred_refresh_flags_after_edit(
        item_information,
        mediatype,
        show_before,
        season_before,
        season_pre,
    )

    if mediatype == "episode":
        from resources.lib.simkl.watch_state import episode_play_count

        show_id = _get_show_id(item_information)
        play_count = episode_play_count(
            get_sync_database(),
            int(show_id) if show_id is not None else None,
            _watch_info(item_information),
            item=item_information,
        )
        item_information["play_count"] = play_count
        if isinstance(item_information.get("info"), dict):
            item_information["info"]["playcount"] = play_count

    if refresh:
        finish_library_action(
            item_information,
            refresh_container=refresh,
            refresh_show_hub=refresh_show_hub,
            refresh_season_menu=refresh_season_menu,
        )
    return True
