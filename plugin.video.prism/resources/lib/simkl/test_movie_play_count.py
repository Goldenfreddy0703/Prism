"""Run: cd plugin.video.prism && py -3.8 -m resources.lib.simkl.test_movie_play_count (Kodi script.module libs on PYTHONPATH)."""
import sqlite3
from contextlib import nullcontext
from unittest import mock

from resources.lib.database.simkl_sync.movies import SimklSyncDatabase as Movies
from resources.lib.simkl import library_status


class FakeDb:
    """The real movie watch methods on an in-memory table."""

    page_limit = 25
    mark_movie_watched = Movies.mark_movie_watched
    _mark_movie_record = Movies._mark_movie_record
    get_watched_movies = Movies.get_watched_movies

    def __init__(self, watched):
        self.con = sqlite3.connect(":memory:")
        self.con.row_factory = sqlite3.Row
        self.con.execute(
            "CREATE TABLE movies(simkl_id, info, art, tmdb_id, tvdb_id, imdb_id, watched, last_watched_at, "
            "history_cleared, simkl_status)"
        )
        self.con.execute("CREATE TABLE movies_meta(id, type, value)")
        self.con.execute("INSERT INTO movies(simkl_id, watched, simkl_status) VALUES (5, ?, 'completed')", (watched,))

    def fetchall(self, sql, params=()):
        return [dict(row) for row in self.con.execute(sql, params)]

    def fetchone(self, sql, params=()):
        return next(iter(self.fetchall(sql, params)), None)

    def execute_sql(self, sql, params=()):
        self.con.execute(sql, params)

    def _get_datetime_now(self):
        return "2026-12-22T00:00:00"

    def set_simkl_status(self, *args):
        pass


def move_to_completed(db):
    with mock.patch.object(library_status, "_library_db", return_value=db), mock.patch.object(
        library_status, "ensure_library_row", return_value=5
    ), mock.patch("resources.lib.database.simkl_sync.serial_sync.serial_profile_scope", lambda *a: nullcontext()):
        library_status.apply_local_library_status({"mediatype": "movie", "simkl_id": 5, "catalog": "movie"}, "completed")
    return db.fetchone("SELECT watched FROM movies")["watched"]


assert move_to_completed(FakeDb(0)) == 1  # moved to Completed by hand: watched once

played = FakeDb(1)
played.mark_movie_watched(5)  # what the player and Mark as Watched do first
assert move_to_completed(played) == 2  # one more play, not two
assert [row["simkl_id"] for row in played.get_watched_movies(1)] == [5]  # rewatched movies stay in Watch History

print("ok")
