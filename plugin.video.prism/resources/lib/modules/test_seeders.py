"""Assertions for seeder counts and the Seeders sort rule (run: py -3.8 -m resources.lib.modules.test_seeders)."""
from __future__ import annotations

import sys
from pathlib import Path
from unittest import mock

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))

from resources.lib.gui.windows import sort_select  # noqa: E402
from resources.lib.modules import source_sorter  # noqa: E402
from resources.lib.modules.getSources import Sources  # noqa: E402


def test_count_survives_a_provider_that_does_not_know_it() -> None:
    sources = Sources.__new__(Sources)
    sources.torrent_seeds = {}
    for raw, expected in ((None, 0), ("12", 12), (0, 12), (40, 40), ("N/A", 40), (3, 40)):
        assert sources._known_seeds("hash", sources._torrent_seeds({"seeds": raw})) == expected, raw
    assert sources._known_seeds("other") == 0


def _sorted_titles(reverse: bool) -> list:
    method = sort_select.SORT_METHODS.index("seeds")
    fake_g = mock.Mock(MEDIA_EPISODE="episode")
    fake_g.get_int_setting.side_effect = lambda key, *_: method if key.endswith(".1") else 0
    fake_g.get_bool_setting.side_effect = lambda key, *_: reverse and key.endswith(".1.reverse")
    sorter = source_sorter.SourceSorter.__new__(source_sorter.SourceSorter)
    sorter.mediatype, sorter.catalog = "movie", "movie"
    with mock.patch.object(source_sorter, "g", fake_g):
        sorter._get_sort_methods()
    sources = [
        {"release_title": "few", "seeds": 3},
        {"release_title": "direct"},
        {"release_title": "many", "seeds": 900},
    ]
    return [s["release_title"] for s in sorter._sort_sources(sources)]


def test_sort_by_seeders() -> None:
    assert _sorted_titles(False) == ["many", "few", "direct"]
    assert _sorted_titles(True) == ["direct", "few", "many"]


def test_every_method_has_a_label() -> None:
    assert len(sort_select.SORT_METHODS) == len(sort_select.SORT_OPTIONS["sortmethod"])


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print("ok", name)
