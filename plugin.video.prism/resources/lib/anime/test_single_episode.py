"""Lightweight assertions for the one-item anime open rule (run with python -m)."""
from __future__ import annotations

import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))


def test_open_mode() -> None:
    from resources.lib.anime.single_episode import single_episode_open_mode as mode

    assert mode(1, 0, hide_specials=False) == "play"
    assert mode(1, 3, hide_specials=False) == "menu"
    assert mode(1, 3, hide_specials=True) == "play"
    assert mode(0, 1, hide_specials=False) == "play"
    assert mode(25, 17, hide_specials=True) == "passthrough"
    assert mode(0, 0, hide_specials=False) == "passthrough"


def test_simkl_counts() -> None:
    from resources.lib.anime.single_episode import _simkl_counts

    assert _simkl_counts({"episode_count": 1, "total_specials": 0}) == (1, 0)
    assert _simkl_counts({"episode_count": 1}) is None  # saved before Simkl had total_specials
    assert _simkl_counts({"episode_count": None, "total_specials": 2}) is None


def main() -> None:
    test_open_mode()
    test_simkl_counts()
    print("ok: single episode tests passed")


if __name__ == "__main__":
    main()
