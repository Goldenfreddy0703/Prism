"""Release calendar data: Simkl's calendar v2 file joined with AnimeSchedule's sub/dub times (no I/O here)."""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Iterable

FILTER_ALL = "all"
FILTER_POPULAR = "popular"
FILTER_MINE = "mine"
FILTER_SUB = "sub"
FILTER_DUB = "dub"

# What the filter window offers, with its field in Simkl's file; genres are hidden, the others kept.
FACETS = {"country": "country", "language": "original_language", "network": "network", "genre": "genres"}

# Simkl users tracking a title before it counts as popular. Anime has few enough airings to show them all.
_POPULAR_MIN = {"tv": 50, "movie": 5}

# Entries without a clock time carry local midnight as UTC: Japan for anime, US Eastern for the rest.
_JAPAN = timedelta(hours=9)
_US_EASTERN = timedelta(hours=-4)

_ORDINAL_SEASON = re.compile(r"\b(\d+)(?:st|nd|rd|th)[ -]season\b")


@dataclass
class Airing:
    """One title on one day; several episodes released together are one airing."""

    catalog: str
    meta: dict[str, Any]
    day: date
    simkl_id: int | None = None  # None: only AnimeSchedule lists it, `route` finds the Simkl id
    route: str | None = None
    times: dict[str, datetime] = field(default_factory=dict)  # raw / sub / dub, only when known
    episodes: list[tuple[int | None, int]] = field(default_factory=list)
    episode_title: str = ""
    finale: int | None = None
    status: str | None = None  # the user's Simkl list

    @property
    def followers(self) -> int:
        return sum(self.meta.get(key) or 0 for key in ("watching", "plan_to_watch", "completed"))

    def time(self, kind: str | None = None) -> datetime | None:
        return self.times.get(kind) if kind else min(self.times.values(), default=None)


def parse_utc(text: Any) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.year > 1 and when.tzinfo else None


def _when(entry: dict[str, Any], catalog: str, tz) -> tuple[datetime | None, date | None]:
    """(clock time or None, the user's calendar day) for one Simkl calendar entry."""
    when = parse_utc(entry.get("date"))
    if when is None:
        return None, None
    if entry.get("has_time", catalog != "movie"):
        return when, when.astimezone(tz).date()
    return None, (when + (_JAPAN if catalog == "anime" else _US_EASTERN)).date()


def _title_key(text: Any) -> str:
    text = unicodedata.normalize("NFKD", str(text or "").lower())
    return "".join(ch for ch in _ORDINAL_SEASON.sub(r"season \1", text) if ch.isalnum())


def build_airings(
    bundle: dict[str, Any],
    catalog: str,
    tz,
    statuses: dict[int, str] | None = None,
    timetable: Iterable[dict[str, Any]] = (),
) -> list[Airing]:
    metadata = bundle.get("metadata") or {}
    statuses = statuses or {}
    airings: dict[tuple, Airing] = {}
    for entry in bundle.get("calendar") or []:
        simkl_id = entry.get("simkl_id")
        meta = metadata.get(str(simkl_id))
        when, day = _when(entry, catalog, tz)
        if not meta or day is None:
            continue
        episode = entry.get("episode") or {}
        airing = airings.get((simkl_id, day))
        if airing is None:
            airing = airings[(simkl_id, day)] = Airing(
                catalog,
                meta,
                day,
                simkl_id=simkl_id,
                times={"raw": when} if when else {},
                episode_title=episode.get("title") or "",
                status=statuses.get(simkl_id),
            )
        if episode.get("episode") is not None:
            airing.episodes.append((episode.get("season"), episode["episode"]))
        airing.finale = entry.get("finale_type") or airing.finale
    _add_timetable(airings, metadata, statuses, timetable, tz)
    return list(airings.values())


def _add_timetable(airings, metadata, statuses, timetable, tz) -> None:
    """Add sub/dub times. AnimeSchedule sends no Simkl or MAL id, so titles are matched by name."""
    by_title: dict[str, int] = {}
    if timetable:
        for simkl_id, meta in metadata.items():
            names = [meta.get("title"), meta.get("title_romaji")]
            names += [alt.get("name") for alt in meta.get("alt_titles") or []]
            for key in filter(None, map(_title_key, names)):
                by_title.setdefault(key, int(simkl_id))

    for slot in timetable:
        when, kind, number = parse_utc(slot.get("episodeDate")), slot.get("airType"), slot.get("episodeNumber")
        if when is None:
            continue
        day = when.astimezone(tz).date()
        keys = (_title_key(slot.get(name)) for name in ("romaji", "title", "english", "native"))
        simkl_id = next((by_title[key] for key in keys if key in by_title), None)
        airing = airings.get((simkl_id, day))
        if airing and number in [episode for _season, episode in airing.episodes]:
            airing.times.setdefault(kind, when)
            continue
        # Raw airings are Simkl's job, and an unmatched donghua is usually a Simkl entry under another name.
        if kind not in (FILTER_SUB, FILTER_DUB) or (simkl_id is None and slot.get("donghua")):
            continue
        key = (simkl_id or slot.get("route"), day, number)
        airing = airings.get(key)
        if airing is None:
            airing = airings[key] = Airing(
                "anime",
                metadata.get(str(simkl_id)) or _slot_meta(slot),
                day,
                simkl_id=simkl_id,
                route=slot.get("route"),
                episodes=[(None, number)] if number else [],
                status=statuses.get(simkl_id),
            )
        airing.times[kind] = when


def _slot_meta(slot: dict[str, Any]) -> dict[str, Any]:
    image = slot.get("imageVersionRoute")
    romaji = slot.get("romaji") or slot.get("title")
    return {
        "title": slot.get("english") or romaji,
        "title_romaji": romaji,
        "poster": f"https://img.animeschedule.net/production/assets/public/img/{image}" if image else None,
        "runtime": f"{slot['lengthMin']}m" if slot.get("lengthMin") else None,
    }


def facet_values(meta: dict[str, Any], facet: str) -> list[str]:
    """A title's country, language, channel or genres as filter values; empty when Simkl does not know them."""
    value = meta.get(FACETS[facet]) or ""
    if facet == "genre":
        return [str(genre) for genre in value]
    if facet != "network":
        value = str(value).lower()
    if facet == "language":
        value = {"cn": "zh", "xx": ""}.get(value, value)  # Cantonese, no dialogue
    return [value] if value else []


def facet_counts(airings: Iterable[Airing], facet: str) -> dict[str, int]:
    """How many titles of the calendar have each value, most common first."""
    titles = {airing.simkl_id or airing.route: airing.meta for airing in airings}
    counts = Counter(value for meta in titles.values() for value in facet_values(meta, facet))
    return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))


def _wanted(airing: Airing, choices: dict[str, list[str]]) -> bool:
    """Only the chosen countries, languages and channels, without the hidden genres. Listed titles and unknown values stay."""
    if airing.status:
        return True
    for facet in ("country", "language", "network"):
        values = facet_values(airing.meta, facet)
        if choices.get(facet) and values and values[0] not in choices[facet]:
            return False
    return not set(facet_values(airing.meta, "genre")) & set(choices.get("genre") or ())


def _shown(airing: Airing, name: str) -> bool:
    if name == FILTER_POPULAR:
        return bool(airing.status) or airing.followers >= _POPULAR_MIN.get(airing.catalog, 0)
    if name == FILTER_MINE:
        return bool(airing.status)
    return name == FILTER_ALL or name in airing.times


def by_day(
    airings: Iterable[Airing], name: str, choices: dict[str, list[str]] | None = None
) -> dict[date, list[Airing]]:
    """Airings passing a filter, grouped by day: by time, or most followed first when there is none."""
    kind = name if name in (FILTER_SUB, FILTER_DUB) else None

    def order(airing: Airing):
        when = airing.time(kind)
        return when.timestamp() if when else float("inf"), -airing.followers

    days: dict[date, list[Airing]] = {}
    for airing in sorted((item for item in airings if _shown(item, name) and _wanted(item, choices or {})), key=order):
        days.setdefault(airing.day, []).append(airing)
    return dict(sorted(days.items()))


def episode_label(airing: Airing) -> str:
    if not airing.episodes:
        return ""
    (season, first), (last_season, last) = airing.episodes[0], airing.episodes[-1]
    label = f"S{season} E{first}" if season is not None else f"E{first}"
    if len(airing.episodes) > 1:
        label += f"-{last}" if season == last_season else f" - S{last_season} E{last}"
    return label


def countdown(seconds: float) -> str:
    minutes = max(1, int(seconds // 60))
    days, hours, minutes = minutes // 1440, minutes % 1440 // 60, minutes % 60
    if days:
        return f"{days}d {hours}h"
    return f"{hours}h {minutes}m" if hours else f"{minutes}m"


def title_row(meta: dict[str, Any], simkl_id: int) -> dict[str, Any]:
    """Simkl title record in the row shape `normalize_simkl_item` reads."""
    return {**meta, "simkl_id": simkl_id, "ids": {**(meta.get("ids") or {}), "simkl_id": simkl_id}}


def coming_soon_rows(bundle: dict[str, Any], catalog: str, tz) -> list[dict[str, Any]]:
    """Discover's Coming Soon list: every title's next airing, soonest first."""
    now = datetime.now(tz)
    metadata = bundle.get("metadata") or {}
    rows: dict[int, dict[str, Any]] = {}
    for entry in sorted(bundle.get("calendar") or [], key=lambda item: str(item.get("date"))):
        simkl_id = entry.get("simkl_id")
        meta = metadata.get(str(simkl_id))
        when, day = _when(entry, catalog, tz)
        if not meta or simkl_id in rows or day is None or (when <= now if when else day < now.date()):
            continue
        row = title_row(meta, simkl_id)
        row.update({key: entry[key] for key in ("date", "episode", "finale_type") if entry.get(key)})
        rows[simkl_id] = row
    return list(rows.values())
