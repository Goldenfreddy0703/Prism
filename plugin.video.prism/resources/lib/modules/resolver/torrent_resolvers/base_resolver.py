import abc

import xbmcgui

from resources.lib.common import source_utils
from resources.lib.indexers.apibase import ApiBase
from resources.lib.modules.exceptions import FileIdentification
from resources.lib.modules.exceptions import NoFileSelectionAvailable
from resources.lib.modules.exceptions import UserCancelledSelection
from resources.lib.modules.globals import g


class TorrentResolverBase(ApiBase):
    """
    Base Class to resolve torrent from debrid provider
    Extend appropriate debrid torrent resolver with this class
    """

    def __init__(self):
        super().__init__()
        self.pack_select = False
        self.debrid_module = None
        self._source_normalization = None
        self.media_type = None
        self.item_information = None

    def resolve_magnet(self, item_information, torrent, pack_select=False):
        """
        Resolves torrent information into a playable stream link
        :param item_information: Dictionary of show/movies meta
        :param torrent: torrent information identified
        :param pack_select: allows manual selection of file within torrent
        :return:
        """
        self.item_information = item_information
        self.pack_select = pack_select
        if "tvshowtitle" not in item_information["info"]:
            self.media_type = "movie"
            return self._movie_resolve(item_information, torrent)
        else:
            self.media_type = "episode"
            return self._multi_pack_resolve(item_information, torrent)

    @abc.abstractmethod
    def _fetch_source_files(self, torrent, item_information):
        """
        Fetches files from debrid service
        :param torrent: source dictionary
        :return: list - normalized list of files
        """

    def _normalize_item(self, item):
        return self._normalize_info(self._source_normalization, item) if self._source_normalization else item

    @abc.abstractmethod
    def resolve_stream_url(self, file_info):
        """
        Makes final connection to debrid provider for the streamable link
        :param file_info: dict - normalized information for file
        :return: string - Streamable URL
        """

    @abc.abstractmethod
    def _do_post_processing(self, item_information, torrent, identified_file):
        """
        Perform any required processing after the resolving of the file or if a file could not be identified
        :param item_information: The item information
        :param torrent: The torrent information
        :param identified_file: The file that was identified or None if no file was identified in the torrent
        :return:
        """

    @staticmethod
    def _filter_non_playable_files(folder_details):
        return [i for i in folder_details if source_utils.is_file_ext_valid(i["path"])]

    def _get_folder_details(self, torrent, item_information):
        """Fetch torrent files once; reuse the full list for manual pack selection retries."""
        cached = torrent.get("_prism_cached_files")
        if cached:
            return list(cached)

        folder_details = self._normalize_item(self._fetch_source_files(torrent, item_information))
        if folder_details:
            torrent["_prism_cached_files"] = list(folder_details)
        return folder_details

    def _user_selection(self, folder_details):
        folder_details = self._filter_non_playable_files(folder_details)
        folder_details = sorted(folder_details, key=lambda k: k['path'].split("/")[-1])
        if len(folder_details) == 1:
            return folder_details[0]
        if not folder_details:
            g.notification(g.ADDON_NAME, g.get_language_string(31120), time=4000)
            raise NoFileSelectionAvailable
        selection = xbmcgui.Dialog().select(
            g.get_language_string(30483), [i['path'].split('/')[-1] for i in folder_details]
        )
        if selection < 0:
            raise UserCancelledSelection
        return folder_details[selection]

    def _finalize_resolving(self, item_information, torrent, identified_file, folder_details):
        if identified_file is None:
            self._do_post_processing(item_information, torrent, identified_file)
            return None
        g.log(f"Resolving file: {identified_file.get('path')}", "debug")
        stream_link = self.resolve_stream_url(identified_file)
        self._do_post_processing(item_information, torrent, identified_file)
        if not stream_link:
            if identified_file is not None:
                path = identified_file.get("path") or identified_file.get("release_title") or ""
                g.log(
                    f"Debrid did not return a playable link for selected file: {path}",
                    "error",
                )
                return None
            raise FileIdentification([i["path"] for i in folder_details])
        return stream_link

    def _sort_and_filter_files(self, folder_details, item_information, sort=False):
        filtered_files = self._filter_non_playable_files(
            source_utils.filter_files_for_resolving(folder_details, item_information)
        )

        if sort:
            filtered_files = sorted(filtered_files, key=lambda i: int(i["size"]), reverse=True)
        return filtered_files

    def _multi_pack_resolve(self, item_information, torrent):
        folder_details = self._get_folder_details(torrent, item_information)
        if self.pack_select:
            return self._finalize_resolving(
                item_information,
                torrent,
                self._user_selection(folder_details),
                folder_details,
            )
        folder_details = self._sort_and_filter_files(folder_details, item_information)
        best_match = source_utils.get_best_episode_match_cloud(
            "path", folder_details, item_information
        ) or source_utils.only_file_of_episode_release(folder_details, torrent.get("release_title"), item_information)
        return self._finalize_resolving(item_information, torrent, best_match, folder_details)

    @staticmethod
    def _try_m2ts_resolving(folder_details):
        if any(i['path'].endswith(".m2ts") for i in folder_details):
            return sorted(folder_details, key=lambda s: s['size'], reverse=True)[0]

    def _movie_resolve(self, item_information, torrent):
        simple_info = {
            "year": item_information.get("info", {}).get("year"),
            "title": item_information.get("info").get("title"),
        }

        if self.pack_select:
            folder_details = self._get_folder_details(torrent, item_information)
            return self._finalize_resolving(
                item_information,
                torrent,
                self._user_selection(folder_details),
                folder_details,
            )

        folder_details = self._sort_and_filter_files(
            self._get_folder_details(torrent, item_information), item_information, True
        )

        if m2ts_check := self._try_m2ts_resolving(folder_details):
            return self._finalize_resolving(item_information, torrent, folder_details[0], [m2ts_check])

        part = item_information.get("info", {}).get("anime_part")
        if len(folder_details) == 1:
            from resources.lib.anime.film_parts import is_wrong_single_file

            if is_wrong_single_file(folder_details[0]["path"].split("/")[-1], part) and is_wrong_single_file(
                torrent.get("release_title"), part
            ):
                raise FileIdentification([folder_details[0]["path"]])
            return self._finalize_resolving(item_information, torrent, folder_details[0], folder_details)

        if part:  # one film of a multi-film entry inside a trilogy pack
            from resources.lib.anime.film_parts import part_files

            matches = part_files([i["path"] for i in folder_details], part, item_information["info"].get("scrape_title"))
            if matches:
                return self._finalize_resolving(item_information, torrent, folder_details[matches[0]], folder_details)

        folder_details = source_utils.filter_files_for_resolving(folder_details, item_information)
        if part and len(folder_details) > 1:
            # Every part shares the entry's title, so a title match below could play another part.
            return self._finalize_resolving(item_information, torrent, self._user_selection(folder_details), folder_details)
        filter_list = [
            i
            for i in folder_details
            if source_utils.filter_movie_title(
                None,
                i["path"].split("/")[-1],
                item_information["info"]["originaltitle"],
                simple_info,
            )
        ]
        if filter_list:
            # Files are sorted largest first: with several title matches the feature beats extras.
            return self._finalize_resolving(item_information, torrent, filter_list[0], folder_details)

        if not folder_details:
            raise FileIdentification([])
        if len(folder_details) == 1:
            return self._finalize_resolving(item_information, torrent, folder_details[0], folder_details)
        from resources.lib.anime.film_parts import best_title_file, release_titles

        best = best_title_file(
            [i["path"].split("/")[-1] for i in folder_details], release_titles(item_information.get("info"))
        )
        if best is not None:  # franchise collections: "(S.A.C) - Solid State Society" for "Stand Alone Complex - Solid State Society"
            return self._finalize_resolving(item_information, torrent, folder_details[best], folder_details)
        # File names don't carry the title (romaji vs English, numbered files): let the user pick.
        return self._finalize_resolving(item_information, torrent, self._user_selection(folder_details), folder_details)
