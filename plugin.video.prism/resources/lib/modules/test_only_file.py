"""A single file that shortens the show name plays when its release is named after the episode.

Run: py -3.8 -m resources.lib.modules.test_only_file (from plugin.video.prism, Kodi script.module libs on the path)
"""
from unittest import mock

from resources.lib.common import source_utils
from resources.lib.modules.getSources import Sources

SHOW = "Kashita Maryoku wa Revo Barai de Kyousei Choushuu"
RELEASE = "[Erai-raws] Kashita Maryoku wa ~Revo Barai~ de Kyousei Choushuu - 01 [1080p CR WEB-DL AVC AAC][F62F9F16]"


def request(episode, anime=True):
    simple_info = {
        "show_title": SHOW, "show_aliases": ["Magic Repo Man: Dumped by My Party"], "episode_title": "Kicked Out",
        "year": "2026", "country": "JP", "season_number": "1", "episode_number": episode, "absolute_number": episode,
        "no_seasons": "1", "no_episodes": "12", "is_airing": 0, "isanime": anime,
    }
    return simple_info, {"info": {"title": "Kicked Out", "tvshowtitle": SHOW, "season": 1, "episode": int(episode)}}


def pick(file_name, release=RELEASE, episode="1", anime=True):
    simple_info, item = request(episode, anime)
    files = [{"path": name, "size": 1} for name in ([file_name] if isinstance(file_name, str) else file_name)]
    with mock.patch.object(Sources, "_build_simple_show_info", return_value=simple_info):
        return source_utils.only_file_of_episode_release(files, release, item) is not None


assert pick("[Erai-raws] Revo Barai - 01 [1080p CR WEB-DL AVC AAC][F62F9F16].mkv")
assert pick("[Judas] Kashita Maryoku - S01E01.mkv", SHOW + " - S01E01 [1080p]")
assert pick("abc123.mkv", SHOW + " S01E01 1080p", anime=False)
# The file or the release names another episode
assert not pick("[Erai-raws] Revo Barai - 02 [1080p].mkv")
assert not pick("Revo Barai S01E02.mkv")
assert not pick("[Erai-raws] Revo Barai - 01 [1080p].mkv", episode="2")
assert not pick("abc123.mkv", episode="2")
# Another show, no release name, or a choice to make
assert not pick("Revo Barai - 01.mkv", "[Group] Something Else Entirely - 01 [1080p]")
assert not pick("Revo Barai - 01.mkv", None)
assert not pick(["Revo Barai - 01.mkv", "Revo Barai - 01v2.mkv"])

# The number of the file counts, not the "1" in the folder name; episode 5 is the largest file
pack = [{"path": f"{SHOW} [TV-1] [2026] [1080p]/Magic Repo Man - {n:02} (1080p).mkv", "size": n % 6} for n in range(1, 13)]
for wanted in (1, 2, 12):
    info, meta = request(str(wanted))
    assert source_utils.get_best_episode_match_cloud("path", pack, meta, info) is pack[wanted - 1], wanted
print("ok")
