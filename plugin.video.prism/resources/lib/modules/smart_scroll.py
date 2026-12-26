"""Where the cursor goes in an episode or season list."""
from __future__ import annotations


def fresh_list_row(unwatched: list[int], *, current: int, has_parent: bool) -> int | None:
    """0-based row to focus when a list opens, or None to leave the cursor where Kodi put it.

    :param unwatched: rows that are not watched yet, in list order
    :param current: Kodi's ``Container.CurrentItem`` (1-based, 0 on the ``..`` row)
    :param has_parent: the list starts with a ``..`` row
    """
    if current > (0 if has_parent else 1):  # Kodi restored the row the user left from
        return None
    # Row 0 is already where the list starts; moving there only makes the cursor flash.
    return unwatched[0] if unwatched and unwatched[0] > 0 else None


def after_playback_row(played: list[bool], watched: list[bool], *, finished: bool) -> int | None:
    """Row to focus after playback: the played one, or the next unwatched one after it when finished."""
    if True not in played:
        return None
    row = played.index(True)
    if not finished:
        return row
    return next((i for i in range(row + 1, len(watched)) if not watched[i]), None)


def focus_after_playback(simkl_id: int, *, finished: bool) -> None:
    """Move the cursor in the episode list playback started from.

    Done here and not when the list is built: Kodi can show its stored copy without running Prism.
    """
    import xbmc
    import xbmcgui

    from resources.lib.common import tools

    if not tools.wait_container_ready(
        50, 6000, "action=seasonEpisodes", "action=flatEpisodes", require_item_count=True
    ):
        return

    def label(row, name):
        return xbmc.getInfoLabel(f"Container.ListItemAbsolute({row}).{name}")

    for _ in range(20):  # The row count can arrive a moment before the rows themselves.
        rows = range(int(xbmc.getInfoLabel("Container.NumAllItems") or 0))  # includes the ``..`` row
        played = [str(simkl_id) in label(row, "FileNameAndPath") for row in rows]
        if True in played:
            break
        xbmc.sleep(100)
    row = after_playback_row(
        played, [label(row, "PlayCount") not in ("", "0") for row in rows], finished=finished
    )
    if row is None:
        return
    target = label(row, "FileNameAndPath")
    for _ in range(5):  # Kodi restores its own position while the list comes back, sometimes after ours.
        if xbmc.getInfoLabel("ListItem.FileNameAndPath") != target:
            xbmc.executebuiltin(f"Control.SetFocus({xbmcgui.Window(10025).getFocusId()}, {row}, absolute)")
        xbmc.sleep(200)
