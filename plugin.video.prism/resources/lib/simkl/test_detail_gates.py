"""Assertions for the episode-parent detail gate (run: py -3.8 -m resources.lib.simkl.test_detail_gates)."""
from __future__ import annotations

import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))


def _row(info: dict, art: dict | None = None, cast: list | None = None) -> dict:
    row = {"simkl_id": 1, "catalog": "anime", "simkl_object": {"info": info, "art": art or {}}}
    if cast is not None:
        row["cast"] = cast
    return row


def test_episode_parent_gate() -> None:
    from resources.lib.simkl.detail_gates import simkl_detail_needed_for_episode_parent_meta as gate

    poster = {"poster": "p.jpg"}
    thin_anime = {"title": "X", "catalog": "anime", "mal_id": 5}
    # Detail checked, no cast / genres / English title: Simkl has nothing more, so no refetch.
    assert not gate(_row(dict(thin_anime, simkl_detail_checked=True), poster))
    # Detail checked but no poster: still refetch.
    assert gate(_row(dict(thin_anime, simkl_detail_checked=True)))
    # Not checked, no cast: still refetch.
    assert gate(_row(dict(thin_anime, genre=["A"], title_en="X"), poster))
    # Not checked, full row with stored cast: no refetch.
    assert not gate(_row(dict(thin_anime, genre=["A"], title_en="X"), poster, cast=[{"name": "a"}]))


def test_list_gate_per_catalog() -> None:
    """simkl_detail_needed for each catalog: checked + title + poster is final, whatever is missing."""
    from resources.lib.simkl.detail_gates import (
        anime_display_season_detail_needed,
        anime_title_slots_need_detail,
        simkl_detail_needed,
    )

    poster = {"poster": "p.jpg", "fanart": "f.jpg", "clearlogo": "l.png"}
    rows = {
        "anime": {"title": "X", "catalog": "anime", "mal_id": 5, "mediatype": "tvshow"},
        "tv": {"title": "X", "catalog": "tv", "mediatype": "tvshow"},
        "movie": {"title": "X", "catalog": "movie", "mediatype": "movie"},
    }
    for catalog, base in rows.items():
        # No title or poster: always fetch.
        assert simkl_detail_needed(_row(dict(base))), catalog
        assert simkl_detail_needed(_row(dict(base, title=None), poster)), catalog
        # Detail checked with title + poster: never refetch (no plot, no English title, no season).
        assert not simkl_detail_needed(_row(dict(base, simkl_detail_checked=True), poster)), catalog
        # Checked but no poster: still fetch.
        assert simkl_detail_needed(_row(dict(base, simkl_detail_checked=True))), catalog
        # Not checked and no plot: fetch once.
        assert simkl_detail_needed(_row(dict(base), poster)), catalog

    # English title slot is anime-only.
    assert anime_title_slots_need_detail(rows["anime"])
    assert not anime_title_slots_need_detail(rows["tv"])
    assert not anime_title_slots_need_detail(rows["movie"])
    # Display (cour) season gap is anime-only.
    assert anime_display_season_detail_needed(_row(rows["anime"], poster))
    assert not anime_display_season_detail_needed(_row(rows["tv"], poster))


def test_anime_film_totals() -> None:
    from resources.lib.simkl.detail_gates import anime_film_totals_missing as missing

    film = {"catalog": "anime", "anime_type": "movie", "mal_id": 1}
    assert missing(film)
    assert not missing({**film, "total_specials": 0})
    assert not missing({**film, "simkl_detail_checked": True}), "Simkl has no more to give"
    assert not missing({**film, "anime_type": "tv"})


def test_catalog_rules() -> None:
    from resources.lib.simkl.catalog import catalog_rule, info_catalog, is_anime_info

    assert catalog_rule("anime", "no_season_meta") and not catalog_rule("tv", "no_season_meta")
    assert catalog_rule("anime", "episode_plot_optional") and not catalog_rule("tv", "episode_plot_optional")
    assert catalog_rule(None, "english_title_slot") is False  # unknown catalog falls back to tv
    assert is_anime_info({"ids": {"mal": 1}}) and is_anime_info({"anime_episode": 0})
    assert not is_anime_info({"catalog": "tv"}) and not is_anime_info(None)
    # Any anime id means anime: MAL / AniList / Kitsu / AniDB, in info.ids or flat.
    for anime_ids in ({"ids": {"anilist": 5}}, {"ids": {"kitsu": 5}}, {"anidb_id": 5}, {"mal_show_id": 5}):
        assert is_anime_info(dict(anime_ids, catalog="tv")), anime_ids
    assert not is_anime_info({"ids": {"tmdb": 5, "imdb": "tt1"}})
    assert info_catalog({"mediatype": "movie"}) == "movie" and info_catalog({}) == "tv"


if __name__ == "__main__":
    test_episode_parent_gate()
    test_list_gate_per_catalog()
    test_anime_film_totals()
    test_catalog_rules()
    print("ok")
