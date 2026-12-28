"""One-shot addon setting migrations for artwork preferences."""
from __future__ import annotations

_MIGRATED_KEY = "settings.artwork_simkl_prefer_migrated_v1"
_FILL_MIGRATED_KEY = "settings.artwork_fill_migrated_v1"

_PREFER_SOURCE_KEYS = (
    "movies.preferedsource",
    "tvshows.preferedsource",
    "anime.preferedsource",
)


def migrate_default_artwork_source_to_simkl() -> None:
    """Move untouched TMDB defaults (1) to Simkl (3) once per profile."""
    from resources.lib.meta.provider_settings import ART_SIMKL, ART_TMDB
    from resources.lib.modules.globals import g

    if g.get_bool_setting(_MIGRATED_KEY, False):
        return
    g.set_setting(_MIGRATED_KEY, "true")
    for key in _PREFER_SOURCE_KEYS:
        raw = g.get_int_setting(key, ART_TMDB)
        if raw in (ART_TMDB, -1):
            g.set_setting(key, str(ART_SIMKL))


def migrate_artwork_switches() -> None:
    """The Enable TMDB/TVDB/Fanart.tv switches became "Fill in missing images" per type (5.2.6)."""
    from resources.lib.meta.provider_settings import ART_SIMKL
    from resources.lib.modules.globals import g

    if g.get_bool_setting(_FILL_MIGRATED_KEY, False):
        return
    old_switches = ("artwork.tmdb.enabled", "artwork.tvdb.enabled", "metadata.fanart.enabled")
    used_other_sources = any(g.get_bool_setting(key, False) for key in old_switches)
    for prefix, advanced in (("movies", "movie"), ("tvshows", "tv"), ("anime", "anime")):
        if used_other_sources:
            g.set_setting(f"{prefix}.artwork.fill", "true")
        elif g.get_int_setting(f"{prefix}.preferedsource", ART_SIMKL) == ART_SIMKL:
            # extra artwork had no effect with Simkl only; left on it would now start asking other sources
            if g.get_bool_setting(f"{advanced}.artwork.advanced", False):
                g.set_setting(f"{advanced}.artwork.advanced", "false")
    g.set_setting(_FILL_MIGRATED_KEY, "true")


def maybe_migrate_default_artwork_source_to_simkl() -> None:
    try:
        migrate_default_artwork_source_to_simkl()
        migrate_artwork_switches()
    except Exception:
        from resources.lib.modules.globals import g

        g.log_stacktrace()