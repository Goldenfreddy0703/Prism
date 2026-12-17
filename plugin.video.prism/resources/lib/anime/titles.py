"""Anime display titles — single entry for list, calendar, and download labels."""
from __future__ import annotations

from typing import Any

from resources.lib.simkl.field_map import (
    ensure_anime_title_slots,
    format_anime_display_name,
    pick_anime_display_title,
    resolve_anime_titles_from_source,
)

__all__ = [
    "ensure_anime_title_slots",
    "format_anime_display_name",
    "pick_anime_display_title",
    "resolve_anime_titles_from_source",
    "prefer_romaji_from_settings",
    "title_language_setting",
]


def title_language_setting() -> int:
    """``general.anime.titlelanguage``: 0 = English, 1 = Romaji. The only reader of this setting."""
    from resources.lib.modules.globals import g

    return g.get_int_setting("general.anime.titlelanguage")


def prefer_romaji_from_settings() -> bool:
    return title_language_setting() == 1


def display_name_for_row(
    info: dict[str, Any],
    *,
    fallback: str | None = None,
    apply_dub: bool = True,
) -> str | None:
    return format_anime_display_name(
        info,
        fallback=fallback,
        prefer_romaji=prefer_romaji_from_settings(),
        apply_dub=apply_dub,
    )
