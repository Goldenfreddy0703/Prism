"""Assertions for moving on to the next episode (run: py -3.8 -m resources.lib.modules.test_next_episode)."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest import mock
from urllib import parse

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))

from resources.lib.database import cache  # noqa: E402
from resources.lib.modules import helpers, smartPlay  # noqa: E402
from resources.lib.modules.globals import g as real_g  # noqa: E402


class _Playlist(list):
    def __init__(self, episode_ids, position):
        super().__init__()
        self.position = position
        for simkl_id in episode_ids:
            args = parse.quote(json.dumps({"mediatype": "episode", "simkl_id": simkl_id}))
            path = f"plugin://plugin.video.prism/?action=getSources&action_args={parse.quote(args)}"
            self.append(mock.Mock(getPath=mock.Mock(return_value=path)))

    def size(self):
        return len(self)

    def getposition(self):
        return self.position


def test_queue_is_at_requested_episode() -> None:
    for ids, position, requested, expected in (
        ([1, 2, 3], 1, 2, True),
        ([1, 2, 3], -1, 2, False),  # stopped: the old queue is still there, but not playing
        ([1, 2, 3], 0, 2, False),
        ([], 1, 2, False),  # cancelled: the queue is empty, the old position is not
        ([2], 0, 2, True),  # the replay of a freshly seeded queue must not seed again
    ):
        fake_g = mock.Mock(PLAYLIST=_Playlist(ids, position), REQUEST_PARAMS={"action_args": {"simkl_id": requested}})
        fake_g.legacy_params_converter = real_g.legacy_params_converter
        fake_g.legacy_action_args_converter = real_g.legacy_action_args_converter
        with mock.patch.object(smartPlay, "g", fake_g):
            result = smartPlay.SmartPlay.queue_is_at_requested_episode()
        assert result == expected, (ids, position, requested)


def test_failed_resolve_is_tried_again_and_cached_link_is_remembered() -> None:
    source = {"type": "torrent", "release_title": "[Group] Show - 01"}
    item = {"info": {"mediatype": "episode", "simkl_show_id": 7, "episode": 1, "season": 1}}
    store = {}
    fake_g = mock.Mock(MEDIA_EPISODE="episode")
    fake_g.is_pre_scrape.return_value = True
    fake_g.get_bool_runtime_setting.return_value = False
    fake_g.CACHE.get.side_effect = lambda key, **_: store.get(key, cache.CacheBase.NOT_CACHED)
    fake_g.CACHE.set.side_effect = lambda key, value, **_: store.__setitem__(key, value)
    title, limited = source["release_title"], "http://link|seekable=0"
    resolve = mock.Mock(side_effect=[(None, None, None), (limited, title, source), ("http://link", title, source)])
    with mock.patch.object(helpers, "g", fake_g), mock.patch.object(cache, "g", fake_g), mock.patch.object(
        helpers, "Resolver", return_value=mock.Mock(resolve_multiple_until_valid_link=resolve)
    ), mock.patch("resources.lib.modules.last_played_source.save_last_played_source") as save, mock.patch(
        "resources.lib.modules.last_played_source.remember_played_pack"
    ), mock.patch("resources.lib.modules.last_played_source.source_continues_release", return_value=False):
        links = [helpers.Resolverhelper().resolve_silent_or_visible([source], item) for _ in range(4)]
    assert links == [None, limited, "http://link", "http://link"], links
    assert resolve.call_count == 3  # the failure and the link without skipping were not cached, the full link was
    assert save.call_count == 3  # also when the link came from the cache


if __name__ == "__main__":
    test_queue_is_at_requested_episode()
    test_failed_resolve_is_tried_again_and_cached_link_is_remembered()
    print("ok")
