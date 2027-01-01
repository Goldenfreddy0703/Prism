from __future__ import annotations

import xbmc
import xbmcgui

from resources.lib.calendar.schedule import facet_counts
from resources.lib.gui.windows.base_window import BaseWindow
from resources.lib.modules.globals import g

_HEADINGS = {"movie": 30833, "tv": 30834, "anime": 30494}


def _country_name(code):
    from resources.lib.simkl.tmdb_custom_lists import _COUNTRIES
    from resources.lib.third_party import pytz

    label = dict(_COUNTRIES).get(code.upper())
    return g.get_language_string(label) if label else pytz.country_names.get(code.upper(), code.upper())


def _language_name(code):
    return xbmc.convertLanguage(code, xbmc.ENGLISH_NAME) or code.upper()


class CalendarFilter(BaseWindow):
    """Countries, languages and channels to keep and genres to hide; `choices` holds the result after doModal."""

    LISTS = {1000: "country", 2000: "language", 4000: "network", 3000: "genre"}
    NAMES = {"country": _country_name, "language": _language_name, "network": str, "genre": str}
    CLEAR = 6104
    DONE = 6001

    def __init__(self, xml_file, location, catalog, airings, choices):
        super().__init__(xml_file, location)
        self.action_exitkeys_id.add(xbmcgui.ACTION_BACKSPACE)
        self.choices = {facet: list(values) for facet, values in choices.items()}
        self._counts = {facet: facet_counts(airings, facet) for facet in self.LISTS.values()}
        self.setProperty("filter.channels", "" if catalog == "movie" else "1")  # Simkl has none for movies
        self.setProperty(
            "filter.heading", f"{g.get_language_string(31550)} · {g.get_language_string(_HEADINGS[catalog])}"
        )

    def onInit(self):
        super().onInit()
        for control_id, facet in self.LISTS.items():
            counts, chosen = self._counts[facet], self.choices[facet]
            # Choices come first, also those no title has today: they still have to be removable.
            values = sorted(chosen, key=lambda value: -counts.get(value, 0))
            values += [value for value in counts if value not in chosen]
            control = self.getControlList(control_id)
            control.reset()
            control.addItems([self._item(facet, value) for value in values])
        self.setFocusId(next((i for i, facet in self.LISTS.items() if self._counts[facet]), self.DONE))

    def _item(self, facet, value):
        item = xbmcgui.ListItem(self.NAMES[facet](value), offscreen=True)
        item.setProperties(
            {
                "id": value,
                "count": str(self._counts[facet].get(value, 0)),
                "value": str(value in self.choices[facet]),
            }
        )
        return item

    def handle_action(self, action_id, control_id=None):
        if action_id != 7:
            return
        if control_id in self.LISTS:
            item = self.getControlList(control_id).getSelectedItem()
            chosen, value = self.choices[self.LISTS[control_id]], item.getProperty("id")
            chosen.remove(value) if value in chosen else chosen.append(value)
            item.setProperty("value", str(value in chosen))
        elif control_id == self.CLEAR:
            for list_id, facet in self.LISTS.items():
                self.choices[facet] = []
                control = self.getControlList(list_id)
                for index in range(control.size()):
                    control.getListItem(index).setProperty("value", "False")
        elif control_id == self.DONE:
            self.close()
