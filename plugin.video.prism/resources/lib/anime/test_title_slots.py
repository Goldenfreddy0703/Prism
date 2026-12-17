"""Assertions for anime title slots (run: py -3.8 -m resources.lib.anime.test_title_slots)."""
from __future__ import annotations

import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))


def test_resolver_shapes() -> None:
    from resources.lib.simkl.field_map import resolve_anime_titles_from_source as r

    # REST GET /anime/{id} (simkl.apib Demon Slayer): title romaji, en_title English.
    assert r({"title": "Kimetsu no Yaiba", "en_title": "Demon Slayer: Kimetsu no Yaiba"}) == (
        "Demon Slayer: Kimetsu no Yaiba",
        "Kimetsu no Yaiba",
    )
    # REST with en_title null (JJK): English == romaji, but known.
    assert r({"title": "Jujutsu Kaisen", "en_title": None}) == ("Jujutsu Kaisen", "Jujutsu Kaisen")
    # Search with title_en (Cowboy Bebop movie).
    assert r({
        "title": "Cowboy Bebop: Tengoku no Tobira",
        "title_romaji": "Cowboy Bebop: Tengoku no Tobira",
        "title_en": "Cowboy Bebop: Knockin' on Heaven's Door",
    }) == ("Cowboy Bebop: Knockin' on Heaven's Door", "Cowboy Bebop: Tengoku no Tobira")
    # CDN: title English, title_romaji romaji / null.
    assert r({"title": "Demon Slayer", "title_romaji": "Kimetsu no Yaiba"}) == ("Demon Slayer", "Kimetsu no Yaiba")
    assert r({"title": "One Piece", "title_romaji": None}) == ("One Piece", "One Piece")
    # Sync all-items: romaji only, English unknown.
    assert r({"title": "Mononoke-hime"}) == (None, "Mononoke-hime")
    # HTML entities decoded.
    assert r({"title": "Tom &amp; Jerry", "en_title": None}) == ("Tom & Jerry", "Tom & Jerry")


def test_picker() -> None:
    from resources.lib.simkl.field_map import pick_anime_display_title as pick

    both = {"title": "label", "title_en": "Demon Slayer", "title_romaji": "Kimetsu no Yaiba"}
    assert pick(both, prefer_romaji=False) == "Demon Slayer"
    assert pick(both, prefer_romaji=True) == "Kimetsu no Yaiba"
    unknown_en = {"title": "Mononoke-hime", "title_romaji": "Mononoke-hime"}
    assert pick(unknown_en, prefer_romaji=False) == "Mononoke-hime"
    assert pick({"title": "X"}, prefer_romaji=True) == "X"


def test_ensure_never_derives_english() -> None:
    from resources.lib.simkl.field_map import ensure_anime_title_slots

    info = {"title": "Some display label", "title_romaji": "Mononoke-hime"}
    ensure_anime_title_slots(info)
    assert "title_en" not in info and info["title_romaji"] == "Mononoke-hime"


def test_detail_gate() -> None:
    from resources.lib.simkl.detail_gates import anime_title_slots_need_detail as need

    assert need({"catalog": "anime", "title": "Mononoke-hime"})
    assert not need({"catalog": "anime", "title_en": "Jujutsu Kaisen", "title_romaji": "Jujutsu Kaisen"})
    assert not need({"catalog": "anime", "mediatype": "episode", "title": "Ep 1"})
    assert not need({"catalog": "tv", "title": "Simpsons"})


def test_enrich_skips_episode_titles() -> None:
    from resources.lib.simkl.field_map import enrich_info_from_simkl

    ep = {"mediatype": "episode", "catalog": "anime", "title": "The Beginning"}
    enrich_info_from_simkl(ep, {"title": "The Beginning"}, catalog="anime", mediatype="episode")
    assert "title_en" not in ep and "title_romaji" not in ep
    show = {"mediatype": "tvshow"}
    enrich_info_from_simkl(show, {"title": "Kimetsu no Yaiba", "en_title": "Demon Slayer"}, catalog="anime")
    assert show["title_en"] == "Demon Slayer" and show["title_romaji"] == "Kimetsu no Yaiba"


if __name__ == "__main__":
    test_resolver_shapes()
    test_picker()
    test_ensure_never_derives_english()
    test_detail_gate()
    test_enrich_skips_episode_titles()
    print("anime title slot tests: OK")
