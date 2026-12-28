"""Self-check for the "Prefer ... artwork from" settings (issue #46)."""
from __future__ import annotations

import unittest
from unittest import mock

from resources.lib.meta import provider_settings as ps
from resources.lib.modules.metadataHandler import MetadataHandler
from resources.lib.simkl.field_map import season_external_patch

SIMKL = "https://wsrv.nl/?url=https://simkl.in/posters/1/1_m.webp&q=90"
TMDB = "https://image.tmdb.org/t/p/original/a.jpg"


def restored(source: int, art: dict, simkl_art: dict) -> dict:
    result = {"art": dict(art)}
    handler = MetadataHandler.__new__(MetadataHandler)
    with mock.patch.object(MetadataHandler, "_effective_preferred_art_source", return_value=source):
        handler._restore_simkl_primary_art(result, {"art": simkl_art}, "tvshow")
    return result["art"]


class ArtworkSourceTest(unittest.TestCase):
    def test_chosen_source_keeps_its_poster(self):
        simkl_art = {"poster": SIMKL, "thumb": SIMKL, "fanart": "simkl-fanart"}
        art = restored(ps.ART_TMDB, {"poster": TMDB, "thumb": SIMKL}, simkl_art)
        self.assertEqual(art, {"poster": TMDB, "thumb": TMDB, "fanart": "simkl-fanart"})
        self.assertEqual(restored(ps.ART_SIMKL, {"poster": TMDB}, simkl_art), simkl_art)

    def test_stored_poster_from_another_source_is_noticed(self):
        blob = {"art": {"poster": [{"url": TMDB}]}}
        self.assertTrue(ps.poster_from_other_source({"poster": SIMKL}, ps.ART_TMDB, blob))
        self.assertFalse(ps.poster_from_other_source({"poster": TMDB}, ps.ART_TMDB, blob))
        self.assertFalse(ps.poster_from_other_source({"poster": SIMKL}, ps.ART_TMDB, None))

    def test_main_source_first_then_simkl_then_others(self):
        handler = MetadataHandler.__new__(MetadataHandler)
        handler.allowed_artwork_languages = {None, "en"}
        images = [{"url": f"{TMDB}?{n}", "size": 9, "rating": n, "language": None} for n in range(3)]
        images.append({"url": f"{TMDB}?xx", "size": 9, "rating": 99, "language": "xx"})
        simkl_art = {"poster": SIMKL, "fanart": SIMKL}
        fresh = {"tmdb_id": 1, "tvdb_id": 2}
        stored = dict(fresh, tmdb_object={"art": {"fanart": images}})

        def title_art(settings, row, simkl=simkl_art):
            g = mock.Mock()
            g.get_int_setting.side_effect = lambda key, default=None: settings.get(key, default)
            g.get_bool_setting.side_effect = lambda key, default=None: settings.get(key, key.startswith("no") or False)
            with mock.patch("resources.lib.modules.globals.g", g), mock.patch.object(
                ps, "fanart_art_usable", return_value=False
            ):
                art, source = handler._title_art(row, simkl, "movie")
            return {key: [image["url"] for image in value] for key, value in art.items()}, source

        only_simkl = {"poster": [SIMKL], "fanart": [SIMKL]}
        fill, extra = {"movies.artwork.fill": True}, {"movie.artwork.advanced": True}
        self.assertEqual(title_art({}, stored), (only_simkl, None))
        self.assertEqual(title_art({}, fresh, {"poster": SIMKL})[1], None)
        # fill: only a title that misses an image is asked for
        self.assertEqual(title_art(fill, fresh), (only_simkl, None))
        self.assertEqual(title_art(fill, fresh, {"poster": SIMKL})[1], "tmdb")
        # another type's settings do not count
        self.assertIsNone(title_art({"tvshows.artwork.fill": True}, fresh, {"poster": SIMKL})[1])
        # extra artwork: Simkl stays first, best images follow, a source without the type is not asked
        art, source = title_art({**extra, "movies.fanart_limit": 5, "movies.poster_limit": 1}, stored)
        self.assertEqual(art["fanart"], [SIMKL, f"{TMDB}?2", f"{TMDB}?1", f"{TMDB}?0"])
        self.assertEqual(source, "tvdb")
        self.assertEqual(title_art({**extra, "movies.banner": True}, fresh)[1], "tvdb")
        # TMDB as main source goes first, Simkl fills in
        art, source = title_art({"movies.preferedsource": ps.ART_TMDB}, stored)
        self.assertEqual((art["fanart"][0], art["poster"], source), (f"{TMDB}?2", [SIMKL], None))

    def test_anime_season_must_be_certain(self):
        from resources.lib.simkl.field_map import anime_site_season

        def match(*numbers, special=(0, 1)):
            raw = [{"type": "episode", "tmdb": {"season": s, "episode": e}} for s, e in numbers]
            raw.append({"type": "special", "tmdb": {"season": special[0], "episode": special[1]}})
            return anime_site_season(raw, "tmdb")

        self.assertEqual(match((4, 1), (4, 2)), 4)
        self.assertIsNone(match((1, 13), (1, 14)))  # second half of a season
        self.assertIsNone(match((1, 1), (2, 1)))
        self.assertIsNone(match((1, 1), (None, None)))
        self.assertIsNone(match((0, 1), (0, 2)))
        self.assertIsNone(match())

    def test_fanart_specials_poster_stays_with_specials(self):
        from resources.lib.indexers.fanarttv import FanartTv

        def poster(season, likes):
            image = {"url": f"{season}-{likes}", "lang": "en", "likes": likes}
            return image if season is None else dict(image, season=season)

        item = {"seasonposter": [poster(None, "6"), poster("all", "9"), poster("5", "5"), poster("05", "3")]}
        item["hdtvlogo"] = [{"url": "logo", "lang": "en", "likes": "1"}]

        def art(season):
            result = FanartTv._handle_art(FanartTv.__new__(FanartTv), item, "season", season)
            return {key: [image["url"] for image in images] for key, images in result.items()}

        self.assertEqual(art(5), {"poster": ["5-5", "05-3"], "clearlogo": ["logo"]})
        self.assertEqual(art(0)["poster"], ["None-6"])
        self.assertNotIn("poster", art(6))

    def test_season_art_is_unwrapped(self):
        art = {"poster": [{"url": TMDB}]}
        self.assertEqual(season_external_patch({"tmdb_object": {"art": art, "info": {}}}), {"tmdb_object": {"art": art}})
        self.assertEqual(season_external_patch({"tmdb_object": None}), {})


if __name__ == "__main__":
    unittest.main()
