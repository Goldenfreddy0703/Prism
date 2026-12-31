import copy
import importlib
import json
import sys
import threading
import time
import uuid
from functools import cached_property
from urllib import parse

import xbmc
import xbmcgui
import xbmcplugin

from resources.lib.common import tools
from resources.lib.database.simkl_sync import bookmark
from resources.lib.indexers.simkl import SimklAPI
from resources.lib.simkl.payloads import info_to_scrobble_payload
from resources.lib.modules import smartPlay
from resources.lib.modules.globals import (
    build_unique_ids_for_info,
    g,
    normalize_cast_to_actors,
    set_video_info_tag,
)
from resources.lib.modules import locale_playback, playback_streams

_KEEP_ALIVE_GENERATION = 0
_PLAYBACK_OWNER = "playback.owner_token"
_DIALOGS_CLAIM_PREFIX = "playback.player_dialogs.claim."


def _dialogs_claim_key(simkl_id) -> str:
    return f"{_DIALOGS_CLAIM_PREFIX}{simkl_id}"


def _try_claim_player_dialogs(simkl_id) -> bool:
    if simkl_id is None:
        return True
    key = _dialogs_claim_key(simkl_id)
    if g.get_bool_runtime_setting(key):
        return False
    g.set_runtime_setting(key, True)
    return True


def _clear_player_dialogs_claim(simkl_id) -> None:
    if simkl_id is None:
        return
    g.clear_runtime_setting(_dialogs_claim_key(simkl_id))


class PrismPlayer(xbmc.Player):
    """
    Class to handle playback methods and accept callbacks from Kodi player
    """

    _LOCAL_HISTORY_MIN_SECONDS = 30

    def __init__(self):
        super().__init__()

        self.simkl_id = None
        self.mediatype = None
        self.offset = None
        self.playing_file = None
        self.scrobbling_enabled = g.get_bool_setting("simkl.scrobbling")
        self.item_information = None
        self.smart_playlists = g.get_bool_setting("smartplay.playlistcreate")
        self.smart_module = None
        self.current_time = 0
        self.total_time = 0
        self.watched_percentage = 0
        self.ignoreSecondsAtStart = g.get_int_setting("simkl.ignoreSecondsAtStart")
        self.min_time_before_scrape = 600
        self.playCountMinimumPercent = g.get_int_setting("simkl.playCountMinimumPercent")
        self.dialogs_enabled = g.get_bool_setting("smartplay.playingnextdialog") or g.get_bool_setting(
            "smartplay.stillwatching"
        )
        self.pre_scrape_enabled = g.get_bool_setting("smartPlay.preScrape")
        self.playing_next_time = g.get_int_setting("playingnext.time")
        self.simkl_enabled = bool(g.get_setting("simkl.auth", ""))
        self._running_path = None

        # Skip segments (resources/lib/skip: AniSkip, TheIntroDB, SkipDB, IntroDB.app, chapter names)
        self.introdb_enabled = g.get_bool_setting("introdb.enabled")
        self.introdb_chapters = g.get_bool_setting("introdb.chapters")
        self.introdb_credits_playingnext = g.get_bool_setting("introdb.credits.playingnext")
        self.introdb_offset = g.get_int_setting("introdb.offset")
        self.introdb_segments = []
        self.introdb_fired = set()
        self._skip_sources_done = False
        self._skip_last_chapter = -1
        self._skip_last_time = 0.0

        # Flags
        self.resumed = False
        self.playback_started = False
        self.playback_error = False
        self.playback_ended = False
        self.playback_stopped = False
        self.scrobbled = False
        self.scrobble_started = False
        self.last_attempted_scrobble_stop = 0
        self.last_attempted_scrobble_pause = 0
        self.marked_watched = False
        self.ask_rating = False
        self.dialogs_triggered = False
        self.pre_scrape_initiated = False
        self.playback_timestamp = 0
        self._locale_backup = None

    @staticmethod
    def _playlist_has_next_item() -> bool:
        try:
            size = g.PLAYLIST.size()
            if size <= 1:
                return False
            position = g.PLAYLIST.getposition()
            return position >= 0 and position < size - 1
        except Exception:
            return False

    def _should_restore_catalog_locale(self) -> bool:
        """Keep per-catalog locale active while auto-advancing playlist episodes."""
        if self._playlist_has_next_item() and self.playback_ended and not self.playback_stopped:
            return False
        return True

    def _finalize_playback_progress(self) -> None:
        """Refresh position before bookmark/scrobble on natural end or user stop."""
        if self.playback_error:
            return
        if not self.playback_ended and not self.playback_stopped:
            return

        total = float(self.total_time or 0)
        if total <= 0:
            try:
                total = float(self.getTotalTime())
            except RuntimeError:
                total = 0
            if total <= 0:
                info = (self.item_information or {}).get("info") or {}
                total = float(info.get("duration") or 0)

        current = float(self.current_time or 0)
        if current <= 0:
            try:
                current = float(self.getTime())
            except RuntimeError:
                current = 0
        if current <= 0 and total > 0 and self.watched_percentage > 0:
            current = total * float(self.watched_percentage) / 100.0

        if total > 0 and current > 0:
            self.total_time = total
            self.current_time = current
            self.watched_percentage = min(
                100.0,
                tools.safe_round(current / total * 100, 2),
            )

        # Natural file end is a completed watch even if progress polling lagged.
        if self.playback_ended and not self.playback_stopped:
            self.watched_percentage = max(
                float(self.watched_percentage),
                float(self.playCountMinimumPercent),
            )

    def _reset_playback_session_state(self) -> None:
        """Clear progress/scrobble flags when a new item starts playing."""
        self.current_time = 0
        self.total_time = 0
        self.watched_percentage = 0
        self.playback_ended = False
        self.playback_stopped = False
        self.playback_error = False
        self.playback_started = False
        self.scrobbled = False
        self.scrobble_started = False
        self.marked_watched = False
        self.ask_rating = False
        self.resumed = False
        self.dialogs_triggered = False
        self.pre_scrape_initiated = False
        self.introdb_segments = []
        self.introdb_fired = set()
        self._skip_sources_done = False
        self._skip_last_chapter = -1
        self._skip_last_time = 0.0
        self._running_path = None
        self._keep_alive_generation = 0

    @cached_property
    def _simkl_api(self):
        return SimklAPI()

    @cached_property
    def bookmark_sync(self):
        from resources.lib.database.session import get_sync_database

        return get_sync_database()

    def play_source(self, stream_link, item_information, resume_time=None):
        """Method for handling playing of sources.

        :param stream_link: Direct link of source to be played or dict containing more information about the stream
        to play
        :type stream_link: str|dict
        :param item_information: Information about the item to be played
        :type item_information:dict
        :param resume_time:Time to resume the source at
        :type resume_time:int
        :rtype:None
        """
        self.pre_scrape_initiated = False
        if resume_time:
            self.offset = float(resume_time)

        if not stream_link:
            g.cancel_playback()
            return

        from resources.lib.anime.film_parts import as_episode

        self.playing_file = stream_link
        self.item_information = item_information = as_episode(item_information)
        self._reset_playback_session_state()
        self.smart_module = smartPlay.SmartPlay(item_information)
        self.mediatype = self.item_information["info"]["mediatype"]
        self.simkl_id = self.item_information["info"]["simkl_id"]
        _clear_player_dialogs_claim(self.simkl_id)

        global _KEEP_ALIVE_GENERATION
        _KEEP_ALIVE_GENERATION += 1
        self._keep_alive_generation = _KEEP_ALIVE_GENERATION
        # Cross-process: a monitor whose file never started must not adopt a later playback.
        self._owner_token = uuid.uuid4().hex
        g.set_runtime_setting(_PLAYBACK_OWNER, self._owner_token)

        if self.item_information.get("resume", "false") == "true":
            self._try_get_bookmark()

        # Do not clear MyVideos before setResolvedUrl — sync lock retries blocked playback.
        self._handle_bookmark(clear_kodi=False)
        self._add_support_for_external_simkl_scrobbling()

        self.playing_next_time = max(self.playing_next_time, self.item_information["info"].get("duration", 0) * (1 - (g.get_int_setting("playingnext.percent") / 100)))

        from resources.lib.simkl.kodi_watched_bridge import (
            arm_post_playback_suppression,
            set_prism_playback_active,
        )

        locale_backup = None
        set_prism_playback_active(True)
        try:
            locale_backup = locale_playback.apply_catalog_locale(
                locale_playback.catalog_from_item(item_information)
            )
            self._locale_backup = locale_backup

            xbmcplugin.setResolvedUrl(g.PLUGIN_HANDLE, True, self._create_list_item(stream_link))

            from resources.lib.common.plugin_invoker_gate import release_current_plugin_slot

            release_current_plugin_slot(pace_next=False)

            from resources.lib.common import tools

            tools.run_threaded(g.clear_kodi_bookmarks)

            self._keep_alive()
        finally:
            set_prism_playback_active(False)
            arm_post_playback_suppression()
            if self._should_restore_catalog_locale():
                locale_playback.restore_catalog_locale(locale_backup)
            self._locale_backup = None

    # region Kodi player overrides
    def getTotalTime(self):
        """
        Returns total time for playing file if user is playing a file
        :return: Total length of file else 0 if not playing an item
        :rtype: int
        """
        try:
            return super().getTotalTime()
        except RuntimeError:
            g.log("Trying to get player total time while not playing", "warning")
            return 0

    def getTime(self):
        """
        Gets current position in seconds from start of item
        :return: Current position or 0 if not playing a file
        :rtype: int
        """
        try:
            return current_time if (current_time := super().getTime()) > 0 else 0
        except RuntimeError:
            g.log("Trying to get player time while not playing", "warning")
            return 0

    def isPlayingVideo(self):
        """
        Returns true if currently playing item is a video file
        :return: True if playing a file and it is video else False
        :rtype: bool
        """
        return super().isPlayingVideo()

    def seekTime(self, time):
        """
        Seeks the specified amount of time as fractional seconds if playing a file. The time specified is relative to
        the beginning of the currently. playing media file.
        :param time: Time to seek as fractional seconds
        :type time: float
        :return: None
        :rtype: None
        """
        try:
            super().seekTime(time)
        except RuntimeError:
            g.log("Trying to seek player when not playing a file", "warning")

    def getSubtitles(self):
        """
        Get subtitle stream name if playing a file
        :return: Stream Name if playing a file else None
        :rtype: str, None
        """
        return subtitles if (subtitles := super().getSubtitles()) else None

    def getAvailableSubtitleStreams(self):
        """
        Get Subtitle stream names.
        :return: List of available subtitle streams
        :rtype: list, None
        """
        return super().getAvailableSubtitleStreams() if self.isPlaying() else None

    def setSubtitles(self, subtitle):
        """
        Set subtitle file and enable subtitles if currently playing an item.
        :param subtitle:  Path to file to use as source of subtitles
        :type subtitle: str
        :return: None
        :rtype: None
        """
        if self.isPlaying():
            super().setSubtitles(subtitle)
        else:
            g.log("Trying to set subtitles when not playing a file", "warning")

    def getPlayingFile(self):
        """
        Fetches the path to the playing file else returns None
        :return: Path to file
        :rtype: str/None
        """
        try:
            return super().getPlayingFile()
        except RuntimeError:
            # seems that we have a racing condition between isPlaying() and getPlayingFile()
            g.log("Trying to get playing file when not playing a file", "warning")

    # endregion

    # region Kodi player callbacks
    def onAVStarted(self):
        """
        Callback method from Kodi to advise that AV stream has started
        :return: None
        :rtype: None
        """
        self._start_playback()

    def onAVChange(self):
        """
        Callback method from Kodi to advise that AV stream has started
        This is being used as a fallback for instances where AVStarted fails
        :return: None
        :rtype: None
        """
        self._start_playback()

    def onPlayBackSeek(self, time, seekOffset):
        """
        Callback method from Kodi when a seek event has occured
        :param time: Time to seek to
        :type time: int
        :param seekOffset: Offset from previous position
        :type seekOffset: int
        :return: None
        :rtype: None
        """
        seekOffset /= 1000
        self._simkl_start_watching(offset=seekOffset, re_scrobble=True)

    def onPlayBackSeekChapter(self, chapter):
        """
        Callback method from Kodi when user performs a chapter seek.
        :param chapter: Chapter seeked to
        :type chapter: int
        :return: None
        :rtype: None
        """
        self._simkl_start_watching(re_scrobble=True)

    def onPlayBackResumed(self):
        """
        Callback method from Kodi when user resumes a paused file.
        :return: None
        :rtype: None
        """
        self._simkl_start_watching(re_scrobble=True)

    def onPlayBackEnded(self):
        """
        Callback method from Kodi when playback has finished
        :return: None
        :rtype: None
        """
        self.playback_ended = bool(self.playback_started)
        self._end_playback()
        if g.PLAYLIST.getposition() == g.PLAYLIST.size() or g.PLAYLIST.size() == 1:
            g.PLAYLIST.clear()

    def onPlayBackStopped(self):
        """
        Callback method from Kodi when user stops a file.
        :return: None
        :rtype: None
        """
        self.playback_stopped = bool(self.playback_started)
        g.PLAYLIST.clear()
        g.close_busy_dialog()
        g.close_all_dialogs()
        self._end_playback()

    def onPlayBackPaused(self):
        """
        Callback method from Kodi when user pauses a file.
        :return: None
        :rtype: None
        """
        self._handle_bookmark()
        self._simkl_stop_watching()

    def onPlayBackError(self):
        """
        Callback method from Kodi when playback stops due to an error
        :return: None
        :rtype: None
        """
        g.log("Kodi has reported an error and has stopped playback!", "warning")
        self.playback_error = True
        g.PLAYLIST.clear()
        g.close_busy_dialog()
        g.close_all_dialogs()
        self._end_playback()

    # endregion

    def _is_playback_owner(self) -> bool:
        token = getattr(self, "_owner_token", None)
        return token is None or g.get_runtime_setting(_PLAYBACK_OWNER) == token

    def _start_playback(self):
        if self.playback_started:
            return
        if not self._is_playback_owner():
            g.log(f"Player monitor for {self.simkl_id} ignored a playback it did not start", "info")
            return

        if g.get_bool_setting("playingnext.chapters"):
            last_chapter = self.final_chapter()
            if last_chapter is not None:
                duration = self.item_information["info"].get("duration") or 0
                if duration:
                    remaining_time = duration * (1 - last_chapter / 100)
                    if remaining_time > 5:
                        self.playing_next_time = min(self.playing_next_time, remaining_time)

        if self.offset and not self.resumed:
            self.seekTime(self.offset)
            self.resumed = True

        self.playback_started = True
        g.set_runtime_setting("playback.session_busy", True)
        # getSources stays in _keep_alive until the file ends; still "busy" here would block every pre-scrape.
        g.clear_runtime_setting("playback.pipeline_busy")
        self.playback_timestamp = time.time()
        self._running_path = self.getPlayingFile()

        self._fetch_introdb_segments()

        g.close_busy_dialog()
        g.close_all_dialogs()

        if self.smart_playlists and self.mediatype == "episode":
            self.smart_module.ensure_binge_playlist_expanded()

        catalog = locale_playback.catalog_from_item(self.item_information)
        playback_streams.apply_anime_streams(self, catalog=catalog)

    def _end_playback(self):
        g.clear_runtime_setting("playback.session_busy")
        _clear_player_dialogs_claim(self.simkl_id)
        self._finalize_playback_progress()
        self._handle_bookmark()
        if self.mediatype == "episode" and g.get_bool_setting("general.smart.scroll.enable", True):
            from resources.lib.modules.smart_scroll import focus_after_playback

            tools.run_threaded(
                focus_after_playback,
                self.simkl_id,
                finished=self.watched_percentage >= self.playCountMinimumPercent,
            )
        self._simkl_stop_watching()
        self._simkl_mark_playing_item_watched()
        if self.ask_rating and not g.abort_requested():
            from resources.lib.simkl.ids import encode_action_args, show_id_from_info

            self.ask_rating = False
            info = self.item_information["info"]
            is_episode = self.mediatype == "episode"  # Simkl rates the show, and an episode row can be missing.
            args = encode_action_args({
                "mediatype": "tvshow" if is_episode else "movie",
                "simkl_id": show_id_from_info(info) if is_episode else self.simkl_id,
                "catalog": info.get("catalog"),
            })
            xbmc.executebuiltin(f'RunPlugin("plugin://plugin.video.prism/?action=rateFinished&action_args={args}")')
        if g.get_bool_setting("general.force.widget.refresh.playback"):
            g.trigger_widget_refresh()

    def _get_kodi_preferred_subtitle_language(self):
        language = g.get_kodi_preferred_subtitle_language(True)
        if language == "original":
            audio_streams = self.getAvailableAudioStreams()
            if not audio_streams or len(audio_streams) == 0:
                return None
            return audio_streams[0]
        elif language == "default":
            return xbmc.getLanguage(xbmc.ISO_639_2)
        elif language in ["none", "forced_only"]:
            return None
        else:
            return language

    def _create_list_item(self, stream_link):
        info = copy.deepcopy(self.item_information["info"])
        unique_ids = build_unique_ids_for_info(info)
        g.clean_info_keys(info)
        g.convert_info_dates(info)

        if isinstance(stream_link, dict) and stream_link["type"] == "adaptive":
            if g.ADDON_USERDATA_PATH not in sys.path:
                sys.path.append(g.ADDON_USERDATA_PATH)
            provider = stream_link["provider_imports"]
            provider_module = importlib.import_module(f"{provider[0]}.{provider[1]}")
            if not hasattr(provider_module, "get_listitem") and hasattr(provider_module, "sources"):
                provider_module = provider_module.sources()
            # A scrape that ended early still blocks provider requests, which the stream lookup needs.
            from resources.lib.modules import monkey_requests

            monkey_requests.PRE_TERM_BLOCK = False
            item = provider_module.get_listitem(stream_link)
            # Use InfoTagVideo API for adaptive sources
            set_video_info_tag(item, info, unique_ids=unique_ids)
        else:
            item = xbmcgui.ListItem(path=stream_link)
            info["FileNameAndPath"] = parse.unquote(self.playing_file)
            item.setProperty("IsPlayable", "true")

            # Get cast from item information
            cast = self.item_information.get("cast", [])
            if not isinstance(cast, list):
                cast = []
            
            # Use InfoTagVideo API (Kodi 21+)
            set_video_info_tag(item, info, cast=cast, unique_ids=unique_ids)

        art = self.item_information.get("art", {})
        item.setArt(art if isinstance(art, dict) else {})
        return item

    def _add_support_for_external_simkl_scrobbling(self):
        simkl_meta = {}
        keys = {
            "tmdb_id": "tmdb",
            "imdb_id": "imdb",
            "tvdb_id": "tvdb",
            "simkl_id": "simkl",
        }

        info = self.item_information.get("info", {})
        for id_key in keys:
            meta_id = info.get(f"tvshow.{id_key}" if info.get("mediatype") == "episode" else id_key)
            if meta_id:
                simkl_meta[keys[id_key]] = meta_id

        g.HOME_WINDOW.setProperty("script.simkl.ids", json.dumps(simkl_meta, sort_keys=True))

    def _update_progress(self, offset=None):
        if not self._is_file_playing():
            return

        self.current_time = self.getTime()

        if offset is not None:
            self.current_time += offset

        if self.total_time > 0:
            try:
                self.watched_percentage = tools.safe_round(float(self.current_time) / float(self.total_time) * 100, 2)
                self.watched_percentage = min(self.watched_percentage, 100)
            except TypeError:
                pass

    def _log_debug_information(self):
        g.log(f"PlaybackIdentifedAt: {self.getTime()}", "debug")
        g.log(f"IgnoringSecondsAtStart: {self.ignoreSecondsAtStart}", "debug")
        g.log(f"PreScrapeSeconds: {self.min_time_before_scrape}", "debug")
        g.log(f"PlayCountMin: {self.playCountMinimumPercent}", "debug")
        g.log(f"DialogsEnabled: {self.dialogs_enabled}", "debug")
        g.log(f"SimklEnabled: {self.simkl_enabled}", "debug")
        g.log(f"DialogSeconds: {self.playing_next_time}", "debug")
        g.log(f"TotalMediaLength: {self.getTotalTime()}", "debug")

    # region Simkl scrobble
    def _simkl_start_watching(self, offset=None, re_scrobble=False):
        if (
            not self.simkl_enabled
            or not self.scrobbling_enabled
            or (self.scrobbled and not re_scrobble)
            or (self.scrobble_started and not re_scrobble)
        ):
            return

        if self.watched_percentage >= self.playCountMinimumPercent or self.current_time < self.ignoreSecondsAtStart:
            return

        try:
            if offset:
                self._update_progress(offset)
            post_data = info_to_scrobble_payload(self.item_information["info"], self.watched_percentage)
            self._simkl_api.scrobble_start(post_data)
        except Exception:
            g.log_stacktrace()
        self.scrobble_started = True

    def _simkl_stop_watching(self):
        if (
            not self.simkl_enabled
            or not self.scrobbling_enabled
            or self.scrobbled
            or (not self.scrobble_started and self.current_time < self.ignoreSecondsAtStart)
        ):
            return

        post_data = info_to_scrobble_payload(self.item_information["info"], self.watched_percentage)

        if post_data["progress"] >= self.playCountMinimumPercent:
            if time.time() - self.last_attempted_scrobble_stop < 30 and not g.abort_requested():
                return
            post_data["progress"] = max(post_data["progress"], 80)
            try:
                scrobble_response = self._simkl_api.scrobble_stop(post_data)
            except Exception:
                g.log_stacktrace()
                return
            finally:
                self.last_attempted_scrobble_stop = time.time()
            if scrobble_response is not None and scrobble_response.status_code in (201, 409):
                self.scrobbled = True
                self._simkl_mark_playing_item_watched()
                if scrobble_response.status_code == 201:
                    try:
                        action = scrobble_response.json()["action"]
                        if action != "scrobble":
                            g.log(f"Simkl scrobble/stop returned action: {action}", "warning")
                    except Exception:
                        g.log_stacktrace()
                return
            status = scrobble_response.status_code if scrobble_response is not None else "none"
            g.log(f"Simkl scrobble/stop returned status code: {status}", "warning")
        else:
            if (pause_time := time.time() - self.last_attempted_scrobble_pause) < 5:
                g.log(f"Simkl scrobble/pause repeat called: {pause_time}s", "warning")
            try:
                scrobble_response = self._simkl_api.scrobble_pause(post_data)
                if self.current_time < self.ignoreSecondsAtStart:
                    self._remove_playback_history(self.item_information)
            except Exception:
                g.log_stacktrace()
                return
            finally:
                self.last_attempted_scrobble_pause = time.time()
            if scrobble_response is None or scrobble_response.status_code != 201:
                status = scrobble_response.status_code if scrobble_response is not None else "none"
                g.log(f"Simkl scrobble/pause returned status code: {status}", "warning")

    def _simkl_mark_playing_item_watched(self):
        if (
            self.marked_watched
            or not self.playback_started
            or not self.watched_percentage >= self.playCountMinimumPercent
        ):
            return

        self.marked_watched = True

        if self.mediatype == "episode":
            from resources.lib.database.session import get_sync_database
            from resources.lib.simkl.watch_toggle import _apply_episode_watch_local

            db = get_sync_database()
            # Same storage coordinates as the manual toggle (anime: TVDB bucket + cour row),
            # not the display season/episode on the ListItem.
            if not _apply_episode_watch_local(db, self.item_information, watched=True):
                from resources.lib.simkl.ids import show_id_from_info

                info = self.item_information["info"]
                db.mark_episode_watched(show_id_from_info(info), info["season"], info["episode"])
            db.stamp_local_playback(self.simkl_id, self.mediatype)
            self.bookmark_sync.remove_bookmark(self.simkl_id)
        if self.mediatype == "movie":
            from resources.lib.database.session import get_sync_database

            movie_db = get_sync_database()
            movie_db.mark_movie_watched(self.simkl_id)
            movie_db.stamp_local_playback(self.simkl_id, self.mediatype)
        if not self.simkl_enabled:
            from resources.lib.database.session import get_sync_database
            from resources.lib.simkl.ids import show_id_from_info
            from resources.lib.simkl.local_history import note_title

            is_movie = self.mediatype == "movie"
            title_id = self.simkl_id if is_movie else show_id_from_info(self.item_information["info"])
            note_title(get_sync_database(), is_movie=is_movie, simkl_id=title_id)
        from resources.lib.simkl.library_status import apply_local_status_after_watch
        from resources.lib.simkl.ratings import should_ask, stored_status_and_rating

        ask_setting = g.get_bool_setting("simkl.rateWhenFinished")
        status_before = stored_status_and_rating(self.item_information)[0] if ask_setting else None
        apply_local_status_after_watch(self.item_information)
        if ask_setting:  # The dialog itself opens in _end_playback; this can run mid-video.
            self.ask_rating = should_ask(
                self.mediatype, status_before, *stored_status_and_rating(self.item_information)
            )
        try:
            from resources.lib.simkl.watch_toggle import _set_show_watch_edit_cooldown, clear_watch_paint_caches

            clear_watch_paint_caches(self.item_information)
            if self.mediatype == "episode":
                from resources.lib.simkl.ids import show_id_from_info
                from resources.lib.simkl.menu_parent_refresh import schedule_drilldown_parent_refreshes

                show_id = show_id_from_info(self.item_information["info"])
                _set_show_watch_edit_cooldown(show_id)  # Simkl can still answer "unwatched" for a moment
                # Back opens Kodi's stored season menu and show list, without running Prism.
                schedule_drilldown_parent_refreshes(show_id)
        except Exception:
            g.log_stacktrace()

    def _build_simkl_object(self, offset=None):
        if offset:
            self._update_progress(offset)
        return info_to_scrobble_payload(self.item_information["info"], self.watched_percentage)

    # endregion

    def _keep_alive(self):
        for _ in range(480):
            if (
                self._is_file_playing()
                or self._playback_has_stopped()
                or not self._is_playback_owner()
                or g.wait_for_abort(0.25)
            ):
                break

        self.total_time = self.getTotalTime()
        self.min_time_before_scrape = max(self.total_time * 0.2, self.min_time_before_scrape)

        self._log_debug_information()

        generation = self._keep_alive_generation
        while not g.wait_for_abort(0.5) and self._is_file_playing():  # This order is correct! Wait then check.
            if generation != _KEEP_ALIVE_GENERATION:
                return
            self._update_progress()

            if not self.scrobble_started:
                self._simkl_start_watching()

            time_left = int(self.total_time) - int(self.current_time)

            if self.min_time_before_scrape > time_left and not self.pre_scrape_initiated:
                self._handle_pre_scrape()

            if self.watched_percentage >= self.playCountMinimumPercent and self.scrobble_started and not self.scrobbled:
                self._handle_bookmark()
                self._simkl_stop_watching()

            if self.introdb_enabled and self.introdb_chapters and self._skip_sources_done:
                self._check_chapter_segment()

            if self.introdb_enabled and self.introdb_segments:
                self._handle_introdb_segments()

            if self.dialogs_enabled and not self.dialogs_triggered and time_left <= self.playing_next_time:
                self._run_player_dialogs_plugin("time_left")

            if (
                self.mediatype == "episode"
                and self.total_time
                and 0 <= time_left <= self.playing_next_time
                and time.time() - getattr(self, "_release_tracks_at", 0) >= 2
            ):
                self._release_tracks_at = time.time()
                playback_streams.capture_release_tracks(self.item_information)

        if not self.playback_started and not self._is_playback_owner():
            return  # Superseded before our file played: the newer monitor owns session state.
        if not self._playback_has_stopped():  # Kodi does not fire the onPlaybackStopped event if early in playback
            self._end_playback()

    def _playback_has_stopped(self):
        return self.playback_stopped or self.playback_error or self.playback_ended

    def _handle_pre_scrape(self):
        if self.pre_scrape_enabled and not self.pre_scrape_initiated:
            self.smart_module.pre_scrape()
            self.pre_scrape_initiated = True

    def _run_player_dialogs_plugin(self, source: str) -> None:
        if self.dialogs_triggered:
            return
        if not _try_claim_player_dialogs(self.simkl_id):
            return
        self.dialogs_triggered = True
        xbmc.executebuiltin('RunPlugin("plugin://plugin.video.prism/?action=runPlayerDialogs")')

    def _fetch_introdb_segments(self):
        # Clear any stale outro flag from a previous item before (re)loading segments.
        g.HOME_WINDOW.clearProperty("prism.outro.end")

        if not self.introdb_enabled:
            return

        def _runner():
            try:
                from resources.lib.skip.collect import collect_segments

                try:
                    duration = self.getTotalTime()  # real file length; total_time is not set yet here
                except RuntimeError:
                    duration = 0
                self.introdb_segments = collect_segments(self.item_information, duration or self._episode_duration_seconds())
                if self.introdb_segments:
                    self._publish_outro_property()
            except Exception:
                g.log_stacktrace()
            finally:
                # Chapter fallback only starts now, so it never races the database results.
                self._skip_sources_done = True

        thread = threading.Thread(target=_runner)
        thread.daemon = True
        thread.start()

    def _check_chapter_segment(self):
        """Last-resort source: classify the current chapter name; only fills a type no database had."""
        try:
            index = int(xbmc.getInfoLabel("Player.Chapter") or 0)
        except ValueError:
            return
        if index == self._skip_last_chapter:
            return
        self._skip_last_chapter = index
        name = xbmc.getInfoLabel("Player.ChapterName")
        if index < 1 or not name:
            return

        from resources.lib.skip.chapters import classify, segment_from_chapter

        table = xbmc.getInfoLabel("Player.Chapters")
        segment = segment_from_chapter(name, index, table, self._episode_duration_seconds())
        if segment is None:
            reason = "no match" if classify(name) is None else f"unusable chapter table {table!r}"
            g.log(f"Skip chapters: idx={index} name={name!r} -> {reason}", "debug")
            return
        if any(s["type"] == segment["type"] for s in self.introdb_segments):
            return
        end = "end" if segment["end"] is None else f"{segment['end']:.1f}"
        g.log(f"Skip chapters: idx={index} name={name!r} -> {segment['type']} {segment['start']:.1f}-{end}", "debug")
        self.introdb_segments = sorted(self.introdb_segments + [segment], key=lambda s: s["start"] or 0)
        if segment["type"] == "credits" and not g.HOME_WINDOW.getProperty("prism.outro.end"):
            self._publish_outro_property()

    def _episode_duration_seconds(self):
        total = float(self.total_time or 0)
        if total > 0:
            return total
        info = (self.item_information or {}).get("info") or {}
        return float(info.get("duration") or 0)

    def _credits_segment_is_plausible_outro(self, segment):
        """IntroDB can return credits at t=0; only treat credits in the latter half as outro."""
        start = segment.get("start")
        if start is None:
            return False
        total = self._episode_duration_seconds()
        if total <= 0:
            return False
        min_start = max(float(self.ignoreSecondsAtStart), total * 0.5)
        if float(start) < min_start:
            return False
        return True

    def _publish_outro_property(self):
        """Expose the credits/outro end time so the Playing Next dialog can offer a Skip Outro button.

        Stored on the home window because the dialog runs in a separate plugin invocation.
        A value of 0 is a sentinel meaning "credits run to the end of the media".
        """
        if not (g.get_bool_setting("introdb.credits") and self.introdb_credits_playingnext):
            return
        for segment in self.introdb_segments:
            if segment.get("type") != "credits":
                continue
            if not self._credits_segment_is_plausible_outro(segment):
                break
            end = segment.get("end")
            g.HOME_WINDOW.setProperty("prism.outro.end", str(int(end) if end else 0))
            break

    def _has_next_item(self):
        position = g.PLAYLIST.getposition()
        size = g.PLAYLIST.size()
        # Position -1 means this playback is not a playlist item. That is not a next episode.
        return position >= 0 and size > 0 and position < (size - 1)

    def _handle_introdb_segments(self):
        current = self.current_time
        seeked_back = current < self._skip_last_time - 5
        self._skip_last_time = current
        for segment in self.introdb_segments:
            seg_type = segment["type"]
            start = segment.get("start")
            end = segment.get("end")
            if seg_type in self.introdb_fired:
                if not (seeked_back and self._should_rearm(seg_type, start, end, current)):
                    continue
                self.introdb_fired.discard(seg_type)
            if start is None or current < start:
                continue
            self.introdb_fired.add(seg_type)
            # If we are already past the segment (e.g. user seeked), don't act.
            if end is not None and current > end:
                continue
            self._trigger_introdb_segment(seg_type, start, end)
            break

    @staticmethod
    def _should_rearm(seg_type, start, end, current):
        """After a seek back: offer the skip again when rewound before the segment, or into it (button mode).

        Credits stay fired (Next Up is one-shot). With auto-skip, rewinding into a segment means
        "let me watch it", so only a rewind to before its start re-arms.
        """
        if seg_type == "credits" or start is None:
            return False
        if current < start:
            return True
        inside = end is None or current < end
        return inside and not g.get_bool_setting(f"introdb.{seg_type}.autoskip")

    def _trigger_introdb_segment(self, seg_type, start, end):
        if not g.get_bool_setting(f"introdb.{seg_type}"):
            return

        if (
            seg_type == "credits"
            and self.introdb_credits_playingnext
            and self.dialogs_enabled
            and self._has_next_item()
        ):
            plausible = self._credits_segment_is_plausible_outro(
                {"start": start, "end": end, "type": "credits"}
            )
            if plausible and not self.dialogs_triggered:
                self._run_player_dialogs_plugin("credits_outro")
            return

        if g.get_bool_setting(f"introdb.{seg_type}.autoskip"):
            self._introdb_auto_skip(end)
        else:
            end_arg = "" if end is None else end
            xbmc.executebuiltin(
                f'RunPlugin("plugin://plugin.video.prism/?action=showSkipSegment&segment={seg_type}&end={end_arg}")'
            )

    def _introdb_auto_skip(self, end):
        if end is None:
            target = self.total_time - 5 if self.total_time else 0
        else:
            target = end + self.introdb_offset
        if self.total_time and target >= self.total_time:
            target = self.total_time - 5
        if target > 0:
            self.seekTime(target)

    def _try_get_bookmark(self):
        bm = self.bookmark_sync.get_bookmark(self.simkl_id)
        if not bm:
            return
        resume_time = bm.get("resume_time") or bm.get("resumeTime")
        if resume_time is not None:
            self.offset = float(resume_time)

    def _handle_bookmark(self, clear_kodi=True):
        if clear_kodi:
            try:
                g.clear_kodi_bookmarks()
            except Exception:
                g.log_stacktrace()
        if self.current_time == 0 or self.total_time == 0:
            return

        current_secs = int(self.current_time)
        if current_secs >= self._LOCAL_HISTORY_MIN_SECONDS:
            self.bookmark_sync.stamp_local_playback(self.simkl_id, self.mediatype)

        if self.watched_percentage < self.playCountMinimumPercent and self.current_time >= self.ignoreSecondsAtStart:
            info = self.item_information.get("info") or {}
            catalog = info.get("catalog") or ("movie" if self.mediatype == "movie" else "tv")
            self.bookmark_sync.set_bookmark(
                self.simkl_id,
                int(self.current_time),
                self.mediatype,
                self.watched_percentage,
                catalog=catalog,
            )
        else:
            self.bookmark_sync.remove_bookmark(self.simkl_id)

    def _is_file_playing(self):
        if not self.playback_started or self._playback_has_stopped() or self._running_path is None:
            return False

        return self.isPlayingVideo()
        
    def _remove_playback_history(self, item_information):
        self.bookmark_sync.remove_bookmark(item_information["simkl_id"])
        info = item_information["info"]
        media_type = "episode" if info["mediatype"] != "movie" else "movie"
        progress = self._simkl_api.get_playback(media_type) or []
        if isinstance(progress, dict):
            progress = progress.get("movies") or progress.get("episodes") or []
        if not progress:
            return
        target_id = info["simkl_id"]
        for entry in progress:
            if media_type == "movie":
                movie = entry.get("movie") or entry
                simkl_id = (movie.get("ids") or {}).get("simkl")
            else:
                episode = entry.get("episode") or {}
                simkl_id = (episode.get("ids") or {}).get("simkl_id") or (episode.get("ids") or {}).get("simkl")
            playback_id = entry.get("id")
            if simkl_id and int(simkl_id) == int(target_id) and playback_id:
                self._simkl_api.delete_playback(playback_id)

    def final_chapter(self):
        try:
            final_chapter = xbmc.getInfoLabel('Player.Chapters')
            if final_chapter:
                final_chapter = float(final_chapter.split(',')[-1])
                if final_chapter >= 90:
                    return final_chapter
        except Exception:
            pass
        return None


class PlayerDialogs(xbmc.Player):
    """
    Handles dialogs that appear over playing items
    """

    def __init__(self):
        super().__init__()
        self._min_time = g.get_int_setting("playingnext.time")
        self.playing_file = None

    def display_dialog(self):
        """
        Handles the initiating of dialogs and deciding which dialog to display if required
        :return: None
        :rtype: None
        """
        if g.get_bool_runtime_setting("playback.player_dialogs.modal_active"):
            return
        g.set_runtime_setting("playback.player_dialogs.modal_active", True)
        try:
            try:
                self.playing_file = self.getPlayingFile()
            except RuntimeError:
                g.log("Kodi did not return a playing file, killing playback dialogs", "error")
                return
            playlist_size = g.PLAYLIST.size()
            playlist_position = g.PLAYLIST.getposition()
            if playlist_position >= 0 and playlist_size > 0 and playlist_position < (playlist_size - 1):
                if g.get_bool_setting("smartplay.stillwatching") and self._still_watching_calc():
                    target = self._show_still_watching
                elif g.get_bool_setting("smartplay.playingnextdialog"):
                    target = self._show_skip_outro if self._outro_available() else self._show_playing_next
                else:
                    return

                if self.playing_file != self.getPlayingFile():
                    return

                if not self.isPlayingVideo():
                    return

                if not self._is_video_window_open():
                    return

                if target is not self._show_still_watching and self._get_next_item_item_information() is None:
                    g.log(
                        "Playing next / skip outro skipped: next playlist entry is not a Prism getSources URL",
                        "debug",
                    )
                    return

                target()
        finally:
            g.clear_runtime_setting("playback.player_dialogs.modal_active")

    @staticmethod
    def _still_watching_calc():
        calculation = float(g.PLAYLIST.getposition() + 1) / g.get_float_setting("stillwatching.numepisodes")

        return False if calculation == 0 else calculation.is_integer()

    @staticmethod
    def _outro_available():
        return g.HOME_WINDOW.getProperty("prism.outro.end") != ""

    def _show_playing_next(self):
        from resources.lib.gui.windows.playing_next import PlayingNext
        from resources.lib.database.skinManager import SkinManager

        item_information = self._get_next_item_item_information()
        if not item_information:
            return
        window = None
        try:
            window = PlayingNext(
                *SkinManager().confirm_skin_path("playing_next.xml"),
                item_information=item_information,
            )
            window.doModal()
        finally:
            if window is not None:
                del window

    def _show_skip_outro(self):
        from resources.lib.gui.windows.skip_outro import SkipOutro
        from resources.lib.database.skinManager import SkinManager

        item_information = self._get_next_item_item_information()
        if not item_information:
            return
        window = None
        try:
            window = SkipOutro(
                *SkinManager().confirm_skin_path("skip_outro.xml"),
                item_information=item_information,
            )
            window.doModal()
        finally:
            if window is not None:
                del window

    def _show_still_watching(self):
        from resources.lib.gui.windows.still_watching import StillWatching
        from resources.lib.database.skinManager import SkinManager

        item_information = self._get_next_item_item_information()
        if not item_information:
            return
        window = None
        try:
            window = StillWatching(
                *SkinManager().confirm_skin_path("still_watching.xml"),
                item_information=item_information,
            )
            window.doModal()
        finally:
            if window is not None:
                del window

    @staticmethod
    def _get_next_item_item_information():
        current_position = g.PLAYLIST.getposition()
        next_index = current_position + 1
        if next_index >= g.PLAYLIST.size():
            return None
        url = g.PLAYLIST[next_index].getPath()  # pylint: disable=unsubscriptable-object
        if not url or "?" not in url:
            return None
        query = url.split("?", 1)[1]
        params = dict(parse.parse_qsl(parse.unquote(query)))
        action_args = params.get("action_args")
        if not action_args:
            return None
        try:
            return tools.get_item_information(tools.deconstruct_action_args(action_args))
        except Exception:
            g.log_stacktrace()
            return None

    @staticmethod
    def _is_video_window_open():
        return xbmcgui.getCurrentWindowId() == 12005
