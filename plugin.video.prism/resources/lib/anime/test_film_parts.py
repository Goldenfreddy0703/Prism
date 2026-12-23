"""Assertions for multi-film anime entries (run with python -m resources.lib.anime.test_film_parts)."""
from __future__ import annotations

import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))

from resources.lib.anime.film_parts import base_title, file_matches_part, keep_release, part_context  # noqa: E402

CODE_GEASS = [
    {"type": "episode", "episode": 1, "title": "Initiation", "date": "2017-10-21"},
    {"type": "episode", "episode": 2, "title": "Transgression", "date": "2018-02-10"},
    {"type": "episode", "episode": 3, "title": "Glorification", "date": "2018-05-26"},
    {"type": "special", "episode": 1, "title": "Picture Drama", "date": "2017-10-21"},
]
FIVE_CM = [
    {"type": "episode", "episode": 1, "title": "Cherry Blossom", "date": "2007-02-11"},
    {"type": "episode", "episode": 2, "title": "Cosmonaut", "date": "2007-03-03"},
    {"type": "episode", "episode": 3, "title": "5 Centimeters per Second", "date": "2007-03-03"},
]
KIZU = [
    {"type": "episode", "episode": 1, "title": "Iron-Blooded Arc", "date": "2016-01-08"},
    {"type": "episode", "episode": 2, "title": "Hot-Blooded Arc", "date": "2016-08-19"},
    {"type": "episode", "episode": 3, "title": "Cold-Blooded Arc", "date": "2017-01-06"},
]


def test_base_title() -> None:
    assert base_title("Code Geass: Lelouch of the Rebellion (Movies)") == "Code Geass: Lelouch of the Rebellion"
    assert base_title("Kizumonogatari Part 1: Iron-Blooded") == "Kizumonogatari"
    assert base_title("Mononoke The Movie") == "Mononoke"
    assert base_title("Fate/stay night [Heaven&#039;s Feel]") == "Fate/stay night Heaven's Feel"


def test_part_context() -> None:
    assert part_context(1, "Complete Movie", CODE_GEASS) is None
    assert part_context(2, "Cosmonaut", FIVE_CM) is None, "segments of one film stay one film"
    part = part_context(2, "Transgression", CODE_GEASS)
    assert part == {"number": 2, "count": 3, "title": "Transgression"}, part


def test_keep_release() -> None:
    p1 = part_context(1, "Initiation", CODE_GEASS)
    p2 = part_context(2, "Transgression", CODE_GEASS)
    two = "[Maximus] Code Geass: Lelouch of the Rebellion II - Transgression (2018) [BluRay 1080p x265 10bit AC3 5.1]"
    three = "Code.Geass.Lelouch.of.the.Rebellion.Episode.III.Emperor.2018.1080p.BDRip.AAC5.1.10bits.x265-Rapta"
    one = "[Maximus] Code Geass: Lelouch of the Rebellion I - Initiation (2017) [BluRay 1080p]"
    pack = "[Judas] Code Geass - Hangyaku no Lelouch (Seasons 1-2 + Movies + OVAs) [BD 1080p][Dual-Audio]"
    assert keep_release(two, p2) and not keep_release(three, p2) and not keep_release(one, p2)
    assert keep_release(one, p1) and not keep_release(two, p1)
    assert keep_release(pack, p2), "packs stay; the resolver picks the file"
    assert not keep_release("Code Geass Lelouch of the Rebellion 2017 1080p", p2)
    assert keep_release("Code Geass Lelouch of the Rebellion 2017 1080p", p1)
    k2 = part_context(2, "Hot-Blooded Arc", KIZU)
    assert keep_release("Kizumonogatari - 02 (Nekketsu-hen) [BDRip][720p x264 AAC][MP4]", k2)
    assert keep_release("Kizumonogatari Part 2 - Nekketsu (2016) VOSTFR 1080p BluRay x265 FLAC", k2)
    assert keep_release("[WF] Kizumonogatari (Trilogy) [BD 1080p x265 OPUS]", k2)
    assert keep_release("Something Hot-Blooded 1080p", k2)
    assert keep_release("anything", None)


def test_file_matches_part() -> None:
    k2 = part_context(2, "Hot-Blooded Arc", KIZU)
    assert file_matches_part("Kizumonogatari - 02 (Nekketsu-hen) [1080p].mkv", k2)
    assert not file_matches_part("Kizumonogatari - 01 (Tekketsu-hen) [1080p].mkv", k2)
    assert not file_matches_part("x.mkv", None)


def test_is_other_title() -> None:
    from resources.lib.anime.film_parts import is_other_title, release_titles

    hells = release_titles({"title": "Hells", "title_romaji": "Hells", "aliases": ["Hells Angels"]})
    assert is_other_title("hells paradise - s02 - complete - 2160p hdr ai 2.0 dualdub", hells)
    assert is_other_title("[Cytox] Hell's Paradise S02 1080p CR WEBRip Dual-Audio", hells)
    assert is_other_title("Hells Paradise Jigokuraku 1080p BD", hells)
    assert not is_other_title("[Zero-Raws] Hells (BD 1080p x264 FLAC)", hells)
    assert not is_other_title("Hells.2008.1080p.BluRay.x264", hells)
    assert not is_other_title("Hells Angels 2008 BDRip", hells), "alias continues the title"
    assert is_other_title("[SCY] Hellsing Ultimate (BD 1080p Hi10 FLAC) [Dual-Audio]", hells)
    assert is_other_title("Bubblegum Crisis Tokyo 2040 BD 1080p", release_titles({"title": "Bubble"}))
    assert not is_other_title("Bubble.2022.1080p.NF.WEB-DL", release_titles({"title": "Bubble"}))

    from resources.lib.anime.film_parts import wrong_year
    assert wrong_year("Hell's Angels (1930) [1080p] [BluRay] [YTS]", 2008)
    assert wrong_year("Hells Angels on Wheels 1967 1080p", "2008")
    assert not wrong_year("Hells.2008.BluRay.1080p", 2008)
    assert not wrong_year("[Zero-Raws] Hells (BD 1080p x264 FLAC)", 2008), "no year in the name"
    assert not wrong_year("Kizumonogatari Trilogy 2016-2017 BD", 2017)
    assert not wrong_year("anything 1999", None)
    slime = release_titles({"title": "That Time I Got Reincarnated as a Slime the Movie: Scarlet Bond",
                            "title_romaji": "Gekijouban Tensei Shitara Slime Datta Ken: Guren no Kizuna Hen"})
    assert is_other_title("[Judas] Tensei Shitara Slime Datta Ken (Season 2) [1080p][Dual-Audio]", slime)
    assert is_other_title("That Time I Got Reincarnated as a Slime S03E05 1080p", slime)
    assert not is_other_title("That Time I Got Reincarnated as a Slime the Movie Scarlet Bond 2022 1080p", slime)
    geass = release_titles({"title": "Code Geass: Lelouch of the Rebellion", "scrape_title": "Code Geass: Lelouch of the Rebellion"})
    assert not is_other_title("[Judas] Code Geass - Hangyaku no Lelouch (Seasons 1-2 + Movies + OVAs) [BD 1080p]", geass)
    stranger = release_titles({"title": "Sword of the Stranger", "title_romaji": "Stranger: Mukou Hadan"})
    assert not is_other_title("Sword of the Stranger 2007 1080p BluRay", stranger)
    assert not is_other_title("Stranger Mukou Hadan BD 1080p", stranger)

    from resources.lib.anime.film_parts import names_title
    assert not names_title("TUSHYRAW.25.10.26.AMIRAH.ADARA.4K.MP4", release_titles({"title": "Bubble"}))
    assert not names_title("Metal - Hellsinger [FitGirl Repack]", hells)
    assert names_title("The.Bubble.2022.2160p.NF.WEB-DL", release_titles({"title": "Bubble"}))
    assert names_title("[Judas] Code Geass - Hangyaku no Lelouch (Seasons 1-2 + Movies) [BD 1080p]", geass)
    assert names_title("[SubsPlease] Tensei Shitara Slime Datta Ken Movie - Guren no Kizuna-hen (1080p)", slime)
    assert names_title("[Nep_Blanc] Mushishi Tokubetsu Hen - Hihamu Kage [1080p]",
                       release_titles({"title": "Mushi-shi: The Shadow that Devours the Sun",
                                       "title_romaji": "Mushishi Tokubetsu Hen: Hihamu Kage"}))
    assert names_title("[字幕组] 蟲師 特別篇", hells), "no Latin letters: can't tell, keep"

    from resources.lib.anime.film_parts import best_title_file
    sss = release_titles({"title": "Ghost in the Shell: Stand Alone Complex - Solid State Society"})
    files = ["Ghost in the Shell - The Movie (1995 - 1080p DUAL Audio).mkv",
             "Ghost in the Shell (S.A.C) - Solid State Society OVA (2006 - 1080p DUAL Audio).mkv",
             "Ghost in the Shell (S.A.C) - Solid State Society OVA (2006 - 1080p DUAL Audio).en.srt",
             "Ghost in the Shell 2.0 (2008 - 1080p DUAL Audio).mkv"]
    assert best_title_file(files[:2] + files[3:], sss) == 1
    assert best_title_file(files, sss) is None, "tie: let the user pick"
    assert best_title_file(["01.mkv", "02.mkv"], sss) is None


def test_issue_34() -> None:
    from resources.lib.anime.film_parts import (
        is_other_title, is_parent_only, is_parent_pack, names_title, parent_titles, release_titles, search_aliases, wrong_year,
    )

    assert not wrong_year("[Beatrice-Raws] Death Billiards [BDRip 1920x1080 x264 FLAC]", 2013), "a width is no year"
    assert wrong_year("Hells Angels (1930) [1920x1080]", 2008)
    school = release_titles({"title": "Psychic School Wars", "title_romaji": "Nerawareta Gakuen"})
    assert not is_other_title("[Judas] Nerawareta Gakuen (Psychic School Wars) [BD 1080p]", school)
    assert not is_other_title("[HorribleSubs] Hanamonogatari [1080p].mkv", ["hanamonogatari"])
    assert not is_other_title("Death Parade S01 + Death Billiards 1080p", ["death billiards"])

    # Code Geass (Movies): the TV series carries the same title.
    p1 = {"number": 1, "count": 3, "title": "Initiation", "series": True}
    p2 = {"number": 2, "count": 3, "title": "Transgression", "series": True}
    assert not keep_release("Code Geass: Lelouch of the Rebellion R1 [BD 1080p]", p1)
    assert not keep_release("Code Geass Lelouch of the Rebellion - 02 [1080p]", p2)
    assert keep_release("Code Geass Lelouch of the Rebellion II ~ La Strada ~ [BD 1080p]", p2)
    assert keep_release("Code Geass: Lelouch of the Rebellion (Complete Movie Pack) [BD1080p]", p2)
    assert not file_matches_part("Code Geass - 02 [1080p].mkv", p2)

    mushi = {
        "title": "Mushi-shi: The Shadow that Devours the Sun",
        "title_en": "Mushi-shi: The Shadow that Devours the Sun",
        "title_romaji": "Mushishi Tokubetsu Hen: Hihamu Kage",
        "aliases": ["btc"],
        "relations": [{"title": "Mushishi", "en_title": "Mushi-Shi", "relation_type": "season 1", "anime_type": "tv"}],
    }
    parents, titles = parent_titles(mushi), release_titles(mushi)
    assert parents == ["Mushishi", "Mushi-Shi"], parents
    searched = [a for a in search_aliases(mushi) if a != mushi["title"]]  # scrapers skip the title itself
    assert searched[:3] == ["the shadow that devours the sun", "Mushishi Tokubetsu Hen: Hihamu Kage", "Mushishi"], searched
    assert is_parent_pack("[Judas] Mushishi (Mushi-Shi) (Seasons 1-3 + Movie + Special) [BD 1080p]", parents)
    assert not is_parent_pack("[X] Mushishi S01E05 Special 1080p", parents)
    assert not is_parent_pack("[Maximus] Mushishi S01 (2005) [BluRay 1080p]", parents)
    assert is_parent_only("[a-S] Mushishi (01-26) (1080p)", parents, titles)
    assert not is_parent_only("[Moozzi2] Mushishi Tokubetsu Hen (BD 1920x1080)", parents, titles)
    for name in ("[Maximus] Mushishi: The Shadow That Devours the Sun (2014) [1080p]", "[K] (2014) Mushishi  Hihamu Kage [BDRip]"):
        assert names_title(name, titles) and not is_parent_only(name, parents, titles) and not is_other_title(name, titles), name
    hana = {"title": "Hanamonogatari", "relations": [{"title": "Bakemonogatari", "relation_type": "season 1"}]}
    assert parent_titles(hana) == [], "another title: its packs don't hold this one"


def test_current_episode() -> None:
    # A row saved as "Episode 2" must still find film 2 (issue #34: all three films searched the same).
    from resources.lib.anime.film_parts import current_episode

    raw = [
        {"title": "Making of", "episode": 2, "type": "special", "ids": {"simkl_id": 9}},
        {"title": "Presage Flower", "episode": 1, "type": "episode", "ids": {"simkl_id": 11}, "date": "2017-10-14"},
        {"title": "Lost Butterfly", "episode": 2, "type": "episode", "ids": {"simkl_id": 12}, "date": "2019-01-12"},
    ]
    assert current_episode(raw, 12, None)["title"] == "Lost Butterfly"
    assert current_episode(raw, 999, "2")["title"] == "Lost Butterfly"
    assert current_episode(raw, None, None) is None and current_episode([], 12, 2) is None


def test_part_files() -> None:
    from resources.lib.anime.film_parts import part_files

    part = {"number": 2, "count": 3, "title": "Hot-Blooded Arc", "series": False}
    pack = ["Bakemonogatari 02 - Hitagi Crab, Part 2.mkv", "Kizumonogatari I - Tekketsu-hen.mkv", "Kizumonogatari II - Nekketsu-hen.mkv"]
    assert part_files(pack, part, "Kizumonogatari") == [2]
    assert part_files(["Movie 1.mkv", "Movie 2.mkv"], part, "Kizumonogatari") == [1]


def test_split_part_files() -> None:
    from resources.lib.anime.film_parts import part_files

    part = {"number": 2, "count": 5, "title": "Part 2 of 5", "split": True}
    smol = ["[smol] Monogatari (Season 5) | Hanamonogatari/[smol] Monogatari - S05E0%d (BD).mkv" % n for n in range(1, 6)]
    assert part_files(smol, part, "Hanamonogatari") == [1]
    folders = ["Bakemonogatari, Hanamonogatari/1. Bakemonogatari/02 Hitagi Crab.mkv", "Bakemonogatari, Hanamonogatari/7. Hanamonogatari/02 Suruga Devil.mkv"]
    assert part_files(folders, part, "Hanamonogatari") == [1]
    assert part_files(["Pack/A/02 a.mkv", "Pack/B/02 b.mkv"], part, "Hanamonogatari") == []  # unclear: the user picks
    film = {"number": 2, "count": 3, "title": "Handou", "series": False}
    assert not part_files(["X S01E02.mkv"], film, "X")


def test_franchise_pack() -> None:
    from resources.lib.anime.film_parts import franchise_pack, is_franchise_pack

    relations = [{"title": t} for t in ("Bakemonogatari", "Monogatari Series: Second Season", "Kizumonogatari", "Nisemonogatari")]
    part = franchise_pack({"relations": relations})
    assert part["pack"] == "Monogatari Series"
    for name in (
        "[MTBB] Monogatari Series (BD 1080p) | Bakemonogatari, Kizumonogatari, Nisemonogatari...",
        "[DB] Monogatari Series Complete v2 [10bit BD1080p][HEVC-x265]",
        "Monogatari Series Complete (BDRip 1920x1080) [Bakemonogatari - Zoku Owarimonogatari] Ver. 2",
    ):
        assert is_franchise_pack(name, part), name
    for name in (
        "[MTBB] Monogatari Series Off & Monster Season S1 (BD 1080p)",
        "[X] Monogatari Series Second Season (BD) [Batch]",
        "[X] Monogatari Series - Kizumonogatari [BD]",
        "[ASW] Heike Monogatari (Batch)",
    ):
        assert not is_franchise_pack(name, part), name
    assert franchise_pack({"relations": [{"title": "Mushishi"}]}) == {} and not is_franchise_pack("Mushishi", {})


def test_as_episode() -> None:
    from resources.lib.anime.film_parts import as_episode

    film = {"info": {"mediatype": "movie"}, "catalog": "movie"}
    assert as_episode(film) is film
    part = {**film, "episode_info": {"mediatype": "episode", "episode": 3}}
    assert as_episode(part)["info"]["episode"] == 3 and part["info"]["mediatype"] == "movie"


def test_hide_whole_special() -> None:
    from resources.lib.anime.film_parts import hide_whole_special

    parts = [{"info": {"title": "Part %d of 5" % n, "episode": n + 1}} for n in range(1, 6)]
    special = {"info": {"title": "TV Special", "episode": 1}}
    assert hide_whole_special([special] + parts) == parts
    assert hide_whole_special([special]) == [special]
    film = {"info": {"title": "Complete Movie", "episode": 1}}
    assert hide_whole_special([film] + parts) == [film] + parts


def test_other_movie_pack() -> None:
    from resources.lib.anime.film_parts import keep_release

    part = {"number": 1, "count": 3, "title": "Initiation", "series": True}
    assert not keep_release("Code Geass: Lelouch of the Rebellion R1+R2 + Movie (Resurrection/Fukkatsu) + Extras [BDRip]", part)
    # Both hold one file, Resurrection.
    assert not keep_release("[kmplx] Code Geass: Lelouch of the Rebellion | S01, S02, Movie\uff5c(BD 1080p x265 10-Bit Opus)", part)
    assert not keep_release("[smplstc] Code Geass: Hangyaku no Lelouch (REPLACE)\uff5cR1, R2, Movie\uff5c(BD 1080p)", part)
    assert keep_release("[X] Code Geass S01 + S02 + Movie Pack [BD]", part)
    for name in ("[J] Code Geass (Seasons 1-2 + Movies + OVAs)", "Code Geass Movie: Initiation"):
        assert keep_release(name, part), name
    titles = ["code geass lelouch of the rebellion", "code geass hangyaku no lelouch"]
    assert not keep_release("[Judas] Code Geass - Movie - Fukkatsu no Lelouch [BD 1080p]", part, titles)
    assert keep_release("[X] Code Geass - Hangyaku no Lelouch Movie [BD 1080p]", part, titles)
    assert keep_release("[X] Mononoke Movie (2024) [1080p]", {**part, "title": "The Phantom in the Rain"}, ["mononoke"])


def test_unnumbered_pack() -> None:
    from resources.lib.anime.film_parts import is_wrong_single_file, keep_release

    part = {"number": 3, "count": 3, "title": "Spring Song", "series": False}
    pack = "[Kaleido-SCY] Fate Stay Night Heaven's Feel (BD 1080p Hi10 FLAC) [Dual-Audio]"
    assert keep_release(pack, part) and not keep_release("Fate Stay Night Heavens Feel 2020 1080p", part)
    assert is_wrong_single_file(pack, part) and not is_wrong_single_file(pack, {**part, "number": 1})
    assert not is_wrong_single_file("Heaven's Feel III. spring song.mkv", part) and not is_wrong_single_file("x.mkv", None)


def test_split_special() -> None:
    from resources.lib.anime.film_parts import is_other_title, keep_release, split_part

    raw = [{"title": "TV Special", "episode": 1}] + [{"title": "Part %d of 5" % n, "episode": n + 1} for n in range(1, 6)]
    part = split_part("Part 2 of 5", raw)
    assert part and (part["number"], part["count"]) == (2, 5)
    assert split_part("TV Special", raw)["number"] == 0
    assert split_part("Part 1 of 2", [{"title": "Part 1 of 2"}, {"title": "Part 2 of 2"}]) is None
    assert split_part("Part 1 of 5", raw[:4]) is None
    for name in ("[W]Hanamonogatari_-_01~05[BD]", "[m] Monogatari 01-68 Series (Bakemonogatari Hanamonogatari)", "[D] Hanamonogatari - 01v3 - 05 - Batch", "[A-GX] Hanamonogatari - 02 [1044C74F].mkv"):
        assert keep_release(name, part), name
        assert not is_other_title(name, ["hanamonogatari"], True), name
    for name in ("[D] Hanamonogatari - 01v2 [720p]", "[A] Hanamonogatari - 04 [720p]"):
        assert not keep_release(name, part), name


def main() -> None:
    test_unnumbered_pack()
    test_split_special()
    test_other_movie_pack()
    test_part_files()
    test_split_part_files()
    test_franchise_pack()
    test_hide_whole_special()
    test_as_episode()
    test_current_episode()
    test_issue_34()
    test_base_title()
    test_part_context()
    test_keep_release()
    test_file_matches_part()
    test_is_other_title()
    print("ok: film part tests passed")


if __name__ == "__main__":
    main()
