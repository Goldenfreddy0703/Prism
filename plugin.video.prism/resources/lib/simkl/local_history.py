"""Hand the watchlist kept on this device over to Simkl when the user signs in.

While signed out, ``note_change`` remembers which titles were touched. After sign-in the user is asked
once: Yes stores a ready-made upload per title, and the next sync sends those before it reads anything
from Simkl. A stored upload is only deleted once Simkl has accepted it.
"""
from __future__ import annotations

import json

from resources.lib.modules.globals import g

BATCH_SIZE = 50

_MOVIE_STATE = "(watched > 0 OR simkl_status IS NOT NULL OR user_rating IS NOT NULL)"
_SHOW_STATE = (
    "(simkl_status IS NOT NULL OR user_rating IS NOT NULL OR EXISTS "
    "(SELECT 1 FROM episodes AS e WHERE e.simkl_show_id = shows.simkl_id AND e.watched > 0))"
)


def ensure_table(db) -> None:
    db.execute_sql(
        "CREATE TABLE IF NOT EXISTS local_changes "
        "(kind TEXT NOT NULL, simkl_id INTEGER NOT NULL, payload TEXT, PRIMARY KEY(kind, simkl_id))"
    )


def note_title(db, *, is_movie: bool, simkl_id) -> None:
    """Remember a title that was changed while signed out."""
    if simkl_id:
        db.execute_sql(
            "INSERT INTO local_changes (kind, simkl_id) VALUES (?, ?) ON CONFLICT DO NOTHING",
            ("movie" if is_movie else "show", int(simkl_id)),
        )


def note_change(db, payload: dict) -> None:
    """``note_title`` for every title in a Simkl write body."""
    for key in ("movies", "shows", "anime"):
        for item in payload.get(key) or []:
            note_title(db, is_movie=key == "movies", simkl_id=(item.get("ids") or {}).get("simkl"))


def forget_changes(db) -> None:
    db.execute_sql("DELETE FROM local_changes")


def _titles(db, *, everything: bool) -> list[tuple[str, int]]:
    """Titles to offer: all of them for a first account, else only those touched while signed out."""
    found = []
    for kind, table, state in (("movie", "movies", _MOVIE_STATE), ("show", "shows", _SHOW_STATE)):
        touched = "" if everything else (
            f" AND simkl_id IN (SELECT simkl_id FROM local_changes WHERE kind = '{kind}')"
        )
        rows = db.fetchall(f"SELECT simkl_id FROM {table} WHERE {state}{touched}")
        found += [(kind, int(row["simkl_id"])) for row in rows or []]
    return found


def _utc(value) -> str | None:
    """Stored dates are UTC, but only those that came from Simkl say so."""
    text = str(value or "").strip().replace(" ", "T")
    if not text:
        return None
    return text if text.endswith("Z") or "+" in text else f"{text}Z"


def _dated(item: dict, watched_at) -> dict:
    stamp = _utc(watched_at)
    return {**item, "watched_at": stamp} if stamp else item


def _watched_seasons(db, show_id: int, *, is_anime: bool) -> tuple[list[dict], bool]:
    """Watched episodes per season, and whether anime numbers are still TVDB's."""
    rows = db.fetchall(
        "SELECT simkl_id, season, number, last_watched_at FROM episodes "
        "WHERE simkl_show_id = ? AND watched > 0 ORDER BY season, number",
        (show_id,),
    ) or []
    numbers = {}
    if is_anime and rows:
        from resources.lib.simkl.payloads import _anime_simkl_episode_ids

        numbers = _anime_simkl_episode_ids(show_id)
    seasons: dict[int, dict[int, dict]] = {}
    for row in rows:
        season, number = int(row["season"]), int(row["number"])
        if numbers and season > 0:  # Simkl keeps an anime as one season with its own numbers.
            season, number = 1, numbers.get(int(row["simkl_id"]), number)
        seasons.setdefault(season, {})[number] = _dated({"number": number}, row["last_watched_at"])
    return (
        [{"number": season, "episodes": list(episodes.values())} for season, episodes in seasons.items()],
        is_anime and not numbers,
    )


def build_upload(db, kind: str, simkl_id: int) -> dict | None:
    """Everything the device knows about one title, or None when there is nothing left to send."""
    from resources.lib.database.simkl_sync.serial_access import decode_info_blob
    from resources.lib.simkl.payloads import _base_media, _is_anime

    table = "movies" if kind == "movie" else "shows"
    row = db.fetchone(f"SELECT * FROM {table} WHERE simkl_id = ?", (simkl_id,))
    if not row:
        return None
    info = decode_info_blob(row.get("info"))
    media = _base_media(info)
    media["ids"]["simkl"] = simkl_id
    status, rating = row.get("simkl_status"), row.get("user_rating")
    if kind == "movie":
        key = "movies"
        watched = bool(row.get("watched")) or status == "completed"
        if watched:
            media = _dated(media, row.get("last_watched_at"))
    else:
        is_anime = row.get("catalog") == "anime" or _is_anime(info)
        key = "anime" if is_anime else "shows"
        seasons, tvdb_numbers = _watched_seasons(db, simkl_id, is_anime=is_anime)
        watched = bool(seasons) or status == "completed"
        if seasons:
            media["seasons"] = seasons
            if tvdb_numbers:
                media["use_tvdb_anime_seasons"] = True
            if status == "completed":
                status = None  # Simkl decides from the episodes; more may have aired since.
    if not (watched or status or rating):
        return None
    return {"key": key, "item": media, "watched": watched, "status": status, "rating": rating}


def offer_upload(db, *, everything: bool) -> None:
    """Ask whether the watchlist on this device goes to the account that just signed in."""
    import xbmcgui

    titles = _titles(db, everything=everything)
    if not titles or not xbmcgui.Dialog().yesno(
        g.ADDON_NAME, g.get_language_string(31535), defaultbutton=xbmcgui.DLG_YESNO_YES_BTN
    ):
        forget_changes(db)
        return
    progress = xbmcgui.DialogProgressBG()
    progress.create(g.ADDON_NAME, g.get_language_string(31536))
    try:
        rows = []
        for index, (kind, simkl_id) in enumerate(titles):
            progress.update(int(index * 100 / len(titles)))
            upload = build_upload(db, kind, simkl_id)
            if upload:
                rows.append((kind, simkl_id, json.dumps(upload)))
        forget_changes(db)
        if rows:
            db.execute_sql("INSERT INTO local_changes (kind, simkl_id, payload) VALUES (?, ?, ?)", rows)
    finally:
        progress.close()


def _account_titles(api) -> set[tuple[str, int]] | None:
    """Titles the account already has, or None when Simkl did not answer."""
    from resources.lib.simkl.library import _unwrap_sync_items, sync_entry_media_blob

    response = api.get("/sync/all-items/", extended="simkl_ids_only", timeout=60)
    try:
        payload = response.json() or {} if response is not None else None
    except ValueError:
        payload = None
    if payload is None:
        return None
    return {
        ("movie" if key == "movies" else "show", int(simkl_id))
        for key in ("movies", "shows", "anime")
        for entry in _unwrap_sync_items(payload, key)
        if isinstance(entry, dict)
        for simkl_id in [(sync_entry_media_blob(entry, key).get("ids") or {}).get("simkl")]
        if simkl_id
    }


def _requests(uploads: list[dict], known: list[bool]) -> dict[str, dict]:
    """Request bodies per endpoint. List and rating stay as they are for titles the account has."""
    history: dict = {}
    lists: dict = {}
    ratings: dict = {}
    for upload, in_account in zip(uploads, known):
        key, item = upload["key"], upload["item"]
        status = None if in_account else upload["status"]
        rating = None if in_account else upload["rating"]
        extra = {**({"status": status} if status else {}), **({"rating": rating} if rating else {})}
        if upload["watched"]:
            # A show without episodes means "all of it", which only a completed one may say.
            if "seasons" in item or key == "movies" or status == "completed":
                history.setdefault(key, []).append({**item, **extra})
            continue
        if status:
            lists.setdefault(key, []).append({**item, "to": status})
        if rating:
            ratings.setdefault(key, []).append({**item, "rating": rating})
    return {"add_to_history": history, "add_to_list": lists, "add_ratings": ratings}


def send_pending(db) -> bool:
    """Send what the user agreed to. False when Simkl did not take it all: keep the rest, do not sync."""
    rows = db.fetchall("SELECT kind, simkl_id, payload FROM local_changes WHERE payload IS NOT NULL") or []
    if not rows:
        return True
    api = db.simkl_api
    account = _account_titles(api)
    if account is None:
        return False
    for start in range(0, len(rows), BATCH_SIZE):
        batch = rows[start:start + BATCH_SIZE]
        keys = [(row["kind"], int(row["simkl_id"])) for row in batch]
        bodies = _requests([json.loads(row["payload"]) for row in batch], [key in account for key in keys])
        for method, body in bodies.items():
            if not body:
                continue
            reply = getattr(api, method)(body, timeout=90)
            if reply is None:
                return False
            missing = {kind: found for kind, found in ((reply or {}).get("not_found") or {}).items() if found}
            if missing:
                g.log(f"Simkl does not know some titles from this device: {missing}", "warning")
        db.execute_sql("DELETE FROM local_changes WHERE kind = ? AND simkl_id = ?", keys)
    db.keep_local_bookmarks = True
    g.log(f"Sent {len(rows)} title(s) from this device to Simkl", "info")
    g.notification(g.ADDON_NAME, g.get_language_string(31538), time=4000)
    return True
