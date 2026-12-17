"""One-time repair of watch data damaged by the old episode prune (runs after a Simkl sync).

Older builds deleted unwatched episode rows of library shows after every sync, and left
empty anime season rows behind (display season next to the TVDB storage season). The
watch resolver (``simkl.watch_state``) needs full episode folders, so once per
``WATCH_REPAIR_ID`` this:

1. re-mills the episode catalog of every library show (watching / completed / hold / dropped),
2. re-applies Simkl's per-episode watch flags from one full ``/sync/all-items`` fetch,
3. drops orphan anime season rows, and
4. recomputes show + season counters.

It is marked done only when it finishes; a failure retries on the next sync.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from resources.lib.modules.globals import g

if TYPE_CHECKING:
    from resources.lib.database.simkl_sync.database import SimklSyncDatabase

WATCH_REPAIR_ID = "1"
_SETTING_DONE = "prism.watchRepair.done"
_LIBRARY_STATUSES = ("watching", "completed", "hold", "dropped")
_MILL_CHUNK = 25


def watch_repair_pending() -> bool:
    return (g.get_setting(_SETTING_DONE) or "").strip() != WATCH_REPAIR_ID


def mark_watch_repair_done() -> None:
    g.set_setting(_SETTING_DONE, WATCH_REPAIR_ID)


def _library_show_ids(db: "SimklSyncDatabase") -> dict[str, list[int]]:
    placeholders = ",".join("?" * len(_LIBRARY_STATUSES))
    rows = db.fetchall(
        f"SELECT simkl_id, catalog FROM shows WHERE simkl_status IN ({placeholders})",
        _LIBRARY_STATUSES,
    ) or []
    out: dict[str, list[int]] = {}
    for row in rows:
        if row.get("simkl_id") is None:
            continue
        catalog = "anime" if row.get("catalog") == "anime" else "tv"
        out.setdefault(catalog, []).append(int(row["simkl_id"]))
    return out


def maybe_run_watch_state_repair(db: "SimklSyncDatabase", *, first_sync: bool = False) -> None:
    """Run the repair once. A first (foundation) sync already writes full data: just mark it done."""
    if not watch_repair_pending():
        return
    if first_sync:
        mark_watch_repair_done()
        return
    if not db.simkl_api.is_authenticated():
        return
    try:
        run_watch_state_repair(db)
    except Exception:
        g.log_stacktrace()
        return
    mark_watch_repair_done()


def run_watch_state_repair(db: "SimklSyncDatabase") -> None:
    with db.batch():
        _run_watch_state_repair(db)


def _run_watch_state_repair(db: "SimklSyncDatabase") -> None:
    from resources.lib.simkl.all_items_sync import (
        _reapply_episode_watch_state_after_warm,
        fetch_all_items,
        rebuild_library_cache_from_db,
    )

    by_catalog = _library_show_ids(db)
    total = sum(len(ids) for ids in by_catalog.values())
    g.log(f"Watch-state repair {WATCH_REPAIR_ID}: {total} library show(s)", "info")
    if not total:
        return

    # 1. Full episode catalogs (the old prune removed unwatched rows).
    for catalog, ids in by_catalog.items():
        for start in range(0, len(ids), _MILL_CHUNK):
            chunk = [{"simkl_id": sid, "catalog": catalog} for sid in ids[start : start + _MILL_CHUNK]]
            db.force_mill_shows(chunk, mill_episodes=True, catalog=catalog)

    # 2. Milling upserts rows with watched=0 — restore Simkl's per-episode flags.
    payload = fetch_all_items(db.simkl_api, date_from=db.base_date, first_sync=True)
    if payload is None:
        raise RuntimeError("Watch-state repair: /sync/all-items returned no payload")
    _reapply_episode_watch_state_after_warm(db, payload)

    # 3 + 4. Orphan anime season rows, then counters from the episode rows.
    from resources.lib.meta.paint_cache import invalidate_item_caches

    for ids in by_catalog.values():
        for sid in ids:
            try:
                db.drop_orphan_season_rows(sid)
                db._refresh_show_and_season_statistics(sid)
                invalidate_item_caches(show_id=sid)
            except Exception:
                g.log_stacktrace()
    rebuild_library_cache_from_db(db)
    g.log(f"Watch-state repair {WATCH_REPAIR_ID}: finished", "info")
