"""
Resolver Module for resolving supplied source information into an object that can be played through Player module
"""
import importlib
import sys
from urllib import parse

import requests
import xbmcgui
import xbmcvfs

from resources.lib.common import source_utils
from resources.lib.common.thread_pool import ThreadPool
from resources.lib.debrid.all_debrid import AllDebrid
from resources.lib.debrid.premiumize import Premiumize
from resources.lib.debrid.real_debrid import RealDebrid
from resources.lib.debrid.offcloud import OffCloud
from resources.lib.debrid.torbox import TorBox
from resources.lib.modules.exceptions import FileIdentification
from resources.lib.modules.exceptions import ResolverFailure
from resources.lib.modules.exceptions import UnexpectedResponse
from resources.lib.modules.exceptions import NoFileSelectionAvailable
from resources.lib.modules.exceptions import UserCancelledSelection
from resources.lib.modules.globals import g
from resources.lib.modules.resolver.torrent_resolvers import AllDebridResolver
from resources.lib.modules.resolver.torrent_resolvers import PremiumizeResolver
from resources.lib.modules.resolver.torrent_resolvers import RealDebridResolver
from resources.lib.modules.resolver.torrent_resolvers import OffCloudResolver
from resources.lib.modules.resolver.torrent_resolvers import TorBoxResolver


class Resolver:
    """
    Handles resolving of identified sources to a playable format to supply to Player module
    """

    torrent_resolve_failure_style = None

    def __init__(self):
        self.torrent_resolve_failure_style = g.get_int_setting('general.resolvefailurehandling')
        sys.path.append(g.ADDON_USERDATA_PATH)
        self.return_data = None
        self.resolvers = {
            "all_debrid": AllDebridResolver,
            "premiumize": PremiumizeResolver,
            "real_debrid": RealDebridResolver,
            "torbox": TorBoxResolver,
            "offcloud": OffCloudResolver,
        }

    def resolve_multiple_until_valid_link(self, sources, item_information, pack_select=False, silent=False):
        """
        Resolves all supplied sources until an identified link is found
        :param sources: List of sources to resolve
        :param item_information: Metadata on item intended to be played
        :param pack_select: Set to True to force manual file selection
        :return: streamable URL or dictionary of adaptive source information
        """
        stream_link = None
        release_title = None
        resolved_source = None

        manual_prompt_shown = False
        for source in sources:
            try:
                allow_manual_prompt = not manual_prompt_shown
                stream_link, release_title = self.resolve_single_source(
                    source, item_information, pack_select, silent, allow_manual_prompt=allow_manual_prompt
                )
                if (
                    not stream_link
                    and source.get("type") == "torrent"
                    and self.torrent_resolve_failure_style == 1
                    and not pack_select
                    and not silent
                    and allow_manual_prompt
                ):
                    manual_prompt_shown = True
                if stream_link:
                    resolved_source = source
                    break
            except (UserCancelledSelection, NoFileSelectionAvailable):
                break
            except Exception:
                g.log_stacktrace()
                continue

        return stream_link, release_title, resolved_source

    def resolve_single_source(
        self,
        source,
        item_information,
        pack_select=False,
        silent=False,
        allow_manual_prompt=True,
        quiet_failure=False,
    ):
        """
        Resolves source to a streamable object
        :param source: Item to attempt to resolve
        :param item_information: Metadata on item intended to be played
        :param pack_select: Set to True to force manual file selection
        :return: streamable URL or dictionary of adaptive source information
        """

        stream_link = None

        try:
            if source["type"] == "adaptive":
                stream_link = source
            elif source["type"] == "direct":
                stream_link = source["url"]
                if str(stream_link).startswith("http"):  # local files have a plain path
                    stream_link = self._test_direct_url(source)
            elif source["type"] == "torrent":
                stream_link = self._resolve_debrid_source(
                    self.resolvers[source["debrid_provider"]],
                    source,
                    item_information,
                    pack_select,
                )

                if (
                    not stream_link
                    and self.torrent_resolve_failure_style == 1
                    and not pack_select
                    and not silent
                    and allow_manual_prompt
                    and self._torrent_has_playable_file(source)
                    and xbmcgui.Dialog().yesno(g.ADDON_NAME, g.get_language_string(30490))
                ):
                    stream_link = self._resolve_debrid_source(
                        self.resolvers[source["debrid_provider"]],
                        source,
                        item_information,
                        True,
                    )

            elif source["type"] in ["hoster", "cloud"]:
                stream_link = self._resolve_hoster_or_cloud(source, item_information)

            if stream_link:
                return stream_link, source['release_title']
            if source.get("type") == "torrent" and not self._torrent_has_playable_file(source):
                g.log(
                    f"Skipping source with no playable video: {source.get('release_title')}",
                    "info",
                )
            elif quiet_failure:
                g.log(
                    f"Saved pack could not play a file for this episode: {source.get('release_title')}",
                    "info",
                )
            else:
                # The link and headers can hold a login (Easynews).
                safe = {key: value for key, value in source.items() if key not in ("url", "headers")}
                g.log(f"Failed to resolve source: {safe}", "error")
            return None, None
        except (UserCancelledSelection, NoFileSelectionAvailable):
            raise
        except ResolverFailure as e:
            g.log(f'Failed to resolve source: {e}')
            return None, None

    @staticmethod
    def _torrent_has_playable_file(source) -> bool:
        """True when the resolved file list contains a Kodi video, or the list was never fetched."""
        files = source.get("_prism_cached_files")
        if not isinstance(files, list):
            return True
        return any(
            isinstance(item, dict) and source_utils.is_file_ext_valid(str(item.get("path") or ""))
            for item in files
        )

    @staticmethod
    def _handle_provider_imports_resolving(source):
        provider = source["provider_imports"]
        provider_module = importlib.import_module(f"{provider[0]}.{provider[1]}")
        if hasattr(provider_module, "source"):
            provider_module = provider_module.source()

        source["url"] = provider_module.resolve(source["url"])
        return source

    def _handle_debrid_hoster_resolving(self, source, item_information):
        stream_link = self._resolve_debrid_source(
            self.resolvers[source["debrid_provider"]], source, item_information, False
        )

        if not stream_link:
            return
        try:
            requests.head(stream_link, timeout=3)
            return stream_link
        except requests.exceptions.RequestException as e:
            g.log(e, 'error')
            g.log("Head Request failed link likely dead, skipping", 'error')
            return

    def _resolve_hoster_or_cloud(self, source, item_information):
        stream_link = None

        if not source.get("url", False):
            return

        if source["type"] == "cloud" and source["debrid_provider"] == "premiumize":
            selected_file = Premiumize().item_details(source["url"])
            return (
                selected_file["stream_link"] if g.get_bool_setting("premiumize.transcoded") else selected_file["link"]
            )

        if source["type"] == "cloud" and source["debrid_provider"] == "torbox":
            # TorBox cloud sources have URL format: "torrent_id,file_id" or "usenet_id,file_id"
            try:
                url = source.get("url", "")
                g.log(f"TorBox cloud resolve: url={url}, is_usenet={source.get('is_usenet')}", "debug")
                
                if not url or "," not in url:
                    g.log(f"TorBox cloud: Invalid URL format: {url}", "error")
                    return None
                    
                ids = url.split(",")
                if len(ids) == 2:
                    item_id, file_id = ids
                    if source.get("is_usenet"):
                        result = TorBox().resolve_usenet(url)
                    else:
                        result = TorBox().resolve_torrent_file(item_id, file_id)
                    g.log(f"TorBox cloud resolved: {result[:50] if result else None}...", "debug")
                    return result
            except Exception as e:
                g.log(f"TorBox cloud resolve error: {e}", "error")
                return None

        if source["type"] == "cloud" and source["debrid_provider"] == "offcloud":
            try:
                url = source.get("url", "")
                if not url or "," not in url:
                    g.log(f"Offcloud cloud: Invalid URL format: {url}", "error")
                    return None
                request_id, file_id = url.split(",", 1)
                offcloud = OffCloud()
                for file_item in offcloud.cloud_explore(request_id, detailed=True):
                    normalized = offcloud._normalize_file(file_item, request_id)
                    if str(normalized.get("id")) == str(file_id):
                        return normalized.get("url")
                return offcloud.resolve_torrent_file(request_id, file_id)
            except Exception as e:
                g.log(f"Offcloud cloud resolve error: {e}", "error")
                return None

        if "provider_imports" in source and not (
            source.get("type") == "cloud" and source.get("debrid_provider") in self.resolvers
        ):
            source = self._handle_provider_imports_resolving(source)

        if "debrid_provider" in source:
            stream_link = self._handle_debrid_hoster_resolving(source, item_information)
        elif source["url"].startswith("http"):
            stream_link = self._test_direct_url(source)
        elif xbmcvfs.exists(source["url"]):
            stream_link = source["url"]

        if stream_link is None:
            return
        if stream_link.endswith(".rar"):
            return

        return stream_link

    @staticmethod
    def _end_sends_data(url, headers, size):
        """Kodi reads the end of most files before it starts, and gives up after 20s without data."""
        headers = {**headers, "Range": f"bytes={max(0, size - 65536)}-"}
        try:
            with requests.get(url, headers=headers, stream=True, timeout=5) as response:
                return response.ok and bool(next(response.iter_content(1024), b""))
        except requests.exceptions.RequestException:
            return False

    @staticmethod
    def _link_sends_data(url, headers):
        """
        Open the link like the player will; a slow or busy server gets a second try.
        :return: False for a dead link, "start" when only the start of the file answers, else True
        """
        for _ in range(2):
            try:
                with requests.get(url, headers=headers, stream=True, timeout=15) as response:
                    if response.ok and next(response.iter_content(1024), b""):
                        size = int(response.headers.get("Content-Length") or 0)
                        # Checked with the first request still open, as Kodi does.
                        return True if not size or Resolver._end_sends_data(url, headers, size) else "start"
                    reason = f"HTTP {response.status_code}"
                    if response.status_code < 500 and not response.ok:
                        break
            except requests.exceptions.RequestException as e:
                reason = type(e).__name__
        g.log(f"Link did not start ({reason}), skipping", "warning")
        return False

    @staticmethod
    def _test_direct_url(source):
        try:
            ext = source["url"].split("?")[0]
            ext = ext.split("&")[0]
            ext = ext.split("|")[0]
            ext = ext.rsplit(".")[-1]
            ext = ext.replace("/", "").lower()
            if ext == "rar":
                raise TypeError("Incorrect file format - rar file provided")

            try:
                headers = source["url"].rsplit("|", 1)[1]
            except IndexError:
                headers = ""

            headers = parse.quote_plus(headers).replace("%3D", "=") if " " in headers else headers
            headers = dict(parse.parse_qsl(headers))

            sends_data = Resolver._link_sends_data(source["url"].split("|")[0], headers)
            if not sends_data:
                return

            stream_link = source["url"]
            if sends_data == "start":
                g.log("The end of the file does not answer: playing without skipping and resume", "warning")
                stream_link += ("&" if "|" in stream_link else "|") + "seekable=0"
        except (IndexError, KeyError):
            stream_link = None
        return stream_link

    @staticmethod
    def _resolve_debrid_source(api, source, item_information, pack_select=False):
        stream_link = None
        api = api()

        if source["type"] == "torrent":
            try:
                stream_link = api.resolve_magnet(item_information, source, pack_select)
            except (UserCancelledSelection, NoFileSelectionAvailable):
                raise
            except (UnexpectedResponse, FileIdentification) as e:
                g.log(e, "error")
                return None
            except Exception as e:
                g.log(f"Failing Magnet: {source['magnet']}")
        elif source["type"] in ["hoster", "cloud"]:
            try:
                stream_link = api.resolve_stream_url({"link": source["url"]})
            except (UnexpectedResponse, FileIdentification) as e:
                g.log(e, "error")
                raise ResolverFailure(source) from e

        return stream_link

    @staticmethod
    def get_hoster_list():
        """
        Fetche
        :return:
        """
        thread_pool = ThreadPool()

        hosters = {"premium": {}, "free": []}

        try:
            if g.get_bool_setting("premiumize.enabled") and g.get_bool_setting("premiumize.hosters"):
                thread_pool.put(Premiumize().get_hosters, hosters)

            if g.get_bool_setting("realdebrid.enabled") and g.get_bool_setting("rd.hosters"):
                thread_pool.put(RealDebrid().get_hosters, hosters)

            if g.get_bool_setting("alldebrid.enabled") and g.get_bool_setting("alldebrid.hosters"):
                thread_pool.put(AllDebrid().get_hosters, hosters)

            if g.get_bool_setting("torbox.enabled") and g.get_bool_setting("tb.hosters"):
                thread_pool.put(TorBox().get_hosters, hosters)

            if g.get_bool_setting("offcloud.enabled") and g.get_bool_setting("oc.hosters"):
                thread_pool.put(OffCloud().get_hosters, hosters)
            thread_pool.wait_completion()
        except ValueError:
            g.log_stacktrace()
            xbmcgui.Dialog().notification(g.ADDON_NAME, g.get_language_string(30485))
            return hosters
        return hosters
