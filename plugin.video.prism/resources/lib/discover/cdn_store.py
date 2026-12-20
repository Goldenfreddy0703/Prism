"""In-memory discover row store built from live Simkl CDN JSON."""
from __future__ import annotations

import json
import os
import pickle
import re
import threading
import time
from typing import Any, Dict, Tuple

from resources.lib.indexers.simkl_cdn import TRENDING_CACHE_HOURS, SimklCDN
from resources.lib.modules.globals import g

RowKey = Tuple[str, int]
RowStore = Dict[RowKey, Dict[str, Any]]

_LIST_SIZE = 500

_warm_lock = threading.Lock()
_warm_ready_event = threading.Event()
_warm_row_store: RowStore | None = None
_warm_row_store_at: float = 0.0

_CDN_WARM_DONE_KEY = "prism.cdn_trending_warm.done_at"
_CDN_WARM_IN_PROGRESS_KEY = "prism.cdn_trending_warm.in_progress"
_CDN_WARM_STORE_NAME = "cdn_trending_store.pkl"
_CDN_WARM_WAIT_PICKLE_SEC = 120.0
_CDN_WARM_IN_PROGRESS_STALE_SEC = 180.0

_COMBINED_CATALOG_KEY = {"movie": "movies", "tv": "tv", "anime": "anime"}
_SLUG_TO_CATALOG = {"movies": "movie", "tv": "tv", "anime": "anime"}
_TRENDING_CDN_PATH = re.compile(
    r"^/discover/trending/(movies|tv|anime)/(today|week|month)_(\d+)\.json$"
)


def _non_empty_str(v: Any) -> str | None:
    if v is None:
        return None
    if isinstance(v, str) and not v.strip():
        return None
    return str(v)


def _blank_row(catalog: str, simkl_id: int) -> dict[str, Any]:
    return {
        "simkl_id": simkl_id,
        "catalog": catalog,
        "slug": None,
        "title": None,
        "url": None,
        "poster": None,
        "fanart": None,
        "overview": None,
        "release_date": None,
        "rank": None,
        "drop_rate": None,
        "watched": None,
        "plan_to_watch": None,
        "country": None,
        "runtime": None,
        "status": None,
        "network": None,
        "director": None,
        "certification": None,
        "theater": None,
        "season_name_year": None,
        "studios": None,
        "metadata_line": None,
        "anime_type": None,
        "total_episodes": None,
        "total_specials": None,
        "trailer": None,
        "genres_json": None,
        "ids_json": None,
        "ratings_json": None,
        "mdblist_score": None,
        "streams_json": None,
        "watch_providers_json": None,
        "extras_json": None,
    }


def _ensure_row(store: RowStore, catalog: str, simkl_id: int) -> dict[str, Any]:
    key: RowKey = (catalog, int(simkl_id))
    if key not in store:
        store[key] = _blank_row(catalog, int(simkl_id))
    return store[key]


def _merge_str_field(row: dict[str, Any], key: str, val: Any) -> None:
    s = _non_empty_str(val)
    if not s:
        return
    if row.get(key) in (None, ""):
        row[key] = s


def _merge_rank(row: dict[str, Any], new_rank: Any) -> None:
    if new_rank is None:
        return
    try:
        rank = int(new_rank)
    except (TypeError, ValueError):
        return
    if rank <= 0:
        return
    old = row.get("rank")
    row["rank"] = rank if old is None or old <= 0 else min(int(old), rank)


def _merge_watched_max(row: dict[str, Any], val: Any) -> None:
    if val is None:
        return
    try:
        watched = int(val)
    except (TypeError, ValueError):
        return
    old = row.get("watched")
    row["watched"] = watched if old is None else max(int(old), watched)


def _merge_plan_to_watch(row: dict[str, Any], val: Any) -> None:
    if val is None:
        return
    try:
        plan = int(val)
    except (TypeError, ValueError):
        return
    old = row.get("plan_to_watch")
    if old is None or plan > int(old):
        row["plan_to_watch"] = plan


def _merge_from_trending_blob(row: dict[str, Any], blob: dict[str, Any]) -> None:
    ids = blob.get("ids") or {}
    genres = blob.get("genres")
    _merge_str_field(row, "slug", ids.get("slug"))
    _merge_str_field(row, "title", blob.get("title"))
    _merge_str_field(row, "title_romaji", blob.get("title_romaji"))
    _merge_str_field(row, "url", blob.get("url"))
    _merge_str_field(row, "poster", blob.get("poster"))
    _merge_str_field(row, "fanart", blob.get("fanart"))
    _merge_str_field(row, "overview", blob.get("overview"))
    _merge_str_field(row, "release_date", blob.get("release_date"))
    _merge_rank(row, blob.get("rank"))
    _merge_str_field(row, "drop_rate", blob.get("drop_rate"))
    _merge_str_field(row, "country", blob.get("country"))
    _merge_str_field(row, "runtime", blob.get("runtime"))
    _merge_str_field(row, "status", blob.get("status"))
    _merge_str_field(row, "network", blob.get("network"))
    _merge_str_field(row, "director", blob.get("director"))
    _merge_str_field(row, "certification", blob.get("certification"))
    _merge_str_field(row, "theater", blob.get("theater"))
    _merge_str_field(row, "season_name_year", blob.get("season_name_year"))
    studios = blob.get("studios")
    if isinstance(studios, list) and studios and not row.get("studios"):
        row["studios"] = studios
    _merge_str_field(row, "metadata_line", blob.get("metadata"))
    _merge_str_field(row, "anime_type", blob.get("anime_type"))
    _merge_str_field(row, "trailer", blob.get("trailer"))
    for key in ("total_episodes", "total_specials"):
        total = blob.get(key)
        if total is not None and row.get(key) is None:
            try:
                row[key] = int(total)
            except (TypeError, ValueError):
                pass
    if genres is not None:
        row["genres_json"] = json.dumps(genres, ensure_ascii=False)
    if ids:
        row["ids_json"] = json.dumps(ids, ensure_ascii=False)
    if blob.get("ratings") is not None:
        row["ratings_json"] = json.dumps(blob["ratings"], ensure_ascii=False)


def _simkl_id_from_blob(blob: dict[str, Any]) -> Any:
    ids = blob.get("ids") or {}
    simkl_id = ids.get("simkl_id")
    if simkl_id is None:
        simkl_id = ids.get("simkl")
    return simkl_id


def simkl_id_from_cdn_blob(blob: dict[str, Any]) -> Any:
    return _simkl_id_from_blob(blob)


def parse_trending_cdn_path(path: str | None) -> tuple[str, str] | None:
    """Return (catalog, window) for per-slug trending CDN paths, else None."""
    if not path:
        return None
    match = _TRENDING_CDN_PATH.match(path.strip())
    if not match:
        return None
    slug, window = match.group(1), match.group(2)
    catalog = _SLUG_TO_CATALOG.get(slug)
    if not catalog:
        return None
    return catalog, window


def refs_from_cdn_blobs(items: list[dict[str, Any]], catalog: str) -> list[dict[str, Any]]:
    """Lightweight menu refs from raw Simkl CDN JSON (preserves CDN order)."""
    refs: list[dict[str, Any]] = []
    for blob in items:
        if not isinstance(blob, dict):
            continue
        simkl_id = _simkl_id_from_blob(blob)
        if simkl_id is None:
            continue
        try:
            sid = int(simkl_id)
        except (TypeError, ValueError):
            continue
        if sid <= 0:
            continue
        refs.append({"simkl_id": sid, "catalog": catalog})
    return refs


def trending_items_for_catalog(catalog: str, window: str, size: int = _LIST_SIZE) -> list[dict[str, Any]]:
    """Raw trending rows for one catalog/window from the combined CDN file (cached)."""
    cdn = SimklCDN()
    data = cdn.trending_combined(window, size)
    if not isinstance(data, dict):
        return []
    key = _COMBINED_CATALOG_KEY.get(catalog, catalog)
    items = data.get(key)
    if isinstance(items, list):
        return items
    return []


def merge_trending_into_row(store: RowStore, catalog: str, blob: dict[str, Any]) -> None:
    simkl_id = _simkl_id_from_blob(blob)
    if simkl_id is None:
        return
    try:
        simkl_id_int = int(simkl_id)
    except (TypeError, ValueError):
        return
    if simkl_id_int <= 0:
        return
    row = _ensure_row(store, catalog, simkl_id_int)
    _merge_from_trending_blob(row, blob)
    _merge_plan_to_watch(row, blob.get("plan_to_watch"))
    _merge_watched_max(row, blob.get("watched"))


def _fetch_trending_combined(cdn: SimklCDN, window: str) -> tuple[str, dict[str, Any] | None, int]:
    started = time.time()
    data = cdn.trending_combined(window, _LIST_SIZE)
    fetch_ms = int((time.time() - started) * 1000)
    if not isinstance(data, dict):
        return window, None, fetch_ms
    return window, data, fetch_ms


def _ingest_combined(store: RowStore, cdn: SimklCDN) -> dict[str, int]:
    """Three Simkl combined CDN files (today/week/month), not nine per-category URLs."""
    from resources.lib.discover.catalog_store import save_list_order

    windows = ("today", "week", "month")
    combined_by_window: dict[str, dict[str, Any] | None] = {}
    fetch_ms: dict[str, int] = {}

    for window in windows:
        window_key, data, ms = _fetch_trending_combined(cdn, window)
        combined_by_window[window_key] = data
        fetch_ms[window_key] = ms

    merge_started = time.time()
    for window in windows:
        data = combined_by_window.get(window)
        if not isinstance(data, dict):
            continue
        for cat_key, catalog in (("movies", "movie"), ("tv", "tv"), ("anime", "anime")):
            items = data.get(cat_key)
            if not isinstance(items, list):
                continue
            refs = refs_from_cdn_blobs(items, catalog)
            if refs:
                save_list_order(catalog, f"{catalog}_{window}", refs)
            for item in items:
                if isinstance(item, dict):
                    merge_trending_into_row(store, catalog, item)

    timings = {
        "combined_http_max_ms": max(fetch_ms.values()) if fetch_ms else 0,
        "combined_http_sum_ms": sum(fetch_ms.values()),
        "combined_merge_ms": int((time.time() - merge_started) * 1000),
    }
    timings["combined_http_parallel_max_ms"] = timings["combined_http_sum_ms"]
    for window, ms in fetch_ms.items():
        timings[f"combined_http_{window}_ms"] = ms
    return timings


def _ingest_dvd(store: RowStore, cdn: SimklCDN) -> int:
    started = time.time()
    for item in cdn.trending_dvd(_LIST_SIZE):
        if isinstance(item, dict):
            merge_trending_into_row(store, "movie", item)
    return int((time.time() - started) * 1000)


def _warm_ttl_sec() -> float:
    return float(TRENDING_CACHE_HOURS * 3600)


def _cdn_warm_store_path() -> str:
    base = getattr(g, "ADDON_USERDATA_PATH", None) or ""
    if not base:
        return ""
    return os.path.join(base, _CDN_WARM_STORE_NAME)


def _warm_done_at() -> float:
    return float(g.get_float_runtime_setting(_CDN_WARM_DONE_KEY, 0) or 0)


def _shared_warm_fresh() -> bool:
    done = _warm_done_at()
    return done > 0 and (time.time() - done) < _warm_ttl_sec()


def _warm_download_in_progress() -> bool:
    started = float(g.get_float_runtime_setting(_CDN_WARM_IN_PROGRESS_KEY, 0) or 0)
    if started <= 0:
        return False
    return (time.time() - started) < _CDN_WARM_IN_PROGRESS_STALE_SEC


def _mark_warm_download_started() -> None:
    g.clear_runtime_setting("prism.cdn_trending_warm.owner")
    g.set_runtime_setting(_CDN_WARM_IN_PROGRESS_KEY, time.time())


def _clear_warm_download_started() -> None:
    g.clear_runtime_setting(_CDN_WARM_IN_PROGRESS_KEY)


def _wait_for_shared_pickle_store(max_wait_sec: float) -> RowStore | None:
    deadline = time.time() + max_wait_sec
    logged = False
    while time.time() < deadline:
        if g.abort_requested():
            break
        loaded = _load_shared_warm_store()
        if loaded:
            return loaded
        if _warm_download_in_progress() and not logged:
            g.log("CDN trending warm waiting for shared pickle store", "debug")
            logged = True
        g.wait_for_abort(0.35)
    return _load_shared_warm_store()


def _load_shared_warm_store() -> RowStore | None:
    if not _shared_warm_fresh():
        return None
    path = _cdn_warm_store_path()
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, "rb") as handle:
            store = pickle.load(handle)
    except Exception:
        return None
    if not isinstance(store, dict) or not store:
        return None
    age_ms = int((time.time() - _warm_done_at()) * 1000)
    g.log(f"CDN trending warm loaded disk rows={len(store)} age_ms={age_ms}", "debug")
    return store


def _save_shared_warm_store(store: RowStore) -> None:
    path = _cdn_warm_store_path()
    if not path:
        return
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp_path = f"{path}.tmp"
    with open(tmp_path, "wb") as handle:
        pickle.dump(store, handle, protocol=pickle.HIGHEST_PROTOCOL)
    try:
        os.replace(tmp_path, path)
    except OSError:
        if os.path.isfile(path):
            os.remove(path)
        os.replace(tmp_path, path)
    g.set_runtime_setting(_CDN_WARM_DONE_KEY, time.time())


def _seed_discover_db_list_orders(store: RowStore) -> None:
    """Precompute discover_list_order for db-source lists (off UI thread during warm)."""
    from resources.lib.discover.catalog_store import save_list_order
    from resources.lib.discover.definitions import CATALOG_LISTS
    from resources.lib.discover.query_engine import query_all_rows
    from resources.lib.discover.renderer import DiscoverRenderer, _POST_FILTER_QUERIES

    renderer = DiscoverRenderer()
    for catalog, lists in CATALOG_LISTS.items():
        rows = [row for (cat, _), row in store.items() if cat == catalog]
        if not rows:
            continue
        for dlist in lists:
            if dlist.source != "db" or not dlist.db_query:
                continue
            query_name = dlist.db_query
            filtered = query_all_rows(rows, query_name, catalog=catalog)
            if query_name in _POST_FILTER_QUERIES:
                filtered = renderer._post_filter(query_name, filtered, catalog)
            refs = refs_from_db_store_rows(filtered, catalog)
            if refs:
                save_list_order(catalog, dlist.list_id, refs)


def refs_from_db_store_rows(rows: list[dict[str, Any]], catalog: str) -> list[dict[str, Any]]:
    refs: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        simkl_id = row.get("simkl_id")
        if simkl_id is None:
            continue
        try:
            sid = int(simkl_id)
        except (TypeError, ValueError):
            continue
        if sid <= 0:
            continue
        refs.append({"simkl_id": sid, "catalog": catalog})
    return refs


def _persist_catalog_store_bg(store: RowStore) -> None:
    started = time.time()
    try:
        _persist_catalog_store(store)
        persist_ms = int((time.time() - started) * 1000)
        g.log(f"CDN trending warm persist done: rows={len(store)} persist_ms={persist_ms}", "debug")
    except Exception:
        g.log_stacktrace()


def _schedule_catalog_persist(store: RowStore) -> None:
    from resources.lib.common.thread_pool import defer_background, prism_plugin_no_threads

    if prism_plugin_no_threads():
        g.log("CDN trending warm persist skipped on plugin invoker (use service thread)", "debug")
        return
    defer_background(_persist_catalog_store_bg, store, name="prism-cdn-catalog-persist")


def _download_and_merge_cdn_trending_store() -> RowStore:
    _warm_ready_event.clear()
    g.clear_runtime_setting(_CDN_WARM_DONE_KEY)
    started = time.time()
    store: RowStore = {}
    cdn = SimklCDN()
    combined_timings = _ingest_combined(store, cdn)
    dvd_ms = _ingest_dvd(store, cdn)
    seed_started = time.time()
    _seed_discover_db_list_orders(store)
    seed_ms = int((time.time() - seed_started) * 1000)

    global _warm_row_store, _warm_row_store_at
    with _warm_lock:
        _warm_row_store = store
        _warm_row_store_at = time.time()
    _save_shared_warm_store(store)
    _warm_ready_event.set()
    ready_ms = int((time.time() - started) * 1000)
    http_max = combined_timings.get("combined_http_max_ms", 0)
    g.log(
        f"CDN trending warm ready: rows={len(store)} ready_ms={ready_ms} "
        f"http_parallel_max_ms={http_max} dvd_ms={dvd_ms} seed_ms={seed_ms} "
        f"http_sum_ms={combined_timings.get('combined_http_sum_ms', 0)} "
        f"merge_ms={combined_timings.get('combined_merge_ms', 0)}",
        "debug",
    )

    _schedule_catalog_persist(store)
    return store


def _remember_warm_store(store: RowStore) -> RowStore:
    global _warm_row_store, _warm_row_store_at
    with _warm_lock:
        _warm_row_store = store
        _warm_row_store_at = time.time()
    return dict(store)


def warm_cdn_trending_store() -> RowStore:
    """Download full Simkl CDN trending lists and keep them for 24 hours (single-flight)."""
    global _warm_row_store, _warm_row_store_at
    with _warm_lock:
        if _warm_row_store and (time.time() - _warm_row_store_at) < _warm_ttl_sec():
            g.log(
                f"CDN trending warm reused rows={len(_warm_row_store)} age_ms="
                f"{int((time.time() - _warm_row_store_at) * 1000)}",
                "debug",
            )
            return dict(_warm_row_store)

    loaded = _load_shared_warm_store()
    if loaded:
        g.log(
            f"CDN trending warm reused rows={len(loaded)} source=disk age_ms="
            f"{int((time.time() - _warm_done_at()) * 1000)}",
            "debug",
        )
        return _remember_warm_store(loaded)

    claim_download = False
    with _warm_lock:
        if _warm_row_store and (time.time() - _warm_row_store_at) < _warm_ttl_sec():
            return dict(_warm_row_store)
        loaded = _load_shared_warm_store()
        if loaded:
            _warm_row_store = loaded
            _warm_row_store_at = time.time()
            return dict(loaded)
        if not _warm_download_in_progress():
            _mark_warm_download_started()
            claim_download = True

    if not claim_download:
        loaded = _wait_for_shared_pickle_store(_CDN_WARM_WAIT_PICKLE_SEC)
        if loaded:
            g.log(
                f"CDN trending warm reused rows={len(loaded)} source=disk age_ms="
                f"{int((time.time() - _warm_done_at()) * 1000)}",
                "debug",
            )
            return _remember_warm_store(loaded)
        g.log("CDN trending warm starting after wait (no pickle yet)", "debug")
        _mark_warm_download_started()

    try:
        store = _download_and_merge_cdn_trending_store()
        return _remember_warm_store(store)
    finally:
        _clear_warm_download_started()


def _persist_catalog_store(store: RowStore) -> None:
    from resources.lib.discover.catalog_store import upsert_cdn_rows

    for catalog in ("movie", "tv", "anime"):
        rows = [row for (cat, _sid), row in store.items() if cat == catalog]
        if rows:
            upsert_cdn_rows(catalog, rows)


def rows_for_catalog(catalog: str) -> list[dict[str, Any]]:
    store = warm_cdn_trending_store()
    return [row for (cat, _), row in store.items() if cat == catalog]


def get_row(catalog: str, simkl_id: int) -> dict[str, Any] | None:
    return get_rows_by_ids(catalog, [int(simkl_id)]).get(int(simkl_id))


def get_rows_by_ids(catalog: str, simkl_ids: list[int]) -> dict[int, dict[str, Any]]:
    from resources.lib.discover.catalog_store import get_persisted_cdn_rows_by_ids

    return get_persisted_cdn_rows_by_ids(catalog, simkl_ids)
