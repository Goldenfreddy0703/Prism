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


def current_episode(raw_episodes: list[dict[str, Any]], simkl_id: Any, number: Any) -> dict[str, Any] | None:
    """Simkl's own record of a stored episode, by id, else by number."""
    features = _features(raw_episodes)
    for key, wanted in ((lambda e: (e.get("ids") or {}).get("simkl_id"), simkl_id), (lambda e: e.get("episode"), number)):
        match = next((e for e in features if wanted is not None and str(key(e)) == str(wanted)), None)
        if match:
            return match
    return None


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


_SPLIT_PART = re.compile(r"^part\s*(\d+)\s*of\s*(\d+)$", re.I)


def split_part(title: str | None, raw_episodes: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Part context for "Part 2 of 5" when Simkl lists every part of the special (Hanamonogatari), else None."""
    parts = {}
    for episode in _features(raw_episodes):
        match = _SPLIT_PART.match(str(episode.get("title") or "").strip())
        if match:
            parts[int(match.group(1))] = int(match.group(2))
    count = len(parts)
    # Two halves are how a normal film is cut for TV: only a real run of episodes counts.
    if count < 3 or sorted(parts) != list(range(1, count + 1)) or set(parts.values()) != {count}:
        return None
    match = _SPLIT_PART.match(str(title or "").strip())
    return {"number": int(match.group(1)) if match else 0, "count": count, "title": str(title or ""), "split": True}


_WHOLE_SPECIAL = re.compile(r"^(?:tv special|special|ova|ona)$", re.I)


def hide_whole_special(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Menu rows without Simkl's "TV Special" entry when its parts are listed too: releases are the parts."""
    infos = [r.get("info") if isinstance(r.get("info"), dict) else {} for r in rows]
    if not split_part(None, [{"title": i.get("title"), "episode": i.get("episode")} for i in infos]):
        return rows
    return [r for r, i in zip(rows, infos) if not _WHOLE_SPECIAL.match(str(i.get("title") or "").strip())]


def as_episode(item: dict[str, Any]) -> dict[str, Any]:
    """The item as the episode it is. A part of a special is scraped as a film but queued like any episode."""
    episode_info = item.get("episode_info")
    return {**item, "info": episode_info, "catalog": "anime"} if episode_info else item


def franchise_pack(info: dict[str, Any] | None) -> dict[str, Any]:
    """{"pack", "members"}: the franchise's own name ("Monogatari Series") from Simkl relations, and its entries."""
    members: list[str] = []
    name = None
    for entry in (info or {}).get("relations") or []:
        for title in (entry.get("title"), entry.get("en_title")) if isinstance(entry, dict) else ():
            match = re.match(r"(.+?\sseries)\b", unescape(title or ""), re.I)
            if match:
                name = name or match.group(1)
            elif title and _clean(title) not in members:
                members.append(_clean(title))
    return {"pack": name, "members": members} if name else {}


def is_franchise_pack(release_title: str | None, part: dict[str, Any] | None) -> bool:
    """"[MTBB] Monogatari Series (BD) | Bakemonogatari, Kizumonogatari...": holds the parts without naming them."""
    name = _clean((part or {}).get("pack"))
    clean = _clean(_LEAD_TAGS.sub(" ", unescape(release_title or "").lower()))
    # "Monogatari Series Second Season" / "... Off & Monster Season - 11" is one entry of the franchise.
    if not name or not (clean + " ").startswith(name + " ") or re.search(r"\bseason\b", clean) or _ONE_EPISODE.search(clean):
        return False
    named = sum(" %s " % m in " %s " % clean for m in part.get("members") or [])
    return named != 1 or bool(_PACK.search(clean))


def shares_series_title(entry_title: str | None) -> bool:
    """True when the entry is "<series> (Movies)" / "<series> The Movie": without that word it is the TV series' title."""
    return bool(re.search(r"\bmovies?\W*$", entry_title or "", re.I))


def _names_part(clean: str, number: int, split: bool = False) -> bool:
    if split and re.search(r"\bs\d{1,2} ?e0?%d(?:v\d)?\b" % number, clean):
        return True  # parts of a special are released as episodes: "Monogatari - S05E01"
    patterns = [r"\b(?:part|movie|chapter|episode|ep|vol|film)\s*0?%d(?:v\d)?\b" % number, r"\b0%d(?:v\d)?\b" % number]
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


def _is_part(clean: str, part: dict[str, Any]) -> bool:
    """Does a cleaned name (padded with spaces) carry this part's title or number?"""
    number, own = int(part["number"]), _own_title(part)
    if own and " %s " % own in clean:
        return True
    if part.get("series") and not _FILM_WORD.search(clean):
        # The TV series has the same title: "- 02" is its episode, only "II" can be the film.
        return number < len(_ROMAN) and bool(re.search(r"\b%s\b" % _ROMAN[number], clean))
    return _names_part(clean, number, bool(part.get("split")))


_NAMED_MOVIE = re.compile(r"\bmovie\s*[(\[:]\s*([^)\]]+)", re.I)


def _names_other_movie(release_title: str | None, part: dict[str, Any]) -> bool:
    """A series pack whose one movie is another film: "Code Geass R1+R2 + Movie (Resurrection)"."""
    match = _NAMED_MOVIE.search(unescape(release_title or ""))
    words = _clean(match.group(1)).split() if match else []
    if not words or words[0][0].isdigit() or words[0] in _TAG_WORDS:
        return False
    return not any(_names_part(" %s " % " ".join(words), k) for k in range(1, int(part["count"]) + 1))


def _one_other_movie(clean: str) -> bool:
    """Series pack with a single unnamed movie: "Code Geass | S01, S02, Movie" holds Resurrection, not the trilogy."""
    return bool(re.search(r"\b(?:s\d{1,2}|r\d|seasons?)\b", clean) and re.search(r"\bmovie\b(?! pack)", clean)) and not re.search(
        r"\b(?:movies|films|trilogy|movie pack)\b", clean
    )


def keep_release(release_title: str | None, part: dict[str, Any] | None, titles: list[str] | None = None) -> bool:
    """False when the release is clearly a different part of the entry."""
    if not part:
        return True
    clean = " %s " % _clean(release_title)
    number = int(part["number"])
    if _is_part(clean, part):
        return True
    if part.get("series") and (not _FILM_WORD.search(clean) or _names_other_movie(release_title, part) or _one_other_movie(clean)):
        return False
    last = re.search(r"(?<!\d)0?1(?:v\d)?\s*[-~]\s*(\d{1,3})(?!\d)", release_title or "")
    if last and (int(last.group(1)) == int(part["count"]) or (part.get("split") and int(last.group(1)) > int(part["count"]))):
        return True  # "01~05": every part; "01-68": the whole franchise
    if any(_names_part(clean, k, bool(part.get("split"))) for k in range(1, int(part["count"]) + 1) if k != number):
        return False
    if _PACK.search(clean):
        return True
    # "Code Geass Movie - Fukkatsu no Lelouch" is another film of the franchise: ask for the full title.
    if part.get("series") and titles and not any(" %s " % t in clean for t in titles):
        return False
    # No number at all: the first film, or a pack that doesn't say so ("[Kaleido-SCY] Heaven's Feel (BD 1080p)").
    # The resolver sees the files and refuses a lone file for the later parts. One year means one film.
    return number == 1 or bool(part.get("split")) or not _YEAR.search(release_title or "")


def is_wrong_single_file(file_name: str | None, part: dict[str, Any] | None) -> bool:
    """True when a torrent's only video can't be this part: a name without a number is the first film."""
    return bool(part) and int(part["number"]) > 1 and not file_matches_part(file_name, part)


_SERIES = re.compile(r"\b(?:s\d{1,2}(?:e\d{1,3})?|seasons?\s*\d{1,2}|e\d{2,3}|episodes?\s*\d{1,3}|\d{1,3}\s*(?:to|~)\s*\d{1,3})\b")
_FILM_WORD = re.compile(r"\b(?:movies?|films?|gekijouban|eiga)\b")
_TITLE_END = re.compile(r"[\[({|/\u2044\uff5c]")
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
    if not info.get("anime_part"):
        out += [s for s in _subtitles(info) if s not in out]
    return out


def _subtitles(info: dict[str, Any]) -> list[str]:
    """Clean subtitles that name the film alone: "Mushishi: Hihamu Kage" is also released as "Mushishi Special - Hihamu Kage"."""
    out = []
    for key in ("title_en", "title_romaji"):
        head, _, tail = unescape(info.get(key) or "").replace(" - ", ": ").rpartition(": ")
        words = _clean(tail).split()
        if head and len(words) > 1 and not all(w in _TAG_WORDS for w in words):
            out.append(" ".join(words))
    return out


_FILM_PREFIX = re.compile(r"^(?:gekijou\s*ban|gekijou\s+soushuuhen|eiga)\s+", re.I)
_EXTRAS = re.compile(r"\b(?:ovas?|oads?|specials?|movies?|films?)\b")
_EXTRAS_PLURAL = re.compile(r"\b(?:ovas|oads|specials|movies|films)\b")
_ONE_EPISODE = re.compile(r"\bs\d{1,2} ?e(?:p|pisode)? ?\d{1,3}\b")


def parent_titles(info: dict[str, Any] | None) -> list[str]:
    """Titles of the series a film or special belongs to ("Mushishi" for its special), from Simkl relations.
    Only when the film's own title starts like the series: Bakemonogatari packs don't hold Hanamonogatari."""
    info = info or {}
    if info.get("anime_part"):
        return []
    own = release_titles(info) + [_clean(_FILM_PREFIX.sub("", info.get("title_romaji") or ""))]
    for entry in info.get("relations") or []:
        if not isinstance(entry, dict) or not re.match(r"season\s*1\b", str(entry.get("relation_type") or ""), re.I):
            continue
        titles = [t for t in (entry.get("title"), entry.get("en_title")) if t]
        if any(o.startswith(_clean(t) + " ") for t in titles for o in own):
            return list(dict.fromkeys(unescape(t) for t in titles))
    return []


def search_aliases(info: dict[str, Any] | None) -> list[str]:
    """Aliases for the scrapers, best first: they only search the first few, and Simkl's own list
    starts with abbreviations ("cg movie 1", "btc")."""
    info = info or {}
    names = [] if info.get("anime_part") else [info.get("title_romaji"), info.get("title_en")]
    out: list[str] = []
    # "Solid State Society" also finds "Ghost in the Shell S.A.C. Solid State Society".
    if names:
        out += [s for s in _subtitles({"title_en": info.get("title_en")}) if len(s.split()) > 2]
    parents = parent_titles(info)
    if len(parents) == 2 and _clean(parents[0]).replace(" ", "") != _clean(parents[1]).replace(" ", ""):
        parents = parents[::-1]  # English first, unless it is the same word: Mushishi before Mushi-Shi
    for name in [_FILM_PREFIX.sub("", n or "") for n in names] + parents + list(info.get("aliases") or []) + names:
        if name and name not in out:
            out.append(name)
    return out


def is_parent_pack(release_title: str | None, parents: list[str]) -> bool:
    """A pack of the parent series that says it has extras: "Mushishi (Season 1-2 + OVA)", "Mahouka S01 + Movie"."""
    clean = _clean(_LEAD_TAGS.sub(" ", unescape(release_title or "").lower()))
    if not any(clean.startswith(_clean(p) + " ") for p in parents) or _ONE_EPISODE.search(clean):
        return False
    return bool(_EXTRAS_PLURAL.search(clean) or (_EXTRAS.search(clean) and (_SERIES.search(clean) or _PACK.search(clean))))


def is_parent_only(release_title: str | None, parents: list[str], titles: list[str]) -> bool:
    """The parent series without this film: "Ghost in the Shell Stand Alone Complex (01-26)" for Solid State Society."""
    clean = _clean(_LEAD_TAGS.sub(" ", unescape(release_title or "").lower()))
    if any(" " in t and " %s " % t in " %s " % clean for t in titles):
        return False
    for parent in (_clean(p) for p in parents):
        if clean == parent:
            return True
        if clean.startswith(parent + " "):
            following = clean[len(parent) + 1:].split(" ", 1)[0]
            return not any(t.startswith("%s %s" % (parent, following)) for t in titles)
    return False


def is_other_title(release_title: str | None, titles: list[str], split: bool = False) -> bool:
    """True for a release of a different show: a series release (season/episode, no "movie"),
    or the film's title continued by another title word ("Hells" -> "Hells Paradise")."""
    if not titles:
        return False
    raw = unescape(release_title or "").lower()
    clean = _clean(_LEAD_TAGS.sub(" ", raw))
    # Named after something else: an extra in that release ("Death Parade S01 + Death Billiards").
    extra = any(" %s " % t in " %s " % clean and not clean.startswith(t) for t in titles if " " in t or len(t) >= 10)
    # A special split into parts is released as episodes: "Hanamonogatari 01~05".
    if _SERIES.search(clean) and not _FILM_WORD.search(clean) and not (split and any(clean.startswith(t) for t in titles)):
        return not extra
    # The title ends at a bracket or separator: "Nerawareta Gakuen (Psychic School Wars)".
    body = _LEAD_TAGS.sub(" ", raw)
    if any(_clean(body[: m.start()]) in titles for m in _TITLE_END.finditer(body)):
        return False
    for title in titles:
        if clean == title:
            return False
        if not clean.startswith(title + " "):
            continue
        following = clean[len(title) + 1:].split(" ", 1)[0]
        if following[:1].isdigit() or following in _TAG_WORDS or len(following) < 3:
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


_YEAR = re.compile(r"(?<!\d)(19\d\d|20\d\d)(?!\d|\s*[x\u00d7]\s*\d)", re.I)  # not the width in "1920x1080"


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
    return _is_part(" %s " % _clean(file_name), part)


def part_files(paths: list[str], part: dict[str, Any], series_title: str | None) -> list[int]:
    """Indexes of the files that are this part. In a franchise collection "Bakemonogatari 02" also carries
    the number, so files naming the series win when there are any, then files in a folder naming it."""
    split_paths = [p.strip("/").split("/") for p in paths]
    matches = [i for i, p in enumerate(split_paths) if file_matches_part(p[-1], part)]
    series = _clean(series_title)

    def _named(text) -> list[int]:
        return [i for i in matches if series and " %s " % series in " %s " % _clean(text(split_paths[i]))]

    named = _named(lambda p: p[-1])
    if named or not part.get("split"):
        return named or matches
    # The top folder is the torrent's own name, which can list every series.
    named = _named(lambda p: " ".join(p[1:-1]))
    return named or (matches if len(matches) == 1 else [])
