"""Watchlist sort helpers (Otaku-style / Simkl all-items fields)."""
from __future__ import annotations

from resources.lib.modules.globals import g
from resources.lib.simkl.statuses import MOVIE_STATUS_OPTIONS, SHOW_STATUS_OPTIONS

SORT_TITLE = 0
SORT_RATING = 1
SORT_PROGRESS = 2
SORT_LAST_WATCHED = 3
SORT_DATE_ADDED = 4

NEXTUP_SORT_OPTIONS = [30089, 30863]
WATCHLIST_FIELD_OPTIONS = [30860, 30861, 30862, 30863, 30864]
WATCHLIST_ORDER_OPTIONS = [30866, 30867]

CATALOG_LABEL_IDS = {"movie": 30833, "tv": 30834, "anime": 30494}
GLOBAL_CATALOG = "global"
GLOBAL_LABEL_ID = 31045

_DEFAULT_NEXTUP_SORT = 0
_DEFAULT_NEXTUP_ORDER = 1
_DEFAULT_WATCHLIST_SORTFIELD = SORT_LAST_WATCHED
_DEFAULT_WATCHLIST_ORDER = 1

_LAST_CATALOG_KEY = "general.librarysort.lastcatalog"
_LAST_STATUS_KEY = "general.librarysort.laststatus"

_UNKNOWN_DATE_CUTOFF = "2000-01-01"
_UNSET = -1


def statuses_for_catalog(catalog: str) -> tuple[str, ...]:
    if catalog == "movie":
        return tuple(status for status, _ in MOVIE_STATUS_OPTIONS)
    return tuple(status for status, _ in SHOW_STATUS_OPTIONS)


def is_global_catalog(catalog: str | None) -> bool:
    return normalize_selection_catalog(catalog) == GLOBAL_CATALOG


def normalize_selection_catalog(catalog: str | None) -> str:
    if catalog in (GLOBAL_CATALOG, "movie", "tv", "anime"):
        return catalog
    return GLOBAL_CATALOG


def normalize_catalog(catalog: str | None) -> str:
    if catalog in ("movie", "tv", "anime"):
        return catalog
    return "tv"


def normalize_status(catalog: str, status: str | None) -> str:
    if is_global_catalog(catalog):
        return "watching"
    statuses = statuses_for_catalog(catalog)
    if status in statuses:
        return status
    return statuses[0]


def default_sortfield_for_status(status: str) -> int:
    if status == "watching":
        return SORT_LAST_WATCHED
    return SORT_DATE_ADDED


def default_order_for_status(_status: str) -> bool:
    return True


def _option_label(option_ids: list[int], index: int) -> str:
    if not option_ids:
        return ""
    index = index % len(option_ids)
    return g.get_language_string(option_ids[index])


def _status_sortfield_key(catalog: str, status: str) -> str:
    return f"general.watchlist.sortfield.{catalog}.{status}"


def _status_order_key(catalog: str, status: str) -> str:
    return f"general.watchlist.order.{catalog}.{status}"


def get_last_catalog() -> str:
    return normalize_selection_catalog(g.get_setting(_LAST_CATALOG_KEY))


def get_last_status(catalog: str | None = None) -> str:
    catalog = normalize_selection_catalog(catalog or get_last_catalog())
    if is_global_catalog(catalog):
        return "watching"
    return normalize_status(catalog, g.get_setting(_LAST_STATUS_KEY))


def set_last_selection(catalog: str, status: str) -> None:
    catalog = normalize_selection_catalog(catalog)
    g.set_setting(_LAST_CATALOG_KEY, catalog)
    if not is_global_catalog(catalog):
        g.set_setting(_LAST_STATUS_KEY, normalize_status(catalog, status))


def global_selection_label() -> str:
    return g.get_language_string(GLOBAL_LABEL_ID)


def selection_label(catalog: str, status: str) -> str:
    if is_global_catalog(catalog):
        return global_selection_label()

    from resources.lib.simkl.statuses import STATUS_LABEL_IDS

    status_key = normalize_status(catalog, status)
    status_text = g.get_language_string(STATUS_LABEL_IDS[status_key])
    catalog_text = g.get_language_string(CATALOG_LABEL_IDS[normalize_catalog(catalog)])
    return f"{status_text} - {catalog_text}"


def _nextup_catalog(catalog: str | None) -> str | None:
    """TV and Anime keep their own Next Up settings. Global edits the shared pair."""
    if catalog in ("tv", "anime"):
        return catalog
    return None


def _nextup_sort_key(catalog: str | None) -> str:
    catalog = _nextup_catalog(catalog)
    return f"nextup.sort.{catalog}" if catalog else "nextup.sort"


def _nextup_order_key(catalog: str | None) -> str:
    catalog = _nextup_catalog(catalog)
    return f"nextup.order.{catalog}" if catalog else "nextup.order"


def get_nextup_sort(catalog: str | None = None) -> int:
    catalog = _nextup_catalog(catalog)
    if catalog:
        value = g.get_int_setting(_nextup_sort_key(catalog), _UNSET)
        if 0 <= value < len(NEXTUP_SORT_OPTIONS):
            return value
    value = g.get_int_setting("nextup.sort", _DEFAULT_NEXTUP_SORT)
    if value < 0 or value >= len(NEXTUP_SORT_OPTIONS):
        value = _DEFAULT_NEXTUP_SORT
    return value


def set_nextup_sort(value: int, catalog: str | None = None) -> None:
    if value < 0 or value >= len(NEXTUP_SORT_OPTIONS):
        value = _DEFAULT_NEXTUP_SORT
    catalog = _nextup_catalog(catalog)
    g.set_setting(_nextup_sort_key(catalog), str(value))
    if catalog is None:
        for target in ("tv", "anime"):
            g.set_setting(_nextup_sort_key(target), str(value))
    clear_library_sort_order()


def get_nextup_sort_label(catalog: str | None = None) -> str:
    return _option_label(NEXTUP_SORT_OPTIONS, get_nextup_sort(catalog))


def cycle_nextup_sort(catalog: str | None = None) -> None:
    set_nextup_sort((get_nextup_sort(catalog) + 1) % len(NEXTUP_SORT_OPTIONS), catalog)


def get_nextup_order_desc(catalog: str | None = None) -> bool:
    catalog = _nextup_catalog(catalog)
    if catalog:
        value = g.get_int_setting(_nextup_order_key(catalog), _UNSET)
        if value >= 0:
            return value == 1
    return g.get_int_setting("nextup.order", _DEFAULT_NEXTUP_ORDER) == 1


def set_nextup_order_desc(descending: bool, catalog: str | None = None) -> None:
    catalog = _nextup_catalog(catalog)
    stored = "1" if descending else "0"
    g.set_setting(_nextup_order_key(catalog), stored)
    if catalog is None:
        for target in ("tv", "anime"):
            g.set_setting(_nextup_order_key(target), stored)
    clear_library_sort_order()


def get_nextup_order_label(catalog: str | None = None) -> str:
    return _option_label(WATCHLIST_ORDER_OPTIONS, 1 if get_nextup_order_desc(catalog) else 0)


def toggle_nextup_order(catalog: str | None = None) -> None:
    set_nextup_order_desc(not get_nextup_order_desc(catalog), catalog)


def _filter_setting_key(catalog: str, scope: str, field: str) -> str:
    return f"library.filter.{normalize_catalog(catalog)}.{scope}.{field}"


def default_library_filter(catalog: str, scope: str, field: str) -> bool:
    """Next Up and Watching start with the two caught-up filters on."""
    if field not in ("incomplete", "lastep"):
        return False
    if normalize_catalog(catalog) == "movie" or scope not in ("nextup", "watching"):
        return False
    return True


def get_library_filters(catalog: str, scope: str) -> tuple[bool, bool, bool]:
    """Return (not_rated, hide_finished, last_episode_complete)."""
    not_rated = g.get_bool_setting(
        _filter_setting_key(catalog, scope, "notrated"),
        default_library_filter(catalog, scope, "notrated"),
    )
    if normalize_catalog(catalog) == "movie":
        return bool(not_rated), False, False
    hide_finished = g.get_bool_setting(
        _filter_setting_key(catalog, scope, "incomplete"),
        default_library_filter(catalog, scope, "incomplete"),
    )
    last_episode = hide_finished and g.get_bool_setting(
        _filter_setting_key(catalog, scope, "lastep"),
        default_library_filter(catalog, scope, "lastep"),
    )
    return bool(not_rated), bool(hide_finished), bool(last_episode)


def library_filter_token(catalog: str, scope: str) -> str:
    not_rated, hide_finished, last_episode = get_library_filters(catalog, scope)
    return f"{int(not_rated)}{int(hide_finished)}{int(last_episode)}"


def set_library_filter(catalog: str, scope: str, field: str, enabled: bool) -> None:
    if field not in ("notrated", "incomplete", "lastep"):
        return
    g.set_setting(_filter_setting_key(catalog, scope, field), "true" if enabled else "false")
    if field == "incomplete" and not enabled:
        g.set_setting(_filter_setting_key(catalog, scope, "lastep"), "false")
    clear_library_sort_order()


def toggle_library_filter(catalog: str, scope: str, field: str) -> None:
    current = g.get_bool_setting(
        _filter_setting_key(catalog, scope, field),
        default_library_filter(catalog, scope, field),
    )
    set_library_filter(catalog, scope, field, not current)


def library_filter_enabled(catalog: str, scope: str, field: str) -> bool:
    if field == "lastep":
        return get_library_filters(catalog, scope)[2]
    return g.get_bool_setting(
        _filter_setting_key(catalog, scope, field),
        default_library_filter(catalog, scope, field),
    )


def reset_library_filters(catalog: str | None = None) -> None:
    catalogs = (normalize_catalog(catalog),) if catalog else ("movie", "tv", "anime")
    for cat in catalogs:
        scopes = list(statuses_for_catalog(cat))
        if cat != "movie":
            scopes.append("nextup")
        for scope in scopes:
            for field in ("notrated", "incomplete", "lastep"):
                enabled = default_library_filter(cat, scope, field)
                g.set_setting(_filter_setting_key(cat, scope, field), "true" if enabled else "false")
    clear_library_sort_order()


def library_status_list_id(catalog: str, status: str) -> str:
    from resources.lib.meta.list_pipeline import make_list_id

    return make_list_id(status, library_filter_token(catalog, status))


def nextup_menu_list_id(catalog: str, *, limited: bool, paging: bool, page_limit: int) -> str:
    from resources.lib.meta.list_pipeline import make_list_id

    return make_list_id(
        "next_up",
        catalog,
        int(get_nextup_sort(catalog) == 1),
        int(get_nextup_order_desc(catalog)),
        library_filter_token(catalog, "nextup"),
        int(limited),
        int(paging),
        page_limit,
    )


def get_watchlist_sortfield() -> int:
    value = g.get_int_setting("general.watchlist.sortfield", _DEFAULT_WATCHLIST_SORTFIELD)
    if value < SORT_TITLE or value > SORT_DATE_ADDED:
        value = _DEFAULT_WATCHLIST_SORTFIELD
    return value


def set_watchlist_sortfield(value: int) -> None:
    if value < SORT_TITLE or value > SORT_DATE_ADDED:
        value = _DEFAULT_WATCHLIST_SORTFIELD
    g.set_setting("general.watchlist.sortfield", str(value))
    propagate_global_to_all_menus()
    clear_library_sort_order()


def get_watchlist_sortfield_label() -> str:
    return _option_label(WATCHLIST_FIELD_OPTIONS, get_watchlist_sortfield())


def cycle_watchlist_sortfield() -> None:
    set_watchlist_sortfield((get_watchlist_sortfield() + 1) % len(WATCHLIST_FIELD_OPTIONS))


def get_watchlist_order_desc() -> bool:
    return g.get_int_setting("general.watchlist.order", _DEFAULT_WATCHLIST_ORDER) == 1


def set_watchlist_order_desc(descending: bool) -> None:
    g.set_setting("general.watchlist.order", "1" if descending else "0")
    propagate_global_to_all_menus()
    clear_library_sort_order()


def get_watchlist_order_label() -> str:
    return _option_label(WATCHLIST_ORDER_OPTIONS, 1 if get_watchlist_order_desc() else 0)


def toggle_watchlist_order() -> None:
    set_watchlist_order_desc(not get_watchlist_order_desc())


def propagate_global_to_all_menus() -> None:
    """Push global watchlist sort settings to every library menu."""
    field = get_watchlist_sortfield()
    descending = get_watchlist_order_desc()
    for catalog in ("movie", "tv", "anime"):
        for status in statuses_for_catalog(catalog):
            g.set_setting(_status_sortfield_key(catalog, status), str(field))
            g.set_setting(_status_order_key(catalog, status), "1" if descending else "0")


def reset_catalog_sort_to_global(catalog: str) -> None:
    """Reset every menu in a catalog to the current global sort settings."""
    catalog = normalize_catalog(catalog)
    field = get_watchlist_sortfield()
    descending = get_watchlist_order_desc()
    statuses = statuses_for_catalog(catalog)
    for status in statuses:
        g.clear_setting(_status_sortfield_key(catalog, status))
        g.clear_setting(_status_order_key(catalog, status))
    for status in statuses:
        set_status_sortfield(catalog, status, field)
        set_status_order_desc(catalog, status, descending)
    if catalog in ("tv", "anime"):
        set_nextup_sort(_DEFAULT_NEXTUP_SORT, catalog)
        set_nextup_order_desc(_DEFAULT_NEXTUP_ORDER == 1, catalog)
    reset_library_filters(catalog)
    clear_library_sort_order()


def get_status_sortfield(catalog: str, status: str) -> int:
    catalog = normalize_catalog(catalog)
    status = normalize_status(catalog, status)
    value = g.get_int_setting(_status_sortfield_key(catalog, status), _UNSET)
    if SORT_TITLE <= value <= SORT_DATE_ADDED:
        return value
    return get_watchlist_sortfield()


def set_status_sortfield(catalog: str, status: str, value: int) -> None:
    catalog = normalize_catalog(catalog)
    status = normalize_status(catalog, status)
    if value < SORT_TITLE or value > SORT_DATE_ADDED:
        value = default_sortfield_for_status(status)
    g.set_setting(_status_sortfield_key(catalog, status), str(value))
    clear_library_sort_order()


def get_status_sortfield_label(catalog: str, status: str) -> str:
    return _option_label(WATCHLIST_FIELD_OPTIONS, get_status_sortfield(catalog, status))


def cycle_status_sortfield(catalog: str, status: str) -> None:
    catalog = normalize_catalog(catalog)
    status = normalize_status(catalog, status)
    current = get_status_sortfield(catalog, status)
    set_status_sortfield(catalog, status, (current + 1) % len(WATCHLIST_FIELD_OPTIONS))


def get_status_order_desc(catalog: str, status: str) -> bool:
    catalog = normalize_catalog(catalog)
    status = normalize_status(catalog, status)
    value = g.get_int_setting(_status_order_key(catalog, status), _UNSET)
    if value < 0:
        return get_watchlist_order_desc()
    return value == 1


def set_status_order_desc(catalog: str, status: str, descending: bool) -> None:
    catalog = normalize_catalog(catalog)
    status = normalize_status(catalog, status)
    g.set_setting(_status_order_key(catalog, status), "1" if descending else "0")
    clear_library_sort_order()


def get_status_order_label(catalog: str, status: str) -> str:
    return _option_label(WATCHLIST_ORDER_OPTIONS, 1 if get_status_order_desc(catalog, status) else 0)


def toggle_status_order(catalog: str, status: str) -> None:
    catalog = normalize_catalog(catalog)
    status = normalize_status(catalog, status)
    set_status_order_desc(catalog, status, not get_status_order_desc(catalog, status))


def reset_status_sort_defaults(catalog: str, status: str) -> None:
    catalog = normalize_catalog(catalog)
    status = normalize_status(catalog, status)
    set_status_sortfield(catalog, status, default_sortfield_for_status(status))
    set_status_order_desc(catalog, status, default_order_for_status(status))


def reset_global_sort_defaults() -> None:
    set_nextup_sort(_DEFAULT_NEXTUP_SORT)
    set_nextup_order_desc(_DEFAULT_NEXTUP_ORDER == 1)
    g.set_setting("general.watchlist.sortfield", str(_DEFAULT_WATCHLIST_SORTFIELD))
    g.set_setting("general.watchlist.order", str(_DEFAULT_WATCHLIST_ORDER))
    propagate_global_to_all_menus()
    reset_library_filters()
    clear_library_sort_order()


def reset_library_sort_defaults() -> None:
    reset_global_sort_defaults()
    for catalog in ("movie", "tv", "anime"):
        for status in statuses_for_catalog(catalog):
            reset_status_sort_defaults(catalog, status)


def get_watchlist_sort_config(
    catalog: str | None = None,
    status: str | None = None,
) -> tuple[int, bool]:
    """Return (sort_field, descending)."""
    if catalog and status:
        return get_status_sortfield(catalog, status), get_status_order_desc(catalog, status)
    return get_watchlist_sortfield(), get_watchlist_order_desc()


def _latest_timestamp(*values) -> str:
    best = ""
    for value in values:
        text = _normalize_timestamp(value)
        if text > best:
            best = text
    return best


def _normalize_timestamp(value) -> str:
    if not value:
        return ""
    text = str(value)
    if text[:4] < _UNKNOWN_DATE_CUTOFF[:4]:
        return ""
    return text


def _info_from_sync_row(item: dict) -> dict:
    if not isinstance(item, dict):
        return {}
    info = (item.get("simkl_object") or {}).get("info")
    if isinstance(info, dict):
        return info
    info = item.get("info")
    return info if isinstance(info, dict) else {}


def clear_library_sort_order() -> None:
    """Drop cached library list order after Configure Library Sorting changes."""
    from resources.lib.meta.list_pipeline import get_list_store

    get_list_store("library").forget_order()


def _menu_sort_title(info: dict, catalog: str) -> str:
    """Same label the library menu shows, without the optional anime dub decoration."""
    if catalog == "anime":
        from resources.lib.anime.titles import display_name_for_row
        from resources.lib.simkl.field_map import ensure_anime_title_slots

        ensure_anime_title_slots(info)
        name = display_name_for_row(
            info,
            fallback=info.get("title") or info.get("tvshowtitle"),
            apply_dub=False,
        )
        return str(name or "")
    if g.get_bool_setting("general.meta.showoriginaltitle", False) and info.get("originaltitle"):
        return str(info.get("originaltitle"))
    return str(info.get("title") or info.get("tvshowtitle") or info.get("name") or "")


def _sort_key(info: dict, catalog: str, sort_field: int):
    if sort_field == SORT_TITLE:
        return (_menu_sort_title(info, catalog).lower(),)

    if sort_field == SORT_RATING:
        rating = info.get("user_rating")
        try:
            return (int(rating) if rating is not None else 0,)
        except (TypeError, ValueError):
            return (0,)

    if sort_field == SORT_PROGRESS:
        if catalog == "movie":
            watched = info.get("watched")
            if watched is None:
                watched = 0
            try:
                return (1.0 if int(watched or 0) else 0.0,)
            except (TypeError, ValueError):
                return (0.0,)
        watched = info.get("watched_episodes_count")
        total = info.get("total_episodes_count")
        try:
            watched = int(watched or 0)
            total = int(total or 0)
        except (TypeError, ValueError):
            return (0,)
        if total <= 0:
            return (0,)
        return (watched / total,)

    if sort_field == SORT_LAST_WATCHED:
        return (_normalize_timestamp(info.get("last_watched_at")),)

    if sort_field == SORT_DATE_ADDED:
        return (_normalize_timestamp(info.get("dateadded")),)

    return ("",)


def sort_sync_items(items: list[dict], catalog: str) -> list[dict]:
    if len(items) < 2:
        return items
    sort_field, descending = get_watchlist_sort_config()
    items.sort(
        key=lambda row: _sort_key(_info_from_sync_row(row), catalog, sort_field),
        reverse=descending,
    )
    return items


def _load_db_sort_meta(refs: list[dict], catalog: str) -> dict[int, dict]:
    if not refs:
        return {}

    from resources.lib.database.session import get_sync_database

    ids = [int(ref["simkl_id"]) for ref in refs if ref.get("simkl_id") is not None]
    if not ids:
        return {}

    placeholders = ",".join("?" * len(ids))
    if catalog == "movie":
        query = f"""
        SELECT simkl_id, info, last_watched_at, user_rating, watched
        FROM movies
        WHERE simkl_id IN ({placeholders})
        """
    else:
        serial_catalog = "anime" if catalog == "anime" else "tv"
        query = f"""
        SELECT simkl_id, info, last_watched_at, user_rating, unwatched_episodes
        FROM shows
        WHERE catalog = ? AND simkl_id IN ({placeholders})
        """

    if catalog == "movie":
        rows = get_sync_database().fetchall(query, tuple(ids))
    else:
        rows = get_sync_database().fetchall(query, (serial_catalog,) + tuple(ids))

    meta: dict[int, dict] = {}
    for row in rows:
        simkl_id = int(row["simkl_id"])
        info = row.get("info") if isinstance(row.get("info"), dict) else {}
        merged = dict(info)
        if catalog == "movie":
            if row.get("last_watched_at"):
                merged["last_watched_at"] = row.get("last_watched_at")
            if row.get("user_rating") is not None:
                merged["user_rating"] = row.get("user_rating")
            if row.get("watched") is not None:
                merged["watched"] = row.get("watched")
        else:
            # Simkl list fields on the show info blob. Local episode_count /
            # watched_episodes are the stored season size, not the site totals.
            # The column is updated when Simkl's last-watched time arrives later
            # than the stored info blob, so keep whichever timestamp is newer.
            latest = _latest_timestamp(merged.get("last_watched_at"), row.get("last_watched_at"))
            if latest:
                merged["last_watched_at"] = latest
            # Changes at once with a local edit; the Simkl counts above wait for the next sync.
            merged["unwatched_episodes"] = row.get("unwatched_episodes")
            if merged.get("user_rating") is None and row.get("user_rating") is not None:
                merged["user_rating"] = row.get("user_rating")
        meta[simkl_id] = merged
    return meta


def _has_user_rating(info: dict) -> bool:
    rating = info.get("user_rating")
    if rating is None or rating == "":
        return False
    try:
        return int(rating) > 0
    except (TypeError, ValueError):
        return False


def _is_finished_title(info: dict, catalog: str) -> bool:
    if catalog == "movie":
        try:
            return int(info.get("watched") or 0) > 0
        except (TypeError, ValueError):
            return False
    try:
        watched = int(info.get("watched_episodes_count") or 0)
        total = int(info.get("total_episodes_count") or 0)
        unwatched = int(info.get("unwatched_episodes") or 0)
    except (TypeError, ValueError):
        return False
    return total > 0 and watched >= total and unwatched <= 0


def _episode_has_aired(air_date, cutoff: str) -> bool:
    if not air_date:
        return True
    return str(air_date) < cutoff


def _caught_up_show_ids(show_ids: list[int]) -> set[int]:
    """Shows with no aired episode left after the last one marked watched.

    A paused playback on the next episode does not count. Simkl keeps that
    resume point separate from watch history.
    """
    if not show_ids:
        return set()
    from resources.lib.database.session import get_sync_database
    from resources.lib.modules.air_date_delay import aired_cutoff_datetime_string

    cutoff = aired_cutoff_datetime_string()
    db = get_sync_database()
    caught_up: set[int] = set()
    for start in range(0, len(show_ids), 400):
        chunk = show_ids[start:start + 400]
        placeholders = ",".join("?" * len(chunk))
        rows = db.fetchall(
            f"""
            SELECT simkl_show_id, season, number, watched, air_date
            FROM episodes
            WHERE season > 0
              AND simkl_show_id IN ({placeholders})
            """,
            tuple(chunk),
        )
        by_show: dict[int, list] = {}
        for row in rows or []:
            show_id = row.get("simkl_show_id")
            if show_id is None:
                continue
            by_show.setdefault(int(show_id), []).append(row)
        for show_id, episodes in by_show.items():
            last_watched = None
            for episode in episodes:
                try:
                    watched = int(episode.get("watched") or 0)
                    season = int(episode.get("season") or 0)
                    number = int(episode.get("number") or 0)
                except (TypeError, ValueError):
                    continue
                if watched < 1 or season <= 0:
                    continue
                position = (season, number)
                if last_watched is None or position > last_watched:
                    last_watched = position
            has_next_aired = False
            for episode in episodes:
                try:
                    watched = int(episode.get("watched") or 0)
                    season = int(episode.get("season") or 0)
                    number = int(episode.get("number") or 0)
                except (TypeError, ValueError):
                    continue
                if watched > 0 or season <= 0:
                    continue
                if not _episode_has_aired(episode.get("air_date"), cutoff):
                    continue
                if last_watched is None or (season, number) > last_watched:
                    has_next_aired = True
                    break
            if not has_next_aired:
                caught_up.add(show_id)
    return caught_up


def _keep_filtered_id(simkl_id: int, info: dict, catalog: str, flags: tuple[bool, bool, bool], caught_up: set[int]) -> bool:
    not_rated, hide_finished, last_episode = flags
    if not_rated and _has_user_rating(info):
        return False
    if hide_finished and _is_finished_title(info, catalog):
        return False
    if last_episode and simkl_id in caught_up:
        return False
    return True


def apply_watchlist_filters(refs: list[dict], catalog: str, status: str) -> list[dict]:
    flags = get_library_filters(catalog, status)
    if not any(flags):
        return refs
    meta = _load_db_sort_meta(refs, catalog)
    show_ids = [int(ref["simkl_id"]) for ref in refs if ref.get("simkl_id") is not None]
    partial = _caught_up_show_ids(show_ids) if flags[2] and catalog != "movie" else set()
    kept = []
    for ref in refs:
        simkl_id = ref.get("simkl_id")
        if simkl_id is None:
            kept.append(ref)
            continue
        info = meta.get(int(simkl_id), {})
        if _keep_filtered_id(int(simkl_id), info, catalog, flags, partial):
            kept.append(ref)
    return kept


def filter_nextup_rows(rows: list[dict], catalog: str) -> list[dict]:
    flags = get_library_filters(catalog, "nextup")
    if not any(flags):
        return rows
    refs = [
        {"simkl_id": row.get("simkl_show_id")}
        for row in rows
        if isinstance(row, dict) and row.get("simkl_show_id") is not None
    ]
    meta = _load_db_sort_meta(refs, catalog)
    show_ids = [int(ref["simkl_id"]) for ref in refs]
    partial = _caught_up_show_ids(show_ids) if flags[2] else set()
    kept = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        show_id = row.get("simkl_show_id")
        if show_id is None:
            kept.append(row)
            continue
        info = meta.get(int(show_id), {})
        if _keep_filtered_id(int(show_id), info, catalog, flags, partial):
            kept.append(row)
    return kept


def sort_library_refs(
    refs: list[dict],
    catalog: str,
    status: str | None = None,
    *,
    apply_filters: bool = True,
) -> list[dict]:
    refs = list(refs or [])
    if apply_filters and status:
        refs = apply_watchlist_filters(refs, catalog, status)
    if len(refs) < 2:
        return refs
    sort_field, descending = get_watchlist_sort_config(catalog, status)
    if sort_field == SORT_LAST_WATCHED and catalog in ("tv", "anime") and status:
        from resources.lib.simkl.library_list_sync import refresh_show_last_watched

        refresh_show_last_watched(catalog, status)
    meta_by_id = _load_db_sort_meta(refs, catalog)
    refs.sort(
        key=lambda ref: _sort_key(meta_by_id.get(int(ref["simkl_id"]), {}), catalog, sort_field),
        reverse=descending,
    )
    return refs
