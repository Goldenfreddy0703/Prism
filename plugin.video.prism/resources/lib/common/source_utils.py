"""
Module for common utilities that may be used when working with source items
"""
from __future__ import annotations

import contextlib
import functools
import os
import re
import string
import unicodedata

from resources.lib.modules.globals import g

BROWSER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/42.0.2311.135 Safari/537."
    "36 Edge/12.246",
    "Mozilla/5.0 (X11; CrOS x86_64 8172.45.0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/51.0.2704.64 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_11_2) AppleWebKit/601.3.9 (KHTML, like Gecko) "
    "Version/9.0.2 Safari/601.3.9"
    "Safari/537.36",
    "Mozilla/5.0 (Windows NT 6.1; WOW64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/47.0.2526.111 Safari/537.36",
    "Mozilla/5.0 (X11; Ubuntu; Linux x86_64; rv:15.0) Gecko/20100101 Firefox/15.0.1",
]

exclusions = ["soundtrack", "gesproken"]
_APOSTROPHE_SUBS = re.compile(r"\\'s|'s|&#039;s| 039 s")
_SEPARATORS = re.compile(r'[:|/,!?()"[\]\-\\_.{}]|(?<![:|/,!?()"[\]\-\\_.{}\s]dd)\+')
_WHITESPACE = re.compile(r'\s+')
_CHECKSUM_TAG = re.compile(r"\[[0-9a-f]{8}\]", re.IGNORECASE)  # "[03DB6B00]" is no episode or resolution
_SINGLE_QUOTE = re.compile(r"['`]")
_AMPERSAND = re.compile(r'&#038;|&amp;|&')
_EPISODE_NUMBERS = re.compile(r'.*((?:s\d+ ?e\d+ )|(?:season ?\d+ ?(?:episode|ep) ?\d+)|(?: \d+ ?x ?\d+ ))')
_ASCII_NON_PRINTABLE = re.compile(fr'[^{re.escape(string.printable)}]')


class CannotGenerateRegexFilterException(Exception):
    """Exception used when there is no valid input for generating the regex filters."""

    pass


def get_quality(release_title):
    """
    Identifies resolution based on release title information
    :param release_title: sources release title
    :return: stringed resolution
    """
    release_title = _CHECKSUM_TAG.sub(" ", release_title.lower())

    if any(q in release_title for q in ["720", "72o"]):
        return "720p"
    if any(q in release_title for q in ["1080", "1o80", "108o", "1o8o"]):
        return "1080p"
    if any(q in release_title for q in ["2160", "216o"]):
        return "4K"
    with contextlib.suppress(ValueError, IndexError):
        if not release_title[release_title.index("4k") + 2].isalnum():
            return "4K"
    return "SD"


INFO_STRUCT = {
    "videocodec": {
        "AVC",
        "HEVC",
        "XVID",
        "DIVX",
        "WMV",
        "MP4",
        "MPEG",
        "VP9",
        "AV1",
    },
    "hdrcodec": {
        "DV",
        "HDR",
        "HYBRID",
        "SDR",
    },
    "audiocodec": {
        "AAC",
        "DTS",
        "DTS-HD",
        "DTS-HDHR",
        "DTS-HDMA",
        "DTS-X",
        "ATMOS",
        "TRUEHD",
        "DD+",
        "DD",
        "MP3",
        "WMA",
        "OPUS",
    },
    "audiochannels": {
        "2.0",
        "5.1",
        "7.1",
    },
    "misc": {
        "CAM",
        "HDTV",
        "PDTV",
        "REMUX",
        "HD-RIP",
        "BLURAY",
        "DVDRIP",
        "WEB",
        "HC",
        "SCR",
        "3D",
        "60-FPS",
        "BATCH",
    },
    "multilang": {
        "MULTI",
    },
    "audiolang": {
        "MULTI-AUDIO",
        "DUAL-AUDIO",
        "DUB",
        "SUB",
    },
    "subtitlelang": {
        "MULTI-SUB",
    },
}

SORT_NONE_LABEL = 30513

# Sort category key -> (INFO_STRUCT key, max sub-priority slots).
SORT_TAG_CATEGORIES = {
    "videocodecsort": ("videocodec", 4),
    "hdrcodecsort": ("hdrcodec", 3),
    "audiocodecsort": ("audiocodec", 4),
    "miscsort": ("misc", 4),
    "audiochannelssort": ("audiochannels", 3),
}

SORT_TAG_CATEGORY_LABELS = {
    "videocodecsort": 30619,
    "hdrcodecsort": 30620,
    "audiocodecsort": 30621,
    "miscsort": 30608,
    "audiochannelssort": 30575,
}

SORT_TAG_EXCLUDE = {
    "hdrcodec": frozenset({"SDR"}),
    "misc": frozenset({"CAM"}),
}

SORT_TAG_ORDER = {
    "audiochannels": ("7.1", "5.1", "2.0"),
    "hdrcodec": ("DV", "HDR", "HYBRID"),
}


def sort_tag_sub_options(struct_key):
    """Build sort sub-option list: None label id, then tag names."""
    tags = INFO_STRUCT[struct_key]
    exclude = SORT_TAG_EXCLUDE.get(struct_key, frozenset())
    order = SORT_TAG_ORDER.get(struct_key)
    if order:
        ordered = [tag for tag in order if tag in tags and tag not in exclude]
    else:
        ordered = sorted(tag for tag in tags if tag not in exclude)
    return [SORT_NONE_LABEL] + ordered


def sort_option_label(option):
    if isinstance(option, int):
        return g.get_language_string(option)
    return str(option)


def tag_at_sort_index(struct_key, index):
    """Map stored sub-sort index to tag name, or None."""
    options = sort_tag_sub_options(struct_key)
    if index < 0 or index >= len(options):
        return None
    option = options[index]
    return None if option == SORT_NONE_LABEL else option


def info_set_to_dict(info_set):
    """
    Converts an info set to a structured dictionary
    :param info_set: info set built with get_info
    :return: structured dictionary
    """
    return {info_prop: sorted(list(info_set & codecs)) for info_prop, codecs in INFO_STRUCT.items()}


INFO_TYPES = {
    "AVC": ["x264", "x 264", "h264", "h 264", "avc"],
    "HEVC": ["x265", "x 265", "h265", "h 265", "hevc"],
    "XVID": ["xvid"],
    "DIVX": ["divx"],
    "MP4": ["mp4"],
    "WMV": ["wmv"],
    "MPEG": ["mpeg"],
    "VP9": ["vp9"],
    "AV1": ["av1"],
    "REMUX": ["remux", "bdremux"],
    "DV": [" dv ", "dovi", "dolby vision", "dolbyvision"],
    "HDR": [
        " hdr ",
        "hdr10",
        "hdr 10",
        "uhd bluray 2160p",
        "uhd blu ray 2160p",
        "2160p uhd bluray",
        "2160p uhd blu ray",
        "2160p bluray hevc truehd",
        "2160p bluray hevc dts",
        "2160p bluray hevc lpcm",
        "2160p us bluray hevc truehd",
        "2160p us bluray hevc dts",
    ],
    "SDR": [" sdr"],
    "AAC": ["aac"],
    "DTS-HDMA": ["hd ma", "hdma"],
    "DTS-HDHR": ["hd hr", "hdhr", "dts hr", "dtshr"],
    "DTS-X": ["dtsx", " dts x"],
    "ATMOS": ["atmos"],
    "TRUEHD": ["truehd", "true hd"],
    "DD+": ["ddp", "eac3", " e ac3", " e ac 3", "dd+", "digital plus", "digitalplus"],
    "DD": [" dd ", "dd2", "dd5", "dd7", " ac3", " ac 3", "dolby digital", "dolbydigital", "dolby5"],
    "MP3": ["mp3"],
    "WMA": [" wma"],
    "2.0": ["2 0 ", "2 0ch", "2ch"],
    "5.1": ["5 1 ", "5 1ch", "6ch"],
    "7.1": ["7 1 ", "7 1ch", "8ch"],
    "BLURAY": ["bluray", "blu ray", "bdrip", "bd rip", "brrip", "br rip", "bdmux"],
    "WEB": [" web ", "webrip", "webdl", "web rip", "web dl", "webmux", "dlmux"],
    "HD-RIP": [" hdrip", " hd rip"],
    "DVDRIP": ["dvdrip", "dvd rip"],
    "HDTV": ["hdtv"],
    "PDTV": ["pdtv"],
    "CAM": [
        " cam ",
        "camrip",
        "cam rip",
        "hdcam",
        "hd cam",
        " ts ",
        " ts1",
        " ts7",
        "hd ts",
        "hdts",
        "telesync",
        " tc ",
        " tc1",
        " tc7",
        "hd tc",
        "hdtc",
        "telecine",
        "xbet",
        "hcts",
        "hc ts",
        "hctc",
        "hc tc",
        "hqcam",
        "hq cam",
    ],
    "SCR": ["scr ", "screener"],
    "HC": [
        "korsub",
        " kor ",
        " hc ",
        "hcsub",
        "hcts",
        "hctc",
        "hchdrip",
        "hardsub",
        "hard sub",
        "sub hard",
        "hardcode",
        "hard code",
        "vostfr",
        "vo stfr",
    ],
    "3D": [" 3d", " half ou", " half sbs"],
    "60-FPS": [" 60 fps", " 60fps"],
    "BATCH": [
        "batch",
        "complete series",
        " complete ",
        "complete season",
        "season complete",
    ],
    "MULTI": [" multi ", "multi "],
    "MULTI-AUDIO": [
        "multi audio",
        "multi lang",
        "multiple audio",
        "multiple lang",
    ],
    "DUAL-AUDIO": ["dual audio", " dual "],
    "DUB": [" dub ", "dub ", "dubbed"],
    "SUB": [
        " subbed",
        " fansub",
        "fan sub",
        " softsub",
        " soft sub",
        " eng sub",
        " english sub",
    ],
    "MULTI-SUB": [
        "multi sub",
        "multiple sub",
        "multisub",
        " multi-sub ",
        " multi sub ",
    ],
}


def get_info(release_title):
    """
    Identifies and retrieves a list of information based on release title of source
    :param release_title: Release title of source
    :return: List of info meta
    """
    title = f"{clean_title(release_title)} "
    info = {info_prop for info_prop, string_list in INFO_TYPES.items() if any(i in title for i in string_list)}
    if all(i in info for i in ["SDR", "HDR"]):
        info.remove("HDR")
    elif all(i in title for i in ["2160p", "remux"]) and all(i not in info for i in ["HDR", "SDR"]):
        info.add("HDR")
    elif "DV" in info and "hybrid" in title and all(i not in info for i in ["HDR", "SDR"]):
        info.add("HDR")
    if all(i in info for i in ["HDR", "DV"]) and all(i not in title for i in ["hybrid", " hdr"]):
        info.remove("HDR")
    if all(i in info for i in ["HDR", "DV"]):
        info.add("HYBRID")
    if any(i in info for i in ["HDR", "DV"]) and all(i not in info for i in ["HEVC", "AVC", "AV1", "VP9"]):
        info.add("HEVC")
    if all(i in info for i in ["DD", "DD+"]):
        info.remove("DD")
    elif any(i in title for i in ["dtshd", "dts hd"]) and all(i not in info for i in ["DTS-HDMA", "DTS-HDHR"]):
        info.add("DTS-HD")
    elif " dts" in title and all(i not in info for i in ["DTS-HDMA", "DTS-HDHR", "DTS-X", "DTS-HD"]):
        info.add("DTS")
    if all(i in title for i in ["sub", "forced"]):
        info.add("HC")
    if "opus" in title and "AV1" in info:
        info.add("OPUS")
    if "MULTI" in info and info.intersection({"MULTI-AUDIO", "MULTI-SUB"}):
        info.discard("MULTI")
    return info


def strip_non_ascii_and_unprintable(text):
    """
    Stirps non ascii and unprintable characters from string
    :param text: text to clean
    :return: cleaned text
    """
    return _ASCII_NON_PRINTABLE.sub("", text)


@functools.lru_cache(maxsize=4096)  # pure; cloud matching re-cleans the same titles ~100x per file
def clean_title(title, broken=None):
    """
    Returns a cleaned version of the provided title
    :param title: title to be cleaned
    :param broken: set to 1 to remove apostophes, 2 to replace with spaces
    :return: cleaned title
    """
    title = g.deaccent_string(title)
    title = strip_non_ascii_and_unprintable(title)
    title = title.lower()

    apostrophe_replacement = "s"
    if broken == 1:
        apostrophe_replacement = ""
    elif broken == 2:
        apostrophe_replacement = " s"

    title = _APOSTROPHE_SUBS.sub(apostrophe_replacement, title)

    title = _SINGLE_QUOTE.sub("", title)
    title = _SEPARATORS.sub(" ", title)
    title = _WHITESPACE.sub(" ", title)
    title = _AMPERSAND.sub("and", title)

    return title.strip()


@functools.lru_cache(maxsize=4096)
def _is_matchable_title(title):
    if not title or not clean_title(title):
        return False
    return not any(ord(c) > 127 and c.isalpha() and "LATIN" not in unicodedata.name(c, "") for c in title)


def matchable_titles(titles):
    """
    Titles that can be compared with ASCII release names.
    clean_title() drops other alphabets, so a Japanese or Russian title would shrink to a leftover like "2" or "ii"
    that is part of nearly every file name.
    """
    return [title for title in titles if _is_matchable_title(title)]


@functools.lru_cache(maxsize=4096)
def _title_in_text(title, text):
    """Whole-word search, so "K" or "Air" is not found inside another word."""
    end = r"(?![a-z0-9])" if title[-1:].isdigit() else r"(?![a-z])"
    return re.search(rf"(?<![a-z0-9]){re.escape(title)}{end}", text) is not None


def remove_from_title(title, target, clean=True):
    """
    Strips provided string from given title
    :param title: release title
    :param target: the string to be stripped
    :param clean: if true, performs a title clean
    :return: stripped title
    """
    if not target:
        return title

    title = title.replace(f" {str(target).lower()} ", " ")
    title = title.replace(f".{str(target).lower()}.", " ")
    title = title.replace(f"+{str(target).lower()}+", " ")
    title = title.replace(f"-{str(target).lower()}-", " ")
    if clean:
        title = f"{clean_title(title)} "
    else:
        title += " "

    return re.sub(r"\s+", " ", title)


def remove_country(title, country, clean=True):
    """
    Strips country from title
    :param title: title to strip from
    :param country: country of item
    :param clean: set to True if the title should be cleaned as well
    :return: processed title
    """
    title = title.lower()
    if title is None or country is None:
        return title

    if isinstance(country, (list, set)):
        for c in country:
            title = _remove_country(clean, c.lower(), title)
    else:
        title = _remove_country(clean, country.lower(), title)

    return title


def _remove_country(clean, country, title):
    if country in ["gb", "uk"]:
        title = remove_from_title(title, "gb", clean)
        title = remove_from_title(title, "uk", clean)
    else:
        title = remove_from_title(title, country, clean)
    return title


def _get_regex_pattern(titles, suffixes_list, non_escaped_suffixes=None):
    pattern = r"^(?:"
    for title in titles:
        title = title.strip()
        if len(title) > 0:
            pattern += f"{re.escape(title)} |"
    pattern = f"{pattern[:-1]})+(?:"
    for suffix in suffixes_list:
        suffix = suffix.strip()
        if len(suffix) > 0:
            pattern += f"{re.escape(suffix)}|"
    if non_escaped_suffixes:
        for suffix in non_escaped_suffixes:
            pattern += f"{suffix}|"
    pattern = f"{pattern[:-1]})+"
    return re.compile(pattern)


def check_title_match(title_parts, release_title, simple_info):
    """
    Performs cleaning of title and attempts to do a simple matching of title
    :param title_parts: stringed/listed version of title
    :param release_title: sources release title
    :param simple_info: simplified meta data of item
    :return:
    """
    title = f"{clean_title(' '.join(title_parts))} "

    country = simple_info.get("country", "")
    year = simple_info.get("year", "")
    title = remove_country(title, country)
    title = remove_from_title(title, year)

    return release_title.startswith(title)


def check_episode_number_match(release_title):
    """
    Confirms that the release title contains an season and episode number
    :param release_title: Release title of source
    :return: True if present else False
    """
    return _EPISODE_NUMBERS.match(release_title) is not None


def check_episode_title_match(show_titles, release_title, simple_info):
    """
    Simplified loose title matching for episode items
    :param show_titles: tv show titles
    :param release_title: release title of source
    :param simple_info: simplified meta data
    :return: True if match found else False
    """
    release_title = clean_title(release_title)
    if simple_info.get("episode_title", None) is not None:
        episode_title = clean_title(simple_info["episode_title"])
        if len(episode_title.split(" ")) >= 3 and episode_title in release_title:
            for title in show_titles:
                if release_title.startswith(clean_title(title)):
                    return True
    return False


_FOLDER_ORDER = re.compile(r"(^|[/\\])\s*\d{1,3}\.\s+(?=[^/\\]*[/\\])")  # "02. Kizumonogatari/" is not episode 2


def build_cloud_match_title(item: dict) -> str:
    """Combine cloud folder/path/filename for matching (TorBox, Offcloud, etc.)."""
    if not isinstance(item, dict):
        return ""
    parts: list[str] = []
    for key in ("folder_name", "name", "path", "release_title", "short_name"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            parts.append(_FOLDER_ORDER.sub(r"\1", value.strip()))
    return clean_title(" ".join(parts))


def build_cloud_file_title(item: dict) -> str:
    """Filename-only title for cloud episode/season matching (avoids folder season false positives)."""
    if not isinstance(item, dict):
        return ""
    for key in ("name", "release_title", "short_name", "path"):  # TorBox and Offcloud put the whole path in "name"
        value = item.get(key)
        if not isinstance(value, str):
            continue
        segment = value.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
        if segment.strip():
            return clean_title(segment.strip())
    return ""


def build_cloud_path_parts(item: dict) -> list[str]:
    """The uncleaned file name, then its folders from the nearest to the outermost."""
    parts: list[str] = []
    for value in (
        next((v for v in map(item.get, ("name", "release_title", "short_name")) if isinstance(v, str) and v.strip()), ""),
        item.get("path"),
        item.get("folder_name"),
    ):
        if isinstance(value, str):
            segments = [segment.strip() for segment in _FOLDER_ORDER.sub(r"\1", value).replace("\\", "/").split("/")]
            parts.extend(segment for segment in reversed(segments) if segment and segment not in parts)
    return parts


def build_torrent_match_title(file_item: dict) -> str:
    """Combine torrent file path segments for episode matching inside season packs."""
    if not isinstance(file_item, dict):
        return ""
    path = file_item.get("path")
    if isinstance(path, str) and path.strip():
        return clean_title(path.replace("\\", "/").replace("/", " "))
    return build_cloud_match_title(file_item)


# Paths in anime BD/packs that are never the requested numbered episode (auto-resolve only).
_ANIME_PACK_AUTO_JUNK = (
    "web preview",
    "creditless",
    "bd menu",
    "menu vol",
    " ncop",
    " nced",
    "opening nc",
    "ending nc",
    "no clean opening",
    "no clean ending",
    "clean opening",
    "clean ending",
    " promotional",
    " pv ",
    " op mkv",
    " ed mkv",
    " ed episode",
)


def _episode_season_from_item_args(args: dict) -> int:
    try:
        return int((args.get("info") or {}).get("season", 1))
    except (TypeError, ValueError):
        return 1


def _anime_pack_junk_for_auto_pick(path: str, *, specials_playback: bool) -> bool:
    """True when a file path should not be auto-selected for this episode request."""
    text = clean_title((path or "").replace("\\", "/").replace("/", " "))
    if not text:
        return False
    haystack = f" {text} "
    if any(marker in haystack for marker in _ANIME_PACK_AUTO_JUNK):
        return True
    if " preview" in haystack and (" ep " in haystack or "episode" in haystack):
        return True
    # Numbered episode play: skip obvious menu/promo lines; S00 specials keep OVA/special paths.
    if not specials_playback and " menu " in haystack and "bd menu" not in haystack:
        if "vol" in haystack or "disc" in haystack:
            return True
    return False


def _filter_anime_pack_files_for_playback(folder_details: list[dict], args: dict) -> list[dict]:
    from resources.lib.anime.scrape import is_anime_item

    info = args.get("info") or {}
    if not is_anime_item(info, args):
        return folder_details

    season = _episode_season_from_item_args(args)
    specials_playback = season == 0
    filtered: list[dict] = []
    for row in folder_details:
        path = row.get("path") if isinstance(row, dict) else ""
        if not specials_playback and _HALF_EPISODE.search(str(path or "").rsplit("/", 1)[-1]):
            continue
        if _anime_pack_junk_for_auto_pick(str(path or ""), specials_playback=specials_playback):
            continue
        filtered.append(row)
    return filtered


def _menu_season_int(simple_info: dict) -> int | None:
    raw = simple_info.get("season_number")
    if raw in (None, ""):
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _menu_episode_int(simple_info: dict) -> int | None:
    raw = simple_info.get("episode_number")
    if raw in (None, ""):
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _parse_anime_pack_episode_index(release_title: str, simple_info: dict) -> int | None:
    """
    Fansub season packs: ``[Group] Show Title 017 (BD ...)`` or ``Show Title - 03.mkv``.
    """
    if not simple_info.get("isanime"):
        return None
    cleaned = _strip_release_number_noise(release_title)
    if not cleaned:
        return None
    haystack = f" {cleaned} "
    for title in _show_titles_from_simple_info(simple_info):
        for candidate in (
            clean_title_with_simple_info(title, simple_info),
            clean_title(title),
        ):
            if not candidate or len(candidate) < 2:
                continue
            for title_variant in _cour_episode_title_variants(candidate):
                # A folder range such as "01-25" is cleaned to a number before the
                # filename. The file's own number is the later one, so use that.
                matches = list(
                    re.finditer(
                        rf"(?:^|\s){re.escape(title_variant)}(?:\s|[\-\[\(])+(\d{{1,4}})(?!\d)",
                        haystack,
                    )
                )
                if matches:
                    return int(matches[-1].group(1))
    if _release_show_title_loose(release_title, simple_info):
        dash = re.search(
            r" - (\d{1,4})(?!\d)(?:\.(?:mkv|mp4|avi|wmv|m4v|ts|m2ts|webm|iso)|\s|\[|$)",
            haystack,
        )
        if dash:
            return int(dash.group(1))
    return None


def _anime_pack_index_loose_match(release_title: str, simple_info: dict) -> bool | None:
    """
    When a pack-style index is present after the show title, require an exact menu episode match.
    Returns None when this rule does not apply (fall through to other matchers).
    """
    menu_season = _menu_season_int(simple_info)
    menu_ep = _menu_episode_int(simple_info)
    if not simple_info.get("isanime") or menu_season is None or menu_season <= 0 or menu_ep is None:
        return None
    parsed = _parse_anime_pack_episode_index(release_title, simple_info)
    if parsed is None:
        return None
    return parsed == menu_ep


def _pick_anime_pack_file_by_menu_episode(
    dict_key: str, dictionary_list: list, simple_info: dict
) -> dict | None:
    """Prefer files whose anchored pack index equals the menu episode (e.g. 001 for S1E1)."""
    menu_ep = _menu_episode_int(simple_info)
    if menu_ep is None:
        return None
    matches: list[dict] = []
    for item in dictionary_list:
        if dict_key == "path":
            match_title = build_torrent_match_title(item)
        else:
            value = item.get(dict_key, "")
            match_title = build_torrent_match_title({"path": value}) if value else ""
        parsed = _parse_anime_pack_episode_index(match_title, simple_info)
        if parsed == menu_ep:
            matches.append(item)
    if not matches:
        return None
    return max(matches, key=lambda row: int(row.get("size", 0) or 0))

def _torrent_episode_file_matches(match_title: str, episode_regex, simple_info: dict) -> bool:
    """Episode-only matching for files inside torrent season packs."""
    if episode_regex(match_title):
        return True
    return cloud_loose_episode_match(match_title, simple_info)


def _torrent_episode_file_match_tier(match_title: str, episode_regex, simple_info: dict) -> int:
    """0 = no match, 2 = strict anchored regex, 1 = loose / title fallback."""
    if not match_title:
        return 0
    menu_season = _menu_season_int(simple_info)
    if simple_info.get("isanime") and menu_season is not None:
        if _anime_pack_junk_for_auto_pick(
            match_title.replace(" ", "/"),
            specials_playback=menu_season == 0,
        ):
            return 0
    if episode_regex(match_title):
        return 2
    if cloud_loose_episode_match(match_title, simple_info):
        return 1
    return 0


def _show_titles_from_simple_info(simple_info: dict) -> list[str]:
    titles = [simple_info.get("show_title") or ""]
    titles.extend(simple_info.get("show_aliases") or [])
    return matchable_titles(titles)


# Words that name no show: "Solo Leveling Season 2" must not match every "Season 1" folder.
_GENERIC_TITLE_TOKENS = frozenset(("the", "and", "season", "part", "cour", "second", "third", "final"))
_SUBTITLE_SEPARATOR = re.compile(r":\s|\s[-~\u2013]")


def _release_contains_show_title(release_title: str, simple_info: dict) -> bool:
    for title in _show_titles_from_simple_info(simple_info):
        for candidate in (
            clean_title_with_simple_info(title, simple_info),
            clean_title(title),
        ):
            if candidate and _title_in_text(candidate, release_title):
                return True

    if simple_info.get("isanime"):
        haystack = f" {release_title} "
        for title in _show_titles_from_simple_info(simple_info):
            # Files often drop the subtitle: "Frieren - 01" for "Frieren: Beyond Journey's End".
            main_title = clean_title(_SUBTITLE_SEPARATOR.split(title, maxsplit=1)[0])
            if len(main_title) >= 5 and f" {main_title} " in haystack:
                return True
            # "Clevatess S2" is released as "Clevatess.S02E02". Only when the file states its season: a plain
            # "Clevatess - 02" is season 1.
            base_title = _SEASON_MARKER.split(clean_title(title), maxsplit=1)[0].strip()
            if (
                base_title != clean_title(title)
                and len(base_title) >= 5
                and f" {base_title} " in haystack
                and (_SEASON_MARKER.search(haystack) or _explicit_season_episode_pairs(haystack))
            ):
                return True
    return False


@functools.lru_cache(maxsize=65536)
def _similar_words(a: str, b: str) -> bool:
    """Romaji spellings and typos of one word (kyoushitsu/kyoshitsu): one letter off, two in long words."""
    if a == b:
        return True
    shortest = min(len(a), len(b))
    allowed = 2 if shortest >= 8 else 1
    if shortest < 5 or a[0] != b[0] or abs(len(a) - len(b)) > allowed:
        return False
    row = list(range(len(b) + 1))  # edit distance
    for i, x in enumerate(a, 1):
        diagonal, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            diagonal, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, diagonal + (x != y))
    return row[-1] <= allowed


def _release_matches_season_episode(release_title: str, season: str, episode: str) -> bool:
    if not season or not episode:
        return False

    season_int = str(int(season)) if str(season).isdigit() else season
    episode_int = str(int(episode)) if str(episode).isdigit() else episode
    season_fill = str(season).zfill(2)
    episode_fill = str(episode).zfill(2)

    # Spaces stay in: "S02E02 1080p" would become episode 021080 and "Season 3/3x07" would become 33x07.
    # Episode digits must not continue into a longer number (S01E05 vs S01E050).
    if re.search(rf"s0*{re.escape(season_int)} ?(?:e\d+)*?e0*{re.escape(episode_int)}(?!\d)", release_title, re.IGNORECASE):
        return True
    if re.search(rf"(?<!\d)0?{re.escape(season_int)} ?x ?0?{re.escape(episode_int)}(?!\d)", release_title, re.IGNORECASE):
        return True

    for pattern in (
        f"season {season} episode {episode}",
        f"season {season_fill} episode {episode_fill}",
        f"season {season} ep {episode}",
        f"season {season_fill} ep {episode_fill}",
    ):
        if pattern in release_title:
            return True
    return False


def _release_show_title_loose(release_title: str, simple_info: dict) -> bool:
    """Show identity when exact substring fails (romaji typos, EN title absent from file)."""
    if _release_contains_show_title(release_title, simple_info):
        return True
    if not simple_info.get("isanime"):
        return False
    haystack = f" {clean_title(release_title)} "
    words = set(haystack.split())
    for title in _show_titles_from_simple_info(simple_info):
        for candidate in (
            clean_title_with_simple_info(title, simple_info),
            clean_title(title),
        ):
            if not candidate:
                continue
            tokens = [t for t in candidate.split() if len(t) >= 3 and t not in _GENERIC_TITLE_TOKENS]
            if len(tokens) < 2:
                continue
            hits = sum(1 for t in tokens if any(_similar_words(t, word) for word in words))
            # Short titles need every word: two of three also fit a spin-off (Mahouka Koukou no Rettousei/Yuutousei).
            if hits >= (len(tokens) if len(tokens) <= 3 else (len(tokens) * 2 + 2) // 3):
                return True
            if f" {tokens[0]} " in haystack and f" {tokens[-1]} " in haystack:
                return True
    return False


def _cour_episode_title_variants(candidate: str):
    """Release folders often drop leading articles (The/A/An) vs Simkl titles."""
    variants = [candidate]
    for prefix in ("the ", "a ", "an "):
        if candidate.startswith(prefix) and len(candidate) > len(prefix) + 1:
            stripped = candidate[len(prefix) :].strip()
            if stripped and stripped not in variants:
                variants.append(stripped)
    return variants


def _release_matches_anime_cour_episode(
    release_title: str, episode: str, simple_info: dict
) -> bool:
    """
    Fansub/cour file names: ``Show - 01`` / ``Show 01`` without SxxExx (Erai-raws, etc.).
    Matching uses cleaned titles (hyphens become spaces).
    """
    if episode in (None, "") or not str(episode).isdigit():
        return False

    ep_int = str(int(episode))
    ep_fill = str(episode).zfill(2)
    ep_fill3 = str(episode).zfill(3)
    ep_tokens = (ep_fill3, ep_fill, ep_int)
    haystack = f" {release_title} "
    for title in _show_titles_from_simple_info(simple_info):
        for candidate in (
            clean_title_with_simple_info(title, simple_info),
            clean_title(title),
        ):
            if not candidate or len(candidate) < 2:
                continue
            for title_variant in _cour_episode_title_variants(candidate):
                esc = re.escape(title_variant)
                for ep_token in ep_tokens:
                    if re.search(
                        rf"(?:^|\s){esc}(?:\s|[\-\[\(])+{re.escape(ep_token)}(?!\d)",
                        haystack,
                    ):
                        return True
    return False


def _release_matches_anime_pack_episode_token(release_title: str, episode: str) -> bool:
    """
    Fansub ``Show - 01.mkv`` when cour title anchor fails (romaji typos, hyphen→space clean).
    The caller has checked that it is the right show.
    """
    if episode in (None, "") or not str(episode).isdigit():
        return False
    haystack = f" {_strip_release_number_noise(release_title)} "
    ep_int = str(int(episode))
    ep_fill = str(episode).zfill(2)
    ep_fill3 = str(episode).zfill(3)
    for ep_token in (ep_fill3, ep_fill, ep_int):
        if re.search(
            rf"(?<![a-z0-9])(?:e|ep|episode)?{re.escape(ep_token)}(?:\s|$)",
            haystack,
        ):
            return True
    return False


def _release_matches_specials_menu_episode(release_title: str, episode: str) -> bool:
    """
    Menu season 0 (Specials): SP##, Special ##, OVA ## when standard S00E## is absent.
    Requires episode digits not to continue into a longer number (Special 1 vs Special 10).
    """
    if episode in (None, "") or not str(episode).isdigit():
        return False

    ep_int = str(int(episode))
    ep_fill = str(episode).zfill(2)
    ep_tokens = [ep_fill]
    if ep_int != ep_fill:
        ep_tokens.append(ep_int)

    compact = release_title.replace(" ", "").lower()
    haystack = f" {release_title.lower()} "

    for ep_token in ep_tokens:
        if re.search(
            rf"(?:^|[\s.\[\(_\-])sp[.\-_ ]?{re.escape(ep_token)}(?!\d)",
            haystack,
            re.IGNORECASE,
        ):
            return True
        if re.search(
            rf"(?<![a-z0-9])sp[.\-_]?{re.escape(ep_token)}(?!\d)",
            compact,
            re.IGNORECASE,
        ):
            return True

    for ep_token in ep_tokens:
        for pattern in (
            rf"\bspecial[.\-_ ]+{re.escape(ep_token)}(?!\d)",
            rf"\bova[.\-_ ]+special[.\-_ ]+{re.escape(ep_token)}(?!\d)",
            rf"\bova[.\-_ ]+{re.escape(ep_token)}(?!\d)",
        ):
            if re.search(pattern, haystack, re.IGNORECASE):
                return True
    return False


_RELEASE_RESOLUTION_NOISE = re.compile(r"\b(?:2160|1440|1080|720|576|480)p\b|\b(?:4|8)k\b", re.IGNORECASE)
_RELEASE_AUDIO_CHANNEL_NOISE = re.compile(r"\b(?:2 0|5 1|7 1)(?: ?ch)?\b|\b(?:2|6|8)ch\b", re.IGNORECASE)
_RELEASE_SIZE_NOISE = re.compile(r"\b\d+(?: \d+)? ?(?:gb|mb|kib|mib|gib)\b", re.IGNORECASE)
_RELEASE_TAG_NOISE = re.compile(r"\b(?=[a-f]*\d)[0-9a-f]{8}\b|(?:\b|(?<=\d))v\d\b")  # checksum; "v2", "05v2"
_EXPLICIT_SEASON_EPISODE = re.compile(r"s0*(\d{1,2}) ?((?:e0*\d{1,4})+)(?!\d)", re.IGNORECASE)
_EXPLICIT_X_EPISODE = re.compile(r"(?<!\d)(\d{1,2}) ?x ?(?!26[456])0*(\d{1,4})(?!\d)", re.IGNORECASE)  # not "S2 x265"


@functools.lru_cache(maxsize=4096)
def _strip_release_number_noise(release_title: str) -> str:
    """Drop resolution, audio-channel, and size tags so they are not read as episode numbers."""
    text = clean_title(release_title)
    text = _RELEASE_RESOLUTION_NOISE.sub(" ", text)
    text = _RELEASE_AUDIO_CHANNEL_NOISE.sub(" ", text)
    text = _RELEASE_SIZE_NOISE.sub(" ", text)
    text = _RELEASE_TAG_NOISE.sub(" ", text)
    return _WHITESPACE.sub(" ", text).strip()


def _explicit_season_episode_pairs(release_title: str) -> set[tuple[int, int]]:
    text = clean_title(release_title)
    pairs: set[tuple[int, int]] = set()
    for match in _EXPLICIT_SEASON_EPISODE.finditer(text):
        season = int(match.group(1))
        for episode in re.findall(r"e0*(\d{1,4})", match.group(2), re.IGNORECASE):
            pairs.add((season, int(episode)))
    for match in _EXPLICIT_X_EPISODE.finditer(text):
        pairs.add((int(match.group(1)), int(match.group(2))))
    return pairs


def _requested_season_episode_pairs(simple_info: dict) -> set[tuple[int, int]]:
    pairs: set[tuple[int, int]] = set()
    for _label, season, episode in _anime_cloud_coordinate_sets(simple_info):
        try:
            pairs.add((int(season), int(episode)))
        except (TypeError, ValueError):
            continue
    return pairs


def _explicit_coordinates_conflict(release_title: str, simple_info: dict) -> bool:
    """True when the filename states a season/episode that is not the one requested."""
    found = _explicit_season_episode_pairs(release_title)
    if not found:
        return False
    requested = _requested_season_episode_pairs(simple_info)
    if not requested:
        return False
    return found.isdisjoint(requested)


_SEASON_MARKER = re.compile(r"\b(?:season ?|s)0*(\d{1,2})\b|\b(\d{1,2})(?:st|nd|rd|th) season\b")


_TITLE_NUMBERS = {"ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, **{str(n): n for n in range(2, 10)}}
_TITLE_NUMBER_END = re.compile(rf" (?:{'|'.join(_TITLE_NUMBERS)})$")
_DASH_EPISODE = re.compile(r"\s-\s?(\d{1,4})(?:v\d)?(?=[\s\[(.]|$)", re.IGNORECASE)
_HALF_EPISODE = re.compile(r"\s-\s?\d{1,4}\.5(?=[\s\[(.]|$)")  # recap "Show - 06.5"
_PART_WORDS = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")
_TITLED_PART = re.compile(rf"(.*[a-z].*) part (\d{{1,2}}|{'|'.join(_PART_WORDS)})$")
_PART_NUMBER = re.compile(r"\bpart \d{1,2}\b")
_BARE_EPISODE = re.compile(  # "07 - Title.mkv", "[07] Title.mkv", "Episode 7.mkv"; not "05-06", "720p", "3.5"
    r"\s*\[?(?:e|ep|episode)?[\s.\-]*(\d{1,4})(?:v\d)?(?!-\d|\.\d)(?=[\s\-.\]]|$)", re.IGNORECASE
)
_EXTRAS_FOLDERS = frozenset(
    ("extra", "extras", "nc", "bonus", "featurettes", "behind the scenes", "deleted scenes", "interviews", "trailers",
     "previews", "sample", "samples", "ost", "specials")
)


_LEADING_TAGS = re.compile(r"^(?:\s*[\[(][^\])]*[\])])+")  # "[Group] "
_NAME_END = re.compile(r"\s-\s|[\s.]s?\d|^s?\d", re.IGNORECASE)  # the name of a file ends at its number
_NAMELESS_WORDS = _GENERIC_TITLE_TOKENS | _EXTRAS_FOLDERS | {"episode", "episodes", "disc", "disk", "vol", "volume"}


@functools.lru_cache(maxsize=64)
def _season_titles(titles: tuple) -> tuple:
    """
    (all titles, series titles), longest first. A series title is what is left without the season: "Psycho-Pass 3"
    gives "psycho pass". Alone it stands for season 1.
    """
    every, series = set(), set()
    for title in titles:
        full = clean_title(title)
        main = clean_title(_SUBTITLE_SEPARATOR.split(title, maxsplit=1)[0])
        for name in (full, main):
            base = _TITLE_NUMBER_END.sub("", _SEASON_MARKER.split(name, maxsplit=1)[0].strip())
            if base != name or name != full:
                series.add(base)
            every.update((name, base))
    every, series = ({name for name in names if len(name) >= 3} for names in (every, series))
    return tuple(sorted(every, key=len, reverse=True)), frozenset(series)


def _seasons_in_name(text: str, simple_info: dict) -> set[int]:
    """Seasons a cleaned name states. "Off & Monster Season - 04" is episode 4 of a show called "... Season"."""
    for title in map(clean_title, _show_titles_from_simple_info(simple_info)):
        if title.endswith(" season") and not _SEASON_MARKER.search(title):
            text = re.sub(rf"(?<![a-z0-9]){re.escape(title)}(?= \d)", " ", text)
    return {int(a or b) for a, b in _SEASON_MARKER.findall(text)}


def _names_another_show(path_parts: list[str], simple_info: dict) -> bool:
    """
    True for "Koyomimonogatari/Koyomimonogatari 04.mkv" in a collection whose outer folder also lists the requested
    show: neither the file nor its nearest named folder is that show.
    """
    stem = _LEADING_TAGS.sub("", os.path.splitext(path_parts[0])[0].replace("_", " "))
    name = clean_title(_NAME_END.split(stem, maxsplit=1)[0])
    titles = [clean_title(title) for title in _show_titles_from_simple_info(simple_info)]

    def words(text):
        return {word for word in text.split() if len(word) >= 3 and word not in _NAMELESS_WORDS}

    own_words = words(name)
    if not own_words or _release_show_title_loose(clean_title(path_parts[0]), simple_info):
        return False
    if any(_similar_words(a, b) for title in titles for a in words(title) for b in own_words):
        return False  # a short form such as "Kaguya - 05"
    for part in path_parts[1:]:
        folder = clean_title(_LEADING_TAGS.sub("", part))
        if words(_SEASON_MARKER.sub(" ", folder)):
            return not any(_title_in_text(title, folder) for title in titles)
    return False


def _titled_part(title: str) -> tuple[frozenset, int] | None:
    """Words and number of "Hitagi Crab, Part 1" or "Nadeko Draw, Part One"."""
    match = _TITLED_PART.match(clean_title(title))
    if not match:
        return None
    number = match.group(2)
    return frozenset(match.group(1).split()), int(number) if number.isdigit() else _PART_WORDS.index(number) + 1


def _other_titled_part(file_name: str, simple_info: dict) -> bool:
    """True for "02 - Ougi Formula, Part 2.mkv" when the episode is "Sodachi Riddle, Part 1", whatever its number."""
    pieces = os.path.splitext(file_name)[0].split(" - ")
    wanted = _titled_part(simple_info.get("episode_title") or "")
    found = _titled_part(pieces[-1]) if len(pieces) > 1 else None
    return bool(wanted and found) and (wanted[1] != found[1] or wanted[0].isdisjoint(found[0]))


def _bare_episode_number(file_name: str, simple_info: dict) -> int | None:
    """The number a file name starts with, when the folder has to name the show. "86 - 04" starts with the title 86."""
    match = _BARE_EPISODE.match(file_name.replace("_", " "))
    if not match:
        return None
    cleaned = clean_title(os.path.splitext(file_name)[0])
    if any(cleaned.startswith(f"{clean_title(title)} ") for title in _show_titles_from_simple_info(simple_info)):
        return None
    return int(match.group(1))


def _file_episode_number(file_name: str, simple_info: dict) -> int | None:
    """Episode number of "07 - Title.mkv" or "Show - 07.mkv"."""
    number = _bare_episode_number(file_name, simple_info)
    if number is None:
        dash = _DASH_EPISODE.search(file_name.replace("_", " "))
        number = int(dash.group(1)) if dash else None
    return number


def _names_only_the_show(part: str, simple_info: dict) -> bool:
    """"The Office", "The Office (2005)" or "The Office S03", but not "Lost in Space" for the show Lost."""
    text = clean_title(part)
    countries = simple_info.get("country") or ()
    countries = {countries.lower()} if isinstance(countries, str) else {str(c).lower() for c in countries}
    for title in map(clean_title, _show_titles_from_simple_info(simple_info)):
        if text == title:
            return True
        if text.startswith(f"{title} "):
            following = text[len(title) :].split()[0]
            if re.match(r"\d|s\d", following) or following in {"season", "complete", "series", *countries}:
                return True
    return False


def _folder_episode_match(path_parts: list[str], simple_info: dict) -> bool | None:
    """
    "The Office/Season 3/07 - Branch Closing.mkv": the folders name the show and the season, the file only the episode.
    None when the names do not say enough. Anime has its own rules in cloud_loose_episode_match().
    """
    season, episode = _menu_season_int(simple_info), _menu_episode_int(simple_info)
    if not season or episode is None or _explicit_season_episode_pairs(path_parts[0]):
        return None
    number = _file_episode_number(path_parts[0], simple_info)
    if number is None or not any(_names_only_the_show(part, simple_info) for part in path_parts):
        return None
    for part in path_parts[1:]:
        found = {int(a or b) for a, b in _SEASON_MARKER.findall(clean_title(part))}
        if found:
            return found == {season} and number == episode
    return None


def _season_conflict(path_parts: list[str], simple_info: dict) -> bool:
    """
    True when the file belongs to another season. The file name decides, then its nearest folder: a pack "S1+S2" has
    a folder per season. "Psycho-Pass - 05" or "Psycho-Pass/05" without any season is season 1.
    """
    if not simple_info.get("isanime") or not _menu_season_int(simple_info):
        return False
    requested = {season for season, _episode in _requested_season_episode_pairs(simple_info)}
    if not requested or _explicit_season_episode_pairs(path_parts[0]):  # S02E05 was compared already
        return False
    every, series = _season_titles(tuple(_show_titles_from_simple_info(simple_info)))
    plain_title = False
    bare_number = _bare_episode_number(path_parts[0], simple_info) is not None
    for index, part in enumerate(path_parts):
        text = _strip_release_number_noise(part)
        found = _seasons_in_name(text, simple_info)
        if found:
            return found.isdisjoint(requested)
        title = next((name for name in every if _title_in_text(name, text)), None)
        if title is None:
            continue
        numbers = re.search(rf"(?<![a-z0-9]){re.escape(title)} (?:({'|'.join(_TITLE_NUMBERS)}) )?\d{{1,4}}\b", text)
        if numbers and numbers.group(1):  # "Psycho-Pass 2 - 05"
            return _TITLE_NUMBERS[numbers.group(1)] not in requested
        if title not in series and 1 not in requested:  # for season 1 a folder can still say "S2"
            return False
        plain_title = plain_title or bool(numbers if index == 0 else bare_number)
    return plain_title and 1 not in requested


def _without_season_titles(text: str, simple_info: dict) -> str:
    """Drop the show titles and seasons, so "Show 2 - OVA" has no episode 2."""
    for title in _season_titles(tuple(_show_titles_from_simple_info(simple_info)))[0]:
        text = re.sub(rf"(?<![a-z0-9]){re.escape(title)}(?![a-z0-9])", " ", text)
    return _SEASON_MARKER.sub(" ", text)


def _release_matches_absolute_episode(release_title: str, absolute_number: str) -> bool:
    if absolute_number in (None, ""):
        return False
    abs_num = str(absolute_number).lstrip("0") or "0"
    padded = str(absolute_number).zfill(3)
    haystack = f" {_strip_release_number_noise(release_title)} "
    for needle in (
        f" {padded} ",
        f" {abs_num} ",
        f"-{padded}-",
        f"-{abs_num}-",
        f" e{abs_num} ",
        f" ep{abs_num} ",
        f" episode {abs_num} ",
    ):
        if needle in haystack:
            return True
    return False


def _anime_cloud_coordinate_sets(simple_info: dict) -> list[tuple[str, str, str]]:
    """Return (label, season, episode) tuples to try for anime cloud matching."""
    candidates: list[tuple[str, str, str]] = []
    seen: set[tuple[str, str]] = set()

    def add(label: str, season, episode) -> None:
        if season in (None, "") or episode in (None, ""):
            return
        key = (str(season), str(episode))
        if key in seen:
            return
        seen.add(key)
        candidates.append((label, str(season), str(episode)))

    add("tvdb", simple_info.get("tvdb_season_number"), simple_info.get("tvdb_episode_number"))
    add("menu", simple_info.get("season_number"), simple_info.get("episode_number"))
    add("anime_cour", simple_info.get("alternative_season"), simple_info.get("alternative_episode"))
    # TMDB-named files (JJK S2E1 = TMDB S1E25). Same season, other episode (Naruto S2E1 = TMDB S2E33)
    # would collide with a different TVDB-named episode, so only when the seasons differ.
    if str(simple_info.get("tmdb_season") or "") != str(simple_info.get("tvdb_season_number") or ""):
        add("tmdb", simple_info.get("tmdb_season"), simple_info.get("tmdb_episode"))
    return candidates


def cloud_loose_episode_match(
    release_title: str, simple_info: dict, file_title: str | None = None, file_name: str = ""
) -> bool:
    """
    Loose episode matching for cloud files when release-group prefixes break anchored regex.
    release_title may include folders and identifies the show. The episode number is read from file_title when that
    has one: "Season 1" or "01-12" in a folder name is not an episode. file_name is the uncleaned file name.
    """
    if _explicit_coordinates_conflict(release_title, simple_info):
        return False
    release_title = clean_title(release_title)
    if simple_info.get("isanime"):
        if not _release_show_title_loose(release_title, simple_info):
            return False
    elif not _release_contains_show_title(release_title, simple_info):
        return False

    if simple_info.get("isanime"):
        for _label, season, episode in _anime_cloud_coordinate_sets(simple_info):
            if _release_matches_season_episode(release_title, season, episode):
                return True
        number = _file_episode_number(file_name, simple_info)
        if number is not None and _menu_season_int(simple_info):
            return number == _menu_episode_int(simple_info)
        number_title = _strip_release_number_noise(file_title or "")
        if not re.search(r"\d", number_title):
            number_title = release_title
        index_match = _anime_pack_index_loose_match(number_title, simple_info)
        if index_match is not None:
            return index_match
    else:
        season = str(simple_info.get("season_number") or "")
        episode = str(simple_info.get("episode_number") or "")
        if _release_matches_season_episode(release_title, season, episode):
            return True

    menu_season = _menu_season_int(simple_info)
    if (
        simple_info.get("isanime")
        and menu_season is not None
        and menu_season > 0
    ):
        menu_episode = str(simple_info.get("episode_number") or "")
        if menu_episode and _release_matches_anime_cour_episode(
            number_title, menu_episode, simple_info
        ):
            return True
        token_title = _without_season_titles(_strip_release_number_noise(number_title), simple_info)
        without_part = _PART_NUMBER.sub(" ", token_title)  # "03 - Mayoi Snail, Part 1" is episode 3
        if re.search(r"\d", without_part):
            token_title = without_part
        if menu_episode and _release_matches_anime_pack_episode_token(token_title, menu_episode):
            parsed = _parse_anime_pack_episode_index(number_title, simple_info)
            if parsed is not None:
                return parsed == _menu_episode_int(simple_info)
            return True
    if menu_season == 0:
        menu_episode = str(simple_info.get("episode_number") or "")
        if menu_episode and _release_matches_specials_menu_episode(release_title, menu_episode):
            return True

    use_absolute = not (simple_info.get("isanime") and menu_season is not None and menu_season > 0)
    if use_absolute:
        for abs_key in ("simkl_episode_number", "absolute_number"):
            absolute_number = simple_info.get(abs_key)
            if absolute_number in (None, ""):
                continue
            if _release_matches_absolute_episode(release_title, str(absolute_number)):
                return True

    return check_episode_title_match(
        [clean_title_with_simple_info(title, simple_info) for title in _show_titles_from_simple_info(simple_info)],
        release_title,
        simple_info,
    )


def cloud_episode_item_matches(
    release_title: str,
    *,
    episode_regex,
    season_regex,
    simple_info: dict,
    file_title: str | None = None,
    path_parts: list[str] | None = None,
) -> bool:
    """Return True when a cloud file path matches the requested episode. path_parts: build_cloud_path_parts()."""
    if _explicit_coordinates_conflict(file_title or release_title, simple_info):
        return False
    match_title = clean_title(release_title)
    file_title_clean = clean_title(file_title) if file_title else match_title
    path_parts = path_parts or [file_title_clean, match_title]
    if _season_conflict(path_parts, simple_info):
        return False
    if (
        simple_info.get("isanime")
        and _menu_season_int(simple_info)
        and (
            _anime_pack_junk_for_auto_pick(file_title_clean, specials_playback=False)  # NCOP, NCED, menus
            or _HALF_EPISODE.search(path_parts[0])
            or _other_titled_part(path_parts[0], simple_info)
            or _names_another_show(path_parts, simple_info)
        )
    ):
        return False
    if (
        _menu_season_int(simple_info)
        and not _explicit_season_episode_pairs(path_parts[0])
        and any(clean_title(part) in _EXTRAS_FOLDERS for part in path_parts[1:3])
    ):
        return False
    if not simple_info.get("isanime"):
        folder_match = _folder_episode_match(path_parts, simple_info)
        if folder_match is not None:
            return folder_match

    if episode_regex(match_title) or episode_regex(file_title_clean):
        return True
    # Season-pack regex must not run on folder paths (e.g. "Beyblade X Season 1/...").
    # Nor on a single video: "Show S2 - 05.mkv" is not the whole season.
    if f".{file_title_clean.rsplit(' ', 1)[-1]}" not in g.common_video_extensions and season_regex(file_title_clean):
        return True
    if cloud_loose_episode_match(match_title, simple_info, file_title_clean, path_parts[0]):
        return True
    if file_title_clean != match_title and cloud_loose_episode_match(
        file_title_clean, simple_info, file_name=path_parts[0]
    ):
        return True
    return False


def filter_movie_title(org_release_title, release_title, movie_title, simple_info):
    """
    More complex matching of titles for movie items
    :param org_release_title: Original release title of source
    :param release_title: Sources release title
    :param movie_title: Title of Movie
    :param simple_info: Simplified meta data
    :return: True if match found, else False
    """
    year = simple_info.get("year")
    if not year:
        return False
    if org_release_title is not None and year not in org_release_title:
        return False

    title = clean_title(movie_title)
    release_title = clean_title(release_title)

    if "season" in release_title and "season" not in title:
        return False
    if check_episode_number_match(release_title):
        return False

    title_broken_1 = clean_title(movie_title, broken=1)
    title_broken_2 = clean_title(movie_title, broken=2)

    return (
        check_title_match([title], release_title, simple_info)
        or check_title_match([title_broken_1], release_title, simple_info)
        or check_title_match([title_broken_2], release_title, simple_info)
    )


def clean_title_with_simple_info(title, simple_info):
    """
    Cleaning of title and stripping of some known meta data
    :param title: identified title
    :param simple_info: simplified metadata
    :return: cleaned title
    """
    title = f"{clean_title(title)} "
    country = simple_info.get("country", "")
    title = remove_country(title, country)
    year = simple_info.get("year", "")
    title = remove_from_title(title, year)
    title = _WHITESPACE.sub(" ", title)
    return title.rstrip()


def get_filter_single_episode_fn(simple_info):
    """
    Constructs and returns a method to match episode titles
    :param simple_info: simplified metadata
    :return: method that can be used to match titles
    """
    try:
        show_title, season, episode, alias_list = (
            simple_info["show_title"],
            simple_info["season_number"],
            simple_info["episode_number"],
            simple_info["show_aliases"],
        )
    except KeyError:
        raise CannotGenerateRegexFilterException("simple_info must contain (show_title, season_number, episode_number)")

    titles = matchable_titles([show_title, *alias_list])
    if not titles:
        return lambda _release_title: False

    clean_titles = []
    for title in titles:
        clean_titles.append(re.escape(clean_title_with_simple_info(title, simple_info)))

    pattern = r"^(?:{titles})+ ?(?:{year})? ?(?:s0?{ss}e0?{ep}(?: |e\d\d?)|season\ 0?{ss}\ episode\ 0?{ep})+".format(
        titles=" ?|".join(clean_titles),
        year=re.escape(simple_info["year"]),
        ss=re.escape(season),
        ep=re.escape(episode),
    )
    regex = re.compile(pattern)

    def filter_fn(release_title):
        """
        Method to match release titles with supplied metadata
        :param release_title: source release title
        :return: True if match found, else False
        """
        release_title = clean_title(release_title)
        if regex.match(release_title):
            return True

        return check_episode_title_match(clean_titles, release_title, simple_info)

    return filter_fn


def get_filter_season_pack_fn(simple_info):
    """
    Constructs and returns a method to match season pack titles
    :param simple_info: simplified metadata
    :return: method that can be used to match titles
    """
    show_title, season, alias_list = (
        simple_info["show_title"],
        simple_info["season_number"],
        simple_info["show_aliases"],
    )

    titles = matchable_titles([show_title, *alias_list])
    if not titles:
        return lambda _release_title: False

    season_fill = season.zfill(2)
    season_check = f"s{season}"
    season_fill_check = f"s%{season_fill}"
    season_full_check = f"season {season}"
    season_full_fill_check = f"season {season_fill}"

    clean_titles = []
    for title in titles:
        clean_titles.append(clean_title_with_simple_info(title, simple_info))

    suffixes = [
        season_check,
        season_fill_check,
        season_full_check,
        season_full_fill_check,
    ]
    regex_pattern = _get_regex_pattern(clean_titles, suffixes)

    def filter_fn(release_title):
        """
        Method to match release titles with supplied metadata
        :param release_title: source release title
        :return: True if match found, else False
        """
        episode_number_match = check_episode_number_match(release_title)
        if episode_number_match:
            return False

        return bool(re.match(regex_pattern, release_title))

    return filter_fn


def _positive_int_or_none(value) -> int | None:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed >= 1 else None


def get_filter_show_pack_fn(simple_info):
    """
    Constructs and returns a method to match show pack titles
    :param simple_info: simplified metadata
    :return: method that can be used to match titles
    """
    show_title, season, alias_list, no_seasons, country, year = (
        simple_info["show_title"],
        simple_info["season_number"],
        simple_info["show_aliases"],
        simple_info["no_seasons"],
        simple_info["country"],
        simple_info["year"],
    )

    no_seasons_int = _positive_int_or_none(no_seasons)
    if no_seasons_int is None:

        def filter_fn(_release_title):
            return False

        return filter_fn

    no_seasons = str(no_seasons_int)

    titles = matchable_titles([show_title, *alias_list])
    if not titles:
        return lambda _release_title: False
    for idx, title in enumerate(titles):
        titles[idx] = clean_title_with_simple_info(title, simple_info)

    all_season_ranges = []
    all_seasons = "1 "
    season_count = 2
    while season_count <= no_seasons_int:
        all_season_ranges.append(f"{all_seasons}and {season_count}")
        all_seasons += f"{season_count} "
        all_season_ranges.append(all_seasons)
        season_count += 1

    all_season_ranges = [x for x in all_season_ranges if season in x]

    def get_pack_names(release_title):
        """
        Method to match release titles with supplied metadata
        :param release_title: source release title
        :return: True if match found, else False
        """
        no_seasons_fill = no_seasons.zfill(2)
        no_seasons_minus_one = str(int(no_seasons) - 1)
        no_seasons_minus_one_fill = no_seasons_minus_one.zfill(2)

        results = [
            f'all {no_seasons} seasons',
            f'all {no_seasons_fill} seasons',
            f'all {no_seasons_minus_one} seasons',
            f'all {no_seasons_minus_one_fill} seasons',
            f"all of serie {no_seasons} seasons",
            f"all of serie {no_seasons_fill} seasons",
            f"all of serie {no_seasons_minus_one} seasons",
            f"all of serie {no_seasons_minus_one_fill} seasons",
            f"all torrent of serie {no_seasons} seasons",
            f"all torrent of serie {no_seasons_fill} seasons",
            f"all torrent of serie {no_seasons_minus_one} seasons",
            f"all torrent of serie {no_seasons_minus_one_fill} seasons",
        ]

        for season_range in all_season_ranges:
            results.append(f"{season_range}")
            results.append(f"season {season_range}")
            results.append(f"seasons {season_range}")

        if "series" not in release_title:
            results.append("series")

        if 'boxset' not in release_title:
            results.append('boxset')

        if 'collection' not in release_title:
            results.append('collection')

        return results

    def get_pack_names_range(last_season):
        """
        Constructs a list of season range strings for regex
        :param last_season: stringed season number
        :return: list of strings for regex comparison
        """
        last_season_fill = last_season.zfill(2)

        return [
            f"{last_season} seasons",
            f"{last_season_fill} seasons",
            f"season 1 {last_season}",
            f"season 01 {last_season_fill}",
            f"season1 {last_season}",
            f"season01 {last_season_fill}",
            f"season 1 to {last_season}",
            f"season 01 to {last_season_fill}",
            f"season 1 thru {last_season}",
            f"season 01 thru {last_season_fill}",
            f"seasons 1 {last_season}",
            f"seasons 01 {last_season_fill}",
            f"seasons1 {last_season}",
            f"seasons01 {last_season_fill}",
            f"seasons 1 to {last_season}",
            f"seasons 01 to {last_season_fill}",
            f"seasons 1 thru {last_season}",
            f"seasons 01 thru {last_season_fill}",
            f"full season 1 {last_season}",
            f"full season 01 {last_season_fill}",
            f"full season1 {last_season}",
            f"full season01 {last_season_fill}",
            f"full season 1 to {last_season}",
            f"full season 01 to {last_season_fill}",
            f"full season 1 thru {last_season}",
            f"full season 01 thru {last_season_fill}",
            f"full seasons 1 {last_season}",
            f"full seasons 01 {last_season_fill}",
            f"full seasons1 {last_season}",
            f"full seasons01 {last_season_fill}",
            f"full seasons 1 to {last_season}",
            f"full seasons 01 to {last_season_fill}",
            f"full seasons 1 thru {last_season}",
            f"full seasons 01 thru {last_season_fill}",
            f"s1 {last_season}",
            f"s1 s{last_season}",
            f"s01 {last_season_fill}",
            f"s01 s{last_season_fill}",
            f"s1 to {last_season}",
            f"s1 to s{last_season}",
            f"s01 to {last_season_fill}",
            f"s01 to s{last_season_fill}",
            f"s1 thru {last_season}",
            f"s1 thru s{last_season}",
            f"s01 thru {last_season_fill}",
            f"s01 thru s{last_season_fill}",
        ]

    suffixes = get_pack_names(show_title)
    seasons_count = _positive_int_or_none(season) or 1
    while seasons_count <= no_seasons_int:
        suffixes += get_pack_names_range(str(seasons_count))
        seasons_count += 1

    non_escaped_suffixes = [
        "(?!season)(?<!season)complete",
    ]

    regex_pattern = _get_regex_pattern(titles, suffixes, non_escaped_suffixes=non_escaped_suffixes)

    def filter_fn(release_title):
        """
        Method to match release titles with supplied metadata
        :param release_title: source release title
        :return: True if match found, else False
        """
        episode_number_match = check_episode_number_match(release_title)
        if episode_number_match:
            return False

        return bool(re.match(regex_pattern, release_title))

    return filter_fn


def is_file_ext_valid(file_name):
    """
    Checks if the video file type is supported by Kodi
    :param file_name: name/path of file
    :return: True if video file is expected to be supported else False
    """
    return file_name.endswith(g.common_video_extensions)


def _full_meta_episode_regex(args):
    """
    Takes an episode items full meta and returns a regex object to use in title matching
    :param args: Full meta of episode item
    :return: compiled regex object
    """
    episode_info = args["info"]
    show_title = clean_title(episode_info["tvshowtitle"])
    country = episode_info.get("country", "")
    if isinstance(country, (list, set)):
        country = '|'.join(country)
    country = country.lower()
    year = episode_info.get("year", "")
    episode_title = clean_title(episode_info.get("title", ""))
    season = str(episode_info.get("season", ""))
    episode = str(episode_info.get("episode", ""))

    if episode_title == show_title or len(re.findall(r"^\d+$", episode_title)) > 0:
        episode_title = None

    reg_string = (
        r"(?#SHOW TITLE)(?:{show_title})"
        r"? ?"
        r"(?#COUNTRY)(?:{country})"
        r"? ?"
        r"(?#YEAR)(?:{year})"
        r"? ?"
        r"(?:(?:[s[]?)0?"
        r"(?#SEASON){season}"
        r"[x .e]|(?:season 0?"
        r"(?#SEASON){season} "
        r"(?:episode )|(?: ep ?)))(?:\d?\d?e)?0?"
        r"(?#EPISODE){episode}"
        r"(?:e\d\d)?\]? "
    )

    reg_string = reg_string.format(show_title=show_title, country=country, year=year, season=season, episode=episode)

    if episode_title:
        reg_string += f"|{episode_title}"

    reg_string = reg_string.replace("*", ".")

    return re.compile(reg_string)


def get_best_episode_match(dict_key, dictionary_list, item_information):
    """
    Attempts to identify the best matching file/s for a given item and list of source files
    :param dict_key: internal key of dictionary in dictionary list to run checks against
    :param dictionary_list: list of dictionaries containing source title
    :param item_information: full meta of episode object
    :return: dictionaries that best matched requested episode
    """
    regex = _full_meta_episode_regex(item_information)
    files = []

    for i in dictionary_list:
        i.update({"regex_matches": regex.findall(clean_title(i[dict_key].split("/")[-1].replace("&", " ").lower()))})
        files.append(i)
    files = [i for i in files if len(i["regex_matches"]) > 0]

    if not files:
        return None

    files = sorted(files, key=lambda x: len(" ".join(x["regex_matches"])), reverse=True)

    return files[0]


_EPISODE_FILE_TOKEN = re.compile(
    r"(?:^|[\s._\[\-\(])(?:episode|ep)[\s._\-]*0*(\d{1,4})(?!\d)",
    re.IGNORECASE,
)


def _optional_positive_int(value) -> int | None:
    if value in (None, ""):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _episode_token_targets(simple_info: dict) -> list[int]:
    """Episode numbers to look for in Episode.NN / Ep.NN file names."""
    menu = _menu_episode_int(simple_info)
    absolute = _optional_positive_int(
        simple_info.get("simkl_episode_number") or simple_info.get("absolute_number")
    )
    alternative = _optional_positive_int(simple_info.get("alternative_episode"))
    targets: list[int] = []
    # A full-series pack numbers Episode.13 for season 2 episode 1. Do not also
    # accept Episode.01 once the absolute number and the menu number disagree.
    if simple_info.get("isanime") and absolute and menu and absolute != menu:
        targets.append(absolute)
        if alternative and alternative not in targets and alternative != menu:
            targets.append(alternative)
        return targets
    for number in (menu, absolute, alternative):
        if number and number not in targets:
            targets.append(number)
    return targets


def _episode_numbers_in_filename(filename: str) -> set[int]:
    numbers: set[int] = set()
    for match in _EPISODE_FILE_TOKEN.finditer(filename or ""):
        numbers.add(int(match.group(1)))
    return numbers


def _pick_file_by_episode_token(dict_key, dictionary_list, simple_info):
    """Pick Episode.NN / Ep.NN inside a pack when the show-title matchers miss."""
    targets = _episode_token_targets(simple_info or {})
    if not targets or not dictionary_list:
        return None
    rows = []
    for item in dictionary_list:
        path = str(item.get("path") or item.get(dict_key) or "")
        base = path.replace("\\", "/").rsplit("/", 1)[-1]
        numbers = _episode_numbers_in_filename(base)
        if numbers:
            rows.append((item, numbers, base))
    for target in targets:
        hits = [row for row in rows if target in row[1]]
        if not hits:
            continue
        hits.sort(key=lambda row: int(row[0].get("size") or 0), reverse=True)
        return hits[0][0]
    return None


def get_best_episode_match_cloud(dict_key, dictionary_list, item_information, simple_info=None):
    """
    Cloud-style episode matching for torrent season packs (full path + anime loose matching).
    Falls back to legacy basename regex when no cloud-style matches are found.
    """
    if not dictionary_list:
        return None

    if simple_info is None:
        from resources.lib.modules.getSources import Sources

        simple_info = Sources._build_simple_show_info(item_information)

    try:
        episode_regex = get_filter_single_episode_fn(simple_info)
    except CannotGenerateRegexFilterException:
        return get_best_episode_match(dict_key, dictionary_list, item_information)

    menu_season = _menu_season_int(simple_info)
    if simple_info.get("isanime") and menu_season is not None and menu_season > 0:
        dictionary_list = [
            item
            for item in dictionary_list
            if not _other_titled_part(str(item.get(dict_key) or "").rsplit("/", 1)[-1], simple_info)
        ] or dictionary_list
        indexed = _pick_anime_pack_file_by_menu_episode(dict_key, dictionary_list, simple_info)
        if indexed is not None:
            return indexed

    matches: list[tuple[int, dict, str]] = []
    for item in dictionary_list:
        if dict_key == "path":
            match_title = build_torrent_match_title(item)
        else:
            value = item.get(dict_key, "")
            match_title = build_torrent_match_title({"path": value}) if value else ""

        tier = _torrent_episode_file_match_tier(match_title, episode_regex, simple_info)
        if tier:
            path_hint = (item.get("path") or item.get(dict_key) or match_title or "")[:160]
            matches.append((tier, item, path_hint))

    if not matches:
        legacy = get_best_episode_match(dict_key, dictionary_list, item_information)
        token = None if legacy is not None else _pick_file_by_episode_token(dict_key, dictionary_list, simple_info)
        if legacy is not None:
            return legacy
        return token

    menu_ep = _menu_episode_int(simple_info)

    def _cloud_pick_sort_key(row: tuple[int, dict, str]) -> tuple:
        tier, item, path_hint = row
        parsed = _parse_anime_pack_episode_index(path_hint, simple_info)
        file_name = str(item.get(dict_key) or "").replace("\\", "/").rsplit("/", 1)[-1]
        # A folder such as "Show [TV-1]" makes every file match episode 1: the file's own number decides.
        exact_index = menu_ep is not None and menu_ep in (parsed, _file_episode_number(file_name, simple_info))
        distance = abs(parsed - menu_ep) if parsed is not None and menu_ep is not None else 9999
        return (-tier, -int(exact_index), distance, -int(item.get("size", 0) or 0))

    matches.sort(key=_cloud_pick_sort_key)
    _tier, picked, _path_hint = matches[0]
    return picked


def only_file_of_episode_release(files, release_title, item_information):
    """
    The single file of a release named after this episode, when the file shortens the show name:
    "Revo Barai - 01.mkv" in "Kashita Maryoku wa ~Revo Barai~ de Kyousei Choushuu - 01".
    """
    if len(files) != 1 or not release_title:
        return None
    from resources.lib.modules.getSources import Sources

    simple_info = Sources._build_simple_show_info(item_information)
    file_name = files[0]["path"].replace("\\", "/").rsplit("/", 1)[-1]
    if _explicit_coordinates_conflict(file_name, simple_info):
        return None
    if _file_episode_number(file_name, simple_info) not in (None, _menu_episode_int(simple_info)):
        return None
    release = [{"path": release_title.replace("/", " ")}]
    return files[0] if get_best_episode_match_cloud("path", release, item_information, simple_info) else None


def rd_storage_variant_episode_match(
    storage_variant: dict,
    item_information: dict,
    simple_info: dict | None = None,
) -> bool:
    """
    True when a Real Debrid instantAvailability / check_hash ``rd`` variant
    contains a playable file matching the requested episode (cloud-style rules).
    """
    if not isinstance(storage_variant, dict) or not item_information:
        return False

    rows: list[dict] = []
    for row in storage_variant.values():
        if not isinstance(row, dict):
            continue
        path = row.get("filename") or row.get("path") or ""
        if not isinstance(path, str) or not path.strip():
            continue
        if not is_file_ext_valid(path):
            continue
        rows.append(
            {
                "path": path,
                "size": row.get("filesize") or row.get("size") or 0,
            }
        )

    if not rows:
        return False

    filtered = filter_files_for_resolving(rows, item_information)
    if not filtered:
        return False

    return (
        get_best_episode_match_cloud(
            "path", filtered, item_information, simple_info=simple_info
        )
        is not None
    )


def clear_extras_by_string(args, extra_string, folder_details):
    """
    Strips source files that are identified to contain files related to show/movie extras
    :param args: full metadata of requested playback item
    :param extra_string: string used to identify bad source files
    :param folder_details: normalised list of source files
    :return: cleaned list of folder items
    """
    keys_to_confirm_against = ["title", "tvshowtitle"]
    if int(args["info"].get("season", 1)) == 0:
        return folder_details
    for key in keys_to_confirm_against:
        if extra_string in args["info"].get(key, ""):
            return []

    folder_details = [
        i for i in folder_details if extra_string not in clean_title(i["path"].split("/")[-1].replace("&", " ").lower())
    ]
    folder_details = [
        i
        for i in folder_details
        if not any(True for folder in i["path"].split("/") if extra_string.lower() == folder.lower())
    ]

    return [i for i in folder_details if extra_string not in i["path"]]


def filter_files_for_resolving(folder_details, args):
    """
    Ease of use method to filter common strings with clear_extras_by_string
    :param folder_details: normalised list of source files
    :param args: full meta of requested playback item
    :return: cleaned list of folder items
    """
    folder_details = clear_extras_by_string(args, "extras", folder_details)
    folder_details = clear_extras_by_string(args, "specials", folder_details)
    folder_details = clear_extras_by_string(args, "featurettes", folder_details)
    folder_details = clear_extras_by_string(args, "deleted scenes", folder_details)
    folder_details = clear_extras_by_string(args, "sample", folder_details)
    folder_details = _filter_anime_pack_files_for_playback(folder_details, args)
    return folder_details


def de_string_size(size):
    """
    Attempts to take a stringed size eg(1GB) and return a integer size in MB
    :param size: identified size
    :type size: str
    :return: size in MB if string can be converted else None
    :rtype int|None:
    """
    if "GB" in size:
        size = float(size.replace("GB", ""))
        return int(size * 1024)
    if "MB" in size:
        size = int(size.replace("MB", "").replace(" ", "").split(".")[0])
        return size
    if "KB" in size:
        size = float(size.replace("KB", ""))
        return int(size * 0.001)
    if "MiB" in size:
        size = int(size.replace("MiB", "").replace(" ", "").split(".")[0])
        return size
    if "GiB" in size:
        size = float(size.replace("GiB", ""))
        return int(size * 1024)
    if "KiB" in size:
        size = float(size.replace("KiB", ""))
        return int(size * 0.001024)


def get_accepted_resolution_set():
    """
    Fetches set of accepted resolutions per settings
    :return: set of resolutions
    :rtype set
    """
    resolutions = ["4K", "1080p", "720p", "SD"]
    max_res = g.get_int_setting("general.maxResolution")
    min_res = g.get_int_setting("general.minResolution")

    return set(resolutions[max_res : min_res + 1])
