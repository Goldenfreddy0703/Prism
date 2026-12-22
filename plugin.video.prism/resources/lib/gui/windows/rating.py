from __future__ import annotations

from resources.lib.gui.windows.base_window import BaseWindow
from resources.lib.modules.globals import g

_CAPTION_BEFORE_FIRST = 31479  # captions for 1-10 are strings 31480-31489


class RatingDialog(BaseWindow):
    """Ten Simkl stars; `rating` holds the picked 1-10 after doModal, or None."""

    STAR_BEFORE_FIRST = 11029  # star buttons are 11030-11039, left to right
    NOT_NOW = 9001
    CLEAR = 9002  # shown while a rating is stored

    def __init__(self, xml_file, location, item_information, current=None, after_playback=False):
        super().__init__(xml_file, location)
        self.current = current or 0
        self.after_playback = after_playback
        self.rating = None
        self.cleared = False

        info = item_information["info"]
        art = item_information.get("art") or {}
        is_child = info.get("mediatype") in (g.MEDIA_EPISODE, g.MEDIA_SEASON)  # these rate their show
        poster = art.get("tvshow.poster") if is_child else None
        self.setProperty("rating.title", str((is_child and info.get("tvshowtitle")) or info.get("title") or ""))
        self.setProperty("rating.year", "" if is_child else str(info.get("year") or ""))
        self.setProperty("rating.stored", str(current or ""))
        self.setProperty("rating.poster", poster or art.get("poster") or "")

    def onInit(self):
        super().onInit()
        self._show(self.current)
        # After playback the user may still be pressing OK/Stop: a stray press must not rate anything.
        star = self.STAR_BEFORE_FIRST + (self.current or 5)
        self.setFocusId(self.NOT_NOW if self.after_playback else star)

    def _star(self, control_id) -> int:
        value = control_id - self.STAR_BEFORE_FIRST
        return value if 1 <= value <= 10 else 0

    def _show(self, value: int) -> None:
        self.setProperty("rating.value", str(value))
        self.setProperty("rating.caption", g.get_language_string(_CAPTION_BEFORE_FIRST + value) if value else "")

    def onFocus(self, control_id):
        self._show(self._star(control_id) or self.current)

    def handle_action(self, action_id, control_id=None):
        if action_id != 7:
            return
        self.rating = self._star(control_id) or None
        self.cleared = control_id == self.CLEAR
        if self.rating or self.cleared or control_id == self.NOT_NOW:
            self.close()
