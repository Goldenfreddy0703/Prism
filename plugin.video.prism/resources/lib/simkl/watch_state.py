"""Prism watched-indicator resolver — the ONE place that decides watch state.

Rule (do not re-implement it anywhere else):

* **Episode** is watched when its ``episodes.watched`` flag is set.
* **Season** (a folder of episodes) is complete when every aired, regular episode in that
  folder is watched. Specials (season 0) are their own folder.
* **Show / anime** is complete when every season folder is complete — i.e. every aired,
  regular episode is watched. While a show's episode catalog is not fully milled the
  Simkl summary on the ``shows`` row (``watched_episodes_count`` / ``total - not_aired``)
  stands in for the episode rows.
* **Movie** is watched when ``movies.watched`` is set, or its Simkl status is
  ``completed`` (unless the user cleared its history).

Season folders: a season row normally owns the episode rows with the same ``season``
number. Anime season rows can be keyed by a display season that differs from the
storage (TVDB) season of their episodes, so season rows without episodes absorb the
storage seasons that have no row of their own (see :func:`folder_progress`). Season rows
with nothing to absorb are orphans (:func:`orphan_season_numbers`).

:func:`stamp_row` / :func:`stamp_menu_rows` are the only writers of ``play_count``,
``info.playcount``, ``episode_count``, ``watched_episodes``, ``unwatched_episodes`` and
``watched_progress`` on menu rows. ``globals.add_directory_item`` only copies those
fields into Kodi ListItem properties.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

from resources.lib.modules.globals import g
from resources.lib.simkl.catalog import is_anime_info as _is_anime_info


@dataclass(frozen=True)
class Progress:
    """Aired / watched episode counts for a season folder or a whole show."""

    aired: int = 0
    watched: int = 0

    @property
    def unwatched(self) -> int:
        return max(0, self.aired - self.watched)

    @property
    def complete(self) -> bool:
        return self.aired > 0 and self.watched >= self.aired

    @property
    def percent(self) -> int:
        if self.aired <= 0 or self.watched <= 0:
            return 0
        return max(1, min(100, int((float(self.watched) / float(self.aired)) * 100)))

    def __add__(self, other: "Progress") -> "Progress":
        return Progress(self.aired + other.aired, self.watched + other.watched)


EMPTY = Progress()


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------


def _db(db=None):
    if db is not None:
        return db
    from resources.lib.database.session import get_sync_database

    return get_sync_database()


def _int(value, default: int | None = None) -> int | None:
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _ids_sql(ids: Iterable[int]) -> str:
    return ",".join(str(int(i)) for i in ids)


def _aired_case(cutoff: str, *, watched: bool = False) -> str:
    watched_clause = "COALESCE(watched, 0) > 0 AND " if watched else ""
    return (
        f"CASE WHEN {watched_clause}(air_date IS NULL OR Datetime(air_date) < Datetime('{cutoff}')) "
        "THEN 1 ELSE 0 END"
    )


def _info(row: dict) -> dict:
    info = row.get("info")
    if not isinstance(info, dict):
        info = {}
        row["info"] = info
    return info


# ---------------------------------------------------------------------------
# episode folders (seasons)
# ---------------------------------------------------------------------------


def episode_folder_stats(db, show_ids: Iterable[int]) -> dict[int, dict[int, Progress]]:
    """Aired/watched episode counts per (show, storage season) from the episode rows."""
    ids = sorted({int(sid) for sid in show_ids if sid is not None})
    if not ids:
        return {}
    db = _db(db)
    cutoff = db._get_aired_cutoff()
    rows = db.fetchall(
        f"""
        SELECT simkl_show_id, season,
               SUM({_aired_case(cutoff)}) AS aired,
               SUM({_aired_case(cutoff, watched=True)}) AS watched
        FROM episodes
        WHERE simkl_show_id IN ({_ids_sql(ids)})
        GROUP BY simkl_show_id, season
        """
    ) or []
    out: dict[int, dict[int, Progress]] = {}
    for row in rows:
        sid = _int(row.get("simkl_show_id"))
        season = _int(row.get("season"))
        if sid is None or season is None:
            continue
        out.setdefault(sid, {})[season] = Progress(_int(row.get("aired"), 0), _int(row.get("watched"), 0))
    return out


def season_row_numbers(db, show_ids: Iterable[int]) -> dict[int, set[int]]:
    """Season numbers that have a ``seasons`` row, per show."""
    ids = sorted({int(sid) for sid in show_ids if sid is not None})
    if not ids:
        return {}
    rows = _db(db).fetchall(
        f"SELECT simkl_show_id, season FROM seasons WHERE simkl_show_id IN ({_ids_sql(ids)})"
    ) or []
    out: dict[int, set[int]] = {}
    for row in rows:
        sid = _int(row.get("simkl_show_id"))
        season = _int(row.get("season"))
        if sid is not None and season is not None:
            out.setdefault(sid, set()).add(season)
    return out


def folder_storage_map(row_seasons: Iterable[int], storage_seasons: Iterable[int]) -> dict[int, list[int]]:
    """Which storage seasons (``episodes.season``) belong to each season row (menu folder).

    * A row whose season has episode rows owns them.
    * Rows without episodes absorb the storage seasons that have no row of their own
      (anime display season vs TVDB storage season): one such row takes all of them,
      equal counts pair up in order, otherwise the first row takes the remainder.
    * Season 0 (specials) only ever maps to storage season 0.
    """
    rows = sorted({int(s) for s in row_seasons if s is not None})
    stored = sorted({int(s) for s in storage_seasons if s is not None})
    mapping: dict[int, list[int]] = {}
    unmatched_rows: list[int] = []
    for season in rows:
        if season in stored:
            mapping[season] = [season]
        elif season == 0:
            mapping[season] = []
        else:
            unmatched_rows.append(season)
    leftover = [s for s in stored if s > 0 and s not in rows]
    for row_season in unmatched_rows:
        mapping[row_season] = []
    if unmatched_rows and leftover:
        if len(unmatched_rows) == len(leftover):
            for row_season, storage_season in zip(unmatched_rows, leftover):
                mapping[row_season] = [storage_season]
        else:
            mapping[unmatched_rows[0]] = list(leftover)
    return mapping


def folder_progress(row_seasons: Iterable[int], storage: dict[int, Progress]) -> dict[int, Progress]:
    """Progress per season row, using :func:`folder_storage_map`."""
    folders: dict[int, Progress] = {}
    for folder, storage_seasons in folder_storage_map(row_seasons, storage.keys()).items():
        total = EMPTY
        for storage_season in storage_seasons:
            total = total + storage.get(storage_season, EMPTY)
        folders[folder] = total
    return folders


def _regular_total(storage: dict[int, Progress]) -> Progress:
    total = EMPTY
    for season, progress in storage.items():
        if season > 0:
            total = total + progress
    return total


def is_anime_show(db, show_id: int) -> bool:
    try:
        return (_db(db).show_catalog(int(show_id)) or "tv") == "anime"
    except Exception:
        return False


def show_folder_progress(
    db,
    show_id: int,
    folder_seasons: Iterable[int],
    storage: dict[int, Progress] | None = None,
    *,
    anime: bool | None = None,
) -> dict[int, Progress]:
    """Progress for the season folders a menu is showing for one show.

    * TV: a folder is exactly its own season's episodes (no absorption).
    * Anime: one Simkl anime entry is one regular folder (display season from the Simkl
      season field → title regex → TVDB) plus Specials (0). When the menu shows a single
      regular folder it owns every regular episode, whatever TVDB season it is stored
      under. Legacy storage-keyed lists with several regular rows use
      :func:`folder_storage_map`.
    """
    db = _db(db)
    show_id = int(show_id)
    if storage is None:
        storage = episode_folder_stats(db, [show_id]).get(show_id, {})
    folders = sorted({int(s) for s in folder_seasons if s is not None})
    if anime is None:
        anime = is_anime_show(db, show_id)
    if not anime:
        return {season: storage.get(season, EMPTY) for season in folders}
    regular = [s for s in folders if s > 0]
    out: dict[int, Progress] = {}
    if 0 in folders:
        out[0] = storage.get(0, EMPTY)
    if len(regular) == 1:
        out[regular[0]] = _regular_total(storage)
    elif regular:
        db_rows = season_row_numbers(db, [show_id]).get(show_id, set())
        mapped = folder_progress(set(regular) | {s for s in db_rows if s > 0}, storage)
        for season in regular:
            out[season] = mapped.get(season, EMPTY)
    return out


def storage_seasons_for_folder(db, show_id: int, folder: int, *, whole_folder: bool = True) -> list[int]:
    """Storage seasons whose episodes belong to one season folder (mark-season writes).

    TV: the folder itself. Anime specials: 0. Anime regular folder: every regular storage
    season (``whole_folder``), or — for a storage-keyed row (``menu_season`` known) — the
    :func:`folder_storage_map` match.
    """
    db = _db(db)
    show_id = int(show_id)
    folder = int(folder)
    if folder == 0 or not is_anime_show(db, show_id):
        return [folder]
    storage = episode_folder_stats(db, [show_id]).get(show_id, {})
    if not whole_folder and folder in storage:
        # Storage-keyed season row (legacy DB-path list): only its own episodes.
        return [folder]
    return sorted(s for s in storage if s > 0) or [folder]


def orphan_season_numbers(row_seasons: Iterable[int], storage: dict[int, Progress]) -> list[int]:
    """Regular season rows that own no episodes and have no unowned storage season to absorb."""
    rows = {int(s) for s in row_seasons if s is not None}
    leftover = [s for s in storage if s > 0 and s not in rows]
    if leftover:
        return []
    has_regular_episodes = any(s > 0 for s in storage)
    if not has_regular_episodes:
        return []
    return sorted(s for s in rows if s > 0 and s not in storage)


# ---------------------------------------------------------------------------
# shows
# ---------------------------------------------------------------------------


def show_states(db, show_ids: Iterable[int]) -> dict[int, Progress]:
    """Show progress: episode rows when the catalog is complete, else the Simkl summary."""
    ids = sorted({int(sid) for sid in show_ids if sid is not None})
    if not ids:
        return {}
    db = _db(db)
    cutoff = db._get_aired_cutoff()
    show_rows = db.fetchall(
        f"SELECT simkl_id, episode_count, watched_episodes FROM shows WHERE simkl_id IN ({_ids_sql(ids)})"
    ) or []
    ep_rows = db.fetchall(
        f"""
        SELECT simkl_show_id,
               SUM({_aired_case(cutoff)}) AS aired,
               SUM({_aired_case(cutoff, watched=True)}) AS watched
        FROM episodes
        WHERE simkl_show_id IN ({_ids_sql(ids)}) AND season > 0
        GROUP BY simkl_show_id
        """
    ) or []
    ep_totals = {
        int(row["simkl_show_id"]): (_int(row.get("aired"), 0), _int(row.get("watched"), 0))
        for row in ep_rows
        if row.get("simkl_show_id") is not None
    }
    out: dict[int, Progress] = {}
    for row in show_rows:
        sid = _int(row.get("simkl_id"))
        if sid is None:
            continue
        summary_aired = _int(row.get("episode_count"), 0)
        summary_watched = _int(row.get("watched_episodes"), 0)
        ep_aired, ep_watched = ep_totals.get(sid, (0, 0))
        if ep_aired > 0 and (summary_aired <= 0 or ep_aired >= summary_aired):
            watched = ep_watched
            if watched == 0 and summary_watched > 0:
                # Catalog milled but Simkl's per-episode flags have not landed yet.
                watched = min(summary_watched, ep_aired)
            out[sid] = Progress(ep_aired, watched)
        elif summary_aired > 0:
            out[sid] = Progress(summary_aired, min(max(summary_watched, 0), summary_aired))
        else:
            out[sid] = EMPTY
    return out


# ---------------------------------------------------------------------------
# movies
# ---------------------------------------------------------------------------


def _movie_row_watched(row: dict) -> bool:
    watched = (_int(row.get("watched"), 0) or 0) > 0
    if (_int(row.get("history_cleared"), 0) or 0) > 0:
        return watched
    if str(row.get("simkl_status") or "").lower() == "completed":
        return True
    return watched


def movie_states(db, movie_ids: Iterable[int]) -> dict[int, bool]:
    ids = sorted({int(mid) for mid in movie_ids if mid is not None})
    if not ids:
        return {}
    rows = _db(db).fetchall(
        f"SELECT simkl_id, watched, simkl_status, history_cleared FROM movies WHERE simkl_id IN ({_ids_sql(ids)})"
    ) or []
    return {int(row["simkl_id"]): _movie_row_watched(row) for row in rows if row.get("simkl_id") is not None}


def movie_watched(db, simkl_id: int | None) -> bool:
    if simkl_id is None:
        return False
    return bool(movie_states(db, [int(simkl_id)]).get(int(simkl_id), False))


# ---------------------------------------------------------------------------
# episodes
# ---------------------------------------------------------------------------


def episode_states_by_id(db, episode_ids: Iterable[int]) -> dict[int, bool]:
    ids = sorted({int(eid) for eid in episode_ids if eid is not None})
    if not ids:
        return {}
    rows = _db(db).fetchall(
        f"SELECT simkl_id, watched FROM episodes WHERE simkl_id IN ({_ids_sql(ids)})"
    ) or []
    return {
        int(row["simkl_id"]): (_int(row.get("watched"), 0) or 0) > 0
        for row in rows
        if row.get("simkl_id") is not None
    }


def _anime_episode_info(info: dict[str, Any]) -> bool:
    """Explicit catalog wins: TV episode rows also carry ``anime_episode`` (=number)."""
    catalog = info.get("catalog")
    if catalog in ("tv", "movie"):
        return False
    return _is_anime_info(info)


def episode_watched(db, show_id: int | None, info: dict[str, Any] | None, *, episode_id: int | None = None) -> bool | None:
    """Watched flag of one episode, or ``None`` when the sync DB has no row for it.

    Lookup order: the episode's Simkl id, then the local coordinates the watch-toggle
    writes to (``watch_coords.resolve_episode_mark_targets`` — anime menu + cour rows).
    """
    db = _db(db)
    info = info if isinstance(info, dict) else {}
    if episode_id is None:
        episode_id = _int(info.get("simkl_id"))
    any_row = False
    if episode_id is not None:
        found = episode_states_by_id(db, [episode_id])
        if int(episode_id) in found:
            if found[int(episode_id)] or not _anime_episode_info(info):
                return found[int(episode_id)]
            # Anime: Simkl's watch flag may sit on the cour / menu-coordinate row rather
            # than the milled entity row — check those before calling it unwatched.
            any_row = True
    if show_id is None:
        return False if any_row else None
    from resources.lib.simkl.watch_coords import resolve_episode_mark_targets

    targets = resolve_episode_mark_targets(db, int(show_id), info)
    if not targets:
        return False if any_row else None
    for season, number in targets:
        row = db.fetchone(
            "SELECT watched FROM episodes WHERE simkl_show_id=? AND season=? AND number=?",
            (int(show_id), int(season), int(number)),
        )
        if row is None:
            continue
        any_row = True
        if (_int(row.get("watched"), 0) or 0) > 0:
            return True
    return False if any_row else None


def episode_play_count(db, show_id: int | None, info: dict[str, Any] | None, *, item: dict | None = None) -> int:
    """1 / 0 playcount for an episode (DB first, then whatever the row already carried)."""
    episode_id = _int((item or {}).get("simkl_id")) if isinstance(item, dict) else None
    watched = episode_watched(db, show_id, info, episode_id=episode_id)
    if watched is not None:
        return 1 if watched else 0
    for source in (item or {}, info or {}):
        raw = source.get("play_count") if "play_count" in source else source.get("playcount")
        if (_int(raw, 0) or 0) > 0:
            return 1
    return 0


# ---------------------------------------------------------------------------
# stamping menu rows
# ---------------------------------------------------------------------------


def stamp_played(row: dict, watched: bool) -> None:
    """Movie / episode checkmark."""
    info = _info(row)
    value = 1 if watched else 0
    row["play_count"] = value
    info["playcount"] = value


def stamp_progress(row: dict, progress: Progress) -> None:
    """Show / season counters + completion checkmark (always overwrites)."""
    info = _info(row)
    if progress.aired > 0:
        row["episode_count"] = progress.aired
        row["watched_episodes"] = progress.watched
        row["unwatched_episodes"] = progress.unwatched
        info["episode_count"] = progress.aired
        info["aired_episodes"] = progress.aired
        info["watched_episodes_count"] = progress.watched
        info["unwatched_episodes"] = progress.unwatched
    else:
        for key in ("watched_episodes", "unwatched_episodes"):
            row.pop(key, None)
        for key in ("watched_episodes_count", "unwatched_episodes"):
            info.pop(key, None)
    if progress.complete:
        row["play_count"] = 1
        info["playcount"] = 1
        row.pop("watched_progress", None)
    else:
        row["play_count"] = 0
        info["playcount"] = 0
        if 0 < progress.watched < progress.aired:
            row["watched_progress"] = progress.percent
        else:
            row.pop("watched_progress", None)
    info.pop("watch_counters_from_episodes", None)


def stamp_row(row: dict, state: Progress | bool | None) -> None:
    """Stamp one menu row from a resolved state (Progress for show/season, bool for movie/episode)."""
    if not isinstance(row, dict) or state is None:
        return
    if isinstance(state, Progress):
        stamp_progress(row, state)
    else:
        stamp_played(row, bool(state))


def row_kind(row: dict) -> str | None:
    """movie / episode / season / show for watch stamping (None for hubs, lists, people)."""
    if not isinstance(row, dict):
        return None
    info = row.get("info")
    if not isinstance(info, dict) or not info:
        return None
    mediatype = str(info.get("mediatype") or "").lower()
    if mediatype in ("movie", "movies"):
        return "movie"
    if mediatype == "episode":
        return "episode"
    if mediatype == "season":
        return "season"
    if mediatype in ("tvshow", "show"):
        return "show"
    if mediatype in ("list", "video", "set", "artist", "actor"):
        return None
    if row.get("season") is not None and mediatype in ("",):
        return "season"
    catalog = row.get("catalog") or info.get("catalog")
    if not mediatype and catalog in ("tv", "anime") and row.get("simkl_id") is not None:
        return "show"
    if not mediatype and catalog == "movie" and row.get("simkl_id") is not None:
        return "movie"
    return None


def _season_number(row: dict) -> int | None:
    """Storage season of a season row (``row.season`` / ``info.menu_season`` before display numbers)."""
    info = row.get("info") if isinstance(row.get("info"), dict) else {}
    for raw in (row.get("season"), info.get("menu_season"), info.get("season")):
        value = _int(raw)
        if value is not None:
            return value
    return None


def _row_show_id(row: dict) -> int | None:
    from resources.lib.simkl.ids import show_id_from_item

    try:
        sid = show_id_from_item(row)
    except (TypeError, ValueError):
        sid = None
    return int(sid) if sid is not None else None


def stamp_season_rows(
    db,
    show_id: int,
    rows: list[dict] | None,
    storage: dict[int, Progress] | None = None,
) -> list[dict] | None:
    """Stamp one show's season rows; the rows themselves are the menu folders."""
    if not rows:
        return rows
    db = _db(db)
    show_id = int(show_id)
    if storage is None:
        storage = episode_folder_stats(db, [show_id]).get(show_id, {})
    keyed = [(row, _season_number(row)) for row in rows if isinstance(row, dict)]
    folders = show_folder_progress(db, show_id, [s for _, s in keyed if s is not None], storage)
    for row, season in keyed:
        if season is None:
            continue
        state = folders.get(season)
        if state is None or (state.aired <= 0 and not storage):
            # Episode rows for this show are not milled yet: keep the row's metadata
            # episode total and show it as unwatched.
            info = _info(row)
            total = (
                _int(row.get("episode_count"), 0)
                or _int(info.get("episode_count"), 0)
                or _int(info.get("aired_episodes"), 0)
                or 0
            )
            state = Progress(total, 0)
        stamp_progress(row, state)
    return rows


def stamp_menu_rows(rows: list[dict] | None, db=None) -> list[dict] | None:
    """Resolve and stamp watch state on a page of menu rows in place (batched SQL)."""
    if not rows:
        return rows
    try:
        _stamp_menu_rows(rows, _db(db))
    except Exception:
        g.log_stacktrace()
    return rows


def _stamp_menu_rows(rows: list[dict], db) -> None:
    movies: list[dict] = []
    shows: list[dict] = []
    seasons: list[tuple[dict, int, int]] = []
    episodes: list[dict] = []
    for row in rows:
        kind = row_kind(row)
        if kind == "movie":
            movies.append(row)
        elif kind == "show":
            shows.append(row)
        elif kind == "season":
            sid = _row_show_id(row) or _int(row.get("simkl_id"))
            season = _season_number(row)
            if sid is not None and season is not None:
                seasons.append((row, int(sid), int(season)))
        elif kind == "episode":
            episodes.append(row)

    if movies:
        ids = [_int(r.get("simkl_id")) for r in movies]
        states = movie_states(db, [i for i in ids if i is not None])
        for row, mid in zip(movies, ids):
            if mid is not None:
                stamp_played(row, states.get(int(mid), False))

    if shows:
        ids = [_int(r.get("simkl_id")) for r in shows]
        states = show_states(db, [i for i in ids if i is not None])
        for row, sid in zip(shows, ids):
            if sid is None:
                continue
            state = states.get(int(sid))
            if state is None:
                # Not in the sync DB: never watched in Prism / Simkl — drop cached ticks.
                stamp_played(row, False)
            else:
                stamp_progress(row, state)

    if seasons:
        show_ids = {sid for _, sid, _ in seasons}
        storage = episode_folder_stats(db, show_ids)
        for sid in show_ids:
            # Folders = the season rows this menu is painting for the show.
            stamp_season_rows(
                db, sid, [row for row, s_id, _ in seasons if s_id == sid], storage.get(sid, {})
            )

    if episodes:
        ids = [_int(r.get("simkl_id")) for r in episodes]
        by_id = episode_states_by_id(db, [i for i in ids if i is not None])
        for row, eid in zip(episodes, ids):
            if eid is not None and int(eid) in by_id and (by_id[int(eid)] or not _anime_episode_info(_info(row))):
                stamp_played(row, by_id[int(eid)])
                continue
            watched = episode_watched(db, _row_show_id(row), _info(row), episode_id=eid)
            if watched is not None:
                stamp_played(row, watched)
