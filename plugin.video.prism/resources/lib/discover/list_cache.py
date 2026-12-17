"""Discover list cache: thin menu orders + catalog_items lookups."""
from __future__ import annotations

from typing import Callable

from resources.lib.discover.cdn_store import (
    refs_from_cdn_blobs,
    refs_from_db_store_rows,
    simkl_id_from_cdn_blob,
)
from resources.lib.meta.list_pipeline import clear_ram_cache, get_list_store

_DISCOVER = get_list_store("discover")


def clear_discover_ram_cache() -> None:
    """Drop in-memory discover list order and payload caches."""
    clear_ram_cache("discover")


def get_discover_list_items(
    catalog: str,
    list_id: str,
    loader: Callable[[], list[dict]],
    *,
    materialize: bool = True,
) -> list[dict]:
    """Return the full normalized discover list (RAM → DB → loader)."""
    return _DISCOVER.get_items(catalog, list_id, loader, materialize=materialize)


def load_discover_list_refs(
    catalog: str,
    list_id: str,
    loader: Callable[[], list[dict]],
    *,
    materialize: bool = False,
) -> list[dict]:
    """Return ordered list-builder refs for a full discover menu."""
    return _DISCOVER.load_refs(catalog, list_id, loader, materialize=materialize)


def load_cdn_discover_refs(
    catalog: str,
    list_id: str,
    raw_loader: Callable[[], list[dict]],
) -> list[dict]:
    """CDN discover menus: refs-only cold path (no normalize-all)."""

    def _build_refs() -> list[dict]:
        raw = raw_loader() or []
        return refs_from_cdn_blobs(raw, catalog)

    return _DISCOVER.load_refs_from_order_or(catalog, list_id, _build_refs)


def paginate_sync_items_for_refs(
    catalog: str,
    list_id: str,
    refs: list[dict],
    loader: Callable[[], list[dict]],
) -> list[dict]:
    """Resolve SyncRows for a ref page slice without rebuilding the menu."""
    return _DISCOVER.paginate_items(catalog, list_id, refs, loader)


def load_db_discover_refs(
    catalog: str,
    list_id: str,
    rows_loader: Callable[[], list[dict]],
) -> list[dict]:
    """Db discover menus: refs-only cold path (filter/sort without normalizing all rows)."""

    def _build_refs() -> list[dict]:
        rows = rows_loader() or []
        return refs_from_db_store_rows(rows, catalog)

    return _DISCOVER.load_refs_from_order_or(catalog, list_id, _build_refs)


def paginate_db_sync_items_for_refs(
    catalog: str,
    list_id: str,
    refs: list[dict],
    rows_loader: Callable[[], list[dict]],
) -> list[dict]:
    """Hydrate a db discover page from catalog_items; normalize only missing rows."""
    from resources.lib.discover.catalog_store import sync_items_for_refs, upsert_sync_items
    from resources.lib.simkl.media_ref import normalize_discover_db_row

    if not refs:
        return []

    page_sync = sync_items_for_refs(catalog, refs)
    if len(page_sync) >= len(refs):
        return page_sync

    have = {int(row["simkl_id"]) for row in page_sync if row.get("simkl_id") is not None}
    missing_refs = [ref for ref in refs if int(ref["simkl_id"]) not in have]
    if not missing_refs:
        return page_sync

    rows = rows_loader() or []
    by_id: dict[int, dict] = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("simkl_id") is None:
            continue
        try:
            by_id[int(row["simkl_id"])] = row
        except (TypeError, ValueError):
            continue

    normalized: list[dict] = []
    for ref in missing_refs:
        raw = by_id.get(int(ref["simkl_id"]))
        if raw is None:
            continue
        sync_item = normalize_discover_db_row(raw, catalog)
        if sync_item:
            normalized.append(sync_item)

    if normalized:
        upsert_sync_items(normalized, catalog_hint=catalog)

    return sync_items_for_refs(catalog, refs)


def paginate_cdn_sync_items_for_refs(
    catalog: str,
    list_id: str,
    refs: list[dict],
    raw_loader: Callable[[], list[dict]],
) -> list[dict]:
    """Hydrate a CDN discover page from catalog_items; normalize only missing rows."""
    from resources.lib.discover.catalog_store import sync_items_for_refs, upsert_sync_items
    from resources.lib.simkl.media_ref import normalize_simkl_items

    if not refs:
        return []

    page_sync = sync_items_for_refs(catalog, refs)
    if len(page_sync) >= len(refs):
        return page_sync

    have = {int(row["simkl_id"]) for row in page_sync if row.get("simkl_id") is not None}
    missing_refs = [ref for ref in refs if int(ref["simkl_id"]) not in have]
    if not missing_refs:
        return page_sync

    raw = raw_loader() or []
    by_id: dict[int, dict] = {}
    for blob in raw:
        if not isinstance(blob, dict):
            continue
        sid = simkl_id_from_cdn_blob(blob)
        if sid is None:
            continue
        try:
            by_id[int(sid)] = blob
        except (TypeError, ValueError):
            continue

    to_normalize: list[dict] = []
    for ref in missing_refs:
        blob = by_id.get(int(ref["simkl_id"]))
        if blob is not None:
            to_normalize.append(blob)

    if to_normalize:
        normalized = normalize_simkl_items(to_normalize, catalog)
        if normalized:
            upsert_sync_items(normalized, catalog_hint=catalog)

    return sync_items_for_refs(catalog, refs)