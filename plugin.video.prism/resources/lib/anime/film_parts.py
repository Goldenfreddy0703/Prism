"""Simkl anime entries that hold several films (one anime_type movie, one episode per film).

Code Geass (Movies), Heaven's Feel, Kizumonogatari, Mononoke The Movie... carry one IMDb id and one
title for all parts, so every part used to get the same sources. Each part is scraped with the series
base title and its own year, and releases that name a different part are dropped.
"""

from __future__ import annotations

import datetime
import re
from html import unescape
from typing import Any

_PLACEHOLDER = re.compile(r"^(?:complete movie|movie|film|tv special|special|ova|ona|episode\s*\d+|part\s*\d+.*)$", re.I)
_ROMAN = ("", "i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x")
_PACK = re.compile(r"\b(?:trilogy|movies|collection|complete|batch|\d{1,2}\s*(?:to|~)\s*\d{1,2})\b")
# Parts aired this close together are segments of one film (5 Centimeters per Second), not separate films.
_SEGMENT_DAYS = 60


def _clean(text: str) -> str:
    text = unescape(text or "").lower().replace("'", "")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def real_part_title(title: str | None) -> str | None:
    """The episode title when it names a film, None for Simkl placeholders like "Complete Movie"."""
    text = (title or "").strip()
    return text if text and not _PLACEHOLDER.match(text) else None


def base_title(title: str | None) -> str:
    """Series title without the part: "Kizumonogatari Part 1: Iron-Blooded" -> "Kizumonogatari"."""
    text = unescape(title or "")
    text = re.sub(r"\([^)]*\)", " ", text).replace("[", " ").replace("]", " ")
    text = re.split(r"\b(?:part|chapter)\s*\d+|\s(?:i|ii|iii|iv)\b\.?", text, 1, flags=re.I)[0]
    text = re.sub(r"\s*(?:the\s+)?movies?\s*$", "", text.strip(" :-"), flags=re.I)
    return " ".join(text.split()).strip(" :-")


def _day(date: str | None) -> int | None:
    text = str(date or "")[:10]
    try:
        return datetime.date.fromisoformat(text).toordinal()
    except ValueError:
        return None


def _features(raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = [e for e in raw or [] if isinstance(e, dict) and e.get("type") != "special"]
    return sorted(rows, key=lambda e: int(e.get("episode") or 0))


def part_context(number: Any, title: str | None, raw_episodes: list[dict[str, Any]]) -> dict[str, Any] | None:
    """{"number", "count", "title"} for part N of a multi-film entry, or None when it is one film."""
    try:
        number = int(number)
    except (TypeError, ValueError):
        return None
    features = _features(raw_episodes)
    if len(features) < 2 or not real_part_title(title):
        return None
    days = [d for d in (_day(e.get("date")) for e in features) if d is not None]
    if len(days) == len(features) and max(days) - min(days) < _SEGMENT_DAYS:
        return None
    return {"number": number, "count": len(features), "title": title}


def _names_part(clean: str, number: int) -> bool:
    patterns = [r"\b(?:part|movie|chapter|episode|ep|vol|film)\s*0?%d\b" % number, r"\b0%d\b" % number]
    if number < len(_ROMAN):
        patterns.append(r"\b%s\b" % _ROMAN[number])
    return any(re.search(p, clean) for p in patterns)


def _own_title(part: dict[str, Any]) -> str:
    words = _clean(part.get("title")).split()
    if words and words[-1] == "arc":
        words = words[:-1]
    if words and words[0] == "the":
        words = words[1:]
    return " ".join(words)


def keep_release(release_title: str | None, part: dict[str, Any] | None) -> bool:
    """False when the release is clearly a different part of the entry."""
    if not part:
        return True
    clean = " %s " % _clean(release_title)
    number = int(part["number"])
    own = _own_title(part)
    if (own and " %s " % own in clean) or _names_part(clean, number):
        return True
    if any(_names_part(clean, k) for k in range(1, int(part["count"]) + 1) if k != number):
        return False
    if _PACK.search(clean):
        return True
    # Unnumbered single releases are almost always the first film.
    return number == 1


_SERIES = re.compile(r"\b(?:s\d{1,2}(?:e\d{1,3})?|seasons?\s*\d{1,2}|e\d{2,3}|episodes?\s*\d{1,3}|\d{1,3}\s*(?:to|~)\s*\d{1,3})\b")
_FILM_WORD = re.compile(r"\b(?:movies?|films?|gekijouban|eiga)\b")
_LEAD_TAGS = re.compile(r"^(?:\s*[\[(][^\])]*[\])])+")
# Words that may follow a film title in a release name without making it another title.
_TAG_WORDS = frozenset(
    "the movie movies film gekijouban eiga part chapter vol volume complete collection trilogy batch bd bdrip bluray "
    "blu ray web webrip webdl dl dvd dvdrip remux hdtv dual multi audio eng english jap japanese jpn sub subs subbed "
    "dub dubbed ova ona special raw raws ita vostfr uncut remastered extended directors cut edition hd uhd fhd "
    "aka hevc avc x264 x265 h264 h265 aac flac opus ac3 dts 10bit 8bit hdr imax".split()
)


def release_titles(info: dict[str, Any] | None) -> list[str]:
    """Clean titles an anime film's releases may start with (scrape title, English, romaji, aliases)."""
    info = info or {}
    out: list[str] = []
    for value in [info.get(k) for k in ("scrape_title", "title", "title_en", "title_romaji", "originaltitle")] + list(info.get("aliases") or []):
        text = _clean(value) if isinstance(value, str) else ""
        if text and text not in out:
            out.append(text)
    return out


def is_other_title(release_title: str | None, titles: list[str]) -> bool:
    """True for a release of a different show: a series release (season/episode, no "movie"),
    or the film's title continued by another title word ("Hells" -> "Hells Paradise")."""
    if not titles:
        return False
    raw = unescape(release_title or "").lower()
    clean = _clean(_LEAD_TAGS.sub(" ", raw))
    if _SERIES.search(clean) and not _FILM_WORD.search(clean):
        return True
    for title in titles:
        if clean == title:
            return False
        if not clean.startswith(title + " "):
            continue
        following = clean[len(title) + 1:].split(" ", 1)[0]
        if following.isdigit() or following in _TAG_WORDS or len(following) < 3:
            return False
        # The next word is fine when another of our titles goes on with it ("code geass" -> "code geass lelouch").
        if any(t.startswith("%s %s" % (title, following)) for t in titles):
            return False
        return True
    # Title glued to more letters is another word ("hells" -> "hellsing ultimate").
    return any(clean.startswith(t) and clean[len(t):len(t) + 1].isalnum() for t in titles)


def names_title(release_title: str | None, titles: list[str]) -> bool:
    """Does the release name the film at all? Its first two title words are enough
    ("code geass" in "Code Geass - Hangyaku no Lelouch"); names without Latin letters pass."""
    clean = " %s " % _clean(release_title)
    if not titles or not clean.strip() or not re.search(r"[a-z]", clean):
        return True
    for title in titles:
        words = title.split()
        while len(words) > 1 and words[0] in ("the", "a", "gekijouban", "gekijoban", "eiga"):
            words = words[1:]
        if " %s " % " ".join(words[:2]) in clean:
            return True
    return False


def best_title_file(file_names: list[str], titles: list[str]) -> int | None:
    """Index of the one file that carries most of a title's words (at least 60%, ahead of every
    other file), for collections whose file names word the title differently; else None."""
    if not titles or len(file_names) < 2:
        return None
    word_sets = [set(t.split()) for t in titles if t]
    scores = []
    for name in file_names:
        words = set(_clean(name).split())
        scores.append(max(len(ws & words) / len(ws) for ws in word_sets))
    ranked = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
    top, runner = scores[ranked[0]], scores[ranked[1]]
    return ranked[0] if top >= 0.6 and top > runner else None


_YEAR = re.compile(r"(?<!\d)(19\d\d|20\d\d)(?!\d)")


def wrong_year(release_title: str | None, year: Any) -> bool:
    """True when the release names years and none is within a year of the film's ("Hell's Angels (1930)" for Hells 2008)."""
    try:
        year = int(year)
    except (TypeError, ValueError):
        return False
    years = [int(y) for y in _YEAR.findall(release_title or "")]
    return bool(years) and all(abs(y - year) > 1 for y in years)


def file_matches_part(file_name: str | None, part: dict[str, Any] | None) -> bool:
    """True when a file inside a pack is this part (its title or number)."""
    if not part:
        return False
    clean = " %s " % _clean(file_name)
    own = _own_title(part)
    return bool(own and " %s " % own in clean) or _names_part(clean, int(part["number"]))
