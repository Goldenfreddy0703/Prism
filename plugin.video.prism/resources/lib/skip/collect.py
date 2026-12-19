"""Fetch every enabled skip source in parallel and merge them per segment type."""
from concurrent.futures import ThreadPoolExecutor

from resources.lib.modules.globals import g
from resources.lib.skip.common import sort_segments

# Priority order: the first source with a segment type wins it. Chapter names fill gaps at runtime (player).
SOURCES = (
    ("aniskip", "introdb.aniskip"),  # anime only; returns [] for everything else
    ("introdb", "introdb.introdb"),
    ("skipdb", "introdb.skipdb"),
    ("introdbapp", "introdb.introdbapp"),
)


def _client(name):
    if name == "aniskip":
        from resources.lib.skip.aniskip import AniSkip

        return AniSkip()
    if name == "introdb":
        from resources.lib.skip.introdb import IntroDB

        return IntroDB()
    if name == "skipdb":
        from resources.lib.skip.skipdb import SkipDB

        return SkipDB()
    from resources.lib.skip.introdb_app import IntroDBApp

    return IntroDBApp()


def _fetch(client, item_information, duration):
    try:
        return client.get_segments(item_information, duration) or []
    except Exception:
        g.log_stacktrace()
        return []


def merge(results):
    """results: [(source, segments)] in priority order -> (segments, {source: segments used})."""
    by_type = {}
    counts = {}
    for name, segments in results:
        counts[name] = 0
        for segment in segments:
            if segment["type"] not in by_type:
                by_type[segment["type"]] = segment
                counts[name] += 1
    return sort_segments(list(by_type.values())), counts


def collect_segments(item_information, duration):
    """Merged [{"type","start","end"}] (seconds) for the playing item. duration = file length in seconds."""
    enabled = [name for name, setting in SOURCES if g.get_bool_setting(setting)]
    if not enabled:
        return []
    clients = [(name, _client(name)) for name in enabled]  # import before threading
    with ThreadPoolExecutor(max_workers=len(clients)) as pool:
        futures = [(name, pool.submit(_fetch, client, item_information, duration)) for name, client in clients]
        results = [(name, future.result()) for name, future in futures]
    segments, counts = merge(results)
    g.log(
        "Skip segments: {} -> {}".format(
            " ".join(f"{name}={count}" for name, count in counts.items()),
            ",".join(s["type"] for s in segments) or "none",
        ),
        "debug",
    )
    return segments
