"""Run: cd plugin.video.prism && py -3.8 -m resources.lib.calendar.test_schedule"""
from datetime import date, datetime, timedelta, timezone

from resources.lib.calendar.schedule import (
    build_airings,
    by_day,
    coming_soon_rows,
    countdown,
    episode_label,
    facet_counts,
)

EST = timezone(timedelta(hours=-5))


def entry(simkl_id, when, season=None, episode=None, **extra):
    return {"simkl_id": simkl_id, "date": when, "episode": {"season": season, "episode": episode, "title": "T"}, **extra}


# A season dropped at once is one card; popularity and list membership drive the filters.
tv = {
    "calendar": [entry(1, "2026-12-22T02:00:00Z", 1, n, finale_type=2 if n == 8 else None) for n in range(1, 9)]
    + [entry(2, "2026-12-22T05:00:00Z", 3, 4, has_time=False)],
    "metadata": {"1": {"title": "Big", "watching": 900}, "2": {"title": "Small", "watching": 3}},
}
big, small = build_airings(tv, "tv", EST)
assert (episode_label(big), big.day, big.finale) == ("S1 E1-8", date(2026, 12, 21), 2)
assert (episode_label(small), small.day, small.time()) == ("S3 E4", date(2026, 12, 22), None)
# A date-only entry keeps its date in every timezone.
assert build_airings(tv, "tv", timezone(timedelta(hours=-8)))[1].day == date(2026, 12, 22)
assert list(by_day([small, big], "all")) == [date(2026, 12, 21), date(2026, 12, 22)]
assert by_day([small, big], "popular") == {big.day: [big]}
mine = build_airings(tv, "tv", EST, {2: "watching"})
assert [airing.simkl_id for airing in mine if airing.status] == [2]
assert by_day(mine, "mine") == {small.day: [mine[1]]}

# Countries, languages and channels are kept, genres hidden; listed titles and unknown values always stay.
titles = {
    "1": {"country": "us", "original_language": "en", "genres": ["Drama"], "network": "TVN"},
    "2": {"country": "US", "original_language": "en", "genres": ["Reality", "Food"], "network": None},
    "3": {"country": "de", "original_language": "de", "genres": ["Soap"], "network": "tvN"},
    "4": {"country": None, "original_language": "xx", "genres": []},
}
world = {"calendar": [entry(int(n), "2026-12-22T12:00:00Z", 1, 1) for n in titles], "metadata": titles}


def kept(statuses=None, **choices):
    days = by_day(build_airings(world, "tv", EST, statuses), "all", choices)
    return sorted(airing.simkl_id for airings in days.values() for airing in airings)


assert kept() == [1, 2, 3, 4] and kept(country=[], language=[], genre=[]) == [1, 2, 3, 4]
assert kept(country=["us"]) == [1, 2, 4] and kept(country=["us", "de"], genre=["Soap"]) == [1, 2, 4]
assert kept(language=["de"]) == [3, 4] and kept(country=["us"], genre=["Reality"]) == [1, 4]
assert kept({3: "watching"}, country=["us"], genre=["Soap"]) == [1, 2, 3, 4]
assert kept(network=["tvN"]) == [2, 3, 4] and kept(network=["tvN"], country=["us"]) == [2, 4]
twice = build_airings({**world, "calendar": world["calendar"] * 2}, "tv", EST)
assert facet_counts(twice, "country") == {"us": 2, "de": 1} and facet_counts(twice, "language") == {"en": 2, "de": 1}


def slot(title, kind, when, number, **extra):
    return {"title": title, "romaji": title, "route": title.lower(), "airType": kind, "episodeDate": when,
            "episodeNumber": number, **extra}


anime = {
    "calendar": [entry(7, "2026-12-22T15:00:00Z", None, 12)],
    "metadata": {"7": {"title": "Show Season 2", "title_romaji": "Bangumi Season 2", "alt_titles": [{"name": "番組"}]}},
}
timetable = [
    slot("Bangumi 2nd Season", "raw", "2026-12-22T15:00:00Z", 12),
    slot("Bangumi 2nd Season", "sub", "2026-12-22T15:30:00Z", 12),
    slot("Bangumi 2nd Season", "dub", "2026-12-22T20:00:00Z", 9),  # dubs run episodes behind: own card
    slot("Only Dubbed", "dub", "2026-12-23T20:00:00Z", 3, english="Only Dubbed EN"),
    slot("Donghua", "sub", "2026-12-23T20:00:00Z", 3, donghua=True),
    slot("Broken", "dub", "0001-01-01T00:00:00Z", 1),
]
first, dub, unmatched = build_airings(anime, "anime", EST, {7: "watching"}, timetable)
assert (sorted(first.times), episode_label(first)) == (["raw", "sub"], "E12")
assert (dub.simkl_id, sorted(dub.times), episode_label(dub), dub.status) == (7, ["dub"], "E9", "watching")
assert (unmatched.simkl_id, unmatched.route, unmatched.meta["title"]) == (None, "only dubbed", "Only Dubbed EN")
assert by_day([first, dub, unmatched], "sub") == {first.day: [first]}

assert [countdown(s) for s in (10, 3660, 90000)] == ["1m", "1h 1m", "1d 1h"]

now = datetime.now(timezone.utc)
stamp = lambda hours: (now + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
soon = {
    "calendar": [entry(1, stamp(-5), 1, 1), entry(1, stamp(5), 1, 2), entry(1, stamp(50), 1, 3), entry(2, stamp(2), 1, 1)],
    "metadata": tv["metadata"],
}
rows = coming_soon_rows(soon, "tv", timezone.utc)
assert [(row["simkl_id"], row["episode"]["episode"]) for row in rows] == [(2, 1), (1, 2)]
assert rows[0]["ids"]["simkl_id"] == 2
assert build_airings({}, "tv", EST) == [] and coming_soon_rows({}, "tv", EST) == []
print("ok")
