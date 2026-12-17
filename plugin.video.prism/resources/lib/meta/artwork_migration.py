"""One-shot addon setting migrations for artwork preferences."""
from __future__ import annotations

_MIGRATED_KEY = "settings.artwork_simkl_prefer_migrated_v1"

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


def maybe_migrate_default_artwork_source_to_simkl() -> None:
    try:
        migrate_default_artwork_source_to_simkl()
    except Exception:
        from resources.lib.modules.globals import g

        g.log_stacktrace()