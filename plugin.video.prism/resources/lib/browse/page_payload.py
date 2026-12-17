"""Browse list payload helpers."""
from __future__ import annotations


def _normalize_thin_items(catalog: str, items: list[dict]) -> list[dict]:
    out: list[dict] = []
    for item in items:
        if not isinstance(item, dict) or item.get("simkl_id") is None:
            continue
        row = dict(item)
        row.setdefault("catalog", item.get("catalog") or catalog)
        out.append(row)
    return out


def _paint_profile_for_payload(source: str, catalog: str) -> str:
    s = (source or "").lower()
    if s.startswith("search"):
        return "search"
    if (
        "genre_slug" in s
        or "tmdb_genre" in s
        or "tenrai_genre" in s
        or s.startswith("genre")
    ):
        return "genre"
    return "browse"
