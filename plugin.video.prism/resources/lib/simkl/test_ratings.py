"""Run: cd plugin.video.prism && py -3.8 -m resources.lib.simkl.test_ratings (Kodi script.module libs on PYTHONPATH)."""
from unittest import mock

from resources.lib.simkl import ratings
from resources.lib.simkl.payloads import info_to_ratings_payload
from resources.lib.simkl.ratings import should_ask

assert should_ask("movie", None, "completed", None)
assert should_ask("movie", "completed", "completed", None)  # rewatched, still unrated
assert not should_ask("movie", None, "completed", 8)
assert should_ask("episode", "watching", "completed", None)  # finale
assert should_ask("episode", None, "completed", None)  # one-episode anime
assert not should_ask("episode", "watching", "watching", None)
assert not should_ask("episode", "completed", "completed", None)  # rewatch: not on every episode
assert not should_ask("episode", "watching", "completed", 9)

# An episode rates its show: the show's id and title, never the episode's.
episode = {
    "mediatype": "episode", "catalog": "tv", "simkl_id": 9, "simkl_show_id": 1,
    "title": "Finale", "tvshowtitle": "The Show", "year": 2020, "season": 1, "episode": 8,
}
(show,) = info_to_ratings_payload(episode, 7, force_show=True)["shows"]
assert (show["ids"]["simkl"], show["title"], show["rating"]) == (1, "The Show", 7)


def status_applied(stored):
    response = {"added": {"statuses": [{"response": {"status": "completed"}}]}}
    with mock.patch("resources.lib.indexers.simkl.SimklAPI") as api, mock.patch.object(
        ratings, "stored_status_and_rating", return_value=(stored, None)
    ), mock.patch.object(ratings, "apply_local_library_status") as apply, mock.patch.object(
        ratings, "_persist"
    ), mock.patch.object(ratings, "_finish"):
        api.return_value.add_ratings.return_value = response
        ratings.rate(episode, 7)
    return apply.called


assert status_applied("watching")
assert not status_applied("completed")  # re-applying it would date every episode as watched today

print("ok")
