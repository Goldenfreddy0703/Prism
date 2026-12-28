"""Per-provider enable toggles for runtime metadata APIs."""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from resources.lib.discover.definitions import DiscoverList

_SETTING_BY_PROVIDER = {
    "imdb": "metadata.imdb.enabled",
    "anilist": "metadata.anilist.enabled",
}

# Discover DB queries gated by provider toggles (none currently).

def tmdb_features_enabled() -> bool:
    """Actor search, multi-genre browse, and other TMDB browse APIs (always on; no setting)."""
    return True


def provider_enabled(provider: str) -> bool:
    if provider in ART_SUPPLY:
        return any(art_source_on(provider, art_profile) for art_profile in ("movie", "tvshow", "anime_series"))
    setting_id = _SETTING_BY_PROVIDER.get(provider)
    if not setting_id:
        return True
    from resources.lib.modules.globals import g

    return g.get_bool_setting(setting_id, True)


def external_ids_from_row(row: dict) -> dict[str, object | None]:
    """Resolve external ids from row columns, flat info fields, and nested info.ids."""
    if not isinstance(row, dict):
        return {
            "tmdb_id": None,
            "tvdb_id": None,
            "imdb_id": None,
            "mal_id": None,
            "anilist_id": None,
        }

    info = dict(row.get("info") or {})
    from resources.lib.simkl.ids import sync_flat_ids_from_ids, sync_ids_from_flat

    sync_ids_from_flat(info)
    sync_flat_ids_from_ids(info)

    ids_block = info.get("ids") if isinstance(info.get("ids"), dict) else {}

    return {
        "tmdb_id": info.get("tmdb_id") or row.get("tmdb_id"),
        "tvdb_id": info.get("tvdb_id") or row.get("tvdb_id"),
        "imdb_id": info.get("imdb_id") or row.get("imdb_id"),
        "mal_id": info.get("mal_id") or row.get("mal_id") or ids_block.get("mal"),
        "anilist_id": info.get("anilist_id") or row.get("anilist_id") or ids_block.get("anilist"),
    }


def gapfill_provider_available_for_row(row: dict) -> bool:
    if not isinstance(row, dict):
        return False
    from resources.lib.meta.artwork import artwork_profile_for_row, provider_media_type

    art_profile = artwork_profile_for_row(row)
    media_type = provider_media_type(art_profile)
    if cast_gapfill_available(row, media_type):
        return True
    return art_gapfill_available(row, media_type)


def preferred_art_source_for_row(row: dict, media_type: str) -> int:
    """Resolve effective artwork preference (Fanart/TMDb/TVDB/Simkl-only) for a list row."""
    from resources.lib.meta.artwork import (
        PROFILE_ANIME_MOVIE,
        PROFILE_ANIME_SERIES,
        artwork_profile_for_row,
    )

    art_profile = artwork_profile_for_row(row, default_media_type=media_type)
    if art_profile not in (PROFILE_ANIME_MOVIE, PROFILE_ANIME_SERIES):
        art_profile = "movie" if media_type == "movie" else "tvshow"
    return main_art_source(art_profile)


def cast_gapfill_available(row: dict, media_type: str) -> bool:
    if not isinstance(row, dict):
        return False
    ids = external_ids_from_row(row)
    if provider_enabled("imdb") and ids.get("imdb_id"):
        return True
    from resources.lib.meta.artwork import PROFILE_ANIME_MOVIE, PROFILE_ANIME_SERIES, artwork_profile_for_row

    art_profile = artwork_profile_for_row(row, default_media_type=media_type)
    if art_profile in (PROFILE_ANIME_MOVIE, PROFILE_ANIME_SERIES) and provider_enabled("anilist"):
        if ids.get("mal_id") or ids.get("anilist_id"):
            return True
    preferred = preferred_art_source_for_row(row, media_type)
    if preferred == ART_SIMKL:
        return False
    if media_type == "movie":
        if art_source_on("tmdb", art_profile) and ids.get("tmdb_id"):
            return True
        if art_source_on("tvdb", art_profile) and ids.get("tvdb_id"):
            return True
        return False
    if preferred == ART_TVDB and ids.get("tvdb_id"):
        return True
    if preferred == ART_TMDB and ids.get("tmdb_id"):
        return True
    if preferred == ART_FANART:
        if art_source_on("tmdb", art_profile) and ids.get("tmdb_id"):
            return True
        if art_source_on("tvdb", art_profile) and ids.get("tvdb_id"):
            return True
    return False


def art_gapfill_available(row: dict, media_type: str = "tvshow") -> bool:
    if not isinstance(row, dict):
        return False
    preferred = preferred_art_source_for_row(row, media_type)
    if preferred == ART_SIMKL:
        return False
    ids = external_ids_from_row(row)
    if preferred == ART_FANART:
        return bool(ids.get("tmdb_id") or ids.get("tvdb_id") or ids.get("imdb_id"))
    if preferred == ART_TMDB:
        return bool(ids.get("tmdb_id"))
    if preferred == ART_TVDB:
        return bool(ids.get("tvdb_id"))
    return False


def advanced_artwork_enabled(media_type: str) -> bool:
    from resources.lib.modules.globals import g

    if media_type in ("anime", "anime_movie", "anime_series"):
        setting_id = "anime.artwork.advanced"
    elif media_type == "movie":
        setting_id = "movie.artwork.advanced"
    else:
        setting_id = "tv.artwork.advanced"
    return g.get_bool_setting(setting_id, False)


def art_option_enabled(setting_id: str, media_type: str, default: bool = True) -> bool:
    """Advanced artwork toggles default on when the advanced panel is hidden."""
    scope = media_type
    if media_type in ("anime_movie", "anime_series"):
        scope = "anime"
    if not advanced_artwork_enabled(scope):
        return default
    from resources.lib.modules.globals import g

    return g.get_bool_setting(setting_id, default)


_ART_LIMIT_DEFAULTS = {
    "poster_limit": 1,
    "fanart_limit": 1,
    "keyart_limit": 0,
    "characterart_limit": 0,
}


def art_limit(setting_id: str, scope: str) -> int:
    """Read a poster/fanart/keyart/characterart limit; use defaults when advanced panel is hidden."""
    from resources.lib.modules.globals import g

    fallback_key = setting_id.rsplit(".", 1)[-1]
    default = _ART_LIMIT_DEFAULTS.get(fallback_key, 1)
    if not advanced_artwork_enabled(scope):
        return default
    return g.get_int_setting(setting_id, default)


def discover_db_query_allowed(query_name: str | None) -> bool:
    return True


def discover_list_visible(item: "DiscoverList") -> bool:
    return True


def filter_discover_lists(lists: tuple["DiscoverList", ...]) -> tuple["DiscoverList", ...]:
    return tuple(item for item in lists if discover_list_visible(item))


def notify_tmdb_required() -> None:
    import xbmcgui

    from resources.lib.modules.globals import g

    xbmcgui.Dialog().notification(g.ADDON_NAME, g.get_language_string(30959))


def notify_imdb_required() -> None:
    import xbmcgui

    from resources.lib.modules.globals import g

    xbmcgui.Dialog().notification(g.ADDON_NAME, g.get_language_string(30974))


# Match MetadataHandler ART_* spinner values (Fanart.TV / TMDb / TVDB).
ART_FANART = 0
ART_TMDB = 1
ART_TVDB = 2
ART_SIMKL = 3

_ART_PROVIDER = {
    ART_FANART: "fanart",
    ART_TMDB: "tmdb",
    ART_TVDB: "tvdb",
}


_ART_HOST = {
    ART_FANART: "fanart.tv",
    ART_TMDB: "tmdb.org",
    ART_TVDB: "thetvdb.com",
    ART_SIMKL: "simkl.in",
}


# Image types each source has; Simkl only has one poster, fanart and clearlogo per title.
ART_SUPPLY = {
    "tmdb": {"poster", "fanart", "keyart", "clearlogo"},
    "tvdb": {"poster", "fanart", "banner", "clearart", "clearlogo"},
    "fanart": {
        "poster", "fanart", "keyart", "clearlogo", "banner", "clearart", "landscape", "characterart", "discart",
    },
}


def _settings_prefix(art_profile: str) -> str:
    if art_profile.startswith("anime"):
        return "anime"
    return "movies" if art_profile == "movie" else "tvshows"


def main_art_source(art_profile: str) -> int:
    """The "Main artwork source" of this type; Simkl while Fanart.tv is chosen without an API key."""
    from resources.lib.modules.globals import g

    source = g.get_int_setting(f"{_settings_prefix(art_profile)}.preferedsource", ART_SIMKL)
    if source not in _ART_PROVIDER or (source == ART_FANART and not fanart_art_usable()):
        return ART_SIMKL
    return source


def season_art_source(art_profile: str) -> int:
    """Simkl has no season posters: with extra artwork on they come from TMDB.

    Anime season rows always keep Simkl's: its season numbers are not those of the other sources,
    so the season menu asks anime_season_art_sources() for a matched poster instead.
    """
    if art_profile.startswith("anime"):
        return ART_SIMKL
    source = main_art_source(art_profile)
    if source == ART_SIMKL and advanced_artwork_enabled(art_profile) and art_option_enabled("season.poster", art_profile):
        return ART_TMDB
    return source


def anime_season_art_sources() -> list[int]:
    """Sources to try for an anime season poster: the main one, and with extra artwork on TMDB and TVDB."""
    if not art_option_enabled("anime.season.poster", "anime"):
        return []
    sources = [main_art_source("anime")]
    if advanced_artwork_enabled("anime"):
        sources += [source for source in (ART_TMDB, ART_TVDB) if source not in sources]
    return [source for source in sources if source != ART_SIMKL]


def fill_missing_art(art_profile: str) -> bool:
    from resources.lib.modules.globals import g

    return g.get_bool_setting(f"{_settings_prefix(art_profile)}.artwork.fill", False)


def art_source_on(provider: str, art_profile: str) -> bool:
    """May this source be asked: it is the main one, or the user wants gaps filled or extra artwork."""
    if _ART_PROVIDER.get(main_art_source(art_profile)) == provider:
        return True
    if not (fill_missing_art(art_profile) or advanced_artwork_enabled(art_profile)):
        return False
    return provider != "fanart" or fanart_art_usable()


def fanart_art_usable() -> bool:
    from resources.lib.database.keys import get_api_key

    return bool(get_api_key("Fanart-TV"))


def wanted_art(art_profile: str) -> dict[str, int]:
    """Images per title that are worth asking other sources for when the main source is short of them."""
    fill = fill_missing_art(art_profile)
    wanted = {"poster": 1, "fanart": 1} if fill else {}
    if advanced_artwork_enabled(art_profile):
        from resources.lib.meta.storage import art_limits

        for key, limit in art_limits(art_profile).items():
            if limit > (0 if fill or key not in ("poster", "fanart") else 1) and key not in ("thumb", "icon"):
                wanted[key] = limit
    return wanted


def poster_from_other_source(art: dict | None, preferred: int, source_blob: dict | None) -> bool:
    """True when the stored poster is not from the preferred source although that source has one."""
    poster = (art or {}).get("poster")
    source_art = (source_blob or {}).get("art") or {}
    host = _ART_HOST[preferred]
    # provider blobs hold a list of images, Simkl a plain URL
    return bool(poster) and host in str(source_art.get("poster")) and host not in str(poster)


def is_external_art(value) -> bool:
    """True for an image (URL or image list) that came from TMDB, TVDB or Fanart.tv."""
    return any(_ART_HOST[source] in str(value) for source in _ART_PROVIDER)


def simkl_artwork_preferred_for_scope(scope: str) -> bool:
    """True when Simkl is the main artwork source of this scope (movie, tvshow or anime)."""
    return main_art_source(scope) == ART_SIMKL
