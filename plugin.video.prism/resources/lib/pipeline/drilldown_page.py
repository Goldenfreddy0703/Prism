"""Fast drilldown menus: one Simkl episode-tree fetch, in-memory rows, deferred DB mill."""
from __future__ import annotations

import time
from typing import Any

from resources.lib.modules.globals import g

_RAM_TTL_SEC = 6 * 3600.0
_DRILLDOWN_ROW_RAM: dict[tuple[Any, ...], tuple[float, list[dict[str, Any]]]] = {}


def drilldown_fast_open_enabled() -> bool:
    return True


def load_raw_episode_tree(
    show_id: int,
    catalog: str,
    slug: str | None = None,
    *,
    db=None,
) -> list[dict[str, Any]]:
    from resources.lib.database.simkl_sync.milling import fetch_raw_show_episodes

    if db is None:
        from resources.lib.database.session import get_sync_database

        db = get_sync_database()
    api = db.simkl_api if db is not None else None
    return fetch_raw_show_episodes(int(show_id), str(catalog), slug=slug, api=api) or []


def _resolve_slug(db, show_id: int) -> str | None:
    try:
        return db._meta_slug(int(show_id), "shows")
    except Exception:
        return None


def _parent_show_fields(
    db,
    show_id: int,
    show_ctx: dict[str, Any] | None,
) -> tuple[dict | None, dict | None, list | None]:
    show_info = (show_ctx or {}).get("show_info") if show_ctx else None
    show_art = (show_ctx or {}).get("show_art") if show_ctx else None
    show_cast = (show_ctx or {}).get("show_cast") if show_ctx else None
    if isinstance(show_info, dict) and show_info:
        return show_info, show_art, show_cast
    meta = db._get_single_show_meta(int(show_id))
    if not isinstance(meta, dict):
        return show_info, show_art, show_cast
    from resources.lib.modules.metadataHandler import MetadataHandler

    return (
        MetadataHandler.simkl_info(meta) or show_info,
        meta.get("art") or show_art,
        meta.get("cast") or show_cast,
    )


def _format_milled_row(
    db,
    stub: dict[str, Any],
    *,
    show_info: dict | None,
    show_art: dict | None,
    show_cast: list | None,
    season_info: dict | None = None,
    season_art: dict | None = None,
) -> dict[str, Any]:
    """Map one Simkl episode-list stub plus the parent show already in memory. No provider HTTP."""
    simkl_object = stub.get("simkl_object") if isinstance(stub.get("simkl_object"), dict) else {}
    info = dict(simkl_object.get("info") or {})
    art = dict(simkl_object.get("art") or {})
    parent_art = dict(show_art or {})
    if isinstance(season_art, dict):
        for key, value in season_art.items():
            if value and not art.get(key):
                art[key] = value
    if isinstance(show_info, dict):
        show_title = show_info.get("title") or show_info.get("tvshowtitle")
        if show_title and not info.get("tvshowtitle"):
            info["tvshowtitle"] = show_title
    for key in ("poster", "fanart", "clearlogo", "landscape", "banner", "clearart"):
        value = parent_art.get(key)
        if not value:
            continue
        art.setdefault(f"tvshow.{key}", value)
        if key != "poster":
            art.setdefault(key, value)
    if not art.get("thumb"):
        still = art.get("poster")
        if still and info.get("mediatype") == "episode":
            art["thumb"] = still
        elif parent_art.get("poster"):
            art["thumb"] = parent_art["poster"]
            art.setdefault("poster", parent_art["poster"])
    if parent_art.get("fanart") and not art.get("fanart"):
        art["fanart"] = parent_art["fanart"]
    row: dict[str, Any] = {
        "simkl_id": stub.get("simkl_id") or info.get("simkl_id"),
        "simkl_show_id": stub.get("simkl_show_id") or info.get("simkl_show_id"),
        "season": stub.get("season", info.get("season")),
        "info": info,
        "art": art,
        "cast": list(show_cast or []),
    }
    row["args"] = db._create_args({"info": info, "art": art, "cast": row["cast"]})
    air_date = stub.get("air_date") or info.get("aired") or info.get("premiered") or info.get("air_date")
    if air_date:
        row["air_date"] = air_date
        info.setdefault("aired", air_date)
        info.setdefault("premiered", air_date)
    if stub.get("episode") is not None:
        row["episode"] = stub.get("episode")
    aired = stub.get("aired_episodes")
    if aired is not None:
        row["episode_count"] = int(aired)
        info["episode_count"] = int(aired)
        info.setdefault("aired_episodes", int(aired))
    if season_info and isinstance(season_info, dict) and not info.get("tvshowtitle"):
        info["tvshowtitle"] = season_info.get("tvshowtitle")
    row["_drilldown_menu"] = True
    return row


def _load_drilldown_episodes_from_db(
    db,
    show_id: int,
    catalog: str,
    season_num: int | None,
    *,
    flat_all: bool = False,
    paint_kwargs: dict | None = None,
) -> list[dict] | None:
    """Read-only local rows for drilldown (TV seasonEpisodes defers mill/watch to background)."""
    paint_kwargs = paint_kwargs or {}
    query: dict[str, Any] = {}
    for key in ("hide_unaired", "hide_watched", "hide_specials"):
        if key in paint_kwargs:
            query[key] = paint_kwargs[key]
    if flat_all:
        query["flat_all"] = True
    fetch = (
        db.fetch_anime_drilldown_episode_rows_paint_only
        if catalog == "anime"
        else db.fetch_drilldown_episode_rows_paint_only
    )
    rows = fetch(int(show_id), season=season_num, **query) or []
    if not rows:
        return None
    from resources.lib.database.sync_meta_cache import row_has_plot_meta
    from resources.lib.simkl.field_map import finalize_drilldown_menu_info

    prepared: list[dict] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        item = dict(row)
        info = item.get("info")
        if isinstance(info, dict):
            info = dict(info)
            finalize_drilldown_menu_info(info)
            item["info"] = info
        item["_drilldown_menu"] = True
        item["_watch_merged"] = True
        if row_has_plot_meta(item):
            item["_menu_display_ready"] = True
        prepared.append(item)
    return prepared


# Bump when the season/episode grouping changes so old disk pages are not reused.
_DRILLDOWN_CACHE_REV = "simkl-cour"


def _drilldown_cache_key(show_id: int, catalog: str, *parts: object) -> tuple:
    return (int(show_id), str(catalog), _DRILLDOWN_CACHE_REV, *parts)


def warm_episode_drilldown_caches_for_show(
    show_id: int,
    catalog: str,
    *,
    db=None,
    paint_kwargs: dict | None = None,
) -> None:
    """After season list opens, pre-build episode drilldown RAM caches (TV episode-meta pattern)."""
    if db is None:
        from resources.lib.database.session import get_sync_database

        db = get_sync_database()
    from resources.lib.meta.menu_paint_profile import MenuPaintProfile, profile_list_kwargs

    fast_kwargs = profile_list_kwargs(MenuPaintProfile.DRILLDOWN, drilldown_fast_open=True)
    if paint_kwargs:
        for key in ("hide_unaired", "hide_watched", "hide_specials"):
            if key in paint_kwargs:
                fast_kwargs[key] = paint_kwargs[key]

    season_nums: list[int] = []
    cache_key = _drilldown_cache_key(show_id, catalog, "seasons")
    cached_seasons = _cache_get(cache_key)
    if cached_seasons:
        for row in cached_seasons:
            info = row.get("info") if isinstance(row.get("info"), dict) else {}
            sn = row.get("season", info.get("season"))
            if sn is not None:
                try:
                    season_nums.append(int(sn))
                except (TypeError, ValueError):
                    continue
    if not season_nums and str(catalog) == "anime":
        from resources.lib.database.simkl_sync.milling import pull_show_seasons

        for season in pull_show_seasons(
            int(show_id), "anime", mill_episodes=False, group_by_display_season=True
        ) or []:
            sn = season.get("season")
            if sn is not None:
                season_nums.append(int(sn))
    elif not season_nums:
        raw = load_raw_episode_tree(int(show_id), str(catalog), db=db)
        from resources.lib.database.simkl_sync.milling import _season_num

        seen: set[int] = set()
        for ep in raw:
            if not isinstance(ep, dict):
                continue
            sn = _season_num(ep, str(catalog))
            if sn not in seen:
                seen.add(sn)
                season_nums.append(int(sn))
    for sn in sorted(set(season_nums)):
        if sn == 0:
            continue
        build_episode_menu_rows(
            int(show_id),
            str(catalog),
            sn,
            db=db,
            paint_kwargs=fast_kwargs,
        )


def _cache_get(key: tuple[Any, ...]) -> list[dict[str, Any]] | None:
    hit = _DRILLDOWN_ROW_RAM.get(key)
    if not hit:
        from resources.lib.meta.simkl_list_disk_cache import get_cached_page

        disk_key = ":".join(str(part) for part in key)
        cached = get_cached_page("drilldown", disk_key)
        if cached:
            return [dict(row) for row in cached if isinstance(row, dict)]
        return None
    expires_at, rows = hit
    if time.time() >= expires_at:
        _DRILLDOWN_ROW_RAM.pop(key, None)
        return None
    return [dict(row) for row in rows]


def _cache_put(key: tuple[Any, ...], rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    _DRILLDOWN_ROW_RAM[key] = (time.time() + _RAM_TTL_SEC, [dict(row) for row in rows])
    from resources.lib.meta.simkl_list_disk_cache import set_cached_page

    disk_key = ":".join(str(part) for part in key)
    set_cached_page("drilldown", disk_key, rows)


def _filter_episode_rows(rows: list[dict], paint_kwargs: dict) -> list[dict]:
    hide_specials = bool(paint_kwargs.get("hide_specials", False))
    hide_unaired = bool(paint_kwargs.get("hide_unaired", False))
    hide_watched = bool(paint_kwargs.get("hide_watched", False))
    from resources.lib.anime.film_parts import hide_whole_special
    from resources.lib.meta.paint_cache import _apply_list_filters

    filtered: list[dict] = []
    for row in hide_whole_special(rows):
        if hide_specials and int(row.get("season") or (row.get("info") or {}).get("season") or 0) == 0:
            continue
        if _apply_list_filters(row, "tvshow", hide_unaired=hide_unaired, hide_watched=hide_watched):
            continue
        filtered.append(row)
    return filtered


def _filter_season_rows(rows: list[dict], paint_kwargs: dict) -> list[dict]:
    hide_specials = bool(paint_kwargs.get("hide_specials", False))
    hide_unaired = bool(paint_kwargs.get("hide_unaired", False))
    hide_watched = bool(paint_kwargs.get("hide_watched", False))
    from resources.lib.meta.paint_cache import _apply_list_filters

    filtered: list[dict] = []
    for row in rows:
        if hide_specials and int(row.get("season") or 0) == 0:
            continue
        if _apply_list_filters(row, "tvshow", hide_unaired=hide_unaired, hide_watched=hide_watched):
            continue
        filtered.append(row)
    return filtered


def _drilldown_serial_profile(db, show_id: int) -> str:
    return "anime" if (db.show_catalog(int(show_id)) or "tv") == "anime" else "tv"


def clear_drilldown_cache_for_show(show_id: int) -> None:
    """Invalidate fast drilldown RAM/disk rows after local watch toggles."""
    sid = int(show_id)
    for key in list(_DRILLDOWN_ROW_RAM):
        if isinstance(key, tuple) and key and int(key[0]) == sid:
            _DRILLDOWN_ROW_RAM.pop(key, None)
    try:
        from resources.lib.database.session import get_sync_database
        from resources.lib.meta.simkl_list_disk_cache import _TABLE, _ensure_table

        db = get_sync_database()
        _ensure_table(db)  # table is lazy; after a DB rebuild it may not exist yet
        db.execute_sql(
            f"DELETE FROM {_TABLE} WHERE cache_key LIKE ?",
            (f"{sid}:%",),
        )
    except Exception:
        pass


def _ensure_season_watch_state_for_paint(
    db,
    show_id: int,
    catalog: str,
    *,
    skip_watch_refresh: bool = False,
) -> None:
    """Write missing per-episode watch flags before the season list is painted.

    The aligned check only calls Simkl when local flags disagree with the show total, so it
    runs even on fast drilldown opens (``skip_watch_refresh``).
    """
    del skip_watch_refresh
    from resources.lib.simkl.all_items_sync import ensure_show_episode_watch_aligned_for_paint

    ensure_show_episode_watch_aligned_for_paint(db, int(show_id), catalog=catalog)


def _ensure_anime_special_episode_rows(db, show_id: int, catalog: str) -> None:
    """Store season-0 specials the way TV does, when the shell exists but the episodes do not."""
    if str(catalog) != "anime" or db is None:
        return
    show_id = int(show_id)
    try:
        if db._has_episode_rows(show_id, season_num=0):
            return
        shell = db.fetchone(
            f"SELECT episode_count FROM {db._st().season} WHERE simkl_show_id=? AND season=0",
            (show_id,),
        )
        shell_count = int((shell or {}).get("episode_count") or 0)
    except Exception:
        return
    if shell_count <= 0:
        return
    show_meta = db._get_single_show_meta(show_id) or {"simkl_id": show_id, "catalog": "anime"}
    db.force_mill_shows(
        show_meta,
        mill_episodes=True,
        skip_provider_episode_updates=True,
        mill_season_filter=frozenset({0}),
        catalog="anime",
    )
    try:
        db.refresh_show_episode_watch_state(show_id, force=True)
    except Exception:
        pass
    try:
        db._refresh_show_and_season_statistics(show_id)
    except Exception:
        pass


def merge_watch_state_light(db, show_id: int, rows: list[dict]) -> list[dict]:
    """Season watch badges from local episode rows when the tree already exists."""
    if not rows:
        return rows
    from resources.lib.database.simkl_sync.serial_sync import serial_profile_scope

    with serial_profile_scope(db, _drilldown_serial_profile(db, show_id)):
        enriched = db._enrich_season_episode_counts(rows) or rows
        return db._enrich_season_watch_counts(int(show_id), enriched) or enriched


def _ensure_episode_watch_state_for_paint(
    db,
    show_id: int,
    catalog: str,
    *,
    season_num: int | None = None,
    flat_all: bool = False,
    expected_count: int | None = None,
    skip_watch_refresh: bool = False,
) -> None:
    """Write missing per-episode watch flags before the episode list is painted."""
    del season_num, flat_all, expected_count
    from resources.lib.simkl.all_items_sync import (
        _local_watched_episode_keys,
        ensure_show_episode_watch_aligned_for_paint,
    )

    ensure_show_episode_watch_aligned_for_paint(db, int(show_id), catalog=catalog)
    if skip_watch_refresh:
        return
    if db.simkl_api.is_authenticated():
        try:
            db.refresh_show_episode_watch_state(int(show_id), force=False)
        except Exception:
            pass


def _row_episode_coord(row: dict) -> tuple[int, int] | None:
    info = row.get("info") if isinstance(row.get("info"), dict) else {}
    menu_season = info.get("menu_season")
    if menu_season is not None:
        season_raw = menu_season
    else:
        season_raw = row.get("season", info.get("season"))
    menu_ep = info.get("menu_episode")
    if menu_ep is not None:
        ep_raw = menu_ep
    else:
        ep_raw = row.get("episode")
        if ep_raw is None:
            ep_raw = info.get("episode") if info.get("episode") is not None else info.get("number")
    try:
        if season_raw is None or ep_raw is None:
            return None
        return int(season_raw), int(ep_raw)
    except (TypeError, ValueError):
        return None


def _row_episode_watch_coords(row: dict) -> list[tuple[int, int]]:
    """
    Candidate (menu season, episode index) pairs for DB watch lookup.

    TV rows use menu/TVDB coords only. Anime may store cour-local episode numbers in the
    DB while menu_episode keeps the TVDB-absolute index — try both like watch reconcile.
    """
    info = row.get("info") if isinstance(row.get("info"), dict) else {}
    is_anime = info.get("catalog") == "anime" or info.get("mal_id")
    coords: list[tuple[int, int]] = []
    seen: set[tuple[int, int]] = set()

    def add(season_raw, ep_raw) -> None:
        if season_raw is None or ep_raw is None:
            return
        try:
            pair = (int(season_raw), int(ep_raw))
        except (TypeError, ValueError):
            return
        if pair not in seen:
            seen.add(pair)
            coords.append(pair)

    if not is_anime:
        primary = _row_episode_coord(row)
        return [primary] if primary else []

    season_fields: list[int] = []
    for raw in (info.get("menu_season"), row.get("season"), info.get("season")):
        if raw is None:
            continue
        try:
            val = int(raw)
        except (TypeError, ValueError):
            continue
        if val not in season_fields:
            season_fields.append(val)

    ep_fields = (
        info.get("menu_episode"),
        info.get("anime_episode"),
        info.get("number"),
        row.get("episode"),
        info.get("episode"),
    )
    for season_val in season_fields or [1]:
        for ep_raw in ep_fields:
            add(season_val, ep_raw)
    return coords


def _coord_watch_row_matches_stub(watch: dict, simkl_id: int, *, is_anime: bool) -> bool:
    """Reject coord fallback rows from another episode in a shared TVDB menu bucket."""
    if not is_anime:
        return True
    cand_sid = watch.get("simkl_id")
    if cand_sid is None:
        return False
    return int(cand_sid) == int(simkl_id)


def _anime_milled_watch_lookup(
    by_id: dict[int, dict],
    show_id: int,
    row: dict,
    simkl_id: int,
) -> tuple[dict | None, str]:
    """
    Match TV episode list behavior: Simkl watch flags often live on synthetic cour rows
    (synthetic_episode_id) while menus carry the real Simkl entity id from milling.
    """
    watch = by_id.get(int(simkl_id))
    try:
        if watch and int(watch.get("play_count") or 0) > 0:
            return watch, "simkl_id"
    except (TypeError, ValueError):
        pass

    info = row.get("info") if isinstance(row.get("info"), dict) else {}
    from resources.lib.simkl.ids import synthetic_episode_id

    season_raw = info.get("menu_season")
    if season_raw is None:
        season_raw = row.get("season") if row.get("season") is not None else info.get("season")
    cour_raw = info.get("anime_episode")
    if cour_raw is None:
        cour_raw = info.get("number")
    try:
        if season_raw is None or cour_raw is None:
            return watch, "simkl_id"
        synth_id = synthetic_episode_id(int(show_id), int(season_raw), int(cour_raw))
    except (TypeError, ValueError):
        return watch, "simkl_id"

    synth_watch = by_id.get(int(synth_id))
    if synth_watch:
        try:
            if int(synth_watch.get("play_count") or 0) > 0:
                return synth_watch, "synthetic"
        except (TypeError, ValueError):
            pass
    return watch, "simkl_id"


def _anime_synthetic_watch_ids(show_id: int, rows: list[dict]) -> list[int]:
    """Simkl reconcile stores cour watch on synthetic rows; menus use milled entity ids."""
    from resources.lib.simkl.ids import synthetic_episode_id

    extra: list[int] = []
    for row in rows:
        info = row.get("info") if isinstance(row.get("info"), dict) else {}
        if not (info.get("catalog") == "anime" or info.get("mal_id")):
            continue
        season_raw = info.get("menu_season")
        if season_raw is None:
            season_raw = row.get("season") if row.get("season") is not None else info.get("season")
        cour_raw = info.get("anime_episode")
        if cour_raw is None:
            cour_raw = info.get("number")
        try:
            if season_raw is None or cour_raw is None:
                continue
            extra.append(synthetic_episode_id(int(show_id), int(season_raw), int(cour_raw)))
        except (TypeError, ValueError):
            continue
    return extra


def merge_episode_watch_state_light(
    db,
    show_id: int,
    rows: list[dict],
    *,
    season_num: int | None = None,
) -> list[dict]:
    if not rows:
        return rows
    stub_ids = [int(row["simkl_id"]) for row in rows if row.get("simkl_id") is not None]
    if not stub_ids:
        return rows
    synth_ids = _anime_synthetic_watch_ids(int(show_id), rows)
    ids: list[int] = []
    seen: set[int] = set()
    for sid in (*stub_ids, *synth_ids):
        if sid in seen:
            continue
        seen.add(sid)
        ids.append(sid)
    from resources.lib.database.simkl_sync.serial_sync import serial_profile_scope
    from resources.lib.simkl.watch_state import _ids_sql

    profile = _drilldown_serial_profile(db, show_id)
    with serial_profile_scope(db, profile):
        st = db._st()
        # Ids go inline: Kodi's SQLite allows 999 "?" per query and One Piece has more episodes.
        watch_rows = db.fetchall(
            f"""
            SELECT e.simkl_id,
                   e.season,
                   e.number,
                   e.watched AS play_count,
                   b.resume_time AS resume_time,
                   b.percent_played AS percent_played,
                   e.user_rating
            FROM {st.episode} AS e
            LEFT JOIN bookmarks AS b ON e.simkl_id = b.simkl_id
            WHERE e.simkl_show_id = ? AND e.simkl_id IN ({_ids_sql(ids)})
            """,
            (int(show_id),),
        ) or []
        by_id = {int(row["simkl_id"]): row for row in watch_rows if row.get("simkl_id") is not None}
        if len(by_id) < len(ids):
            if season_num is not None:
                where = "e.simkl_show_id = ? AND e.season = ?"
                scope_params = [int(show_id), int(season_num)]
            else:
                where = "e.simkl_show_id = ? AND e.season > 0"
                scope_params = [int(show_id)]
            scope_rows = db.fetchall(
                f"""
                SELECT e.simkl_id,
                       e.season,
                       e.number,
                       e.watched AS play_count,
                       b.resume_time AS resume_time,
                       b.percent_played AS percent_played,
                       e.user_rating
                FROM {st.episode} AS e
                LEFT JOIN bookmarks AS b ON e.simkl_id = b.simkl_id
                WHERE {where}
                """,
                tuple(scope_params),
            ) or []
            for row in scope_rows:
                if row.get("simkl_id") is not None:
                    by_id[int(row["simkl_id"])] = row
            missing_ids = [sid for sid in ids if sid not in by_id]
            if missing_ids:
                global_rows = db.fetchall(
                    f"""
                    SELECT e.simkl_id,
                           e.season,
                           e.number,
                           e.watched AS play_count,
                           b.resume_time AS resume_time,
                           b.percent_played AS percent_played,
                           e.user_rating
                    FROM {st.episode} AS e
                    LEFT JOIN bookmarks AS b ON e.simkl_id = b.simkl_id
                    WHERE e.simkl_id IN ({_ids_sql(missing_ids)})
                    """
                ) or []
                for row in global_rows:
                    if row.get("simkl_id") is not None:
                        by_id[int(row["simkl_id"])] = row
    by_coord = {
        (int(row["season"]), int(row["number"])): row
        for row in by_id.values()
        if row.get("season") is not None and row.get("number") is not None
    }

    def _stamp_play_count(item: dict, play_count: int) -> dict:
        stamped = dict(item)
        stamped["play_count"] = play_count
        info = stamped.setdefault("info", {})
        if isinstance(info, dict):
            info["playcount"] = play_count if play_count > 0 else 0
        return stamped

    merged: list[dict] = []
    for row in rows:
        simkl_id = row.get("simkl_id")
        if simkl_id is None:
            merged.append(row)
            continue
        info_preview = row.get("info") if isinstance(row.get("info"), dict) else {}
        is_anime_row = bool(info_preview.get("catalog") == "anime" or info_preview.get("mal_id"))
        if is_anime_row:
            watch, _ = _anime_milled_watch_lookup(
                by_id, int(show_id), row, int(simkl_id)
            )
        else:
            watch = by_id.get(int(simkl_id))
        if not watch and not is_anime_row:
            for coord in _row_episode_watch_coords(row):
                candidate = by_coord.get(coord)
                if not candidate:
                    continue
                if not _coord_watch_row_matches_stub(
                    candidate, int(simkl_id), is_anime=is_anime_row
                ):
                    continue
                watch = candidate
                break
        if not watch:
            merged.append(_stamp_play_count(row, 0))
            continue
        try:
            play_count = int(watch.get("play_count") or 0)
        except (TypeError, ValueError):
            play_count = 0
        item = _stamp_play_count(row, play_count)
        if watch.get("resume_time") is not None:
            item["resume_time"] = watch.get("resume_time")
        if watch.get("percent_played") is not None:
            item["percent_played"] = watch.get("percent_played")
        if watch.get("user_rating") is not None:
            item["user_rating"] = watch.get("user_rating")
        merged.append(item)
    return merged


def build_season_menu_rows(
    show_id: int,
    catalog: str,
    *,
    db=None,
    show_ctx: dict | None = None,
    slug: str | None = None,
    paint_kwargs: dict | None = None,
) -> list[dict] | None:
    from resources.lib.database.simkl_sync.milling import pull_show_seasons

    if db is None:
        from resources.lib.database.session import get_sync_database

        db = get_sync_database()
    paint_kwargs = paint_kwargs or {}
    cache_key = _drilldown_cache_key(show_id, catalog, "seasons")
    cached = _cache_get(cache_key)
    if cached is not None:
        g.log(f"Menu perf: drilldown cache hit show={show_id} mode=seasons rows={len(cached)}", "debug")
        _ensure_anime_special_episode_rows(db, int(show_id), catalog)
        _ensure_season_watch_state_for_paint(
            db,
            int(show_id),
            catalog,
            skip_watch_refresh=bool((paint_kwargs or {}).get("skip_watch_refresh")),
        )
        return _filter_season_rows(merge_watch_state_light(db, show_id, cached), paint_kwargs)

    if slug is None:
        slug = _resolve_slug(db, show_id)
    raw = load_raw_episode_tree(show_id, catalog, slug=slug, db=db)
    if not raw:
        return None

    milled = pull_show_seasons(
        int(show_id),
        catalog,
        mill_episodes=False,
        slug=slug,
        drilldown_menu_finalize=True,
        group_by_display_season=True,
    )
    if not milled:
        return None

    show_info, show_art, show_cast = _parent_show_fields(db, show_id, show_ctx)
    rows = [_format_milled_row(db, season, show_info=show_info, show_art=show_art, show_cast=show_cast) for season in milled]
    if rows:
        _cache_put(cache_key, rows)
    _ensure_anime_special_episode_rows(db, int(show_id), catalog)
    _ensure_season_watch_state_for_paint(
        db,
        int(show_id),
        catalog,
        skip_watch_refresh=bool((paint_kwargs or {}).get("skip_watch_refresh")),
    )
    rows = merge_watch_state_light(db, show_id, rows)
    rows = _filter_season_rows(rows, paint_kwargs)
    g.log(
        f"Menu perf: drilldown_fast build seasons show={show_id} catalog={catalog} rows={len(rows or [])}",
        "debug",
    )
    return rows or None


def build_episode_menu_rows(
    show_id: int,
    catalog: str,
    season_num: int | None,
    *,
    flat_all: bool = False,
    db=None,
    show_ctx: dict | None = None,
    season_ctx: dict | None = None,
    slug: str | None = None,
    paint_kwargs: dict | None = None,
) -> list[dict] | None:
    from resources.lib.database.simkl_sync.milling import pull_show_seasons

    if db is None:
        from resources.lib.database.session import get_sync_database

        db = get_sync_database()
    paint_kwargs = paint_kwargs or {}
    mode = "flat" if flat_all else f"s{int(season_num) if season_num is not None else 0}"
    cache_key = _drilldown_cache_key(show_id, catalog, "episodes", mode)
    cached = _cache_get(cache_key)
    if cached is not None:
        g.log(f"Menu perf: drilldown cache hit show={show_id} mode={mode} rows={len(cached)}", "debug")
        if flat_all or season_num == 0:
            _ensure_anime_special_episode_rows(db, int(show_id), catalog)
        _ensure_episode_watch_state_for_paint(
            db,
            int(show_id),
            catalog,
            season_num=season_num,
            flat_all=flat_all,
            expected_count=len(cached),
            skip_watch_refresh=bool((paint_kwargs or {}).get("skip_watch_refresh")),
        )
        merged = merge_episode_watch_state_light(db, show_id, cached, season_num=season_num)
        return _filter_episode_rows(merged, paint_kwargs)

    build_started = time.time()
    skip_watch = bool((paint_kwargs or {}).get("skip_watch_refresh"))
    if slug is None:
        slug = _resolve_slug(db, show_id)
    raw_load_started = time.time()
    raw = load_raw_episode_tree(show_id, catalog, slug=slug, db=db)
    raw_load_ms = (time.time() - raw_load_started) * 1000.0

    rows: list[dict] = []
    source = "raw"
    mill_ms = 0.0

    if raw:
        mill_filter = None
        if not flat_all and season_num is not None:
            mill_filter = frozenset({int(season_num)})
        mill_started = time.time()
        milled = pull_show_seasons(
            int(show_id),
            catalog,
            mill_episodes=True,
            slug=slug,
            mill_season_filter=mill_filter,
            drilldown_menu_finalize=True,
            group_by_display_season=True,
        )
        mill_ms = (time.time() - mill_started) * 1000.0
        if milled:
            show_info, show_art, show_cast = _parent_show_fields(db, show_id, show_ctx)
            season_info = (season_ctx or {}).get("season_info") if season_ctx else None
            season_art = (season_ctx or {}).get("season_art") if season_ctx else None

            stubs: list[dict[str, Any]] = []
            if flat_all:
                for season in milled:
                    stubs.extend(season.get("episodes") or [])
                stubs.sort(key=lambda ep: (ep.get("season") or 0, ep.get("episode") or 0))
            else:
                target = int(season_num) if season_num is not None else None
                for season in milled:
                    if target is not None and int(season.get("season") or 0) != target:
                        continue
                    stubs.extend(season.get("episodes") or [])
                stubs.sort(key=lambda ep: ep.get("episode") or 0)

            rows = [
                _format_milled_row(
                    db,
                    stub,
                    show_info=show_info,
                    show_art=show_art,
                    show_cast=show_cast,
                    season_info=season_info,
                    season_art=season_art,
                )
                for stub in stubs
            ]

    if not rows:
        source = "db_readonly"
        db_started = time.time()
        db_rows = _load_drilldown_episodes_from_db(
            db,
            int(show_id),
            catalog,
            season_num,
            flat_all=flat_all,
            paint_kwargs=paint_kwargs,
        )
        db_ms = (time.time() - db_started) * 1000.0
        filtered_db = _filter_episode_rows(db_rows or [], paint_kwargs)
        rows = filtered_db
        if rows:
            g.log(
                f"Menu perf: drilldown_fast build episodes show={show_id} catalog={catalog} "
                f"mode={mode} source=db_readonly rows={len(rows)} ms={db_ms:.0f}",
                "debug",
            )

    if not rows:
        return None

    if rows:
        _cache_put(cache_key, rows)
    if flat_all or season_num == 0:
        _ensure_anime_special_episode_rows(db, int(show_id), catalog)
    _ensure_episode_watch_state_for_paint(
        db,
        int(show_id),
        catalog,
        season_num=season_num,
        flat_all=flat_all,
        expected_count=len(rows),
        skip_watch_refresh=skip_watch,
    )
    rows = merge_episode_watch_state_light(db, show_id, rows, season_num=season_num)
    for row in rows:
        if isinstance(row, dict):
            row["_watch_merged"] = True
    rows = _filter_episode_rows(rows, paint_kwargs)
    total_ms = (time.time() - build_started) * 1000.0
    g.log(
        f"Menu perf: drilldown_fast build episodes show={show_id} catalog={catalog} mode={mode} "
        f"source={source} rows={len(rows)} ms={total_ms:.0f}",
        "debug",
    )
    return rows or None


class DrilldownPagePipeline:
    """Symmetry with CatalogPagePipeline for season/episode drilldown."""

    @staticmethod
    def fast_open_enabled() -> bool:
        return drilldown_fast_open_enabled()
