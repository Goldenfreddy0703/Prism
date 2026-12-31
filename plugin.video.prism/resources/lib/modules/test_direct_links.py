"""Easynews-style links are opened before playback, so a dead one moves on to the next source.

Run: cd plugin.video.prism && py -3.8 -m resources.lib.modules.test_direct_links (Kodi script.module libs on PYTHONPATH).
"""
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from resources.lib.modules import resolver
from resources.lib.modules.resolver import Resolver

LOGIN = "Basic dXNlcjpwYXNz"
hits = []


class Server(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.headers.get("Range"):  # the check of the end of the file
            if self.path == "/slow_end.mkv":
                time.sleep(7)
                return
        else:
            hits.append(self.path)
        code = 200 if self.headers.get("Authorization") == LOGIN else 401
        if self.path == "/dead.mkv":
            code = 404
        elif self.path == "/down.mkv" or (self.path == "/busy.mkv" and hits.count(self.path) == 1):
            code = 503
        elif self.path == "/drops.mkv" and hits.count(self.path) == 1:
            self.close_connection = True
            return
        body = b"" if self.path == "/empty.mkv" else b"x" * 5000
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def main() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"

    def source(name, login=LOGIN):
        url = f"{base}/{name}.mkv|Authorization={login.replace(' ', '%20')}"
        return {"type": "direct", "url": url, "headers": {"Authorization": login}, "release_title": name}

    with mock.patch.object(resolver.g, "log") as log, mock.patch.object(resolver.g, "get_int_setting", return_value=0):
        play = Resolver()
        # (link, starts, requests made): only a busy or dropped connection is tried again.
        for name, starts, requests_made in (
            ("good", True, 1),
            ("busy", True, 2),
            ("drops", True, 2),
            ("dead", False, 1),
            ("down", False, 2),
            ("empty", False, 2),
        ):
            hits.clear()
            item = source(name)
            assert play.resolve_single_source(item, {})[0] == (item["url"] if starts else None), name
            assert len(hits) == requests_made, (name, hits)
        assert play.resolve_single_source(source("good", "Basic wrong"), {})[0] is None

        # The end of the file hangs: Kodi must not ask for it.
        item = source("slow_end")
        assert play.resolve_single_source(item, {})[0] == item["url"] + "&seekable=0"

        # A list of sources moves past the dead ones.
        link, title, _ = play.resolve_multiple_until_valid_link([source("dead"), source("down"), source("good")], {})
        assert title == "good" and link.endswith(LOGIN.replace(" ", "%20"))

        # Local files are not requested.
        local = {"type": "direct", "url": "D:\\films\\a.mkv", "release_title": "a"}
        assert play.resolve_single_source(local, {})[0] == local["url"]
        assert "dXNlcjpwYXNz" not in str(log.call_args_list)  # the login never reaches the log
    server.shutdown()


if __name__ == "__main__":
    main()
    print("ok")
