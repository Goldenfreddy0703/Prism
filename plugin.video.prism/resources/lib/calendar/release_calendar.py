"""Release calendar: loads the schedule, opens the window and the title picked in it."""
from __future__ import annotations

import html
import json
import re
from datetime import date, timedelta
from typing import Any

import xbmcgui

from resources.lib.calendar.schedule import FACETS, Airing, build_airings, title_row
from resources.lib.modules.globals import g


def load_airings(catalog: str) -> list[Airing]:
    from resources.lib.indexers.simkl_cdn import SimklCDN

    timetable: list[dict] = []
    if catalog == "anime":
        from resources.lib.indexers.animeschedule import get_anime_timetable

        # shortcut: sub/dub times cover this week and next, add weeks if users look further ahead
        for day in (date.today(), date.today() + timedelta(days=7)):
            timetable += get_anime_timetable(*day.isocalendar()[:2])
    return build_airings(
        SimklCDN().calendar_bundle(catalog), catalog, g.LOCAL_TIMEZONE, _list_statuses(catalog), timetable
    )


def _list_statuses(catalog: str) -> dict[int, str]:
    """The user's Simkl list per title, without dropped ones."""
    from resources.lib.database.session import get_sync_database

    database = get_sync_database()
    tables = {"movie": ("movies",), "tv": ("shows",)}.get(catalog, ("shows", "movies"))
    return {
        int(row["simkl_id"]): row["simkl_status"]
        for table in tables
        for row in database.fetchall(f"SELECT simkl_id, simkl_status FROM {table} WHERE simkl_status IS NOT NULL")
        if row["simkl_status"] not in ("", "dropped")
    }


def load_choices(catalog: str) -> dict[str, list[str]]:
    """Countries and languages to keep, and genres to hide."""
    try:
        saved = json.loads(g.get_setting(f"calendar.filters.{catalog}") or "{}")
    except ValueError:
        saved = {}
    return {facet: list(saved.get(facet) or []) for facet in FACETS}


def save_choices(catalog: str, choices: dict[str, list[str]]) -> None:
    g.set_setting(f"calendar.filters.{catalog}", json.dumps(choices) if any(choices.values()) else "")


def load_overview(airing: Airing) -> str:
    """Plot from the Simkl title page; the calendar file has none."""
    if not airing.simkl_id:
        return ""
    from resources.lib.simkl.related import _fetch_detail

    text = (_fetch_detail(airing.catalog, airing.simkl_id) or {}).get("overview") or ""
    text = re.sub(r"<br\s*/?>", "\n", html.unescape(text))
    return re.sub(r"<[^>]+>", "", text).strip()


def _sync_row(airing: Airing) -> dict[str, Any] | None:
    if airing.simkl_id:
        from resources.lib.simkl.media_ref import normalize_simkl_item

        return normalize_simkl_item(title_row(airing.meta, airing.simkl_id), airing.catalog)

    from resources.lib.indexers.animeschedule import mal_id_for_route
    from resources.lib.simkl.browse import _resolve_mal_discover_id

    mal_id = mal_id_for_route(airing.route) if airing.route else None
    return _resolve_mal_discover_id(mal_id) if mal_id else None


def store_title(airing: Airing) -> dict[str, Any] | None:
    """Put the title in the sync DB, where menus and the Simkl manager read it; returns its list ref."""
    from resources.lib.simkl.media_ref import enrich_and_persist

    row = _sync_row(airing)
    refs = enrich_and_persist(airing.catalog, [row], force_simkl_meta=True) if row else None
    return refs[0] if refs else None


def open_calendar(catalog: str) -> None:
    from resources.lib.database.skinManager import SkinManager
    from resources.lib.gui.windows.calendar_window import CalendarWindow

    g.show_busy_dialog()
    try:
        window = CalendarWindow(*SkinManager().confirm_skin_path("release_calendar.xml"), catalog=catalog)
    finally:
        g.close_busy_dialog()
    airing = window.doModal()
    del window

    ref = None
    if airing:
        ref = store_title(airing)
        if ref is None:
            xbmcgui.Dialog().ok(g.ADDON_NAME, g.get_language_string(31514))
    if ref is None:
        g.cancel_directory()
        return
    _open_title(airing.catalog, ref)


def _open_title(catalog: str, ref: dict[str, Any]) -> None:
    if catalog == "movie":
        from resources.lib.discover.renderer import discover_list_kwargs
        from resources.lib.meta.list_paint import render_catalog_discover_refs
        from resources.lib.modules.list_builder import ListBuilder

        render_catalog_discover_refs(
            "movie",
            [ref],
            ListBuilder(),
            list_kwargs=discover_list_kwargs(hide_unaired=False),
            no_paging=True,
            enrichment_reason="calendar",
        )
        return

    from resources.lib.gui.tvshowMenus import Menus

    Menus().show_seasons({"simkl_id": ref["simkl_id"], "mediatype": g.MEDIA_SHOW, "catalog": catalog})
