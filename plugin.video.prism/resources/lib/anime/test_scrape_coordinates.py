"""Lightweight assertions for resolve_scrape_coordinates (run with python -m)."""
from __future__ import annotations

import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))


def test_menu_not_display_season() -> None:
    from resources.lib.anime.scrape import resolve_scrape_coordinates

    ep = {
        "catalog": "anime",
        "season": 4,
        "episode": 3,
        "menu_season": 1,
        "menu_episode": 3,
        "anime_season": 4,
        "anime_episode": 3,
        "tvdb": {"season": 1, "episode": 3},
    }
    c = resolve_scrape_coordinates(ep, {})
    assert c.menu_season == 1, c
    assert c.cour_season == 4, c
    assert c.menu_episode == 3, c


def test_tvdb_menu_fallback() -> None:
    from resources.lib.anime.scrape import resolve_scrape_coordinates

    ep = {
        "catalog": "anime",
        "tvdb": {"season": 1, "episode": 5},
        "anime_episode": 5,
        "anime_season": 2,
    }
    c = resolve_scrape_coordinates(ep, {})
    assert c.menu_season == 1
    assert c.menu_episode == 5
    assert c.cour_season == 2


def test_non_anime_empty_cour() -> None:
    from resources.lib.anime.scrape import resolve_scrape_coordinates

    ep = {"catalog": "tv", "season": 2, "episode": 1}
    c = resolve_scrape_coordinates(ep, {})
    assert c.cour_season is None or c.cour_season == 2


def test_franchise_part_grouping() -> None:
    from resources.lib.anime.franchise_parts import compute_franchise_parts

    details = {
        100: {
            "anime_type": "tv",
            "season": 1,
            "mapped_tvdb_seasons": [1],
            "ids": {"tvdb": 99, "simkl": 100},
            "first_aired": "2019-01-01T00:00:00Z",
            "alt_titles": [],
            "relations": [],
        },
        200: {
            "anime_type": "tv",
            "season": 2,
            "mapped_tvdb_seasons": [1],
            "ids": {"tvdb": 99, "simkl": 200},
            "first_aired": "2020-04-04T17:10:00Z",
            "alt_titles": [],
            "relations": [],
        },
    }

    def fake_collect(anchor_id, anchor_detail):
        return dict(details)

    import resources.lib.anime.franchise_parts as fp

    orig = fp._collect_franchise_details
    fp._collect_franchise_details = fake_collect
    try:
        parts = compute_franchise_parts(200, details[200])
    finally:
        fp._collect_franchise_details = orig

    assert parts[100]["tvdb_part"] == 1
    assert parts[200]["tvdb_part"] == 2
    assert parts[100]["anime_part"] is None
    assert parts[200]["anime_part"] is None


def test_tmdb_numbers() -> None:
    from resources.lib.common.source_utils import _anime_cloud_coordinate_sets
    from resources.lib.simkl.field_map import tmdb_from_episode

    assert tmdb_from_episode({"tmdb": {"season": 1, "episode": 25}}) == (1, 25)
    assert tmdb_from_episode({"tmdb": None}) == (None, None), "Simkl sends tmdb: null for specials"
    assert tmdb_from_episode({"tmdb_season": 2, "tmdb_episode": 41}) == (2, 41)

    jjk = {"tvdb_season_number": "2", "tvdb_episode_number": "1", "tmdb_season": "1", "tmdb_episode": "25"}
    assert ("tmdb", "1", "25") in _anime_cloud_coordinate_sets(jjk)
    naruto = {"tvdb_season_number": "2", "tvdb_episode_number": "1", "tmdb_season": "2", "tmdb_episode": "33"}
    assert all(label != "tmdb" for label, _s, _e in _anime_cloud_coordinate_sets(naruto)), "same season: S02E33 is another TVDB episode"


def main() -> None:
    test_tmdb_numbers()
    test_menu_not_display_season()
    test_tvdb_menu_fallback()
    test_non_anime_empty_cour()
    test_franchise_part_grouping()
    print("ok: scrape coordinate tests passed")


if __name__ == "__main__":
    main()