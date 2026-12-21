"""Run: cd plugin.video.prism && py -3.8 -m resources.lib.simkl.test_sync_watched_specials (Kodi script.module libs on PYTHONPATH)."""
from resources.lib.simkl.all_items_sync import _library_entry_from_sync_watched, _regular_count

# Shape of POST /sync/watched?extended=episodes,specials for South Park (2026-12-20):
# 337 regular + 35 specials = 372 total; specials arrive as season 0 with their own counts.
item = {
    "result": True, "simkl": 5437, "list": "watching",
    "episodes_total": 372, "episodes_aired": 372, "episodes_to_be_aired": 2, "episodes_watched": 187,
    "seasons": [
        {"number": 0, "episodes_total": 35, "episodes_aired": 35, "episodes_to_be_aired": 0, "episodes_watched": 1,
         "episodes": [{"number": 1, "watched": True}]},
        {"number": 1, "episodes_total": 13, "episodes_watched": 13, "episodes": [{"number": 1, "watched": True}]},
    ],
}
entry = _library_entry_from_sync_watched(item, "tv")
assert entry["total_episodes_count"] == 337, entry
assert entry["watched_episodes_count"] == 186, entry
assert entry["not_aired_episodes_count"] == 2, entry
assert [s["number"] for s in entry["seasons"]] == [0, 1]  # specials' watch flags still applied

# Without a specials season the totals pass through unchanged.
plain = dict(item, seasons=[item["seasons"][1]])
assert _library_entry_from_sync_watched(plain, "tv")["total_episodes_count"] == 372

assert _regular_count({(0, 1), (1, 1), (1, 2)}) == 2
print("ok")
