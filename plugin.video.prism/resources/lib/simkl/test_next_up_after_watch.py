"""Run: cd plugin.video.prism && py -3.8 -m resources.lib.simkl.test_next_up_after_watch (Kodi script.module libs on PYTHONPATH)."""
import sqlite3
from contextlib import nullcontext
from types import SimpleNamespace
from unittest import mock

from resources.lib.simkl import episode_catalog_sync, library_status

NOW = "2026-12-22T00:00:00"


class FakeDb:
    def __init__(self, episodes, *, episode_count, unwatched, status=None):
        self.con = sqlite3.connect(":memory:")
        self.con.row_factory = sqlite3.Row
        self.con.execute("CREATE TABLE shows(simkl_id, episode_count, unwatched_episodes, info)")
        self.con.execute("CREATE TABLE episodes(simkl_show_id, season, number, air_date)")
        self.con.execute("INSERT INTO shows VALUES (1, ?, ?, NULL)", (episode_count, unwatched))
        self.con.executemany("INSERT INTO episodes VALUES (1, ?, ?, ?)", episodes)
        self.info = {"status": status}

    def fetchone(self, sql, params=()):
        row = self.con.execute(sql, params).fetchone()
        if row is None:
            return None
        row = dict(row)
        if "info" in row:
            row["info"] = self.info
        return row

    def _st(self):
        return SimpleNamespace(show="shows", episode="episodes")

    def _get_aired_cutoff(self):
        return NOW


def pulls(db, season, number):
    with mock.patch.object(episode_catalog_sync, "_show_row", return_value={}), mock.patch.object(
        episode_catalog_sync, "warm_show_episodes_from_raw_api"
    ) as warm:
        episode_catalog_sync.ensure_following_episode_rows(db, 1, season, number)
    return warm.called


def status_after_watch(db):
    info = {"mediatype": "episode", "simkl_id": 9, "simkl_show_id": 1, "catalog": "tv"}
    with mock.patch("resources.lib.database.session.get_sync_database", return_value=db), mock.patch(
        "resources.lib.database.simkl_sync.serial_sync.serial_profile_scope", lambda *a: nullcontext()
    ), mock.patch.object(library_status, "library_row_id", return_value=1):
        return library_status.resolve_status_after_watch(info)


AIRED = [(1, 1, "2026-12-01"), (1, 2, "2026-12-08")]

# Only the watched episodes + one next episode are stored: watching that one needs the full list.
assert pulls(FakeDb(AIRED, episode_count=12, unwatched=11), 1, 2)
assert not pulls(FakeDb(AIRED, episode_count=12, unwatched=11), 1, 1)  # a later row is stored
assert not pulls(FakeDb(AIRED, episode_count=2, unwatched=1), 1, 2)  # full list stored

# A caught-up show that still airs stays on Watching, as on Simkl.
assert status_after_watch(FakeDb(AIRED, episode_count=2, unwatched=0, status="ended")) == "completed"
assert status_after_watch(FakeDb(AIRED, episode_count=2, unwatched=0)) == "completed"
assert status_after_watch(FakeDb(AIRED, episode_count=2, unwatched=0, status="airing")) == "watching"
assert status_after_watch(FakeDb(AIRED + [(1, 3, "2026-12-29")], episode_count=2, unwatched=0)) == "watching"
assert status_after_watch(FakeDb(AIRED, episode_count=2, unwatched=1, status="ended")) == "watching"
print("ok")
