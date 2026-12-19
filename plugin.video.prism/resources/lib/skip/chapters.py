"""Last-resort skip segments from the video file's chapter names (Kodi infolabels, no network)."""
import re

# Whole words only, so "ed" never matches "Featured". First match wins.
_PATTERNS = (
    ("intro", re.compile(r"\b(?:op\d*|opening|intro)\b", re.I)),
    ("recap", re.compile(r"\b(?:recap|previously)\b", re.I)),
    ("credits", re.compile(r"\b(?:ed\d*|ending|credits|outro)\b", re.I)),
    ("preview", re.compile(r"\b(?:preview|next (?:episode|time))\b", re.I)),
)


def classify(name):
    """Segment type for a chapter name, or None."""
    for seg_type, pattern in _PATTERNS:
        if name and pattern.search(name):
            return seg_type
    return None


def segment_from_chapter(name, index, chapter_starts, total):
    """Segment for the current chapter, or None.

    index: Player.Chapter (1-based). chapter_starts: Player.Chapters, percents. Kodi 21 sends
    start,end pairs ("0,5.49,5.49,11.82,...") without the last chapter's end, so dropping the
    repeated boundaries leaves one start per chapter.
    Times come from the chapter table, not from when Kodi reports the chapter change.
    """
    seg_type = classify(name)
    if not seg_type or not total or index < 1:
        return None
    try:
        values = [float(p) for p in chapter_starts.split(",") if p.strip()]
    except (ValueError, AttributeError):
        return None
    starts = [v for i, v in enumerate(values) if i == 0 or v != values[i - 1]]
    if index > len(starts):
        return None
    start = starts[index - 1] * total / 100.0
    end = starts[index] * total / 100.0 if index < len(starts) else None
    if end is not None and end <= start:
        return None
    return {"type": seg_type, "start": start, "end": end}
