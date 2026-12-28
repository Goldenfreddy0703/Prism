"""Paint-first list pipeline: cache → ListItem → background enrich."""
from __future__ import annotations

import threading
import time
from typing import Any

from resources.lib.simkl.menu_helpers import list_filter_kwargs

def browse_list_kwargs(**overrides) -> dict:
    """Shared list-builder kwargs for discover, search, library, genres, actor, etc."""
    # Browse lists use Seren-style simkl_sync milling (foreground provider update on cold pages).
    kwargs = {
        **list_filter_kwargs(),
        "skip_mill": True,
        "skip_update": False,
        "sync_path": True,
        "menu_cache": True,
    }
    kwargs.update(overrides)
    return kwargs


def sync_items_for_mixed_refs(refs: list[dict]) -> list[dict]:
    """Resolve ordered SyncRows for refs that may span movie, tv, and anime."""
    from resources.lib.discover.catalog_store import sync_items_for_refs

    by_catalog: dict[str, list[dict]] = {}
    for ref in refs or []:
        if not isinstance(ref, dict) or ref.get("simkl_id") is None:
            continue
        item_catalog = str(ref.get("catalog") or "movie")
        by_catalog.setdefault(item_catalog, []).append(ref)
    page_sync: list[dict] = []
    for item_catalog, catalog_refs in by_catalog.items():
        page_sync.extend(sync_items_for_refs(item_catalog, catalog_refs))
    return page_sync


def _run_title_list_builder(
    catalog: str,
    refs: list[dict],
    list_builder,
    merged: dict,
) -> None:
    if catalog == "movie":
        list_builder.movie_discover_builder(refs, **merged)
    elif catalog == "anime":
        list_builder.anime_discover_builder(refs, **merged)
    else:
        list_builder.show_discover_builder(refs, **merged)


def render_catalog_discover_refs(
    catalog: str,
    refs: list[dict],
    list_builder,
    *,
    list_kwargs: dict | None = None,
    library_paint: bool = False,
    simkl_detail_paint: bool = False,
    prefer_catalog_payload: bool = False,
    payload_rows: list[dict] | None = None,
    **kwargs,
) -> None:
    """Paint refs from catalog_items / display_meta, then render (Simkl-owned metadata)."""
    render_fast_title_list(
        catalog,
        refs,
        list_builder,
        list_kwargs=list_kwargs,
        library_paint=library_paint,
        simkl_detail_paint=simkl_detail_paint,
        prefer_catalog_payload=prefer_catalog_payload,
        payload_rows=payload_rows,
        **kwargs,
    )


def _paint_media_type(catalog: str) -> str:
    return "movie" if catalog == "movie" else "tvshow"


def _merge_enriched_into_page(rows: list[dict], enriched: list[dict]) -> list[dict]:
    by_id = {
        int(row["simkl_id"]): row
        for row in enriched
        if isinstance(row, dict) and row.get("simkl_id") is not None
    }
    if not by_id:
        return rows
    merged: list[dict] = []
    for row in rows:
        if isinstance(row, dict) and row.get("simkl_id") is not None:
            sid = int(row["simkl_id"])
            merged.append(by_id.get(sid, row))
        else:
            merged.append(row)
    return merged


def _seren_sync_simkl_detail_fill(catalog: str, refs: list[dict], rows: list[dict]) -> list[dict]:
    """Blocking GET /movies|tv|anime/{id} for thin genre/library rows (plot, runtime, genres)."""
    from resources.lib.simkl.enrich import enrich_sync_items_persisted, simkl_detail_needed

    thin: list[dict] = []
    for row in rows or []:
        if not isinstance(row, dict) or not simkl_detail_needed(row):
            continue
        item = dict(row)
        if not item.get("catalog"):
            item["catalog"] = catalog
        thin.append(item)
    if not thin:
        return rows
    parallel = len(thin) > 1
    enriched = enrich_sync_items_persisted(catalog, thin, force_detail=True, parallel=parallel)
    rows = _merge_enriched_into_page(rows, enriched)
    # Retry only rows the first wave did not settle (failed fetch); detail-checked rows are final.
    still_thin = [row for row in rows if isinstance(row, dict) and simkl_detail_needed(row)]
    if still_thin:
        retry = []
        for row in still_thin:
            item = dict(row)
            item.setdefault("catalog", catalog)
            retry.append(item)
        enriched_retry = enrich_sync_items_persisted(
            catalog, retry, force_detail=True, parallel=len(retry) > 1
        )
        rows = _merge_enriched_into_page(rows, enriched_retry)
    return rows


def _seren_sync_finalize_page(catalog: str, refs: list[dict], rows: list[dict], profile: str) -> list[dict]:
    """Simkl detail for thin rows, then provider cast/art gap-fill for the visible page."""
    rows = _seren_sync_simkl_detail_fill(catalog, refs, rows)
    from resources.lib.meta.paint_cache import coalesce_page_rows_paint_info

    rows = coalesce_page_rows_paint_info(catalog, rows)
    rows = _seren_sync_provider_prepare(catalog, rows, profile)
    return coalesce_page_rows_paint_info(catalog, rows)


def _catalog_fast_open_profile(paint_overrides: dict) -> tuple[bool, str]:
    """Return (enabled, resolve profile) for fast catalog menu opens."""
    reason = str(paint_overrides.get("enrichment_reason") or "").lower()
    if paint_overrides.get("genre_fast_open") or reason == "genre":
        return True, "genre"
    if paint_overrides.get("search_fast_open") or reason == "search":
        return True, "search"
    if paint_overrides.get("discover_fast_open") or reason == "discover":
        return True, "browse"
    if paint_overrides.get("actor_fast_open") or reason == "actor":
        return True, "actor"
    if paint_overrides.get("library_fast_open") or (
        paint_overrides.get("library_paint") and paint_overrides.get("catalog_pipeline")
    ):
        return True, "library"
    if paint_overrides.get("related_fast_open") or reason == "related":
        return True, "related"
    return False, ""


def _seren_sync_provider_prepare(catalog: str, rows: list[dict], profile: str) -> list[dict]:
    """Blocking IMDb/AniList/TMDB cast+art gap-fill for the visible page (info panel)."""
    from resources.lib.database.session import get_sync_database
    from resources.lib.meta.paint_complete import partition_paint_rows

    if not rows:
        return rows
    paint_media = _paint_media_type(catalog)
    _complete, incomplete = partition_paint_rows(rows, paint_media, profile=profile)
    if not incomplete:
        return rows
    db = get_sync_database()
    prepared, _enrich_refs, _stats = db.metadataHandler.prepare_list_rows_for_paint(
        incomplete,
        paint_media,
        db=db,
        profile=profile,
        overlay_sync=True,
    )
    by_id = {
        int(row["simkl_id"]): row
        for row in (prepared or [])
        if isinstance(row, dict) and row.get("simkl_id") is not None
    }
    merged_rows: list[dict] = []
    for row in rows:
        if isinstance(row, dict) and row.get("simkl_id") is not None:
            sid = int(row["simkl_id"])
            merged_rows.append(by_id.get(sid, row))
        else:
            merged_rows.append(row)
    return merged_rows


def _merged_seren_direct_menu_kwargs(paint_overrides: dict) -> dict:
    """ListBuilder kwargs for Seren-style menu open: one simkl_sync SQL read, no pre-resolve."""
    merged = browse_list_kwargs(**paint_overrides)
    merged.pop("preloaded_paint_rows", None)
    merged.pop("preloaded_paint_complete", None)
    merged.pop("paint_only", None)
    merged.pop("catalog_pipeline", None)
    merged.setdefault("skip_mill", True)
    merged.setdefault("sync_path", True)
    merged.setdefault("skip_update", False)
    merged.setdefault("paint_only", False)
    merged.setdefault("seren_direct_db", True)
    merged.setdefault("seren_menu_sql", True)
    return merged


def prepare_seren_menu_refs(catalog: str, items: list[dict]) -> list[dict]:
    """Otaku/Seren-style: write browse rows into simkl_sync, then list via get_*_list only."""
    from resources.lib.discover.sync_bridge import simkl_refs
    from resources.lib.meta.list_pipeline import seed_browse_page

    if not items:
        return []
    seed_browse_page(catalog, items)
    return simkl_refs(items)


def render_seren_menu_page(
    catalog: str,
    items: list[dict],
    list_builder,
    *,
    list_kwargs: dict | None = None,
    **kwargs,
) -> None:
    """Seed simkl_sync from page payload and paint with seren_direct_db (no catalog pipeline)."""
    refs = prepare_seren_menu_refs(catalog, items)
    if not refs:
        from resources.lib.modules.globals import g

        g.cancel_directory()
        return
    paint_kwargs = dict(list_kwargs or {})
    paint_kwargs.setdefault("seeded", True)
    paint_kwargs["seren_direct_db"] = True
    paint_kwargs["seren_menu_sql"] = True
    merged = browse_list_kwargs(**paint_kwargs)
    merged.pop("catalog_pipeline", None)
    merged.pop("prefer_catalog_payload", None)
    render_fast_title_list(
        catalog,
        refs,
        list_builder,
        list_kwargs=merged,
        seeded=True,
        **kwargs,
    )


def render_fast_title_list(
    catalog: str,
    refs: list[dict],
    list_builder,
    *,
    list_kwargs: dict | None = None,
    library_paint: bool = False,
    simkl_detail_paint: bool = False,
    prefer_catalog_payload: bool = False,
    payload_rows: list[dict] | None = None,
    menu_action: str = "",
    **kwargs,
) -> None:
    """Seren-speed title list: refs → one simkl_sync get_*_list read → ListItems."""
    from resources.lib.meta.menu_paint_profile import MenuPaintProfile
    from resources.lib.meta.menu_perf import note_paint_rows, note_phase_ms, trace_menu_open
    from resources.lib.modules.globals import g

    if not refs:
        g.cancel_directory()
        return

    from resources.lib.meta.browse_settings_snapshot import begin_browse_menu_snapshot

    begin_browse_menu_snapshot()

    paint_overrides = dict(list_kwargs or {})
    paint_overrides.update(kwargs)
    library_paint = library_paint or bool(paint_overrides.get("library_paint"))
    profile = str(
        paint_overrides.get("paint_profile")
        or (MenuPaintProfile.LIBRARY.value if library_paint else MenuPaintProfile.BROWSE.value)
    )
    action = menu_action or str(paint_overrides.get("menu_action") or g.REQUEST_PARAMS.get("action") or "title_list")

    catalog_fast_open, fast_profile = _catalog_fast_open_profile(paint_overrides)
    resolve_profile = fast_profile if catalog_fast_open else profile
    mixed_list = bool(paint_overrides.get("mixed_list"))

    trace_catalog = "mixed" if mixed_list else catalog
    with trace_menu_open(action, catalog=trace_catalog) as perf:
        merged = _merged_seren_direct_menu_kwargs(paint_overrides)
        perf["path"] = "seren_direct_db"
        builder_started = time.time()
        if mixed_list:
            catalog_hint = paint_overrides.get("catalog_hint")
            label2_for_item = paint_overrides.get("label2_for_item")
            merged.pop("catalog_hint", None)
            merged.pop("label2_for_item", None)
            list_builder._mixed_media_from_sync_dicts(
                refs,
                catalog_hint=catalog_hint,
                label2_for_item=label2_for_item,
                **merged,
            )
        else:
            _run_title_list_builder(catalog, refs, list_builder, merged)
        note_phase_ms(perf, "builder_ms", builder_started)
        note_paint_rows(
            perf,
            getattr(list_builder, "last_paint_rows", None),
            profile=resolve_profile,
            default_catalog="" if mixed_list else catalog,
        )


def rows_to_sync_items(rows: list[dict], catalog: str) -> list[dict]:
    """Normalize SQL/API rows into SyncRows for catalog_items upsert."""
    from resources.lib.simkl.media_ref import normalize_simkl_item

    items: list[dict] = []
    seen: set[int] = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        if row.get("simkl_id") and isinstance(row.get("simkl_object"), dict) and row.get("catalog"):
            sid = int(row["simkl_id"])
            if sid not in seen:
                items.append(row)
                seen.add(sid)
            continue
        obj = row.get("simkl_object")
        if isinstance(obj, dict) and row.get("simkl_id") is not None and isinstance(obj.get("info"), dict):
            info = dict(obj["info"])
            art = dict(obj.get("art") or {}) if isinstance(obj.get("art"), dict) else {}
            item_catalog = row.get("catalog") or info.get("catalog") or catalog
            sync_item = {
                "simkl_id": int(row["simkl_id"]),
                "catalog": item_catalog,
                "simkl_object": {"info": info, "art": art},
            }
            for ext in ("tmdb_id", "tvdb_id", "imdb_id"):
                if row.get(ext) is not None:
                    sync_item[ext] = row[ext]
                elif info.get(ext) is not None:
                    sync_item[ext] = info[ext]
            sid = int(sync_item["simkl_id"])
            if sid not in seen:
                items.append(sync_item)
                seen.add(sid)
            continue
        if row.get("simkl_id") is not None and isinstance(row.get("info"), dict) and row["info"]:
            info = dict(row["info"])
            art = dict(row.get("art") or {}) if isinstance(row.get("art"), dict) else {}
            item_catalog = row.get("catalog") or info.get("catalog") or catalog
            sync_item = {
                "simkl_id": int(row["simkl_id"]),
                "catalog": item_catalog,
                "simkl_object": {"info": info, "art": art},
            }
            for ext in ("tmdb_id", "tvdb_id", "imdb_id"):
                if row.get(ext) is not None:
                    sync_item[ext] = row[ext]
                elif info.get(ext) is not None:
                    sync_item[ext] = info[ext]
            sid = int(sync_item["simkl_id"])
            if sid not in seen:
                items.append(sync_item)
                seen.add(sid)
            continue
        if isinstance(obj, dict):
            normalized = normalize_simkl_item(obj, row.get("catalog") or catalog)
            if normalized:
                sid = int(normalized["simkl_id"])
                if sid not in seen:
                    items.append(normalized)
                    seen.add(sid)
            continue
        show = row.get("show")
        if isinstance(show, dict):
            normalized = normalize_simkl_item(show, catalog)
            if normalized:
                sid = int(normalized["simkl_id"])
                if sid not in seen:
                    items.append(normalized)
                    seen.add(sid)
            continue
        if row.get("simkl_id") is not None and (row.get("title") or row.get("ids")):
            normalized = normalize_simkl_item(row, catalog)
            if normalized:
                sid = int(normalized["simkl_id"])
                if sid not in seen:
                    items.append(normalized)
                    seen.add(sid)
    return items


def prepare_catalog_refs(
    catalog: str,
    rows: list[dict],
    *,
    sync_items: list[dict] | None = None,
) -> list[dict]:
    """Upsert rows into catalog_items and return ordered list-builder refs."""
    from resources.lib.discover.sync_bridge import insert_discover_page, simkl_refs

    items = sync_items or rows_to_sync_items(rows, catalog)
    if items:
        insert_discover_page(catalog, items)

    refs: list[dict] = []
    seen: set[int] = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        sid = row.get("simkl_id") or row.get("simkl_show_id")
        if sid is None:
            continue
        sid = int(sid)
        if sid in seen:
            continue
        seen.add(sid)
        refs.append({"simkl_id": sid, "catalog": row.get("catalog") or catalog})
    if refs:
        return refs
    return simkl_refs(items)


def episode_row_simkl_ids(episode_rows: list[dict]) -> list[int]:
    """Resolve episode Simkl IDs from mixed episode menu seed rows."""
    ids: list[int] = []
    seen: set[int] = set()
    for row in episode_rows or []:
        if not isinstance(row, dict):
            continue
        simkl_id = row.get("simkl_id")
        if simkl_id is None:
            episode = row.get("episode")
            if isinstance(episode, dict):
                simkl_id = episode.get("simkl_id")
        if simkl_id is None:
            continue
        sid = int(simkl_id)
        if sid not in seen:
            seen.add(sid)
            ids.append(sid)
    return ids


def peek_episode_page_cache(
    catalog: str,
    episode_rows: list[dict],
    *,
    paint_profile: str,
) -> list[dict] | None:
    """Return session-cached painted episode rows when the page key matches."""
    from resources.lib.meta.paint_cache import episode_page_paint_cache_key, get_session_page_paint

    episode_ids = episode_row_simkl_ids(episode_rows)
    if not episode_ids:
        return None
    cache_key = episode_page_paint_cache_key(catalog, episode_ids, paint_profile=paint_profile)
    return get_session_page_paint(cache_key)


def attach_preloaded_episode_paint(
    catalog: str,
    episode_rows: list[dict],
    list_kwargs: dict,
    db,
    *,
    filter_params: dict | None = None,
) -> dict:
    """Paint or load a library episode page from session cache (Next Up, Watched Episodes, etc.)."""
    from resources.lib.meta.menu_paint_profile import MenuPaintProfile
    from resources.lib.meta.paint_cache import (
        episode_page_paint_cache_key,
        get_session_page_paint,
        set_session_page_paint,
    )

    merged = dict(list_kwargs or {})
    paint_profile = str(merged.get("paint_profile") or MenuPaintProfile.LIBRARY_EPISODES.value)
    overlay_parents = bool(merged.get("overlay_parent_shows", False))
    episode_ids = episode_row_simkl_ids(episode_rows)
    if not episode_ids:
        return merged

    cache_key = episode_page_paint_cache_key(catalog, episode_ids, paint_profile=paint_profile)
    cached = get_session_page_paint(cache_key)
    if cached is not None and not _episode_page_has_title_and_still(cached):
        cached = None
    if cached is not None:
        merged["preloaded_episode_rows"] = cached
        return merged

    load_params = dict(filter_params or {})
    load_params.setdefault("catalog", catalog)
    load_params.setdefault("catalog_hint", catalog)
    paint_skip_update = bool(merged.get("skip_update", True))
    load_params["skip_update"] = paint_skip_update
    load_params["skip_mill"] = bool(merged.get("skip_mill", True))
    load_params["defer_child_enrich"] = paint_skip_update
    missing_rows = db._mixed_episodes_missing_rows(episode_rows)
    need_rich_meta = db._mixed_episodes_need_sync(episode_rows)
    if (missing_rows or need_rich_meta) and paint_skip_update:
        from resources.lib.common.thread_pool import defer_background
        from resources.lib.simkl.episode_catalog_sync import schedule_lazy_episode_warm

        show_ids = {
            int(item["simkl_show_id"])
            for item in episode_rows
            if item.get("simkl_show_id") is not None
        }
        if show_ids:
            schedule_lazy_episode_warm(db, show_ids)

        rows_snapshot = list(episode_rows)

        def _background_listed_episode_refresh() -> None:
            try:
                from resources.lib.database.simkl_sync.milling import refresh_listed_episodes_from_simkl

                refresh_listed_episodes_from_simkl(db, rows_snapshot)
            except Exception:
                from resources.lib.modules.globals import g

                g.log_stacktrace()

        defer_background(_background_listed_episode_refresh)
    rows = db.get_mixed_episode_list(episode_rows, **load_params)
    enrichment_refs = None
    enrichment_media_type = None
    if overlay_parents:
        rows, enrichment_refs, enrichment_media_type = finish_episode_parent_paint(
            rows,
            catalog,
            paint_profile=paint_profile,
        )
    if rows:
        from resources.lib.database.sync_meta_cache import row_has_plot_meta

        plot_ready = all(
            not isinstance(row, dict)
            or (row.get("info") or {}).get("episode_list_fetched")
            or row_has_plot_meta(row)
            for row in rows
        )
        keep_session = _episode_page_has_title_and_still(rows) and plot_ready
        if keep_session:
            set_session_page_paint(cache_key, rows)
        merged["preloaded_episode_rows"] = rows
    if enrichment_refs:
        merged["enrichment_refs"] = enrichment_refs
        merged["enrichment_media_type"] = enrichment_media_type
    return merged


def upsert_episode_parent_shows(episode_rows: list[dict], catalog: str) -> None:
    """Ensure parent shows for episode menus exist in catalog_items."""
    from resources.lib.database.session import get_sync_database
    from resources.lib.database.simkl_sync.serial_access import fetch_show_rows_by_ids
    from resources.lib.discover.sync_bridge import insert_discover_page

    sync_items = rows_to_sync_items(episode_rows, catalog)
    if not sync_items:
        return
    refs = _parent_show_refs_from_episode_rows(episode_rows, catalog)
    catalog_only = False
    if refs:
        db = get_sync_database()
        show_ids = [int(ref["simkl_id"]) for ref in refs]
        existing = fetch_show_rows_by_ids(db, catalog, show_ids, columns="simkl_id")
        catalog_only = len(existing) >= len(show_ids)
    insert_discover_page(catalog, sync_items, catalog_only=catalog_only)


def _parent_show_refs_from_episode_rows(episode_rows: list[dict], catalog: str) -> list[dict]:
    from resources.lib.simkl.ids import show_id_from_item

    seen: set[int] = set()
    refs: list[dict] = []
    for row in episode_rows:
        show_id = show_id_from_item(row)
        if show_id is None:
            continue
        sid = int(show_id)
        if sid in seen:
            continue
        seen.add(sid)
        refs.append({"simkl_id": sid, "catalog": catalog})
    return refs


def parent_show_refs_from_episode_rows(episode_rows: list[dict], catalog: str) -> list[dict]:
    """Public wrapper for parent show refs on episode library menus."""
    return _parent_show_refs_from_episode_rows(episode_rows, catalog)


def _page_sync_for_parent_show_refs(
    db,
    catalog: str,
    refs: list[dict],
) -> list[dict]:
    """Resolve parent SyncRows from catalog_items, upgrading thin rows from scoped show DB."""
    from resources.lib.discover.catalog_store import sync_items_for_refs
    from resources.lib.database.simkl_sync.serial_access import fetch_show_rows_by_ids
    from resources.lib.simkl.detail_gates import simkl_detail_needed_for_episode_parent_meta

    if not refs:
        return []

    parent_gate = simkl_detail_needed_for_episode_parent_meta
    page_sync = sync_items_for_refs(catalog, refs)
    by_id: dict[int, dict] = {}
    for item in page_sync:
        if isinstance(item, dict) and item.get("simkl_id") is not None:
            by_id[int(item["simkl_id"])] = item

    need_db: list[int] = []
    for ref in refs:
        sid = int(ref["simkl_id"])
        item = by_id.get(sid)
        if item is None or parent_gate(item):
            need_db.append(sid)

    if need_db:
        seen_db: set[int] = set()
        for row in fetch_show_rows_by_ids(db, catalog, list(dict.fromkeys(need_db))):
            if not isinstance(row, dict) or row.get("simkl_id") is None:
                continue
            sync_items = rows_to_sync_items([row], catalog)
            if not sync_items:
                continue
            item = sync_items[0]
            sid = int(item["simkl_id"])
            if sid in seen_db:
                continue
            seen_db.add(sid)
            existing = by_id.get(sid)
            # rows_to_sync_items drops shows.cast; the gate needs it to see stored cast.
            cast = row.get("cast")
            if isinstance(cast, list) and cast:
                item = dict(item, cast=cast)
                if existing is not None and not existing.get("cast"):
                    existing = by_id[sid] = dict(existing, cast=cast)
            if existing is None or parent_gate(existing):
                if not parent_gate(item) or existing is None:
                    by_id[sid] = item

    ordered: list[dict] = []
    for ref in refs:
        sid = int(ref["simkl_id"])
        if sid in by_id:
            ordered.append(by_id[sid])
    return ordered


def prepare_episode_parent_shows_for_paint(
    db,
    catalog: str,
    refs: list[dict],
    *,
    episode_rows: list[dict] | None = None,
) -> dict[str, int]:
    """
    Upsert parent shows, hydrate from catalog_items + show DB, blocking Simkl detail for thin rows.
    Used by library Next Up menus and post-sync parent warm (tv + anime).
    """
    from resources.lib.simkl.detail_gates import (
        simkl_detail_needed,
        simkl_detail_needed_for_episode_parent_meta,
        simkl_detail_needed_reasons,
        simkl_detail_needed_reasons_for_episode_parent,
        sync_row_list_paint_ready,
    )
    from resources.lib.simkl.enrich import enrich_sync_items_persisted, prepare_page_sync_for_paint

    if not refs:
        return {"refs": 0, "detail_before": 0, "detail_after": 0}

    if episode_rows:
        upsert_episode_parent_shows(episode_rows, catalog)

    page_sync = _page_sync_for_parent_show_refs(db, catalog, refs)
    if not page_sync:
        return {"refs": len(refs), "detail_before": len(refs), "detail_after": len(refs)}

    parent_gate = simkl_detail_needed_for_episode_parent_meta
    detail_before = sum(1 for item in page_sync if parent_gate(item))
    page_sync = prepare_page_sync_for_paint(
        catalog,
        page_sync,
        refs=refs,
        detail_needed_fn=parent_gate,
        paint_log_label="Library parent warm",
    )
    detail_after = sum(1 for item in page_sync if parent_gate(item))

    if detail_after > 0:
        # A poster and title means warmup already stored this show. Forcing
        # detail again refetches the whole watching list on every menu open.
        needing = [
            item
            for item in page_sync
            if isinstance(item, dict) and parent_gate(item) and not sync_row_list_paint_ready(item)
        ]
        enriched = enrich_sync_items_persisted(catalog, needing, force_detail=True) if needing else []
        by_id = {
            int(row["simkl_id"]): row
            for row in enriched
            if isinstance(row, dict) and row.get("simkl_id") is not None
        }
        page_sync = [
            by_id.get(int(item["simkl_id"]), item)
            if isinstance(item, dict) and item.get("simkl_id") is not None
            else item
            for item in page_sync
        ]
        detail_after = sum(1 for item in page_sync if parent_gate(item))

    thin_browse_only: list[dict] = []
    for item in page_sync:
        if not isinstance(item, dict) or item.get("simkl_id") is None:
            continue
        if parent_gate(item):
            continue
        if simkl_detail_needed(item):
            thin_browse_only.append(item)

    if detail_after > 0 or thin_browse_only:
        from resources.lib.modules.globals import g

        for item in page_sync:
            if not parent_gate(item):
                continue
            sid = item.get("simkl_id")
            g.log(
                f"Library parent thin show={sid} reasons={simkl_detail_needed_reasons_for_episode_parent(item)}",
                "debug",
            )
        for item in thin_browse_only:
            g.log(
                f"Library parent browse-only gap show={item.get('simkl_id')} "
                f"reasons={simkl_detail_needed_reasons(item)}",
                "debug",
            )

    return {
        "refs": len(refs),
        "detail_before": detail_before,
        "detail_after": detail_after,
    }


def prefetch_episode_parent_simkl_detail(episode_rows: list[dict], catalog: str) -> None:
    """Blocking Simkl GET /tv|anime/{id} for parent shows before episode rows load from DB."""
    from resources.lib.database.session import get_sync_database

    refs = _parent_show_refs_from_episode_rows(episode_rows, catalog)
    if not refs:
        return
    db = get_sync_database()
    prepare_episode_parent_shows_for_paint(db, catalog, refs, episode_rows=episode_rows)


def _warm_parent_show_cast(show_ids: list[int], catalog: str) -> None:
    """Synchronous cast/art prepare for parent shows on episode library menus."""
    if not show_ids:
        return
    from resources.lib.database.session import get_sync_database
    from resources.lib.database.simkl_sync.serial_access import fetch_show_rows_by_ids
    from resources.lib.meta.menu_paint_profile import MenuPaintProfile

    db = get_sync_database()
    rows = fetch_show_rows_by_ids(db, catalog, show_ids)
    if not rows:
        return
    paint_media = "anime" if catalog == "anime" else "tvshow"
    db.metadataHandler.prepare_list_rows_for_paint(
        rows,
        paint_media,
        db=db,
        profile=MenuPaintProfile.LIBRARY.value,
        overlay_sync=True,
    )


def _episode_has_duration(info: dict) -> bool:
    if not isinstance(info, dict):
        return False
    if info.get("duration"):
        return True
    from resources.lib.discover.normalize import duration_from_runtime

    if duration_from_runtime(info.get("runtime")):
        return True
    if duration_from_runtime(info.get("tvshow.runtime")):
        return True
    tvshow = info.get("tvshow")
    return isinstance(tvshow, dict) and bool(duration_from_runtime(tvshow.get("runtime")))


def _show_sync_row_has_runtime(row: dict) -> bool:
    if not isinstance(row, dict):
        return False
    blob = row.get("simkl_object") or {}
    info = blob.get("info") if isinstance(blob.get("info"), dict) else row.get("info")
    if not isinstance(info, dict):
        return False
    from resources.lib.discover.normalize import duration_from_runtime

    return bool(duration_from_runtime(info.get("runtime")))


def _finalize_episode_paint_rows(episode_rows: list[dict], catalog: str) -> list[dict]:
    """Convert Simkl runtime → Kodi duration and backfill from parent show detail when thin."""
    from collections import defaultdict

    from resources.lib.discover.catalog_store import sync_items_for_refs
    from resources.lib.simkl.field_map import finalize_playback_info, inherit_show_fields
    from resources.lib.simkl.ids import show_id_from_item
    from resources.lib.simkl.enrich import enrich_page_for_paint

    finalized: list[dict] = []
    for row in episode_rows:
        if not isinstance(row, dict):
            finalized.append(row)
            continue
        item = dict(row)
        info = dict(item.get("info") or {})
        finalize_playback_info(info)
        item["info"] = info
        finalized.append(item)

    missing_by_show: dict[int, list[int]] = defaultdict(list)
    for idx, row in enumerate(finalized):
        if not isinstance(row, dict):
            continue
        info = row.get("info") or {}
        if not _episode_has_duration(info):
            show_id = show_id_from_item(row)
            if show_id is not None:
                missing_by_show[int(show_id)].append(idx)

    if missing_by_show:
        from resources.lib.discover.normalize import duration_from_runtime

        refs = [{"simkl_id": sid, "catalog": catalog} for sid in missing_by_show]
        page_sync = sync_items_for_refs(catalog, refs)
        thin = [row for row in (page_sync or []) if not _show_sync_row_has_runtime(row)]
        if thin:
            enrich_page_for_paint(catalog, thin, force_detail=False)

        for show_id, indices in missing_by_show.items():
            ctx = load_show_menu_context(show_id)
            show_info = (ctx or {}).get("show_info") or {}
            if not show_info or not duration_from_runtime(show_info.get("runtime")):
                from resources.lib.simkl.enrich import enrich_page_for_paint

                enrich_page_for_paint(
                    catalog,
                    [{"simkl_id": show_id, "catalog": catalog}],
                    force_detail=True,
                )
                ctx = load_show_menu_context(show_id)
                show_info = (ctx or {}).get("show_info") or {}
            if not show_info:
                continue
            for idx in indices:
                row = dict(finalized[idx])
                info = dict(row.get("info") or {})
                inherit_show_fields(info, show_info)
                finalize_playback_info(info)
                row["info"] = info
                finalized[idx] = row

    return finalized


def finish_episode_parent_paint(
    episode_rows: list[dict],
    catalog: str,
    *,
    paint_profile: str | None = None,
) -> tuple[list[dict], list[dict], str]:
    """After DB episode load: warm parent cast, overlay Simkl show metadata, queue background enrich."""
    from resources.lib.database.session import get_sync_database
    from resources.lib.meta.menu_paint_profile import MenuPaintProfile
    from resources.lib.meta.paint_cache import _prepare_paint_rows
    from resources.lib.simkl.ids import show_id_from_item

    show_ids = sorted(
        {
            int(show_id_from_item(row))
            for row in episode_rows
            if show_id_from_item(row) is not None
        }
    )
    _warm_parent_show_cast(show_ids, catalog)
    painted = overlay_mixed_episode_parent_context(episode_rows)
    painted = _finalize_episode_paint_rows(painted, catalog)

    profile = paint_profile or MenuPaintProfile.LIBRARY_EPISODES.value
    db = get_sync_database()
    painted, _episode_refs = _prepare_paint_rows(painted, "episode", db, profile=profile)

    refs = [{"simkl_id": sid, "catalog": catalog} for sid in show_ids]
    parent_media = "anime" if catalog == "anime" else "tvshow"
    return painted, refs, parent_media


def merge_episode_playback_overlay(rows: list[dict], seed_rows: list[dict]) -> list[dict]:
    """Apply fresh bookmark fields from menu seeds onto painted episode rows (Continue Watching)."""
    if not rows or not seed_rows:
        return rows
    by_id: dict[int, dict] = {}
    for seed in seed_rows:
        if not isinstance(seed, dict):
            continue
        simkl_id = seed.get("simkl_id")
        if simkl_id is None:
            continue
        by_id[int(simkl_id)] = seed
    if not by_id:
        return rows

    merged: list[dict] = []
    for row in rows:
        if not isinstance(row, dict):
            merged.append(row)
            continue
        simkl_id = row.get("simkl_id")
        if simkl_id is None:
            merged.append(row)
            continue
        seed = by_id.get(int(simkl_id))
        if not seed:
            merged.append(row)
            continue
        painted = dict(row)
        if seed.get("percent_played") is not None:
            painted["percent_played"] = seed["percent_played"]
        progress = seed.get("resume_time")
        if progress is None:
            progress = seed.get("progress")
        if progress is not None:
            painted["resume_time"] = progress
        if seed.get("force_resume_indicator"):
            painted["force_resume_indicator"] = True
        merged.append(painted)
    return merged


def prepare_episode_menu_rows(catalog: str, rows: list[dict], db) -> list[dict]:
    """Merge episode_meta plot into list rows; avoid display-ready fast path without plot."""
    if not rows:
        return rows
    from resources.lib.database.sync_meta_cache import row_has_plot_meta
    from resources.lib.meta.paint_cache import coalesce_page_rows_paint_info

    rows = coalesce_page_rows_paint_info(catalog, rows)
    rows = db.hydrate_mixed_episode_rows_for_paint(rows)
    prepared: list[dict] = []
    for row in rows:
        if not isinstance(row, dict):
            prepared.append(row)
            continue
        item = dict(row)
        info = item.get("info")
        if isinstance(info, dict):
            from resources.lib.simkl.field_map import ensure_kodi_list_plot

            ensure_kodi_list_plot(info)
            item["info"] = info
        if row_has_plot_meta(item):
            item["_menu_display_ready"] = True
        else:
            item.pop("_menu_display_ready", None)
        prepared.append(item)
    return prepared


_EPISODE_PLOT_REFRESH_TRIED: set[tuple[int, ...]] = set()


def _episode_row_has_title_and_still(row: dict) -> bool:
    """True when a listed episode already has the title and still the menu shows."""
    if not isinstance(row, dict):
        return False
    info = row.get("info") if isinstance(row.get("info"), dict) else {}
    title = info.get("title") or row.get("title") or ""
    if not str(title).strip():
        return False
    art = row.get("art") if isinstance(row.get("art"), dict) else {}
    still = art.get("thumb") or info.get("thumb") or info.get("simkl_img")
    return bool(still)


def _episode_page_has_title_and_still(rows: list[dict]) -> bool:
    """False when any episode on the page is still a title-less or still-less stub."""
    saw = False
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        saw = True
        if not _episode_row_has_title_and_still(row):
            return False
    return saw


def _episode_page_has_parent_art(rows: list[dict]) -> bool:
    """True when episode rows already carry a show poster (not the Prism placeholder)."""
    checked = 0
    with_art = 0
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        art = row.get("art") if isinstance(row.get("art"), dict) else {}
        poster = art.get("poster") or art.get("tvshow.poster") or art.get("thumb")
        if not poster:
            continue
        checked += 1
        if "poster-prism" not in str(poster):
            with_art += 1
        if checked >= 5:
            break
    return with_art > 0


def render_catalog_episodes(
    catalog: str,
    episode_rows: list[dict],
    list_builder,
    **kwargs,
) -> None:
    """Episode menus: warm parent shows in catalog_items, then paint-first episode list."""
    from resources.lib.meta.menu_perf import trace_menu_open
    from resources.lib.modules.globals import g

    if not episode_rows:
        g.cancel_directory()
        return

    action = str(kwargs.get("menu_action") or g.REQUEST_PARAMS.get("action") or "episodes")
    with trace_menu_open(action, catalog=catalog, path="episodes") as perf:
        _render_catalog_episodes_traced(catalog, episode_rows, list_builder, perf, **kwargs)


def _render_catalog_episodes_traced(
    catalog: str,
    episode_rows: list[dict],
    list_builder,
    perf: dict,
    **kwargs,
) -> None:
    from resources.lib.database.session import get_sync_database
    from resources.lib.discover.renderer import discover_list_kwargs
    from resources.lib.meta.menu_perf import note_phase_ms
    from resources.lib.modules.globals import g

    list_kwargs = discover_list_kwargs(**kwargs)
    library_paint = bool(list_kwargs.pop("library_paint", False))
    list_kwargs["catalog"] = catalog
    list_kwargs["catalog_hint"] = catalog

    from resources.lib.meta.menu_paint_profile import MenuPaintProfile

    paint_profile = str(
        list_kwargs.get("paint_profile") or MenuPaintProfile.LIBRARY_EPISODES.value
    )
    visible_rows = list(episode_rows or [])
    if not list_kwargs.get("no_paging"):
        from resources.lib.simkl.menu_helpers import paginate_refs_for_page

        visible_rows = list(paginate_refs_for_page(episode_rows, g.PAGE) or [])

    menu_action = str(
        list_kwargs.get("menu_action") or g.REQUEST_PARAMS.get("action") or "episodes"
    )
    page_num = 1 if list_kwargs.get("no_paging") else max(1, int(g.PAGE or 1))
    from resources.lib.meta.list_window_cache import (
        episode_page_window_disk_key,
        get_episode_page_window_items,
        set_episode_page_window_items,
    )

    episode_window_key = episode_page_window_disk_key(
        catalog,
        visible_rows,
        paint_profile=paint_profile,
        menu_action=menu_action,
        page=page_num,
    )

    db = get_sync_database()
    filter_params = list_builder._apply_list_filters(dict(list_kwargs))
    episode_cache_source = ""
    window_rows = get_episode_page_window_items(episode_window_key)
    if window_rows is not None and (
        not _episode_page_has_parent_art(window_rows) or not _episode_page_has_title_and_still(window_rows)
    ):
        window_rows = None
    if window_rows is not None:
        episode_cache_source = "window"
        list_kwargs["preloaded_episode_rows"] = window_rows
    else:
        cached_rows = peek_episode_page_cache(
            catalog,
            visible_rows,
            paint_profile=paint_profile,
        )
        if cached_rows is not None and (
            not _episode_page_has_parent_art(cached_rows) or not _episode_page_has_title_and_still(cached_rows)
        ):
            cached_rows = None
        if cached_rows is not None:
            episode_cache_source = "session"
            list_kwargs["preloaded_episode_rows"] = cached_rows
        else:
            upsert_episode_parent_shows(visible_rows, catalog)
            if library_paint:
                warm_started = time.time()
                prefetch_episode_parent_simkl_detail(visible_rows, catalog)
                note_phase_ms(perf, "parent_warm_ms", warm_started)
            resolve_started = time.time()
            list_kwargs = attach_preloaded_episode_paint(
                catalog,
                visible_rows,
                list_kwargs,
                db,
                filter_params=filter_params,
            )
            note_phase_ms(perf, "resolve_ms", resolve_started)
            if list_kwargs.get("preloaded_episode_rows") is not None:
                episode_cache_source = "resolve"

    preloaded = list_kwargs.get("preloaded_episode_rows")
    if preloaded is not None:
        merged = merge_episode_playback_overlay(preloaded, visible_rows)
        from resources.lib.database.sync_meta_cache import row_has_plot_meta

        missing_plot = [
            row for row in merged if isinstance(row, dict) and not row_has_plot_meta(row)
        ]
        unfetched_plots = []
        for row in missing_plot:
            info = row.get("info") if isinstance(row.get("info"), dict) else {}
            if info.get("episode_list_fetched"):
                continue
            unfetched_plots.append(row)
        if unfetched_plots:
            try_key = tuple(episode_row_simkl_ids(unfetched_plots))
            refreshed = 0
            if try_key and try_key not in _EPISODE_PLOT_REFRESH_TRIED:
                plot_started = time.time()
                _EPISODE_PLOT_REFRESH_TRIED.add(try_key)
                from resources.lib.database.simkl_sync.milling import refresh_listed_episodes_from_simkl

                refreshed = refresh_listed_episodes_from_simkl(db, unfetched_plots)
                reloaded = db.get_mixed_episode_list(
                    visible_rows,
                    **{**filter_params, "skip_update": True, "skip_mill": True},
                )
                if reloaded:
                    merged = merge_episode_playback_overlay(reloaded, visible_rows)
                    if list_kwargs.get("overlay_parent_shows"):
                        merged = overlay_mixed_episode_parent_context(merged)
                        merged = _finalize_episode_paint_rows(merged, catalog)
                    episode_cache_source = f"{episode_cache_source or 'resolve'}+plot"
                note_phase_ms(perf, "plot_ms", plot_started)
            g.log(
                f"Episode plot refresh: missing={len(missing_plot)} refreshed={refreshed} "
                f"action={menu_action}",
                "debug",
            )
        prepare_started = time.time()
        prepared = prepare_episode_menu_rows(catalog, merged, db)
        note_phase_ms(perf, "prepare_ms", prepare_started)
        list_kwargs["preloaded_episode_rows"] = prepared
        g.log(
            f"Episode page paint: path={episode_cache_source or 'unknown'} action={menu_action} "
            f"catalog={catalog} rows={len(prepared)} page={page_num}",
            "debug",
        )
        if (
            episode_cache_source != "window"
            and g.kodi_menu_caching_enabled()
            and _episode_page_has_title_and_still(prepared)
            and all(
                (row.get("info") or {}).get("episode_list_fetched") or row_has_plot_meta(row)
                for row in prepared
                if isinstance(row, dict)
            )
        ):
            set_episode_page_window_items(episode_window_key, prepared)

    from resources.lib.meta.list_pipeline import resolve_list_flags

    list_kwargs.update(
        resolve_list_flags(
            list_kwargs,
            seeded=True,
            preloaded=bool(list_kwargs.get("preloaded_episode_rows")),
        )
    )
    render_rows = episode_rows if list_kwargs.get("no_paging") else visible_rows
    perf["path"] = episode_cache_source or "builder"
    # Count before the builder: it consumes the row dicts while making ListItems.
    _note_episode_paint_rows(perf, list_kwargs.get("preloaded_episode_rows") or [], catalog)
    builder_started = time.time()
    list_builder.mixed_episode_builder(render_rows, **list_kwargs)
    note_phase_ms(perf, "builder_ms", builder_started)


def _note_episode_paint_rows(perf: dict, rows: list[dict], catalog: str) -> None:
    """Episodes count as complete with title + still + plot (show-level gap rules don't fit them).

    A plot Simkl never provides (catalog rule ``episode_plot_optional``, episode list already
    fetched) counts as complete.
    """
    from resources.lib.database.sync_meta_cache import row_has_plot_meta
    from resources.lib.simkl.catalog import catalog_rule

    plot_optional = catalog_rule(catalog, "episode_plot_optional")

    def _plot_settled(row: dict) -> bool:
        if row_has_plot_meta(row):
            return True
        return plot_optional and bool((row.get("info") or {}).get("episode_list_fetched"))

    painted = [row for row in rows if isinstance(row, dict)]
    perf["total"] = perf["row_count"] = len(painted)
    perf["complete"] = sum(1 for row in painted if _episode_row_has_title_and_still(row) and _plot_settled(row))


def _finalize_drilldown_kodi_display(rows: list[dict]) -> None:
    """Apply Simkl cour season/episode display even when drilldown skips provider paint."""
    from collections import defaultdict

    from resources.lib.database.session import get_sync_database
    from resources.lib.pipeline.drilldown_page import merge_episode_watch_state_light
    from resources.lib.simkl.field_map import finalize_drilldown_menu_info

    episode_count = 0
    needs_finalize = False
    by_show: dict[int, list[tuple[int, dict]]] = defaultdict(list)
    for idx, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        info = row.get("info")
        if isinstance(info, dict):
            if not row.get("_drilldown_menu"):
                needs_finalize = True
                finalize_drilldown_menu_info(info)
                row["_drilldown_menu"] = True
            if (info.get("mediatype") or "").lower() == "episode":
                episode_count += 1
                if not row.get("_watch_merged"):
                    show_id = row.get("simkl_show_id") or info.get("simkl_show_id")
                    if show_id is not None:
                        by_show[int(show_id)].append((idx, row))

    if by_show:
        db = get_sync_database()
        for show_id, indexed in by_show.items():
            group = [row for _, row in indexed]
            merged = merge_episode_watch_state_light(db, show_id, group, season_num=None)
            for i, (idx, _) in enumerate(indexed):
                if i < len(merged) and isinstance(merged[i], dict):
                    merged[i]["_watch_merged"] = True
                    rows[idx] = merged[i]


def paint_drilldown_rows(
    rows: list[dict],
    provider_media_type: str,
    db,
    *,
    hide_unaired: bool = False,
    hide_watched: bool = False,
) -> list[dict]:
    """Simkl-only season/episode drilldown paint (no provider cast/art HTTP)."""
    if not rows:
        return rows

    from resources.lib.meta.menu_paint_profile import MenuPaintProfile
    from resources.lib.meta.paint_cache import _apply_list_filters, _prepare_paint_rows
    from resources.lib.meta.paint_complete import row_paint_complete_drilldown

    skip_prepare = all(row_paint_complete_drilldown(row) for row in rows)
    if skip_prepare:
        filtered: list[dict] = []
        for row in rows:
            if _apply_list_filters(
                row,
                provider_media_type,
                hide_unaired=hide_unaired,
                hide_watched=hide_watched,
            ):
                continue
            filtered.append(row)
        _finalize_drilldown_kodi_display(filtered)
        return filtered

    prepared, _ = _prepare_paint_rows(
        rows,
        provider_media_type,
        db,
        profile=MenuPaintProfile.DRILLDOWN.value,
    )

    filtered: list[dict] = []
    for row in prepared:
        if _apply_list_filters(
            row,
            provider_media_type,
            hide_unaired=hide_unaired,
            hide_watched=hide_watched,
        ):
            continue
        filtered.append(row)
    _finalize_drilldown_kodi_display(filtered)
    return filtered


def _drilldown_catalog_for_show(show_id: int) -> str:
    from resources.lib.database.session import get_sync_database

    return get_sync_database().show_catalog(int(show_id)) or "tv"


def _resolve_drilldown_catalog(show_id: int, paint_kwargs: dict, extra_kwargs: dict | None = None) -> str:
    """Prefer sync DB anime profile over stale action_args catalog=tv."""
    db_catalog = _drilldown_catalog_for_show(show_id)
    merged = extra_kwargs or {}
    hint_catalog = paint_kwargs.get("catalog") or merged.get("catalog")
    if db_catalog == "anime":
        return "anime"
    if hint_catalog in ("movie", "tv", "anime"):
        return str(hint_catalog)
    return db_catalog


def _warm_drilldown_parent_show(show_id: int, catalog: str) -> None:
    """Ensure parent show row exists locally — no provider HTTP on drilldown open."""
    ctx = load_show_menu_context(show_id)
    if ctx and not _show_menu_context_sparse(ctx):
        return

    from resources.lib.discover.catalog_store import sync_items_for_refs
    from resources.lib.discover.sync_bridge import insert_discover_page

    refs = [{"simkl_id": int(show_id), "catalog": catalog}]
    page_sync = sync_items_for_refs(catalog, refs)
    if page_sync:
        insert_discover_page(catalog, page_sync)


def _drilldown_paint_kwargs(*, fast_open: bool = False, **kwargs) -> dict:
    from resources.lib.meta.menu_paint_profile import MenuPaintProfile, profile_list_kwargs

    merged = dict(kwargs)
    if fast_open:
        merged["drilldown_fast_open"] = True
    return profile_list_kwargs(MenuPaintProfile.DRILLDOWN, **merged)


def render_catalog_seasons(show_id: int, list_builder, **kwargs) -> None:
    """Season drilldown through the unified paint pipeline (MenuPaintProfile.DRILLDOWN)."""
    import time

    from resources.lib.simkl.menu_parent_refresh import capture_parent_folder_for_show

    capture_parent_folder_for_show(show_id)
    from resources.lib.database.session import get_sync_database
    from resources.lib.meta.menu_perf import note_phase_ms, paint_complete_stats, trace_menu_open
    from resources.lib.modules.globals import g
    from resources.lib.net.request_policy import get_request_policy, policy_from_settings

    policy_from_settings().reset_menu_budget()
    from resources.lib.pipeline.drilldown_page import drilldown_fast_open_enabled

    fast_enabled = drilldown_fast_open_enabled()
    paint_kwargs = _drilldown_paint_kwargs(**kwargs)
    show_ctx = load_show_menu_context(show_id)
    set_show_menu_plugin_category(show_ctx)

    catalog = _resolve_drilldown_catalog(show_id, paint_kwargs, kwargs)
    action = (g.REQUEST_PARAMS or {}).get("action") or "showSeasons"
    with trace_menu_open(action, catalog=catalog, path="drilldown_db") as perf_ctx:
        warm_started = time.time()
        _warm_drilldown_parent_show(show_id, catalog)
        note_phase_ms(perf_ctx, "parent_warm_ms", warm_started)

        db = get_sync_database()
        rows: list[dict] | None = None
        sync_started = time.time()
        from resources.lib.meta.provider_settings import ART_SIMKL, season_art_source

        # The fast rows only know the show's poster; season posters of a chosen source need the seasons table.
        if fast_enabled and season_art_source("anime" if catalog == "anime" else "tvshow") == ART_SIMKL:
            from resources.lib.pipeline.drilldown_page import build_season_menu_rows

            fast_kwargs = _drilldown_paint_kwargs(fast_open=True, **kwargs)
            rows = build_season_menu_rows(
                show_id,
                catalog,
                db=db,
                show_ctx=show_ctx,
                paint_kwargs=fast_kwargs,
            )
            if rows:
                perf_ctx["path"] = "drilldown_fast"
                paint_kwargs = fast_kwargs

        if not rows:
            query_kwargs = {
                key: paint_kwargs[key]
                for key in ("hide_unaired", "hide_watched", "hide_specials", "skip_update", "skip_mill")
                if key in paint_kwargs
            }
            query_kwargs["skip_watch_refresh"] = False
            query_kwargs["force_watch_refresh"] = True
            season_fetch = db.get_anime_season_list if catalog == "anime" else db.get_season_list
            rows = season_fetch(show_id, **query_kwargs)
        note_phase_ms(perf_ctx, "sync_db_ms", sync_started)

        if not rows:
            if catalog == "anime":
                from resources.lib.anime.single_episode import render_single_episode_open

                if render_single_episode_open(show_id, [], show_ctx, db, catalog=catalog):
                    return
            g.cancel_directory()
            return

        rows = _prepare_season_drilldown_rows(rows)
        rows = overlay_parent_context_on_rows(rows, show_ctx, show_id=int(show_id))

        get_request_policy().reset_menu_budget()  # finalize keeps its own budget, as before
        finalize_started = time.time()
        rows = paint_drilldown_rows(
            rows,
            "tvshow",
            db,
            hide_unaired=bool(paint_kwargs.get("hide_unaired", False)),
            hide_watched=bool(paint_kwargs.get("hide_watched", False)),
        )
        note_phase_ms(perf_ctx, "finalize_ms", finalize_started)
        complete, total = paint_complete_stats(rows, profile="drilldown")
        perf_ctx.update(row_count=len(rows), complete=complete, total=total)
        builder_started = time.time()
        from resources.lib.anime.single_episode import render_single_episode_open

        if not render_single_episode_open(show_id, rows, show_ctx, db, catalog=catalog):
            if catalog == "anime":
                _apply_anime_season_poster(rows, show_id, show_ctx, db)
            list_builder.season_list_builder(show_id, media_list=rows, **paint_kwargs)
        note_phase_ms(perf_ctx, "builder_ms", builder_started)

    if perf_ctx.get("path") == "drilldown_fast":
        from resources.lib.meta.list_pipeline import defer_drilldown_persist

        defer_drilldown_persist(show_id, catalog, scope="seasons")


def _apply_anime_season_poster(rows: list[dict], show_id: int, show_ctx: dict | None, db) -> None:
    """Only the opened menu changes: the stored season rows keep Simkl's poster and numbers."""
    from resources.lib.meta.provider_settings import anime_season_art_sources
    from resources.lib.pipeline.drilldown_page import _resolve_slug, load_raw_episode_tree

    if not anime_season_art_sources():
        return
    show_info = {**((show_ctx or {}).get("show_info") or {}), "simkl_id": int(show_id), "catalog": "anime"}
    raw = load_raw_episode_tree(show_id, "anime", slug=_resolve_slug(db, show_id), db=db)
    poster = db.metadataHandler.anime_season_poster(show_info, raw or [])
    if not poster:
        return
    for row in rows:
        if row.get("season"):  # one anime is one season; 0 is Specials
            row["art"] = {**(row.get("art") or {}), "poster": poster, "thumb": poster, "icon": poster}


def render_catalog_drilldown_episodes(
    show_id: int,
    list_builder,
    *,
    season: int | None = None,
    **kwargs,
) -> None:
    """Episode drilldown (season or flat) through the unified paint pipeline."""
    import time

    from resources.lib.simkl.menu_parent_refresh import (
        capture_parent_folder_for_show,
        capture_season_list_folder_for_show,
    )

    capture_parent_folder_for_show(show_id)
    if season is not None:
        capture_season_list_folder_for_show(show_id)

    from resources.lib.database.session import get_sync_database
    from resources.lib.meta.menu_perf import note_phase_ms, paint_complete_stats, trace_menu_open
    from resources.lib.modules.globals import g
    from resources.lib.net.request_policy import get_request_policy, policy_from_settings

    policy_from_settings().reset_menu_budget()
    from resources.lib.pipeline.drilldown_page import drilldown_fast_open_enabled

    fast_enabled = drilldown_fast_open_enabled()
    paint_kwargs = _drilldown_paint_kwargs(**kwargs)
    show_ctx = load_show_menu_context(show_id)
    season_ctx = load_season_menu_context(show_id, season) if season is not None else None
    set_show_menu_plugin_category(show_ctx, season_num=season)

    catalog = _resolve_drilldown_catalog(show_id, paint_kwargs, kwargs)
    flat_list = season is None
    action = (g.REQUEST_PARAMS or {}).get("action") or ("flatEpisodes" if flat_list else "seasonEpisodes")
    with trace_menu_open(action, catalog=catalog, path="drilldown_db") as perf_ctx:
        warm_started = time.time()
        _warm_drilldown_parent_show(show_id, catalog)
        note_phase_ms(perf_ctx, "parent_warm_ms", warm_started)

        db = get_sync_database()
        rows: list[dict] | None = None
        sync_started = time.time()
        if fast_enabled:
            from resources.lib.pipeline.drilldown_page import build_episode_menu_rows

            fast_kwargs = _drilldown_paint_kwargs(fast_open=True, **kwargs)
            rows = build_episode_menu_rows(
                show_id,
                catalog,
                season,
                flat_all=flat_list,
                db=db,
                show_ctx=show_ctx,
                season_ctx=season_ctx,
                paint_kwargs=fast_kwargs,
            )
            if rows:
                perf_ctx["path"] = "drilldown_fast"
                paint_kwargs = fast_kwargs

        if not rows:
            query_kwargs = {
                key: paint_kwargs[key]
                for key in (
                    "hide_unaired",
                    "hide_watched",
                    "hide_specials",
                    "skip_update",
                    "skip_mill",
                )
                if key in paint_kwargs
            }
            query_kwargs["skip_watch_refresh"] = False
            query_kwargs["force_watch_refresh"] = True
            if flat_list:
                query_kwargs["flat_all"] = True
            episode_fetch = db.get_anime_episode_list if catalog == "anime" else db.get_episode_list
            rows = episode_fetch(show_id, season=season, **query_kwargs)
        note_phase_ms(perf_ctx, "sync_db_ms", sync_started)

        if not rows:
            g.cancel_directory()
            return

        rows = overlay_parent_context_on_rows(
            rows,
            show_ctx,
            season_ctx=season_ctx,
            show_id=int(show_id),
        )

        get_request_policy().reset_menu_budget()  # finalize keeps its own budget, as before
        finalize_started = time.time()
        rows = paint_drilldown_rows(
            rows,
            "tvshow",
            db,
            hide_unaired=bool(paint_kwargs.get("hide_unaired", False)),
            hide_watched=bool(paint_kwargs.get("hide_watched", False)),
        )
        note_phase_ms(perf_ctx, "finalize_ms", finalize_started)
        complete, total = paint_complete_stats(rows, profile="drilldown")
        perf_ctx.update(row_count=len(rows), complete=complete, total=total)
        builder_kwargs = dict(paint_kwargs)
        if flat_list:
            builder_kwargs["no_paging"] = True
        builder_started = time.time()
        list_builder.episode_list_builder(
            show_id,
            season=season,
            media_list=rows,
            **builder_kwargs,
        )
        note_phase_ms(perf_ctx, "builder_ms", builder_started)

    if perf_ctx.get("path") == "drilldown_fast":
        from resources.lib.meta.list_pipeline import defer_drilldown_persist

        defer_drilldown_persist(
            show_id,
            catalog,
            scope="flat" if flat_list else "episodes",
            season_num=season,
        )


def _cast_is_missing(row: dict) -> bool:
    cast = row.get("cast")
    return not cast or not isinstance(cast, list) or len(cast) == 0


def _copy_mapping(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


_SHOW_MENU_CTX_CACHE: dict[tuple[int, int], dict[str, Any]] = {}


def clear_show_menu_context_cache() -> None:
    _SHOW_MENU_CTX_CACHE.clear()


def _finalize_anime_show_context(show_ctx: dict[str, Any] | None, simkl_show_id: int) -> dict[str, Any] | None:
    if not isinstance(show_ctx, dict):
        return show_ctx
    info = show_ctx.get("show_info")
    if not isinstance(info, dict):
        return show_ctx
    if not (info.get("catalog") == "anime" or info.get("mal_id")):
        return show_ctx

    from resources.lib.simkl.field_map import ensure_anime_title_slots

    ensure_anime_title_slots(info)
    if info.get("title") or info.get("tvshowtitle"):
        show_ctx["title"] = info.get("title") or info.get("tvshowtitle")
    return show_ctx


def _fetch_show_sync_row(simkl_id: int, *, catalog: str | None = None) -> dict[str, Any] | None:
    from resources.lib.database.session import get_sync_database
    from resources.lib.database.simkl_sync.serial_sync import serial_tables

    cat = catalog or _drilldown_catalog_for_show(int(simkl_id))
    st = serial_tables("anime" if cat == "anime" else "tv")
    return get_sync_database().fetchone(
        f"""
        SELECT simkl_id, info, art, [cast], season_count, episode_count
        FROM {st.show}
        WHERE simkl_id = ?
        """,
        (int(simkl_id),),
    )


def _show_context_from_sync_row(row: dict[str, Any]) -> dict[str, Any]:
    sid = int(row["simkl_id"])
    info = _copy_mapping(row.get("info"))
    info.setdefault("simkl_id", sid)
    if row.get("season_count") is not None:
        info.setdefault("season_count", row["season_count"])
    if row.get("episode_count") is not None:
        info.setdefault("episode_count", row["episode_count"])
    return {
        "title": info.get("title") or info.get("tvshowtitle"),
        "show_info": info,
        "show_art": _copy_mapping(row.get("art")),
        "show_cast": list(row.get("cast") or []),
    }


def _merge_painted_show_with_sync_row(
    painted_info: dict[str, Any],
    painted_art: dict[str, Any],
    painted_cast: list,
    sync_row: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], list]:
    """Fill display-cache gaps from the sync DB after display_meta migration clears."""
    from resources.lib.common import tools as merge_tools
    from resources.lib.database.sync_meta_cache import row_has_plot_meta

    db_ctx = _show_context_from_sync_row(sync_row)
    db_info = db_ctx["show_info"]
    db_art = db_ctx["show_art"]
    db_cast = db_ctx["show_cast"]

    info = merge_tools.smart_merge_dictionary(
        dict(db_info),
        dict(painted_info),
        keep_original=True,
        extend_array=False,
    )
    if not row_has_plot_meta({"info": painted_info}) and row_has_plot_meta({"info": db_info}):
        for key in ("plot", "overview", "genre", "mpaa", "status", "studio"):
            if db_info.get(key) and not info.get(key):
                info[key] = db_info[key]
        for key in db_info:
            if str(key).startswith("rating.") and not info.get(key):
                info[key] = db_info[key]

    art = merge_tools.smart_merge_dictionary(
        dict(db_art),
        dict(painted_art),
        keep_original=True,
        extend_array=False,
    )
    cast = painted_cast if painted_cast else db_cast
    return info, art, cast


def _show_menu_context_sparse(show_ctx: dict[str, Any] | None) -> bool:
    if not show_ctx:
        return True
    from resources.lib.database.sync_meta_cache import row_has_display_meta, row_has_plot_meta

    pseudo = {
        "info": show_ctx.get("show_info") or {},
        "art": show_ctx.get("show_art") or {},
    }
    if not row_has_display_meta(pseudo):
        return True
    if not row_has_plot_meta(pseudo):
        return True
    cast = show_ctx.get("show_cast")
    return not cast or not isinstance(cast, list) or len(cast) == 0


def _show_needs_provider_enrich(row: dict) -> bool:
    if _cast_is_missing(row):
        return True
    info = row.get("info") if isinstance(row.get("info"), dict) else {}
    if not info.get("plot") and not info.get("overview"):
        return True
    art = row.get("art") if isinstance(row.get("art"), dict) else {}
    return not art.get("poster") and not art.get("thumb") and not art.get("fanart")


def load_show_menu_context(simkl_show_id: int) -> dict[str, Any] | None:
    """Load parent show info/art/cast for season and episode folder menus."""
    if not simkl_show_id:
        return None

    sid = int(simkl_show_id)
    from resources.lib.modules.globals import g

    from resources.lib.anime.titles import title_language_setting

    cache_key = (sid, title_language_setting())
    cached_ctx = _SHOW_MENU_CTX_CACHE.get(cache_key)
    if cached_ctx is not None and not _show_menu_context_sparse(cached_ctx):
        return cached_ctx

    from resources.lib.database.sync_meta_cache import row_has_display_meta
    from resources.lib.meta.display_store import get_display_meta_store

    sync_row = _fetch_show_sync_row(sid)
    painted = get_display_meta_store().get_row("tvshow", sid)
    if painted and row_has_display_meta(painted):
        info = _copy_mapping(painted.get("info"))
        art = _copy_mapping(painted.get("art"))
        cast = list(painted.get("cast") or [])
        if isinstance(sync_row, dict):
            from resources.lib.database.sync_meta_cache import row_has_plot_meta

            painted_sparse = not row_has_plot_meta(painted) or _cast_is_missing(painted)
            info, art, cast = _merge_painted_show_with_sync_row(info, art, cast, sync_row)
            if painted_sparse:
                get_display_meta_store().set_row(
                    "tvshow",
                    {
                        "simkl_id": sid,
                        "info": info,
                        "art": art,
                        "cast": cast,
                    },
                )
        show_ctx = {
            "title": info.get("title") or info.get("tvshowtitle"),
            "show_info": info,
            "show_art": art,
            "show_cast": cast,
        }
        show_ctx = _finalize_anime_show_context(show_ctx, sid)
        _SHOW_MENU_CTX_CACHE[cache_key] = show_ctx
        return show_ctx

    if not isinstance(sync_row, dict):
        return None

    show_ctx = _show_context_from_sync_row(sync_row)
    show_ctx = _finalize_anime_show_context(show_ctx, sid)
    _SHOW_MENU_CTX_CACHE[cache_key] = show_ctx
    return show_ctx


def load_season_menu_context(
    simkl_show_id: int,
    season_num: int,
    *,
    catalog: str | None = None,
) -> dict[str, Any] | None:
    """Optional season art/info when drilling into a single season's episodes."""
    if not simkl_show_id or season_num is None:
        return None

    from resources.lib.database.session import get_sync_database
    from resources.lib.database.simkl_sync.serial_access import profile_for_catalog
    from resources.lib.database.simkl_sync.serial_sync import serial_profile_scope

    db = get_sync_database()
    resolved_catalog = catalog or db.show_catalog(int(simkl_show_id)) or "tv"
    with serial_profile_scope(db, profile_for_catalog(resolved_catalog)):
        season_table = db._st().season
        row = db.fetchone(
            f"""
            SELECT info, art, [cast]
            FROM {season_table}
            WHERE simkl_show_id = ? AND season = ?
            """,
            (int(simkl_show_id), int(season_num)),
        )
    if not isinstance(row, dict):
        return None

    return {
        "season_info": _copy_mapping(row.get("info")),
        "season_art": _copy_mapping(row.get("art")),
        "season_cast": list(row.get("cast") or []),
    }


def overlay_mixed_episode_parent_context(episode_rows: list[dict]) -> list[dict]:
    """Merge parent show info/art/cast onto mixed-episode menu rows after DB load."""
    from resources.lib.simkl.ids import show_id_from_item

    show_ctx_cache: dict[int, dict[str, Any]] = {}
    enriched: list[dict] = []
    for row in episode_rows:
        if not isinstance(row, dict):
            enriched.append(row)
            continue
        show_id = show_id_from_item(row)
        if show_id is None:
            enriched.append(row)
            continue
        sid = int(show_id)
        if sid not in show_ctx_cache:
            show_ctx_cache[sid] = load_show_menu_context(sid)
        ctx = show_ctx_cache.get(sid)
        if ctx:
            enriched.append(overlay_parent_context_on_rows([row], ctx)[0])
        else:
            enriched.append(row)
    return enriched


def _prepare_season_drilldown_rows(rows: list[dict]) -> list[dict]:
    """Ensure DB season rows are labeled as seasons (not parent show titles)."""
    from resources.lib.simkl.field_map import ensure_season_title

    prepared: list[dict] = []
    for row in rows or []:
        if not isinstance(row, dict):
            prepared.append(row)
            continue
        item = dict(row)
        info = item.get("info")
        if not isinstance(info, dict):
            info = {}
        else:
            info = dict(info)
        season_num = item.get("season")
        if season_num is not None:
            info["season"] = int(season_num)
        info["mediatype"] = "season"
        show_title = info.get("tvshowtitle") or info.get("tvshow")
        if isinstance(show_title, dict):
            show_title = show_title.get("title")
        title = info.get("title")
        if title and show_title and str(title).strip() == str(show_title).strip():
            info.pop("title", None)
        ensure_season_title(info)
        item["info"] = info
        prepared.append(item)
    return prepared


def _fill_missing_display_fields(
    target_info: dict[str, Any],
    show_info: dict[str, Any],
    *,
    episode_safe: bool = False,
) -> None:
    """Copy show-level display fields when the child row is still sparse."""
    keys: tuple[str, ...]
    if episode_safe:
        keys = ("genre", "genres", "studio", "status", "mpaa", "rating", "runtime")
    else:
        keys = ("plot", "overview", "genre", "genres", "studio", "status", "mpaa", "rating", "runtime")
    for key in keys:
        if not target_info.get(key) and show_info.get(key):
            target_info[key] = show_info[key]
    for key in ("title_en", "title_romaji", "originaltitle"):
        if not target_info.get(key) and show_info.get(key):
            target_info[key] = show_info[key]


def _apply_parent_show_episode_thumb(merged: dict[str, Any]) -> None:
    """Use parent show/season poster as episode list thumb when no per-episode still exists."""
    info = merged.get("info") if isinstance(merged.get("info"), dict) else {}
    if (info.get("mediatype") or "").lower() != "episode":
        return
    art = merged.setdefault("art", {})
    if art.get("thumb") or info.get("thumb"):
        return
    thumb = (
        art.get("poster")
        or art.get("season.poster")
        or art.get("tvshow.poster")
        or art.get("fanart")
        or art.get("season.fanart")
        or art.get("tvshow.fanart")
    )
    if not thumb:
        return
    art["thumb"] = thumb
    info["thumb"] = thumb


def _parent_context_stamp(show_id: int, season_num: int | None = None) -> tuple[int, int | None, int]:
    from resources.lib.anime.titles import title_language_setting

    return (
        int(show_id),
        int(season_num) if season_num is not None else None,
        title_language_setting(),
    )


def _resolve_parent_episode_thumb(
    show_art: dict[str, Any] | None,
    season_art: dict[str, Any] | None,
) -> str | None:
    show_art = show_art if isinstance(show_art, dict) else {}
    season_art = season_art if isinstance(season_art, dict) else {}
    return (
        season_art.get("poster")
        or season_art.get("thumb")
        or show_art.get("poster")
        or show_art.get("thumb")
        or show_art.get("fanart")
    )


def _overlay_episode_row_fast(
    row: dict,
    *,
    show_info: dict[str, Any] | None,
    show_art: dict[str, Any] | None,
    show_cast: list | None,
    season_info: dict[str, Any] | None,
    season_art: dict[str, Any] | None,
    season_cast: list | None,
    parent_thumb: str | None,
    stamp: tuple[int, int | None],
) -> dict:
    item = dict(row)
    info = dict(item.get("info") or {})
    art = dict(item.get("art") or {})
    if show_info:
        catalog = info.get("catalog") or show_info.get("catalog")
        if catalog == "anime" or show_info.get("mal_id"):
            from resources.lib.simkl.field_map import localized_anime_show_title

            localized = localized_anime_show_title(info, source=show_info)
            if localized:
                info["tvshowtitle"] = localized
        elif not info.get("tvshowtitle"):
            info["tvshowtitle"] = show_info.get("title")
        if not info.get("tmdb_show_id") and show_info.get("tmdb_id"):
            info["tmdb_show_id"] = show_info.get("tmdb_id")
        if not info.get("tvdb_show_id") and show_info.get("tvdb_id"):
            info["tvdb_show_id"] = show_info.get("tvdb_id")
        if not info.get("year") and show_info.get("year"):
            info["year"] = show_info.get("year")
        _fill_missing_display_fields(info, show_info, episode_safe=True)
    if season_info and season_info.get("season") is not None and info.get("season") is None:
        info["season"] = season_info.get("season")

    merged = {"info": info, "art": art, "cast": list(item.get("cast") or [])}
    from resources.lib.modules.metadataHandler import MetadataHandler

    MetadataHandler._show_season_art_fallback(merged, season_art, show_art)
    MetadataHandler._add_season_show_info(merged, season_info, show_info)
    MetadataHandler._add_season_show_art(merged, season_art, show_art)
    MetadataHandler._add_season_show_cast(merged, season_cast, show_cast)
    _apply_parent_show_episode_thumb(merged)
    if parent_thumb and not merged["art"].get("thumb") and not merged["info"].get("thumb"):
        merged["art"]["thumb"] = parent_thumb
        merged["info"]["thumb"] = parent_thumb

    item["info"] = merged["info"]
    item["art"] = merged["art"]
    if merged.get("cast"):
        item["cast"] = merged["cast"]
    item["_parent_ctx"] = stamp
    return item


def overlay_parent_context_on_rows(
    rows: list[dict],
    show_ctx: dict[str, Any] | None,
    *,
    season_ctx: dict[str, Any] | None = None,
    show_id: int | None = None,
) -> list[dict]:
    """Attach parent show (and optional season) metadata to season/episode menu rows."""
    if not rows or not show_ctx:
        return rows

    show_info = show_ctx.get("show_info")
    show_art = show_ctx.get("show_art")
    show_cast = show_ctx.get("show_cast")
    season_info = (season_ctx or {}).get("season_info")
    season_art = (season_ctx or {}).get("season_art")
    season_cast = (season_ctx or {}).get("season_cast")
    resolved_show_id = show_id
    if resolved_show_id is None and isinstance(show_info, dict):
        resolved_show_id = show_info.get("simkl_id")
    season_num = season_info.get("season") if isinstance(season_info, dict) else None
    stamp = _parent_context_stamp(int(resolved_show_id), season_num) if resolved_show_id else None

    if stamp and all(isinstance(row, dict) and row.get("_parent_ctx") == stamp for row in rows):
        return rows

    episode_only = all(
        isinstance(row, dict) and (row.get("info") or {}).get("mediatype", "").lower() == "episode"
        for row in rows
    )
    parent_thumb = _resolve_parent_episode_thumb(show_art, season_art) if episode_only else None

    if episode_only and stamp:
        return [
            _overlay_episode_row_fast(
                row,
                show_info=show_info,
                show_art=show_art,
                show_cast=show_cast,
                season_info=season_info,
                season_art=season_art,
                season_cast=season_cast,
                parent_thumb=parent_thumb,
                stamp=stamp,
            )
            if isinstance(row, dict)
            else row
            for row in rows
        ]

    from resources.lib.modules.metadataHandler import MetadataHandler

    enriched: list[dict] = []
    for row in rows:
        if not isinstance(row, dict):
            enriched.append(row)
            continue

        item = dict(row)
        item["info"] = _copy_mapping(item.get("info"))
        item["art"] = _copy_mapping(item.get("art"))
        item.setdefault("cast", item.get("cast") or [])

        merged = {"info": item["info"], "art": item["art"], "cast": list(item.get("cast") or [])}
        MetadataHandler._show_season_art_fallback(merged, season_art, show_art)
        MetadataHandler._add_season_show_info(merged, season_info, show_info)
        MetadataHandler._add_season_show_art(merged, season_art, show_art)
        MetadataHandler._add_season_show_cast(merged, season_cast, show_cast)
        if show_info:
            _fill_missing_display_fields(merged["info"], show_info, episode_safe=True)
            if (merged["info"].get("mediatype") or "").lower() == "episode":
                catalog = merged["info"].get("catalog") or show_info.get("catalog")
                if catalog == "anime" or show_info.get("mal_id"):
                    from resources.lib.simkl.field_map import localized_anime_show_title

                    localized = localized_anime_show_title(merged["info"], source=show_info)
                    if localized:
                        merged["info"]["tvshowtitle"] = localized
        if (merged["info"].get("mediatype") or "").lower() != "episode":
            _apply_parent_show_episode_thumb(merged)

        item["info"] = merged["info"]
        item["art"] = merged["art"]
        if merged.get("cast"):
            item["cast"] = merged["cast"]
        if show_info:
            mediatype = (merged["info"].get("mediatype") or "").lower()
            if mediatype != "episode":
                for count_key in ("season_count", "episode_count"):
                    if show_info.get(count_key) is not None:
                        item.setdefault(count_key, show_info[count_key])
        if stamp:
            item["_parent_ctx"] = stamp
        enriched.append(item)

    return enriched


def set_show_menu_plugin_category(
    show_ctx: dict[str, Any] | None,
    *,
    season_num: int | None = None,
) -> None:
    """Set Kodi folder header from parent show (and season when applicable)."""
    if not show_ctx:
        return
    title = show_ctx.get("title")
    if not title:
        return

    import xbmcplugin

    from resources.lib.modules.globals import g

    label = str(title)
    if season_num is not None:
        label = f"{label} - Season {int(season_num)}"
    xbmcplugin.setPluginCategory(g.PLUGIN_HANDLE, label)


def ensure_show_metadata(simkl_show_id: int) -> None:
    """Fetch missing cast/art for one show (blocking, used on season drill-in)."""
    if not simkl_show_id:
        return
    from resources.lib.database.session import get_sync_database

    db = get_sync_database()
    from resources.lib.database.simkl_sync.serial_access import fetch_show_row

    catalog = db.show_catalog(int(simkl_show_id)) or "tv"
    row = fetch_show_row(
        db,
        catalog,
        int(simkl_show_id),
        columns="simkl_id, info, [cast], art, tmdb_id, tvdb_id, imdb_id, last_updated",
    )
    if not isinstance(row, dict):
        return
    if not _show_needs_provider_enrich(row):
        return

    paint_media = "anime" if catalog == "anime" else "tvshow"
    handler = db.metadataHandler
    merged, refs = handler.merge_list_meta_local([row], paint_media, db=db)
    if not refs:
        refs = [{
            "simkl_id": int(simkl_show_id),
            "catalog": catalog,
            "needs_update": True,
            "_provider_type": "tvshow",
        }]
    handler.enrich_list_meta_online(refs, paint_media, db=db, persist=True)


def ensure_show_metadata_async(simkl_show_id: int) -> None:
    """Warm cast/art for a show the user is opening — does not block the menu."""
    if not simkl_show_id:
        return

    from resources.lib.modules.globals import g

    def _run() -> None:
        try:
            ensure_show_metadata(simkl_show_id)
        except Exception:
            g.log_stacktrace()

    from resources.lib.common.thread_pool import defer_background

    defer_background(_run, name=f"prism-show-meta-{int(simkl_show_id)}")
