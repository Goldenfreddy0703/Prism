"""Resolve Simkl browse payloads to Prism storage catalogs (movie / tv / anime)."""
from __future__ import annotations

from typing import Any

from resources.lib.simkl.ids import secondary_id

# Per-catalog gaps in what Simkl provides. A gap counts as complete, never as a reason to
# refetch detail once ``simkl_detail_checked`` is set.
#   no_season_meta:        no Simkl season objects; the display (cour) season comes from detail
#                          via anime/display_season
#   show_plot_optional:    the show/movie overview is often missing (upcoming anime)
#   episode_plot_optional: episode overviews are often missing
#   english_title_slot:    Simkl detail supplies ``en_title`` for the English title slot
CATALOG_RULES: dict[str, dict[str, bool]] = {
    "anime": {
        "no_season_meta": True,
        "show_plot_optional": True,
        "episode_plot_optional": True,
        "english_title_slot": True,
    },
    "tv": {
        "no_season_meta": False,
        "show_plot_optional": False,
        "episode_plot_optional": False,
        "english_title_slot": False,
    },
    "movie": {
        "no_season_meta": False,
        "show_plot_optional": False,
        "episode_plot_optional": False,
        "english_title_slot": False,
    },
}


def catalog_rule(catalog: str | None, rule: str) -> bool:
    return CATALOG_RULES.get(str(catalog or "tv").lower(), CATALOG_RULES["tv"])[rule]


ANIME_ID_PROVIDERS = ("mal", "anilist", "kitsu", "anidb")


def has_anime_id(info: dict[str, Any] | None) -> bool:
    """The one anime-id rule: any MAL / AniList / Kitsu / AniDB id (info.ids or flat) means anime."""
    if not isinstance(info, dict):
        return False
    return bool(info.get("mal_show_id")) or any(secondary_id(info, p) for p in ANIME_ID_PROVIDERS)


def is_anime_info(info: dict[str, Any] | None) -> bool:
    """True for anime rows: explicit catalog, an anime id, or anime episode coordinates."""
    if not isinstance(info, dict):
        return False
    return info.get("catalog") == "anime" or info.get("anime_episode") is not None or has_anime_id(info)


def info_catalog(info: dict[str, Any] | None) -> str:
    """Storage catalog of an info blob: anime / movie / tv."""
    if is_anime_info(info):
        return "anime"
    if isinstance(info, dict) and (info.get("catalog") == "movie" or info.get("mediatype") == "movie"):
        return "movie"
    return "tv"


def simkl_anime_type(item: dict[str, Any]) -> str | None:
    raw = item.get("anime_type") or item.get("animeType")
    if raw is None:
        return None
    text = str(raw).strip().lower()
    return text or None


def is_anime_movie_item(item: dict[str, Any], list_catalog: str = "") -> bool:
    """True when Simkl marks an anime catalog entry as a standalone film."""
    if simkl_anime_type(item) == "movie":
        return True
    simkl_type = str(item.get("type") or item.get("endpoint_type") or "").lower()
    if list_catalog == "anime" and simkl_type in ("movie", "movies"):
        return True
    return False


def catalog_from_simkl_url(url: str | None) -> str | None:
    """Infer movie / tv / anime from Simkl path (CDN ``url`` or website URL)."""
    if not url:
        return None
    path = str(url).strip().lower()
    if "/anime/" in path:
        return "anime"
    if "/movies/" in path or path.startswith("movies/"):
        return "movie"
    if "/tv/" in path or path.startswith("tv/"):
        return "tv"
    return None


def resolve_item_catalog(item: dict[str, Any], list_catalog: str) -> str:
    """Map a Simkl row + browse context to movie, tv, or anime storage catalog."""
    url_catalog = catalog_from_simkl_url(item.get("url"))
    # Anime films are stored under catalog=anime (shows row), not the Movies hub.
    if is_anime_movie_item(item, list_catalog):
        return "anime"
    if url_catalog == "movie" or list_catalog == "movie":
        return "movie"

    # Anime browse/search uses the anime serial tables; Simkl often labels rows type=show.
    if list_catalog == "anime" or url_catalog == "anime":
        return "anime"

    simkl_type = str(item.get("type") or item.get("endpoint_type") or "").lower()
    if simkl_type in ("movie", "movies"):
        return "movie"
    if simkl_type in ("tv", "show"):
        return "tv"
    if simkl_type == "anime":
        return "anime"
    if url_catalog == "tv":
        return "tv"
    if list_catalog in ("movie", "tv", "anime"):
        return list_catalog

    ids = item.get("ids") or {}
    if ids.get("mal") or item.get("anime_type"):
        return "anime"
    return "tv"


def is_anime_movie_info(info: dict[str, Any] | None) -> bool:
    if not isinstance(info, dict):
        return False
    if info.get("mediatype") == "movie" and info.get("catalog") == "anime":
        return True
    if simkl_anime_type(info) == "movie":
        return True
    if str(info.get("type") or "").lower() in ("movie", "movies") and info.get("catalog") == "anime":
        return True
    return False


def is_anime_film_like(info: dict[str, Any] | None) -> bool:
    """Anime film, or a one-episode special / OVA / ONA (Mushi-shi special, Solid State Society): played and scraped as a film."""
    if is_anime_movie_info(info):
        return True
    if simkl_anime_type(info) not in ("special", "ova", "ona"):
        return False
    try:
        return int(info.get("episode_count") or 0) == 1
    except (TypeError, ValueError):
        return False
