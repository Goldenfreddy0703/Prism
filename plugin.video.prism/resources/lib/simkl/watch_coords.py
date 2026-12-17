"""Map menu/Simkl item info to local sync DB season + episode coordinates (anime TVDB buckets)."""
from __future__ import annotations

from typing import Any


def resolve_db_episode_coords(db, show_id: int, info: dict[str, Any]) -> tuple[int, int] | None:
    """Return (season, number) columns in unified ``episodes`` for this item (catalog from show)."""
    if not info:
        return None
    try:
        show_id = int(show_id)
    except (TypeError, ValueError):
        return None

    from resources.lib.database.simkl_sync.serial_sync import serial_profile_scope
    from resources.lib.simkl.ids import entity_simkl_id, is_synthetic_episode_id, split_synthetic_episode_id

    catalog = db.show_catalog(show_id) or "tv"
    profile = "anime" if catalog == "anime" else "tv"

    with serial_profile_scope(db, profile):
        ep_table = db._st().episode
        mediatype = (info.get("mediatype") or "").lower()
        ep_id = entity_simkl_id(info) if mediatype == "episode" else None
        if ep_id is not None:
            try:
                ep_id = int(ep_id)
            except (TypeError, ValueError):
                ep_id = None
        if ep_id is not None and is_synthetic_episode_id(ep_id):
            sid, season, number = split_synthetic_episode_id(ep_id)
            if sid == show_id:
                row = db.fetchone(
                    f"SELECT season, number FROM {ep_table} WHERE simkl_show_id=? AND season=? AND number=?",
                    (show_id, int(season), int(number)),
                )
                if row:
                    return int(row["season"]), int(row["number"])
        elif ep_id is not None:
            row = db.fetchone(
                f"SELECT season, number FROM {ep_table} WHERE simkl_show_id=? AND simkl_id=?",
                (show_id, ep_id),
            )
            if row:
                return int(row["season"]), int(row["number"])

        season_raw = info.get("season")
        ep_raw = info.get("episode") if info.get("episode") is not None else info.get("number")
        if season_raw is not None and ep_raw is not None:
            season, number = int(season_raw), int(ep_raw)
            row = db.fetchone(
                f"SELECT season, number FROM {ep_table} WHERE simkl_show_id=? AND season=? AND number=?",
                (show_id, season, number),
            )
            if row:
                return int(row["season"]), int(row["number"])

        if catalog == "anime":
            tvdb_season = info.get("tvdb_season")
            tvdb_episode = info.get("tvdb_episode")
            if tvdb_season is not None:
                menu_season = 1 if int(tvdb_season) == 0 else int(tvdb_season)
                ep_num = tvdb_episode if tvdb_episode is not None else ep_raw
                if ep_num is not None:
                    row = db.fetchone(
                        f"""
                        SELECT season, number FROM {ep_table}
                        WHERE simkl_show_id=? AND season=? AND number=?
                        """,
                        (show_id, menu_season, int(ep_num)),
                    )
                    if row:
                        return int(row["season"]), int(row["number"])

    return None


def _anime_cour_watch_bucket(info: dict[str, Any]) -> tuple[int, int] | None:
    """Simkl cour season + episode number (synthetic watch rows / list merge)."""
    from resources.lib.simkl.payloads import _anime_scrobble_episode_number, _is_anime

    if not _is_anime(info):
        return None
    try:
        cour_ep = int(_anime_scrobble_episode_number(info))
    except (TypeError, ValueError):
        return None
    menu_season = info.get("menu_season")
    if menu_season is None:
        tvdb_season = info.get("tvdb_season")
        if tvdb_season is not None:
            menu_season = 1 if int(tvdb_season) == 0 else int(tvdb_season)
    if menu_season is None:
        raw_season = info.get("anime_season")
        if raw_season is None:
            raw_season = info.get("season")
        if raw_season is None:
            return None
        menu_season = raw_season
    try:
        return int(menu_season), cour_ep
    except (TypeError, ValueError):
        return None


def _episode_row_coords_by_simkl_id(
    db, show_id: int, info: dict[str, Any]
) -> tuple[int, int] | None:
    """Menu/milled episode row in ``episodes`` (entity simkl id), not display S/E."""
    from resources.lib.database.simkl_sync.serial_sync import serial_profile_scope
    from resources.lib.simkl.ids import entity_simkl_id

    try:
        show_id = int(show_id)
    except (TypeError, ValueError):
        return None
    ep_id = entity_simkl_id(info)
    if ep_id is None:
        raw = info.get("simkl_id")
        if raw is not None:
            try:
                ep_id = int(raw)
            except (TypeError, ValueError):
                ep_id = None
    if ep_id is None:
        return None

    catalog = db.show_catalog(show_id) or "tv"
    profile = "anime" if catalog == "anime" else "tv"
    with serial_profile_scope(db, profile):
        ep_table = db._st().episode
        row = db.fetchone(
            f"SELECT season, number FROM {ep_table} WHERE simkl_show_id=? AND simkl_id=?",
            (show_id, int(ep_id)),
        )
        if row and row.get("season") is not None and row.get("number") is not None:
            return int(row["season"]), int(row["number"])
    return None


def resolve_episode_mark_targets(
    db, show_id: int, info: dict[str, Any]
) -> list[tuple[int, int]]:
    """Local DB (season, number) rows to update when toggling episode watch (anime: menu + cour)."""
    targets: list[tuple[int, int]] = []
    seen: set[tuple[int, int]] = set()

    def add(season: int, number: int) -> None:
        key = (int(season), int(number))
        if key in seen:
            return
        seen.add(key)
        targets.append(key)

    catalog = db.show_catalog(show_id) or "tv"

    menu_coords = _episode_row_coords_by_simkl_id(db, show_id, info)
    if menu_coords:
        add(*menu_coords)

    if catalog == "anime":
        cour = _anime_cour_watch_bucket(info)
        if cour:
            add(*cour)

    if not targets:
        primary = resolve_db_episode_coords(db, show_id, info)
        if primary:
            add(*primary)
    return targets


def resolve_db_season_number(db, show_id: int, info: dict[str, Any]) -> int | None:
    """Season bucket for mark-season-watched (menu / TVDB season for anime)."""
    if not info:
        return None
    try:
        show_id = int(show_id)
    except (TypeError, ValueError):
        return None

    from resources.lib.simkl.ids import season_row_id_from_info, split_synthetic_season_id, is_synthetic_season_id

    # Anime season rows keep the storage (TVDB) bucket on ``menu_season`` and the
    # display (Simkl cour) number on ``season`` — writes must target the storage bucket.
    candidate = None
    for raw in (info.get("menu_season"), info.get("season")):
        if raw is None:
            continue
        try:
            candidate = int(raw)
            break
        except (TypeError, ValueError):
            continue

    if candidate is None:
        row_id = season_row_id_from_info(info)
        if row_id is not None and is_synthetic_season_id(row_id):
            _, candidate = split_synthetic_season_id(int(row_id))

    if candidate is None and (db.show_catalog(show_id) or "tv") == "anime":
        tvdb_season = info.get("tvdb_season")
        if tvdb_season is not None:
            candidate = 1 if int(tvdb_season) == 0 else int(tvdb_season)

    if candidate is None:
        return None
    return int(candidate)
