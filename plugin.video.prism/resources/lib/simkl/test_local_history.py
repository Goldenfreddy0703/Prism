"""Handing the watchlist on this device to Simkl after signing in.

Run: cd plugin.video.prism && py -3.8 -m resources.lib.simkl.test_local_history (Kodi script.module libs on PYTHONPATH).
"""
import json
import sqlite3
from types import SimpleNamespace
from unittest import mock

import xbmcgui

from resources.lib.database.simkl_sync.database import SimklSyncDatabase
from resources.lib.simkl import local_history

xbmcgui.DLG_YESNO_YES_BTN = 11  # missing in the stubs


class FakeDb:
    def __init__(self, account=(), *, reply=None, all_items_ok=True):
        self.con = sqlite3.connect(":memory:")
        self.con.row_factory = sqlite3.Row
        self.con.executescript(
            """
            CREATE TABLE movies(simkl_id, info, watched DEFAULT 0, simkl_status, user_rating, last_watched_at);
            CREATE TABLE shows(simkl_id, info, simkl_status, user_rating, catalog);
            CREATE TABLE episodes(simkl_id, simkl_show_id, season, number, watched DEFAULT 0, last_watched_at);
            """
        )
        local_history.ensure_table(self)
        self.keep_local_bookmarks = False
        self.sent = []
        reply = {"added": {}} if reply is None else reply
        items = {"movies": [{"movie": {"ids": {"simkl": i}}} for k, i in account if k == "movie"],
                 "shows": [{"show": {"ids": {"simkl": i}}} for k, i in account if k == "show"]}

        def write(name):
            def call(body, timeout):
                self.sent.append((name, body))
                return reply(name) if callable(reply) else reply
            return call

        response = SimpleNamespace(json=lambda: items if account else {})  # an empty account answers {}
        self.simkl_api = SimpleNamespace(
            get=lambda *a, **k: response if all_items_ok else None,
            **{n: write(n) for n in ("add_to_history", "add_to_list", "add_ratings")},
        )

    def execute_sql(self, sql, params=()):
        if isinstance(params, list):
            return self.con.executemany(sql, params)
        return self.con.execute(sql, params)

    def fetchall(self, sql, params=()):
        return [dict(r) for r in self.con.execute(sql, params).fetchall()]

    def fetchone(self, sql, params=()):
        return next(iter(self.fetchall(sql, params)), None)

    def add(self, table, **row):
        info = json.dumps({"title": f"T{row['simkl_id']}", "year": 2020, "ids": {"simkl": row["simkl_id"]}})
        row = {**row, **({} if table == "episodes" else {"info": info})}
        self.execute_sql(
            f"INSERT INTO {table} ({','.join(row)}) VALUES ({','.join('?' * len(row))})", tuple(row.values())
        )


def library(**kwargs) -> FakeDb:
    db = FakeDb(**kwargs)
    db.add("movies", simkl_id=1, watched=1, simkl_status="completed", user_rating=8,
           last_watched_at="2026-01-02T03:04:05")
    db.add("movies", simkl_id=2, simkl_status="plantowatch")
    db.add("movies", simkl_id=3)  # only browsed
    db.add("shows", simkl_id=10, simkl_status="watching", catalog="tv")
    db.add("episodes", simkl_id=101, simkl_show_id=10, season=2, number=3, watched=1,
           last_watched_at="2026-01-02T03:04:05Z")
    db.add("episodes", simkl_id=102, simkl_show_id=10, season=2, number=4)
    db.add("shows", simkl_id=20, simkl_status="completed", catalog="anime")
    db.add("episodes", simkl_id=201, simkl_show_id=20, season=2, number=13, watched=1)
    db.add("shows", simkl_id=30, simkl_status="completed", user_rating=9, catalog="tv")  # episodes never opened
    return db


def offer(db, answer: bool, *, everything: bool, numbers=None) -> bool:
    with mock.patch.object(xbmcgui, "Dialog") as dialog, mock.patch.object(
        xbmcgui, "DialogProgressBG", create=True
    ), mock.patch("resources.lib.simkl.payloads._anime_simkl_episode_ids", return_value=numbers or {}):
        dialog.return_value.yesno.return_value = answer
        local_history.offer_upload(db, everything=everything)
        return dialog.return_value.yesno.called


def sent(db, method: str, key: str) -> dict:
    return {i["ids"]["simkl"]: i for name, body in db.sent if name == method for i in body.get(key, [])}


def test_first_account_gets_everything() -> None:
    db = library()
    assert offer(db, True, everything=True, numbers={201: 1})
    assert local_history.send_pending(db)
    movies = sent(db, "add_to_history", "movies")
    assert set(movies) == {1}
    assert (movies[1]["watched_at"], movies[1]["rating"]) == ("2026-01-02T03:04:05Z", 8)
    show = sent(db, "add_to_history", "shows")
    assert show[10]["status"] == "watching"
    assert show[10]["seasons"] == [{"number": 2, "episodes": [{"number": 3, "watched_at": "2026-01-02T03:04:05Z"}]}]
    assert show[30]["status"] == "completed" and "seasons" not in show[30]
    # TVDB season 2 episode 13 is episode 1 of Simkl's own entry.
    anime = sent(db, "add_to_history", "anime")[20]
    assert anime["seasons"] == [{"number": 1, "episodes": [{"number": 1}]}] and "status" not in anime
    assert sent(db, "add_to_list", "movies")[2]["to"] == "plantowatch"
    assert not db.fetchall("SELECT * FROM local_changes") and db.keep_local_bookmarks


def test_anime_without_simkl_numbers_says_they_are_tvdb() -> None:
    db = library()
    offer(db, True, everything=True)
    local_history.send_pending(db)
    anime = sent(db, "add_to_history", "anime")[20]
    assert anime["use_tvdb_anime_seasons"] and anime["seasons"][0]["number"] == 2


def test_the_account_wins() -> None:
    db = library(account=[("movie", 1), ("movie", 2), ("show", 10), ("show", 30)])
    offer(db, True, everything=True)
    local_history.send_pending(db)
    movie = sent(db, "add_to_history", "movies")[1]
    assert "rating" not in movie and "status" not in movie
    shows = sent(db, "add_to_history", "shows")
    assert set(shows) == {10} and "status" not in shows[10]  # 30 without episodes would mark all of it
    assert not sent(db, "add_to_list", "movies")


def test_same_account_only_gets_what_changed() -> None:
    db = library()
    assert not offer(db, True, everything=False)  # nothing touched: no question
    local_history.note_change(db, {"movies": [{"ids": {"simkl": 2}}, {"ids": {"simkl": 3}}]})
    local_history.note_change(db, {"movies": [{"ids": {"simkl": 2}}]})
    assert offer(db, True, everything=False)
    assert [r["simkl_id"] for r in db.fetchall("SELECT * FROM local_changes")] == [2]


def test_no_sends_nothing() -> None:
    db = library()
    local_history.note_change(db, {"shows": [{"ids": {"simkl": 10}}]})
    assert offer(db, False, everything=True)
    assert local_history.send_pending(db) and not db.sent and not db.keep_local_bookmarks


def test_a_failure_keeps_everything_for_the_next_try() -> None:
    for broken in ({"all_items_ok": False}, {"reply": lambda name: None if name == "add_to_list" else {}}):
        db = library(**broken)
        offer(db, True, everything=True)
        before = db.fetchall("SELECT * FROM local_changes")
        assert before and not local_history.send_pending(db)
        assert db.fetchall("SELECT * FROM local_changes") == before and not db.keep_local_bookmarks


def test_first_sync_keeps_local_resume_points() -> None:
    for last_sync, handed_over, deleted in (("1970", False, False), ("2026", False, True), ("2026", True, False)):
        db = SimpleNamespace(activities={"all_activities": last_sync}, base_date="1970",
                             keep_local_bookmarks=handed_over, execute_sql=mock.Mock())
        SimklSyncDatabase.replace_playback_bookmarks(db, "movie", [])
        assert db.execute_sql.called is deleted


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
    print("ok")
