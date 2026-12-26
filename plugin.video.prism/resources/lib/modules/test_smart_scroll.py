"""Assertions for the episode and season list cursor (run: py -3.8 -m resources.lib.modules.test_smart_scroll)."""
from resources.lib.modules.smart_scroll import after_playback_row, fresh_list_row

for has_parent in (True, False):
    start = 0 if has_parent else 1
    assert fresh_list_row([0, 1, 2], current=start, has_parent=has_parent) is None  # nothing watched
    assert fresh_list_row([5, 6], current=start, has_parent=has_parent) == 5  # some watched
    assert fresh_list_row([], current=start, has_parent=has_parent) is None  # all watched
    assert fresh_list_row([0, 5], current=4, has_parent=has_parent) is None  # coming back
assert fresh_list_row([3], current=1, has_parent=True) is None  # back on episode 1 with a ``..`` row

played = [False, False, True, False, False]
assert after_playback_row(played, [False] * 5, finished=False) == 2  # stopped early
assert after_playback_row(played, [False] * 5, finished=True) == 3
assert after_playback_row(played, [False, True, True, True, False], finished=True) == 4  # skips watched
assert after_playback_row(played, [False, True, True, True, True], finished=True) is None  # end of the list
assert after_playback_row([False] * 5, [False] * 5, finished=True) is None  # another list is open
print("ok")
