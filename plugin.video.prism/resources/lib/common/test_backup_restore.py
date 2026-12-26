"""Assertions for backup import (run: py -3.8 -m resources.lib.common.test_backup_restore)."""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
from pathlib import Path
from unittest import mock

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))


def test_settings_marker() -> None:
    from resources.lib.common.backup_restore import _is_prism_settings_payload as is_prism

    assert is_prism(b'<settings version="2">\n<setting id="simkl.auth">x</setting></settings>')
    assert not is_prism(b'<settings version="2"><setting id="other">x</setting></settings>')
    assert not is_prism(b"")
    assert not is_prism(None)


def test_deferred_restore_runs_once() -> None:
    from resources.lib.common import backup_restore as br

    with tempfile.TemporaryDirectory() as root:
        userdata = os.path.join(root, "plugin.video.prism")
        os.mkdir(userdata)
        db = Path(userdata, "simklSync.db")
        db.write_bytes(b"live")
        with mock.patch.object(br, "_userdata_path", lambda: userdata), mock.patch.object(
            br, "_normalize_path", lambda p: p.rstrip("/\\")
        ), mock.patch.object(br, "_deferred_restore_path", lambda: os.path.join(root, "deferred")), mock.patch.object(
            br.tools, "validate_path", lambda p: p
        ), mock.patch.object(br, "_read_bytes", lambda p: Path(p).read_bytes()), mock.patch.object(
            br.xbmcvfs, "exists", os.path.isfile
        ), mock.patch.object(br.g, "log", lambda *_: None):
            queued: list = []
            assert br._queue_deferred_file("simklSync.db", b"backup", queued)
            br._write_deferred_manifest(queued)

            # A failed swap keeps the live file and stays queued for the next start.
            with mock.patch.object(br.os, "replace", side_effect=PermissionError):
                assert not br._overwrite_file(str(db), b"backup")
            assert db.read_bytes() == b"live"
            assert os.listdir(userdata) == ["simklSync.db"]

            br.apply_deferred_db_restore()
            assert db.read_bytes() == b"backup"
            assert not os.path.exists(os.path.join(root, "deferred"))

            db.write_bytes(b"newer")
            br.apply_deferred_db_restore()
            assert db.read_bytes() == b"newer"


def test_database_is_locked_while_it_is_copied() -> None:
    from resources.lib.common import backup_restore as br

    with tempfile.TemporaryDirectory() as root:
        path = os.path.join(root, "simklSync.db")
        writer = sqlite3.connect(path, timeout=0)
        writer.execute("CREATE TABLE t(x)")
        writer.commit()

        def read(p):
            try:
                writer.execute("INSERT INTO t VALUES (1)")
            except sqlite3.OperationalError:
                return Path(p).read_bytes()
            raise AssertionError("the database could be changed during the copy")

        with mock.patch.object(br, "_read_bytes", read):
            assert br._read_db_bytes(path).startswith(b"SQLite format 3")
        writer.execute("INSERT INTO t VALUES (1)")  # free again afterwards
        writer.close()

        broken = Path(root, "broken.db")
        broken.write_bytes(b"not a database" * 100)
        with mock.patch.object(br, "_read_bytes", lambda p: Path(p).read_bytes()):
            assert br._read_db_bytes(str(broken)) == broken.read_bytes()


if __name__ == "__main__":
    test_settings_marker()
    test_deferred_restore_runs_once()
    test_database_is_locked_while_it_is_copied()
    print("ok")
