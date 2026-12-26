"""Library changes without a Simkl account stay on the device.

Run: cd plugin.video.prism && py -3.8 -m resources.lib.simkl.test_local_library (Kodi script.module libs on PYTHONPATH).
"""
import sqlite3
from contextlib import nullcontext
from types import SimpleNamespace
from unittest import mock

from resources.lib.gui.simkl_context_menu import SimklContextMenu
from resources.lib.indexers.simkl import SimklAPI
from resources.lib.simkl import library_status, ratings, watch_toggle

WRITES = {
    "add_to_history": "/sync/history",
    "remove_from_history": "/sync/history/remove",
    "add_to_list": "/sync/add-to-list",
    "add_ratings": "/sync/ratings",
    "remove_ratings": "/sync/ratings/remove",
}


def api(token):
    with mock.patch.object(SimklAPI, "_load_settings"):
        client = SimklAPI()
    client.access_token, client.refresh_token = token, None
    client.post_json = mock.Mock(return_value=None)  # what a rejected request returns
    client.get_json = mock.Mock(return_value=None)
    return client


def test_signed_out_never_contacts_simkl() -> None:
    client = api(None)
    with mock.patch("resources.lib.database.session.get_sync_database"), mock.patch(
        "resources.lib.simkl.local_history.note_change"
    ) as note:
        replies = {name: getattr(client, name)({}) for name in WRITES}
    assert note.call_count == len(WRITES)  # offered to Simkl if the user signs in later
    assert client.get_playback("movies") is None
    assert not client.post_json.called and not client.get_json.called
    # Every caller has to read these replies as success, or it skips its local write.
    for key in ("shows", "movies"):
        assert watch_toggle._history_success(replies["add_to_history"], key)
        assert watch_toggle._remove_success(replies["remove_from_history"], key)
        assert SimklContextMenu._remove_success(replies["remove_from_history"], key)
    assert replies["add_to_list"] is not None and replies["remove_ratings"] is not None
    assert ratings._ratings_success(replies["add_ratings"])


def test_signed_in_still_reports_a_rejected_write() -> None:
    client = api("token")
    for name, path in WRITES.items():
        assert getattr(client, name)({"x": 1}) is None
        client.post_json.assert_called_with(path, {"x": 1})


class FakeDb:
    def __init__(self, *, signed_in=False):
        self.con = sqlite3.connect(":memory:")
        self.con.row_factory = sqlite3.Row
        self.con.executescript(
            """
            CREATE TABLE shows(simkl_id, simkl_status, info, last_watched_at);
            CREATE TABLE movies(simkl_id, simkl_status, info, watched);
            CREATE TABLE episodes(simkl_id, simkl_show_id, season, watched, last_watched_at);
            INSERT INTO shows VALUES (1, 'watching', NULL, '2026-12-01');
            INSERT INTO movies VALUES (5, 'completed', NULL, 0);
            INSERT INTO episodes VALUES (10, 1, 1, 1, '2026-12-01'), (11, 1, 1, 0, NULL);
            """
        )
        self.simkl_api = SimpleNamespace(is_authenticated=lambda: signed_in)

    def fetchone(self, sql, params=()):
        row = self.con.execute(sql, params).fetchone()
        return dict(row) if row else None

    def execute_sql(self, sql, params=()):
        for query in sql if isinstance(sql, list) else [sql]:
            self.con.execute(query, params)

    def patch_stored_info(self, table, row_id, *, drop, columns, create):
        assert (table, drop, columns, create) == ("shows", ("last_watched_at",), {"last_watched_at": None}, False)
        self.con.execute("UPDATE shows SET last_watched_at=NULL WHERE simkl_id=?", (row_id,))

    def _st(self):
        return SimpleNamespace(show="shows", episode="episodes")


def dropped(db, info) -> bool:
    with mock.patch("resources.lib.database.session.get_sync_database", return_value=db), mock.patch(
        "resources.lib.database.simkl_sync.serial_sync.serial_profile_scope", lambda *a, **k: nullcontext()
    ), mock.patch.object(library_status, "apply_local_library_status") as apply:
        library_status.drop_local_status_after_unwatch(info)
    if apply.called:
        assert apply.call_args[0][1] is None
    return apply.called


def test_unwatching_the_last_part_leaves_the_list() -> None:
    episode = {"mediatype": "episode", "catalog": "tv", "simkl_id": 10, "simkl_show_id": 1}
    movie = {"mediatype": "movie", "catalog": "movie", "simkl_id": 5}

    db = FakeDb()
    assert not dropped(db, episode), "another episode is still watched"
    db.execute_sql("UPDATE episodes SET watched=0")
    assert dropped(db, episode)
    assert db.fetchone("SELECT last_watched_at FROM shows")["last_watched_at"] is None
    db.execute_sql("UPDATE shows SET simkl_status='plantowatch'")
    assert not dropped(db, episode), "only Watching and Completed follow the watched marks"

    assert dropped(db, movie)
    db.execute_sql("UPDATE movies SET watched=1")
    assert not dropped(db, movie)
    assert not dropped(FakeDb(signed_in=True), movie), "Simkl moves it itself"


if __name__ == "__main__":
    test_signed_out_never_contacts_simkl()
    test_signed_in_still_reports_a_rejected_write()
    test_unwatching_the_last_part_leaves_the_list()
    print("ok")
