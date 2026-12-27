"""Pack sources: size per episode, and "pack" as the shown type.

Run: py -3.8 -m resources.lib.modules.test_pack_sources (from plugin.video.prism, Kodi script.module libs on the path)
"""
from resources.lib.common.tools import source_type_display
from resources.lib.modules.getSources import Sources

size = Sources._torrent_filesize
info = {"show_episode_count": 100, "episode_count": 10}
assert size({"package": "show", "size": 5000}, info) == 50
assert size({"package": "season", "size": 5000}, info) == 500
assert size({"package": "single", "size": 5000}, info) == 5000
assert size({"package": "show", "size": 5000, "episode_size": 700}, info) == 700
# An unknown count must not lose the provider's results
assert size({"package": "show", "size": 5000}, {}) == 5000
assert size({"package": "season", "size": 5000}, {"episode_count": None}) == 5000

assert source_type_display({"type": "torrent", "package": "show"}) == "pack"
assert source_type_display({"type": "torrent", "package": "single"}) == "torrent"
assert source_type_display({"type": "hoster"}) == "hoster"
print("ok")
