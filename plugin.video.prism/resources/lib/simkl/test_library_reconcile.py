"""A title that moved lists on Simkl is moved here too, even when the library filters hide it.

Run: cd plugin.video.prism && py -3.8 -m resources.lib.simkl.test_library_reconcile (Kodi script.module libs on PYTHONPATH).
"""
import sqlite3
from unittest import mock

from resources.lib.simkl import library_list_sync, library_sort


class Db:
    def __init__(self, remote):
        self.con = sqlite3.connect(":memory:")
        self.con.row_factory = sqlite3.Row
        self.con.execute("CREATE TABLE shows (simkl_id INTEGER, catalog TEXT, simkl_status TEXT)")
        self.con.executemany(
            "INSERT INTO shows VALUES (?, 'anime', ?)", [(1, "watching"), (2, "watching"), (3, "watching")]
        )
        self.simkl_api = mock.Mock()
        self.simkl_api.get_all_items.return_value = remote

    def fetchall(self, sql, params=()):
        return [dict(row) for row in self.con.execute(sql, params)]

    def fetchone(self, sql, params=()):
        return next(iter(self.fetchall(sql, params)), None)

    def set_simkl_status(self, simkl_id, catalog, status):
        self.con.execute("UPDATE shows SET simkl_status=? WHERE simkl_id=? AND catalog=?", (status, simkl_id, catalog))

    def statuses(self):
        return {row["simkl_id"]: row["simkl_status"] for row in self.fetchall("SELECT * FROM shows")}


def entry(simkl_id, status):
    return {"status": status, "show": {"ids": {"simkl": simkl_id}}}


def main() -> None:
    # 1 is still on Watching, 2 was finished, 3 was removed from the account.
    db = Db({"anime": [entry(1, "watching"), entry(2, "completed")]})
    assert library_list_sync._local_status_simkl_ids(db, "anime", "watching") == {1, 2, 3}
    library_list_sync._move_to_remote_status(db, "anime", "watching", {2, 3})
    assert db.statuses() == {1: "watching", 2: "completed", 3: None}

    offline = Db(None)
    library_list_sync._move_to_remote_status(offline, "anime", "watching", {2, 3})
    assert offline.statuses() == {1: "watching", 2: "watching", 3: "watching"}

    # An episode marked unwatched here counts before Simkl's own totals follow.
    finished = {"watched_episodes_count": 12, "total_episodes_count": 12}
    assert library_sort._is_finished_title(finished, "anime")
    assert not library_sort._is_finished_title({**finished, "unwatched_episodes": 1}, "anime")


if __name__ == "__main__":
    main()
    print("ok")
