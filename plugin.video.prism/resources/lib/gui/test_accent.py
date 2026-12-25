"""Run: py -3.8 -m resources.lib.gui.test_accent (from plugin.video.prism)"""
from resources.lib.gui.accent import _PANEL, _contrast, _rgb, accent_colors

if __name__ == "__main__":
    for unset in ("", None, "None", "inherit", "no such color"):
        assert accent_colors(unset)["accent.color"] == "FFFFBF00", unset
    assert accent_colors("ff2cd13b") == {"accent.color": "FF2CD13B", "accent.text": "FF141414", "accent.tint": "FF1A3622"}
    assert accent_colors("802cd13b")["accent.color"] == "FF2CD13B", "opacity is dropped"
    assert accent_colors("ff8b00c8")["accent.text"] == "FFFFFFFF", "white on purple"
    for value in range(0, 0x1000000, 0x10F0F):
        colors = accent_colors(f"ff{value:06x}")
        accent = _rgb(colors["accent.color"])
        assert _contrast(accent, _PANEL) >= 3 and _contrast(accent, _rgb(colors["accent.text"])) >= 4, colors
    print("ok: accent tests passed")
