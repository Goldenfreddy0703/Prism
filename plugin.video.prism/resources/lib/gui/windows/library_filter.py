from __future__ import annotations

import xbmcgui

from resources.lib.gui.windows.base_window import BaseWindow
from resources.lib.modules.globals import g
from resources.lib.simkl import library_sort

_LABEL_NOT_RATED = 31464
_LABEL_INCOMPLETE = 31465
_LABEL_LAST_EPISODE = 31466
# Help line under the list for the focused row (wording from Simkl's website tooltips).
_DESCRIPTION_IDS = {"notrated": 31474, "incomplete": 31475, "lastep": 31476}
_LABEL_OFF = 30880
_LABEL_ON = 30881


class LibraryFilter(BaseWindow):
    """On/off filters for one Next Up list or one watchlist status."""

    SETTINGS_LIST = 6150
    CLOSE_CONTROL = 9001

    def __init__(self, xml_file, location, catalog, scope, heading, allow_last_episode=True):
        super().__init__(xml_file, location)
        self.catalog = catalog
        self.scope = scope
        self.heading = heading
        self.allow_last_episode = allow_last_episode
        self.settings_list = None
        self._off_label = g.get_language_string(_LABEL_OFF)
        self._on_label = g.get_language_string(_LABEL_ON)

    def onInit(self):
        self.setProperty("filter.heading", self.heading)
        self.settings_list = self.getControlList(self.SETTINGS_LIST)
        self._populate()
        self.set_default_focus(control_list=self.settings_list, control_list_reset=True)
        super().onInit()

    def _value_label(self, enabled: bool) -> str:
        return self._on_label if enabled else self._off_label

    def _populate(self, preserve_position: bool = False):
        selected = self.settings_list.getSelectedPosition() if preserve_position else 0
        self.settings_list.reset()
        if self.catalog == "movie":
            rows = (("notrated", _LABEL_NOT_RATED),)
        else:
            rows = (
                ("notrated", _LABEL_NOT_RATED),
                ("incomplete", _LABEL_INCOMPLETE),
            )
            hide_finished = library_sort.library_filter_enabled(self.catalog, self.scope, "incomplete")
            if self.allow_last_episode and hide_finished:
                rows = rows + (("lastep", _LABEL_LAST_EPISODE),)
        for field, label_id in rows:
            item = xbmcgui.ListItem(label=g.get_language_string(label_id))
            item.setProperty("action", field)
            item.setProperty("description", g.get_language_string(_DESCRIPTION_IDS[field]))
            enabled = library_sort.library_filter_enabled(self.catalog, self.scope, field)
            item.setProperty("value", self._value_label(enabled))
            item.setProperty("enabled", str(enabled))
            self.settings_list.addItem(item)
        if self.settings_list.size():
            selected = max(0, min(selected, self.settings_list.size() - 1))
            self.settings_list.selectItem(selected)

    def handle_action(self, action, control_id=None):
        if action != 7:
            return
        if control_id == self.CLOSE_CONTROL:
            self.close()
            return
        if control_id != self.SETTINGS_LIST:
            return
        item = self.settings_list.getSelectedItem()
        if item is None:
            return
        field = item.getProperty("action")
        if not field:
            return
        library_sort.toggle_library_filter(self.catalog, self.scope, field)
        self._populate(preserve_position=True)
