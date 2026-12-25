"""Accent color of the Prism Default windows: the color picked by the user, Simkl yellow when none is picked."""
from __future__ import annotations

import re
from xml.dom.minidom import parse

import xbmcvfs

from resources.lib.modules.globals import g

SIMKL_YELLOW = (0xFF, 0xBF, 0x00)
_PANEL = (0x22, 0x27, 0x2B)
_DARK_TEXT = (0x14, 0x14, 0x14)
_WHITE = (0xFF, 0xFF, 0xFF)


def _rgb(color: str) -> tuple | None:
    """AARRGGBB, RRGGBB or a Kodi color name such as deepskyblue. The opacity is left out: the accent fills buttons."""
    color = (color or "").strip().lower()
    if not color or color in ("none", "inherit"):
        return None
    if not re.fullmatch(r"(?:[0-9a-f]{2})?[0-9a-f]{6}", color):
        try:
            path = xbmcvfs.translatePath("special://xbmc/system/colors.xml")
            names = {e.getAttribute("name").lower(): e.firstChild.data for e in parse(path).getElementsByTagName("color")}
            color = names[color].strip().lower()
        except Exception:  # unknown name or unreadable file
            return None
    return tuple(int(color[-6:][i : i + 2], 16) for i in (0, 2, 4))


def _luminance(rgb: tuple) -> float:
    r, g_, b = (c / 3294.6 if c <= 10 else ((c / 255 + 0.055) / 1.055) ** 2.4 for c in rgb)
    return 0.2126 * r + 0.7152 * g_ + 0.0722 * b


def _contrast(a: tuple, b: tuple) -> float:
    low, high = sorted((_luminance(a), _luminance(b)))
    return (high + 0.05) / (low + 0.05)


def _mix(a: tuple, b: tuple, share: float) -> tuple:
    return tuple(round(x + (y - x) * share) for x, y in zip(a, b))


def accent_colors(color: str) -> dict[str, str]:
    """accent.color, accent.text (readable on it) and accent.tint (a dark row in that color)."""
    accent = _rgb(color) or SIMKL_YELLOW
    while _contrast(accent, _PANEL) < 3:  # navy or black would disappear on the dark panels
        accent = _mix(accent, _WHITE, 0.1)
    text = max((_DARK_TEXT, _WHITE), key=lambda c: _contrast(accent, c))
    tint = _mix((0x17, 0x1B, 0x1E), accent, 0.15)
    return {
        f"accent.{name}": "FF{:02X}{:02X}{:02X}".format(*rgb)
        for name, rgb in (("color", accent), ("text", text), ("tint", tint))
    }


def set_accent_properties(window) -> None:
    for name, value in accent_colors(g.get_setting("general.displayColor")).items():
        window.setProperty(name, value)
