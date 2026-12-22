"""Resolve Simkl-native anime season numbers for Kodi season/episode InfoTag display."""
from __future__ import annotations

import re
from typing import Any

from resources.lib.discover.normalize import _int_or_none

# Set only after ``GET /anime/{id}`` from season/episode **info meta** (not CDN/list sync alone).
SIMKL_DETAIL_META_FETCHED = "simkl_detail_meta_fetched"

_META_DETAIL_PERSIST_KEYS = (
    SIMKL_DETAIL_META_FETCHED,
    "season",
    "alt_titles",
    "mapped_tvdb_seasons",
    "anime_part",
    "tvdb_part",
    "en_title",
    "title_en",
    "title_romaji",
    "simkl_detail_checked",
    # Both totals together let a film's list row play directly (single_episode.py).
    "episode_count",
    "total_specials",
    # Stored even when empty: an absent key made franchise_parts refetch every open.
    "relations",
)


_ROMAN_SEASON_SUFFIX = {
    "ii": 2,
    "iii": 3,
    "iv": 4,
    "v": 5,
}

# Season + part compounds (use season index, not part index); ``re.I`` → S1P2 / s1p2.
_RE_S_N_P = re.compile(r"\bs(\d{1,2})p(\d+)\b", re.I)
_RE_SEASON_PART = re.compile(
    r"\bseason\s*(\d{1,2})\s*(?:part|cour)\s*(\d+)\b",
    re.I,
)
_RE_SEASON_EXPLICIT: tuple[tuple[re.Pattern[str], int], ...] = (
    (re.compile(r"\b(\d+)(?:st|nd|rd|th)\s+season\b", re.I), 1),
    (re.compile(r"\bseason\s*(\d+)\b", re.I), 1),
    (re.compile(r"第\s*(\d+)\s*期", re.I), 1),
    (re.compile(r"第(\d+)期", re.I), 1),
    (re.compile(r"第\s*(\d+)\s*シーズン", re.I), 1),
    # ``部`` season — not ``部分`` (part).
    (re.compile(r"第\s*(\d+)\s*部(?!分)", re.I), 1),
)
# ``S2`` only when tied to ``season`` or a clear ``Title S2`` suffix (not ``sxf s2``).
_RE_S_DIGIT_AFTER_SEASON = re.compile(r"\bseason\s*(?:no\.?|#)?\s*s?(\d{1,2})\b", re.I)
_RE_TITLE_S_SUFFIX = re.compile(r"^.+\sS(\d{1,2})$")
# Part / cour without season number → skip regex, use TVDB menu season.
_RE_PART_ONLY = re.compile(
    r"\b(?:part|パート)\s*(\d+)\b"
    r"|\b(?:cour|クール)\s*(\d+)\b"
    r"|\b(\d+)\s*(?:クール|cour)\b"
    r"|\b第\s*(\d+)\s*(?:部分|パート)\b",
    re.I,
)
# Short slug tags (``sxf s2``, ``SXF S2``) — part label, not a season index.
_RE_SHORT_TAG_LOOSE_S = re.compile(r"^[A-Za-z0-9×·]{2,20}\s+[sS](\d{1,2})$")


def _title_strings(source: dict[str, Any]) -> list[str]:
    from resources.lib.simkl.field_map import _collect_aliases

    strings: list[str] = []
    seen: set[str] = set()

    def _add(value: Any) -> None:
        if not isinstance(value, str):
            return
        text = value.strip()
        if not text:
            return
        key = text.casefold()
        if key in seen:
            return
        seen.add(key)
        strings.append(text)

    for key in ("title", "en_title", "title_en", "title_romaji", "originaltitle"):
        _add(source.get(key))
    for alias in _collect_aliases(source):
        _add(alias)
    raw_alt = source.get("alt_titles")
    if isinstance(raw_alt, list):
        for entry in raw_alt:
            if isinstance(entry, dict):
                _add(entry.get("name") or entry.get("title"))
            elif isinstance(entry, str):
                _add(entry)
    return strings


def _season_from_compound(text: str) -> int | None:
    for pattern in (_RE_S_N_P, _RE_SEASON_PART):
        match = pattern.search(text)
        if match:
            value = _int_or_none(match.group(1))
            if value is not None and value > 0:
                return value
    return None


def _season_from_explicit_markers(text: str) -> int | None:
    for pattern, group in _RE_SEASON_EXPLICIT:
        match = pattern.search(text)
        if match:
            value = _int_or_none(match.group(group))
            if value is not None and value > 0:
                return value
    match = _RE_S_DIGIT_AFTER_SEASON.search(text)
    if match:
        value = _int_or_none(match.group(1))
        if value is not None and value > 0:
            return value
    stripped = text.strip()
    if _RE_SHORT_TAG_LOOSE_S.match(stripped):
        return None
    match = _RE_TITLE_S_SUFFIX.match(stripped)
    if match:
        value = _int_or_none(match.group(1))
        if value is not None and value > 0:
            return value
    words = stripped.rsplit(None, 1)
    if len(words) == 2:
        suffix = words[1].casefold().strip(".:)")
        if suffix in _ROMAN_SEASON_SUFFIX:
            return _ROMAN_SEASON_SUFFIX[suffix]
    return None


def _part_number_from_string(text: str) -> int | None:
    if not text:
        return None
    match = _RE_PART_ONLY.search(text)
    if match:
        for group in match.groups():
            value = _int_or_none(group)
            if value is not None and value > 0:
                return value
    loose = _RE_SHORT_TAG_LOOSE_S.match(text.strip())
    if loose:
        return _int_or_none(loose.group(1))
    return None


def parse_season_number_from_titles(source: dict[str, Any]) -> int | None:
    """Resolve season from all titles: compounds (``s1p2``) beat per-line explicit/part noise."""
    if not source:
        return None
    texts = _title_strings(source)

    compound_seasons: list[int] = []
    for text in texts:
        season = _season_from_compound(text)
        if season is not None:
            compound_seasons.append(season)
    if compound_seasons:
        picked = compound_seasons[0]
        return picked

    part_numbers: list[int] = []
    part_title_count = 0
    loose_s_tags = 0
    explicit_seasons: list[int] = []

    for text in texts:
        part_num = _part_number_from_string(text)
        if part_num is not None and _season_from_compound(text) is None:
            part_title_count += 1
            part_numbers.append(part_num)
            if _RE_SHORT_TAG_LOOSE_S.match(text.strip()):
                loose_s_tags += 1
            continue
        explicit = _season_from_explicit_markers(text)
        if explicit is not None:
            explicit_seasons.append(explicit)

    if part_title_count > 0:
        part_set = set(part_numbers)
        if explicit_seasons and all(season in part_set for season in explicit_seasons):
            return None
        if loose_s_tags and not compound_seasons:
            return None
        if not explicit_seasons:
            return None

    if explicit_seasons:
        picked = explicit_seasons[0]
        return picked
    return None


def detail_resolve_source(detail_info: dict[str, Any] | None) -> dict[str, Any]:
    """Build resolver input from ``GET /anime/{id}`` info (``season`` is Simkl cour, not TVDB menu)."""
    if not detail_info:
        return {}
    src: dict[str, Any] = {}
    for key in (
        "title",
        "en_title",
        "title_en",
        "title_romaji",
        "originaltitle",
        "aliases",
        "alt_titles",
    ):
        if detail_info.get(key) is not None:
            src[key] = detail_info[key]
    if detail_info.get("season") is not None:
        src["season"] = detail_info["season"]
    return src


def resolve_kodi_anime_season(
    detail_source: dict[str, Any],
    *,
    tvdb_menu_season: int | None,
) -> int:
    """Simkl cour season for Kodi: API ``season`` → title/alt regex → TVDB menu bucket."""
    api_season = _int_or_none(detail_source.get("season"))
    if api_season is not None:
        return 1 if int(api_season) == 0 else int(api_season)
    parsed = parse_season_number_from_titles(detail_source)
    if parsed is not None:
        return parsed
    if tvdb_menu_season is not None:
        return 1 if int(tvdb_menu_season) == 0 else int(tvdb_menu_season)
    return 1


def fetch_anime_detail_info(simkl_show_id: int) -> dict[str, Any]:
    """Cached Simkl ``GET /anime/{id}`` info blob (no HTTP when meta/sync already stored it)."""
    from resources.lib.simkl.enrich import _simkl_detail_sync_dict

    sync = _simkl_detail_sync_dict(int(simkl_show_id), "anime")
    if not isinstance(sync, dict):
        return {}
    detail = (sync.get("simkl_object") or {}).get("info")
    if isinstance(detail, dict):
        return detail
    nested = sync.get("info")
    return nested if isinstance(nested, dict) else {}


def _show_simkl_id_for_anime(info: dict[str, Any]) -> int | None:
    for key in ("simkl_show_id",):
        value = _int_or_none(info.get(key))
        if value is not None:
            return value
    tvshow = info.get("tvshow")
    if isinstance(tvshow, dict):
        value = _int_or_none(tvshow.get("simkl_id"))
        if value is not None:
            return value
    mt = str(info.get("mediatype") or "").lower()
    if mt == "season":
        value = _int_or_none(info.get("simkl_show_id") or info.get("simkl_id"))
        if value is not None:
            return value
    if mt == "tvshow":
        return _int_or_none(info.get("simkl_id"))
    return None


def should_apply_anime_display(info: dict[str, Any]) -> bool:
    if not info:
        return False
    mt = str(info.get("mediatype") or "").lower()
    if mt not in ("episode", "season"):
        return False
    if info.get("catalog") == "anime":
        return True
    tvshow = info.get("tvshow")
    if isinstance(tvshow, dict) and tvshow.get("catalog") == "anime":
        return True
    for key in ("mal_id", "mal_show_id", "anidb_id", "anilist_id", "anime_episode", "anime_season"):
        if info.get(key):
            return True
    return False


def anime_show_detail_from_meta(show_info: dict[str, Any] | None) -> bool:
    return bool(isinstance(show_info, dict) and show_info.get(SIMKL_DETAIL_META_FETCHED))


def ensure_anime_meta_detail_for_info(info: dict[str, Any]) -> None:
    """Load parent anime detail for one season/episode info dict (Kodi list + info panel)."""
    if not isinstance(info, dict):
        return
    item = {
        "info": info,
        "simkl_show_id": info.get("simkl_show_id"),
        "catalog": info.get("catalog"),
        "show_info": info.get("show_info"),
    }
    ensure_anime_meta_detail_for_item(item)


def ensure_anime_meta_detail_for_item(item: dict[str, Any]) -> None:
    """Fetch ``GET /anime/{id}`` when meta sticker missing (Kodi info uses list-item info)."""
    if not isinstance(item, dict):
        return
    info = item.get("info")
    if not isinstance(info, dict):
        return
    if str(info.get("mediatype") or "").lower() not in ("season", "episode"):
        return
    catalog = info.get("catalog") or item.get("catalog")
    if catalog != "anime" and not info.get("mal_id") and not info.get("mal_show_id"):
        return
    db_object = dict(item)
    if not isinstance(db_object.get("simkl_object"), dict):
        db_object["simkl_object"] = {"info": dict(info)}
    from resources.lib.modules.metadataHandler import MetadataHandler

    MetadataHandler()._ensure_anime_parent_simkl_detail_for_display(db_object)
    fresh_show = db_object.get("show_info")
    if isinstance(fresh_show, dict):
        item["show_info"] = fresh_show
        info["show_info"] = fresh_show


def persist_anime_meta_detail_show(show_id: int, show_info: dict[str, Any]) -> None:
    """Stamp full meta detail onto the anime ``shows`` row so later meta opens reuse it."""
    if not show_info or not anime_show_detail_from_meta(show_info):
        return
    updates = {key: show_info[key] for key in _META_DETAIL_PERSIST_KEYS if show_info.get(key) is not None}
    try:
        from resources.lib.database.session import get_sync_database

        get_sync_database().patch_stored_info("shows", int(show_id), updates, catalog="anime")
    except (OSError, RuntimeError, TypeError, ValueError):
        return


_DRILLDOWN_SHOW_DETAIL: dict[int, dict[str, Any]] = {}


def _stored_anime_meta_detail(show_id: int) -> dict[str, Any]:
    """Sticker-stamped detail fields already persisted on the anime ``shows`` row."""
    try:
        from resources.lib.database.session import get_sync_database
        from resources.lib.database.simkl_sync.serial_access import fetch_show_row

        row = fetch_show_row(get_sync_database(), "anime", int(show_id), columns="simkl_id, info")
    except (OSError, RuntimeError, TypeError, ValueError):
        return {}
    from resources.lib.database.simkl_sync.serial_access import decode_info_blob

    info = decode_info_blob((row or {}).get("info"))
    if info.get(SIMKL_DETAIL_META_FETCHED):
        return info
    return {}


def drilldown_anime_show_detail(show_id: int) -> dict[str, Any]:
    """Parent ``GET /anime/{id}`` detail for season/episode menus — sticker first, then cached detail call."""
    sid = int(show_id)
    cached = _DRILLDOWN_SHOW_DETAIL.get(sid)
    if cached is not None:
        return cached
    detail = _stored_anime_meta_detail(sid)
    source = "sticker" if detail else "detail_fetch"
    if not detail:
        fetched = fetch_anime_detail_info(sid)
        if fetched:
            detail = dict(fetched)
            detail.setdefault("simkl_id", sid)
            detail[SIMKL_DETAIL_META_FETCHED] = True
            persist_anime_meta_detail_show(sid, detail)
    _DRILLDOWN_SHOW_DETAIL[sid] = detail or {}
    return _DRILLDOWN_SHOW_DETAIL[sid]


def apply_drilldown_anime_display_numbers(info: dict[str, Any]) -> None:
    """Season/episode menu rows: Simkl season (field → title regex → TVDB) and Simkl episode number."""
    if not should_apply_anime_display(info):
        return
    show_id = _show_simkl_id_for_anime(info)
    if show_id is None:
        return
    detail = drilldown_anime_show_detail(int(show_id))
    if not detail:
        return
    season_before = info.get("season")
    had_show_info = "show_info" in info
    prior_show_info = info.get("show_info")
    info["show_info"] = detail
    try:
        apply_anime_kodi_display_numbers(info)
    finally:
        if had_show_info:
            info["show_info"] = prior_show_info
        else:
            info.pop("show_info", None)
    if str(info.get("mediatype") or "").lower() == "season" and info.get("season") != season_before:
        info.pop("title", None)
        info.pop("sorttitle", None)


def _meta_fetched_anime_show_detail(info: dict[str, Any]) -> dict[str, Any]:
    """Parent detail blob only when it came from season/episode info meta, not CDN/thin sync."""
    show_info = info.get("show_info")
    if isinstance(show_info, dict) and anime_show_detail_from_meta(show_info):
        return show_info
    return {}


def _is_anime_specials_item(info: dict[str, Any]) -> bool:
    """Season 0 / specials must stay off the cour display season, same as TV specials."""
    if not isinstance(info, dict):
        return False
    if info.get("type") == "special" or info.get("episode_type") == "special":
        return True
    if str(info.get("mediatype") or "").lower() != "season":
        return False
    season_num = _int_or_none(info.get("season"))
    title = str(info.get("title") or "").strip().casefold()
    return season_num == 0 or title == "specials"


def apply_anime_kodi_display_numbers(info: dict[str, Any]) -> None:
    """Overwrite Kodi season/episode with Simkl cour numbers; keep menu coords on ``menu_*``.

    Season/episode lists keep TVDB menu numbers. Info meta runs ``MetadataHandler.update``,
    which fetches ``GET /anime/{show_id}`` into ``show_info`` before this runs.
    Specials stay season 0 with the title Specials. Cour numbering is only for regular episodes.
    """
    applies = should_apply_anime_display(info)
    if applies and _is_anime_specials_item(info):
        info["season"] = 0
        info["menu_season"] = 0
        if str(info.get("mediatype") or "").lower() == "season":
            info["title"] = "Specials"
            info["sorttitle"] = "Specials"
        else:
            native_ep = _int_or_none(info.get("anime_episode"))
            if native_ep is not None:
                info["episode"] = native_ep
                info["number"] = native_ep
        return

    menu_season = _int_or_none(info.get("menu_season"))
    if menu_season is None:
        menu_season = _int_or_none(info.get("season"))

    if not applies:
        return

    if menu_season == 0:
        native_ep = _int_or_none(info.get("anime_episode"))
        if native_ep is not None:
            menu_ep = _int_or_none(info.get("menu_episode") or info.get("episode") or info.get("number"))
            if menu_ep is not None and menu_ep != native_ep:
                info.setdefault("menu_episode", menu_ep)
            info["episode"] = native_ep
            info["number"] = native_ep
        return

    detail_info = _meta_fetched_anime_show_detail(info)
    if not detail_info:
        return

    resolve_src = detail_resolve_source(detail_info)
    if info.get("title") and not resolve_src.get("title"):
        resolve_src["title"] = info.get("title")

    display_season = resolve_kodi_anime_season(resolve_src, tvdb_menu_season=menu_season)
    info["anime_display_season"] = int(display_season)

    if menu_season is not None and display_season != menu_season:
        info.setdefault("menu_season", menu_season)
        info["season"] = int(display_season)

    native_ep = _int_or_none(info.get("anime_episode"))
    if native_ep is not None:
        menu_ep = _int_or_none(info.get("menu_episode") or info.get("episode") or info.get("number"))
        if menu_ep is not None and native_ep != menu_ep:
            info.setdefault("menu_episode", menu_ep)
        info["episode"] = native_ep
        info["number"] = native_ep