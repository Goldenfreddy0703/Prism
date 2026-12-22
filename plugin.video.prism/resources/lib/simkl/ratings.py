"""Simkl ratings: when to ask after playback, the rating dialog, and saving or clearing a rating."""
from __future__ import annotations

import xbmc

from resources.lib.modules.globals import g
from resources.lib.simkl.library_status import _library_info, apply_local_library_status
from resources.lib.simkl.payloads import (
    info_to_history_payload,
    info_to_ratings_payload,
    ratings_force_show,
)
from resources.lib.simkl.statuses import (
    library_catalog,
    library_row_id,
    resolved_watched_status_from_response,
)


def stored_status_and_rating(item_or_info: dict) -> tuple[str | None, int | None]:
    """(list status, user rating) stored for the movie, or for the show an episode/season belongs to."""
    from resources.lib.database.session import get_sync_database

    info = _library_info(item_or_info)
    row_id = library_row_id(info)
    if not row_id:
        return None, None
    table = "movies" if library_catalog(info) == "movie" else "shows"
    row = get_sync_database().fetchone(
        f"SELECT simkl_status, user_rating FROM {table} WHERE simkl_id=?", (int(row_id),)
    )
    if not row:
        return None, None
    return row.get("simkl_status"), int(row["user_rating"]) if row.get("user_rating") else None


def should_ask(mediatype: str | None, status_before: str | None, status_after: str | None, rating: int | None) -> bool:
    """Unrated and completed. Shows only when this watch completed them, so a rewatch doesn't ask per episode."""
    if rating or status_after != "completed":
        return False
    return mediatype == "movie" or status_before != "completed"


def open_rating_dialog(item_information: dict, *, after_playback: bool = False) -> None:
    if after_playback and (g.wait_for_abort(1) or xbmc.Player().isPlayingVideo()):
        return  # Kodi is closing, or the playlist moved on to the next video.

    from resources.lib.database.skinManager import SkinManager
    from resources.lib.gui.windows.rating import RatingDialog

    info = item_information["info"]
    window = RatingDialog(
        *SkinManager().confirm_skin_path("rating.xml"),
        item_information=item_information,
        current=stored_status_and_rating(info)[1],
        after_playback=after_playback,
    )
    try:
        window.doModal()
        rating, cleared = window.rating, window.cleared
    finally:
        del window
    if cleared:
        clear_rating(info)
    elif rating:
        rate(info, rating)


def rate(info: dict, rating: int) -> None:
    from resources.lib.indexers.simkl import SimklAPI

    payload = info_to_ratings_payload(info, rating, force_show=ratings_force_show(info))
    response = SimklAPI().add_ratings(payload)
    if not _ratings_success(response):
        _notify(g.get_language_string(30287))
        return
    _persist(info, rating)
    resolved = resolved_watched_status_from_response(response, info)
    if resolved and resolved != stored_status_and_rating(info)[0]:  # "completed" again would re-date every episode
        apply_local_library_status(info, resolved)
    _finish(info, g.get_language_string(31490).format(rating))


def clear_rating(info: dict) -> None:
    from resources.lib.indexers.simkl import SimklAPI

    response = SimklAPI().remove_ratings(info_to_history_payload(info, force_show=ratings_force_show(info)))
    if response is None:
        _notify(g.get_language_string(30287))
        return
    _persist(info, None)
    _finish(info, g.get_language_string(30761))


def _ratings_success(response) -> bool:
    if not response:
        return False
    added = response.get("added") or {}
    if added.get("statuses"):
        return True
    return any(isinstance(added.get(key), int) and added[key] > 0 for key in ("movies", "shows", "anime"))


def _persist(info: dict, rating: int | None) -> None:
    from resources.lib.database.session import get_sync_database

    row_id = library_row_id(info)
    if row_id:
        get_sync_database().set_user_rating(row_id, library_catalog(info), rating)


def _finish(info: dict, message: str) -> None:
    from resources.lib.simkl.watch_toggle import finish_library_action

    _notify(message)  # first: the widget refresh below can wait until the user is back on Home
    finish_library_action(info)


def _notify(message: str) -> None:
    g.notification(f"{g.ADDON_NAME}: {g.get_language_string(30286)}", message)
