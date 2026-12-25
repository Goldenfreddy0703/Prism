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


def test_cloud_match_needs_the_right_show() -> None:
    from resources.lib.common import source_utils

    def matches(folder, name, info):
        item = {"folder_name": folder, "name": name}
        return source_utils.cloud_episode_item_matches(
            source_utils.build_cloud_match_title(item),
            episode_regex=source_utils.get_filter_single_episode_fn(info),
            season_regex=source_utils.get_filter_season_pack_fn(info),
            simple_info=info,
            file_title=source_utils.build_cloud_file_title(item),
        )

    solo = {
        "isanime": True,
        "show_title": "Ore dake Level Up na Ken: Arise from the Shadow",
        "show_aliases": ["Solo Leveling Season 2", "Solo Leveling: Arise from the Shadow", "\u4ffa -Arise from the Shadow-"],
        "year": "2025",
        "season_number": "2",
        "episode_number": "10",
        "tvdb_season_number": "2",
        "tvdb_episode_number": "10",
        "tmdb_season": "1",
        "tmdb_episode": "22",
    }
    frieren_file = "Frieren Beyond Journey's End - S01E22 - Future Enemies.mkv"
    assert not matches("Frieren/Season 1", frieren_file, solo), "shares only the word Season"
    assert not matches("The Rising of the Shield Hero Season 1", "S01E22.mkv", {
        **solo, "show_title": "The Eminence in Shadow", "show_aliases": ["The Eminence in Shadow Season 2"],
    }), "shares only The ... Season"
    assert matches("Solo Leveling/Season 1", "S01E22.mkv", solo)
    assert matches("Solo Leveling Season 2", "Solo Leveling - S02E10.mkv", solo)
    assert matches("", "[SubsPlease] Solo Leveling - 10 (1080p).mkv", solo)
    assert not matches("Solo Leveling/Season 1", "S01E21.mkv", solo)

    frieren = {
        **solo,
        "show_title": "Sousou no Frieren",
        "show_aliases": ["Frieren: Beyond Journey's End"],
        "season_number": "1",
        "episode_number": "22",
        "tvdb_season_number": "1",
        "tvdb_episode_number": "22",
    }
    assert matches("Frieren/Season 1", frieren_file, frieren)
    assert matches("", "[Group] Frieren - 22 [1080p].mkv", frieren)


def test_cloud_issue_44() -> None:
    """Aliases in other alphabets, folder numbers and sloppy names (GitHub issue 44)."""
    from resources.lib.common import source_utils

    def matches(info, folder, name):
        item = {"folder_name": folder, "name": name}
        return source_utils.cloud_episode_item_matches(
            source_utils.build_cloud_match_title(item),
            episode_regex=source_utils.get_filter_single_episode_fn(info),
            season_regex=source_utils.get_filter_season_pack_fn(info),
            simple_info=info,
            file_title=source_utils.build_cloud_file_title(item),
            path_parts=source_utils.build_cloud_path_parts(item),
        )

    def show(title, aliases, season, episode, anime=True):
        season, episode = str(season), str(episode)
        return {
            "isanime": anime, "show_title": title, "show_aliases": aliases, "year": "2020",
            "season_number": season, "episode_number": episode,
            "tvdb_season_number": season, "tvdb_episode_number": episode,
        }

    psycho = show("Psycho-Pass 3", ["\u5fc3\u7406\u6d4b\u91cf\u80053"], 3, 5)
    assert not matches(psycho, "One Piece Season 3", "One Piece - 05.mkv"), "alias shrinks to 3"
    assert not matches(psycho, "Psycho-Pass Season 1", "Psycho-Pass - 05.mkv"), "other season"
    assert matches(psycho, "", "[Group] Psycho-Pass 3 - 05 [1080p].mkv")

    clevatess = show("Clevatess II: Majuu no Ou", ["\u30af\u30ec\u30d0\u30c6\u30b9II-\u9b54\u7363-", "Clevatess S2"], 2, 2)
    assert not matches(clevatess, "Kono Subarashii S1+S2", "KonoSuba - S2 - 02.mkv"), "alias shrinks to ii"
    assert not matches(clevatess, "Clevatess Season 2 (01-12)", "Clevatess S2 - 05.mkv"), "pack is not one episode"
    assert not matches(clevatess, "", "Clevatess - 02.mkv"), "season 1"
    assert matches(clevatess, "Clevatess II (01-12)", "Clevatess II/02.mkv")
    assert matches(clevatess, "", "Clevatess.S02E02.1080p.mkv")

    mahouka = show("Mahouka Koukou no Rettousei", [], 3, 1)
    assert matches(mahouka, "", "Mahouka Kokou no Retousei S3 - 01.mkv"), "typos"
    assert not matches(mahouka, "", "Mahouka Koukou no Yuutousei - 01.mkv"), "spin-off"

    # Real files from the second report: checksums, "v2", "S2", extras and one pack with two seasons.
    psycho_pack = "[SCY] Psycho-Pass (BD 1080p Hi10 FLAC) [Dual-Audio]"
    first = show("Psycho-Pass", ["PSYCHO-PASS"], 1, 8)
    assert matches(first, psycho_pack, "[SCY] Psycho-Pass - 08 (BD 1080p Hi10 FLAC) [275F0EDE].mkv")
    assert not matches(first, psycho_pack, "[SCY] Psycho-Pass - 16 (BD 1080p Hi10 FLAC) [69BF6CD8].mkv"), "checksum"
    movie = "[SCY] Psycho-Pass - The Movie v2 (BD 1080p Hi10 FLAC) [3E2DF104].mkv"
    assert not matches(show("Psycho-Pass", [], 1, 2), "", movie), "v2 is not episode 2"
    assert not matches(psycho, psycho_pack, "[SCY] Psycho-Pass - 05 (BD 1080p Hi10 FLAC) [9371E2E6].mkv"), "season 1"

    kono_pack = "[KH] Kono Subarashii Sekai ni Shukufuku wo! S1+S2+OVAs (BD 1080p) [Dual-Audio]"
    kono_title = "[KH] Kono Subarashii Sekai ni Shukufuku wo!"
    kono_one = f"{kono_pack}/{kono_title} S1"
    kono_two = f"{kono_pack}/{kono_title} S2"
    for season, own, other in ((1, kono_one, kono_two), (2, kono_two, kono_one)):
        title = "Kono Subarashii Sekai ni Shukufuku wo!" + (" 2" if season == 2 else "")
        kono = show(title, [], season, 2)
        own_name, other_name = (kono_title, f"{kono_title} 2") if season == 1 else (f"{kono_title} 2", kono_title)
        assert matches(kono, kono_pack, f"{own}/{own_name} - 02 - An Explosion!.mkv")
        assert not matches(kono, kono_pack, f"{other}/{other_name} - 02 - An Explosion!.mkv"), "other season"
        for folder, name in ((kono_one, kono_title), (kono_two, f"{kono_title} 2")):
            assert not matches(kono, kono_pack, f"{folder}/{name} - OVA - Work Of Art!.mkv"), "OVA"
            assert not matches(kono, kono_pack, f"{folder}/Extras/NC/NCED.mkv"), "extras"

    kef_pack = "[kef] Kaguya-sama ~Love is War~ S2 (BD 1080p HEVC FLAC AAC) [Dual-Audio]"
    kaguya = {n: show("Kaguya-sama: Love is War Season 2", [], 2, n) for n in (1, 2, 4)}
    assert matches(kaguya[2], kef_pack, "[kef] Kaguya-sama ~Love is War~ S2 - 02 [223F58F2].mkv")
    assert not matches(kaguya[2], kef_pack, "[kef] Kaguya-sama ~Love is War~ S2 - 11 [62AEB697].mkv"), "S2 is no episode"
    assert not matches(kaguya[4], kef_pack, "[kef] Kaguya-sama ~Love is War~ S2 - 07 [4523F2A4].mkv"), "checksum"
    assert not matches(kaguya[1], kef_pack, "NC/[kef] Kaguya-sama ~Love is War~ S2 - NCED v1.mkv"), "NCED"

    office = show("The Office", [], 3, 7, anime=False)
    assert matches(office, "The Office/Season 3", "3x07 Branch Closing.mkv")
    assert not matches(office, "The Office/Season 3", "3x08.mkv")

    # The folders name the show and season, the file only the episode.
    assert matches(office, "TV/The Office (2005)/Season 3", "07 - Branch Closing.mkv")
    assert matches(office, "The Office/S03", "Episode 7.mkv")
    assert not matches(office, "The Office/Season 3", "08 - Chapter 7.mkv")
    assert not matches(office, "The Office/Season 2", "07.mkv")
    assert not matches(office, "The Office/Season 3/Featurettes", "07 - Deleted Scenes.mkv")
    assert not matches(show("Lost", [], 3, 7, anime=False), "Lost in Space/Season 3", "07.mkv")
    assert matches(psycho, "Psycho-Pass/Season 3", "05 - Rule 3.mkv")
    assert not matches(psycho, "Psycho-Pass/Season 3", "03 - Rule 5.mkv")
    assert not matches(psycho, "Psycho-Pass", "05.mkv"), "no season is season 1"
    assert matches(show("86", [], 1, 4), "86", "86 - 04.mkv")
    assert not matches(show("\u846c\u9001", [], 1, 5), "Bleach", "Bleach - 05.mkv"), "no usable title"

    # Third report: one collection with every Monogatari show, its name lists three of them.
    pack = "Monogatari Series Collection v2.5 [BDRip 1080p FLAC] | Bakemonogatari Kizumonogatari Nisemonogatari"
    bake = {n: show("Bakemonogatari", ["Ghostory"], 1, n) for n in (1, 2, 3)}
    assert matches(bake[3], pack, "01. Bakemonogatari/Bakemonogatari 03 - Mayoi Snail, Part 1.mkv")
    assert not matches(bake[1], pack, "01. Bakemonogatari/Bakemonogatari 03 - Mayoi Snail, Part 1.mkv"), "Part 1"
    assert not matches(bake[1], pack, "03. Nisemonogatari/Nisemonogatari 01 - Karen Bee, Part 1.mkv"), "other show"
    assert not matches(bake[2], pack, "02. Kizumonogatari/Kizumonogatari II - Nekketsu-hen.mkv"), "folder order"
    off_name = "[MTBB] Monogatari Series Off & Monster Season"
    for season in (1, 6):
        off = {n: show("Monogatari Series: Off & Monster Season", ["Monogatari: OMS"], season, n) for n in (4, 6)}
        assert matches(off[4], "[MTBB] Monogatari Series Off", f"{off_name} - 04 (BD 1080p) [76226CBC].mkv"), "Season - 04"
        assert not matches(off[6], "", f"{off_name} - 06.5 (BD 1080p) [FF80C81F].mkv"), "recap"
        assert not matches(off[4], pack, "12. Koyomimonogatari/Koyomimonogatari 04 - Koyomi Water.mkv"), "other show"
    owari = {**show("Owarimonogatari", [], 1, 2), "episode_title": "Sodachi Riddle, Part 1"}
    assert matches(owari, pack, "13. Owarimonogatari/Owarimonogatari 03 - Sodachi Riddle, Part 1.mkv"), "title beats number"
    assert not matches(owari, pack, "13. Owarimonogatari/Owarimonogatari 02 - Ougi Formula, Part 2.mkv")
    assert matches(show("Kaguya-sama: Love is War", [], 1, 5), "Pack/Kaguya-sama Love is War", "Kaguya - 05.mkv"), "short form"


def main() -> None:
    test_cloud_issue_44()
    test_cloud_match_needs_the_right_show()
    test_tmdb_numbers()
    test_menu_not_display_season()
    test_tvdb_menu_fallback()
    test_non_anime_empty_cour()
    test_franchise_part_grouping()
    print("ok: scrape coordinate tests passed")


if __name__ == "__main__":
    main()