"""Background Simkl discover CDN warm (trending + DVD), throttled to 24h."""
from __future__ import annotations

from resources.lib.common.background_coordinator import (
    idle_ok_for_background_work,
    mark_throttle,
    throttle_elapsed,
)
from resources.lib.common.thread_pool import defer_background
from resources.lib.modules.globals import g

_THROTTLE_KEY = "discover.cdn_warm.last_run"
_WARM_INTERVAL_SEC = 86400.0


def _run_discover_cdn_warm() -> None:
    g.log("discover CDN warm task started", "debug")
    if not idle_ok_for_background_work():
        g.log("discover CDN warm deferred: foreground busy or playback", "debug")
        return
    if not throttle_elapsed(_THROTTLE_KEY, _WARM_INTERVAL_SEC):
        g.log("discover CDN warm skipped: within 24h throttle", "debug")
        return
    try:
        from resources.lib.discover.cdn_store import warm_cdn_trending_store

        warm_cdn_trending_store()
        mark_throttle(_THROTTLE_KEY)
    except Exception:
        g.log_stacktrace()


def maybe_warm_discover_cdn() -> None:
    """Schedule trending + DVD CDN ingest when idle (no-op if throttled)."""
    defer_background(_run_discover_cdn_warm, name="prism-discover-cdn-warm")
