"""Offline assertions for the skip-segment normalizers, chapter classifier and merge (run with python -m)."""
from __future__ import annotations

import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))


def test_introdb_v4_normalize() -> None:
    from resources.lib.skip.introdb import IntroDB

    data = {
        "tvdb_id": 71663,
        "intro": [
            {"start_ms": None, "end_ms": 24716, "confidence": 0.4, "submission_count": 9},
            {"start_ms": 1000, "end_ms": 30000, "confidence": 0.9, "submission_count": 2},
        ],
        "recap": [],
        "credits": [{"start_ms": 0, "end_ms": 5000}, {"start_ms": None, "end_ms": None}],  # "none" markers
        "preview": [{"start_ms": 1300000, "end_ms": None}],
    }
    segments = IntroDB._normalize(data)
    assert segments == [
        {"type": "intro", "start": 1.0, "end": 30.0},
        {"type": "preview", "start": 1300.0, "end": None},
    ], segments


def test_introdb_params_tvdb_first() -> None:
    from resources.lib.skip.introdb import IntroDB

    info = {"mediatype": "episode", "tvdb_show_id": "81189", "tmdb_show_id": 1396, "season": 1, "episode": 2}
    assert IntroDB._build_params(info, 2879.6) == {
        "tvdb_id": 81189, "season": 1, "episode": 2, "duration_ms": 2880000,
    }
    movie = {"mediatype": "movie", "tmdb_id": 27205, "imdb_id": "tt1375666"}
    assert IntroDB._build_params(movie, 0) == {"tmdb_id": 27205}
    assert IntroDB._build_params({"mediatype": "episode", "tvdb_id": 1, "season": 1}, 0) is None
    # Anime: Simkl part 4 ep 3 is TVDB S1E3; the episode's own tvdb id is sent too.
    anime = {
        "mediatype": "episode", "tvdb_show_id": 329822, "season": 4, "episode": 3,
        "tvdb": {"season": 1, "episode": 3}, "ids": {"tvdb": 6012345},
    }
    assert IntroDB._build_params(anime, 0) == {
        "tvdb_id": 329822, "season": 1, "episode": 3, "tvdb_episode_id": 6012345,
    }
    anime["ids"] = {"tvdb": 329822}  # show id leaked into episode ids: not an episode id
    assert "tvdb_episode_id" not in IntroDB._build_params(anime, 0)


def test_skipdb_normalize() -> None:
    from resources.lib.skip.skipdb import SkipDB

    raw = {
        "intro": {"start_ms": 229500, "end_ms": 246500, "match": "agnostic"},
        "recap": {"start_ms": 0, "end_ms": 0, "match": "exact"},  # confirmed none
        "outro": {"start_ms": 3434000, "end_ms": 3500000, "match": "shifted"},
        "preview": {"start_ms": 3500000, "end_ms": 3520000, "match": "out-of-range"},
    }
    assert SkipDB._normalize(raw) == [
        {"type": "intro", "start": 229.5, "end": 246.5},
        {"type": "credits", "start": 3434.0, "end": 3500.0},
    ]
    assert SkipDB._normalize(None) == []
    out_of_range = {k: dict(v, match="out-of-range") for k, v in raw.items()}
    assert SkipDB._normalize(out_of_range) == [{"type": "intro", "start": 229.5, "end": 246.5}]


def test_introdb_app_post_credits() -> None:
    from resources.lib.skip.introdb_app import IntroDBApp

    data = {
        "intro": None,
        "recap": None,
        "outro": {"start_sec": 7000.0, "end_sec": 7600.0},
        "post_credits": {"start_sec": 7400.0, "end_sec": 7500.0},
    }
    assert IntroDBApp._normalize(data) == [{"type": "credits", "start": 7000.0, "end": 7400.0}]
    data["post_credits"] = None
    assert IntroDBApp._normalize(data)[0]["end"] == 7600.0


def test_aniskip_closest_length_and_ed_shift() -> None:
    from resources.lib.skip.aniskip import AniSkip

    results = [
        {"skipType": "op", "interval": {"startTime": 100.0, "endTime": 190.0}, "episodeLength": 1500},
        {"skipType": "op", "interval": {"startTime": 101.0, "endTime": 191.0}, "episodeLength": 1420},
        {"skipType": "mixed-op", "interval": {"startTime": 0.0, "endTime": 300.0}, "episodeLength": 1420},
        {"skipType": "ed", "interval": {"startTime": 1310.0, "endTime": 1400.0}, "episodeLength": 1410},
    ]
    segments = AniSkip._normalize(results, duration=1420.0)
    assert segments == [
        {"type": "intro", "start": 101.0, "end": 191.0},  # dedicated, closest length
        {"type": "credits", "start": 1320.0, "end": 1410.0},  # shifted +10s
    ], segments
    # No duration: old behaviour (longest dedicated interval), no shift.
    assert AniSkip._normalize(results)[1] == {"type": "credits", "start": 1310.0, "end": 1400.0}
    # Length gap above 15s: no shift.
    assert AniSkip._normalize(results, duration=1500.0)[1]["start"] == 1310.0


def test_chapter_classify() -> None:
    from resources.lib.skip.chapters import classify

    cases = {
        "Opening": "intro", "OP": "intro", "op2": "intro", "Intro": "intro", "Opening Credits": "intro",
        "Recap": "recap", "Previously on": "recap",
        "Ending": "credits", "ED": "credits", "End Credits": "credits", "Outro": "credits",
        "Preview": "preview", "Next Episode": "preview",
        "Featured": None, "Episode 1": None, "Chapter 03": None, "Part A": None, "Introduction": None, "": None,
    }
    for name, expected in cases.items():
        assert classify(name) == expected, (name, classify(name))


def test_segment_from_chapter() -> None:
    from resources.lib.skip.chapters import segment_from_chapter

    starts = "0.00000,5.00000,10.00000,90.00000"
    assert segment_from_chapter("Opening", 2, starts, 1000) == {"type": "intro", "start": 50.0, "end": 100.0}
    assert segment_from_chapter("Ending", 4, starts, 1000) == {"type": "credits", "start": 900.0, "end": None}
    assert segment_from_chapter("Episode", 3, starts, 1000) is None
    assert segment_from_chapter("Opening", 9, starts, 1000) is None
    assert segment_from_chapter("Opening", 2, "", 1000) is None
    # Real Kodi 21 Player.Chapters (6-chapter BD, 1421s): start,end pairs, last chapter's end missing.
    kodi = "0.00000,5.48907,5.48907,11.82262,11.82262,42.99774,42.99774,93.17349,93.17349,99.50704"
    op = segment_from_chapter("Opening", 2, kodi, 1421.0)
    assert round(op["start"], 1) == 78.0 and round(op["end"], 1) == 168.0, op
    ed = segment_from_chapter("Ending", 5, kodi, 1421.0)
    assert round(ed["start"], 1) == 1324.0 and round(ed["end"], 1) == 1414.0, ed
    preview = segment_from_chapter("Preview", 6, kodi, 1421.0)
    assert round(preview["start"], 1) == 1414.0 and preview["end"] is None, preview


def test_merge_priority() -> None:
    from resources.lib.skip.collect import merge

    segments, counts = merge([
        ("aniskip", [{"type": "intro", "start": 90.0, "end": 180.0}]),
        ("introdb", [{"type": "intro", "start": 0.0, "end": 60.0}, {"type": "credits", "start": 1300.0, "end": None}]),
        ("skipdb", [{"type": "credits", "start": 1290.0, "end": 1380.0}, {"type": "recap", "start": 0.0, "end": 30.0}]),
        ("introdbapp", []),
    ])
    assert [s["type"] for s in segments] == ["recap", "intro", "credits"], segments
    assert segments[1]["start"] == 90.0 and segments[2]["start"] == 1300.0
    assert counts == {"aniskip": 1, "introdb": 1, "skipdb": 1, "introdbapp": 0}, counts


def test_retry_seconds() -> None:
    import time

    from resources.lib.skip.common import retry_seconds

    assert retry_seconds({"X-RateLimit-Reset": "10"}, None) == 10
    assert retry_seconds({}, {"retry_after": 42}) == 42
    assert 50 <= retry_seconds({"Retry-After": str(int(time.time()) + 60)}, None) <= 61  # epoch value
    assert retry_seconds({"Retry-After": "999999"}, None) == 3600
    assert retry_seconds({}, None) == 300


def main() -> None:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for test in tests:
        test()
    print(f"OK ({len(tests)} tests)")


if __name__ == "__main__":
    main()
