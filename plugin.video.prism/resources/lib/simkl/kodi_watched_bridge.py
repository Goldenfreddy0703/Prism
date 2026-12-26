"""Sync Kodi Mark as Watched / Mark as Unwatched on Prism plugin URLs into simklSync.db.

Only reacts to explicit playCount toggles on episode and movie rows.
Playback progress, resume (lastPlayed), and Simkl scrobble completion are ignored.
"""
from __future__ import annotations

import json
import time
from urllib.parse import parse_qsl, unquote, urlencode, urlparse, quote

import xbmc

from resources.lib.common import tools
from resources.lib.modules.globals import g
from resources.lib.simkl.ids import (
    encode_action_args,
    is_synthetic_episode_id,
    normalize_action_args,
    parse_stored_action_args,
    show_id_for_episode_action,
    split_synthetic_episode_id,
)
from resources.lib.simkl.library_status import _library_info
from resources.lib.simkl.watch_toggle import apply_mark_unwatched, apply_mark_watched

_PRISM_URL_MARKER = "plugin.video.prism"
_ROW_SNAPSHOT_KEY = "kodi_watched_bridge.row_snapshot"
_SNAPSHOT_READY_KEY = "kodi_watched_bridge.snapshot_ready"
_SYNC_DEBOUNCE_KEY = "kodi_watched_bridge.sync_debounce"
_DEBOUNCE_SECONDS = 2.0
_POLL_INTERVAL_SECONDS = 2.0
_LAST_SCAN_KEY = "kodi_watched_bridge.last_scan"
_PRISM_PLAYBACK_ACTIVE_KEY = "kodi_watched_bridge.prism_playback_active"
_SUPPRESS_UNTIL_KEY = "kodi_watched_bridge.suppress_until"
_POST_PLAYBACK_SUPPRESS_SECONDS = 15.0
_BRIDGE_ITEM_MEDIATYPES = frozenset({"movie", "episode"})


def bridge_enabled() -> bool:
    return g.get_bool_setting("general.kodiWatchedBridge", True)


def publish_context_menu_properties() -> None:
    """Home properties context.prism reads: folder Mark as watched, and Simkl or Watchlist Manager."""
    for prop, on in (
        ("prism.kodiWatchedBridge", bridge_enabled()),
        ("prism.localWatchlist", not g.get_setting("simkl.auth")),
    ):
        xbmc.executebuiltin(f"SetProperty({prop},true,home)" if on else f"ClearProperty({prop},home)")


def set_prism_playback_active(active: bool) -> None:
    """Mark Prism-controlled playback so the bridge ignores transient MyVideos updates."""
    if active:
        g.set_runtime_setting(_PRISM_PLAYBACK_ACTIVE_KEY, True)
        g.set_runtime_setting(_SUPPRESS_UNTIL_KEY, 0)
    else:
        g.clear_runtime_setting(_PRISM_PLAYBACK_ACTIVE_KEY)


def arm_post_playback_suppression(seconds: float = _POST_PLAYBACK_SUPPRESS_SECONDS) -> None:
    """Ignore bridge scans briefly after playback ends (Kodi may bump playcount on stop)."""
    if seconds <= 0:
        return
    g.set_runtime_setting(_SUPPRESS_UNTIL_KEY, time.time() + float(seconds))


def bridge_suppressed() -> bool:
    """True while playback is active or in the post-playback cooldown window."""
    if g.get_bool_runtime_setting(_PRISM_PLAYBACK_ACTIVE_KEY, False):
        return True
    try:
        if xbmc.getCondVisibility("Player.Playing | Player.Paused"):
            return True
    except Exception:
        pass
    suppress_until = float(g.get_float_runtime_setting(_SUPPRESS_UNTIL_KEY, 0) or 0)
    return time.time() < suppress_until


def scan_kodi_watched_bridge(*, force: bool = False, trigger: str = "poll") -> None:
    """Detect Kodi/Prism watched mismatches on Prism plugin URLs and sync."""
    scan_started = time.time()
    if not bridge_enabled():
        return
    from resources.lib.database.session import simkl_database_rebuilding

    if simkl_database_rebuilding():
        return
    suppressed = bridge_suppressed()
    g.clear_runtime_setting("kodi_watched_bridge.pending_first_sight")
    if not force:
        last_scan = float(g.get_float_runtime_setting(_LAST_SCAN_KEY, 0) or 0)
        if time.time() - last_scan < _POLL_INTERVAL_SECONDS:
            return
        if suppressed:
            return
    g.set_runtime_setting(_LAST_SCAN_KEY, time.time())

    try:
        rows = _fetch_prism_file_rows()
    except Exception as exc:
        if "locked" not in str(exc).lower():
            g.log_stacktrace()
        return

    snapshot = _load_row_snapshot()
    sync_debounce = _load_sync_debounce_cache()
    snapshot_ready = g.get_bool_runtime_setting(_SNAPSHOT_READY_KEY, False)
    now = time.time()
    queued = 0
    seen_ids: set[str] = set()

    for row in rows:
        id_file = str(row.get("idFile") or row.get("idfile") or "")
        if not id_file:
            continue
        seen_ids.add(id_file)

        filename = (row.get("strFilename") or row.get("strfilename") or "").strip()
        play_count = _normalize_play_count(row.get("playCount") if "playCount" in row else row.get("playcount"))
        last_played = _normalize_last_played(row.get("lastPlayed") if "lastPlayed" in row else row.get("lastplayed"))

        url = _row_plugin_url(row)
        action_args = action_args_from_prism_url(url)
        if not action_args:
            continue
        action_args = _resolve_bridge_action_args(action_args)
        if not action_args:
            continue
        mediatype = (action_args.get("mediatype") or "").lower()
        if mediatype not in _BRIDGE_ITEM_MEDIATYPES:
            continue

        prev_state = snapshot.get(id_file)
        row_state = _row_state_tuple(play_count, mediatype)

        if prev_state is None:
            snapshot[id_file] = _snapshot_entry(filename, play_count, last_played)
            # Kodi's first "Mark as watched" on an item creates its files row with playCount=1.
            # Rows from playback are covered by `suppressed`; the startup scan (not ready) stays baseline-only.
            if not snapshot_ready or suppressed:
                continue
            if play_count > 0:
                prev_state = {"play_count": 0}
            elif last_played is None and _added_recently(row):
                # Native "Mark as unwatched" on an item Kodi never stored (e.g. watched via
                # Simkl Manager) creates a fresh row with playCount/lastPlayed NULL. Playback rows
                # carry a lastPlayed resume stamp, so they never match here.
                prev_state = {"play_count": 1}
            else:
                continue
        elif _snapshot_tuple(prev_state, mediatype) == row_state:
            continue
        else:
            snapshot[id_file] = _snapshot_entry(filename, play_count, last_played)

        if suppressed:
            continue

        kodi_watched = _kodi_row_is_watched(play_count, mediatype)
        prism_watched = _prism_is_watched_lite(action_args)
        if kodi_watched == prism_watched:
            continue

        debounce_key = f"{id_file}:{int(kodi_watched)}"
        if sync_debounce.get(debounce_key, 0) > now - _DEBOUNCE_SECONDS:
            continue

        queue_kodi_watched_sync(action_args, watched=kodi_watched, id_file=id_file)
        sync_debounce[debounce_key] = now
        queued += 1

    for stale_id in set(snapshot) - seen_ids:
        snapshot.pop(stale_id, None)

    _save_row_snapshot(snapshot)
    _save_sync_debounce_cache(sync_debounce)
    if not snapshot_ready:
        g.set_runtime_setting(_SNAPSHOT_READY_KEY, True)
    if queued:
        g.log(f"Kodi watched bridge: queued {queued} sync(s)", "info")


def _normalize_play_count(raw) -> int:
    if raw is None:
        return 0
    try:
        return max(0, int(raw))
    except (TypeError, ValueError):
        return 0


def _added_recently(row: dict, max_age_sec: float = 60.0) -> bool:
    """True when Kodi created this files row within the last minute (dateAdded is local time)."""
    import datetime

    raw = str(row.get("dateAdded") or row.get("dateadded") or "").strip()
    try:
        added = datetime.datetime.strptime(raw[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return False
    return abs((datetime.datetime.now() - added).total_seconds()) <= max_age_sec


def _normalize_last_played(raw) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip()
    return text or None


def _row_state_tuple(play_count: int, mediatype: str | None = None) -> tuple[int, ...]:
    """Bridge items track playCount only — lastPlayed/resume must not trigger sync."""
    del mediatype
    return (play_count,)


def _snapshot_entry(filename: str, play_count: int, last_played: str | None) -> dict:
    return {
        "str_filename": filename,
        "play_count": play_count,
        "last_played": last_played,
    }


def _snapshot_tuple(entry: dict, mediatype: str | None = None) -> tuple[int, ...]:
    return _row_state_tuple(_normalize_play_count(entry.get("play_count")), mediatype)


def _kodi_row_is_watched(play_count: int, mediatype: str | None = None) -> bool:
    """Kodi Mark as Watched / Mark as Unwatched toggles playCount on bridge items."""
    del mediatype
    return play_count > 0


def _resolve_bridge_action_args(action_args: dict | None) -> dict | None:
    """Map synthetic milled episode ids to canonical Simkl episode ids for sync."""
    action_args = normalize_action_args(action_args)
    if not action_args:
        return None
    if (action_args.get("mediatype") or "").lower() != "episode":
        return action_args

    episode_id = action_args.get("simkl_id")
    if episode_id is None:
        return action_args
    try:
        episode_id = int(episode_id)
    except (TypeError, ValueError):
        return action_args

    show_id = action_args.get("simkl_show_id")
    season = action_args.get("season")
    episode = action_args.get("episode")
    if is_synthetic_episode_id(episode_id):
        split_show, split_season, split_episode = split_synthetic_episode_id(episode_id)
        show_id = int(show_id or split_show)
        season = int(season if season is not None else split_season)
        episode = int(episode if episode is not None else split_episode)
    elif show_id is None:
        show_id = show_id_for_episode_action(action_args)

    if show_id is None:
        return action_args

    from resources.lib.database.session import get_sync_database, simkl_database_rebuilding

    if simkl_database_rebuilding():
        return action_args

    db = get_sync_database()
    try:
        catalog = db.show_catalog(int(show_id))
    except Exception as exc:
        if "no such table" in str(exc).lower():
            return action_args
        raise
    ep_table = "episodes"
    row = None
    if season is not None and episode is not None and is_synthetic_episode_id(episode_id):
        row = db.fetchone(
            f"SELECT simkl_id FROM {ep_table} WHERE simkl_show_id = ? AND season = ? AND number = ? AND catalog = ?",
            (int(show_id), int(season), int(episode), catalog),
        )
    if not row:
        row = db.fetchone(
            f"SELECT simkl_id, simkl_show_id, season, number FROM {ep_table} WHERE simkl_id = ? AND catalog = ?",
            (episode_id, catalog),
        )

    resolved = dict(action_args)
    if show_id is not None:
        resolved["simkl_show_id"] = int(show_id)
    if season is not None:
        resolved["season"] = int(season)
    if episode is not None:
        resolved["episode"] = int(episode)
    if row and row.get("simkl_id") is not None:
        resolved["simkl_id"] = int(row["simkl_id"])
        if row.get("simkl_show_id") is not None:
            resolved["simkl_show_id"] = int(row["simkl_show_id"])
        if row.get("season") is not None:
            resolved["season"] = int(row["season"])
        if row.get("number") is not None:
            resolved["episode"] = int(row["number"])
    return normalize_action_args(resolved)


def _prism_is_watched_lite(action_args: dict) -> bool:
    """Lightweight watched lookup for bridge polling (avoids episode re-mill)."""
    from resources.lib.database.session import get_sync_database
    from resources.lib.simkl import watch_state

    mediatype = (action_args.get("mediatype") or "").lower()
    if mediatype == "episode":
        try:
            episode_id = int(action_args["simkl_id"]) if action_args.get("simkl_id") is not None else None
        except (TypeError, ValueError):
            episode_id = None
        show_id = action_args.get("simkl_show_id") or show_id_for_episode_action(action_args)
        info = dict(action_args)
        if episode_id is not None and is_synthetic_episode_id(episode_id):
            split_show, split_season, split_episode = split_synthetic_episode_id(episode_id)
            show_id = show_id or split_show
            info.setdefault("season", split_season)
            info.setdefault("episode", split_episode)
        return bool(
            watch_state.episode_watched(
                get_sync_database(),
                int(show_id) if show_id is not None else None,
                info,
                episode_id=episode_id,
            )
        )

    if mediatype == "movie":
        return watch_state.movie_watched(get_sync_database(), action_args.get("simkl_id"))

    try:
        item_information = tools.get_item_information(action_args)
    except Exception:
        return False
    if not item_information:
        return False
    return _prism_is_watched(item_information)


def _prism_is_watched(item_information: dict) -> bool:
    """Prism watch state for a resolved item, via ``simkl.watch_state``."""
    from resources.lib.database.session import get_sync_database
    from resources.lib.simkl.watch_state import stamp_menu_rows

    row = dict(item_information)
    row["info"] = dict(_library_info(item_information))
    stamp_menu_rows([row], get_sync_database())
    try:
        return int(row.get("play_count") or row["info"].get("playcount") or 0) > 0
    except (TypeError, ValueError):
        return False


def apply_pending_transition(action_args: dict, *, watched: bool, id_file: str | None = None) -> None:
    """Router entry: resolve item metadata and apply watched state."""
    # Kodi's native toggle reloads the folder itself; a Container.Refresh sent mid-reload is
    # dropped ("updating in progress"), so wait for Prism's listing call to exit (max ~15 s).
    # Container.IsUpdating stays false during plugin listings, so prism.py's flag is used instead.
    monitor = xbmc.Monitor()
    waited = False
    for _ in range(60):
        since = float(g.get_float_runtime_setting("prism.listing_since", 0) or 0)
        if not since or time.time() - since > 30 or monitor.waitForAbort(0.25):
            break
        waited = True
    if waited:
        monitor.waitForAbort(0.5)  # Kodi applies the returned items just after the plugin exits.
    _apply_transition(action_args, watched=watched, id_file=id_file)


def _apply_transition(action_args: dict, *, watched: bool, id_file: str | None = None) -> bool:
    action_args = _resolve_bridge_action_args(action_args) or action_args
    item_information = tools.get_item_information(action_args)
    if not item_information:
        return False
    info = item_information.get("info") if isinstance(item_information, dict) else None
    if not isinstance(info, dict) or info.get("simkl_id") is None:
        return False

    if watched:
        ok = apply_mark_watched(item_information, silent=False, refresh=True)
    else:
        ok = apply_mark_unwatched(item_information, silent=False, refresh=True)

    if ok and id_file:
        snapshot = _load_row_snapshot()
        filename = ""
        play_count = 1 if watched else 0
        last_played = None
        try:
            for row in _fetch_prism_file_rows():
                if str(row.get("idFile") or row.get("idfile") or "") == str(id_file):
                    filename = (row.get("strFilename") or row.get("strfilename") or "").strip()
                    play_count = _normalize_play_count(
                        row.get("playCount") if "playCount" in row else row.get("playcount")
                    )
                    last_played = _normalize_last_played(
                        row.get("lastPlayed") if "lastPlayed" in row else row.get("lastplayed")
                    )
                    break
        except Exception:
            pass
        snapshot[str(id_file)] = _snapshot_entry(filename, play_count, last_played)
        _save_row_snapshot(snapshot)

    return ok


def action_args_from_prism_url(url: str | None) -> dict | None:
    if not url or _PRISM_URL_MARKER not in url:
        return None
    if not url.startswith("plugin://"):
        idx = url.find("plugin://")
        if idx >= 0:
            url = url[idx:]
        else:
            return None

    query = urlparse(url).query
    if not query:
        return None

    params = dict(parse_qsl(query, keep_blank_values=True))
    raw = params.get("action_args")
    if not raw:
        return None

    parsed = parse_stored_action_args(raw)
    if parsed:
        return parsed

    decoded = raw
    for _ in range(4):
        try:
            candidate = json.loads(unquote(decoded))
            if isinstance(candidate, dict):
                return normalize_action_args(candidate)
        except (ValueError, TypeError):
            pass
        next_decoded = unquote(decoded)
        if next_decoded == decoded:
            break
        decoded = next_decoded
    return None


def _fetch_prism_file_rows() -> list[dict]:
    with g.get_kodi_video_db_connection(max_lock_retries=5, read_only=True) as video_database:
        config = g.get_kodi_video_db_config()
        if config.get("type") == "mysql":
            try:
                return video_database.fetchall(
                    """
                    SELECT f.idFile, f.strFilename, f.playCount, f.lastPlayed, f.dateAdded, p.strPath
                    FROM files f
                    LEFT JOIN path p ON p.idPath = f.idPath
                    WHERE f.strFilename LIKE %s OR p.strPath LIKE %s
                    """,
                    (f"%{_PRISM_URL_MARKER}%", f"%{_PRISM_URL_MARKER}%"),
                )
            except Exception as exc:
                message = str(exc).lower()
                if "doesn't exist" in message or "no such table" in message:
                    g.log("Kodi watched bridge: video DB not ready (no files table yet)", "debug")
                    return []
                raise
        try:
            return video_database.fetchall(
                """
                SELECT f.idFile, f.strFilename, f.playCount, f.lastPlayed, f.dateAdded, p.strPath
                FROM files f
                LEFT JOIN path p ON p.idPath = f.idPath
                WHERE f.strFilename LIKE '%plugin.video.prism%'
                   OR p.strPath LIKE '%plugin://plugin.video.prism%'
                   OR f.strFilename LIKE 'plugin://plugin.video.prism%'
                """
            )
        except Exception as exc:
            message = str(exc).lower()
            if "no such table" in message and "files" in message:
                g.log("Kodi watched bridge: video DB not ready (no files table yet)", "debug")
                return []
            raise


def _row_plugin_url(row: dict) -> str | None:
    filename = (row.get("strFilename") or row.get("strfilename") or "").strip()
    path = (row.get("strPath") or row.get("strpath") or "").strip()
    if filename.startswith("plugin://"):
        return filename
    if path.startswith("plugin://"):
        return f"{path}{filename}" if filename else path
    if _PRISM_URL_MARKER in filename:
        return filename
    combined = f"{path}{filename}"
    return combined if _PRISM_URL_MARKER in combined else None


def _load_row_snapshot() -> dict[str, dict]:
    cached = g.get_runtime_setting(_ROW_SNAPSHOT_KEY, {})
    snapshot: dict[str, dict] = {}
    for key, value in (cached or {}).items():
        if isinstance(value, dict):
            snapshot[str(key)] = value
        else:
            snapshot[str(key)] = _snapshot_entry("", _normalize_play_count(value), None)
    return snapshot


def _save_row_snapshot(snapshot: dict[str, dict]) -> None:
    g.set_runtime_setting(_ROW_SNAPSHOT_KEY, snapshot)


def _load_sync_debounce_cache() -> dict[str, float]:
    cached = g.get_runtime_setting(_SYNC_DEBOUNCE_KEY, {})
    return cached if isinstance(cached, dict) else {}


def _save_sync_debounce_cache(snapshot: dict[str, float]) -> None:
    g.set_runtime_setting(_SYNC_DEBOUNCE_KEY, snapshot)


def queue_kodi_watched_sync(action_args: dict, *, watched: bool, id_file: str) -> None:
    """Run sync in plugin context (GUI-safe notifications and container refresh)."""
    args = {
        "action": "kodiWatchedSync",
        "action_args": encode_action_args(action_args),
        "watched": "1" if watched else "0",
        "kodi_id_file": str(id_file),
    }
    plugin_url = f'plugin://plugin.video.prism/?{urlencode(args, quote_via=quote)}'
    xbmc.executebuiltin(f'RunPlugin("{plugin_url}")')
