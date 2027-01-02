from __future__ import annotations

import os
import threading
from datetime import datetime, timedelta

import xbmc
import xbmcgui

from resources.lib.calendar import schedule
from resources.lib.gui.windows.base_window import BaseWindow
from resources.lib.modules.globals import g

_ACTION_CONTEXT_MENU = 117
_POLL_SECONDS = 0.4
_COUNTDOWN_SECONDS = 30

_FINALES = {1: 31507, 2: 31508, 3: 31509}
_RATING_SOURCES = ("simkl", "imdb", "mal")


class CalendarWindow(BaseWindow):
    """Movie, TV and anime release calendar; `doModal` returns the picked Airing or None."""

    GRID = 1000
    DAYS = 2000
    CATALOGS = {3001: "movie", 3002: "tv", 3003: "anime"}
    CATALOG_BUTTONS = {name: control_id for control_id, name in CATALOGS.items()}
    FILTERS = {
        4001: schedule.FILTER_ALL,
        4002: schedule.FILTER_POPULAR,
        4003: schedule.FILTER_MINE,
        4004: schedule.FILTER_SUB,
        4005: schedule.FILTER_DUB,
    }

    FILTER_BUTTON = 4006

    def __init__(self, xml_file, location, catalog="tv"):
        super().__init__(xml_file, location)
        self.action_exitkeys_id.add(xbmcgui.ACTION_BACKSPACE)
        self._closed = threading.Event()
        self._picked = None
        self._days = []  # [(date, [Airing])]
        self._day = -1
        self._items = []  # ListItems of the shown day, same order as its airings
        self._clock = "%H:%M" if "%H" in xbmc.getRegion("time") else "%I:%M %p"
        for source in _RATING_SOURCES:
            self.setProperty(f"texture.{source}", os.path.join(g.IMAGES_PATH, f"calendar-icon-{source}.png"))
        self._load(catalog)

    def _load(self, catalog):
        from resources.lib.calendar.release_calendar import load_airings, load_choices

        self.catalog = catalog
        self.airings = load_airings(catalog)
        default = schedule.FILTER_ALL if catalog == "anime" else schedule.FILTER_POPULAR
        self.filter = g.get_runtime_setting(f"calendar.filter.{catalog}") or default
        self.choices = load_choices(catalog)
        self.setProperty("calendar.catalog", catalog)

    def onInit(self):
        super().onInit()
        self._show_days()
        self.setFocusId(self.GRID if self._items else self.CATALOG_BUTTONS[self.catalog])

    def doModal(self):
        worker = threading.Thread(target=self._background, name="prism-calendar", daemon=True)
        worker.start()
        try:
            super().doModal()
        finally:
            self._closed.set()
            worker.join(2)
        return self._picked

    # -- days and grid -------------------------------------------------------------------------

    def _show_days(self):
        self.setProperty("calendar.filter", self.filter)
        self._days = list(schedule.by_day(self.airings, self.filter, self.choices).items())
        chosen = sum(map(len, self.choices.values()))
        self.setProperty("calendar.choices", str(chosen) if chosen else "")
        today = datetime.now(g.LOCAL_TIMEZONE).date()
        days = self.getControlList(self.DAYS)
        days.reset()
        days.addItems([self._day_item(day, airings, today) for day, airings in self._days])
        self._day = -1
        upcoming = next((index for index, (day, _airings) in enumerate(self._days) if day >= today), 0)
        if self._days:
            days.selectItem(upcoming)
        self._show_day(upcoming)

    def _day_item(self, day, airings, today):
        item = xbmcgui.ListItem(xbmc.getLocalizedString(41 + day.weekday()), offscreen=True)
        item.setProperties(
            {
                "day": str(day.day),
                "month": xbmc.getLocalizedString(50 + day.month),
                "count": str(len(airings)),
                "today": "1" if day == today else "",
            }
        )
        return item

    def _show_day(self, index):
        if index == self._day:
            return
        self._day = index
        airings = self._days[index][1] if self._days else []
        self._items = [self._airing_item(airing) for airing in airings]
        grid = self.getControlList(self.GRID)
        grid.reset()
        grid.addItems(self._items)
        self._update_countdowns()
        now = datetime.now(g.LOCAL_TIMEZONE)
        if airings and airings[0].day == now.date():  # today opens at the next airing, not at midnight's
            times = [self._time(airing) for airing in airings]
            grid.selectItem(next((index for index, when in enumerate(times) if when and when > now), 0))
        if not self.airings:
            self.setProperty("calendar.empty", g.get_language_string(31515))
        else:
            self.setProperty("calendar.empty", "" if airings else g.get_language_string(31510))

    def _airing_item(self, airing):
        from resources.lib.simkl.images import simkl_image_url
        from resources.lib.simkl.statuses import status_label

        meta = airing.meta
        when = self._time(airing)
        clock = self._format_time(when)
        episode = schedule.episode_label(airing)
        genres = [str(genre) for genre in meta.get("genres") or []]
        year = str(meta.get("release_date") or "")[:4]
        ratings = meta.get("ratings") or {}

        item = xbmcgui.ListItem(self._title(airing), offscreen=True)
        item.setArt(
            {
                "poster": simkl_image_url(meta.get("poster"), kind="posters", placeholder=True) or "",
                "fanart": simkl_image_url(meta.get("fanart"), kind="fanart", size="_mobile") or "",
            }
        )
        properties = {
            "subtitle": "  ".join(filter(None, (clock, episode))) or ", ".join(genres[:2]),
            "episode": " · ".join(filter(None, (episode, airing.episode_title if len(airing.episodes) == 1 else ""))),
            "when": " · ".join(filter(None, (self._day_label(airing.day), clock))),
            "meta": " · ".join(filter(None, (meta.get("network"), meta.get("runtime"), year))),
            "genres": ", ".join(genres),
            "status": status_label(airing.status) if airing.status else "",
            "badge": self._badge(airing),
        }
        for source in _RATING_SOURCES:
            rating = (ratings.get(source) or {}).get("rating")
            properties[f"rating.{source}"] = f"{float(rating):.1f}" if rating else ""
        for kind in ("raw", "sub", "dub"):
            properties[f"time.{kind}"] = self._format_time(airing.times.get(kind)) if self.catalog == "anime" else ""
        item.setProperties(properties)
        return item

    def _title(self, airing):
        if self.catalog != "anime":
            return airing.meta.get("title") or ""
        from resources.lib.anime.titles import (
            pick_anime_display_title,
            prefer_romaji_from_settings,
            resolve_anime_titles_from_source,
        )

        english, romaji = resolve_anime_titles_from_source(airing.meta)
        titles = {"title_en": english, "title_romaji": romaji}
        return pick_anime_display_title(titles, prefer_romaji=prefer_romaji_from_settings()) or ""

    def _badge(self, airing):
        if airing.finale in _FINALES:
            return g.get_language_string(_FINALES[airing.finale])
        if schedule.FILTER_DUB in airing.times and "raw" not in airing.times:
            return g.get_language_string(31511)
        premiere = airing.episodes and airing.episodes[0][1] == 1 and airing.episodes[0][0] != 0
        return g.get_language_string(31506) if premiere else ""

    # -- dates ---------------------------------------------------------------------------------

    def _time(self, airing):
        """The clock time that matters under the current filter (sub or dub time when filtering on one)."""
        return airing.time(self.filter if self.filter in (schedule.FILTER_SUB, schedule.FILTER_DUB) else None)

    def _format_time(self, when):
        return when.astimezone(g.LOCAL_TIMEZONE).strftime(self._clock).lstrip("0") if when else ""

    @staticmethod
    def _day_label(day):
        return f"{xbmc.getLocalizedString(41 + day.weekday())} {day.day} {xbmc.getLocalizedString(50 + day.month)}"

    def _countdown(self, airing, now):
        when = self._time(airing)
        if when is None:
            days = (airing.day - now.date()).days
            if days < 0:
                return self._out_now()
            return g.get_language_string((31331, 31503)[days]) if days < 2 else f"{days}d"
        if when > now:
            return schedule.countdown((when - now).total_seconds())
        episode_minutes = 30 if self.catalog == "anime" else 60
        return g.get_language_string(31505) if now - when < timedelta(minutes=episode_minutes) else self._out_now()

    @staticmethod
    def _out_now():
        return f"[COLOR 99FFFFFF]{g.get_language_string(31504)}[/COLOR]"

    def _update_countdowns(self):
        now = datetime.now(g.LOCAL_TIMEZONE)
        airings = self._days[self._day][1] if self._days else []
        for item, airing in zip(self._items, airings):
            item.setProperty("countdown", self._countdown(airing, now))

    # -- background: countdowns, and the plot of the title the user stops on -----------------------

    def _background(self):
        from resources.lib.calendar.release_calendar import load_overview

        overviews = {}
        previous = shown = None
        ticks = 0
        while not self._closed.wait(_POLL_SECONDS):
            ticks += 1
            try:
                if ticks * _POLL_SECONDS >= _COUNTDOWN_SECONDS:
                    ticks = 0
                    self._update_countdowns()
                airing = self._focused_airing()
                key = airing and (airing.simkl_id or airing.route)
                if key != shown:
                    shown = None
                    self.setProperty("calendar.plot", overviews.get(key, ""))
                    if key and key == previous:  # resting on it, not scrolling past
                        if key not in overviews:
                            overviews[key] = load_overview(airing)
                        shown = key
                        self.setProperty("calendar.plot", overviews[key])
                previous = key
            except Exception:  # a failed plot must not stop the countdowns
                shown = previous
                g.log_stacktrace()

    def _focused_airing(self):
        if not self._items:
            return None
        position = self.getControlList(self.GRID).getSelectedPosition()
        airings = self._days[self._day][1]
        return airings[position] if 0 <= position < len(airings) else None

    # -- input ---------------------------------------------------------------------------------

    def onAction(self, action):
        super().onAction(action)
        if self._days and self.getFocusId() == self.DAYS:
            self._show_day(self.getControlList(self.DAYS).getSelectedPosition())

    def handle_action(self, action_id, control_id=None):
        if action_id == _ACTION_CONTEXT_MENU and control_id == self.GRID:
            self._simkl_options()
        elif action_id != 7:
            return
        elif control_id in self.CATALOGS:
            self._switch_catalog(self.CATALOGS[control_id])
        elif control_id in self.FILTERS:
            self.filter = self.FILTERS[control_id]
            g.set_runtime_setting(f"calendar.filter.{self.catalog}", self.filter)
            self._show_days()
        elif control_id == self.FILTER_BUTTON:
            self._choose_filters()
        elif control_id == self.DAYS and self._items:
            self._show_day(self.getControlList(self.DAYS).getSelectedPosition())
            self.setFocusId(self.GRID)
        elif control_id == self.GRID:
            self._picked = self._focused_airing()
            if self._picked:
                self.close()

    def _choose_filters(self):
        from resources.lib.calendar.release_calendar import save_choices
        from resources.lib.database.skinManager import SkinManager
        from resources.lib.gui.windows.calendar_filter import CalendarFilter

        window = CalendarFilter(
            *SkinManager().confirm_skin_path("calendar_filter.xml"),
            catalog=self.catalog,
            airings=self.airings,
            choices=self.choices,
        )
        window.doModal()
        choices = window.choices
        del window
        if choices != self.choices:
            self.choices = choices
            save_choices(self.catalog, choices)
            self._show_days()

    def _switch_catalog(self, catalog):
        if catalog == self.catalog:
            return
        g.show_busy_dialog()
        try:
            self._load(catalog)
        finally:
            g.close_busy_dialog()
        self._show_days()

    def _simkl_options(self):
        """The Simkl manager for the focused title (add to a list, rate...), then show its new status."""
        airing = self._focused_airing()
        if airing is None:
            return
        from resources.lib.calendar.release_calendar import store_title
        from resources.lib.common import tools
        from resources.lib.gui.simkl_context_menu import SimklContextMenu

        g.show_busy_dialog()
        try:
            ref = store_title(airing)
        finally:
            g.close_busy_dialog()
        if ref is None:
            g.notification(g.ADDON_NAME, g.get_language_string(31514))
            return
        mediatype = g.MEDIA_MOVIE if self.catalog == "movie" else g.MEDIA_SHOW
        args = {"simkl_id": ref["simkl_id"], "mediatype": mediatype, "catalog": self.catalog}
        SimklContextMenu(tools.get_item_information(args))

        day, position = self._day, self.getControlList(self.GRID).getSelectedPosition()
        self._load(self.catalog)
        self._show_days()
        if day < len(self._days):
            self.getControlList(self.DAYS).selectItem(day)
            self._show_day(day)
            if position < len(self._items):
                self.getControlList(self.GRID).selectItem(position)
