"""Assertions for following the last release (run: py -3.8 -m resources.lib.modules.test_last_played_source)."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest import mock

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))

from resources.lib.modules import helpers, source_sorter  # noqa: E402
from resources.lib.modules import last_played_source as lps  # noqa: E402

AUTO, SOURCE_SELECT, GUIDED = 0, 1, 2
SHOW = 7


def _fake_g(playstyle: int = AUTO, priority: bool = True, last: str = "[Group] Show - 01 [1080p]") -> mock.Mock:
    settings = {
        lps._PACK_SETTING: json.dumps({"show_id": str(SHOW), "debrid_provider": "torbox"}),
        lps._SETTING_ID: last,
        lps._SHOW_ID_SETTING: str(SHOW),
    }
    fake_g = mock.Mock(MEDIA_EPISODE="episode", MEDIA_MOVIE="movie")
    fake_g.get_setting.side_effect = lambda key, *_: settings.get(key)
    fake_g.get_int_setting.side_effect = lambda key, *_: playstyle if key == lps._PLAYSTYLE_EPISODES else 0
    fake_g.get_float_setting.return_value = 0
    fake_g.get_bool_setting.side_effect = lambda key, *_: priority and key == lps._PRIORITY_SETTING
    fake_g.get_runtime_setting.return_value = last
    return fake_g


def test_only_guided_reuses_the_pack() -> None:
    for playstyle, priority, reuses in (
        (AUTO, True, False),
        (SOURCE_SELECT, True, False),
        (GUIDED, True, True),
        (GUIDED, False, True),
    ):
        with mock.patch.object(lps, "g", _fake_g(playstyle, priority)):
            assert (lps.saved_pack_for_show(SHOW) is not None) == reuses, (playstyle, priority)


def _sorted_titles(
    titles: list[str],
    *,
    playstyle: int = AUTO,
    priority: bool = True,
    show_id: int = SHOW,
    restarted: bool = False,
) -> list[str]:
    """Titles in the order the real sort gives them, for episode 2 of a show."""
    fake_g = _fake_g(playstyle, priority)
    if restarted or show_id != SHOW:  # the closest-name memory is per show and per Kodi session
        fake_g.get_runtime_setting.return_value = None
    item = {"info": {"mediatype": "episode", "simkl_show_id": show_id, "episode": 2, "season": 1}}
    sources = [{"type": "torrent", "release_title": title, "quality": "Unknown"} for title in titles]
    with mock.patch.object(lps, "g", fake_g), mock.patch.object(helpers, "g", fake_g), mock.patch.object(
        source_sorter, "g", fake_g
    ), mock.patch.object(source_sorter, "ensure_migrated"), mock.patch.object(
        source_sorter, "resolve_catalog_from_item_information", return_value="tv"
    ), mock.patch.object(source_sorter, "get_accepted_resolution_set", return_value=set()), mock.patch.object(
        source_sorter, "_sortmethod_defaults", return_value={}
    ):
        return [s["release_title"] for s in helpers.SourcesHelper().sort_sources(item, sources)]


def test_list_follows_the_release() -> None:
    same, other = "[Group] Show - 02 [1080p]", "ZZZ Another Release"
    by_sort = ["Middle", other, same]
    # Digit match goes on top; the rest keeps the user's order. Guided ignores the setting.
    for playstyle, priority, follows in (
        (AUTO, True, True),
        (AUTO, False, False),
        (SOURCE_SELECT, True, True),
        (SOURCE_SELECT, False, False),
        (GUIDED, True, True),
        (GUIDED, False, True),
    ):
        titles = _sorted_titles([same, "Middle", other], playstyle=playstyle, priority=priority)
        assert titles == ([same, "Middle", other] if follows else by_sort), (playstyle, priority)
    assert _sorted_titles([same, "Middle", other], restarted=True) == [same, "Middle", other]
    # A different show: the user's own sort order only.
    assert _sorted_titles([same, "Middle", other], show_id=8) == by_sort
    # No digit match: the closest name is the fallback, also when its length differs.
    close = "[Group] Show - 02 [1080p][AAC]"
    assert _sorted_titles([close, other]) == [close, other]
    assert _sorted_titles([close, other], priority=False) == [other, close]
    assert _sorted_titles([close, other], playstyle=GUIDED, priority=False) == [close, other]
    assert _sorted_titles([close, other], restarted=True) == [other, close]


def test_episode_digits() -> None:
    title = "Show - S1{} [1080p][Group]".format
    for last, current, episode in (
        ("E1", "E2", 2),
        ("E09", "E10", 10),
        ("E9", "E10", 10),
        ("E10", "E9", 9),
        ("E099", "E100", 100),
        ("E99", "E100", 100),
        ("E100", "E101", 101),
    ):
        assert lps.release_titles_match(title(last), title(current), episode), (last, current)
        other = title(current).replace("[Group]", "[Other]")
        assert not lps.release_titles_match(title(last), other, episode), (last, current)
    # One scraper lists the bare title, another the file name.
    assert lps.release_titles_match("[SubsPlease] Show - 02 (720p)", "[SubsPlease] Show - 03 (720p) [BAB6B244].mkv", 3)
    assert not lps.release_titles_match("[SubsPlease] Show - 02 (720p)", "[SubsPlease] Show - 08v2 (720p)", 3)
    assert lps.release_titles_match("Show - 26 (720p)", "Show - 27 (720p)", 3)  # absolute numbers in a later season


if __name__ == "__main__":
    test_episode_digits()
    test_only_guided_reuses_the_pack()
    test_list_follows_the_release()
    print("ok")
