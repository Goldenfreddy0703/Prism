from __future__ import annotations

import os
import sys

from resources.lib.modules import router
from resources.lib.modules.globals import g
from resources.lib.modules.prismMonitor import ONWAKE_NETWORK_UP_DELAY
from resources.lib.modules.timeLogger import TimeLogger


def _sleeping_retry_handler():
    sleeping = False

    if g.PLATFORM == "android":
        attempts = 0
        while (
            attempts <= ONWAKE_NETWORK_UP_DELAY
            and (sleeping := g.get_bool_runtime_setting("system.sleeping", False))
            and not g.wait_for_abort(1)
        ):
            attempts += 1
        if sleeping and not g.abort_requested():
            g.log(
                f"Ignoring {g.REQUEST_PARAMS.get('action', '')} plugin action as system is supposed to be \"sleeping\"",
                "info",
            )

    return not sleeping


def _release_plugin_threads() -> None:
    """Release thread pools after plugin exit; avoid tearing down sync workers on normal menu browse."""
    try:
        from resources.lib.common.thread_pool import (
            plugin_action_allows_threads,
            release_global_executors,
            stop_sync_db_pools,
        )

        action = (g.REQUEST_PARAMS or {}).get("action")
        heavy = plugin_action_allows_threads(action)
        release_global_executors(wait=heavy, cancel_futures=heavy)
        stop_sync_db_pools()
    except Exception:
        g.log_stacktrace()


def _configure_invoker_thread_pool(action: str | None) -> None:
    """Seren-like browse uses default pools; background RunPlugin uses inline pool when not scraping."""
    from resources.lib.common.thread_pool import (
        enter_prism_plugin_mode,
        exit_prism_plugin_mode,
        plugin_action_allows_threads,
    )

    if plugin_action_allows_threads(action):
        exit_prism_plugin_mode()
        return
    if int(getattr(g, "PLUGIN_HANDLE", 0) or 0) > 0:
        exit_prism_plugin_mode()
        return
    enter_prism_plugin_mode()
    g.set_runtime_setting("prism.inline_pool", True)


def _profiled_dispatch() -> None:
    """Dev only (env PRISM_PROFILE=1): cProfile one plugin call into special://temp/prism_<action>.prof."""
    import cProfile

    import xbmcvfs

    action = (g.REQUEST_PARAMS or {}).get("action") or "home"
    out = xbmcvfs.translatePath(f"special://temp/prism_{action}.prof")
    profiler = cProfile.Profile()
    try:
        profiler.runcall(router.dispatch, g.REQUEST_PARAMS)
    finally:
        profiler.dump_stats(out)
        g.log(f"Profile written: {out}", "info")


LISTING_SINCE_KEY = "prism.listing_since"


def prism_endpoint():
    plugin_slot_token = None
    listing = False
    try:
        try:
            from resources.lib.common.plugin_invoker_gate import (
                acquire_prism_plugin_slot,
                release_prism_plugin_slot,
                should_hold_plugin_slot_from_argv,
            )

            if should_hold_plugin_slot_from_argv():
                plugin_slot_token = acquire_prism_plugin_slot()

            g.init_globals(sys.argv)
            _configure_invoker_thread_pool((g.REQUEST_PARAMS or {}).get("action"))
            listing = int(getattr(g, "PLUGIN_HANDLE", 0) or 0) > 0
            if listing:
                # Kodi drops Container.Refresh while a folder loads; RunPlugin jobs wait on this.
                import time

                g.set_runtime_setting(LISTING_SINCE_KEY, time.time())

            if _sleeping_retry_handler() and not g.abort_requested():
                from resources.lib.modules.widget_loader import WidgetLoadGate

                with WidgetLoadGate(), TimeLogger(f"{g.REQUEST_PARAMS.get('action', '')}"):
                    if os.environ.get("PRISM_PROFILE"):
                        _profiled_dispatch()
                    else:
                        router.dispatch(g.REQUEST_PARAMS)

        except Exception:
            g.cancel_directory()
            raise

        finally:
            if plugin_slot_token:
                from resources.lib.common.plugin_invoker_gate import release_prism_plugin_slot

                release_prism_plugin_slot(plugin_slot_token)
            _release_plugin_threads()
            g.clear_runtime_setting("prism.inline_pool")
            if listing:
                g.clear_runtime_setting(LISTING_SINCE_KEY)
            try:
                from resources.lib.common.thread_pool import log_alive_threads

                log_alive_threads(f"Plugin {(g.REQUEST_PARAMS or {}).get('action', '')}")
            except Exception:
                pass
            g.deinit()
    finally:
        from resources.lib.common.thread_pool import exit_prism_plugin_mode

        exit_prism_plugin_mode()


if __name__ == "__main__":  # pragma: no cover
    prism_endpoint()
