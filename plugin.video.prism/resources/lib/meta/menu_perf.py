"""Menu-open timing and paint completeness logging (kodi.log)."""
from __future__ import annotations

import time
from contextlib import contextmanager
from typing import Any, Iterator

from resources.lib.modules.globals import g

# Open menu contexts (innermost last) so cache layers can count hits without a ctx argument.
_ACTIVE_CTX: list[dict[str, Any]] = []
_CACHE_NAMES = ("page_cache", "window_cache")


def note_cache_lookup(cache: str, hit: bool) -> None:
    """Count one cache lookup on the open ``Menu perf:`` line (``page_cache=hits/lookups``)."""
    if not _ACTIVE_CTX:
        return
    ctx = _ACTIVE_CTX[-1]
    key = f"{cache}_{'hit' if hit else 'miss'}"
    ctx[key] = int(ctx.get(key) or 0) + 1


def paint_complete_stats(
    rows: list[dict[str, Any]] | None,
    *,
    profile: str = "browse",
    default_catalog: str = "",
) -> tuple[int, int]:
    """Return (complete_count, total) for page rows."""
    from resources.lib.meta.paint_complete import partition_paint_rows

    if not rows:
        return 0, 0
    dict_rows = [row for row in rows if isinstance(row, dict)]

    def _cat(row):
        return row.get("catalog") or default_catalog

    movies = [row for row in dict_rows if _cat(row) == "movie"]
    tv_rows = [row for row in dict_rows if _cat(row) == "tv"]
    anime_rows = [row for row in dict_rows if _cat(row) == "anime"]
    total = len(dict_rows)
    complete = 0
    if movies:
        done, _inc = partition_paint_rows(movies, "movie", profile=profile)
        complete += len(done)
    if tv_rows:
        done, _inc = partition_paint_rows(tv_rows, "tvshow", profile=profile)
        complete += len(done)
    if anime_rows:
        done, _inc = partition_paint_rows(anime_rows, "anime", profile=profile)
        complete += len(done)
    return complete, total


@contextmanager
def trace_menu_open(
    action: str,
    *,
    catalog: str = "",
    path: str = "open",
) -> Iterator[dict[str, Any]]:
    """Log Seren-speed menu metrics: action, ms, path, row_count, paint_complete_pct."""
    from resources.lib.net.http_ledger import menu_http_scope
    from resources.lib.net.request_policy import get_request_policy

    get_request_policy().reset_menu_budget()
    ctx: dict[str, Any] = {"path": path, "row_count": 0, "complete": 0, "total": 0}
    started = time.time()
    with menu_http_scope(action, path) as ledger:
        _ACTIVE_CTX.append(ctx)
        try:
            yield ctx
        finally:
            if _ACTIVE_CTX and _ACTIVE_CTX[-1] is ctx:
                _ACTIVE_CTX.pop()
            http_snap = ledger.snapshot()
            ctx.update(http_snap)
            ledger.path = str(ctx.get("path") or path)
        elapsed_ms = (time.time() - started) * 1000.0
        total = int(ctx.get("total") or 0)
        complete = int(ctx.get("complete") or 0)
        row_count = int(ctx.get("row_count") or total)
        pct = (100.0 * complete / total) if total else 100.0
        cat = catalog or str(ctx.get("catalog") or "")
        path_name = str(ctx.get("path") or path)
        phase_bits = [
            f"{key}={float(ctx[key]):.0f}"
            for key in (
                "sync_db_ms", "parent_warm_ms", "resolve_ms", "plot_ms", "prepare_ms", "finalize_ms", "builder_ms"
            )
            if ctx.get(key) is not None
        ]
        http_count = ctx.get("http_count")
        http_ms = ctx.get("http_ms")
        json_bytes = ctx.get("json_bytes")
        if http_count is not None:
            phase_bits.append(f"http_count={int(http_count)}")
        if http_ms is not None:
            phase_bits.append(f"http_ms={float(http_ms):.0f}")
        if json_bytes is not None and int(json_bytes) > 0:
            phase_bits.append(f"json_bytes={int(json_bytes)}")
        for cache in _CACHE_NAMES:
            hits = int(ctx.get(f"{cache}_hit") or 0)
            lookups = hits + int(ctx.get(f"{cache}_miss") or 0)
            if lookups:
                phase_bits.append(f"{cache}={hits}/{lookups}")
        http_by_kind = ctx.get("http_by_kind")
        if isinstance(http_by_kind, dict) and http_by_kind:
            kind_bits = ",".join(f"{k}={v}" for k, v in sorted(http_by_kind.items()))
            phase_bits.append(f"http_by_kind={kind_bits}")
        phase_suffix = (" " + " ".join(phase_bits)) if phase_bits else ""
        g.log(
            "Menu perf: action=%s catalog=%s ms=%.0f path=%s rows=%d complete=%d/%d (%.0f%%)%s"
            % (action, cat, elapsed_ms, path_name, row_count, complete, total, pct, phase_suffix),
            "info",
        )


def note_phase_ms(ctx: dict[str, Any], key: str, started: float) -> None:
    if not isinstance(ctx, dict):
        return
    ctx[key] = round((time.time() - started) * 1000.0, 1)


def note_paint_rows(
    ctx: dict[str, Any],
    rows: list[dict] | None,
    *,
    profile: str = "browse",
    default_catalog: str = "",
) -> None:
    if not isinstance(ctx, dict):
        return
    complete, total = paint_complete_stats(rows, profile=profile, default_catalog=default_catalog)
    ctx["complete"] = complete
    ctx["total"] = total
    ctx["row_count"] = total
