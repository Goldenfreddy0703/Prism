"""Franchise anime_part / tvdb_part from Simkl detail relations."""
from __future__ import annotations

from typing import Any

from resources.lib.database.simkl_sync.serial_access import decode_info_blob
from resources.lib.discover.normalize import _int_or_none

_NON_SERIES_TYPES = frozenset({"movie", "web", "tv special", "ova", "other", "music video", "special"})


def _relation_simkl_id(entry: dict[str, Any]) -> int | None:
    from resources.lib.simkl.related import _relation_entry_simkl_id

    return _relation_entry_simkl_id(entry)


def _parse_aired_sort_key(detail: dict[str, Any]) -> tuple[int, int]:
    raw = detail.get("first_aired") or detail.get("release_date") or detail.get("year")
    if isinstance(raw, str) and raw.strip():
        text = raw.strip()[:10]
        # datetime.strptime is not safe when many providers call it together.
        # The first scrape can leave the method as None for the rest of the session.
        if len(text) >= 10 and text[4] == "-" and text[7] == "-":
            try:
                year = int(text[0:4])
                month = int(text[5:7])
                day = int(text[8:10])
                if 1 <= month <= 12 and 1 <= day <= 31:
                    return (year, month * 100 + day)
            except ValueError:
                pass
        if len(text) >= 4 and text[:4].isdigit():
            try:
                return (int(text[:4]), 0)
            except ValueError:
                pass
    year = _int_or_none(detail.get("year"))
    if year is not None:
        return (int(year), 0)
    mal = detail.get("ids") if isinstance(detail.get("ids"), dict) else {}
    mal_id = _int_or_none(mal.get("mal") or mal.get("mal_id"))
    return (9999, mal_id or 0)


def _tvdb_id_from_detail(detail: dict[str, Any]) -> int | None:
    ids = detail.get("ids") if isinstance(detail.get("ids"), dict) else {}
    return _int_or_none(ids.get("tvdb") or ids.get("tvdb_id") or detail.get("tvdb_id"))


def _tvdb_menu_season_from_detail(detail: dict[str, Any]) -> int | None:
    mapped = detail.get("mapped_tvdb_seasons")
    if isinstance(mapped, list) and mapped:
        season = _int_or_none(mapped[0])
        if season is not None:
            return 1 if int(season) == 0 else int(season)
    season = _int_or_none(detail.get("tvdb_season"))
    if season is not None:
        return 1 if int(season) == 0 else int(season)
    return None


def _simkl_season_from_detail(detail: dict[str, Any], tvdb_menu: int | None) -> int | None:
    from resources.lib.anime.display_season import detail_resolve_source, resolve_kodi_anime_season

    season = _int_or_none(detail.get("season"))
    if detail.get("alt_titles") is not None or season is not None:
        resolve_src = detail_resolve_source(detail)
        resolved = resolve_kodi_anime_season(resolve_src, tvdb_menu_season=tvdb_menu)
        return int(resolved)
    if season is not None:
        return 1 if int(season) == 0 else int(season)
    return None


def _ensure_detail_for_simkl_id(simkl_id: int) -> dict[str, Any]:
    """Sticker-gated GET /anime/{id}; returns merged show info dict."""
    from resources.lib.anime.display_season import (
        SIMKL_DETAIL_META_FETCHED,
        anime_show_detail_from_meta,
        persist_anime_meta_detail_show,
    )
    from resources.lib.database.session import get_sync_database
    from resources.lib.database.simkl_sync.serial_access import fetch_show_row
    from resources.lib.simkl.enrich import _fetch_simkl_detail

    show_id = int(simkl_id)
    db = get_sync_database()
    row = fetch_show_row(db, "anime", show_id)
    show_info: dict[str, Any] = {}
    if row:
        import json

        blob = row.get("simkl_object")
        if isinstance(blob, str):
            try:
                blob = json.loads(blob)
            except (TypeError, ValueError):
                blob = {}
        if isinstance(blob, dict):
            show_info = blob.get("info") if isinstance(blob.get("info"), dict) else {}
        row_info = row.get("info")
        if isinstance(row_info, str):
            try:
                row_info = json.loads(row_info)
            except (TypeError, ValueError):
                row_info = {}
        if isinstance(row_info, dict):
            for key, value in row_info.items():
                if value is not None and show_info.get(key) is None:
                    show_info[key] = value

    show_info.setdefault("simkl_id", show_id)
    show_info.setdefault("catalog", "anime")

    need_fetch = not anime_show_detail_from_meta(show_info) or "relations" not in show_info
    if need_fetch:
        parent_item = {
            "simkl_id": show_id,
            "catalog": "anime",
            "simkl_object": {"info": dict(show_info)},
            "info": dict(show_info),
        }
        try:
            merged = _fetch_simkl_detail(parent_item, force=True)
        except Exception:
            merged = None
        if isinstance(merged, dict):
            fresh = (merged.get("simkl_object") or {}).get("info") or merged.get("info")
            if isinstance(fresh, dict):
                fresh[SIMKL_DETAIL_META_FETCHED] = True
                fresh.setdefault("relations", [])
                show_info = fresh
                persist_anime_meta_detail_show(show_id, show_info)

    return show_info


def _tvdb_franchise_sibling_ids_from_db(
    anchor_id: int,
    anchor_detail: dict[str, Any],
) -> list[int]:
    """Same TVDB show + same mapped TVDB menu season (Spy x Family Part 1 & Part 2 on TVDB S1)."""
    tvdb_id = _tvdb_id_from_detail(anchor_detail)
    tvdb_menu = _tvdb_menu_season_from_detail(anchor_detail)
    if tvdb_id is None or tvdb_menu is None:
        return []
    try:
        from resources.lib.database.session import get_sync_database

        db = get_sync_database()
        rows = db.fetchall(
            "SELECT simkl_id, info FROM shows WHERE tvdb_id = ? AND simkl_id != ?",
            (int(tvdb_id), int(anchor_id)),
        ) or []
    except (OSError, RuntimeError, TypeError, ValueError):
        return []
    target_menu = int(tvdb_menu)
    siblings: list[int] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        info = decode_info_blob(row.get("info"))
        if str(info.get("catalog") or "").lower() != "anime":
            continue
        mapped = info.get("mapped_tvdb_seasons")
        if not isinstance(mapped, list):
            continue
        menu_seasons: set[int] = set()
        for raw_season in mapped:
            season = _int_or_none(raw_season)
            if season is None:
                continue
            menu_seasons.add(1 if int(season) == 0 else int(season))
        if target_menu not in menu_seasons:
            continue
        sid = _int_or_none(row.get("simkl_id"))
        if sid is not None:
            siblings.append(int(sid))
    return siblings


def _collect_franchise_details(anchor_id: int, anchor_detail: dict[str, Any]) -> dict[int, dict[str, Any]]:
    """Anchor + relation simkl ids with detail blobs."""
    out: dict[int, dict[str, Any]] = {int(anchor_id): anchor_detail}
    relations = anchor_detail.get("relations")
    if isinstance(relations, list):
        for entry in relations:
            if not isinstance(entry, dict):
                continue
            sid = _relation_simkl_id(entry)
            if sid is None or sid in out:
                continue
            out[sid] = _ensure_detail_for_simkl_id(sid)
    if len(out) <= 1:
        for sid in _tvdb_franchise_sibling_ids_from_db(int(anchor_id), anchor_detail):
            if sid not in out:
                out[sid] = _ensure_detail_for_simkl_id(sid)
    if int(anchor_id) not in out or not out[int(anchor_id)]:
        out[int(anchor_id)] = _ensure_detail_for_simkl_id(int(anchor_id))
    return out


def compute_franchise_parts(anchor_simkl_id: int, anchor_detail: dict[str, Any]) -> dict[int, dict[str, int | None]]:
    """
  Returns ``{simkl_id: {"anime_part": n|None, "tvdb_part": n|None}}``.
  Parts assigned only when 2+ rows share the group key.
  """
    details = _collect_franchise_details(anchor_simkl_id, anchor_detail)
    rows: list[dict[str, Any]] = []
    for sid, detail in details.items():
        if not detail:
            continue
        anime_type = str(detail.get("anime_type") or detail.get("type") or "tv").lower()
        if anime_type in _NON_SERIES_TYPES:
            continue
        tvdb_id = _tvdb_id_from_detail(detail)
        tvdb_menu = _tvdb_menu_season_from_detail(detail)
        simkl_season = _simkl_season_from_detail(detail, tvdb_menu)
        rows.append(
            {
                "simkl_id": int(sid),
                "anime_type": anime_type,
                "tvdb_id": tvdb_id,
                "tvdb_season": tvdb_menu,
                "simkl_season": simkl_season,
                "sort": _parse_aired_sort_key(detail),
            }
        )

    result: dict[int, dict[str, int | None]] = {
        int(sid): {"anime_part": None, "tvdb_part": None} for sid in details
    }

    def _rank_groups(
        key_fn,
        part_key: str,
    ) -> None:
        groups: dict[tuple, list[dict[str, Any]]] = {}
        for row in rows:
            key = key_fn(row)
            if key is None:
                continue
            groups.setdefault(key, []).append(row)
        for group_rows in groups.values():
            if len(group_rows) < 2:
                continue
            ordered = sorted(group_rows, key=lambda r: (r["sort"], r["simkl_id"]))
            for idx, row in enumerate(ordered, start=1):
                result[row["simkl_id"]][part_key] = idx

    _rank_groups(
        lambda r: (r["anime_type"], r["simkl_season"]) if r["simkl_season"] is not None else None,
        "anime_part",
    )
    _rank_groups(
        lambda r: (r["anime_type"], r["tvdb_id"], r["tvdb_season"])
        if r["tvdb_id"] is not None and r["tvdb_season"] is not None
        else None,
        "tvdb_part",
    )
    return result


def ensure_franchise_parts_on_show(show_id: int, show_info: dict[str, Any]) -> dict[str, Any]:
    """Compute and attach ``anime_part`` / ``tvdb_part`` on show_info when relations exist."""
    if not isinstance(show_info, dict):
        return show_info
    from resources.lib.anime.display_season import anime_show_detail_from_meta

    if not anime_show_detail_from_meta(show_info) or "relations" not in show_info:
        show_info = _ensure_detail_for_simkl_id(int(show_id))
    parts_map = compute_franchise_parts(int(show_id), show_info)
    part_row = parts_map.get(int(show_id)) or {}
    anime_part = part_row.get("anime_part")
    tvdb_part = part_row.get("tvdb_part")
    if anime_part is not None:
        show_info["anime_part"] = int(anime_part)
    if tvdb_part is not None:
        show_info["tvdb_part"] = int(tvdb_part)
    persist_franchise_parts(show_id, parts_map)
    return show_info


def persist_franchise_parts(show_id: int, parts_map: dict[int, dict[str, int | None]]) -> None:
    part_row = parts_map.get(int(show_id)) or {}
    updates: dict[str, Any] = {}
    if part_row.get("anime_part") is not None:
        updates["anime_part"] = int(part_row["anime_part"])
    if part_row.get("tvdb_part") is not None:
        updates["tvdb_part"] = int(part_row["tvdb_part"])
    if not updates:
        return
    try:
        from resources.lib.database.session import get_sync_database

        get_sync_database().patch_stored_info("shows", int(show_id), updates, catalog="anime")
    except (OSError, RuntimeError, TypeError, ValueError):
        return


def apply_franchise_parts_to_simple_info(
    ep_info: dict[str, Any],
    show_info: dict[str, Any] | None,
) -> None:
    """Ensure franchise part indices on show_info/ep_info before scrape handoff."""
    show_info = show_info if isinstance(show_info, dict) else {}
    show_id = _int_or_none(
        show_info.get("simkl_id")
        or ep_info.get("simkl_show_id")
        or (show_info.get("ids") or {}).get("simkl")
    )
    if show_id is None:
        return
    if ep_info.get("anime_part") is None and ep_info.get("tvdb_part") is None:
        if show_info.get("anime_part") is None and show_info.get("tvdb_part") is None:
            show_info = ensure_franchise_parts_on_show(int(show_id), show_info)
    for key in ("anime_part", "tvdb_part"):
        if show_info.get(key) is not None and ep_info.get(key) is None:
            ep_info[key] = show_info[key]