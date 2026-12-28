"""Map Simkl API / CDN payloads onto Prism info dicts for Kodi UI and a4kScrapers."""
from __future__ import annotations

import html
import re
from typing import Any

from resources.lib.discover.normalize import _int_or_none, _normalize_air_date, ensure_info_duration

# Discover CDN fields that must not be copied into Kodi list info (popularity metrics).
_DISCOVER_POPULARITY_INFO_KEYS = frozenset({"watched", "plan_to_watch"})


_BR_TAG = re.compile(r"(?i)<\s*br\s*/?\s*>")
_BLOCK_CLOSE = re.compile(r"(?i)<\s*/\s*(?:p|div|li|h[1-6])\s*>")
_BLOCK_OPEN = re.compile(r"(?i)<\s*(?:p|div|li|h[1-6])(?:\s[^>]*)?>")
_INLINE_TAG = re.compile(r"(?i)<\s*/?\s*(?:b|strong|i|em|u|span)\s*>")
_TRAILING_SPACE = re.compile(r"[ \t]+\n")
_LEADING_SPACE = re.compile(r"\n[ \t]+")
_EXTRA_BREAKS = re.compile(r"\n{3,}")


def clean_simkl_text(value: str | None) -> str:
    """Turn Simkl HTML breaks and entities into plain synopsis text."""
    if not isinstance(value, str):
        return ""
    text = value
    for _ in range(2):
        unescaped = html.unescape(text)
        if unescaped == text:
            break
        text = unescaped
    text = text.replace("\xa0", " ")
    text = _BR_TAG.sub("\n", text)
    text = _BLOCK_CLOSE.sub("\n", text)
    text = _BLOCK_OPEN.sub("\n", text)
    text = _INLINE_TAG.sub("", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _TRAILING_SPACE.sub("\n", text)
    text = _LEADING_SPACE.sub("\n", text)
    text = _EXTRA_BREAKS.sub("\n\n", text)
    return text.strip()


def real_synopsis_text(info: dict[str, Any] | None) -> str:
    """Episode/show synopsis, ignoring the anime 'no synopsis' placeholder."""
    if not isinstance(info, dict):
        return ""
    placeholder = ""
    try:
        from resources.lib.modules.globals import g

        placeholder = g.get_language_string(31079) or ""
    except Exception:
        placeholder = "No episode synopsis is available at this time."
    for key in ("plot", "overview", "description"):
        value = info.get(key)
        if not isinstance(value, str):
            continue
        text = clean_simkl_text(value)
        if text and text != placeholder.strip():
            return text
    return ""


def ensure_kodi_list_plot(info: dict[str, Any]) -> None:
    """Copy overview/description into plot before clean_info_keys (overview is not a Kodi label)."""
    if not isinstance(info, dict):
        return
    text = real_synopsis_text(info)
    if not text:
        info.pop("plot", None)
        info.pop("overview", None)
        return
    info["plot"] = text
    info["overview"] = text


def sanitize_list_info(info: dict[str, Any] | None, *, catalog: str | None = None) -> dict[str, Any]:
    """Strip Simkl CDN popularity metrics and mis-typed status from Kodi list info."""
    if not isinstance(info, dict):
        return {}
    cleaned = dict(info)
    mediatype = (cleaned.get("mediatype") or "").lower()
    is_movie = mediatype == "movie" or catalog == "movie"

    watched = cleaned.get("watched")
    if watched is not None:
        try:
            if int(watched) > 1:
                cleaned.pop("watched", None)
        except (TypeError, ValueError):
            cleaned.pop("watched", None)

    status = str(cleaned.get("status") or "").strip().lower()
    if is_movie and status:
        movie_status = {
            "ended": "Released",
            "released": "Released",
            "premiere": "Premiere",
            "ongoing": "Ongoing",
        }.get(status)
        if movie_status:
            cleaned["status"] = movie_status

    return cleaned


def _unescape(value):
    """Decode HTML entities (e.g. &#039; -> ') in Simkl-provided text."""
    return html.unescape(value) if isinstance(value, str) else value


def resolve_anime_titles_from_source(source: dict[str, Any]) -> tuple[str | None, str | None]:
    """Map a *raw* Simkl anime payload to (english, romaji). English is None when unknown.

    The payload shape is picked from which keys exist (see simkl.apib):
    - REST ``GET /anime/{id}``, relations, recommendations: ``title`` romaji, ``en_title`` English (null = same).
    - Search: ``title_en`` English when on file, ``title_romaji`` romaji.
    - CDN trending/discover, calendar metadata: ``title`` English, ``title_romaji`` romaji (null = same).
    - Sync all-items / airing: ``title`` romaji only; English unknown.
    Never call this on stored Prism info: its ``title`` may be a display label.
    """
    if not source:
        return None, None
    title = _unescape(source.get("title")) or None
    if "en_title" in source:
        return _unescape(source.get("en_title")) or title, title
    if source.get("title_en"):
        return _unescape(source["title_en"]), _unescape(source.get("title_romaji")) or title
    if "title_romaji" in source:
        return title, _unescape(source.get("title_romaji")) or title
    return None, title


def pick_anime_display_title(info: dict[str, Any], *, prefer_romaji: bool = False) -> str | None:
    """Choose the display title from stored anime title slots."""
    if not info:
        return None
    en = _unescape(info.get("title_en"))
    romaji = _unescape(info.get("title_romaji"))
    if prefer_romaji:
        return romaji or en or _unescape(info.get("title")) or None
    return en or romaji or _unescape(info.get("title")) or None


def format_anime_display_name(
    info: dict[str, Any],
    *,
    fallback: str | None = None,
    prefer_romaji: bool | None = None,
    apply_dub: bool = False,
    apply_relation: bool = True,
) -> str | None:
    """Resolve anime list/download label from stored title slots (single pass)."""
    if not info:
        return fallback

    if prefer_romaji is None:
        prefer_romaji = _prefer_romaji()

    display = pick_anime_display_title(info, prefer_romaji=prefer_romaji) or fallback
    if not display:
        return None

    if apply_relation:
        relation = info.get("relation_type")
        if relation:
            display = f"{display} ({relation})"

    if not apply_dub:
        return display

    from resources.lib.modules.globals import g

    if not g.get_bool_setting("general.anime.showDubLabel", False):
        return display
    if info.get("mediatype") not in ("tvshow", "movie"):
        return display
    if "(Dub)" in str(display):
        return display

    from resources.lib.simkl.ids import sync_flat_ids_from_ids, sync_ids_from_flat

    sync_ids_from_flat(info)
    sync_flat_ids_from_ids(info)
    mal_id = info.get("mal_id")
    if mal_id is None and isinstance(info.get("ids"), dict):
        mal_id = info["ids"].get("mal")
    if mal_id is None:
        return display

    try:
        from resources.lib.anime.mal_dubs import has_dub

        if has_dub(mal_id):
            display = f"{display} {g.color_string('(Dub)', 'blue')}"
    except Exception:
        pass

    return display


def localized_anime_show_title(
    info: dict[str, Any] | None,
    *,
    source: dict[str, Any] | None = None,
    prefer_romaji: bool | None = None,
) -> str | None:
    """Resolve parent show title for episode/season labels using anime title language."""
    if not info and not source:
        return None
    base = source or info or {}
    ids = base.get("ids") if isinstance(base.get("ids"), dict) else {}
    catalog = (info or {}).get("catalog") or base.get("catalog")
    is_anime = catalog == "anime" or base.get("mal_id") or ids.get("mal")
    if not is_anime:
        if info and info.get("tvshowtitle"):
            return _unescape(info.get("tvshowtitle"))
        return _unescape(base.get("tvshowtitle") or base.get("title"))

    if prefer_romaji is None:
        prefer_romaji = _prefer_romaji()

    if source:
        chosen = pick_anime_display_title(source, prefer_romaji=prefer_romaji)
    else:
        # Episode info: only the show slots copied onto it; its own ``title`` is the episode name.
        slots = {"title_en": info.get("title_en"), "title_romaji": info.get("title_romaji")}
        chosen = pick_anime_display_title(slots, prefer_romaji=prefer_romaji)
    if chosen:
        return chosen
    if info and info.get("tvshowtitle"):
        return _unescape(info.get("tvshowtitle"))
    return _unescape(base.get("tvshowtitle") or base.get("title"))


def _prefer_romaji() -> bool:
    from resources.lib.anime.titles import prefer_romaji_from_settings

    return prefer_romaji_from_settings()


def merge_anime_title_slots(dst: dict[str, Any], src: dict[str, Any]) -> bool:
    """Copy stored title slots from another Prism info dict where ``dst`` lacks them."""
    if not isinstance(dst, dict) or not isinstance(src, dict):
        return False
    changed = False
    for key in ("title_en", "title_romaji", "en_title"):
        if src.get(key) and not dst.get(key):
            dst[key] = src[key]
            changed = True
    return changed


def ensure_anime_title_slots(info: dict[str, Any]) -> bool:
    """Fill an empty ``title`` from stored slots. Never derives slots from ``title``:
    a missing ``title_en`` means English is unknown (see anime_title_slots_need_detail)."""
    if not info:
        return False
    if not info.get("title"):
        info["title"] = info.get("title_en") or info.get("title_romaji")
    return bool(info.get("title_en") or info.get("title_romaji") or info.get("title"))


def _normalize_imdb_id(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if text.startswith("tt"):
        return text
    if text.isdigit():
        return f"tt{text.zfill(7)}" if len(text) < 7 else f"tt{text}"
    return text


def _youtube_trailer(trailer) -> str | None:
    if not trailer:
        return None
    from resources.lib.common import tools

    text = str(trailer).strip()
    if not text:
        return None
    if text.startswith("plugin://"):
        return text
    if "v=" in text:
        text = text.split("v=")[-1].split("&")[0]
    elif "youtu.be/" in text:
        text = text.rsplit("/", 1)[-1].split("?")[0]
    if len(text) <= 20:
        return tools.youtube_url.format(text)
    return None


def _collect_aliases(source: dict[str, Any]) -> list[str]:
    aliases: list[str] = []
    # Simkl GET /anime/{id} uses ``alt_titles`` ({name, lang, type}); CDN rows may use other keys.
    for key in ("alt_titles", "alternate_titles", "alternate_titles_en", "titles", "aka"):
        raw = source.get(key)
        if isinstance(raw, list):
            for entry in raw:
                if isinstance(entry, str) and entry.strip():
                    aliases.append(entry.strip())
                elif isinstance(entry, dict):
                    title = entry.get("title") or entry.get("name")
                    if title:
                        aliases.append(str(title).strip())
        elif isinstance(raw, str) and raw.strip():
            aliases.append(raw.strip())
    return aliases


def _apply_external_ids(info: dict[str, Any], ids: dict[str, Any]) -> None:
    if not ids:
        return
    mapping = {
        "simkl": "simkl_id",
        "simkl_id": "simkl_id",
        "tmdb": "tmdb_id",
        "tvdb": "tvdb_id",
        "imdb": "imdb_id",
        "mal": "mal_id",
        "anidb": "anidb_id",
        "anilist": "anilist_id",
        "kitsu": "kitsu_id",
        "slug": "slug",
    }
    for src_key, dest_key in mapping.items():
        if ids.get(src_key) is not None and not info.get(dest_key):
            value = ids[src_key]
            if dest_key.endswith("_id") and dest_key != "imdb_id":
                info[dest_key] = _int_or_none(value)
            elif dest_key == "imdb_id":
                info[dest_key] = _normalize_imdb_id(value)
            else:
                info[dest_key] = value

    nested = info.setdefault("ids", {})
    if isinstance(nested, dict):
        for src_key in ("simkl", "simkl_id", "tmdb", "tvdb", "imdb", "mal", "slug"):
            if ids.get(src_key) is not None and nested.get(src_key) is None:
                nested[src_key] = ids[src_key]

    from resources.lib.simkl.ids import sync_flat_ids_from_ids, sync_ids_from_flat

    sync_ids_from_flat(info)
    sync_flat_ids_from_ids(info)


def _rating_block_values(block: dict[str, Any]) -> tuple[Any, Any] | tuple[None, None]:
    if not isinstance(block, dict):
        return None, None
    rating = block.get("rating")
    if rating is None:
        rating = block.get("score")
    if rating is None:
        return None, None
    votes = block.get("votes")
    if votes is None:
        votes = block.get("scored_by", 0)
    return rating, votes


def _set_named_rating(info: dict[str, Any], source_key: str, block: dict[str, Any]) -> None:
    rating, votes = _rating_block_values(block)
    if rating is None:
        return
    named_key = f"rating.{source_key}"
    existing = info.get(named_key)
    if isinstance(existing, dict) and existing.get("rating") is not None:
        return
    info[named_key] = {"rating": rating, "votes": votes or 0}


_RATING_SOURCE_ALIASES: dict[str, tuple[str, ...]] = {
    "simkl": ("simkl",),
    "imdb": ("imdb",),
    "mal": ("mal", "myanimelist"),
    "tmdb": ("tmdb",),
    "mdblist": ("mdblist",),
}

_TOP_RATED_QUERY_PRIMARY: dict[str, str] = {
    "top_simkl": "simkl",
    "top_imdb": "imdb",
    "top_mal": "mal",
}


def default_display_rating_priority(catalog: str | None) -> tuple[str, ...]:
    """Browse/default lists: Simkl first, then catalog-appropriate secondary sources."""
    if catalog == "anime":
        return ("simkl", "mal", "imdb", "tmdb")
    return ("simkl", "imdb", "mal", "tmdb")


def display_rating_priority_for_discover(catalog: str, db_query: str | None) -> tuple[str, ...]:
    """Top-rated discover lists show the rating source that list is sorted by."""
    primary = _TOP_RATED_QUERY_PRIMARY.get(db_query or "")
    if not primary:
        return default_display_rating_priority(catalog)
    rest = default_display_rating_priority(catalog)
    return (primary,) + tuple(source for source in rest if source != primary)


def promote_named_ratings(info: dict[str, Any]) -> None:
    """Populate rating.{source} keys from nested Simkl ratings without picking display rating."""
    if not info:
        return

    nested = info.get("ratings")
    if isinstance(nested, dict):
        for source_key, block in nested.items():
            if isinstance(block, dict):
                _set_named_rating(info, str(source_key), block)


def _resolve_rating_from_source(info: dict[str, Any], source: str) -> tuple[Any, Any] | tuple[None, None]:
    for key in _RATING_SOURCE_ALIASES.get(source, (source,)):
        block = info.get(f"rating.{key}")
        if isinstance(block, dict):
            rating, votes = _rating_block_values(block)
            if rating is not None:
                return rating, votes
        nested = info.get("ratings")
        if isinstance(nested, dict):
            block = nested.get(key)
            if isinstance(block, dict):
                rating, votes = _rating_block_values(block)
                if rating is not None:
                    return rating, votes
    return None, None


def apply_display_rating(info: dict[str, Any], priority: tuple[str, ...] | None = None) -> None:
    """Set Kodi's top-level rating/votes from the preferred source order."""
    if not info:
        return
    if priority is None:
        priority = default_display_rating_priority(info.get("catalog"))

    for source in priority:
        rating, votes = _resolve_rating_from_source(info, source)
        if rating is None:
            continue
        info["rating"] = rating
        info["votes"] = votes or 0
        return

    info.pop("rating", None)
    info.pop("votes", None)


def promote_ratings_for_display(
    info: dict[str, Any],
    priority: tuple[str, ...] | None = None,
) -> None:
    """Expose named rating keys and apply the display-rating priority."""
    promote_named_ratings(info)
    apply_display_rating(info, priority)


_THEATRICAL_RELEASE_TYPES = (3, 2, 1)
_DIGITAL_RELEASE_TYPE = 4


def _studio_names(studios: Any) -> list[str]:
    """Simkl anime ``studios`` entries are ``{id, name}`` objects."""
    if isinstance(studios, str) and studios.strip():
        return [studios.strip()]
    if not isinstance(studios, list):
        return []
    names: list[str] = []
    for entry in studios:
        if isinstance(entry, str):
            name = entry.strip()
        elif isinstance(entry, dict):
            name = str(entry.get("name") or entry.get("title") or "").strip()
        else:
            continue
        if name and name not in names:
            names.append(name)
    return names


def _release_events(release_dates: Any) -> list[tuple[str, int, str]]:
    if not isinstance(release_dates, list):
        return []
    events: list[tuple[str, int, str]] = []
    for block in release_dates:
        if not isinstance(block, dict):
            continue
        country = str(block.get("iso_3166_1") or "").strip().upper()
        results = block.get("results")
        if not isinstance(results, list):
            continue
        for event in results:
            if not isinstance(event, dict):
                continue
            try:
                event_type = int(event.get("type"))
            except (TypeError, ValueError):
                continue
            date = str(event.get("release_date") or "").strip()
            if date:
                events.append((country, event_type, date))
    return events


def _earliest_release(events: list[tuple[str, int, str]], countries: list[str], types: tuple[int, ...]) -> str | None:
    wanted = {country for country in countries if country}
    matches = [
        (types.index(event_type), date)
        for country, event_type, date in events
        if event_type in types and (not wanted or country in wanted)
    ]
    if not matches:
        return None
    matches.sort()
    return matches[0][1]


def preferred_movie_release_date(release_dates: Any, production_country: Any = None) -> str | None:
    """Prefer a US theatrical date, then the production country, then any theatrical date."""
    events = _release_events(release_dates)
    if not events:
        return None
    home = str(production_country or "").strip().upper()
    countries = ["US"]
    if home and home not in countries:
        countries.append(home)
    for country_set in (["US"], [home] if home else [], []):
        found = _earliest_release(events, country_set, _THEATRICAL_RELEASE_TYPES)
        if found:
            return found
    return _earliest_release(events, countries, (_DIGITAL_RELEASE_TYPE,))


def _apply_ratings(info: dict[str, Any], ratings: dict[str, Any] | None) -> None:
    if not ratings or not isinstance(ratings, dict):
        return
    info.setdefault("ratings", ratings)
    for source_key in ("imdb", "simkl", "mal", "tmdb"):
        block = ratings.get(source_key)
        if isinstance(block, dict):
            _set_named_rating(info, source_key, block)


def enrich_info_from_simkl(
    info: dict[str, Any],
    source: dict[str, Any],
    *,
    catalog: str | None = None,
    mediatype: str | None = None,
) -> None:
    """Merge Simkl fields into an existing info dict (non-destructive where possible)."""
    if not info or not source:
        return

    mt = mediatype or info.get("mediatype")
    if catalog is None and mt == "movie":
        catalog = "movie"
    elif catalog is None and mt in ("tvshow", "episode", "season"):
        catalog = "tv"

    overview = clean_simkl_text(source.get("overview") or source.get("description") or "")
    if overview and not clean_simkl_text(info.get("plot") if isinstance(info.get("plot"), str) else ""):
        info["plot"] = overview

    title = _unescape(source.get("title"))
    if title and not info.get("title"):
        info["title"] = title
    if title and mt in ("movie", "episode") and not info.get("originaltitle"):
        info["originaltitle"] = title

    # Capture anime English / Romaji show titles so the title-language preference can pick at render time.
    # Episodes/seasons are skipped: their ``title`` is the episode name, not the show's.
    is_anime = catalog == "anime" or source.get("anime_type") or info.get("mal_id")
    if is_anime and mt not in ("episode", "season"):
        en_title, romaji_title = resolve_anime_titles_from_source(source)
        if en_title:
            info["title_en"] = en_title
        if romaji_title:
            info["title_romaji"] = romaji_title
        raw_api_en = source.get("en_title")
        if raw_api_en and not info.get("en_title"):
            info["en_title"] = _unescape(raw_api_en)

    if source.get("year") is not None and info.get("year") is None:
        info["year"] = _int_or_none(source.get("year"))

    air = _normalize_air_date(
        source.get("release_date") or source.get("first_aired") or source.get("released") or source.get("date")
    )
    if air:
        info.setdefault("premiered", air)
        info.setdefault("aired", air)
        if info.get("year") is None:
            info["year"] = _int_or_none(str(air)[:4])

    theatrical = preferred_movie_release_date(
        source.get("release_dates"),
        source.get("country") or info.get("country"),
    )
    if not theatrical and (catalog == "movie" or mt == "movie"):
        theatrical = source.get("theater")
    if theatrical and (catalog == "movie" or mt == "movie"):
        theatrical_air = _normalize_air_date(theatrical)
        if theatrical_air:
            info["premiered"] = theatrical_air
            info["aired"] = theatrical_air
            info["released"] = theatrical_air

    country = source.get("country") or source.get("country_origin")
    if country:
        info.setdefault("country", country)
        info.setdefault("country_origin", str(country).upper())

    genres = source.get("genres")
    if genres:
        if not info.get("genres"):
            info["genres"] = genres if isinstance(genres, list) else [genres]
        if not info.get("genre"):
            g_list = info.get("genres") or genres
            info["genre"] = g_list if isinstance(g_list, list) else [g_list]

    if source.get("runtime") is not None and info.get("runtime") is None:
        info["runtime"] = source.get("runtime")

    if source.get("status") and not info.get("status"):
        info["status"] = source.get("status")

    studio_names = _studio_names(source.get("studios"))
    if studio_names and (catalog == "anime" or source.get("anime_type") or info.get("mal_id")):
        info["studio"] = studio_names
    elif source.get("network") and not info.get("studio"):
        info["studio"] = source.get("network")

    director = source.get("director")
    if isinstance(director, str):
        director = director.strip()
    if director and not info.get("director") and (catalog == "movie" or mt == "movie"):
        info["director"] = director

    if source.get("certification") and not info.get("mpaa"):
        info["mpaa"] = source.get("certification")

    season_label = source.get("season_name_year")
    if (
        isinstance(season_label, str)
        and season_label.strip()
        and not info.get("season_name_year")
        and (catalog == "anime" or source.get("anime_type") or info.get("mal_id"))
    ):
        info["season_name_year"] = season_label.strip()

    trailer = _youtube_trailer(source.get("trailer"))
    if trailer and not info.get("trailer"):
        info["trailer"] = trailer

    _apply_external_ids(info, source.get("ids") or {})
    _apply_ratings(info, source.get("ratings"))

    for alias in _collect_aliases(source):
        aliases = list(info.get("aliases") or [])
        if alias not in aliases:
            aliases.append(alias)
        info["aliases"] = aliases

    if source.get("season_count") is not None and info.get("season_count") is None:
        info["season_count"] = _int_or_none(source.get("season_count"))

    episode_count = source.get("total_episodes")
    if episode_count is None:
        episode_count = source.get("episode_count")
    if episode_count is not None and info.get("episode_count") is None:
        info["episode_count"] = _int_or_none(episode_count)
    if source.get("total_specials") is not None:
        info["total_specials"] = _int_or_none(source.get("total_specials"))

    if catalog == "tv" and mt == "tvshow" and title and not info.get("tvshowtitle"):
        info["tvshowtitle"] = title

    if source.get("rank") is not None and info.get("score") is None:
        info["score"] = source.get("rank")

    show_mt = str(mt or info.get("mediatype") or "").lower()
    is_anime = (
        catalog == "anime"
        or info.get("catalog") == "anime"
        or source.get("anime_type")
        or source.get("type") == "anime"
        or info.get("mal_id")
    )
    if is_anime and show_mt in ("tvshow", "show"):
        api_cour_season = _int_or_none(source.get("season"))
        if api_cour_season is not None:
            info["season"] = api_cour_season
        if source.get("alt_titles") is not None and not info.get("alt_titles"):
            info["alt_titles"] = source.get("alt_titles")
        if source.get("mapped_tvdb_seasons") is not None and not info.get("mapped_tvdb_seasons"):
            info["mapped_tvdb_seasons"] = source.get("mapped_tvdb_seasons")
    if is_anime and show_mt in ("tvshow", "show", "movie"):
        relations = source.get("relations")
        if isinstance(relations, list) and relations and not info.get("relations"):
            info["relations"] = relations


def tvdb_from_episode(episode: dict[str, Any]) -> tuple[int | None, int | None]:
    """Read TVDB season/episode from Simkl anime rows (nested or flat)."""
    tvdb = episode.get("tvdb")
    if isinstance(tvdb, dict):
        season = _int_or_none(tvdb.get("season"))
        number = _int_or_none(tvdb.get("episode"))
    else:
        season = _int_or_none(episode.get("tvdb_season"))
        number = _int_or_none(episode.get("tvdb_number"))
    return season, number


def tmdb_from_episode(episode: dict[str, Any]) -> tuple[int | None, int | None]:
    """TMDB season/episode from Simkl episode rows (nested ``tmdb`` block or flat, as stored)."""
    tmdb = episode.get("tmdb")
    if isinstance(tmdb, dict):
        return _int_or_none(tmdb.get("season")), _int_or_none(tmdb.get("episode"))
    return _int_or_none(episode.get("tmdb_season")), _int_or_none(episode.get("tmdb_episode"))


def anime_tmdb_numbers(ep_info: dict[str, Any], show_id: Any) -> tuple[int | None, int | None]:
    """TMDB season/episode for an anime episode: from the info, else from Simkl's episode list
    (24h-cached for the menus, so normally no request), matched by the episode's Simkl id."""
    season, number = tmdb_from_episode(ep_info)
    if season is not None and number is not None:
        return season, number
    ep_id, sid = _int_or_none(ep_info.get("simkl_id")), _int_or_none(show_id)
    if ep_id is None or sid is None:
        return None, None
    from resources.lib.database.simkl_sync.milling import fetch_raw_show_episodes

    try:
        raw_episodes = fetch_raw_show_episodes(sid, "anime")
    except Exception:
        return None, None
    for raw in raw_episodes or []:
        if _int_or_none((raw.get("ids") or {}).get("simkl_id")) == ep_id:
            return tmdb_from_episode(raw)
    return None, None


def anime_site_season(raw_episodes: list[dict[str, Any]], site: str) -> int | None:
    """The TMDB or TVDB season that this anime is there, or None when that is not certain.

    Certain means: every regular episode is in the same season there, and they start at its episode 1.
    """
    read = tmdb_from_episode if site == "tmdb" else tvdb_from_episode
    numbers = [read(raw) for raw in raw_episodes if raw.get("type") != "special"]
    if len({season for season, _ in numbers}) != 1 or min(number or 0 for _, number in numbers) != 1:
        return None
    return numbers[0][0] or None


def tvdb_episode_handoff_numbers(
    episode: dict[str, Any],
    *,
    menu_season: int | None = None,
    menu_episode: int | None = None,
    show_info: dict[str, Any] | None = None,
) -> tuple[int | None, int | None]:
    """
    TVDB season/episode for scraper handoff.

    Prefer Simkl episode meta (``tvdb`` block / flat fields from GET episode), then stamped
    menu coords when episode rows lack nested TVDB (common after drilldown DB paint).
    """
    season, number = tvdb_from_episode(episode)
    if number is None:
        number = _int_or_none(episode.get("tvdb_episode"))
    if number is None:
        number = _int_or_none(episode.get("menu_episode"))
    if number is None and menu_episode is not None:
        number = int(menu_episode)
    if season is None:
        season = _int_or_none(episode.get("menu_season"))
    if season is None and menu_season is not None:
        season = int(menu_season)
    if season is None and isinstance(show_info, dict):
        mapped = show_info.get("mapped_tvdb_seasons")
        if isinstance(mapped, list) and mapped:
            first = _int_or_none(mapped[0])
            if first is not None:
                season = 1 if int(first) == 0 else int(first)
    if season is not None:
        season = 1 if int(season) == 0 else int(season)
    return season, number


def anime_menu_season(episode: dict[str, Any]) -> int:
    """
    Season bucket for anime season menus.
    Specials -> 0. Prefer TVDB season (Kodi/scraper season) over Simkl's anime part/cour
    numbering, which can disagree (e.g. Classroom of the Elite part 4 vs TVDB season 1).
    Simkl season 0 on regular episodes -> 1.
    """
    if episode.get("type") == "special" or episode.get("episode_type") == "special":
        return 0
    if str(episode.get("mediatype") or "").lower() == "season":
        season_num = _int_or_none(episode.get("season"))
        title = str(episode.get("title") or "").strip().casefold()
        if season_num == 0 or title == "specials":
            return 0

    tvdb_season, tvdb_ep = tvdb_from_episode(episode)
    if tvdb_season is not None:
        menu_season = 1 if tvdb_season == 0 else tvdb_season
        return menu_season

    simkl_season = _int_or_none(episode.get("season"))
    if simkl_season is not None:
        return 1 if simkl_season == 0 else simkl_season

    return 1


def anime_menu_episode_number(episode: dict[str, Any], season_num: int, fallback: int | None) -> int | None:
    """Within-season episode index: TVDB episode for numbered seasons, Simkl otherwise."""
    if season_num == 0:
        return fallback
    _, tvdb_ep = tvdb_from_episode(episode)
    if tvdb_ep is not None:
        return tvdb_ep
    return fallback


def resolve_anime_watch_stub_season(
    show_id: int,
    episode: dict[str, Any],
    fallback_season: int,
    *,
    slug: str | None = None,
    raw_episodes: list[dict[str, Any]] | None = None,
) -> int:
    """Map Simkl watch-list seasons to Kodi menu seasons (TVDB buckets when available)."""
    ep_ids = episode.get("ids") or {}
    ep_simkl = ep_ids.get("simkl_id") or ep_ids.get("simkl")
    if raw_episodes is None:
        from resources.lib.database.simkl_sync.milling import fetch_raw_show_episodes

        raw_episodes = fetch_raw_show_episodes(int(show_id), "anime", slug=slug)
    if ep_simkl is not None:
        target = int(ep_simkl)
        for raw in raw_episodes or []:
            if not isinstance(raw, dict):
                continue
            raw_ids = raw.get("ids") or {}
            raw_simkl = raw_ids.get("simkl_id") or raw_ids.get("simkl")
            if raw_simkl is not None and int(raw_simkl) == target:
                return anime_menu_season(raw)

    ep_num = episode.get("number") if episode.get("number") is not None else episode.get("episode")
    if ep_num is not None:
        target_ep = int(ep_num)
        for raw in raw_episodes or []:
            if not isinstance(raw, dict) or raw.get("type") == "special":
                continue
            raw_ep = raw.get("episode") if raw.get("episode") is not None else raw.get("number")
            if raw_ep is not None and int(raw_ep) == target_ep:
                return anime_menu_season(raw)

    return int(fallback_season)


def _match_anime_watch_raw(
    episode: dict[str, Any],
    raw_episodes: list[dict[str, Any]] | None,
) -> dict[str, Any] | None:
    """Episode-list row for a Simkl watch entry (Simkl id first, then Simkl episode number)."""
    ep_ids = episode.get("ids") or {}
    ep_simkl = ep_ids.get("simkl_id") or ep_ids.get("simkl")
    if ep_simkl is not None:
        for raw in raw_episodes or []:
            if not isinstance(raw, dict):
                continue
            raw_ids = raw.get("ids") or {}
            raw_simkl = raw_ids.get("simkl_id") or raw_ids.get("simkl")
            if raw_simkl is not None and int(raw_simkl) == int(ep_simkl):
                return raw
    ep_num = _int_or_none(episode.get("number") if episode.get("number") is not None else episode.get("episode"))
    if ep_num is None:
        return None
    for raw in raw_episodes or []:
        if not isinstance(raw, dict) or raw.get("type") == "special":
            continue
        raw_ep = _int_or_none(raw.get("episode") if raw.get("episode") is not None else raw.get("number"))
        if raw_ep == ep_num:
            return raw
    return None


def resolve_anime_watch_stub_coords(
    show_id: int,
    episode: dict[str, Any],
    fallback_season: int,
    fallback_episode: int | None,
    *,
    slug: str | None = None,
    raw_episodes: list[dict[str, Any]] | None = None,
) -> tuple[int, int | None]:
    """Map a Simkl watch entry (Simkl episode numbers) onto the stored menu row (TVDB coords)."""
    if raw_episodes is None:
        from resources.lib.database.simkl_sync.milling import fetch_raw_show_episodes

        raw_episodes = fetch_raw_show_episodes(int(show_id), "anime", slug=slug)
    raw = _match_anime_watch_raw(episode, raw_episodes)
    if raw is not None:
        season = anime_menu_season(raw)
        return season, anime_menu_episode_number(raw, season, fallback_episode)
    season = resolve_anime_watch_stub_season(
        show_id, episode, fallback_season, slug=slug, raw_episodes=raw_episodes
    )
    return season, anime_menu_episode_number(episode, season, fallback_episode)


def match_anime_next_watch_raw(
    raw_episodes: list[dict[str, Any]] | None,
    season_num: int,
    episode_num: int,
    title: str | None = None,
) -> dict[str, Any] | None:
    """Find the episode-list row Simkl's next_to_watch title/coords refer to.

    Next-watch season numbers often stay on cour 1 while the season menu uses the
    TVDB season. The episode title is the reliable link between those two.
    """
    title_key = (title or "").strip().casefold()
    if title_key:
        for raw in raw_episodes or []:
            if not isinstance(raw, dict):
                continue
            raw_title = (raw.get("title") or "").strip().casefold()
            if raw_title and raw_title == title_key:
                return raw
    for raw in raw_episodes or []:
        if not isinstance(raw, dict) or raw.get("type") == "special":
            continue
        raw_season = _int_or_none(raw.get("season"))
        raw_ep = _int_or_none(raw.get("episode"))
        if raw_ep is None:
            raw_ep = _int_or_none(raw.get("number"))
        if raw_season is None or raw_ep is None:
            continue
        if raw_season == int(season_num) and raw_ep == int(episode_num):
            return raw
    return None


def enrich_episode_from_simkl_api(info: dict[str, Any], episode: dict[str, Any]) -> None:
    """Map GET /tv/episodes/{id} row onto episode info."""
    enrich_info_from_simkl(info, episode, mediatype="episode")

    ep_num = episode.get("episode")
    if ep_num is None:
        ep_num = episode.get("number")
    if ep_num is not None:
        info["episode"] = int(ep_num)
        info["number"] = int(ep_num)

    season = episode.get("season")
    if season is not None:
        info["season"] = int(season)

    if episode.get("title"):
        info["title"] = episode.get("title")
        info["originaltitle"] = episode.get("title")

    if episode.get("img"):
        info["simkl_img"] = episode.get("img")

    tvdb_season, tvdb_episode = tvdb_from_episode(episode)
    if tvdb_season is not None:
        info["tvdb_season"] = tvdb_season
    if tvdb_episode is not None:
        info["tvdb_episode"] = tvdb_episode
    tmdb_season, tmdb_episode = tmdb_from_episode(episode)
    if tmdb_season is not None and tmdb_episode is not None:
        info["tmdb_season"] = tmdb_season
        info["tmdb_episode"] = tmdb_episode

    # Simkl-native cour numbers — preserved before menu season/episode overwrites in milling.
    native_episode = ep_num
    native_season = episode.get("season")
    if native_episode is not None:
        info["anime_episode"] = int(native_episode)
    if native_season is not None:
        info["anime_season"] = int(native_season)
    elif native_episode is not None and episode.get("type") != "special":
        info.setdefault("anime_season", 1)

    ep_ids = episode.get("ids") or {}
    _apply_external_ids(info, ep_ids)

    if episode.get("type") == "special":
        info["episode_type"] = "special"


def inherit_show_fields(episode_info: dict[str, Any], show_info: dict[str, Any]) -> None:
    """Copy show-level fields onto episode info for scrapers — never replace Simkl episode metadata."""
    if not episode_info or not show_info:
        return

    from resources.lib.simkl.ids import parent_show_simkl_id

    show_simkl_id = parent_show_simkl_id(show_info) or show_info.get("simkl_id")
    if show_simkl_id is not None:
        episode_info.setdefault("simkl_show_id", int(show_simkl_id))
        tvshow = episode_info.setdefault("tvshow", {})
        if isinstance(tvshow, dict):
            tvshow.setdefault("simkl_id", int(show_simkl_id))

    show_ids = show_info.get("ids") if isinstance(show_info.get("ids"), dict) else {}

    if show_info.get("title") and not episode_info.get("tvshowtitle"):
        episode_info["tvshowtitle"] = show_info["title"]
    if show_info.get("year") is not None:
        episode_info.setdefault("tvshow.year", show_info.get("year"))
    if show_info.get("runtime") is not None and not episode_info.get("runtime"):
        episode_info["runtime"] = show_info.get("runtime")
    if show_info.get("is_airing") is not None:
        episode_info.setdefault("is_airing", show_info.get("is_airing"))
    if show_info.get("season_count") is not None:
        episode_info.setdefault("season_count", show_info.get("season_count"))
    if show_info.get("episode_count") is not None:
        episode_info.setdefault("episode_count", show_info.get("episode_count"))
    if show_info.get("country_origin") and not episode_info.get("country_origin"):
        episode_info.setdefault("country_origin", show_info.get("country_origin"))
    if show_info.get("aliases") and not episode_info.get("aliases"):
        episode_info.setdefault("aliases", show_info.get("aliases"))
    for title_key in ("title_en", "title_romaji"):
        if show_info.get(title_key) and not episode_info.get(title_key):
            episode_info.setdefault(title_key, show_info[title_key])
    if show_info.get("studio") and not episode_info.get("studio"):
        episode_info.setdefault("studio", show_info.get("studio"))
    tmdb_show = show_ids.get("tmdb") or show_info.get("tmdb_id")
    if tmdb_show is not None:
        episode_info.setdefault("tmdb_show_id", tmdb_show)
    tvdb_show = show_ids.get("tvdb") or show_info.get("tvdb_id")
    if tvdb_show is not None:
        episode_info.setdefault("tvdb_show_id", tvdb_show)
    imdb_show = show_ids.get("imdb") or show_info.get("imdb_id")
    if imdb_show:
        episode_info.setdefault("tvshow.imdb_id", imdb_show)
    mal_show = show_ids.get("mal") or show_info.get("mal_id")
    if mal_show is not None:
        episode_info.setdefault("mal_show_id", mal_show)
        episode_info.setdefault("mal_id", mal_show)
    anidb_show = show_ids.get("anidb") or show_info.get("anidb_id")
    if anidb_show is not None:
        episode_info.setdefault("anidb_show_id", anidb_show)
    if show_info.get("status") and not episode_info.get("status"):
        episode_info["status"] = show_info["status"]
    if show_info.get("catalog") and not episode_info.get("catalog"):
        episode_info["catalog"] = show_info["catalog"]
    for key in (
        "alt_titles",
        "mapped_tvdb_seasons",
        "relations",
        "anime_part",
        "tvdb_part",
        "en_title",
    ):
        if show_info.get(key) is not None and episode_info.get(key) is None:
            episode_info[key] = show_info[key]


def attach_show_scraper_context(item: dict[str, Any], show_info: dict[str, Any] | None) -> None:
    """Legacy a4kScrapers / hoster fields derived from the parent show row."""
    if not item or not show_info:
        return
    info = item.get("info")
    if isinstance(info, dict):
        inherit_show_fields(info, show_info)
    if show_info.get("season_count") is not None:
        item.setdefault("season_count", show_info["season_count"])
    if show_info.get("episode_count") is not None:
        item.setdefault("episode_count", show_info["episode_count"])
    if show_info.get("is_airing") is not None:
        item.setdefault("is_airing", show_info["is_airing"])
    item["_parent_show_info"] = show_info
    item["showInfo"] = {
        "ids": {
            "imdb": show_info.get("imdb_id"),
            "tvdb": show_info.get("tvdb_id"),
            "tmdb": show_info.get("tmdb_id"),
            "mal": show_info.get("mal_id") or (show_info.get("ids") or {}).get("mal"),
            "anidb": show_info.get("anidb_id") or (show_info.get("ids") or {}).get("anidb"),
        }
    }


# Simkl owns season/episode metadata; external APIs may only gap-fill ids/ratings for art/scraper hooks.
SIMKL_CHILD_SUPPLEMENTAL_INFO_KEYS = (
    "tmdb_id",
    "tvdb_id",
    "imdb_id",
    "imdbnumber",
    "rating",
    "votes",
    "rating.tmdb",
    "rating.tvdb",
    "rating.imdb",
    "rating.trakt",
)


def merge_simkl_child_supplemental_info(target: dict[str, Any], source_info: dict[str, Any] | None) -> None:
    """Fill missing external ids / ratings only — never overwrite Simkl season/episode metadata."""
    if not target or not source_info:
        return
    for key in SIMKL_CHILD_SUPPLEMENTAL_INFO_KEYS:
        if source_info.get(key) is not None and target.get(key) is None:
            target[key] = source_info[key]
    source_ratings = source_info.get("ratings")
    if isinstance(source_ratings, dict):
        ratings = target.setdefault("ratings", {})
        if isinstance(ratings, dict):
            for source_key, block in source_ratings.items():
                if isinstance(block, dict) and source_key not in ratings:
                    ratings[source_key] = block


def merge_episode_supplemental_info(target: dict[str, Any], source_info: dict[str, Any] | None) -> None:
    merge_simkl_child_supplemental_info(target, source_info)


def merge_season_supplemental_info(target: dict[str, Any], source_info: dict[str, Any] | None) -> None:
    merge_simkl_child_supplemental_info(target, source_info)


def simkl_child_external_patch(external: dict[str, Any] | None) -> dict[str, Any]:
    """Reduce external season/episode response to artwork only for caching."""
    if not external:
        return {}
    if external.get("art"):
        return {"art": external["art"]}
    # indexer answers come wrapped: {"tmdb_object": {"art": ...}}
    return {
        key: {"art": value["art"]}
        for key, value in external.items()
        if key.endswith("_object") and isinstance(value, dict) and value.get("art")
    }


def episode_external_patch(external: dict[str, Any] | None) -> dict[str, Any]:
    return simkl_child_external_patch(external)


def season_external_patch(external: dict[str, Any] | None) -> dict[str, Any]:
    return simkl_child_external_patch(external)


# Backwards-compatible alias
EPISODE_SUPPLEMENTAL_INFO_KEYS = SIMKL_CHILD_SUPPLEMENTAL_INFO_KEYS


def ensure_episode_title(info: dict[str, Any]) -> None:
    """Default episode labels when Simkl stubs lack a per-episode name (playback sync)."""
    if not info or info.get("mediatype") != "episode" or info.get("title"):
        return
    title = _unescape(info.get("name"))
    if title:
        info["title"] = title
        info.setdefault("sorttitle", title)
        return
    ep_num = info.get("episode")
    if ep_num is None:
        ep_num = info.get("number")
    if ep_num is None:
        return
    from resources.lib.modules.globals import g

    title = g.get_language_string(30529).format(int(ep_num))
    info["title"] = title
    info.setdefault("sorttitle", title)


def ensure_season_title(info: dict[str, Any]) -> None:
    """Default season labels when Simkl has no per-season name (only Specials is named in API)."""
    if not info or info.get("mediatype") != "season" or info.get("title"):
        return
    season_num = info.get("season")
    if season_num is None:
        return
    if int(season_num) == 0:
        info["title"] = "Specials"
        info.setdefault("sorttitle", "Specials")
        return
    from resources.lib.modules.globals import g

    title = g.get_language_string(30528).format(int(season_num))
    info["title"] = title
    info.setdefault("sorttitle", title)


def _info_has_synopsis(info: dict[str, Any]) -> bool:
    return bool(real_synopsis_text(info))


def is_anime_episode_info(info: dict[str, Any]) -> bool:
    if (info or {}).get("mediatype") != "episode":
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


def ensure_anime_episode_plot_placeholder(info: dict[str, Any]) -> None:
    """Simkl often omits anime episode synopses — give Kodi a readable placeholder."""
    if not info or not is_anime_episode_info(info) or _info_has_synopsis(info):
        return
    from resources.lib.modules.globals import g

    placeholder = g.get_language_string(31079)
    info["plot"] = placeholder
    info["overview"] = placeholder


def finalize_drilldown_menu_info(info: dict[str, Any]) -> None:
    """Season/episode menu rows (TV and anime): local Simkl fields only, no detail HTTP or cour renumber."""
    if not info:
        return

    if info.get("genres") and not info.get("genre"):
        info["genre"] = info["genres"]
    if not info.get("imdb_id") and info.get("mediatype") == "episode":
        for show_key in ("tvshow.imdb_id", "imdb_show_id"):
            show_imdb = info.get(show_key)
            if show_imdb:
                info["imdb_id"] = _normalize_imdb_id(show_imdb)
                break
    if info.get("imdb_id") and not info.get("imdbnumber"):
        info["imdbnumber"] = info["imdb_id"]
    if info.get("title") and not info.get("originaltitle") and info.get("mediatype") in ("movie", "episode"):
        info["originaltitle"] = info["title"]
    if info.get("country") and not info.get("country_origin"):
        info["country_origin"] = str(info["country"]).upper()

    ensure_info_duration(info)
    mt = str(info.get("mediatype") or "").lower()
    if mt in ("season", "episode") and (info.get("catalog") == "anime" or info.get("mal_id")):
        from resources.lib.anime.scrape import is_anime_item, stamp_menu_coordinates_if_missing

        if is_anime_item(info, info):
            show_info = info.get("show_info") if isinstance(info.get("show_info"), dict) else None
            stamp_menu_coordinates_if_missing(info, show_info)
            from resources.lib.anime.display_season import apply_drilldown_anime_display_numbers

            apply_drilldown_anime_display_numbers(info)
    ensure_episode_title(info)
    ensure_season_title(info)
    promote_ratings_for_display(info)


def finalize_playback_info(info: dict[str, Any]) -> None:
    """Last pass before Kodi playback / a4kScrapers — fill gaps Simkl already gave us."""
    if not info:
        return

    if info.get("genres") and not info.get("genre"):
        info["genre"] = info["genres"]
    if not info.get("imdb_id") and info.get("mediatype") == "episode":
        for show_key in ("tvshow.imdb_id", "imdb_show_id"):
            show_imdb = info.get(show_key)
            if show_imdb:
                info["imdb_id"] = _normalize_imdb_id(show_imdb)
                break
    if info.get("imdb_id") and not info.get("imdbnumber"):
        info["imdbnumber"] = info["imdb_id"]
    if info.get("title") and not info.get("originaltitle") and info.get("mediatype") in ("movie", "episode"):
        info["originaltitle"] = info["title"]
    if info.get("country") and not info.get("country_origin"):
        info["country_origin"] = str(info["country"]).upper()

    ensure_info_duration(info)
    mt = str(info.get("mediatype") or "").lower()
    if mt in ("season", "episode"):
        from resources.lib.anime.display_season import (
            ensure_anime_meta_detail_for_info,
        )

        ensure_anime_meta_detail_for_info(info)
    from resources.lib.anime.display_season import apply_anime_kodi_display_numbers

    apply_anime_kodi_display_numbers(info)
    ensure_episode_title(info)
    ensure_season_title(info)
    promote_ratings_for_display(info)
