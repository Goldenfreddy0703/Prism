from __future__ import annotations

import copy
import json
import random
import sys
import contextlib
from functools import cached_property
from urllib import parse

import xbmc
import xbmcgui

from resources.lib.common import tools
from resources.lib.database.skinManager import SkinManager
from resources.lib.gui.windows.persistent_background import PersistentBackground
from resources.lib.indexers.simkl import SimklAPI
from resources.lib.modules.globals import g
from resources.lib.modules.list_builder import ListBuilder
from resources.lib.modules.metadataHandler import MetadataHandler
from resources.lib.simkl.ids import (
    attach_tv_show_id,
    encode_action_args,
    show_id_from_item,
    show_id_from_playlist_action_args,
    slug_from_item,
)

_QUICK_RESUME_SHOW = "smartplay.quick_resume_show"


class SmartPlay:
    """
    Provides smart operations for playback
    """

    def __init__(self, item_information):
        self.list_builder = ListBuilder()
        if not isinstance(item_information, dict):
            item_information = tools.get_item_information(item_information)
        elif "info" not in item_information:
            lookup_args = item_information.get("action_args") or item_information
            item_information = tools.get_item_information(lookup_args)
        if not isinstance(item_information, dict):
            raise TypeError("Item Information is not a dictionary")
        from resources.lib.anime.film_parts import as_episode

        self.item_information = as_episode(item_information)
        if "info" not in self.item_information:
            action_args = (self.item_information.get("action_args") or {}) if isinstance(self.item_information, dict) else {}
            episode_id = action_args.get("simkl_id")
            raise ValueError(f"Unable to load metadata for episode {episode_id}")

        self.show_simkl_id = show_id_from_item(self.item_information)
        if not self.show_simkl_id and "action_args" in self.item_information:
            self.show_simkl_id = self._extract_show_id_from_args(self.item_information["action_args"])

        self.show_slug = slug_from_item(self.item_information)

        self.display_style = g.get_int_setting("smartplay.displaystyle")
        self.simkl_api = SimklAPI()
        self._full_seasons = set()

    @staticmethod
    def _extract_show_id_from_args(action_args):
        from resources.lib.simkl.ids import (
            normalize_action_args,
            show_id_for_episode_action,
            show_id_from_args,
        )

        action_args = normalize_action_args(action_args)
        if action_args["mediatype"] in ["tvshow", "movie"]:
            return action_args["simkl_id"]
        if action_args["mediatype"] == "season":
            return show_id_from_args(action_args)
        if action_args["mediatype"] == "episode":
            return show_id_for_episode_action(action_args)
        return None

    @cached_property
    def seasons_info(self):
        """
        Fetches all season information for current show from database
        :return:
        :rtype:
        """
        from resources.lib.database.session import get_sync_database

        seasons = {}
        for item in get_sync_database().get_season_list(
            self.show_simkl_id,
            skip_watch_refresh=True,
        ):
            if not isinstance(item, dict):
                continue
            info = MetadataHandler.info(item)
            # Key by the stored row season: anime info["season"] is the display cour (Bookworm S4 = row 1).
            season_num = item.get("season")
            if season_num is None:
                season_num = info.get("season")
            if season_num is None:
                continue
            info["episode_count"] = (
                item.get("episode_count") or info.get("episode_count") or info.get("aired_episodes")
            )
            seasons[season_num] = info
        return seasons

    def resume_show(self):
        """
        Identifies resume point for a show and plays from there
        :return:
        :rtype:
        """
        g.cancel_playback()
        g.close_all_dialogs()
        g.PLAYLIST.clear()

        if not self.show_simkl_id:
            g.log("Quick Resume: missing show id", "warning")
            return

        if not self.seasons_info:
            # Never-opened shows (Discover rows) have no seasons yet: pull them like a drill-in.
            from resources.lib.database.session import get_sync_database

            try:
                get_sync_database()._ensure_simkl_episode_tree(int(self.show_simkl_id))
            except Exception:
                g.log_stacktrace()
            self.__dict__.pop("seasons_info", None)
        if not self.seasons_info:
            g.log("Quick Resume: no season data from Simkl", "warning")
            return

        window = None
        try:
            window = self._get_window()

            window.set_text(g.get_language_string(30060))
            window.show()

            window.set_text(g.get_language_string(30061))

            season_id, episode = self.get_resume_episode()

            window.set_text(g.get_language_string(30062))

            window.set_text(g.get_language_string(30063))

            self.build_playlist(season_id, episode)

            if g.PLAYLIST.size() == 0:
                g.log("Quick Resume: no episodes available to play", "warning")
                return

            window.set_text(g.get_language_string(30311))

            g.log(
                f"Beginning play from Season {season_id} Episode {episode}",
                "info",
            )

            window.close()
            # Kodi skips its resume dialog for playlists: let getSources apply the bookmark style.
            g.set_runtime_setting(_QUICK_RESUME_SHOW, int(self.show_simkl_id))
            xbmc.Player().play(g.PLAYLIST)
        finally:
            if window is not None:
                with contextlib.suppress(Exception):
                    window.close()
                del window

    def _collect_binge_episode_items(self, season_num, minimum_episode):
        """Return playable rows for the binge queue (next episodes in season)."""
        try:
            return [
                item
                for item in (
                    self.list_builder.episode_list_builder(
                        self.show_simkl_id,
                        season=season_num,
                        minimum_episode=minimum_episode,
                        smart_play=True,
                        hide_unaired=True,
                        hide_watched=False,
                        skip_update=False,
                    )
                    or []
                )
                if item is not None
            ]
        except TypeError:
            g.log(
                "Unable to add more episodes to the playlist, they may not be available for the requested season",
                "warning",
            )
            return []

    def _store_full_season(self, season_num):
        """Sync may have stored only the watched and next episodes: the queue would end after them."""
        if int(season_num) in self._full_seasons:
            return
        self._full_seasons.add(int(season_num))
        from resources.lib.database.session import get_sync_database

        try:
            db = get_sync_database()
            row = db.fetchone(
                """
                SELECT episode_count AS total,
                       (SELECT COUNT(*) FROM episodes WHERE simkl_show_id = shows.simkl_id AND season > 0) AS stored
                FROM shows WHERE simkl_id = ?
                """,
                (int(self.show_simkl_id),),
            )
            if not row or int(row["stored"] or 0) >= int(row["total"] or 0):
                return
            db._ensure_simkl_episode_tree_for_seasons(self.show_simkl_id, {int(season_num)})
            db._refresh_show_and_season_statistics(int(self.show_simkl_id))
            self.__dict__.pop("seasons_info", None)
        except Exception:
            g.log_stacktrace()

    def _storage_coords(self):
        """(season, episode) as keyed in the episodes table: anime rows use menu buckets, not cour display."""
        from resources.lib.simkl.ids import episode_num_from_info

        info = self.item_information["info"]
        catalog = info.get("catalog") or (self.item_information.get("action_args") or {}).get("catalog")
        if catalog == "anime":
            from resources.lib.anime.coordinates import anime_storage_coords

            coords = anime_storage_coords(info)
            if coords is not None:
                return coords
        episode = episode_num_from_info(info)
        return info["season"], episode if episode is not None else info.get("episode")

    def build_playlist(self, season_num=None, minimum_episode=None):
        """
        Uses available information to add relevant episodes to the current playlist
        :param season_num: Season number to build from
        :param minimum_episode: Minimum episodes to add from
        """
        from resources.lib.database.session import get_sync_database

        action_args = self.item_information.get("action_args") or {}
        if action_args.get("external_play"):
            return self._build_external_playlist(season_num, minimum_episode)

        # Quick Resume / shuffle pass both on a tvshow item, which has no season to read.
        if season_num is None or minimum_episode is None:
            stored_season, current_episode = self._storage_coords()
            if season_num is None:
                season_num = stored_season
            if minimum_episode is None:
                minimum_episode = int(current_episode) + 1

        self._store_full_season(season_num)
        playlist_items = self._collect_binge_episode_items(season_num, minimum_episode)
        g.log(
            f"SmartPlay playlist: season {season_num} from episode {minimum_episode}: "
            f"{len(playlist_items)} item(s)",
            "debug",
        )
        is_episode = self.item_information["info"].get("mediatype") == g.MEDIA_EPISODE
        if not playlist_items and not (is_episode and self.is_season_final()):
            # Continue Watching often only mills the bookmarked episode; pull the full season.
            try:
                get_sync_database()._ensure_simkl_episode_tree_for_seasons(
                    self.show_simkl_id,
                    {int(season_num)},
                )
                playlist_items = self._collect_binge_episode_items(season_num, minimum_episode)
            except Exception:
                g.log_stacktrace()

        for item in playlist_items:
            g.PLAYLIST.add(url=item[0], listitem=item[1])

    def prepare_external_playlist(self, url_extras: dict[str, str] | None = None) -> None:
        """Seed SmartPlay playlist for TMDb Helper external episode playback."""
        self._stored_external_url_extras = dict(url_extras or {})
        g.PLAYLIST.clear()
        self._add_playlist_episode(self.item_information, url_extras=self._stored_external_url_extras)

    def _external_url_extras(self) -> dict[str, str]:
        stored = getattr(self, "_stored_external_url_extras", None)
        if stored:
            return dict(stored)
        extras = self.item_information.get("external_play_url_extras")
        if isinstance(extras, dict):
            return {str(key): str(value) for key, value in extras.items()}
        return {}

    def _resolve_tmdb_show_id(self) -> int | None:
        info = self.item_information.get("info") or {}
        action_args = self.item_information.get("action_args") or {}
        for source in (action_args, info):
            for key in ("tmdb_id", "tmdb_show_id"):
                value = source.get(key)
                if value is not None:
                    try:
                        return int(value)
                    except (TypeError, ValueError):
                        continue

        if not self.show_simkl_id:
            return None

        from resources.lib.database.session import get_sync_database

        show_row = get_sync_database().get_show(self.show_simkl_id)
        if not isinstance(show_row, dict):
            return None
        if show_row.get("tmdb_id") is not None:
            return int(show_row["tmdb_id"])
        show_info = show_row.get("info")
        if isinstance(show_info, dict) and show_info.get("tmdb_id") is not None:
            return int(show_info["tmdb_id"])
        return None

    def _external_season_episode_count(self, season_num: int) -> int | None:
        tmdb_show_id = self._resolve_tmdb_show_id()
        if tmdb_show_id is not None:
            from resources.lib.modules.tmdb_helper import fetch_tmdb_season_episodes

            episodes = fetch_tmdb_season_episodes(tmdb_show_id, int(season_num))
            if episodes:
                return len(episodes)

        season = self.seasons_info.get(season_num, {})
        episode_count = season.get("episode_count") or season.get("aired_episodes")
        if episode_count is not None:
            return int(episode_count)
        return None

    def _build_external_playlist(self, season_num=None, minimum_episode=None) -> None:
        if season_num is None:
            season_num = self.item_information["info"]["season"]
        if minimum_episode is None:
            minimum_episode = int(self.item_information["info"]["episode"]) + 1

        action_args = self.item_information.get("action_args") or {}
        catalog = action_args.get("catalog") or self.item_information.get("catalog") or "tv"
        url_extras = self._external_url_extras()
        tmdb_show_id = self._resolve_tmdb_show_id()
        if tmdb_show_id is None:
            g.log("External SmartPlay: missing TMDb show id for playlist build", "warning")
            return

        from resources.lib.modules.tmdb_helper import (
            build_external_episode_menu_item,
            fetch_tmdb_season_episodes,
        )

        added = 0
        for tmdb_episode in fetch_tmdb_season_episodes(tmdb_show_id, int(season_num)):
            ep_num = int(tmdb_episode.get("episode_number") or 0)
            if ep_num < int(minimum_episode):
                continue
            menu_item = build_external_episode_menu_item(
                int(self.show_simkl_id),
                int(season_num),
                ep_num,
                catalog,
                tmdb_show_id=tmdb_show_id,
                tmdb_episode=tmdb_episode,
            )
            self._add_playlist_episode(menu_item, url_extras=url_extras)
            added += 1

        if not added:
            g.log(
                f"External SmartPlay: no further TMDb episodes found for season {season_num}",
                "debug",
            )

    def _add_playlist_episode(self, menu_item: dict, url_extras: dict[str, str] | None = None) -> None:
        url_extras = dict(url_extras or {})
        info = menu_item.get("info") or {}
        name = info.get("title") or menu_item.get("name") or ""
        action_args = menu_item.get("action_args")
        if not isinstance(action_args, dict):
            action_args = encode_action_args(menu_item)

        entry = g.add_directory_item(
            name,
            action="getSources",
            menu_item=copy.deepcopy(menu_item),
            action_args=action_args,
            bulk_add=True,
            is_playable=True,
            **url_extras,
        )
        g.PLAYLIST.add(url=entry[0], listitem=entry[1])

    def get_resume_episode(self):
        """
        Identifies playback start for a show using local Continue Watching / Next Up first,
        then Simkl remote history as a fallback.
        :return: (Season, Episode) tuple
        :rtype: tuple
        """
        from resources.lib.database.session import get_sync_database

        db = get_sync_database()

        if bookmarked := db.get_bookmarked_episode_for_show(self.show_simkl_id):
            g.log(
                f"Quick Resume: continue watching at S{bookmarked[0]:02d}E{bookmarked[1]:02d}",
                "info",
            )
            return bookmarked

        if local_next := db.get_next_episode_for_show(self.show_simkl_id):
            g.log(
                f"Quick Resume: next up at S{local_next[0]:02d}E{local_next[1]:02d}",
                "info",
            )
            # A real unwatched aired row: don't apply the overflow checks below (anime
            # rows are numbered past the season's row count, e.g. E45 in a 24-row bucket).
            return local_next

        season, episode = self._resume_episode_from_simkl_history()

        season_info = self.seasons_info.get(season)
        if season_info:
            episode_count = season_info.get("episode_count")
            if episode_count and episode > int(episode_count):
                season += 1
                episode = 1

        if self.final_episode_check(season, episode):
            season = 1
            episode = 1

        return season, episode

    def _resume_episode_from_simkl_history(self) -> tuple[int, int]:
        """Fallback: last Simkl cloud watch activity for this show."""
        get = MetadataHandler.get_simkl_info
        action = "watch"
        season = 1
        episode = 1

        history = self.simkl_api.get_json(f"sync/history/shows/{self.show_simkl_id}", limit=1)
        if isinstance(history, list) and history:
            try:
                playback_history = history[0]
                action = playback_history.get("action", "watch")
                episode_info = playback_history.get("episode") or {}
                season = get(episode_info, "season") or 1
                episode = get(episode_info, "episode") or 1
                g.log(
                    f"Quick Resume: Simkl history at S{int(season):02d}E{int(episode):02d} ({action})",
                    "info",
                )
            except (KeyError, TypeError, IndexError):
                g.log("Unable to parse Simkl resume history; defaulting to S01E01", "warning")

        if action != "watch":
            episode += 1

        return int(season), int(episode)

    def final_episode_check(self, season, episode):
        """
        True when resume coords are past the last aired regular episode (season > 0).
        """
        season = int(season)
        episode = int(episode)

        from resources.lib.database.session import get_sync_database

        db = get_sync_database()
        catalog = db.show_catalog(int(self.show_simkl_id)) or "tv"
        row = db.fetchone(
            """
            SELECT season, number FROM episodes
            WHERE simkl_show_id = ? AND catalog = ? AND air_date IS NOT NULL AND season > 0
            ORDER BY season DESC, number DESC
            LIMIT 1
            """,
            (self.show_simkl_id, catalog),
        )
        if not row:
            return False

        last_season = int(row["season"])
        last_number = int(row["number"])

        if season > last_season:
            return True
        if season == last_season and episode > last_number:
            return True
        return False

    def append_next_season(self):
        """
        Checks if current episode is the last episode for the season, if true adds next seasons episodes to playlist
        :return:
        :rtype:
        """
        episode = self.item_information["info"]["episode"]
        season = self.item_information["info"]["season"]
        action_args = self.item_information.get("action_args") or {}
        if action_args.get("external_play"):
            episode_count = self._external_season_episode_count(int(season))
            if episode_count is None or int(episode) != int(episode_count):
                return
            next_season = int(season) + 1
            if not self._external_season_episode_count(next_season):
                return
            self.build_playlist(next_season, 1)
            return

        season, episode = self._storage_coords()
        current_season_info = self.seasons_info.get(season)
        if not current_season_info or episode != current_season_info["episode_count"]:
            return

        next_season = self.seasons_info.get(season + 1)
        if not next_season:
            return

        self.build_playlist(int(season) + 1, 1)

    def pre_scrape(self):
        """
        Checks whether a item exists in the current playlist after current item and then pre-fetches results
        :return:
        :rtype:
        """
        from resources.lib.modules.last_played_source import saved_pack_pending

        if saved_pack_pending(self.item_information):
            g.log("preScrape: skipped, saved pack will supply the next file", "info")
            return

        next_position = g.PLAYLIST.getposition() + 1
        if next_position >= g.PLAYLIST.size():
            return

        url = g.PLAYLIST[next_position].getPath()  # pylint: disable=unsubscriptable-object

        if not url:
            return

        url = url.replace("getSources", "preScrape")
        g.log(f"Running Pre-Scrape: {url}")
        xbmc.executebuiltin(f'RunPlugin("{url}")')

    def shuffle_play(self):
        """
        Creates a playlist of shuffled episodes for selected show and plays it
        :return:
        :rtype:
        """

        g.PLAYLIST.clear()
        window = self._get_window()
        window.show()
        window.set_text(g.get_language_string(30062))

        from resources.lib.database.session import get_sync_database

        episode_rows = get_sync_database().get_episode_list(
            self.show_simkl_id,
            hide_unaired=False,
            hide_watched=False,
            hide_specials=True,
        )
        episode_list = [
            {
                "simkl_id": row["simkl_id"],
                "simkl_show_id": self.show_simkl_id,
                "simkl_object": {
                    "info": row.get("info") or {},
                    "art": row.get("art"),
                    "cast": row.get("cast"),
                },
            }
            for row in episode_rows
        ]
        if not episode_list:
            window.close()
            del window
            return

        window.set_text(g.get_language_string(30063))

        random.shuffle(episode_list)
        episode_list = episode_list[:40]
        attach_tv_show_id(episode_list, self.show_simkl_id, self.show_slug)

        playlist = self.list_builder.mixed_episode_builder(episode_list, smart_play=True)

        window.set_text(g.get_language_string(30064))

        for episode in playlist:
            if episode is not None:
                g.PLAYLIST.add(url=episode[0], listitem=episode[1])

        window.close()
        del window

        g.PLAYLIST.shuffle()
        xbmc.Player().play(g.PLAYLIST)

    def play_from_random_point(self):
        """
        Select a random episode for show and plays from that point onwards
        :return:
        :rtype:
        """

        import random

        g.PLAYLIST.clear()

        season_num = random.choice(list(self.seasons_info.keys()))
        playlist = self.list_builder.episode_list_builder(
            self.show_simkl_id, season=season_num, smart_play=True
        )
        random_episode = random.randint(0, len(playlist) - 1)
        playlist = playlist[random_episode]
        g.PLAYLIST.add(url=playlist[0], listitem=playlist[1])
        xbmc.Player().play(g.PLAYLIST)

    def add_episode_to_playlist(self, item_information=None, url_extras=None):
        """Append one episode getSources row to the video playlist (no playback cancel)."""
        item_information = item_information or self.item_information
        info = item_information.get("info") or {}
        if info.get("mediatype") != "episode":
            return None
        name = info.get("title") or item_information.get("name") or ""
        external_args = item_information.get("action_args") if info.get("external_play") else None
        entry = g.add_directory_item(
            name,
            action="getSources",
            menu_item=copy.deepcopy(item_information),
            action_args=(
                parse.quote(json.dumps(external_args, sort_keys=True))
                if isinstance(external_args, dict)
                else encode_action_args(item_information)
            ),
            bulk_add=True,
            is_playable=True,
            **(url_extras or {}),
        )
        g.PLAYLIST.add(url=entry[0], listitem=entry[1])
        return entry

    def create_single_item_playlist_from_info(self, url_extras=None):
        g.cancel_playback()
        g.PLAYLIST.clear()
        self.add_episode_to_playlist(url_extras=url_extras)
        return g.PLAYLIST

    def ensure_binge_playlist_expanded(self) -> None:
        """Seed and expand the SmartPlay binge queue for the episode now playing."""
        if not g.get_bool_setting("smartplay.playlistcreate"):
            return
        info = self.item_information.get("info") or {}
        if info.get("mediatype") != "episode":
            return

        if g.PLAYLIST.size() == 0:
            self.add_episode_to_playlist()

        external = (self.item_information.get("action_args") or {}).get("external_play")
        if g.PLAYLIST.size() == g.PLAYLIST.getposition() + 1 and not external:
            self._store_full_season(self._storage_coords()[0])  # before asking if this is the last episode

        if g.PLAYLIST.size() == 1 and not self.is_season_final():
            self.build_playlist()
        elif g.PLAYLIST.size() == g.PLAYLIST.getposition() + 1:
            self.append_next_season()

    @staticmethod
    def clear_other_playlist_items():
        while (pos := g.PLAYLIST.getposition() + 1) < g.PLAYLIST.size():
            g.PLAYLIST.remove(g.PLAYLIST[pos].getPath())

    def playlist_present_check(self, ignore_setting=False):
        """
        Confirms if a playlist is currently present. If not or playlist is for a different item, clear current list
        and build a new one
        :param ignore_setting: Force playlist building if setting is disabled
        :type ignore_setting: bool
        :return: Playlist if playlist is present else False
        :rtype: any
        """
        if not (g.get_bool_setting("smartplay.playlistcreate") or ignore_setting):
            return

        if self.item_information["info"]["mediatype"] != "episode":
            g.log("Movie playback requested, clearing playlist")
            g.PLAYLIST.clear()
            return

        playlist_uris = [
            g.PLAYLIST[i].getPath() for i in range(g.PLAYLIST.size())  # pylint: disable=unsubscriptable-object
        ]

        # Next Up / Continue Watching: Kodi already seeded a matching single-item playlist.
        # Resolve in this getSources call (fast setResolvedUrl) — binge queue expands on playback start.
        if len(playlist_uris) == 1 and playlist_uris[0].split("/")[-1].lstrip("?") == g.PARAM_STRING:
            return

        # Resume URLs differ from the stale Kodi playlist row — clear and resolve normally.
        if len(playlist_uris) == 1 and g.PLAYLIST.getposition() <= 0:
            g.PLAYLIST.clear()

        if g.PLAYLIST.size() == 0:
            # Combined Landscape PlayMedia leaves no playlist row. Seed one and replay
            # so playback is playlist playback; the slot is released before that replay.
            return self.create_single_item_playlist_from_info()

        if any(g.ADDON_ID not in u for u in playlist_uris):
            g.log("Cleaning up other addon items from playlist", "debug")
            self.clear_other_playlist_items()
            return

        action_args = [
            g.legacy_action_args_converter(g.legacy_params_converter(dict(parse.parse_qsl(i.split("?")[-1]))))[
                "action_args"
            ]
            for i in playlist_uris
        ]

        show_ids = {
            show_id
            for i in action_args
            if (show_id := show_id_from_playlist_action_args(i)) is not None
        }

        if len(show_ids) > 1:
            g.log("Cleaning up items from other shows", "debug")
            self.clear_other_playlist_items()
            return

        # Started from a menu over an old queue: its stale position would skip or reorder episodes.
        if not self.queue_is_at_requested_episode():
            g.log("Episode started outside the current playlist; rebuilding it", "info")
            return self.create_single_item_playlist_from_info()

    @staticmethod
    def queue_is_at_requested_episode():
        """True when Kodi's current playlist row is the episode this request plays."""
        position = g.PLAYLIST.getposition()
        if not 0 <= position < g.PLAYLIST.size():
            return False
        requested = (g.REQUEST_PARAMS.get("action_args") or {}).get("simkl_id")
        if requested is None:
            return True
        path = g.PLAYLIST[position].getPath()  # pylint: disable=unsubscriptable-object
        params = g.legacy_params_converter(dict(parse.parse_qsl(path.split("?")[-1])))
        current = g.legacy_action_args_converter(params).get("action_args")
        if isinstance(current, str):
            try:
                current = json.loads(parse.unquote(current))
            except ValueError:
                return False
        return isinstance(current, dict) and str(current.get("simkl_id")) == str(requested)

    def is_season_final(self):
        """
        Checks if episode in question is the final for the season
        :return: bool
        :rtype: True if last episode of season, else False
        """
        from resources.lib.simkl.ids import episode_num_from_info

        action_args = self.item_information.get("action_args") or {}
        if action_args.get("external_play"):
            season_num = self.item_information["info"]["season"]
            episode_count = self._external_season_episode_count(int(season_num))
            episode_num = episode_num_from_info(self.item_information["info"])
        else:
            season_num, episode_num = self._storage_coords()
            season = self.seasons_info.get(season_num, {})
            episode_count = season.get("episode_count") or season.get("aired_episodes")
        if episode_count is None:
            return True
        return episode_num is not None and episode_num == episode_count

    @staticmethod
    def handle_resume_prompt(resume_switch, force_resume_off=False, force_resume_on=False, force_resume_check=False):
        """
        Handles displaying of resume prompt for item if required
        :param resume_switch: Resume param from arg string
        :type resume_switch: any
        :param force_resume_off: Disable resuming of item
        :type force_resume_off: bool
        :param force_resume_on: Force try resuming item
        :type force_resume_on: bool
        :param force_resume_check: Force a database check for item resume point
        :type force_resume_check: bool
        :return: Resume time in seconds for item
        :rtype: int
        """
        bookmark_style = g.get_int_setting("general.bookmarkstyle")
        action_args = (g.REQUEST_PARAMS or {}).get("action_args") or {}
        quick_resume_show = g.get_runtime_setting(_QUICK_RESUME_SHOW)
        quick_resume = False
        if quick_resume_show is not None:
            g.clear_runtime_setting(_QUICK_RESUME_SHOW)
            quick_resume = str(quick_resume_show) == str(action_args.get("simkl_show_id"))
        kodi_resume_handled = (
            (g.REQUEST_PARAMS or {}).get("kodiresumehandled") == "true" and not quick_resume
        )

        if kodi_resume_handled and not force_resume_off:
            if resume_switch is None:
                return None
            try:
                resume_secs = int(float(resume_switch))
                return resume_secs if resume_secs > 0 else None
            except (TypeError, ValueError):
                return None

        if not resume_switch and not force_resume_off and bookmark_style != 2:
            simkl_id = action_args.get("simkl_id")
            if simkl_id:
                from resources.lib.database.session import get_sync_database

                if bookmark := get_sync_database().get_bookmark(simkl_id):
                    resume_switch = bookmark["resume_time"]

        # Later binge items (playlist > 1) never prompt; the Quick Resume start episode does.
        if (
            (g.PLAYLIST.size() <= 1 or quick_resume)
            and resume_switch is not None
            and bookmark_style != 2
            and not force_resume_off
        ):

            if bookmark_style == 0 and not force_resume_on:
                import datetime

                selection = xbmcgui.Dialog().contextmenu(
                    [
                        f"{g.get_language_string(30059)} {datetime.timedelta(seconds=int(resume_switch))}",
                        g.get_language_string(30331),
                    ]
                )
                if selection == -1:
                    g.cancel_playback()
                    sys.exit()
                elif selection != 0:
                    resume_switch = None
        else:
            resume_switch = None

        return resume_switch

    def _get_window(self):
        if self.display_style == 0:
            # not sure about this one either
            return PersistentBackground(
                *SkinManager().confirm_skin_path("persistent_background.xml"), item_information=self.item_information
            )
        else:
            return BackgroundWindowAdapter()


class BackgroundWindowAdapter(xbmcgui.DialogProgressBG):
    """
    Ease of use adapter for handling smart play dialogs
    """

    def __init__(self):
        super().__init__()
        self.text = ""
        self.created = False

    def show(self):
        """
        Show the dialog to the user
        :return:
        :rtype:
        """
        self.create(g.ADDON_NAME, self.text)

    def set_text(self, text):
        """
        Sets the dialog text
        :param text: Text to display to user
        :type text: str
        :return:
        :rtype:
        """
        self.text = text
        if self.created:
            self.update()

    def update(self, percent=None, heading=None, message=None):
        """
        Update dialog progress
        :param percent: Percent of progress
        :type percent: int
        :param heading: Text to set as dialog heading
        :type heading: str
        :param message: Text to set as dialog message
        :type message: str
        :return:
        :rtype:
        """
        super().update(percent, heading, message)
