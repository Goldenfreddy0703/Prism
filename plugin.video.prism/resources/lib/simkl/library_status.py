"""Immediate local Simkl library status updates for My Library lists."""
from __future__ import annotations

import xbmc

from resources.lib.modules.globals import g
from resources.lib.simkl.statuses import library_catalog, library_hub_catalog, library_row_id


def manager_title() -> str:
    """Heading of the manager and its notifications: Simkl's name only while signed in."""
    return f"{g.ADDON_NAME}: {g.get_language_string(30286 if g.get_setting('simkl.auth') else 31539)}"


def _library_db(catalog: str):
    """Return the session sync DB with movie/show watch helpers."""
    from resources.lib.database.session import get_sync_database

    return get_sync_database()


def _library_info(item_or_info: dict) -> dict:
    if not isinstance(item_or_info, dict):
        return {}
    info = item_or_info.get("info")
    if isinstance(info, dict):
        merged = dict(info)
        for key in (
            "mediatype",
            "simkl_id",
            "season",
            "episode",
            "catalog",
            "play_count",
            "library_status",
            "tvdb_season",
            "tvdb_episode",
            "anime_episode",
            "anime_season",
            "menu_season",
            "menu_episode",
        ):
            if item_or_info.get(key) is not None and merged.get(key) is None:
                merged[key] = item_or_info[key]
        for key in ("episode_count", "watched_episodes", "unwatched_episodes"):
            if item_or_info.get(key) is not None and merged.get(key) is None:
                merged[key] = item_or_info[key]
            count_alias = "watched_episodes_count" if key == "watched_episodes" else None
            if count_alias and merged.get(count_alias) is None and item_or_info.get(key) is not None:
                merged[count_alias] = item_or_info[key]
        action_args = item_or_info.get("action_args")
        if isinstance(action_args, dict):
            for key in ("mediatype", "simkl_id", "season", "episode", "catalog", "library_status"):
                if action_args.get(key) is not None and merged.get(key) is None:
                    merged[key] = action_args[key]
        return merged
    return item_or_info




def queue_library_sync(*, user_initiated: bool = True) -> None:
    force = "1" if user_initiated else "0"
    xbmc.executebuiltin(
        f'RunPlugin("plugin://plugin.video.prism/?action=syncSimklActivities&force={force}")'
    )


def _sync_dict_from_info(info: dict, catalog: str) -> dict | None:
    """Build a Simkl-owned sync dict — never persist TMDB-enriched info blobs."""
    row_id = library_row_id(info)
    if row_id is None:
        return None

    from resources.lib.database.session import get_sync_database
    from resources.lib.simkl.enrich import _simkl_detail_sync_dict, _sync_dict_from_db_row

    sid = int(row_id)
    table = "movies" if catalog == "movie" else "shows"
    db = get_sync_database()
    row = db.fetchone(
        f"SELECT simkl_id, info, art, tmdb_id, tvdb_id, imdb_id FROM {table} WHERE simkl_id=?",
        (sid,),
    )
    if row:
        sync = _sync_dict_from_db_row(row, catalog)
        if sync:
            return sync

    return _simkl_detail_sync_dict(sid, catalog)


def ensure_library_row(item_or_info: dict) -> int | None:
    """Ensure a movies/shows row exists; fetch or insert if missing."""
    info = _library_info(item_or_info)
    row_id = library_row_id(info)
    if row_id is None:
        return None

    from resources.lib.database.simkl_sync.serial_access import sync_show_table_for_catalog

    catalog = library_catalog(info)
    table = "movies" if catalog == "movie" else sync_show_table_for_catalog(catalog)
    db = _library_db(catalog)
    simkl_id = int(row_id)
    if db.fetchone(f"SELECT simkl_id FROM {table} WHERE simkl_id=?", (simkl_id,)):
        return simkl_id

    media_type = "movies" if catalog == "movie" else table
    db._get_single_meta(simkl_id, media_type)
    if db.fetchone(f"SELECT simkl_id FROM {table} WHERE simkl_id=?", (simkl_id,)):
        return simkl_id

    sync_item = _sync_dict_from_info(info, catalog)
    if not sync_item:
        return None

    if catalog == "movie":
        db.insert_simkl_movies([sync_item], force_meta=True)
    else:
        db.insert_simkl_shows([sync_item], force_meta=True)

    if db.fetchone(f"SELECT simkl_id FROM {table} WHERE simkl_id=?", (simkl_id,)):
        return simkl_id
    return None


def resolve_status_after_watch(item_or_info: dict) -> str | None:
    info = _library_info(item_or_info)
    mediatype = (info.get("mediatype") or "").lower()
    if mediatype in ("movie", "movies"):
        return "completed"

    show_id = library_row_id(info)
    if show_id is None:
        return "watching"

    from resources.lib.database.session import get_sync_database
    from resources.lib.database.simkl_sync.serial_sync import serial_profile_scope

    catalog = library_hub_catalog(info) or library_catalog(info) or "tv"
    profile = "anime" if catalog == "anime" else "tv"
    db = get_sync_database()
    with serial_profile_scope(db, profile):
        row = db.fetchone(
            f"SELECT unwatched_episodes, info FROM {db._st().show} WHERE simkl_id=?",
            (int(show_id),),
        )
        unaired = db.fetchone(
            f"SELECT 1 AS ok FROM {db._st().episode} WHERE simkl_show_id=? AND season > 0 "
            "AND Datetime(air_date) >= Datetime(?) LIMIT 1",
            (int(show_id), db._get_aired_cutoff()),
        )
    if not row:
        return "watching"
    try:
        unwatched = int(row.get("unwatched_episodes") or 0)
    except (TypeError, ValueError):
        return "watching"
    if unwatched > 0 or unaired:
        return "watching"
    # Simkl keeps a caught-up show on Watching until it has ended.
    show_info = row.get("info") if isinstance(row.get("info"), dict) else {}
    airing = str(show_info.get("status") or "").lower() in ("airing", "ongoing", "premiere")
    return "watching" if airing else "completed"


def apply_local_library_status(
    item_or_info: dict,
    status: str | None,
    *,
    touch_last_watched: bool = False,
    queue_sync: bool = False,
) -> bool:
    info = _library_info(item_or_info)
    simkl_id = ensure_library_row(item_or_info)
    if simkl_id is None:
        g.log("apply_local_library_status: unable to ensure library row", "debug")
        return False

    catalog = library_catalog(info)
    hub_catalog = library_hub_catalog(info)
    db = _library_db(catalog)
    from resources.lib.database.simkl_sync.serial_sync import serial_profile_scope

    profile = "anime" if hub_catalog == "anime" else "tv"
    with serial_profile_scope(db, profile):
        prior_row = db.fetchone(
            f"SELECT simkl_status FROM {db._st().show} WHERE simkl_id=?",
            (int(simkl_id),),
        ) if catalog != "movie" else db.fetchone(
            "SELECT simkl_status FROM movies WHERE simkl_id=?",
            (int(simkl_id),),
        )
    prior_status = (prior_row or {}).get("simkl_status")

    db.set_simkl_status(simkl_id, catalog, status)

    if str(status or "") != str(prior_status or ""):
        from resources.lib.discover.catalog_store import sync_items_for_refs
        from resources.lib.discover.sync_bridge import insert_discover_page
        from resources.lib.meta.paint_cache import invalidate_item_caches
        from resources.lib.simkl.library_cache import invalidate_library_cache
        from resources.lib.simkl.library_list_sync import mark_library_catalog_verified

        # Hub can differ from the storage catalog (anime films), so drop the hub's list too.
        invalidate_library_cache(hub_catalog)
        mark_library_catalog_verified(hub_catalog)
        invalidate_item_caches(int(simkl_id), mediatype=info.get("mediatype"))
        seed_refs = [{"simkl_id": int(simkl_id), "catalog": hub_catalog}]
        seed_items = sync_items_for_refs(hub_catalog, seed_refs)
        if seed_items:
            insert_discover_page(hub_catalog, seed_items, force_simkl_meta=True)

    if status == "completed":
        if catalog == "movie":
            # The player and Mark as Watched already counted this play; only a plain move to Completed has not.
            if not (db.fetchone("SELECT watched FROM movies WHERE simkl_id=?", (int(simkl_id),)) or {}).get("watched"):
                db.mark_movie_watched(simkl_id)
        else:
            db.mark_show_watched(simkl_id, 1)

    if touch_last_watched:
        now = str(db._get_datetime_now())
        updates = {"last_watched_at": now}
        if status:
            updates["simkl_status"] = status
        db.patch_stored_info(
            "movies" if catalog == "movie" else "shows",
            simkl_id,
            updates,
            columns={"last_watched_at": now},
        )

    if queue_sync:
        queue_library_sync()

    return True


def _forget_show_watch_date(db, show_id: int) -> None:
    db.patch_stored_info(
        "shows", show_id, drop=("last_watched_at",), columns={"last_watched_at": None}, create=False
    )


def drop_local_status_after_unwatch(item_or_info: dict) -> None:
    """Take a title nobody has watched any part of off Watching / Completed.

    Only for signed-out users: Simkl moves the title itself and the next sync brings that back.
    """
    from resources.lib.simkl.statuses import current_simkl_status

    info = _library_info(item_or_info)
    row_id = library_row_id(info)
    if row_id is None:
        return
    catalog = library_catalog(info)
    db = _library_db(catalog)
    if db.simkl_api.is_authenticated():
        return
    query = (
        "SELECT 1 FROM movies WHERE simkl_id=? AND watched > 0"
        if catalog == "movie"
        else "SELECT 1 FROM episodes WHERE simkl_show_id=? AND watched > 0 LIMIT 1"
    )
    if db.fetchone(query, (int(row_id),)):
        return
    if catalog != "movie":  # Recently Watched lists shows by this date
        _forget_show_watch_date(db, int(row_id))
    if current_simkl_status({**info, "simkl_status": None}) in ("watching", "completed"):
        apply_local_library_status(item_or_info, None)


def remove_local_library_item(item_or_info: dict) -> None:
    """Forget list status, watched marks, rating and resume points of a movie or whole show."""
    info = _library_info(item_or_info)
    row_id = library_row_id(info)
    apply_local_library_status(item_or_info, None)
    if row_id is None:
        return
    catalog = library_catalog(info)
    db = _library_db(catalog)
    row_id = int(row_id)
    db.set_user_rating(row_id, catalog, None)
    if catalog == "movie":
        db.mark_movie_unwatched(row_id)
        db.remove_bookmark(row_id)
        return
    # Marking a show downloads all its episodes, so only do it when there is something to unmark.
    if db.fetchone(
        "SELECT 1 FROM shows WHERE simkl_id=? AND (watched_episodes > 0 OR EXISTS "
        "(SELECT 1 FROM episodes WHERE simkl_show_id=shows.simkl_id AND watched > 0))",
        (row_id,),
    ):
        db.mark_show_watched(row_id, 0)
    _forget_show_watch_date(db, row_id)
    db.execute_sql(
        [
            "UPDATE episodes SET watched=0, last_watched_at=NULL WHERE simkl_show_id=?",
            "DELETE FROM bookmarks WHERE type='episode' AND simkl_id IN "
            "(SELECT simkl_id FROM episodes WHERE simkl_show_id=?)",
        ],
        (row_id,),
    )


def apply_local_status_after_watch(item_or_info: dict, *, queue_sync: bool = False) -> bool:
    status = resolve_status_after_watch(item_or_info)
    return apply_local_library_status(
        item_or_info,
        status,
        touch_last_watched=True,
        queue_sync=queue_sync,
    )
