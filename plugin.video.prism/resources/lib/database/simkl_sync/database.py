from __future__ import annotations

import collections
import datetime
import json
import time
from functools import cached_property
from urllib import parse

import xbmcgui

from resources.lib.common import tools
from resources.lib.common.thread_pool import ThreadPool
from resources.lib.database import Database
from resources.lib.modules.exceptions import UnsupportedProviderType
from resources.lib.modules.globals import g
from resources.lib.discover.normalize import _int_or_none
from resources.lib.modules.metadataHandler import MetadataHandler
from resources.lib.modules.sync_lock import SyncLock

schema = {
    "shows_meta": {
        "columns": collections.OrderedDict(
            [
                ("id", ["INTEGER", "NOT NULL"]),
                ("type", ["TEXT", "NOT NULL"]),
                ("meta_hash", ["TEXT", "NOT NULL"]),
                ("value", ["PICKLE", "NOT NULL"]),
            ]
        ),
        "table_constraints": ["UNIQUE(id, type)"],
        "default_seed": [],
    },
    "seasons_meta": {
        "columns": collections.OrderedDict(
            [
                ("id", ["INTEGER", "NOT NULL"]),
                ("type", ["TEXT", "NOT NULL"]),
                ("meta_hash", ["TEXT", "NOT NULL"]),
                ("value", ["PICKLE", "NOT NULL"]),
            ]
        ),
        "table_constraints": ["UNIQUE(id, type)"],
        "default_seed": [],
    },
    "episodes_meta": {
        "columns": collections.OrderedDict(
            [
                ("id", ["INTEGER", "NOT NULL"]),
                ("type", ["TEXT", "NOT NULL"]),
                ("meta_hash", ["TEXT", "NOT NULL"]),
                ("value", ["PICKLE", "NOT NULL"]),
            ]
        ),
        "table_constraints": ["UNIQUE(id, type)"],
        "default_seed": [],
    },
    "movies_meta": {
        "columns": collections.OrderedDict(
            [
                ("id", ["INTEGER", "NOT NULL"]),
                ("type", ["TEXT", "NOT NULL"]),
                ("meta_hash", ["TEXT", "NOT NULL"]),
                ("value", ["PICKLE", "NOT NULL"]),
            ]
        ),
        "table_constraints": ["UNIQUE(id, type)"],
        "default_seed": [],
    },
    "shows": {
        "columns": collections.OrderedDict(
            [
                ("simkl_id", ["INTEGER", "PRIMARY KEY", "NOT NULL"]),
                ("tvdb_id", ["INTEGER", "NULL"]),
                ("tmdb_id", ["INTEGER", "NULL"]),
                ("imdb_id", ["INTEGER", "NULL"]),
                ("info", ["PICKLE", "NULL"]),
                ("cast", ["PICKLE", "NULL"]),
                ("art", ["PICKLE", "NULL"]),
                ("meta_hash", ["TEXT", "NULL"]),
                ("season_count", ["INTEGER", "NULL", "DEFAULT 0"]),
                ("episode_count", ["INTEGER", "NULL", "DEFAULT 0"]),
                ("unwatched_episodes", ["INTEGER", "NULL", "DEFAULT 0"]),
                ("watched_episodes", ["INTEGER", "NULL", "DEFAULT 0"]),
                ("last_updated", ["TEXT", "NOT NULL", "DEFAULT '1970-01-01T00:00:00'"]),
                ("args", ["TEXT", "NOT NULL"]),
                ("air_date", ["TEXT"]),
                ("is_airing", ["BOOLEAN"]),
                ("last_watched_at", ["TEXT"]),
                ("user_rating", ["INTEGER", "NULL"]),
                ("needs_update", ["BOOLEAN", "NOT NULL", "DEFAULT 1"]),
                ("needs_milling", ["BOOLEAN", "NOT NULL", "DEFAULT 1"]),
                ("simkl_status", ["TEXT", "NULL"]),
                ("catalog", ["TEXT", "NOT NULL", "DEFAULT 'tv'"]),
            ]
        ),
        "table_constraints": [],
        "indices": [
            ("idx_shows_simkl_status", ["simkl_status"]),
            ("idx_shows_catalog", ["catalog"]),
        ],
        "default_seed": [],
    },
    "seasons": {
        "columns": collections.OrderedDict(
            [
                ("simkl_show_id", ["INTEGER", "NOT NULL"]),
                ("tvdb_id", ["INTEGER", "NULL"]),
                ("tmdb_id", ["INTEGER", "NULL"]),
                ("season", ["INTEGER", "NOT NULL"]),
                ("info", ["PICKLE", "NULL"]),
                ("cast", ["PICKLE", "NULL"]),
                ("art", ["PICKLE", "NULL"]),
                ("meta_hash", ["TEXT", "NULL"]),
                ("episode_count", ["INTEGER", "NULL", "DEFAULT 0"]),
                ("unwatched_episodes", ["INTEGER", "NULL", "DEFAULT 0"]),
                ("watched_episodes", ["INTEGER", "NULL", "DEFAULT 0"]),
                ("last_updated", ["TEXT", "NOT NULL", "DEFAULT '1970-01-01T00:00:00'"]),
                ("args", ["TEXT", "NOT NULL"]),
                ("air_date", ["TEXT"]),
                ("is_airing", ["BOOLEAN"]),
                ("last_watched_at", ["TEXT"]),
                ("user_rating", ["INTEGER", "NULL"]),
                ("needs_update", ["BOOLEAN", "NOT NULL", "DEFAULT 1"]),
                ("catalog", ["TEXT", "NOT NULL", "DEFAULT 'tv'"]),
            ]
        ),
        "table_constraints": [
            "PRIMARY KEY(simkl_show_id, season)",
            "FOREIGN KEY(simkl_show_id) REFERENCES shows(simkl_id) ON UPDATE CASCADE ON DELETE CASCADE",
        ],
        "indices": [
            ("idx_seasons_catalog", ["catalog"]),
        ],
        "default_seed": [],
    },
    "episodes": {
        "columns": collections.OrderedDict(
            [
                ("simkl_id", ["INTEGER", "NOT NULL"]),
                ("simkl_show_id", ["INTEGER", "NOT NULL"]),
                ("season", ["INTEGER", "NOT NULL"]),
                ("tvdb_id", ["INTEGER", "NULL"]),
                ("tmdb_id", ["INTEGER", "NULL"]),
                ("imdb_id", ["INTEGER", "NULL"]),
                ("info", ["PICKLE", "NULL"]),
                ("cast", ["PICKLE", "NULL"]),
                ("art", ["PICKLE", "NULL"]),
                ("meta_hash", ["TEXT", "NULL"]),
                ("last_updated", ["TEXT", "NOT NULL", "DEFAULT '1970-01-01T00:00:00'"]),
                ("watched", ["INTEGER", "NOT NULL", "DEFAULT 0"]),
                ("number", ["INTEGER", "NOT NULL"]),
                ("args", ["TEXT", "NOT NULL"]),
                ("air_date", ["TEXT"]),
                ("last_watched_at", ["TEXT"]),
                ("local_playback_at", ["TEXT"]),
                ("user_rating", ["INTEGER", "NULL"]),
                ("needs_update", ["BOOLEAN", "NOT NULL", "DEFAULT 1"]),
                ("catalog", ["TEXT", "NOT NULL", "DEFAULT 'tv'"]),
            ]
        ),
        "table_constraints": [
            "PRIMARY KEY(simkl_show_id, season, number)",
            "UNIQUE(simkl_id)",
            "FOREIGN KEY(simkl_show_id, season) REFERENCES seasons(simkl_show_id, season) ON UPDATE CASCADE ON DELETE CASCADE",
            "FOREIGN KEY(simkl_show_id) REFERENCES shows(simkl_id) ON UPDATE CASCADE ON DELETE CASCADE",
        ],
        "indices": [
            ("idx_episodes_showid", ["simkl_show_id"]),
            ("idx_episodes_showid_season", ["simkl_show_id", "season"]),
            ("idx_episodes_showid_season_number_lastwatched", ["simkl_show_id", "season", "number", "last_watched_at"]),
            ("idx_episodes_season_number", ["season", "number"]),
            ("idx_episodes_catalog", ["catalog"]),
        ],
        "default_seed": [],
    },
    "movies": {
        "columns": collections.OrderedDict(
            [
                ("simkl_id", ["INTEGER", "PRIMARY KEY", "NOT NULL"]),
                ("tmdb_id", ["INTEGER", "NULL"]),
                ("tvdb_id", ["INTEGER", "NULL"]),
                ("imdb_id", ["INTEGER", "NULL"]),
                ("info", ["PICKLE", "NULL"]),
                ("cast", ["PICKLE", "NULL"]),
                ("art", ["PICKLE", "NULL"]),
                ("meta_hash", ["TEXT", "NULL"]),
                ("last_updated", ["TEXT", "NOT NULL", "DEFAULT '1970-01-01T00:00:00'"]),
                ("watched", ["INTEGER", "NOT NULL", "DEFAULT 0"]),
                ("args", ["TEXT", "NOT NULL"]),
                ("air_date", ["TEXT"]),
                ("last_watched_at", ["TEXT"]),
                ("local_playback_at", ["TEXT"]),
                ("user_rating", ["INTEGER", "NULL"]),
                ("needs_update", ["BOOLEAN", "NOT NULL", "DEFAULT 1"]),
                ("simkl_status", ["TEXT", "NULL"]),
                ("history_cleared", ["INTEGER", "NOT NULL", "DEFAULT 0"]),
            ]
        ),
        "table_constraints": [],
        "indices": [
            ("idx_movies_watched_lastwatched", ["watched", "last_watched_at"]),
            ("idx_movies_simkl_status", ["simkl_status"]),
        ],
        "default_seed": [],
    },
    "hidden": {
        "columns": collections.OrderedDict(
            [
                ("simkl_id", ["INTEGER", "NOT NULL"]),
                ("mediatype", ["TEXT", "NOT NULL"]),
                ("section", ["TEXT", "NOT NULL"]),
            ]
        ),
        "table_constraints": ["PRIMARY KEY(simkl_id, simkl_id, mediatype, section)"],
        "indices": [("idx_hidden_section_mediatype", ["section", "mediatype"])],
        "default_seed": [],
    },
    "activities": {
        "columns": collections.OrderedDict(
            [
                ("sync_id", ["INTEGER", "PRIMARY KEY"]),
                (
                    "all_activities",
                    ["TEXT", "NOT NULL", "DEFAULT '1970-01-01T00:00:00'"],
                ),
                (
                    "movies_bookmarked",
                    ["TEXT", "NOT NULL", "DEFAULT '1970-01-01T00:00:00'"],
                ),
                (
                    "episodes_bookmarked",
                    ["TEXT", "NOT NULL", "DEFAULT '1970-01-01T00:00:00'"],
                ),
                ("simkl_username", ["TEXT", "NULL"]),
                ("last_activities_call", ["INTEGER", "NOT NULL", "DEFAULT 1"]),
                ("last_changes_poll", ["INTEGER", "NOT NULL", "DEFAULT 0"]),
            ]
        ),
        "table_constraints": ["UNIQUE(sync_id)"],
        "default_seed": [],
    },
    "bookmarks": {
        "columns": collections.OrderedDict(
            [
                ("simkl_id", ["INTEGER", "PRIMARY KEY", "NOT NULL"]),
                ("resume_time", ["TEXT", "NOT NULL"]),
                ("percent_played", ["TEXT", "NOT NULL"]),
                ("type", ["TEXT", "NOT NULL"]),
                ("paused_at", ["TEXT", "NOT NULL"]),
                ("catalog", ["TEXT"]),
            ]
        ),
        "table_constraints": [],
        "indices": [("idx_bookmarks_paused", ["paused_at"])],
        "default_seed": [],
    },
}


class SimklSyncDatabase(Database):
    def __init__(
        self,
        db_path=None,
    ):
        super().__init__(db_path or g.SIMKL_SYNC_DB_PATH, schema)

        self._ensure_auxiliary_tables()
        self.activities = {}
        self.item_list = []
        self.base_date = "1970-01-01T00:00:00"
        self.task_queue = ThreadPool()
        self.mill_task_queue = ThreadPool()
        self.refresh_activities()
        if not g.get_bool_runtime_setting("simkl_sync.migrations.done"):
            self._migrate_library_status_columns()
            self._migrate_movies_tvdb_id_column()
            self._migrate_library_cache_tables()
            self._migrate_bookmarks_catalog_column()
            self._migrate_bookmarks_simkl_id_index()
            self._migrate_last_changes_poll_column()
            g.set_runtime_setting("simkl_sync.migrations.done", True)

        self._migrate_movie_history_cleared_column()
        self._migrate_movie_watch_state_repair()
        self._migrate_local_playback_at_columns()

        # Heavy migrations touch display_meta + bulk SQL — run from service only.
        if int(getattr(g, "PLUGIN_HANDLE", 0) or 0) <= 0:
            self._migrate_provider_cast_art_only_policy()
            self._migrate_episode_watch_state_repair()
            self._migrate_anime_title_slots_v3()
            self._migrate_anime_film_totals()
            self._migrate_fanart_season_art()
        self._migrate_activities_slim_schema()
        self._migrate_season_composite_identity()

        if self.activities is None:
            self.clear_all_meta(False)
            self.set_base_activities()

        self.notification_prefix = f"{g.ADDON_NAME}: Simkl"
        self.hide_unaired = g.get_bool_setting("general.hideUnAired")
        self.hide_specials = g.get_bool_setting("general.hideSpecials")
        self.hide_watched = g.get_bool_setting("general.hideWatched")
        self.page_limit = g.get_int_setting("item.limit")
        self._pending_list_enrichment = None
        self.keep_local_bookmarks = False  # set for the sync that follows a local_history upload

    def _only_copy(self) -> bool:
        return not g.get_setting("simkl.auth")  # signed out: no Simkl sync can bring the library back

    def rebuild_database(self):
        from resources.lib.database.session import set_simkl_database_rebuilding

        set_simkl_database_rebuilding(True)
        try:
            super().rebuild_database()
        finally:
            set_simkl_database_rebuilding(False)

    def _ensure_auxiliary_tables(self) -> None:
        """Tables created outside the declarative schema (discover catalog, library cache)."""
        from resources.lib.discover.catalog_store import ensure_catalog_tables
        from resources.lib.simkl.library_cache import ensure_library_cache_tables
        from resources.lib.simkl.local_history import ensure_table

        ensure_table(self)
        ensure_catalog_tables(self)
        ensure_library_cache_tables(self)

    def consume_list_enrichment_batches(self) -> list[tuple[list[dict], str]]:
        """Return and clear all refs batches queued during the last paint-first list load."""
        pending = self._pending_list_enrichment
        self._pending_list_enrichment = None
        if not pending:
            return []
        if isinstance(pending, list):
            batches: list[tuple[list[dict], str]] = []
            for batch in pending:
                refs = batch.get("refs") or []
                media_type = batch.get("media_type")
                if refs and media_type:
                    batches.append((refs, media_type))
            return batches
        refs = pending.get("refs") or []
        media_type = pending.get("media_type")
        if refs and media_type:
            return [(refs, media_type)]
        return []

    def set_list_enrichment_refs(self, refs: list[dict], media_type: str) -> None:
        if not refs:
            self._pending_list_enrichment = None
            return
        batch = {"refs": refs, "media_type": media_type}
        pending = self._pending_list_enrichment
        if pending is None:
            self._pending_list_enrichment = [batch]
        elif isinstance(pending, list):
            pending.append(batch)
        else:
            self._pending_list_enrichment = [pending, batch]

    @staticmethod
    def _prepare_sync_update_row(row: dict, *, entity: str) -> dict:
        """Attach denormalized entity fields for MetadataHandler.update / noop checks."""
        row["_entity"] = entity
        info = row.get("info") if isinstance(row.get("info"), dict) else {}
        art = row.get("art") if isinstance(row.get("art"), dict) else {}
        cast = row.get("cast")
        row["info"] = info
        info.setdefault("mediatype", "movie" if entity == "movie" else "tvshow")
        if row.get("simkl_id") is not None and not info.get("simkl_id"):
            info["simkl_id"] = row.get("simkl_id")
        if row.get("catalog") in ("movie", "tv", "anime") and not info.get("catalog"):
            info["catalog"] = row["catalog"]
        if art:
            row["art"] = art
        if isinstance(cast, list):
            row["cast"] = cast
        from resources.lib.meta.provider_settings import external_ids_from_row

        for key, value in external_ids_from_row(row).items():
            if value and not row.get(key):
                row[key] = value
        if not row.get("simkl_object"):
            row["simkl_object"] = {
                "info": dict(info),
                "art": dict(art),
                "cast": cast if isinstance(cast, list) else [],
            }
        return row

    def _prefetch_page_casts(self, rows: list, entity: str) -> None:
        """Simkl detail wave first (thin rows learn their imdb/mal ids), then one AniList + one IMDb batch."""
        from resources.lib.simkl.detail_gates import simkl_detail_needed

        thin = []
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            # Decide noop before the wave mutates the row, so fetched detail still gets persisted.
            row["_sync_noop"] = self.metadataHandler._sync_update_noop(row, entity)
            if not row["_sync_noop"] and simkl_detail_needed(row):
                thin.append(row)
        if len(thin) > 1:
            for row in thin:
                self.task_queue.put(self.metadataHandler._ensure_sync_simkl_bundle, row, entity)
            self.task_queue.wait_completion()
        # anime: AniList first; the IMDb batch then skips rows that already have a cast
        self._prefetch_anilist_cast(rows)
        self._prefetch_imdb_cast(rows)

    def _row_sync_noop(self, row: dict, entity: str) -> bool:
        noop = row.pop("_sync_noop", None)
        if noop is None:
            noop = self.metadataHandler._sync_update_noop(row, entity)
        return noop

    def _prefetch_imdb_cast(self, rows: list) -> None:
        """One IMDb cast request for the page. Workers must not call GraphQL per title."""
        from resources.lib.indexers.imdb import thread_imdb_api
        from resources.lib.meta.provider_settings import external_ids_from_row, provider_enabled
        from resources.lib.simkl.field_map import _normalize_imdb_id

        if not rows:
            return
        if not provider_enabled("imdb"):
            for row in rows:
                if isinstance(row, dict):
                    row["_imdb_cast_batched"] = True
            return
        id_to_rows: dict[str, list[dict]] = {}
        for row in rows:
            if not isinstance(row, dict):
                continue
            cast = row.get("cast")
            if isinstance(cast, list) and cast:
                row["_imdb_cast_batched"] = True
                continue
            imdb_obj = row.get("imdb_object")
            if isinstance(imdb_obj, dict) and imdb_obj.get("cast"):
                row["_imdb_cast_batched"] = True
                continue
            imdb_id = _normalize_imdb_id(external_ids_from_row(row).get("imdb_id") or row.get("imdb_id"))
            if not imdb_id:
                continue
            row["_imdb_cast_batched"] = True
            id_to_rows.setdefault(imdb_id, []).append(row)
        if not id_to_rows:
            return
        cast_map = thread_imdb_api().get_cast_batch(list(id_to_rows)) or {}
        for imdb_id, group in id_to_rows.items():
            cast = cast_map.get(imdb_id) or []
            for row in group:
                row["imdb_object"] = {"cast": cast}
                if cast:
                    self.metadataHandler._merge_imdb_cast(row, cast)

    def _prefetch_anilist_cast(self, rows: list) -> None:
        """One AniList cast request for the page. Workers must not call GraphQL per title."""
        from resources.lib.indexers.anilist import get_cast_batch_for_pending
        from resources.lib.meta.artwork import PROFILE_ANIME_MOVIE, PROFILE_ANIME_SERIES, artwork_profile_for_row
        from resources.lib.meta.provider_settings import external_ids_from_row, provider_enabled

        if not rows:
            return
        if not provider_enabled("anilist"):
            for row in rows:
                if isinstance(row, dict):
                    row["_anilist_cast_batched"] = True
            return
        queue: list[tuple] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            info = row.get("info") if isinstance(row.get("info"), dict) else {}
            profile = artwork_profile_for_row(row, info.get("mediatype") or "tvshow")
            if profile not in (PROFILE_ANIME_SERIES, PROFILE_ANIME_MOVIE) and info.get("catalog") != "anime":
                continue
            cast = row.get("cast")
            if isinstance(cast, list) and cast:
                row["_anilist_cast_batched"] = True
                continue
            anilist_obj = row.get("anilist_object")
            if isinstance(anilist_obj, dict) and anilist_obj.get("cast"):
                row["_anilist_cast_batched"] = True
                continue
            ids = external_ids_from_row(row)
            mal_id = self.metadataHandler._coerce_int_id(ids.get("mal_id"))
            anilist_id = self.metadataHandler._coerce_int_id(ids.get("anilist_id"))
            simkl_id = self.metadataHandler._coerce_int_id(row.get("simkl_id") or info.get("simkl_id"))
            if simkl_id is None or (mal_id is None and anilist_id is None):
                continue
            row["_anilist_cast_batched"] = True
            queue.append((simkl_id, row, mal_id, anilist_id))
        if not queue:
            return
        resolved = get_cast_batch_for_pending(queue) or {}
        for simkl_id, row, _mal_id, _anilist_id in queue:
            payload = resolved.get(int(simkl_id))
            if not isinstance(payload, dict):
                payload = {"cast": []}
            payload.setdefault("cast", [])
            row["anilist_object"] = payload
            self.metadataHandler._merge_anilist_cast(row, payload)

    @cached_property
    def metadataHandler(self):
        from resources.lib.modules.metadataHandler import MetadataHandler

        return MetadataHandler()

    def fetch_paint_overlay_fields(
        self,
        media_type: str,
        simkl_ids: list[int],
        *,
        catalog: str | None = None,
    ) -> dict[int, dict]:
        """Lightweight sync fields for paint-cache rows (no info/art pickles)."""
        if not simkl_ids:
            return {}
        from resources.lib.database.simkl_sync.serial_access import paint_cache_type_for_media_type, sync_show_table_for_catalog

        ids_sql = ",".join(str(int(simkl_id)) for simkl_id in simkl_ids)
        paint_key = paint_cache_type_for_media_type(media_type, catalog)
        if paint_key == "movie":
            query = f"""
                SELECT m.simkl_id, m.args, m.watched AS play_count, m.user_rating,
                       m.simkl_status, m.history_cleared,
                       m.tmdb_id, m.tvdb_id, m.imdb_id, m.air_date, m.[cast],
                       b.resume_time, b.percent_played
                FROM movies AS m
                LEFT JOIN bookmarks AS b ON b.simkl_id = m.simkl_id
                WHERE m.simkl_id IN ({ids_sql})
            """
        else:
            show_table = sync_show_table_for_catalog("anime" if paint_key == "anime" else "tv")
            query = f"""
                SELECT s.simkl_id, s.args, s.watched_episodes, s.unwatched_episodes,
                       s.episode_count, s.season_count, s.user_rating,
                       s.tmdb_id, s.tvdb_id, s.imdb_id, s.air_date, s.is_airing, s.[cast],
                       b.resume_time, b.percent_played
                FROM {show_table} AS s
                LEFT JOIN bookmarks AS b ON b.simkl_id = s.simkl_id
                WHERE s.simkl_id IN ({ids_sql})
            """
        rows = self.fetchall(query) or []
        overlays: dict[int, dict] = {}
        for row in rows:
            if not isinstance(row, dict) or row.get("simkl_id") is None:
                continue
            entry = dict(row)
            if paint_key == "movie":
                if int(entry.get("history_cleared") or 0) > 0:
                    entry["watch_history_cleared"] = True
                status = entry.get("simkl_status")
                if status:
                    entry["simkl_status"] = status
            overlays[int(row["simkl_id"])] = entry
        return overlays

    def fetch_paint_rows_batch(
        self,
        media_type: str,
        simkl_ids: list[int],
        *,
        catalog: str | None = None,
    ) -> dict[int, dict]:
        """Load denormalized info/art/cast rows for list paint (Seren-style)."""
        if not simkl_ids:
            return {}
        from resources.lib.database.simkl_sync.serial_access import paint_cache_type_for_media_type, sync_show_table_for_catalog

        ids_sql = ",".join(str(int(simkl_id)) for simkl_id in simkl_ids)
        paint_key = paint_cache_type_for_media_type(media_type, catalog)
        if paint_key == "movie":
            query = f"""
                SELECT simkl_id, info, art, [cast], tmdb_id, tvdb_id, imdb_id, air_date
                FROM movies
                WHERE simkl_id IN ({ids_sql})
            """
        else:
            show_table = sync_show_table_for_catalog("anime" if paint_key == "anime" else "tv")
            query = f"""
                SELECT simkl_id, info, art, [cast], tmdb_id, tvdb_id, imdb_id, air_date, is_airing
                FROM {show_table}
                WHERE simkl_id IN ({ids_sql})
            """
        rows = self.fetchall(query) or []
        return {
            int(row["simkl_id"]): dict(row)
            for row in rows
            if isinstance(row, dict) and row.get("simkl_id") is not None
        }

    def merge_stored_info(self, table: str, pairs: list[tuple[int, dict | None]]) -> list[dict | None]:
        """The one merge-on-write rule for movies/shows info: new keys win, stored keys survive.

        Paint/list copies are slimmer than the stored row (title_en, detail flags, relations...);
        replacing info wholesale dropped those keys and forced Simkl refetches.
        """
        from resources.lib.database.simkl_sync.serial_access import decode_info_blob

        ids = sorted({int(sid) for sid, info in pairs if info})
        stored: dict[int, dict] = {}
        if ids:
            ids_sql = ",".join(str(sid) for sid in ids)
            for r in self.fetchall(f"SELECT simkl_id, info FROM {table} WHERE simkl_id IN ({ids_sql})") or []:
                if isinstance(r, dict):
                    stored[int(r["simkl_id"])] = decode_info_blob(r.get("info"))
        return [{**stored[int(sid)], **info} if info and stored.get(int(sid)) else info for sid, info in pairs]

    def patch_stored_info(
        self,
        table: str,
        simkl_id: int,
        updates: dict | None = None,
        *,
        drop: tuple = (),
        columns: dict | None = None,
        create: bool = True,
        catalog: str | None = None,
        select: str = "",
    ) -> dict | None:
        """Read-modify-write a few keys on one stored info blob (plus plain ``columns``).

        ``create=False`` leaves a row with no info blob untouched. Returns the row as it was before
        the patch (``select`` adds columns to it), or None when the row is missing.
        """
        from resources.lib.database.simkl_sync.serial_access import decode_info_blob

        where = "simkl_id=?" + (" AND catalog=?" if catalog else "")
        params = (int(simkl_id),) + ((catalog,) if catalog else ())
        extra = f", {select}" if select else ""
        row = self.fetchone(f"SELECT simkl_id, info{extra} FROM {table} WHERE {where}", params)
        if not row:
            return None
        raw = row.get("info")
        if not create and not raw:
            return row
        info = dict(decode_info_blob(raw))
        for key, value in (updates or {}).items():
            info[key] = value
        for key in drop:
            info.pop(key, None)
        sets = dict(columns or {})
        sets["info"] = info
        assignments = ", ".join(f"{name}=?" for name in sets)
        self.execute_sql(f"UPDATE {table} SET {assignments} WHERE {where}", tuple(sets.values()) + params)
        return row

    def upsert_paint_rows_batch(self, media_type: str, rows: list[dict]) -> int:
        """Persist paint-complete info/art/cast into movies/shows without full metadata update."""
        if not rows:
            return 0
        from resources.lib.meta.storage import slim_art_dict, slim_info_dict
        from resources.lib.database.sync_meta_cache import SyncMetaCache
        from resources.lib.simkl.ids import serialize_action_args

        from resources.lib.database.simkl_sync.serial_access import paint_cache_type_for_media_type, sync_show_table_for_catalog

        paint_key = paint_cache_type_for_media_type(media_type)
        table = "movies" if paint_key == "movie" else sync_show_table_for_catalog("anime" if paint_key == "anime" else "tv")
        cache_media = paint_key
        payload_rows: list[tuple] = []
        cache_rows: list[dict] = []
        for row in rows:
            if not isinstance(row, dict) or row.get("simkl_id") is None:
                continue
            info = row.get("info") if isinstance(row.get("info"), dict) else {}
            art = row.get("art") if isinstance(row.get("art"), dict) else {}
            cast = row.get("cast") if isinstance(row.get("cast"), list) else None
            if not info and not art and not cast:
                continue
            slim_info = slim_info_dict(info) or None
            slim_art = slim_art_dict(art, cache_media) or None
            simkl_id = int(row["simkl_id"])
            args_value = row.get("args")
            if not args_value:
                args_value = serialize_action_args(
                    {
                        "simkl_id": simkl_id,
                        "catalog": row.get("catalog") or info.get("catalog"),
                        "info": slim_info or info,
                        "simkl_object": {"info": slim_info or info, "art": slim_art or art},
                    }
                )
            payload_rows.append(
                (
                    simkl_id,
                    slim_info,
                    slim_art,
                    cast,
                    row.get("tmdb_id") or info.get("tmdb_id"),
                    row.get("tvdb_id") or info.get("tvdb_id"),
                    row.get("imdb_id") or info.get("imdb_id"),
                    args_value,
                )
            )
            cache_rows.append(
                {
                    "simkl_id": simkl_id,
                    "info": slim_info or info,
                    "art": slim_art or art,
                    "cast": cast or [],
                    "tmdb_id": row.get("tmdb_id") or info.get("tmdb_id"),
                    "tvdb_id": row.get("tvdb_id") or info.get("tvdb_id"),
                    "imdb_id": row.get("imdb_id") or info.get("imdb_id"),
                    "air_date": row.get("air_date") or info.get("premiered") or info.get("released"),
                }
            )
        if not payload_rows:
            return 0
        merged_info = self.merge_stored_info(table, [(row[0], row[1]) for row in payload_rows])
        payload_rows = [(row[0], info) + row[2:] for row, info in zip(payload_rows, merged_info)]
        if table == "movies":
            query = """
                INSERT INTO movies(simkl_id, info, art, cast, tmdb_id, tvdb_id, imdb_id, args, watched, needs_update)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 1)
                ON CONFLICT(simkl_id) DO UPDATE SET
                    info = coalesce(excluded.info, movies.info),
                    art = coalesce(excluded.art, movies.art),
                    cast = coalesce(excluded.cast, movies.cast),
                    tmdb_id = coalesce(excluded.tmdb_id, movies.tmdb_id),
                    tvdb_id = coalesce(excluded.tvdb_id, movies.tvdb_id),
                    imdb_id = coalesce(excluded.imdb_id, movies.imdb_id),
                    args = coalesce(excluded.args, movies.args)
            """
        else:
            query = """
                INSERT INTO shows(simkl_id, info, art, cast, tmdb_id, tvdb_id, imdb_id, args, needs_update, needs_milling)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 1)
                ON CONFLICT(simkl_id) DO UPDATE SET
                    info = coalesce(excluded.info, shows.info),
                    art = coalesce(excluded.art, shows.art),
                    cast = coalesce(excluded.cast, shows.cast),
                    tmdb_id = coalesce(excluded.tmdb_id, shows.tmdb_id),
                    tvdb_id = coalesce(excluded.tvdb_id, shows.tvdb_id),
                    imdb_id = coalesce(excluded.imdb_id, shows.imdb_id),
                    args = coalesce(excluded.args, shows.args)
            """
        self.execute_sql(query, payload_rows)
        SyncMetaCache().set_many_rows(cache_media, cache_rows)
        return len(payload_rows)

    @cached_property
    def simkl_api(self):
        from resources.lib.indexers.simkl import SimklAPI

        return SimklAPI()

    def _purge_meta_table_ids(self, meta_table: str, ids: list[int] | set[int]) -> None:
        unique = sorted({int(i) for i in ids if i is not None})
        if not unique:
            return
        placeholders = ",".join("?" * len(unique))
        self.execute_sql(
            f"DELETE FROM {meta_table} WHERE id IN ({placeholders})",
            tuple(unique),
        )

    def _invalidate_sync_row_meta(
        self,
        table: str,
        meta_table: str,
        simkl_id: int,
        *,
        include_provider_ids: bool = True,
    ) -> None:
        """Clear formatted fields, provider meta blobs, and flag row for re-enrichment."""
        # seasons have no simkl_id column: their id is season_meta_id(show, season)
        if table == "seasons":
            from resources.lib.simkl.ids import season_meta_id_sql

            key_sql = season_meta_id_sql("seasons")
        else:
            key_sql = "simkl_id"
        row = self.fetchone(
            f"SELECT tmdb_id, tvdb_id FROM {table} WHERE {key_sql} = ?",
            (int(simkl_id),),
        )
        if not row:
            return
        meta_ids = [int(simkl_id)]
        if include_provider_ids:
            if row.get("tmdb_id"):
                meta_ids.append(int(row["tmdb_id"]))
            if row.get("tvdb_id"):
                meta_ids.append(int(row["tvdb_id"]))
        self._purge_meta_table_ids(meta_table, meta_ids)
        self.execute_sql(
            f"UPDATE {table} SET info=null, art=null, cast=null, meta_hash=null, needs_update=1 WHERE {key_sql}=?",
            (int(simkl_id),),
        )

    def _update_last_activities_call(self):
        self.execute_sql("UPDATE activities SET last_activities_call=? WHERE sync_id=1", (int(time.time()),))
        self.refresh_activities()

    def _insert_last_activities_column(self):
        self.execute_sql("ALTER TABLE activities ADD last_activities_call INTEGER NOT NULL DEFAULT 1")

    def get_library_status(self, simkl_id: int, catalog: str, info: dict | None = None) -> str | None:
        if isinstance(info, dict) and info.get("simkl_status"):
            return info.get("simkl_status")
        table = "movies" if catalog == "movie" else "shows"
        row = self.fetchone(f"SELECT simkl_status FROM {table} WHERE simkl_id=?", (int(simkl_id),))
        return row.get("simkl_status") if row else None

    def _migrate_library_status_columns(self):
        """Add simkl_status column for local watchlist membership (survives metadata refresh)."""
        for table in ("movies", "shows"):
            columns = {row["name"] for row in self.fetchall(f"PRAGMA table_info({table})")}
            if "simkl_status" not in columns:
                self.execute_sql(f"ALTER TABLE {table} ADD COLUMN simkl_status TEXT")
                g.log(f"SimklSync: migrated {table}.simkl_status column", "info")
            self.execute_sql(
                f"CREATE INDEX IF NOT EXISTS idx_{table}_simkl_status ON {table}(simkl_status)"
            )

        for table in ("movies", "shows"):
            rows = self.fetchall(f"SELECT simkl_id, info, simkl_status FROM {table}")
            for row in rows:
                if row.get("simkl_status"):
                    continue
                info = row.get("info")
                if not isinstance(info, dict):
                    continue
                status = info.get("simkl_status")
                if status:
                    self.execute_sql(
                        f"UPDATE {table} SET simkl_status=? WHERE simkl_id=?",
                        (status, row["simkl_id"]),
                    )

    def _migrate_movie_history_cleared_column(self):
        """Persist Simkl Manager mark-unwatched across metadata upserts."""
        columns = {row["name"] for row in self.fetchall("PRAGMA table_info(movies)")}
        if "history_cleared" not in columns:
            self.execute_sql("ALTER TABLE movies ADD COLUMN history_cleared INTEGER NOT NULL DEFAULT 0")
            g.log("SimklSync: migrated movies.history_cleared column", "info")

    def _migrate_local_playback_at_columns(self):
        """Prism-only playback timestamps (not written by Simkl cloud sync)."""
        for table in ("movies", "episodes"):
            columns = {row["name"] for row in self.fetchall(f"PRAGMA table_info({table})")}
            if "local_playback_at" not in columns:
                self.execute_sql(f"ALTER TABLE {table} ADD COLUMN local_playback_at TEXT")
                g.log(f"SimklSync: migrated {table}.local_playback_at column", "info")

    def _migrate_movies_tvdb_id_column(self):
        columns = {row["name"] for row in self.fetchall("PRAGMA table_info(movies)")}
        if "tvdb_id" not in columns:
            self.execute_sql("ALTER TABLE movies ADD COLUMN tvdb_id INTEGER")
            g.log("SimklSync: migrated movies.tvdb_id column", "info")
            self.execute_sql("CREATE INDEX IF NOT EXISTS idx_movies_tvdb_id ON movies(tvdb_id)")

        rows = self.fetchall("SELECT simkl_id, info, tvdb_id FROM movies WHERE tvdb_id IS NULL")
        for row in rows:
            info = row.get("info")
            if not isinstance(info, dict):
                continue
            tvdb_id = info.get("tvdb_id")
            if tvdb_id is None and isinstance(info.get("ids"), dict):
                tvdb_id = info["ids"].get("tvdb")
            if tvdb_id is not None:
                self.execute_sql(
                    "UPDATE movies SET tvdb_id=? WHERE simkl_id=?",
                    (int(tvdb_id), row["simkl_id"]),
                )

    def _migrate_library_cache_tables(self):
        from resources.lib.simkl.library_cache import ensure_library_cache_tables

        ensure_library_cache_tables(self)

    def _migrate_bookmarks_catalog_column(self):
        columns = {row["name"] for row in self.fetchall("PRAGMA table_info(bookmarks)")}
        if "catalog" not in columns:
            self.execute_sql("ALTER TABLE bookmarks ADD COLUMN catalog TEXT")
            g.log("SimklSync: migrated bookmarks.catalog column", "info")
            self.execute_sql(
                """
                UPDATE bookmarks
                SET catalog = CASE
                    WHEN type = 'movie' THEN 'movie'
                    ELSE 'tv'
                END
                WHERE catalog IS NULL
                """
            )

    def _migrate_bookmarks_simkl_id_index(self):
        self.execute_sql("CREATE INDEX IF NOT EXISTS idx_bookmarks_simkl_id ON bookmarks(simkl_id)")

    def _migrate_last_changes_poll_column(self):
        columns = {row["name"] for row in self.fetchall("PRAGMA table_info(activities)")}
        if "last_changes_poll" not in columns:
            self.execute_sql("ALTER TABLE activities ADD last_changes_poll INTEGER NOT NULL DEFAULT 0")
            g.log("SimklSync: migrated activities.last_changes_poll column", "info")

    def _migrate_activities_slim_schema(self) -> None:
        """Drop legacy per-section activity watermarks superseded by all_activities."""
        flag = "activities.slim_schema_v1"
        if g.get_bool_runtime_setting(flag):
            return

        dead_columns = (
            "shows_watched",
            "movies_watched",
            "shows_rated",
            "movies_rated",
            "hidden_sync",
            "shows_meta_update",
            "movies_meta_update",
            "lists_sync",
        )
        existing = {row["name"] for row in self.fetchall("PRAGMA table_info(activities)")}
        removed = 0
        for column in dead_columns:
            if column not in existing:
                continue
            try:
                self.execute_sql(f"ALTER TABLE activities DROP COLUMN {column}")
                removed += 1
            except Exception:
                g.log(f"SimklSync: could not drop activities.{column}", "debug")

        if removed:
            g.log(f"SimklSync: dropped {removed} legacy activities column(s)", "info")
        g.set_runtime_setting(flag, True)

    def _migrate_season_composite_identity(self) -> None:
        """Drop synthetic seasons.simkl_id / episodes.simkl_season_id; composite season FK."""
        flag = "season.composite_identity_v1"
        if g.get_bool_runtime_setting(flag):
            return

        season_cols = {row["name"] for row in self.fetchall("PRAGMA table_info(seasons)")}
        if "simkl_id" not in season_cols:
            g.set_runtime_setting(flag, True)
            return

        g.log("SimklSync: migrating seasons/episodes to composite season identity", "info")
        self.execute_sql("DELETE FROM seasons_meta")
        try:
            from resources.lib.database.torrentCache import TorrentCache

            if TorrentCache().enabled:
                TorrentCache().execute_sql("DELETE FROM tvshows")
        except Exception:
            pass

        self.execute_sql(
            """
            CREATE TABLE seasons_new (
                simkl_show_id INTEGER NOT NULL,
                tvdb_id INTEGER,
                tmdb_id INTEGER,
                season INTEGER NOT NULL,
                info BLOB,
                cast BLOB,
                art BLOB,
                meta_hash TEXT,
                episode_count INTEGER DEFAULT 0,
                unwatched_episodes INTEGER DEFAULT 0,
                watched_episodes INTEGER DEFAULT 0,
                last_updated TEXT NOT NULL DEFAULT '1970-01-01T00:00:00',
                args TEXT NOT NULL,
                air_date TEXT,
                is_airing BOOLEAN,
                last_watched_at TEXT,
                user_rating INTEGER,
                needs_update BOOLEAN NOT NULL DEFAULT 1,
                catalog TEXT NOT NULL DEFAULT 'tv',
                PRIMARY KEY (simkl_show_id, season),
                FOREIGN KEY (simkl_show_id) REFERENCES shows(simkl_id) ON UPDATE CASCADE ON DELETE CASCADE
            )
            """
        )
        self.execute_sql(
            """
            INSERT INTO seasons_new (
                simkl_show_id, tvdb_id, tmdb_id, season, info, cast, art, meta_hash,
                episode_count, unwatched_episodes, watched_episodes, last_updated, args,
                air_date, is_airing, last_watched_at, user_rating, needs_update, catalog
            )
            SELECT
                simkl_show_id, tvdb_id, tmdb_id, season, info, cast, art, meta_hash,
                episode_count, unwatched_episodes, watched_episodes, last_updated, args,
                air_date, is_airing, last_watched_at, user_rating, needs_update, catalog
            FROM seasons
            """
        )
        self.execute_sql("DROP TABLE seasons")
        self.execute_sql("ALTER TABLE seasons_new RENAME TO seasons")
        self.execute_sql("CREATE INDEX IF NOT EXISTS idx_seasons_catalog ON seasons(catalog)")

        self.execute_sql(
            """
            CREATE TABLE episodes_new (
                simkl_id INTEGER NOT NULL,
                simkl_show_id INTEGER NOT NULL,
                season INTEGER NOT NULL,
                tvdb_id INTEGER,
                tmdb_id INTEGER,
                imdb_id INTEGER,
                info BLOB,
                cast BLOB,
                art BLOB,
                meta_hash TEXT,
                last_updated TEXT NOT NULL DEFAULT '1970-01-01T00:00:00',
                watched INTEGER NOT NULL DEFAULT 0,
                number INTEGER NOT NULL,
                args TEXT NOT NULL,
                air_date TEXT,
                last_watched_at TEXT,
                local_playback_at TEXT,
                user_rating INTEGER,
                needs_update BOOLEAN NOT NULL DEFAULT 1,
                catalog TEXT NOT NULL DEFAULT 'tv',
                PRIMARY KEY (simkl_show_id, season, number),
                UNIQUE (simkl_id),
                FOREIGN KEY (simkl_show_id, season) REFERENCES seasons(simkl_show_id, season)
                    ON UPDATE CASCADE ON DELETE CASCADE,
                FOREIGN KEY (simkl_show_id) REFERENCES shows(simkl_id) ON UPDATE CASCADE ON DELETE CASCADE
            )
            """
        )
        self.execute_sql(
            """
            INSERT INTO episodes_new (
                simkl_id, simkl_show_id, season, tvdb_id, tmdb_id, imdb_id,
                info, cast, art, meta_hash, last_updated, watched, number, args,
                air_date, last_watched_at, local_playback_at, user_rating, needs_update, catalog
            )
            SELECT
                simkl_id, simkl_show_id, season, tvdb_id, tmdb_id, imdb_id,
                info, cast, art, meta_hash, last_updated, watched, number, args,
                air_date, last_watched_at, local_playback_at, user_rating, needs_update, catalog
            FROM episodes
            """
        )
        self.execute_sql("DROP TABLE episodes")
        self.execute_sql("ALTER TABLE episodes_new RENAME TO episodes")
        self.execute_sql("CREATE INDEX IF NOT EXISTS idx_episodes_showid ON episodes(simkl_show_id)")
        self.execute_sql("CREATE INDEX IF NOT EXISTS idx_episodes_showid_season ON episodes(simkl_show_id, season)")
        self.execute_sql(
            "CREATE INDEX IF NOT EXISTS idx_episodes_showid_season_number_lastwatched "
            "ON episodes(simkl_show_id, season, number, last_watched_at)"
        )
        self.execute_sql("CREATE INDEX IF NOT EXISTS idx_episodes_season_number ON episodes(season, number)")
        self.execute_sql("CREATE INDEX IF NOT EXISTS idx_episodes_catalog ON episodes(catalog)")

        from resources.lib.simkl.ids import serialize_action_args

        for row in self.fetchall("SELECT simkl_show_id, season, info, args, catalog FROM seasons"):
            info = row.get("info") if isinstance(row.get("info"), dict) else {}
            if isinstance(info, dict):
                info.pop("simkl_season_id", None)
                info["simkl_show_id"] = int(row["simkl_show_id"])
                info["season"] = int(row["season"])
                info["simkl_id"] = int(row["simkl_show_id"])
                info.setdefault("mediatype", "season")
            item = {
                "simkl_show_id": row["simkl_show_id"],
                "season": row["season"],
                "catalog": row.get("catalog") or "tv",
                "info": info,
                "mediatype": "season",
            }
            args_json = serialize_action_args(item)
            self.execute_sql(
                "UPDATE seasons SET info = ?, args = ? WHERE simkl_show_id = ? AND season = ?",
                (info, args_json, row["simkl_show_id"], row["season"]),
            )

        for row in self.fetchall("SELECT simkl_id, info FROM episodes"):
            info = row.get("info")
            if isinstance(info, dict):
                info.pop("simkl_season_id", None)
                self.execute_sql("UPDATE episodes SET info = ? WHERE simkl_id = ?", (info, row["simkl_id"]))

        g.log("SimklSync: season composite identity migration complete", "info")
        g.set_runtime_setting(flag, True)

    @staticmethod
    def _strip_provider_text_from_info(info: dict, simkl_info: dict) -> dict:
        """Remove TMDB/TVDB descriptive fields unless Simkl owns them."""
        if not isinstance(info, dict):
            return info
        simkl_info = simkl_info if isinstance(simkl_info, dict) else {}
        cleaned = dict(info)
        text_fields = (
            "plot",
            "overview",
            "plotoutline",
            "tagline",
            "mpaa",
            "certification",
            "studio",
            "country",
            "status",
            "duration",
            "runtime",
        )
        for key in text_fields:
            if key in cleaned and not simkl_info.get(key) and not (
                key == "plot" and simkl_info.get("overview")
            ):
                cleaned.pop(key, None)
        for key in list(cleaned.keys()):
            if str(key).startswith("rating.") and not simkl_info.get(key):
                cleaned.pop(key, None)
        for key in text_fields:
            if simkl_info.get(key):
                cleaned[key] = simkl_info[key]
        if simkl_info.get("overview") and not cleaned.get("plot"):
            cleaned["plot"] = simkl_info["overview"]
        for key, value in simkl_info.items():
            if str(key).startswith("rating."):
                cleaned[key] = value
        return cleaned

    def _migrate_provider_cast_art_only_policy(self) -> None:
        """One-time cleanup after enforcing TMDB/TVDB cast+art-only metadata policy."""
        flag = "meta.provider_cast_art_only_v1"
        if g.get_bool_runtime_setting(flag):
            return

        try:
            from resources.lib.meta.display_store import get_display_meta_store

            get_display_meta_store().clear_all()
        except Exception:
            g.log_stacktrace()

        updated = 0
        for table, meta_table in (("movies", "movies_meta"), ("shows", "shows_meta")):
            rows = self.fetchall(
                f"""
                SELECT m.simkl_id, m.info, mm.value AS simkl_object
                FROM {table} AS m
                         LEFT JOIN {meta_table} AS mm
                                   ON mm.id = m.simkl_id AND mm.type = 'simkl'
                WHERE m.info IS NOT NULL
                """
            ) or []
            for row in rows:
                info = row.get("info")
                if not isinstance(info, dict):
                    continue
                simkl_obj = row.get("simkl_object") or {}
                simkl_info = simkl_obj.get("info") if isinstance(simkl_obj, dict) else {}
                cleaned = self._strip_provider_text_from_info(info, simkl_info or {})
                if cleaned != info:
                    self.execute_sql(
                        f"UPDATE {table} SET info=? WHERE simkl_id=?",
                        (cleaned, int(row["simkl_id"])),
                    )
                    updated += 1

        g.set_runtime_setting(flag, True)
        g.log(
            f"SimklSync: provider cast+art-only policy migration complete "
            f"(display_meta cleared, {updated} info rows scrubbed)",
            "info",
        )

    def _migrate_anime_title_slots_v3(self) -> None:
        """Reset anime title slots written by the old language-guessing heuristics.

        Rows with a stored Simkl ``en_title`` get exact slots; the rest drop ``title_en`` so the
        detail gate (anime_title_slots_need_detail) fetches the English title once, lazily.
        """
        flag = "anime_title_slots_v3"
        if g.get_bool_runtime_setting(flag):
            return

        updated = 0
        for table in ("shows", "movies"):
            rows = self.fetchall(f"SELECT simkl_id, info FROM {table} WHERE info IS NOT NULL") or []
            for row in rows:
                info = row.get("info")
                if not isinstance(info, dict):
                    continue
                if info.get("catalog") != "anime" and not info.get("mal_id"):
                    continue
                prior = (info.get("title_en"), info.get("title_romaji"))
                en_title = info.get("en_title")
                if en_title:
                    # Stored Simkl detail: the romaji is whichever stored title is not the English one.
                    romaji = next(
                        (t for t in (info.get("title"), info.get("title_romaji")) if t and t != en_title),
                        en_title,
                    )
                    info["title_en"] = en_title
                    info["title_romaji"] = romaji
                else:
                    info.pop("title_en", None)
                if prior != (info.get("title_en"), info.get("title_romaji")):
                    self.execute_sql(
                        f"UPDATE {table} SET info=? WHERE simkl_id=?",
                        (info, int(row["simkl_id"])),
                    )
                    updated += 1

        if updated:
            try:
                from resources.lib.meta.display_store import get_display_meta_store

                get_display_meta_store().clear_all()
            except Exception:
                g.log_stacktrace()

        g.set_runtime_setting(flag, True)
        g.log(f"SimklSync: anime title slots v3 complete ({updated} row(s) updated)", "info")

    def _migrate_fanart_season_art(self) -> None:
        """Fanart.tv season images saved before 5.2.7 can be the Specials ones; menus fetch them again."""
        flag = "fanart_season_art_cleared_v1"
        if g.get_bool_setting(flag, False):
            return
        self.execute_sql("DELETE FROM seasons_meta WHERE type='fanart'")
        g.set_setting(flag, "true")

    def _migrate_anime_film_totals(self) -> None:
        """Let Simkl detail refill the totals of anime films and specials stored before ``total_specials`` existed.

        Runs once per Kodi start; a refetched row has its totals, so it is not touched again. Films also drop
        ``episode_count``: sync used to store 1 for every completed film, trilogies included.
        """
        flag = "anime_film_totals"
        if g.get_bool_runtime_setting(flag):
            return

        updated = 0
        for row in self.fetchall("SELECT simkl_id, info FROM shows WHERE catalog='anime' AND info IS NOT NULL") or []:
            info = row.get("info")
            if not isinstance(info, dict) or info.get("anime_type") in (None, "tv"):
                continue
            if info.get("total_specials") is not None or not info.get("simkl_detail_checked"):
                continue
            drop = ("simkl_detail_checked",) + (("episode_count",) if info["anime_type"] == "movie" else ())
            self.patch_stored_info("shows", int(row["simkl_id"]), drop=drop)
            self.execute_sql("DELETE FROM shows_meta WHERE id=? AND type='simkl'", (int(row["simkl_id"]),))
            updated += 1

        if updated:
            try:
                from resources.lib.meta.display_store import get_display_meta_store

                get_display_meta_store().clear_all()
            except Exception:
                g.log_stacktrace()

        g.set_runtime_setting(flag, True)
        g.log(f"SimklSync: anime film totals reset ({updated} row(s) updated)", "info")

    def _migrate_episode_watch_state_repair(self) -> None:
        """Backfill episode watched flags cleared by episode-catalog warm upserts."""
        flag = "episode_watch_state_repair_v1"
        if g.get_bool_runtime_setting(flag):
            return

        before = self.fetchone(
            "SELECT COUNT(*) AS c FROM episodes WHERE COALESCE(watched, 0) > 0"
        )
        before_count = int((before or {}).get("c") or 0)

        self.execute_sql(
            """
            UPDATE episodes
            SET watched = 1,
                last_watched_at = COALESCE(
                    episodes.last_watched_at,
                    (SELECT s.last_watched_at FROM shows AS s WHERE s.simkl_id = episodes.simkl_show_id)
                )
            WHERE season != 0
              AND COALESCE(watched, 0) = 0
              AND simkl_show_id IN (
                SELECT simkl_id FROM shows WHERE COALESCE(simkl_status, '') = 'completed'
            )
            """
        )

        self._update_all_shows_statisics()

        after = self.fetchone(
            "SELECT COUNT(*) AS c FROM episodes WHERE COALESCE(watched, 0) > 0"
        )
        after_count = int((after or {}).get("c") or 0)

        g.set_runtime_setting(flag, True)
        g.log(
            f"SimklSync: episode watch-state repair complete "
            f"({before_count} -> {after_count} watched episode rows)",
            "info",
        )

    def _migrate_movie_watch_state_repair(self) -> None:
        """Restore movies.watched for completed Simkl movies cleared by metadata upserts."""
        flag = "movie_watch_state_repair_v1"
        if g.get_bool_runtime_setting(flag):
            return

        before = self.fetchone(
            "SELECT COUNT(*) AS c FROM movies WHERE COALESCE(watched, 0) > 0"
        )
        before_count = int((before or {}).get("c") or 0)

        self.execute_sql(
            """
            UPDATE movies
            SET watched = 1
            WHERE COALESCE(watched, 0) = 0
              AND COALESCE(history_cleared, 0) = 0
              AND COALESCE(simkl_status, '') = 'completed'
            """
        )

        after = self.fetchone(
            "SELECT COUNT(*) AS c FROM movies WHERE COALESCE(watched, 0) > 0"
        )
        after_count = int((after or {}).get("c") or 0)

        g.set_runtime_setting(flag, True)
        g.log(
            f"SimklSync: movie watch-state repair complete "
            f"({before_count} -> {after_count} watched movie rows)",
            "info",
        )

    def sync_show_watch_state_from_entries(self, entries, shows) -> None:
        """Apply Simkl per-episode flags, progress fallback, counters, and completed overrides."""
        episode_entries = [
            entry
            for entry in (entries or [])
            if isinstance(entry, dict) and entry.get("status") in ("watching", "completed", "dropped", "hold")
        ]
        if not episode_entries or not shows:
            return
        self._apply_entry_watch_state(episode_entries, shows)
        for entry in episode_entries:
            if (
                not self._entry_has_full_episode_watch_detail(entry)
                and not self._entry_has_per_episode_watch_rows(entry)
            ):
                self.apply_watched_progress_from_entry(entry)
        self.apply_show_watch_counters(episode_entries)
        self.apply_completed_show_watch_flags(episode_entries)

    def reapply_episode_watch_state_from_entries(self, entries, shows) -> None:
        """Re-apply Simkl per-episode watch flags after episode catalog warm."""
        self.sync_show_watch_state_from_entries(entries, shows)

    def refresh_show_episode_watch_state(self, simkl_show_id: int, *, force: bool = False) -> bool:
        """Pull per-episode watch flags from Simkl when local stubs lack watched state."""
        from resources.lib.simkl.all_items_sync import refresh_show_episode_watch_state

        return refresh_show_episode_watch_state(self, int(simkl_show_id), force=force)

    def replace_playback_bookmarks(self, bookmark_type: str, rows: list[tuple]) -> None:
        """Replace synced Simkl playback sessions for movie or episode type.

        The first sync adds to the resume points on this device instead: Simkl never had those.
        """
        first_sync = str((self.activities or {}).get("all_activities")) == self.base_date
        if not (first_sync or self.keep_local_bookmarks):
            self.execute_sql("DELETE FROM bookmarks WHERE type=?", (bookmark_type,))
        if not rows:
            return
        self.execute_sql(
            "INSERT INTO bookmarks (simkl_id, resume_time, percent_played, type, paused_at, catalog) "
            "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
            rows,
        )

    def get_continue_watching(self, catalog: str, hidden_show_ids: set[int] | None = None) -> list[dict]:
        hidden_show_ids = hidden_show_ids or set()
        if catalog == "movie":
            return self._continue_watching_movies(hidden_show_ids)
        return self._continue_watching_episodes(catalog, hidden_show_ids)

    def _continue_watching_movies(self, hidden_ids: set[int]) -> list[dict]:
        rows = self.fetchall(
            """
            SELECT bm.simkl_id,
                   bm.resume_time AS progress,
                   bm.percent_played,
                   mm.value         AS simkl_object
            FROM bookmarks AS bm
                     LEFT JOIN movies_meta AS mm ON bm.simkl_id = mm.id AND mm.type = 'simkl'
            WHERE bm.type = 'movie'
              AND bm.catalog = 'movie'
            ORDER BY Datetime(bm.paused_at) DESC
            """
        )
        return self.wrap_in_simkl_object(
            [row for row in rows if row.get("simkl_id") not in hidden_ids]
        )

    def _continue_watching_episodes(self, catalog: str, hidden_show_ids: set[int]) -> list[dict]:
        from resources.lib.database.simkl_sync.serial_sync import serial_profile_scope, serial_tables

        profile = "anime" if catalog == "anime" else "tv"
        st = serial_tables(profile)
        with serial_profile_scope(self, profile):
            rows = self.fetchall(
                f"""
            SELECT ep.simkl_show_id   AS simkl_show_id,
                   ep.simkl_id        AS simkl_id,
                   ep.season          AS season_x,
                   ep.number          AS episode_x,
                   bm.resume_time     AS progress,
                   bm.percent_played,
                   em.value           AS episode,
                   sm.value           AS show
            FROM bookmarks AS bm
                     INNER JOIN {st.episode} AS ep ON bm.simkl_id = ep.simkl_id
                     LEFT JOIN {st.episode_meta} AS em
                               ON ep.simkl_id = em.id AND em.type = 'simkl'
                     LEFT JOIN {st.show_meta} AS sm
                               ON ep.simkl_show_id = sm.id AND sm.type = 'simkl'
            WHERE bm.type = 'episode'
              AND bm.catalog = ?
              AND ep.catalog = ?
            ORDER BY Datetime(bm.paused_at) DESC
            """,
                (catalog, catalog),
            )
        filtered: list[dict] = []
        for row in rows or []:
            show_id = row.get("simkl_show_id")
            if show_id is None or int(show_id) in hidden_show_ids:
                continue
            filtered.append(row)
        return self.wrap_in_simkl_object(filtered)

    @staticmethod
    def _library_status_from_item(item) -> str | None:
        from resources.lib.modules.metadataHandler import MetadataHandler

        if not isinstance(item, dict):
            return None
        status = item.get("simkl_status")
        if status:
            return status
        info = MetadataHandler.simkl_info(item)
        if isinstance(info, dict) and info.get("simkl_status"):
            return info.get("simkl_status")
        return None

    def _preserve_library_status_on_items(self, items, table: str) -> None:
        from resources.lib.modules.metadataHandler import MetadataHandler

        for item in items:
            if not isinstance(item, dict) or not item.get("simkl_id"):
                continue
            if self._library_status_from_item(item):
                continue
            row = self.fetchone(
                f"SELECT simkl_status, info FROM {table} WHERE simkl_id=?",
                (int(item["simkl_id"]),),
            )
            if not row:
                continue
            existing = row.get("simkl_status")
            if not existing and isinstance(row.get("info"), dict):
                existing = row["info"].get("simkl_status")
            if not existing:
                continue
            info = MetadataHandler.simkl_info(item)
            if isinstance(info, dict):
                info["simkl_status"] = existing
            item["simkl_status"] = existing

    @staticmethod
    def _get_datetime_now():
        return g.datetime_to_string(datetime.datetime.utcnow())

    @staticmethod
    def _get_aired_cutoff():
        from resources.lib.modules.air_date_delay import aired_cutoff_datetime_string

        return aired_cutoff_datetime_string()

    def refresh_activities(self):
        self.activities = self.fetchone("SELECT * FROM activities WHERE sync_id=1")

    def set_base_activities(self):
        username = g.get_setting("simkl.username")
        self.execute_sql(
            "REPLACE INTO activities(sync_id, simkl_username) VALUES(1, ?)",
            (username,),
        )
        self.activities = self.fetchone("SELECT * FROM activities WHERE sync_id=1")

    def flush_activities(self, clear_meta=False):
        if clear_meta:
            self.clear_all_meta(notify=False)
        from resources.lib.modules.cache_maintenance import invalidate_all_menu_caches

        invalidate_all_menu_caches(include_api_cache=False)
        self.execute_sql("DELETE FROM activities")
        self.set_base_activities()

    def clear_user_information(self, notify=True):
        username = self.activities["simkl_username"]
        self.execute_sql(
            [
                "UPDATE episodes SET watched=?",
                "UPDATE movies SET watched=?",
                "UPDATE shows SET unwatched_episodes=?",
                "UPDATE shows SET watched_episodes=?",
                "UPDATE seasons SET unwatched_episodes=?",
                "UPDATE seasons SET watched_episodes=?",
            ],
            (0,),
        )
        self.execute_sql(
            [
                "UPDATE episodes SET last_watched_at=?",
                "UPDATE shows SET last_watched_at=?",
                "UPDATE seasons SET last_watched_at=?",
                "UPDATE movies SET last_watched_at=?",
            ],
            (None,),
        )
        self.execute_sql(
            [
                "DELETE from bookmarks WHERE TRUE",
                "DELETE from hidden WHERE TRUE",
                "DELETE from local_changes WHERE TRUE",
            ]
        )
        self.execute_sql(
            [
                "UPDATE episodes SET user_rating=?",
                "UPDATE shows SET user_rating=?",
                "UPDATE seasons SET user_rating=?",
                "UPDATE movies SET user_rating=?",
            ],
            (None,),
        )
        self.set_simkl_user("")
        self.set_base_activities()
        if notify:
            g.notification(self.notification_prefix, g.get_language_string(30270), time=5000)

    def set_simkl_user(self, simkl_username):
        g.log(f"Setting Simkl username: {simkl_username}")
        self.execute_sql("UPDATE activities SET simkl_username=?", (simkl_username,))

    def clear_all_meta(self, notify=True):
        if notify:
            confirm = xbmcgui.Dialog().yesno(g.ADDON_NAME, g.get_language_string(30179))
            if confirm == 0:
                return

        self.execute_sql(
            [
                "UPDATE shows SET info=?, cast=?, art=?, meta_hash=?",
                "UPDATE seasons SET info=?, cast=?, art=?, meta_hash=?",
                "UPDATE episodes SET info=?, cast=?, art=?, meta_hash=?",
                "UPDATE movies SET info=?, cast=?, art=?, meta_hash=?",
            ],
            (None, None, None, None),
        )

        self.execute_sql(
            [
                "DELETE FROM movies_meta",
                "DELETE FROM shows_meta",
                "DELETE FROM seasons_meta",
                "DELETE FROM episodes_meta",
            ]
        )
        if notify:
            g.notification(self.notification_prefix, g.get_language_string(30271), time=5000)

    def re_build_database(self, silent=False):
        if not silent:
            confirm = xbmcgui.Dialog().yesno(g.ADDON_NAME, g.get_language_string(30179))
            if confirm == 0:
                return

        from resources.lib.database.session import reset_sync_database
        from resources.lib.modules.cache_maintenance import invalidate_all_menu_caches
        from resources.lib.simkl.local_history import send_pending

        if not send_pending(self):
            g.notification(self.notification_prefix, g.get_language_string(31537), time=6000)
            return
        self.rebuild_database()
        invalidate_all_menu_caches(include_api_cache=False)
        # Rebuild recreates tables from declarative schema; clear the session migration
        # gate so ALTER migrations re-run on the fresh singleton (tvdb_id, bookmarks, etc.).
        g.clear_runtime_setting("simkl_sync.migrations.done")
        reset_sync_database()
        self.set_base_activities()
        self.refresh_activities()

        from resources.lib.database.session import get_sync_database

        if sync_errors := get_sync_database().sync_activities(silent=silent, force=True):
            g.notification(self.notification_prefix, g.get_language_string(30332), time=5000)
        elif sync_errors is None:
            self.refresh_activities()
        else:
            g.notification(self.notification_prefix, g.get_language_string(30272), time=5000)

    def _with_simkl_art_only(self, meta_type: str, simkl_id, simkl_object: dict) -> dict:
        """Items merged with their painted row can carry TMDB/TVDB/Fanart art. Keep it out of the
        Simkl record, which is what "Prefer artwork from: Simkl" goes back to."""
        from resources.lib.meta.provider_settings import is_external_art

        art = simkl_object.get("art") or {}
        own = {key: value for key, value in art.items() if not is_external_art(value)}
        if len(own) == len(art):
            return simkl_object
        stored = self.fetchone(f"SELECT value FROM {meta_type}_meta WHERE id=? AND type='simkl'", (simkl_id,)) or {}
        return {**simkl_object, "art": {**((stored.get("value") or {}).get("art") or {}), **own}}

    def save_to_meta_table(self, items, meta_type, provider_type, id_column, *, include_children: bool | None = None):
        if items is None:
            return
        from resources.lib.meta.profiles import include_provider_children, persist_provider_blobs
        from resources.lib.meta.storage import provider_blob_hash

        if provider_type != "simkl" and not persist_provider_blobs():
            return

        if include_children is None:
            include_children = include_provider_children()
        sql_statement = f"""
            INSERT INTO {meta_type}_meta (id, type, meta_hash, value) VALUES (?, ?, ?, ?)
            ON CONFLICT(id, type) DO UPDATE
                SET (meta_hash, value) = (excluded.meta_hash, excluded.value)
            """
        obj = None
        meta_hash = None
        if provider_type == "simkl":
            obj = MetadataHandler.simkl_object
            meta_hash = self.simkl_api.meta_hash
        elif provider_type == "tmdb":
            obj = MetadataHandler.tmdb_object
            meta_hash = provider_blob_hash(self.metadataHandler.tmdb_api)
        elif provider_type == "tvdb":
            obj = MetadataHandler.tvdb_object
            meta_hash = provider_blob_hash(self.metadataHandler.tvdb_api)
        elif provider_type == "fanart":
            obj = MetadataHandler.fanart_object
            meta_hash = provider_blob_hash(self.metadataHandler.fanarttv_api)
        elif provider_type == "imdb":
            obj = MetadataHandler.imdb_object
            meta_hash = "imdb_v1"
        elif provider_type == "anilist":
            obj = lambda item: item.get("anilist_object") if isinstance(item, dict) else None
            meta_hash = "anilist_v1"

        if obj is None or meta_hash is None:
            raise UnsupportedProviderType(provider_type)

        meta_ok = MetadataHandler.simkl_meta_savable if provider_type == "simkl" else MetadataHandler.full_meta_up_to_par

        singular = meta_type.rstrip("s") if meta_type.endswith("s") else meta_type
        media_hint = "movie" if singular == "movie" else "episode" if singular == "episode" else "season" if singular == "season" else "tvshow"

        meta_rows: list[tuple] = []
        for i in items:
            provider_obj = obj(i) if i else None
            savable = False
            if provider_obj:
                if provider_type == "anilist":
                    savable = isinstance(provider_obj, dict) and isinstance(provider_obj.get("cast"), list)
                elif provider_type in ("tmdb", "tvdb", "fanart"):
                    # a source without a poster or fanart can still have the banner that was asked for
                    savable = bool(provider_obj.get("art") or provider_obj.get("cast"))
                else:
                    savable = meta_ok(meta_type, provider_obj)
            if not (i and provider_obj and i.get(id_column) and savable):
                continue
            lookup_id = (
                self._meta_table_lookup_id(provider_type, i.get(id_column))
                if provider_type == "imdb"
                else i.get(id_column)
            )
            if provider_type == "simkl":
                provider_obj = self._with_simkl_art_only(meta_type, lookup_id, provider_obj)
            cleaned = self.clean_meta(provider_obj, provider_type=provider_type, media_type=media_hint)
            if cleaned is None:
                continue
            meta_rows.append((lookup_id, provider_type, meta_hash, cleaned))
        if meta_rows:
            self.execute_sql(sql_statement, meta_rows)

        if include_children:
            for i in items:
                if i and obj(i):
                    if obj(i).get("seasons"):
                        self.save_to_meta_table(
                            i.get("seasons"),
                            "season",
                            provider_type,
                            id_column,
                            include_children=include_children,
                        )
                    if obj(i).get("episodes"):
                        self.save_to_meta_table(
                            i.get("episodes"),
                            "episode",
                            provider_type,
                            id_column,
                            include_children=include_children,
                        )

    @staticmethod
    def _meta_table_lookup_id(meta_type: str, ext_id) -> int | str | None:
        """Normalize an external id for *_meta table lookups."""
        if ext_id is None:
            return None
        if meta_type == "imdb":
            from resources.lib.simkl.field_map import _normalize_imdb_id

            return _normalize_imdb_id(ext_id)
        return _int_or_none(ext_id)

    @staticmethod
    def _provider_meta_from_blob_map(
        media_table: str,
        simkl_id: int,
        info: dict,
        blob_map: dict[tuple[str, str], object],
    ) -> dict:
        """Map batched *_meta rows onto a single row's provider object dict."""
        result: dict = {}
        simkl_key = (str(int(simkl_id)), "simkl")
        if simkl_key in blob_map:
            result["simkl_object"] = blob_map[simkl_key]

        for meta_type, id_key in (("tmdb", "tmdb_id"), ("tvdb", "tvdb_id"), ("imdb", "imdb_id")):
            lookup_id = SimklSyncDatabase._meta_table_lookup_id(meta_type, info.get(id_key))
            if lookup_id is None:
                continue
            meta_key = (str(lookup_id), meta_type)
            if meta_key in blob_map:
                result[f"{meta_type}_object"] = blob_map[meta_key]

        fanart_id = info.get("tvdb_id") if media_table == "shows" else info.get("tmdb_id")
        fanart_lookup_id = _int_or_none(fanart_id)
        if fanart_lookup_id is not None:
            fanart_key = (str(fanart_lookup_id), "fanart")
            if fanart_key in blob_map:
                result["fanart_object"] = blob_map[fanart_key]
        return result

    def load_cached_provider_meta(self, media_table: str, simkl_id: int, info: dict) -> dict:
        """Load pickled provider blobs from *_meta for offline art merge."""
        return self.load_cached_provider_meta_batch(media_table, [{"simkl_id": simkl_id, "info": info}]).get(
            int(simkl_id), {}
        )

    _PROVIDER_META_BATCH_SIZE = 40

    def load_cached_provider_meta_batch(self, media_table: str, rows: list[dict]) -> dict[int, dict]:
        """Batch-load provider meta blobs for list rows; keyed by simkl_id."""
        if not rows:
            return {}
        if len(rows) <= self._PROVIDER_META_BATCH_SIZE:
            return self._load_cached_provider_meta_batch_chunk(media_table, rows)

        result: dict[int, dict] = {}
        for start in range(0, len(rows), self._PROVIDER_META_BATCH_SIZE):
            chunk = rows[start : start + self._PROVIDER_META_BATCH_SIZE]
            result.update(self._load_cached_provider_meta_batch_chunk(media_table, chunk))
        return result

    def _load_cached_provider_meta_batch_chunk(self, media_table: str, rows: list[dict]) -> dict[int, dict]:
        if not rows:
            return {}

        lookup_ids: set[str | int] = set()
        row_by_simkl: dict[int, dict] = {}

        for row in rows:
            if not isinstance(row, dict):
                continue
            info = row.get("info") if isinstance(row.get("info"), dict) else {}
            simkl_id = row.get("simkl_id") or info.get("simkl_id")
            if simkl_id is None:
                continue
            sid = int(simkl_id)
            row_by_simkl[sid] = row
            lookup_ids.add(sid)
            for meta_type, id_key in (("tmdb", "tmdb_id"), ("tvdb", "tvdb_id"), ("imdb", "imdb_id")):
                lookup_id = self._meta_table_lookup_id(meta_type, info.get(id_key))
                if lookup_id is not None:
                    lookup_ids.add(lookup_id)
            fanart_id = info.get("tvdb_id") if media_table == "shows" else info.get("tmdb_id")
            fanart_lookup_id = _int_or_none(fanart_id)
            if fanart_lookup_id is not None:
                lookup_ids.add(fanart_lookup_id)

        if not lookup_ids:
            return {}

        placeholders = ",".join("?" * len(lookup_ids))
        meta_rows = self.fetchall(
            f"""
            SELECT id, type, value
            FROM {media_table}_meta
            WHERE id IN ({placeholders})
              AND type IN ('simkl', 'tmdb', 'tvdb', 'imdb', 'fanart')
            """,
            tuple(lookup_ids),
        )
        blob_map: dict[tuple[str, str], object] = {}
        for meta_row in meta_rows or []:
            if not isinstance(meta_row, dict):
                continue
            if meta_row.get("value") is None:
                continue
            blob_map[(str(meta_row["id"]), str(meta_row["type"]))] = meta_row["value"]

        result: dict[int, dict] = {}
        for sid, row in row_by_simkl.items():
            info = row.get("info") if isinstance(row.get("info"), dict) else {}
            provider_meta = self._provider_meta_from_blob_map(media_table, sid, info, blob_map)
            if provider_meta:
                result[sid] = provider_meta
        return result

    @staticmethod
    def clean_meta(item, *, provider_type=None, media_type=None):
        if not item:
            return None

        if provider_type == "anilist":
            cast = item.get("cast")
            if not isinstance(cast, list):
                return None
            cleaned = {"cast": cast}
            if item.get("studio"):
                cleaned["studio"] = item.get("studio")
            return cleaned

        from resources.lib.meta.storage import slim_provider_blob

        if provider_type in ("tmdb", "tvdb", "fanart", "imdb"):
            result = {
                "art": item.get("art"),
                "cast": item.get("cast"),
            }
        else:
            result = {
                "info": {key: value for key, value in item.get("info", {}).items() if key not in ["seasons", "episodes"]},
                "art": item.get("art"),
                "cast": item.get("cast"),
            }

        if result.get("info") or result.get("art") or result.get("cast"):
            return slim_provider_blob(result, provider_type=provider_type, media_type=media_type)
        g.log(
            f"Bad Item meta discovered when cleaning - item: {item}",
            "error",
        )
        return None

    @staticmethod
    def _apply_request_force_update(db_rows, request_refs) -> None:
        """Honor gap-fill requests that need a provider refresh even when DB says meta is current."""
        force_ids = {
            int(ref["simkl_id"])
            for ref in request_refs or []
            if ref.get("simkl_id") is not None
            and ref.get("needs_update") in (True, "true", "True", 1, "1")
        }
        if not force_ids:
            return
        for row in db_rows or []:
            simkl_id = row.get("simkl_id")
            if simkl_id is not None and int(simkl_id) in force_ids:
                row["needs_update"] = True

    def _set_needs_update(self, items, media_type):
        if media_type == "seasons":
            update_list = self.fetchall(
                "SELECT simkl_show_id, season FROM seasons WHERE needs_update"
            )
            if not update_list:
                return
            update_set = {
                (int(row["simkl_show_id"]), int(row["season"]))
                for row in update_list
                if row.get("simkl_show_id") is not None and row.get("season") is not None
            }
            get = MetadataHandler.get_simkl_info
            for i in items:
                show_id = i.get("simkl_show_id")
                season_num = i.get("season")
                if season_num is None:
                    season_num = get(i, "season")
                if show_id is None or season_num is None:
                    continue
                i["needs_update"] = (int(show_id), int(season_num)) in update_set
            return

        update_list = self.fetchall(f"SELECT simkl_id from {media_type} WHERE needs_update")
        if not update_list:
            return
        update_set = {tid.get('simkl_id') for tid in update_list}
        for i in items:
            i["needs_update"] = i.get("simkl_id") in update_set

    def _prepare_sync_inserts(self, items: list[dict]) -> None:
        from resources.lib.simkl.ids import sync_sql_columns_from_info

        for item in items:
            if isinstance(item, dict):
                sync_sql_columns_from_info(item)

    def ensure_catalog_refs_seeded(self, refs: list[dict], catalog: str, media_type: str) -> None:
        """Seed movies/shows from catalog_items so provider enrichment can resolve TMDB/TVDB IDs."""
        if not refs or catalog not in ("movie", "tv", "anime"):
            return
        from resources.lib.discover.catalog_store import sync_items_for_refs

        page_refs: list[dict] = []
        for ref in refs:
            if not isinstance(ref, dict) or ref.get("simkl_id") is None:
                continue
            page_refs.append(
                {"simkl_id": int(ref["simkl_id"]), "catalog": ref.get("catalog") or catalog}
            )
        if not page_refs:
            return

        items = sync_items_for_refs(catalog, page_refs)
        if not items:
            return

        simkl_ids = [int(item["simkl_id"]) for item in items if item.get("simkl_id") is not None]
        if simkl_ids:
            table = "movies" if media_type == "movie" or catalog == "movie" else "shows"
            ids_sql = ",".join(str(sid) for sid in simkl_ids)
            existing = self.fetchall(
                f"SELECT simkl_id, tmdb_id, tvdb_id, imdb_id FROM {table} WHERE simkl_id IN ({ids_sql})"
            ) or []
            seeded_ids = {
                int(row["simkl_id"])
                for row in existing
                if isinstance(row, dict)
                and row.get("simkl_id") is not None
                and any(row.get(key) for key in ("tmdb_id", "tvdb_id", "imdb_id"))
            }
        else:
            seeded_ids = set()

        sync_items: list[dict] = []
        for item in items:
            if not isinstance(item, dict) or item.get("simkl_id") is None:
                continue
            sid = int(item["simkl_id"])
            if sid in seeded_ids:
                continue
            if any(item.get(key) for key in ("tmdb_id", "tvdb_id", "imdb_id")):
                continue
            simkl_obj = item.get("simkl_object")
            if not isinstance(simkl_obj, dict):
                simkl_obj = {"info": item.get("info") or {}, "art": item.get("art") or {}}
            sync_items.append(
                {
                    "simkl_id": int(item["simkl_id"]),
                    "catalog": item.get("catalog") or catalog,
                    "simkl_object": simkl_obj,
                    "tmdb_id": item.get("tmdb_id"),
                    "tvdb_id": item.get("tvdb_id"),
                    "imdb_id": item.get("imdb_id"),
                    "needs_update": True,
                }
            )
        if not sync_items:
            return

        if media_type == "movie" or catalog == "movie":
            self.insert_simkl_movies(sync_items, force_meta=True)
        else:
            self.insert_simkl_shows(sync_items, force_meta=True)

    def _merge_sync_items_with_existing_rows(
        self,
        items: list[dict],
        *,
        table: str,
        catalog: str,
    ) -> list[dict]:
        """Preserve rich info/art in simkl_sync when ingesting thinner library rows."""
        if not items:
            return items

        from resources.lib.simkl.enrich import _merge_sync_item_rows

        merged: list[dict] = []
        for item in items:
            if not isinstance(item, dict) or item.get("simkl_id") is None:
                merged.append(item)
                continue
            sid = int(item["simkl_id"])
            if table in ("shows", "seasons", "episodes"):
                row = self.fetchone(
                    f"SELECT info, art FROM {table} WHERE simkl_id=? AND catalog=?",
                    (sid, catalog),
                )
            else:
                row = self.fetchone(
                    f"SELECT info, art FROM {table} WHERE simkl_id=?",
                    (sid,),
                )
            if not row:
                merged.append(item)
                continue
            info = row.get("info") if isinstance(row.get("info"), dict) else {}
            art = row.get("art") if isinstance(row.get("art"), dict) else {}
            base = {
                "simkl_id": sid,
                "catalog": item.get("catalog") or catalog,
                "simkl_object": {"info": dict(info), "art": dict(art)},
            }
            merged.append(_merge_sync_item_rows(base, item))
        return merged

    def _merge_browse_page_rows_into_db(self, catalog: str, items: list[dict], *, media_type: str) -> int:
        """Merge CDN browse payload into existing library rows (preserve watch state)."""
        if not items:
            return 0

        from resources.lib.meta.storage import slim_art_dict, slim_info_dict
        from resources.lib.modules.metadataHandler import MetadataHandler
        from resources.lib.simkl.enrich import _merge_sync_item_rows

        table = "movies" if media_type == "movie" else "shows"
        art_kind = "movie" if media_type == "movie" else ("anime" if catalog == "anime" else "tvshow")
        merged_count = 0

        for item in items:
            if not isinstance(item, dict) or item.get("simkl_id") is None:
                continue
            sid = int(item["simkl_id"])
            if media_type == "movie":
                row = self.fetchone(
                    """
                    SELECT simkl_id, info, art, watched, simkl_status, tmdb_id, tvdb_id, imdb_id
                    FROM movies
                    WHERE simkl_id=?
                    """,
                    (sid,),
                )
            else:
                row = self.fetchone(
                    """
                    SELECT simkl_id, info, art, watched_episodes, episode_count,
                           simkl_status, tmdb_id, tvdb_id, imdb_id
                    FROM shows
                    WHERE simkl_id=?
                    """,
                    (sid,),
                )
            if not row:
                continue

            info = row.get("info") if isinstance(row.get("info"), dict) else {}
            art = row.get("art") if isinstance(row.get("art"), dict) else {}
            base = {
                "simkl_id": sid,
                "catalog": catalog,
                "info": dict(info),
                "art": dict(art),
                "simkl_object": {"info": dict(info), "art": dict(art)},
            }
            merged = _merge_sync_item_rows(base, item)
            merged_info = slim_info_dict(MetadataHandler.simkl_info(merged) or {}, simkl=True) or {}
            merged_art = slim_art_dict(MetadataHandler.art(merged.get("simkl_object") or merged) or {}, art_kind) or {}

            if row.get("simkl_status"):
                merged_info["simkl_status"] = row["simkl_status"]
            # Show/season ticks are never persisted in the info blob — simkl.watch_state
            # stamps them at paint time from the episode rows.
            if media_type == "movie" and int(row.get("watched") or 0) > 0:
                merged_info["playcount"] = 1

            self.execute_sql(
                f"UPDATE {table} SET info=?, art=? WHERE simkl_id=?",
                (merged_info or None, merged_art or None, sid),
            )
            self.save_to_meta_table([merged], table, "simkl", "simkl_id")
            merged_count += 1

        return merged_count

    def insert_browse_page(self, catalog: str, items: list[dict]) -> None:
        """Seed simkl_sync from a browse page payload (Seren-style, no catalog_items)."""
        if not items:
            return
        from resources.lib.simkl.media_ref import partition_by_catalog

        movies, tv, anime = partition_by_catalog(items)
        from resources.lib.discover.catalog_store import upsert_sync_items_batched

        page_items = [dict(item, catalog=item.get("catalog") or catalog) for item in items if isinstance(item, dict)]
        if page_items:
            upsert_sync_items_batched(page_items, catalog_hint=catalog)
        if movies:
            self._merge_browse_page_rows_into_db(catalog, movies, media_type="movie")
        for group, cat in ((tv, "tv"), (anime, "anime")):
            if group:
                self._merge_browse_page_rows_into_db(cat, group, media_type="show")
        if movies:
            self.insert_simkl_movies(movies)
        for group in (tv, anime):
            if group:
                self.insert_simkl_shows(group)

    def insert_simkl_movies(self, movies, force_meta=False):
        if not movies:
            return

        if force_meta:
            to_insert = [i for i in movies if isinstance(i, dict) and i.get("simkl_id")]
        else:
            to_insert = self._filter_media_items_that_needs_updating(movies, "movies")

        if not to_insert:
            return

        to_insert = self._merge_sync_items_with_existing_rows(
            to_insert,
            table="movies",
            catalog="movie",
        )
        self._prepare_sync_inserts(to_insert)
        self._preserve_library_status_on_items(to_insert, "movies")
        g.log(f"Inserting Movies into sync database: {len(to_insert)}")
        from resources.lib.meta.storage import slim_art_dict, slim_info_dict

        get = MetadataHandler.get_simkl_info
        simkl_obj = MetadataHandler.simkl_object
        self.execute_sql(
            self.upsert_movie_query,
            (
                (
                    i.get("simkl_id"),
                    slim_info_dict(MetadataHandler.simkl_info(i) or {}, simkl=True) or None,
                    slim_art_dict(MetadataHandler.art(simkl_obj(i)) or {}, "movie") or None,
                    None,
                    get(i, "watched"),
                    g.validate_date(get(i, "aired")),
                    g.validate_date(get(i, "dateadded")),
                    get(i, "tmdb_id"),
                    get(i, "tvdb_id"),
                    get(i, "imdb_id"),
                    None,
                    self._create_args(i),
                    g.validate_date(get(i, "last_watched_at")),
                    get(i, "user_rating"),
                    self._library_status_from_item(i),
                )
                for i in to_insert
            ),
        )
        self.save_to_meta_table(to_insert, "movies", "simkl", "simkl_id")
        self._set_needs_update(movies, "movies")
        from resources.lib.database.sync_meta_cache import SyncMetaCache

        cache = SyncMetaCache()
        for item in to_insert:
            cache.set_row(
                "movie",
                {
                    "simkl_id": item.get("simkl_id"),
                    "info": slim_info_dict(MetadataHandler.simkl_info(item) or {}, simkl=True),
                    "art": slim_art_dict(MetadataHandler.art(simkl_obj(item)) or {}, "movie"),
                    "tmdb_id": get(item, "tmdb_id"),
                    "tvdb_id": get(item, "tvdb_id"),
                    "imdb_id": get(item, "imdb_id"),
                    "air_date": g.validate_date(get(item, "aired")),
                },
            )

    def insert_simkl_shows(self, shows, force_meta=False):
        if not shows:
            return
        tv_batch: list = []
        anime_batch: list = []
        for item in shows:
            if not isinstance(item, dict):
                continue
            info = MetadataHandler.simkl_info(item) or {}
            catalog = item.get("catalog") or info.get("catalog")
            if catalog == "anime":
                anime_batch.append(item)
            else:
                tv_batch.append(item)
        if tv_batch:
            self._insert_serial_shows(tv_batch, catalog="tv", force_meta=force_meta)
        if anime_batch:
            self._insert_serial_shows(anime_batch, catalog="anime", force_meta=force_meta)
            self._purge_movies_rows_for_anime_serial(anime_batch)

    def _purge_movies_rows_for_anime_serial(self, items: list) -> None:
        """Anime titles belong on shows (catalog=anime); drop legacy movies rows."""
        simkl_ids = [
            int(item["simkl_id"])
            for item in items
            if isinstance(item, dict) and item.get("simkl_id") is not None
        ]
        if not simkl_ids:
            return
        placeholders = ",".join("?" * len(simkl_ids))
        self.execute_sql(f"DELETE FROM movies WHERE simkl_id IN ({placeholders})", tuple(simkl_ids))

    def _insert_serial_shows(self, shows, *, catalog: str, force_meta=False):
        if not shows:
            return

        if force_meta:
            to_insert = [i for i in shows if isinstance(i, dict) and i.get("simkl_id")]
        else:
            from resources.lib.database.simkl_sync.serial_sync import serial_tables as _st_tables

            to_insert = self._filter_media_items_that_needs_updating(shows, _st_tables(catalog).show)

        if not to_insert:
            return

        from resources.lib.database.simkl_sync.serial_sync import serial_tables

        st = serial_tables(catalog)
        to_insert = self._merge_sync_items_with_existing_rows(
            to_insert,
            table=st.show,
            catalog=catalog,
        )
        self._prepare_sync_inserts(to_insert)
        self._preserve_library_status_on_items(to_insert, st.show)
        g.log(f"Inserting {catalog} shows into sync database: {len(to_insert)}", "debug")
        from resources.lib.meta.storage import slim_art_dict, slim_info_dict

        get = MetadataHandler.get_simkl_info
        simkl_obj = MetadataHandler.simkl_object
        art_kind = "anime" if catalog == "anime" else "tvshow"
        upsert_query = self.upsert_show_query

        def _insert_episode_count(item):
            info = MetadataHandler.simkl_info(item) or {}
            best = 0
            for key in ("total_episodes_count", "total_episodes", "episode_count"):
                val = info.get(key)
                if val is None:
                    continue
                try:
                    best = max(best, int(val))
                except (TypeError, ValueError):
                    continue
            return best if best > 0 else get(item, "episode_count")

        self.execute_sql(
            upsert_query,
            (
                (
                    i.get("simkl_id"),
                    slim_info_dict(MetadataHandler.simkl_info(i) or {}, simkl=True) or None,
                    slim_art_dict(MetadataHandler.art(simkl_obj(i)) or {}, art_kind)
                    or None,
                    None,
                    g.validate_date(get(i, "aired")),
                    g.validate_date(get(i, "dateadded")),
                    get(i, "tmdb_id"),
                    get(i, "tvdb_id"),
                    get(i, "imdb_id"),
                    self.simkl_api.meta_hash,
                    get(i, "season_count"),
                    _insert_episode_count(i),
                    self._create_args(i),
                    get(i, "is_airing"),
                    g.validate_date(get(i, "last_watched_at")),
                    get(i, "user_rating"),
                    self._library_status_from_item(i),
                    catalog,
                )
                for i in to_insert
            ),
        )
        self.save_to_meta_table(to_insert, st.show, "simkl", "simkl_id")
        self._set_needs_update(shows, st.show)
        from resources.lib.database.sync_meta_cache import SyncMetaCache

        cache = SyncMetaCache()
        for item in to_insert:
            info = MetadataHandler.simkl_info(item) or {}
            cache.set_row(
                "show",
                {
                    "simkl_id": item.get("simkl_id"),
                    "info": slim_info_dict(info, simkl=True),
                    "art": slim_art_dict(MetadataHandler.art(simkl_obj(item)) or {}, art_kind),
                    "tmdb_id": get(item, "tmdb_id"),
                    "tvdb_id": get(item, "tvdb_id"),
                    "imdb_id": get(item, "imdb_id"),
                    "air_date": g.validate_date(get(item, "aired")),
                    "is_airing": get(item, "is_airing"),
                },
            )

    def _migrate_episode_bookmark_simkl_id(self, old_id: int, new_id: int) -> None:
        """Re-key resume bookmarks when Simkl episode ids change after a re-mill."""
        old_id = int(old_id)
        new_id = int(new_id)
        if old_id == new_id:
            return

        old_bookmark = self.fetchone(
            "SELECT simkl_id FROM bookmarks WHERE simkl_id = ? AND type = 'episode'",
            (old_id,),
        )
        if not old_bookmark:
            return

        new_bookmark = self.fetchone(
            "SELECT simkl_id FROM bookmarks WHERE simkl_id = ? AND type = 'episode'",
            (new_id,),
        )
        if new_bookmark:
            # Stale milled/synthetic id bookmark; canonical Simkl id already has a row.
            self.execute_sql(
                "DELETE FROM bookmarks WHERE simkl_id = ? AND type = 'episode'",
                (old_id,),
            )
            return

        self.execute_sql(
            "UPDATE bookmarks SET simkl_id = ? WHERE simkl_id = ? AND type = 'episode'",
            (new_id, old_id),
        )

    def _serial_catalog_for_sync_item(self, item: dict) -> str:
        info = MetadataHandler.simkl_info(item) or {}
        catalog = item.get("catalog") or info.get("catalog")
        if catalog == "anime":
            return "anime"
        show_id = item.get("simkl_show_id")
        if show_id is not None:
            try:
                if self.show_catalog(int(show_id)) == "anime":
                    return "anime"
            except (TypeError, ValueError):
                pass
        return "tv"

    def insert_simkl_episodes(self, episodes):
        if not episodes:
            return
        tv_batch: list = []
        anime_batch: list = []
        for item in episodes:
            if not isinstance(item, dict):
                continue
            if self._serial_catalog_for_sync_item(item) == "anime":
                anime_batch.append(item)
            else:
                tv_batch.append(item)
        if tv_batch:
            self._insert_serial_episodes(tv_batch, catalog="tv")
        if anime_batch:
            self._insert_serial_episodes(anime_batch, catalog="anime")

    def _ensure_season_rows_for_episodes(self, episodes, *, catalog: str) -> None:
        """Insert missing season parent rows before episode upsert (composite FK)."""
        if not episodes:
            return
        get = MetadataHandler.get_simkl_info
        from resources.lib.simkl.ids import attach_tv_context

        needed: dict[tuple[int, int], str] = {}
        for item in episodes:
            if not isinstance(item, dict):
                continue
            show_id = item.get("simkl_show_id")
            season_num = item.get("season")
            if season_num is None:
                season_num = get(item, "season")
            if show_id is None or season_num is None:
                continue
            needed[(int(show_id), int(season_num))] = catalog

        if not needed:
            return

        missing: list[dict] = []
        for (show_id, season_num), row_catalog in needed.items():
            if self.fetchone(
                "SELECT 1 AS ok FROM seasons WHERE simkl_show_id = ? AND season = ? AND catalog = ?",
                (show_id, season_num, row_catalog),
            ):
                continue
            season_info = {
                "simkl_id": show_id,
                "mediatype": "season",
                "catalog": row_catalog,
                "season": season_num,
                "simkl_show_id": show_id,
            }
            attach_tv_context(season_info, show_id, season_num=season_num)
            missing.append(
                {
                    "simkl_show_id": show_id,
                    "season": season_num,
                    "simkl_object": {"info": season_info},
                }
            )
        if missing:
            self.insert_simkl_seasons(missing)

    def _insert_serial_episodes(self, episodes, *, catalog: str):
        if not episodes:
            return

        from resources.lib.database.simkl_sync.serial_sync import serial_tables

        st = serial_tables(catalog)
        to_insert = self._filter_media_items_that_needs_updating(episodes, st.episode)

        if not to_insert:
            return
        self._prepare_sync_inserts(to_insert)
        self._ensure_season_rows_for_episodes(to_insert, catalog=catalog)
        g.log(f"Inserting {catalog} episodes into sync database: {len(to_insert)}", "debug")
        get = MetadataHandler.get_simkl_info

        for item in to_insert:
            show_id = item.get("simkl_show_id")
            season = get(item, "season")
            ep_num = get(item, "episode")
            new_id = item.get("simkl_id")
            if show_id is None or season is None or ep_num is None or new_id is None:
                continue
            old_row = self.fetchone(
                f"""
                SELECT simkl_id
                FROM {st.episode}
                WHERE simkl_show_id = ?
                  AND season = ?
                  AND number = ?
                  AND catalog = ?
                """,
                (int(show_id), int(season), int(ep_num), catalog),
            )
            if not old_row:
                continue
            old_id = int(old_row["simkl_id"])
            if old_id != int(new_id):
                self._migrate_episode_bookmark_simkl_id(old_id, int(new_id))

        upsert = self.upsert_episode_query
        self.execute_sql(
            upsert,
            (
                (
                    i.get("simkl_id"),
                    i.get("simkl_show_id"),
                    get(i, "playcount"),
                    g.validate_date(get(i, "aired")),
                    g.validate_date(get(i, "dateadded")),
                    get(i, "season"),
                    get(i, "episode"),
                    get(i, "tmdb_id"),
                    get(i, "tvdb_id"),
                    get(i, "imdb_id"),
                    None,
                    None,
                    None,
                    self._create_args(i),
                    g.validate_date(get(i, "last_watched_at")),
                    get(i, "user_rating"),
                    self.simkl_api.meta_hash,
                    catalog,
                )
                for i in to_insert
            ),
        )
        self.save_to_meta_table(to_insert, st.episode, "simkl", "simkl_id")
        self._set_needs_update(episodes, st.episode)

    def insert_simkl_seasons(self, seasons):
        if not seasons:
            return
        tv_batch: list = []
        anime_batch: list = []
        for item in seasons:
            if not isinstance(item, dict):
                continue
            if self._serial_catalog_for_sync_item(item) == "anime":
                anime_batch.append(item)
            else:
                tv_batch.append(item)
        if tv_batch:
            self._insert_serial_seasons(tv_batch, catalog="tv")
        if anime_batch:
            self._insert_serial_seasons(anime_batch, catalog="anime")

    def _insert_serial_seasons(self, seasons, *, catalog: str):
        if not seasons:
            return

        from resources.lib.database.simkl_sync.serial_sync import serial_tables

        st = serial_tables(catalog)
        to_insert = self._filter_media_items_that_needs_updating(seasons, st.season)

        if not to_insert:
            return

        self._prepare_sync_inserts(to_insert)
        g.log(f"Inserting {catalog} seasons into sync database: {len(to_insert)}", "debug")
        get = MetadataHandler.get_simkl_info

        def _insert_episode_count(item):
            for candidate in (
                item.get("aired_episodes"),
                item.get("episode_count"),
                get(item, "aired_episodes"),
                get(item, "episode_count"),
            ):
                if candidate is None:
                    continue
                try:
                    count = int(candidate)
                except (TypeError, ValueError):
                    continue
                if count > 0:
                    return count
            return None

        upsert = self.upsert_season_query
        self.execute_sql(
            upsert,
            (
                (
                    i.get("simkl_show_id"),
                    None,
                    None,
                    None,
                    g.validate_date(get(i, "aired")),
                    g.validate_date(get(i, "dateadded")),
                    get(i, "tmdb_id"),
                    get(i, "tvdb_id"),
                    self.simkl_api.meta_hash,
                    _insert_episode_count(i),
                    get(i, "season"),
                    self._create_args(i),
                    g.validate_date(get(i, "last_watched_at")),
                    get(i, "user_rating"),
                    catalog,
                )
                for i in to_insert
            ),
        )
        from resources.lib.simkl.ids import season_meta_id

        meta_items = []
        for i in to_insert:
            show_id = i.get("simkl_show_id")
            season_num = get(i, "season")
            if show_id is None or season_num is None:
                continue
            meta_row = dict(i)
            meta_row["simkl_id"] = season_meta_id(int(show_id), int(season_num))
            meta_items.append(meta_row)
        self.save_to_meta_table(meta_items, st.season, "simkl", "simkl_id")
        self._set_needs_update(seasons, st.season)

    def _mill_if_needed(self, list_to_update, queue_wrapper=None, mill_episodes=True):
        if queue_wrapper is None:
            queue_wrapper = self._queue_mill_tasks

        ids_to_mill_check = ",".join(str(i.get("simkl_show_id", i.get("simkl_id"))) for i in list_to_update)
        now = self._get_aired_cutoff()

        from resources.lib.simkl.ids import season_meta_id_sql

        se_meta = season_meta_id_sql("se")
        query = f"""
            SELECT s.simkl_id, s.needs_milling, s.season_count, agg.meta_count, agg.tot_season_count, agg.tot_meta_count
            FROM shows AS s
                     LEFT JOIN(SELECT s.simkl_id,
                                      sum(CASE
                                              WHEN se.simkl_show_id IS NOT NULL
                                                  AND se.season != 0 AND Datetime(se.air_date) < Datetime('{now}')
                                                  THEN 1
                                              ELSE 0
                                          END)           AS season_count,
                                      sum(CASE
                                              WHEN sm.id IS NOT NULL
                                                  AND se.season != 0
                                                  AND Datetime(se.air_date) < Datetime('{now}')
                                                  THEN 1
                                              ELSE 0
                                          END)           AS meta_count,
                                      count(se.season) AS tot_season_count,
                                      count(sm.id)       AS tot_meta_count
                               FROM shows AS s
                                        INNER JOIN seasons AS se
                                                   ON s.simkl_id = se.simkl_show_id
                                        LEFT JOIN seasons_meta AS sm
                                                  ON sm.id = {se_meta}
                                                      AND sm.type = 'simkl'
                                                      AND sm.meta_hash = '{self.simkl_api.meta_hash}'
                               WHERE s.simkl_id IN ({ids_to_mill_check})
                               GROUP BY s.simkl_id) AS agg
                              ON s.simkl_id = agg.simkl_id
            WHERE s.simkl_id IN ({ids_to_mill_check})
              AND (s.needs_milling
                OR (agg.season_count IS NULL OR agg.season_count != s.season_count)
                OR (agg.meta_count = 0 OR agg.meta_count != s.season_count)
                OR agg.tot_season_count != agg.tot_meta_count)
            """
        needs_milling = self.fetchall(query)
        if needs_milling is not None:
            needs_milling = {x.get('simkl_id') for x in needs_milling}
        else:
            needs_milling = set()

        if mill_episodes:
            query = f"""
                SELECT s.simkl_id,
                       s.episode_count,
                       agg.episode_count,
                       agg.meta_count,
                       agg.tot_episode_count,
                       agg.tot_meta_count
                FROM shows AS s
                         LEFT JOIN(SELECT s.simkl_id,
                                          sum(CASE
                                                  WHEN e.simkl_id IS NOT NULL
                                                      AND e.season != 0
                                                      AND Datetime(e.air_date) < Datetime('{now}')
                                                      THEN 1
                                              END)          AS episode_count,
                                          sum(CASE
                                                  WHEN em.id IS NOT NULL
                                                      AND e.season != 0
                                                      AND Datetime(e.air_date) < Datetime('{now}')
                                                      THEN 1
                                              END)          AS meta_count,
                                          count(e.simkl_id) AS tot_episode_count,
                                          count(em.id)      AS tot_meta_count
                                   FROM shows
                                            AS s
                                            INNER JOIn episodes AS e
                                                       ON s.simkl_id = e.simkl_show_id
                                            LEFT JOIN episodes_meta AS em
                                                      ON em.id = e.simkl_id
                                                          AND em.type = 'simkl'
                                                          AND em.meta_hash = '{self.simkl_api.meta_hash}'
                                   WHERE s.simkl_id IN ({ids_to_mill_check})
                                   GROUP BY s.simkl_id) AS agg ON s.simkl_id = agg.simkl_id
                WHERE s.simkl_id IN ({ids_to_mill_check})
                  AND ((agg.episode_count IS NULL OR agg.episode_count != s.episode_count)
                    OR (agg.meta_count = 0 OR agg.meta_count != s.episode_count)
                    OR agg.tot_episode_count != agg.tot_meta_count)
                """
            episodes_needs_milling = self.fetchall(query)
            if episodes_needs_milling is not None:
                needs_milling.update({x.get('simkl_id') for x in episodes_needs_milling})

            missing_episodes = self.fetchall(
                f"""
                SELECT s.simkl_id
                FROM shows AS s
                WHERE s.simkl_id IN ({ids_to_mill_check})
                  AND EXISTS (SELECT 1 FROM seasons AS se WHERE se.simkl_show_id = s.simkl_id)
                  AND NOT EXISTS (SELECT 1 FROM episodes AS e WHERE e.simkl_show_id = s.simkl_id)
                """
            )
            if missing_episodes:
                needs_milling.update({x.get("simkl_id") for x in missing_episodes})

            missing_specials = self.fetchall(
                f"""
                SELECT s.simkl_id
                FROM shows AS s
                WHERE s.simkl_id IN ({ids_to_mill_check})
                  AND EXISTS (SELECT 1 FROM seasons AS se WHERE se.simkl_show_id = s.simkl_id)
                  AND (
                        NOT EXISTS (
                            SELECT 1 FROM seasons AS se
                            WHERE se.simkl_show_id = s.simkl_id AND se.season = 0
                        )
                        OR EXISTS (
                            SELECT 1 FROM seasons AS se
                            WHERE se.simkl_show_id = s.simkl_id
                              AND se.season = 0
                              AND COALESCE(se.episode_count, 0) > 0
                              AND NOT EXISTS (
                                    SELECT 1 FROM episodes AS e
                                    WHERE e.simkl_show_id = s.simkl_id AND e.season = 0
                              )
                        )
                  )
                """
            )
            if missing_specials:
                from resources.lib.database.simkl_sync.milling import count_special_episodes

                for row in missing_specials:
                    show_id = row.get("simkl_id")
                    if show_id:
                        catalog = self._infer_show_catalog(show_id)
                        slug = self._meta_slug(show_id, "shows")
                        if count_special_episodes(int(show_id), catalog, slug=slug) > 0:
                            needs_milling.add(show_id)

        show_milling_count = len(needs_milling)
        if show_milling_count > 0:
            g.log(f"{show_milling_count} items require season milling", "debug")
        else:
            return

        self.mill_seasons(
            [i for i in list_to_update if i.get("simkl_show_id", i.get("simkl_id")) in needs_milling],
            queue_wrapper,
            mill_episodes,
        )

    def force_mill_shows(
        self,
        shows,
        mill_episodes=True,
        *,
        skip_provider_episode_updates=False,
        defer_episode_format: bool = False,
        mill_season_filter: set[int] | frozenset[int] | None = None,
        catalog: str | None = None,
    ):
        """Parallel Simkl catalogue pull — skips needs_milling gate and show meta enrichment."""
        if not shows:
            return
        if isinstance(shows, dict):
            shows = [shows]
        show_ids = sorted(
            {
                int(show_id)
                for show in shows
                if (show_id := self._ref_show_id(show) or show.get("simkl_id")) is not None
            }
        )
        if not show_ids:
            return
        if catalog is None:
            catalog = self.show_catalog(show_ids[0])
        catalog = catalog or "tv"
        from resources.lib.database.simkl_sync.serial_sync import serial_profile_scope, serial_tables

        st = serial_tables(catalog)
        predicate = ",".join(str(show_id) for show_id in show_ids)
        rows = self.fetchall(
            f"""
            SELECT s.simkl_id, m.value AS simkl_object, s.tmdb_id, s.tvdb_id
            FROM {st.show} AS s
                     LEFT JOIN {st.show_meta} AS m ON m.id = s.simkl_id AND m.type = 'simkl'
            WHERE s.simkl_id IN ({predicate})
            """
        )
        if not rows:
            rows = [{"simkl_id": show_id, "catalog": catalog} for show_id in show_ids]
        else:
            for row in rows:
                row["catalog"] = catalog
        g.log(f"Parallel force-mill ({catalog}): {len(rows)} show(s)", "debug")
        with serial_profile_scope(self, catalog):
            self.insert_simkl_shows(rows)
            self.mill_seasons(
                rows,
                self._queue_mill_tasks,
                mill_episodes=mill_episodes,
                skip_provider_episode_updates=skip_provider_episode_updates,
                defer_episode_format=defer_episode_format,
                mill_season_filter=mill_season_filter,
            )

    def mill_seasons(
        self,
        show_collection,
        queue_wrapper,
        mill_episodes=False,
        skip_provider_episode_updates=False,
        defer_episode_format: bool = False,
        mill_season_filter: set[int] | frozenset[int] | None = None,
    ):
        with SyncLock(
            f"mill_seasons_episodes_{mill_episodes}",
            {show.get("simkl_show_id", show.get("simkl_id")) for show in show_collection},
        ) as sync_lock:
            # Everything we are milling may already be being milled in another process/thread
            # we need to check if there are any running IDs first.  The sync_lock wont exit until
            # the other process/thread is done with its milling giving good results.
            if len(sync_lock.running_ids) > 0:
                get = MetadataHandler.get_simkl_info
                simkl_info = MetadataHandler.simkl_info

                queue_wrapper(
                    self._pull_show_seasons,
                    [(i, mill_episodes, mill_season_filter) for i in sync_lock.running_ids],
                )
                results = self.mill_task_queue.wait_completion()

                seasons = []
                episodes = []

                season_ids = {}
                episode_ids = {}

                for show in show_collection:
                    show_id = self._ref_show_id(show)
                    if show_id is None:
                        continue
                    self._ensure_show_ref_keys(show, show_id)
                    show_info = simkl_info(show)
                    show_catalog = (
                        show.get("catalog")
                        or show_info.get("catalog")
                        or self._infer_show_catalog(show_id)
                    )
                    extended_seasons = {get(x, "season"): x for x in get(show, "seasons", [])}
                    # We make a dict here to ensure that the season numbers are unique due to a few bad simkl_meta records.
                    milled_seasons = results.get(show.get("simkl_id"), [])
                    for s_num, season in {
                        season.get("season", get(season, "season")): season for season in milled_seasons
                    }.items():
                        simkl_info(season).update({"simkl_show_id": get(show, "simkl_id")})
                        simkl_info(season).update({"tmdb_show_id": get(show, "tmdb_id")})
                        simkl_info(season).update({"tvdb_show_id": get(show, "tvdb_id")})
                        if show_catalog in ("movie", "tv", "anime"):
                            simkl_info(season).setdefault("catalog", show_catalog)

                        season.update({"simkl_show_id": show.get("simkl_id")})
                        season.update({"tmdb_show_id": show.get("tmdb_id")})
                        season.update({"tvdb_show_id": show.get("tvdb_id")})
                        if show_catalog in ("movie", "tv", "anime"):
                            season.setdefault("catalog", show_catalog)

                        simkl_info(season).update({"dateadded": get(show, "dateadded")})
                        simkl_info(season).update({"tvshowtitle": get(show, "title")})

                        if s_num > 0:
                            show.update(
                                {
                                    "season_count": show.get("season_count", 0)
                                    + (1 if get(season, "aired_episodes", 0) > 0 else 0)
                                }
                            )
                            show.update(
                                {'episode_count': show.get("episode_count", 0) + get(season, "aired_episodes", 0)}
                            )

                        extended_season = extended_seasons.get(s_num)
                        if extended_season:
                            tools.smart_merge_dictionary(season, extended_season, keep_original=True)

                        seasons.append(season)
                        if get(show, "simkl_id") not in season_ids:
                            season_ids[get(show, "simkl_id")] = []

                        season_ids[get(show, "simkl_id")].append(int(s_num))

                        extended_episodes = {get(x, "episode"): x for x in get(extended_season, "episodes", [])}
                        season_episodes = season.get("episodes") or get(season, "episodes") or []
                        if (
                            mill_season_filter is not None
                            and s_num is not None
                            and int(s_num) not in mill_season_filter
                        ):
                            season_episodes = []
                        for episode in season_episodes:
                            e_num = episode.get("episode", get(episode, "episode"))
                            simkl_info(episode).update({"simkl_show_id": get(show, "simkl_id")})
                            simkl_info(episode).update({"tmdb_show_id": get(show, "tmdb_id")})
                            simkl_info(episode).update({"tvdb_show_id": get(show, "tvdb_id")})
                            simkl_info(episode).update({"season": s_num})
                            from resources.lib.simkl.field_map import inherit_show_fields

                            inherit_show_fields(simkl_info(episode), show_info)

                            episode.update({"simkl_show_id": show.get("simkl_id")})
                            episode.update({"tmdb_show_id": show.get("tmdb_id")})
                            episode.update({"tvdb_show_id": show.get("tvdb_id")})
                            simkl_info(episode).update({"season": s_num})
                            if show_catalog in ("movie", "tv", "anime"):
                                episode.setdefault("catalog", show_catalog)

                            simkl_info(episode).update({"tvshowtitle": get(show, "title")})

                            if extended_episode := extended_episodes.get(e_num):
                                tools.smart_merge_dictionary(episode, extended_episode, keep_original=True)

                            episodes.append(episode)
                            if get(show, "simkl_id") not in episode_ids:
                                episode_ids[get(show, "simkl_id")] = []

                            episode_ids[get(show, "simkl_id")].append(get(episode, "simkl_id"))

                self.insert_simkl_seasons(seasons)
                self.insert_simkl_episodes(episodes)
                if mill_episodes and episodes and not defer_episode_format:
                    episode_refs = [{"simkl_id": get(ep, "simkl_id")} for ep in episodes if get(ep, "simkl_id")]
                    if skip_provider_episode_updates:
                        self._format_episodes(episode_refs)
                    else:
                        self._update_episodes(episode_refs)
                        self._format_episodes(episode_refs)

                if mill_episodes and mill_season_filter is None:
                    self.execute_sql(
                        [
                            f"""
                            DELETE FROM episodes
                            WHERE simkl_show_id = {simkl_id} AND simkl_id NOT IN ({','.join(map(str, episode))})
                            """
                            for simkl_id, episode in episode_ids.items()
                            if episode
                        ]
                    )

                self.execute_sql(
                    [
                        f"""
                        DELETE FROM seasons
                        WHERE simkl_show_id = {simkl_id} AND season NOT IN ({','.join(map(str, season))})
                        """
                        for simkl_id, season in season_ids.items()
                    ]
                )

                self.execute_sql(
                    "UPDATE shows SET episode_count=?, season_count=? WHERE simkl_id=? ",
                    (
                        (i.get("episode_count", 0), i.get("season_count", 0), i["simkl_id"])
                        for i in show_collection
                        if i["simkl_id"] in sync_lock.running_ids
                    ),
                )

                self.update_shows_statistics({"simkl_id": i} for i in sync_lock.running_ids)

                if mill_episodes:
                    from resources.lib.simkl.ids import season_meta_id

                    stat_rows = []
                    for season_row in seasons:
                        show_id = season_row.get("simkl_show_id") or get(season_row, "simkl_show_id")
                        season_num = season_row.get("season") or get(season_row, "season")
                        if show_id is not None and season_num is not None:
                            stat_rows.append(
                                {
                                    "simkl_id": season_meta_id(int(show_id), int(season_num)),
                                }
                            )
                    if stat_rows:
                        self.update_season_statistics(stat_rows)

                self.execute_sql(
                    f"UPDATE shows SET needs_milling=0 WHERE simkl_id IN ({','.join(map(str, sync_lock.running_ids))})"
                )

    def _resolve_sync_simkl_id(self, item: dict):
        simkl_id = item.get("simkl_id")
        if simkl_id is not None:
            return int(simkl_id)
        ids = item.get("ids") or {}
        simkl_id = ids.get("simkl") or ids.get("simkl_id")
        return int(simkl_id) if simkl_id is not None else None

    def _filter_media_items_that_needs_updating(self, requested, media_type):
        if not requested:
            return requested

        requested = [i for i in requested if isinstance(i, dict)]
        if not requested:
            return []

        get = MetadataHandler.get_simkl_info

        if media_type == "seasons":
            from resources.lib.simkl.ids import SEASON_ID_FACTOR

            resolved_seasons = []
            for item in requested:
                show_id = item.get("simkl_show_id")
                season_num = item.get("season")
                if season_num is None:
                    season_num = get(item, "season")
                if show_id is None or season_num is None:
                    continue
                resolved_seasons.append((item, int(show_id), int(season_num)))

            if not resolved_seasons:
                return []

            query_predicate = [
                f"({show_id}, {season_num}, {show_id * SEASON_ID_FACTOR + season_num}, "
                f"'{self.simkl_api.meta_hash}', '{get(item, 'dateadded')}')"
                for item, show_id, season_num in resolved_seasons
            ]
            query = f"""
            WITH requested(simkl_show_id, season, meta_id, meta_hash, updated_at) AS (VALUES {','.join(query_predicate)})
            SELECT r.simkl_show_id AS show_id, r.season AS season
            FROM requested AS r
            LEFT JOIN seasons AS db
                      ON db.simkl_show_id = r.simkl_show_id AND db.season = r.season
            LEFT JOIN seasons_meta AS m
                      ON m.id = r.meta_id AND m.type = 'simkl'
            WHERE db.simkl_show_id IS NULL
                  OR m.value IS NULL
                  OR m.meta_hash != r.meta_hash
                  OR Datetime(db.last_updated) < Datetime(r.updated_at)
            """
            result_pairs = {(r["show_id"], r["season"]) for r in self.fetchall(query)}
            nested_key = media_type.rstrip("s")

            def _season_record(item):
                nested = item.get(nested_key)
                if isinstance(nested, dict):
                    return nested
                return item

            filtered = [
                _season_record(item)
                for item, show_id, season_num in resolved_seasons
                if (show_id, season_num) in result_pairs
            ]

            return filtered

        resolved = []
        for item in requested:
            simkl_id = self._resolve_sync_simkl_id(item)
            if simkl_id is not None:
                resolved.append((item, simkl_id))

        if not resolved:
            return []

        query_predicate = [
            f"({simkl_id}, '{self.simkl_api.meta_hash}', '{get(item, 'dateadded')}')"
            for item, simkl_id in resolved
        ]

        query = f"""
            WITH requested(simkl_id, meta_hash, updated_at) AS (VALUES {','.join(query_predicate)})
            SELECT r.simkl_id AS simkl_id
            FROM requested AS r
            LEFT JOIN {media_type} AS db
                      ON r.simkl_id == db.simkl_id
            LEFT JOIN {media_type}_meta AS m
                      ON db.simkl_id == id AND type = 'simkl'
            WHERE db.simkl_id IS NULL
                  OR m.value IS NULL
                  OR m.meta_hash != r.meta_hash
                  OR Datetime(db.last_updated) < Datetime(r.updated_at)
            """

        result = {r["simkl_id"] for r in self.fetchall(query)}

        nested_key = media_type.rstrip("s")

        def _requested_record(item):
            nested = item.get(nested_key)
            if isinstance(nested, dict):
                return nested
            return item

        return [_requested_record(item) for item, simkl_id in resolved if simkl_id in result]

    def _pull_show_seasons(self, show_id, mill_episodes, mill_season_filter=None):
        from resources.lib.database.simkl_sync.milling import pull_show_seasons
        from resources.lib.simkl.catalog import is_anime_movie_info

        row = self.fetchone("SELECT info FROM shows WHERE simkl_id = ?", (int(show_id),))
        anime_movie = bool(row and is_anime_movie_info(row.get("info")))
        if anime_movie and not mill_episodes:
            g.log(f"Skipping season mill for anime movie show_id={show_id}", "debug")
            return {show_id: []}

        catalog = self._infer_show_catalog(show_id)
        slug = self._meta_slug(show_id, "shows")
        return {
            show_id: pull_show_seasons(
                int(show_id),
                catalog,
                mill_episodes,
                slug=slug,
                mill_season_filter=mill_season_filter,
            )
        }

    def _catalog_from_show_row(self, row) -> str:
        if not row:
            return "tv"
        for info in (
            (row.get("simkl_object") or {}).get("info") or {},
            row.get("show_info") or {},
        ):
            if not isinstance(info, dict):
                continue
            ids = info.get("ids") or {}
            if ids.get("mal") or info.get("mal_id"):
                return "anime"
            if info.get("catalog") == "anime" or info.get("type") == "anime":
                return "anime"
        return "tv"

    def _catalog_from_catalog_items(self, show_id: int) -> str | None:
        """Browse/search stores the list catalog on catalog_items; trust it over sparse show rows."""
        from resources.lib.database.session import simkl_database_rebuilding
        from resources.lib.discover.catalog_store import ensure_catalog_tables

        if simkl_database_rebuilding():
            return None
        try:
            ensure_catalog_tables(self)
            rows = self.fetchall(
                """
                SELECT catalog FROM catalog_items
                WHERE simkl_id = ? AND catalog IN ('tv', 'anime')
                """,
                (int(show_id),),
            )
        except Exception as exc:
            if "no such table" in str(exc).lower():
                return None
            raise
        if not rows:
            return None
        catalogs = {str(row.get("catalog") or "") for row in rows}
        chosen = None
        shows_catalog = None
        if "tv" in catalogs and "anime" in catalogs:
            show_row = self.fetchone("SELECT catalog FROM shows WHERE simkl_id = ?", (int(show_id),))
            shows_catalog = (show_row.get("catalog") or "").strip().lower() if show_row else ""
            if shows_catalog in ("tv", "anime"):
                chosen = shows_catalog
        if chosen is None and "anime" in catalogs:
            chosen = "anime"
        elif chosen is None and "tv" in catalogs:
            chosen = "tv"
        return chosen

    def _anime_tvdb_menu_seasons(self, show_id: int) -> set[int]:
        from resources.lib.database.simkl_sync.milling import fetch_raw_show_episodes
        from resources.lib.simkl.field_map import anime_menu_season

        slug = self._meta_slug(show_id, "shows")
        raw_episodes = fetch_raw_show_episodes(int(show_id), "anime", slug=slug)
        return {anime_menu_season(ep) for ep in raw_episodes if isinstance(ep, dict)}

    def _anime_season_tree_outdated(self, show_id: int) -> bool:
        """True when local season folders don't match TVDB-menu buckets from /anime/episodes."""
        if self.show_catalog(int(show_id)) != "anime":
            return False
        expected = self._anime_tvdb_menu_seasons(int(show_id))
        if not expected:
            return False
        from resources.lib.database.simkl_sync.serial_sync import catalog_filter_sql, serial_profile_scope

        with serial_profile_scope(self, "anime"):
            season_table = self._st().season
            cat_sql, cat_params = catalog_filter_sql(self._st())
            rows = self.fetchall(
                f"SELECT season FROM {season_table} WHERE simkl_show_id = ?{cat_sql}",
                (int(show_id),) + cat_params,
            )
        local = {int(row["season"]) for row in rows or [] if row.get("season") is not None}
        return local != expected

    def _infer_show_catalog(self, show_id):
        if show_id is None:
            return "tv"
        sid = int(show_id)
        from_items = self._catalog_from_catalog_items(sid)
        if from_items:
            return from_items
        row = self.fetchone(
            """
            SELECT s.catalog AS row_catalog, m.value AS simkl_object, s.info AS show_info
            FROM shows AS s
            LEFT JOIN shows_meta AS m ON m.id = s.simkl_id AND m.type = 'simkl'
            WHERE s.simkl_id = ?
            """,
            (sid,),
        )
        if row:
            row_cat = (row.get("row_catalog") or "").strip().lower()
            if row_cat in ("tv", "anime"):
                return row_cat
            return self._catalog_from_show_row(row)
        return "tv"

    def _show_ids_for_catalog(self, catalog: str | None) -> list[int] | None:
        """Return show simkl_ids for a catalog (tv/anime), cached on the session DB singleton."""
        if not catalog:
            return None
        cache = getattr(self, "_show_ids_by_catalog", None)
        if isinstance(cache, dict) and catalog in cache:
            return cache[catalog]
        rows = self.fetchall(
            "SELECT simkl_id FROM shows WHERE catalog = ?",
            (catalog,),
        )
        ids = [int(row["simkl_id"]) for row in rows or [] if row.get("simkl_id") is not None]
        cache = getattr(self, "_show_ids_by_catalog", None)
        if not isinstance(cache, dict):
            cache = {}
        cache[catalog] = ids
        self._show_ids_by_catalog = cache
        return ids

    @staticmethod
    def _create_args(item):
        from resources.lib.simkl.ids import serialize_action_args

        return serialize_action_args(item)

    def _queue_mill_tasks(self, func, args):
        for arg in args:
            self.mill_task_queue.put(func, *arg)

    @staticmethod
    def requires_update(new_date, old_date):
        parsed_new = tools.parse_datetime(new_date, False) if new_date else None
        parsed_old = tools.parse_datetime(old_date, False) if old_date else None
        if parsed_new is None:
            return False
        if parsed_old is None:
            return True
        return parsed_new > parsed_old

    @staticmethod
    def wrap_in_simkl_object(items):
        for item in items:
            if item.get("show") is not None:
                info = item["show"].pop("info")
                item["show"].update({"simkl_id": info.get("simkl_id")})
                item["show"].update({"simkl_object": {"info": info}})
            if item.get("episode") is not None:
                info = item["episode"].pop("info")
                item["episode"].update({"simkl_id": info.get("simkl_id")})
                item["episode"].update({"tvdb_id": info.get("tvdb_id")})
                item["episode"].update({"tmdb_id": info.get("tmdb_id")})
                item["episode"].update({"simkl_object": {"info": info}})
        return items

    def _meta_slug(self, simkl_id, media_type):
        from resources.lib.simkl.ids import slug_from_info

        row = self.fetchone(
            f"""
            SELECT value FROM {media_type}_meta
            WHERE id = ? AND type = 'simkl'
            """,
            (int(simkl_id),),
        )
        if row and row.get("value"):
            obj = row["value"]
            if isinstance(obj, dict):
                slug = slug_from_info(obj.get("info") or obj)
                if slug:
                    return slug
        info_row = self.fetchone(f"SELECT info FROM {media_type} WHERE simkl_id = ?", (int(simkl_id),))
        if info_row and info_row.get("info"):
            return slug_from_info(info_row["info"])
        return None

    def _get_single_meta(self, simkl_id, media_type):
        from resources.lib.simkl.ids import movie_api_path, show_api_path

        if media_type == "shows":
            catalog = "tv"
            show_catalog = getattr(self, "show_catalog", None)
            if callable(show_catalog):
                catalog = show_catalog(int(simkl_id)) or "tv"
            if catalog == "anime":
                from resources.lib.simkl.ids import anime_api_path

                api_url = anime_api_path(int(simkl_id))
            else:
                api_url = show_api_path(int(simkl_id))
        elif media_type == "movies":
            api_url = movie_api_path(int(simkl_id))
        else:
            api_url = f"/{media_type}/{simkl_id}"
        return self._update_single_meta(
            api_url,
            self.fetchone(
                f"""
                SELECT id AS simkl_id, value AS simkl_object
                FROM {media_type}_meta
                WHERE id = ? AND type = 'simkl'
                """,
                (int(simkl_id),),
            ),
            media_type,
        )

    def _update_single_meta(self, api_url, item, media_type):
        from resources.lib.simkl.api_normalize import api_detail_to_sync_dict

        simkl_object = MetadataHandler.simkl_object
        if item is None:
            item = {}
        if simkl_object(item) is None or simkl_object(item) == {}:
            catalog = {"shows": "tv", "movies": "movie"}.get(media_type, media_type)
            if str(api_url).startswith("/anime/"):
                catalog = "anime"
            new_object = self.simkl_api.get_catalog_json(api_url)
            if not new_object:
                g.log(f"Simkl meta fetch failed: {api_url}", "warning")
                return item

            sync_item = api_detail_to_sync_dict(new_object, catalog)
            if not sync_item:
                g.log(f"Simkl meta could not be normalized: {api_url}", "warning")
                return item

            if media_type == "movies":
                self.insert_simkl_movies([sync_item])
            elif media_type == "shows":
                self.insert_simkl_shows([sync_item])
            elif media_type == "seasons":
                self.insert_simkl_seasons([sync_item])
            elif media_type == "episodes":
                self.insert_simkl_episodes([sync_item])

            item["simkl_id"] = sync_item.get("simkl_id")
            item["simkl_object"] = sync_item.get("simkl_object", {})
        return item

    def _extract_browse_page(self, url, media_type, **params):
        result = []

        hide_watched = params.get("hide_watched", self.hide_watched)
        hide_unaired = params.get("hide_unaired", self.hide_unaired)
        get = MetadataHandler.get_simkl_info
        page_number = params.pop("page", 1)
        params.pop("pull_all", None)
        params.pop("ignore_cache", None)
        no_paging = params.pop("no_paging", False)

        if url.startswith("search/"):
            query = params.get("query") or params.get("q")
            if not query:
                g.log(f"Simkl search missing query for {url}", "warning")
                return []
            params.pop("fields", None)
            params.pop("field", None)
            params.pop("extended", None)
            from resources.lib.simkl.search import search_page

            return search_page(
                url,
                media_type,
                page_number,
                self.page_limit,
                query,
            )

        g.log(f"Unsupported legacy browse URL (use Discover menus): {url}", "warning")
        return []

    @staticmethod
    def _ref_show_id(item: dict) -> int | None:
        """Resolve Simkl show id from sync rows, bare refs, or nested simkl_object."""
        if not isinstance(item, dict):
            return None
        for key in ("simkl_show_id", "simkl_id"):
            value = item.get(key)
            if value is not None:
                return int(value)
        value = MetadataHandler.get_simkl_info(item, "simkl_id")
        return int(value) if value is not None else None

    @staticmethod
    def _ensure_show_ref_keys(show: dict, show_id: int) -> None:
        show.setdefault("simkl_id", show_id)
        show.setdefault("simkl_show_id", show_id)
        simkl_object = show.setdefault("simkl_object", {})
        info = simkl_object.setdefault("info", {})
        info.setdefault("simkl_id", show_id)

    @staticmethod
    def _entry_show_simkl_id(entry: dict) -> int | None:
        if not isinstance(entry, dict):
            return None
        for key in ("show", "anime"):
            blob = entry.get(key)
            if isinstance(blob, dict):
                simkl_id = (blob.get("ids") or {}).get("simkl")
                if simkl_id is not None:
                    return int(simkl_id)
        if entry.get("ids", {}).get("simkl") is not None:
            return int(entry["ids"]["simkl"])
        return None

    @staticmethod
    def _episode_marked_watched(episode: dict, entry: dict | None = None) -> bool:
        if not isinstance(episode, dict):
            return False
        if episode.get("watched") in (False, 0, "false", "False"):
            return False
        if episode.get("watched") in (True, 1, "true", "True"):
            return True
        if episode.get("watched_at") or episode.get("last_watched_at"):
            return True
        return False

    def _entry_has_per_episode_watch_rows(self, entry: dict) -> bool:
        """True when Simkl returned explicit per-episode watch rows (not count-only)."""
        if not isinstance(entry, dict):
            return False
        for season in entry.get("seasons") or []:
            if not isinstance(season, dict):
                continue
            for episode in season.get("episodes") or []:
                if self._episode_marked_watched(episode, entry):
                    return True
        return False

    def _entry_has_full_episode_watch_detail(self, entry: dict) -> bool:
        """True when Simkl returned episode rows suitable for watched/unwatched reconciliation."""
        if not isinstance(entry, dict):
            return False
        for season in entry.get("seasons") or []:
            if isinstance(season, dict) and season.get("episodes"):
                return True
        return False

    @staticmethod
    def _entry_has_explicit_episode_watch_fields(entry: dict) -> bool:
        """True when episodes include explicit watched booleans (POST /sync/watched style)."""
        if not isinstance(entry, dict):
            return False
        for season in entry.get("seasons") or []:
            if not isinstance(season, dict):
                continue
            for episode in season.get("episodes") or []:
                if isinstance(episode, dict) and "watched" in episode:
                    return True
        return False

    def _resolve_anime_watch_episode_coords(
        self,
        show_id: int,
        episode: dict,
        season_num: int,
        episode_num: int,
        catalog: str,
        anime_raw_cache: dict[int, list[dict]],
        anime_slug_cache: dict[int, str | None],
    ) -> tuple[int, int]:
        if catalog != "anime":
            return season_num, episode_num

        from resources.lib.database.simkl_sync.milling import fetch_raw_show_episodes
        from resources.lib.simkl.field_map import resolve_anime_watch_stub_coords

        if show_id not in anime_raw_cache:
            anime_slug_cache[show_id] = self._meta_slug(show_id, "shows")
            anime_raw_cache[show_id] = fetch_raw_show_episodes(
                show_id, "anime", slug=anime_slug_cache[show_id]
            )

        menu_season, menu_episode = resolve_anime_watch_stub_coords(
            show_id,
            episode,
            season_num,
            episode_num,
            slug=anime_slug_cache.get(show_id),
            raw_episodes=anime_raw_cache.get(show_id),
        )
        if menu_episode is None:
            menu_episode = episode_num
        return int(menu_season), int(menu_episode)

    def _resolve_episode_watch_coords_for_db(
        self,
        show_id: int,
        episode: dict,
        season_num: int,
        episode_num: int,
        catalog: str,
        anime_raw_cache: dict[int, list[dict]],
        anime_slug_cache: dict[int, str | None],
        episode_index: dict | None = None,
    ) -> tuple[int, int]:
        """Map Simkl watch payload coords onto local episode rows (anime + TV).

        ``episode_index`` caches each show's episode rows across calls (one query per show).
        """
        by_simkl_id, coords = self._show_episode_index(int(show_id), episode_index)
        candidates: list[tuple[int, int]] = []
        if catalog == "anime":
            resolved = self._resolve_anime_watch_episode_coords(
                show_id,
                episode,
                int(season_num),
                int(episode_num),
                catalog,
                anime_raw_cache,
                anime_slug_cache,
            )
            candidates.append(resolved)
        candidates.append((int(season_num), int(episode_num)))

        ep_ids = episode.get("ids") or {}
        ep_simkl = ep_ids.get("simkl_id") or ep_ids.get("simkl")
        if ep_simkl is not None:
            row_coords = by_simkl_id.get(int(ep_simkl))
            if row_coords:
                candidates.insert(0, row_coords)

        for season, number in candidates:
            if (int(season), int(number)) in coords:
                return int(season), int(number)
        return candidates[0]

    def _show_episode_index(
        self, show_id: int, episode_index: dict | None
    ) -> tuple[dict[int, tuple[int, int]], set[tuple[int, int]]]:
        """({episode simkl_id: (season, number)}, {(season, number)}) for one show's episode rows."""
        if episode_index is not None and show_id in episode_index:
            return episode_index[show_id]
        by_simkl_id: dict[int, tuple[int, int]] = {}
        coords: set[tuple[int, int]] = set()
        rows = self.fetchall(
            "SELECT simkl_id, season, number FROM episodes WHERE simkl_show_id=?",
            (show_id,),
        )
        for row in rows or []:
            if row.get("season") is None or row.get("number") is None:
                continue
            key = (int(row["season"]), int(row["number"]))
            coords.add(key)
            if row.get("simkl_id") is not None:
                by_simkl_id.setdefault(int(row["simkl_id"]), key)
        if episode_index is not None:
            episode_index[show_id] = (by_simkl_id, coords)
        return by_simkl_id, coords

    def apply_episode_watch_state_from_entries(self, entries, shows) -> bool:
        """Apply Simkl per-episode watched and unwatched flags when episode rows are present."""
        show_ids = {int(show["simkl_id"]): show for show in shows if show.get("simkl_id")}
        rows = []
        anime_raw_cache: dict[int, list[dict]] = {}
        anime_slug_cache: dict[int, str | None] = {}
        episode_index: dict = {}

        for entry in entries or []:
            if not self._entry_has_full_episode_watch_detail(entry):
                continue
            show_id = self._entry_show_simkl_id(entry)
            if show_id is None or int(show_id) not in show_ids:
                continue
            show_id = int(show_id)
            show_catalog = (
                show_ids[show_id].get("catalog")
                or self.show_catalog(show_id)
                or "tv"
            )

            for season in entry.get("seasons") or []:
                if not isinstance(season, dict):
                    continue
                season_num = season.get("number") if season.get("number") is not None else season.get("season")
                if season_num is None:
                    continue
                for episode in season.get("episodes") or []:
                    if not isinstance(episode, dict):
                        continue
                    episode_num = (
                        episode.get("number") if episode.get("number") is not None else episode.get("episode")
                    )
                    if episode_num is None:
                        continue
                    season_num, episode_num = self._resolve_episode_watch_coords_for_db(
                        show_id,
                        episode,
                        int(season_num),
                        int(episode_num),
                        show_catalog,
                        anime_raw_cache,
                        anime_slug_cache,
                        episode_index,
                    )
                    watched = 1 if self._episode_marked_watched(episode, entry) else 0
                    last_watched_at = None
                    if watched:
                        last_watched_at = (
                            episode.get("watched_at")
                            or episode.get("last_watched_at")
                            or entry.get("last_watched_at")
                        )
                    rows.append(
                        {
                            "simkl_show_id": show_id,
                            "season": int(season_num),
                            "episode": int(episode_num),
                            "watched": watched,
                            "last_watched_at": last_watched_at,
                        }
                    )

        if not rows:
            return False

        show_id_list = sorted({row["simkl_show_id"] for row in rows})
        with self.create_temp_table(
            "_episodes_watch_state",
            ["simkl_show_id", "season", "episode", "watched", "last_watched_at"],
            primary_key="simkl_show_id, season, episode",
        ) as temp_table:
            temp_table.insert_data(rows)
            placeholders = ",".join(str(sid) for sid in show_id_list)
            self.execute_sql(
                f"""
                UPDATE episodes
                SET watched = (
                        SELECT watched
                        FROM _episodes_watch_state
                        WHERE _episodes_watch_state.simkl_show_id = episodes.simkl_show_id
                          AND _episodes_watch_state.season = episodes.season
                          AND _episodes_watch_state.episode = episodes.number
                    ),
                    last_watched_at = (
                        SELECT CASE
                            WHEN _episodes_watch_state.watched > 0
                                THEN COALESCE(
                                    _episodes_watch_state.last_watched_at,
                                    episodes.last_watched_at
                                )
                            ELSE NULL
                        END
                        FROM _episodes_watch_state
                        WHERE _episodes_watch_state.simkl_show_id = episodes.simkl_show_id
                          AND _episodes_watch_state.season = episodes.season
                          AND _episodes_watch_state.episode = episodes.number
                    )
                WHERE simkl_show_id IN ({placeholders})
                  AND EXISTS (
                    SELECT 1
                    FROM _episodes_watch_state
                    WHERE _episodes_watch_state.simkl_show_id = episodes.simkl_show_id
                      AND _episodes_watch_state.season = episodes.season
                      AND _episodes_watch_state.episode = episodes.number
                )
                """
            )

        self._refresh_many_show_and_season_statistics(show_id_list)
        self.apply_show_watch_counters(entries)
        return True

    def _apply_entry_watch_state(self, entries, shows) -> None:
        """Apply per-episode watch flags.

        Bidirectional reset+apply only when Simkl returned explicit per-episode watched
        booleans (sync/watched). Otherwise use the TV-style path that only marks watched
        episodes without wiping local state.
        """
        authoritative = []
        partial = []
        for entry in entries or []:
            if self._entry_has_explicit_episode_watch_fields(entry):
                authoritative.append(entry)
            else:
                partial.append(entry)
        if authoritative:
            self.apply_episode_watch_state_from_entries(authoritative, shows)
        if partial:
            self.apply_watched_episodes_from_entries(partial, shows)

    def apply_show_last_watched(self, entries) -> None:
        """Keep shows.last_watched_at aligned with Simkl.

        Library upserts skip a row when its date added has not changed, and the
        info blob does not keep this field, so last-watched sort was using only
        the few shows played inside Kodi.
        """
        rows = []
        for entry in entries or []:
            if not isinstance(entry, dict):
                continue
            raw = entry.get("last_watched_at")
            if not raw:
                continue
            simkl_id = self._entry_show_simkl_id(entry)
            if simkl_id is None:
                continue
            stamp = g.validate_date(raw)
            if not stamp:
                continue
            rows.append((stamp, int(simkl_id), stamp))
        if not rows:
            return
        self.execute_sql(
            """
            UPDATE shows
            SET last_watched_at=?
            WHERE simkl_id=?
              AND (
                    last_watched_at IS NULL
                    OR last_watched_at = ''
                    OR last_watched_at < ?
              )
            """,
            rows,
        )

    def apply_show_watch_counters(self, entries):
        """Apply Simkl summary progress (watched/total episode counts) to show rows for list indicators."""
        self.apply_show_last_watched(entries)
        rows = []
        for entry in entries or []:
            if not isinstance(entry, dict):
                continue
            simkl_id = self._entry_show_simkl_id(entry)
            watched = entry.get("watched_episodes_count")
            total = entry.get("total_episodes_count")
            if simkl_id is None or total is None:
                continue
            watched = int(watched) if watched is not None else 0
            total = int(total)
            not_aired = int(entry.get("not_aired_episodes_count") or 0)
            aired = max(0, total - not_aired)
            watched = min(watched, aired) if aired > 0 else watched
            unwatched = max(0, aired - watched)
            rows.append((watched, aired, unwatched, simkl_id))

        if not rows:
            return

        # Simkl's summary is authoritative for show totals (no MAX(): a remote unwatch
        # must be able to lower the counters).
        self.execute_sql(
            """
            UPDATE shows
            SET watched_episodes = ?,
                episode_count = ?,
                unwatched_episodes = ?
            WHERE simkl_id = ?
            """,
            rows,
        )

    def apply_sync_episode_stubs_from_entries(self, entries, shows, catalog: str | None = None, *, selective: bool = False):
        """Create lightweight season/episode rows from sync payload (no per-show milling)."""
        show_ids = {int(show["simkl_id"]): show for show in shows if show.get("simkl_id")}
        if not show_ids:
            return

        from resources.lib.simkl.field_map import _match_anime_watch_raw, resolve_anime_watch_stub_coords
        from resources.lib.simkl.ids import attach_tv_context, season_key, synthetic_episode_id

        season_items: dict[tuple[int, int], dict] = {}
        episode_items: dict[tuple[int, int, int], dict] = {}
        anime_raw_cache: dict[int, list[dict]] = {}
        anime_slug_cache: dict[int, str | None] = {}

        for entry in entries or []:
            show_id = self._entry_show_simkl_id(entry)
            if show_id is None or show_id not in show_ids:
                continue
            show_id = int(show_id)

            entry_catalog = catalog
            if entry_catalog is None:
                blob = entry.get("anime") or entry.get("show") or entry
                entry_catalog = "anime" if (blob.get("ids") or {}).get("mal") else "tv"

            if entry_catalog == "anime" and show_id not in anime_raw_cache:
                from resources.lib.database.simkl_sync.milling import fetch_raw_show_episodes

                anime_slug_cache[show_id] = self._meta_slug(show_id, "shows")
                anime_raw_cache[show_id] = fetch_raw_show_episodes(
                    show_id, "anime", slug=anime_slug_cache[show_id]
                )

            for season in entry.get("seasons") or []:
                watch_season_num = season.get("number") if season.get("number") is not None else season.get("season")
                if watch_season_num is None:
                    continue
                watch_season_num = int(watch_season_num)
                episodes = season.get("episodes") or []

                for episode in episodes:
                    season_num = watch_season_num
                    ep_num = episode.get("number") if episode.get("number") is not None else episode.get("episode")
                    if entry_catalog == "anime":
                        season_num, ep_num = resolve_anime_watch_stub_coords(
                            show_id,
                            episode,
                            season_num,
                            ep_num,
                            slug=anime_slug_cache.get(show_id),
                            raw_episodes=anime_raw_cache.get(show_id),
                        )

                    if (show_id, season_num) not in season_items:
                        season_info = {
                            "simkl_id": show_id,
                            "mediatype": "season",
                            "catalog": entry_catalog,
                            "season": season_num,
                            "simkl_show_id": show_id,
                            "episode_count": 0,
                        }
                        attach_tv_context(
                            season_info,
                            show_id,
                            season_num=season_num,
                        )
                        season_items[(show_id, season_num)] = {
                            "simkl_show_id": show_id,
                            "simkl_object": {"info": season_info},
                        }

                    if ep_num is None:
                        continue
                    ep_num = int(ep_num)

                    if selective and not self._episode_marked_watched(episode, entry):
                        continue

                    ep_key = (show_id, season_num, ep_num)
                    if ep_key in episode_items:
                        continue

                    if not selective:
                        season_info = season_items[(show_id, season_num)]["simkl_object"]["info"]
                        season_info["episode_count"] = int(season_info.get("episode_count") or 0) + 1

                    ep_ids = episode.get("ids") or {}
                    ep_simkl_id = ep_ids.get("simkl_id") or ep_ids.get("simkl")
                    if ep_simkl_id is None and entry_catalog == "anime":
                        raw_match = _match_anime_watch_raw(episode, anime_raw_cache.get(show_id))
                        raw_ids = (raw_match or {}).get("ids") or {}
                        ep_simkl_id = raw_ids.get("simkl_id") or raw_ids.get("simkl")
                    if ep_simkl_id is None:
                        ep_simkl_id = synthetic_episode_id(show_id, season_num, ep_num)
                    else:
                        ep_simkl_id = int(ep_simkl_id)

                    tvdb_id = ep_ids.get("tvdb_id")
                    watched = 1 if self._episode_marked_watched(episode, entry) else 0
                    ep_info = {
                        "simkl_id": ep_simkl_id,
                        "mediatype": "episode",
                        "catalog": entry_catalog,
                        "season": season_num,
                        "episode": ep_num,
                        "number": ep_num,
                        "playcount": watched,
                    }
                    if tvdb_id is not None:
                        ep_info["tvdb_id"] = int(tvdb_id)
                    attach_tv_context(
                        ep_info,
                        show_id,
                        season_num=season_num,
                    )
                    episode_items[ep_key] = {
                        "simkl_id": ep_simkl_id,
                        "simkl_show_id": show_id,
                        "simkl_object": {"info": ep_info},
                    }

        seasons = list(season_items.values())
        episodes = list(episode_items.values())
        if seasons:
            self.insert_simkl_seasons(seasons)
        if episodes:
            self.insert_simkl_episodes(episodes)
        if not selective:
            for (show_id, season_num), item in season_items.items():
                info = (item.get("simkl_object") or {}).get("info") or {}
                ep_count = int(info.get("episode_count") or 0)
                if ep_count > 0:
                    self.execute_sql(
                        """
                        UPDATE seasons
                        SET episode_count = MAX(COALESCE(episode_count, 0), ?)
                        WHERE simkl_show_id = ? AND season = ?
                        """,
                        (ep_count, int(show_id), int(season_num)),
                    )
        if seasons or episodes:
            g.log(
                f"Simkl sync stubs: {len(seasons)} season(s), {len(episodes)} episode(s)",
                "debug",
            )
        for stub_show_id in show_ids:
            stub_catalog = catalog or self.show_catalog(int(stub_show_id)) or "tv"
            if stub_catalog == "anime":
                self.prune_orphan_anime_seasons(int(stub_show_id))


    def _fold_simkl_numbered_anime_watch_rows(self, show_id: int, raw_episodes: list[dict]) -> int:
        """Move watch flags from synthetic rows keyed by Simkl episode numbers onto TVDB-keyed menu rows."""
        from resources.lib.simkl.field_map import anime_menu_episode_number, anime_menu_season
        from resources.lib.simkl.ids import is_synthetic_episode_id

        valid_coords: set[tuple[int, int]] = set()
        simkl_number_to_menu: dict[int, tuple[int, int]] = {}
        for raw in raw_episodes or []:
            if not isinstance(raw, dict):
                continue
            season = anime_menu_season(raw)
            number = raw.get("episode") if raw.get("episode") is not None else raw.get("number")
            menu_ep = anime_menu_episode_number(raw, season, int(number) if number is not None else None)
            if menu_ep is None:
                continue
            valid_coords.add((int(season), int(menu_ep)))
            if number is not None and raw.get("type") != "special":
                simkl_number_to_menu[int(number)] = (int(season), int(menu_ep))

        rows = self.fetchall(
            "SELECT simkl_id, season, number, watched, last_watched_at FROM episodes WHERE simkl_show_id=?",
            (show_id,),
        )
        folded = 0
        for row in rows or []:
            if row.get("simkl_id") is None or not is_synthetic_episode_id(int(row["simkl_id"])):
                continue
            if row.get("season") is None or row.get("number") is None:
                continue
            if (int(row["season"]), int(row["number"])) in valid_coords:
                continue
            target = simkl_number_to_menu.get(int(row["number"]))
            if target is None:
                continue
            target_row = self.fetchone(
                "SELECT simkl_id FROM episodes WHERE simkl_show_id=? AND season=? AND number=? AND simkl_id != ?",
                (show_id, target[0], target[1], int(row["simkl_id"])),
            )
            if not target_row:
                continue
            if int(row.get("watched") or 0) > 0:
                self.execute_sql(
                    """
                    UPDATE episodes
                    SET watched = MAX(COALESCE(watched, 0), ?),
                        last_watched_at = COALESCE(last_watched_at, ?)
                    WHERE simkl_id = ?
                    """,
                    (int(row["watched"]), row.get("last_watched_at"), int(target_row["simkl_id"])),
                )
            self.execute_sql("DELETE FROM episodes WHERE simkl_id=?", (int(row["simkl_id"]),))
            folded += 1
        bucket_sizes: dict[int, int] = {}
        for season, _ in valid_coords:
            bucket_sizes[season] = bucket_sizes.get(season, 0) + 1
        for season, size in bucket_sizes.items():
            self.execute_sql(
                "UPDATE seasons SET episode_count=? WHERE simkl_show_id=? AND season=? AND episode_count>?",
                (size, show_id, season, size),
            )
        if folded:
            self._refresh_show_and_season_statistics(show_id)
        return folded

    def drop_orphan_season_rows(self, show_id: int) -> int:
        """Delete anime season rows that own no episodes and have no storage season to absorb.

        Offline (no episode-catalog fetch): uses the same folder mapping as the watch
        resolver, so a display-season row (e.g. Bookworm "Season 3") that duplicates the
        storage season holding the episodes (stored under TVDB season 1) is removed.
        """
        show_id = int(show_id)
        if (self.show_catalog(show_id) or "tv") != "anime":
            return 0
        from resources.lib.simkl.watch_state import (
            episode_folder_stats,
            orphan_season_numbers,
            season_row_numbers,
        )

        storage = episode_folder_stats(self, [show_id]).get(show_id, {})
        row_seasons = season_row_numbers(self, [show_id]).get(show_id, set())
        orphans = orphan_season_numbers(row_seasons, storage)
        for season_num in orphans:
            self.execute_sql(
                """
                DELETE FROM seasons
                WHERE simkl_show_id=? AND season=?
                  AND NOT EXISTS (
                    SELECT 1 FROM episodes AS e
                    WHERE e.simkl_show_id = seasons.simkl_show_id AND e.season = seasons.season
                  )
                """,
                (show_id, int(season_num)),
            )
        if orphans:
            g.log(f"Dropped orphan anime season row(s) {orphans} for show {show_id}", "debug")
        return len(orphans)

    def prune_orphan_anime_seasons(self, show_id: int) -> int:
        """Remove anime season rows that only exist from Simkl watch-sync cour numbering."""
        show_id = int(show_id)
        catalog = self.show_catalog(show_id) or "tv"
        if catalog != "anime":
            return 0
        try:
            return self._prune_orphan_anime_seasons_by_catalog(show_id)
        finally:
            self.drop_orphan_season_rows(show_id)

    def _prune_orphan_anime_seasons_by_catalog(self, show_id: int) -> int:
        """Catalog-based cleanup (needs the raw Simkl episode list)."""
        from resources.lib.database.simkl_sync.milling import fetch_raw_show_episodes
        from resources.lib.simkl.field_map import anime_menu_season

        slug = self._meta_slug(show_id, "shows")
        raw_episodes = fetch_raw_show_episodes(show_id, "anime", slug=slug)
        valid = {anime_menu_season(ep) for ep in raw_episodes if isinstance(ep, dict)}
        if not valid:
            return 0
        self._fold_simkl_numbered_anime_watch_rows(show_id, raw_episodes)

        rows = self.fetchall(
            "SELECT season FROM seasons WHERE simkl_show_id=? AND catalog='anime'",
            (show_id,),
        )
        stale = sorted({int(row["season"]) for row in rows or [] if int(row["season"]) not in valid})
        if not stale:
            return 0

        canonical = max((season for season in valid if season > 0), default=None)
        for season_num in stale:
            if canonical is not None and season_num != canonical:
                self.execute_sql(
                    """
                    UPDATE episodes
                    SET watched = CASE
                            WHEN COALESCE(watched, 0) > 0 THEN watched
                            ELSE COALESCE((
                                SELECT e1.watched
                                FROM episodes AS e1
                                WHERE e1.simkl_show_id = episodes.simkl_show_id
                                  AND e1.season = ?
                                  AND e1.number = episodes.number
                                LIMIT 1
                            ), 0)
                        END,
                        last_watched_at = COALESCE(
                            last_watched_at,
                            (
                                SELECT e1.last_watched_at
                                FROM episodes AS e1
                                WHERE e1.simkl_show_id = episodes.simkl_show_id
                                  AND e1.season = ?
                                  AND e1.number = episodes.number
                                LIMIT 1
                            )
                        )
                    WHERE simkl_show_id = ? AND season = ?
                    """,
                    (season_num, season_num, show_id, canonical),
                )

            self.execute_sql(
                "DELETE FROM episodes WHERE simkl_show_id=? AND season=?",
                (show_id, season_num),
            )
            self.execute_sql(
                "DELETE FROM seasons WHERE simkl_show_id=? AND season=?",
                (show_id, season_num),
            )

        self._refresh_show_and_season_statistics(show_id)
        return len(stale)

    def prune_library_episodes(self) -> None:
        """Drop episode rows for shows that are not in the user's Simkl library.

        Library shows (any Simkl list) keep every milled episode row: season and show
        watch indicators are rolled up from the full folder of episodes (watch_state.py),
        so deleting unwatched rows would make season totals too small.
        """
        bookmarked = self.fetchall("SELECT simkl_id FROM bookmarks WHERE type='episode'")
        bookmark_ids = {int(row["simkl_id"]) for row in bookmarked if row.get("simkl_id") is not None}
        bookmark_clause = ""
        bookmark_params: tuple = ()
        if bookmark_ids:
            placeholders = ",".join("?" * len(bookmark_ids))
            bookmark_clause = f" AND e.simkl_id NOT IN ({placeholders})"
            bookmark_params = tuple(bookmark_ids)

        self.execute_sql(
            f"""
            DELETE FROM episodes AS e
            WHERE e.simkl_show_id IN (
                SELECT s.simkl_id FROM shows AS s
                WHERE COALESCE(s.simkl_status, '') NOT IN (
                    'watching', 'completed', 'hold', 'dropped', 'plantowatch'
                )
            ){bookmark_clause}
            """,
            bookmark_params or None,
        )

        self.execute_sql(
            """
            DELETE FROM seasons
            WHERE simkl_show_id NOT IN (
                SELECT DISTINCT simkl_show_id FROM episodes
            )
            """
        )

    def ensure_playback_episode_row(self, show: dict, episode: dict, catalog: str) -> int | None:
        """Create a minimal season/episode row for a paused playback entry (no full mill)."""
        show_id = (show.get("ids") or {}).get("simkl")
        if not show_id:
            return None
        show_id = int(show_id)

        from resources.lib.simkl.field_map import anime_menu_episode_number, anime_menu_season
        from resources.lib.simkl.ids import attach_tv_context, season_key, synthetic_episode_id

        ep_ids = episode.get("ids") or {}
        ep_simkl_id = ep_ids.get("simkl_id") or ep_ids.get("simkl")

        season_num = episode.get("season")
        if season_num is None:
            season_num = anime_menu_season(episode)
        if season_num is None:
            return None
        season_num = int(season_num)

        ep_num = episode.get("number") or episode.get("episode")
        ep_num = anime_menu_episode_number(episode, season_num, ep_num)
        if ep_num is None:
            return None
        ep_num = int(ep_num)

        if ep_simkl_id is not None:
            ep_simkl_id = int(ep_simkl_id)
        else:
            row = self.fetchone(
                """
                SELECT simkl_id FROM episodes
                WHERE simkl_show_id = ? AND season = ? AND number = ?
                """,
                (show_id, season_num, ep_num),
            )
            if row:
                return int(row["simkl_id"])
            ep_simkl_id = synthetic_episode_id(show_id, season_num, ep_num)

        if self.fetchone("SELECT 1 AS ok FROM episodes WHERE simkl_id = ?", (ep_simkl_id,)):
            return ep_simkl_id

        if not self.fetchone(
            "SELECT 1 AS ok FROM seasons WHERE simkl_show_id = ? AND season = ?",
            (show_id, season_num),
        ):
            season_info = {
                "simkl_id": show_id,
                "mediatype": "season",
                "catalog": catalog,
                "season": season_num,
                "simkl_show_id": show_id,
            }
            attach_tv_context(
                season_info,
                show_id,
                season_num=season_num,
            )
            self.insert_simkl_seasons(
                [
                    {
                        "simkl_show_id": show_id,
                        "season": season_num,
                        "simkl_object": {"info": season_info},
                    }
                ]
            )

        tvdb_id = ep_ids.get("tvdb_id")
        from resources.lib.simkl.field_map import _unescape

        ep_info = {
            "simkl_id": ep_simkl_id,
            "mediatype": "episode",
            "catalog": catalog,
            "season": season_num,
            "episode": ep_num,
            "number": ep_num,
            "playcount": 0,
        }
        ep_title = _unescape(episode.get("title"))
        if ep_title:
            ep_info["title"] = ep_title
            ep_info.setdefault("sorttitle", ep_title)
        if tvdb_id is not None:
            ep_info["tvdb_id"] = int(tvdb_id)
        attach_tv_context(
            ep_info,
            show_id,
            season_num=season_num,
        )
        self.insert_simkl_episodes(
            [
                {
                    "simkl_id": ep_simkl_id,
                    "simkl_show_id": show_id,
                    "simkl_object": {"info": ep_info},
                }
            ]
        )
        return ep_simkl_id

    @staticmethod
    def _parse_next_to_watch_string(value: str | None) -> tuple[int, int] | None:
        if not value or not isinstance(value, str):
            return None
        import re

        match = re.match(r"[Ss](\d+)[Ee](\d+)", value.strip())
        if match:
            return int(match.group(1)), int(match.group(2))
        match = re.match(r"[Ee](\d+)$", value.strip())
        if match:
            return 1, int(match.group(1))
        return None

    def apply_next_watch_stubs_from_entries(self, entries, shows, catalog: str | None = None):
        """Seed the next unwatched episode per watching show from Simkl next_watch_info (no milling)."""
        show_ids = {int(show["simkl_id"]): show for show in shows if show.get("simkl_id")}
        if not show_ids:
            return

        from resources.lib.simkl.ids import attach_tv_context, season_key, synthetic_episode_id

        season_items: dict[tuple[int, int], dict] = {}
        episode_items: dict[tuple[int, int, int], dict] = {}
        count = 0

        for entry in entries or []:
            if not isinstance(entry, dict) or entry.get("status") != "watching":
                continue
            show_id = self._entry_show_simkl_id(entry)
            if show_id is None or show_id not in show_ids:
                continue
            show_id = int(show_id)

            entry_catalog = catalog
            if entry_catalog is None:
                blob = entry.get("anime") or entry.get("show") or entry
                entry_catalog = "anime" if (blob.get("ids") or {}).get("mal") else "tv"

            next_info = entry.get("next_to_watch_info")
            season_num = episode_num = None
            air_date = None
            title = None
            if isinstance(next_info, dict):
                season_num = next_info.get("season")
                episode_num = next_info.get("episode")
                if episode_num is None:
                    episode_num = next_info.get("number")
                air_date = next_info.get("date")
                title = next_info.get("title")
            if season_num is None or episode_num is None:
                parsed = self._parse_next_to_watch_string(entry.get("next_to_watch"))
                if parsed:
                    season_num, episode_num = parsed
            if season_num is None or episode_num is None:
                continue
            season_num = int(season_num)
            episode_num = int(episode_num)

            ep_simkl_id = None
            if entry_catalog == "anime":
                from resources.lib.database.simkl_sync.milling import fetch_raw_show_episodes
                from resources.lib.simkl.field_map import (
                    anime_menu_episode_number,
                    anime_menu_season,
                    match_anime_next_watch_raw,
                )

                raw_episodes = fetch_raw_show_episodes(
                    show_id,
                    "anime",
                    slug=self._meta_slug(show_id, "shows"),
                )
                raw = match_anime_next_watch_raw(raw_episodes, season_num, episode_num, title)
                if raw is not None:
                    season_num = anime_menu_season(raw)
                    resolved_ep = anime_menu_episode_number(raw, season_num, episode_num)
                    if resolved_ep is not None:
                        episode_num = int(resolved_ep)
                    if not title and raw.get("title"):
                        title = raw.get("title")
                    raw_ids = raw.get("ids") or {}
                    raw_simkl = raw_ids.get("simkl_id") or raw_ids.get("simkl")
                    if raw_simkl is not None:
                        ep_simkl_id = int(raw_simkl)

            ep_key = (show_id, season_num, episode_num)
            if ep_key in episode_items:
                continue

            if ep_simkl_id is None:
                ep_simkl_id = synthetic_episode_id(show_id, season_num, episode_num)
            existing = self.fetchone(
                """
                SELECT simkl_id FROM episodes
                WHERE simkl_show_id = ? AND (simkl_id = ? OR (season = ? AND number = ?))
                LIMIT 1
                """,
                (show_id, int(ep_simkl_id), int(season_num), int(episode_num)),
            )
            if existing:
                continue

            if (show_id, season_num) not in season_items:
                season_info = {
                    "simkl_id": show_id,
                    "mediatype": "season",
                    "catalog": entry_catalog,
                    "season": season_num,
                    "simkl_show_id": show_id,
                }
                attach_tv_context(
                    season_info,
                    show_id,
                    season_num=season_num,
                )
                season_items[(show_id, season_num)] = {
                    "simkl_show_id": show_id,
                    "simkl_object": {"info": season_info},
                }

            ep_info = {
                "simkl_id": ep_simkl_id,
                "mediatype": "episode",
                "catalog": entry_catalog,
                "season": season_num,
                "episode": episode_num,
                "number": episode_num,
                "playcount": 0,
                "title": title,
                "aired": air_date,
                "first_aired": air_date,
            }
            attach_tv_context(
                ep_info,
                show_id,
                season_num=season_num,
            )
            episode_items[ep_key] = {
                "simkl_id": ep_simkl_id,
                "simkl_show_id": show_id,
                "simkl_object": {"info": ep_info},
            }
            count += 1

        seasons = list(season_items.values())
        episodes = list(episode_items.values())
        if seasons:
            self.insert_simkl_seasons(seasons)
        if episodes:
            self.insert_simkl_episodes(episodes)
        if count:
            g.log(f"Simkl next-watch stubs: {count} episode(s)", "debug")

    def apply_watched_episodes_from_entries(self, entries, shows):
        show_ids = {show["simkl_id"]: show for show in shows if show.get("simkl_id")}
        rows = []
        anime_raw_cache: dict[int, list[dict]] = {}
        anime_slug_cache: dict[int, str | None] = {}
        episode_index: dict = {}

        for entry in entries or []:
            show_id = self._entry_show_simkl_id(entry)
            if show_id is None or show_id not in show_ids:
                continue
            show_id = int(show_id)
            show_catalog = (
                show_ids[show_id].get("catalog")
                or self.show_catalog(show_id)
                or "tv"
            )

            for season in entry.get("seasons") or []:
                season_num = season.get("number") if season.get("number") is not None else season.get("season")
                if season_num is None:
                    continue
                for episode in season.get("episodes") or []:
                    episode_num = episode.get("number") if episode.get("number") is not None else episode.get("episode")
                    if episode_num is None:
                        continue
                    if not self._episode_marked_watched(episode, entry):
                        continue
                    season_num, episode_num = self._resolve_episode_watch_coords_for_db(
                        show_id,
                        episode,
                        int(season_num),
                        int(episode_num),
                        show_catalog,
                        anime_raw_cache,
                        anime_slug_cache,
                        episode_index,
                    )
                    rows.append(
                        {
                            "simkl_show_id": show_id,
                            "season": int(season_num),
                            "episode": int(episode_num),
                            "last_watched_at": episode.get("watched_at")
                            or episode.get("last_watched_at")
                            or entry.get("last_watched_at"),
                            "watched": 1,
                        }
                    )

        if not rows:
            self.apply_show_watch_counters(entries)
            return

        show_id_list = ",".join(str(i) for i in show_ids.keys())
        with self.create_temp_table(
            "_episodes_watched",
            ["simkl_show_id", "season", "episode", "last_watched_at", "watched"],
            primary_key="simkl_show_id, season, episode",
        ) as temp_table:
            temp_table.insert_data(rows)
            self.execute_sql(
                """
                UPDATE episodes
                SET (watched, last_watched_at) = (
                    SELECT watched, last_watched_at
                    FROM _episodes_watched
                    WHERE _episodes_watched.simkl_show_id = episodes.simkl_show_id
                        AND _episodes_watched.season = episodes.season
                        AND _episodes_watched.episode = episodes.number
                )
                WHERE simkl_show_id IN ({show_ids})
                  AND EXISTS (
                    SELECT 1
                    FROM _episodes_watched
                    WHERE _episodes_watched.simkl_show_id = episodes.simkl_show_id
                        AND _episodes_watched.season = episodes.season
                        AND _episodes_watched.episode = episodes.number
                )
                """.format(show_ids=show_id_list),
            )

        self._refresh_many_show_and_season_statistics(show_ids.keys())
        self.apply_show_watch_counters(entries)

    def _refresh_many_show_and_season_statistics(self, show_ids) -> None:
        """Same result as ``_refresh_show_and_season_statistics`` per show, in a few statements for big batches."""
        show_ids = [int(sid) for sid in show_ids]
        if len(show_ids) <= 20:
            for show_id in show_ids:
                self._refresh_show_and_season_statistics(show_id)
            return
        # Every show is recomputed independently, so one unfiltered pass covers all of them.
        self._update_all_shows_statisics()
        sync_counters = getattr(self, "_sync_show_watch_counters_from_episodes", None)
        if callable(sync_counters):
            for show_id in show_ids:
                sync_counters(show_id)
        self._update_all_season_statistics()

    def _refresh_show_and_season_statistics(self, simkl_show_id: int) -> None:
        """Recompute show + season counters from episode watch rows."""
        show_id = int(simkl_show_id)
        self.update_shows_statistics([{"simkl_id": show_id}])
        sync_counters = getattr(self, "_sync_show_watch_counters_from_episodes", None)
        if callable(sync_counters):
            # update_shows_statistics keeps MAX(stored, live); this re-derives the show
            # counters from a complete episode catalog (or keeps the Simkl summary).
            sync_counters(show_id)
        seasons = self.fetchall(
            "SELECT simkl_show_id, season FROM seasons WHERE simkl_show_id=?",
            (show_id,),
        )
        if seasons:
            from resources.lib.simkl.ids import season_meta_id

            self.update_season_statistics(
                {
                    "simkl_id": season_meta_id(int(row["simkl_show_id"]), int(row["season"])),
                }
                for row in seasons
            )

    def apply_watched_progress_from_entry(self, entry: dict) -> int:
        """Mark episodes watched up to Simkl last_watched when seasons[] is missing or sparse."""
        show_id = self._entry_show_simkl_id(entry)
        if show_id is None:
            return 0
        show_id = int(show_id)

        watched_count = int(entry.get("watched_episodes_count") or 0)
        if watched_count <= 0:
            return 0

        last = self._parse_next_to_watch_string(entry.get("last_watched"))
        last_watched_at = entry.get("last_watched_at")

        if last is not None:
            last_season, last_episode = last
            up_to_last = self.fetchall(
                """
                SELECT season, number
                FROM episodes
                WHERE simkl_show_id=? AND season > 0
                  AND (season < ? OR (season = ? AND number <= ?))
                ORDER BY season, number
                """,
                (show_id, last_season, last_season, last_episode),
            )
            if len(up_to_last) > watched_count:
                rows = up_to_last[-watched_count:]
            else:
                rows = up_to_last
        else:
            rows = self.fetchall(
                """
                SELECT season, number
                FROM episodes
                WHERE simkl_show_id=? AND season > 0
                ORDER BY season, number
                LIMIT ?
                """,
                (show_id, watched_count),
            )

        if not rows:
            return 0

        stamp = last_watched_at or self._get_aired_cutoff()
        for row in rows:
            self.execute_sql(
                (
                    "UPDATE episodes SET watched=1, "
                    "last_watched_at=COALESCE(last_watched_at, ?) "
                    "WHERE simkl_show_id=? AND season=? AND number=? "
                    "AND COALESCE(watched, 0) = 0"
                ),
                (stamp, show_id, int(row["season"]), int(row["number"])),
            )

        self._refresh_show_and_season_statistics(show_id)
        return len(rows)

    def apply_completed_show_watch_flags(self, entries):
        """Completed Simkl list entries should appear fully watched in Kodi lists."""
        for entry in entries or []:
            if not isinstance(entry, dict) or entry.get("status") != "completed":
                continue
            show_id = self._entry_show_simkl_id(entry)
            if show_id is None:
                continue
            show_id = int(show_id)

            watched = entry.get("watched_episodes_count")
            total = entry.get("total_episodes_count")
            if total is not None:
                try:
                    total_int = int(total)
                except (TypeError, ValueError):
                    total_int = 0
                if total_int > 0:
                    not_aired = int(entry.get("not_aired_episodes_count") or 0)
                    aired = max(1, total_int - not_aired)
                    watched_int = int(watched) if watched is not None else aired
                    watched_int = min(max(watched_int, 0), aired)
                    self.execute_sql(
                        """
                        UPDATE shows
                        SET watched_episodes=?,
                            episode_count=?,
                            unwatched_episodes=?
                        WHERE simkl_id=?
                        """,
                        (watched_int, aired, max(0, aired - watched_int), show_id),
                    )

            # Do not bulk-mark every episode row watched from show-level counters alone.
            # Per-episode Simkl flags (apply_watched_episodes_from_entries) are authoritative;
            # list indicators come from simkl.watch_state (episode -> season -> show rule).

    def apply_movie_watch_flags(self, entries):
        """Align movies.watched with Simkl list status, not prior watch history alone."""
        watched_ids: list[int] = []
        unwatched_ids: list[int] = []
        for entry in entries or []:
            if not isinstance(entry, dict):
                continue
            blob = entry.get("movie") or entry
            if not isinstance(blob, dict):
                continue
            simkl_id = (blob.get("ids") or {}).get("simkl")
            if simkl_id is None:
                continue
            simkl_id = int(simkl_id)
            status = entry.get("status")
            if status == "completed":
                watched_ids.append(simkl_id)
            elif status in ("plantowatch", "dropped", "hold", "watching"):
                unwatched_ids.append(simkl_id)
            elif entry.get("last_watched_at"):
                watched_ids.append(simkl_id)

        if unwatched_ids:
            placeholders = ",".join("?" * len(unwatched_ids))
            self.execute_sql(
                f"UPDATE movies SET watched=0 WHERE simkl_id IN ({placeholders})",
                tuple(unwatched_ids),
            )
        if not watched_ids:
            return

        placeholders = ",".join("?" * len(watched_ids))
        self.execute_sql(
            f"UPDATE movies SET watched=1 WHERE simkl_id IN ({placeholders})",
            tuple(watched_ids),
        )

    def apply_movie_library_status(self, entries):
        """Merge Simkl list status into movies.info for My Library menus."""
        for entry in entries or []:
            if not isinstance(entry, dict):
                continue
            status = entry.get("status")
            if not status:
                continue
            blob = entry.get("movie") or entry
            if not isinstance(blob, dict):
                continue
            simkl_id = (blob.get("ids") or {}).get("simkl")
            if simkl_id is None:
                continue
            self.set_simkl_status(int(simkl_id), "movie", status)

    def set_simkl_status(self, simkl_id: int, catalog: str, status: str | None) -> None:
        """Persist Simkl list status on a movie or show row for My Library menus."""
        row = self.patch_stored_info(
            "movies" if catalog == "movie" else "shows",
            simkl_id,
            {"simkl_status": status} if status else None,
            drop=() if status else ("simkl_status",),
            columns={"simkl_status": status},
            catalog=catalog if catalog in ("tv", "anime") else None,
            select="simkl_status",
        )
        if row is None:
            return
        prior_status = row.get("simkl_status")
        if str(status or "") != str(prior_status or ""):
            from resources.lib.simkl.library_cache import invalidate_library_cache

            if catalog == "movie":
                invalidate_library_cache("movie")
            else:
                invalidate_library_cache("tv")
                invalidate_library_cache("anime")

    def set_user_rating(self, simkl_id: int, catalog: str, rating: int | None) -> None:
        """Persist Simkl user rating (1-10) on a movie or show row."""
        table = "movies" if catalog == "movie" else "shows"
        self.execute_sql(
            f"UPDATE {table} SET user_rating=? WHERE simkl_id=?",
            (rating, int(simkl_id)),
        )
        if rating is not None:
            self.patch_stored_info(table, simkl_id, {"user_rating": rating}, create=False)
        else:
            self.patch_stored_info(table, simkl_id, drop=("user_rating",), create=False)

    def apply_show_library_status(self, entries):
        """Merge Simkl list status into shows.info for My Library menus."""
        for entry in entries or []:
            if not isinstance(entry, dict):
                continue
            status = entry.get("status")
            if not status:
                continue
            blob = entry.get("show") or entry.get("anime") or entry
            if not isinstance(blob, dict):
                continue
            simkl_id = (blob.get("ids") or {}).get("simkl")
            if simkl_id is None:
                continue
            self.set_simkl_status(int(simkl_id), "show", status)

    def apply_library_watch_state(self, catalog: str, entries, sync_items):
        if catalog == "movie":
            self.apply_movie_watch_flags(entries)
            self.apply_movie_library_status(entries)
            return
        self.apply_show_library_status(entries)
        self.apply_sync_episode_stubs_from_entries(entries, sync_items, catalog)
        self.apply_next_watch_stubs_from_entries(entries, sync_items, catalog)
        self.sync_show_watch_state_from_entries(entries, sync_items)

    def update_shows_statistics(self, media_list):
        self.__update_shows_statisics(media_list)

    def _update_all_shows_statisics(self):
        self.__update_shows_statisics()

    def __update_shows_statisics(self, media_list=None):
        now = self._get_aired_cutoff()
        if media_list:
            where_restriction_clause = f"WHERE simkl_id in ({','.join(str(i.get('simkl_id')) for i in media_list)})"
        else:
            where_restriction_clause = ""
        self.execute_sql(
            f"""
            UPDATE shows
            SET (
                    air_date, is_airing,
                    season_count, episode_count, watched_episodes, unwatched_episodes,
                    last_watched_at
                    ) = (SELECT coalesce(CASE
                                             WHEN min(coalesce(e.air_date, datetime('9999-12-31T00:00:00'))
                                                      ) <> datetime('9999-12-31T00:00:00')
                                                 THEN min(e.air_date)
                                             END,
                                         s.air_date)               AS air_date,
                                coalesce(CASE
                                             WHEN max(e.simkl_id) IS NOT NULL
                                                 THEN CASE
                                                          WHEN e.season > 0 AND max(e.air_date) > datetime('{now}')
                                                              THEN 1
                                                          ELSE 0
                                                 END
                                             END, s.is_airing)     AS is_airing,
                                coalesce(CASE
                                             WHEN count(DISTINCT CASE
                                                                     WHEN e.season > 0
                                                                         AND Datetime(e.air_date) < Datetime('{now}')
                                                                         THEN season END) > 0
                                                 THEN count(DISTINCT CASE
                                                                         WHEN e.season > 0
                                                                             AND Datetime(e.air_date) < Datetime('{now}')
                                                                             THEN season END)
                                             END, s.season_count)  AS season_count,
                                CASE
                                    WHEN max(e.simkl_id) IS NOT NULL
                                        THEN MAX(
                                            COALESCE(s.episode_count, 0),
                                            COALESCE(
                                                sum(
                                                    CASE
                                                        WHEN e.season > 0
                                                            AND datetime(e.air_date) < datetime('{now}')
                                                            THEN 1
                                                        ELSE 0
                                                    END
                                                ),
                                                0
                                            )
                                        )
                                    ELSE s.episode_count
                                END                             AS episode_count,
                                CASE
                                    WHEN max(e.simkl_id) IS NOT NULL
                                        THEN MAX(
                                            COALESCE(s.watched_episodes, 0),
                                            COALESCE(
                                                sum(
                                                    CASE
                                                        WHEN e.season > 0 AND e.watched > 0
                                                            AND (e.air_date IS NULL OR datetime(e.air_date) < datetime('{now}'))
                                                            THEN 1
                                                        ELSE 0
                                                    END
                                                ),
                                                0
                                            )
                                        )
                                    ELSE s.watched_episodes
                                END                             AS watched_episodes,
                                MAX(
                                    0,
                                    CASE
                                        WHEN max(e.simkl_id) IS NOT NULL
                                            THEN MAX(
                                                COALESCE(s.episode_count, 0),
                                                COALESCE(
                                                    sum(
                                                        CASE
                                                            WHEN e.season > 0
                                                                AND datetime(e.air_date) < datetime('{now}')
                                                                THEN 1
                                                            ELSE 0
                                                        END
                                                    ),
                                                    0
                                                )
                                            )
                                        ELSE COALESCE(s.episode_count, 0)
                                    END - CASE
                                        WHEN max(e.simkl_id) IS NOT NULL
                                            THEN MAX(
                                                COALESCE(s.watched_episodes, 0),
                                                COALESCE(
                                                    sum(
                                                        CASE
                                                            WHEN e.season > 0 AND e.watched > 0
                                                                AND (e.air_date IS NULL OR datetime(e.air_date) < datetime('{now}'))
                                                                THEN 1
                                                            ELSE 0
                                                        END
                                                    ),
                                                    0
                                                )
                                            )
                                        ELSE COALESCE(s.watched_episodes, 0)
                                    END
                                )                               AS unwatched_episodes,
                                CASE
                                    WHEN max(e.simkl_id) IS NOT NULL
                                        THEN max(e.last_watched_at)
                                    ELSE s.last_watched_at
                                    END                            AS last_watched_at
                         FROM shows AS s
                                  LEFT JOIN episodes AS e
                                            ON e.simkl_show_id = s.simkl_id
                         WHERE s.simkl_id = shows.simkl_id
                         GROUP BY e.simkl_show_id)
            {where_restriction_clause}
            """
        )

    def update_season_statistics(self, media_list):
        self.__update_season_statistics(media_list)

    def _update_all_season_statistics(self):
        self.__update_season_statistics()

    def __update_season_statistics(self, media_list=None):
        now = self._get_aired_cutoff()
        if media_list:
            from resources.lib.simkl.ids import split_synthetic_season_id

            clauses = []
            for item in media_list:
                if not item:
                    continue
                show_id = item.get("simkl_show_id")
                season_num = item.get("season")
                if show_id is not None and season_num is not None:
                    clauses.append(
                        f"(seasons.simkl_show_id={int(show_id)} AND seasons.season={int(season_num)})"
                    )
                    continue
                meta_id = item.get("simkl_id")
                if meta_id is None:
                    continue
                split_show, split_season = split_synthetic_season_id(int(meta_id))
                clauses.append(
                    f"(seasons.simkl_show_id={split_show} AND seasons.season={split_season})"
                )
            where_restriction_clause = f"AND ({' OR '.join(clauses)})" if clauses else ""
        else:
            where_restriction_clause = ""
        self.execute_sql(
            f"""
            UPDATE seasons
            SET (
                    air_date, is_airing,
                    episode_count, watched_episodes, unwatched_episodes,
                    last_watched_at
                    ) = (SELECT coalesce(
                                        CASE
                                            WHEN min(coalesce(e.air_date, datetime('9999-12-31T00:00:00'))
                                                     ) <> datetime('9999-12-31T00:00:00')
                                                THEN min(e.air_date)
                                            END,
                                        seasons.air_date
                                    )   as air_date,
                                CASE
                                    WHEN coalesce(
                                            CASE
                                                WHEN max(e.simkl_id) IS NOT NULL
                                                    THEN CASE
                                                             WHEN max(e.air_date) > datetime('{now}')
                                                                 THEN 1
                                                             ELSE 0
                                                    END
                                                END,
                                            seasons.is_airing
                                        )
                                        THEN coalesce(
                                            CASE
                                                WHEN max(e.simkl_id) IS NOT NULL
                                                    THEN CASE
                                                             WHEN max(e.air_date) > datetime('{now}')
                                                                 THEN 1
                                                             ELSE 0
                                                    END
                                                END,
                                            seasons.is_airing
                                        )
                                    ELSE 0
                                    END as is_airing,
                                -- Live counts from the season's episode rows (rows are no longer
                                -- pruned for library shows, so no MAX() with the stale value).
                                COALESCE(
                                    sum(
                                        CASE
                                            WHEN e.air_date IS NULL
                                                OR datetime(e.air_date) < datetime('{now}')
                                                THEN 1
                                            ELSE 0
                                            END
                                    ),
                                    0
                                ) AS episode_count,
                                COALESCE(
                                    sum(
                                        CASE
                                            WHEN e.watched > 0
                                                AND (
                                                    e.air_date IS NULL
                                                    OR datetime(e.air_date) < datetime('{now}')
                                                )
                                                THEN 1
                                            ELSE 0
                                            END
                                    ),
                                    0
                                ) AS watched_episodes,
                                CASE
                                    WHEN coalesce(
                                            CASE
                                                WHEN max(e.simkl_id) IS NOT NULL
                                                    THEN sum(
                                                        CASE
                                                            WHEN e.watched == 0
                                                                    AND (
                                                                        e.air_date IS NULL
                                                                        OR datetime(e.air_date) < datetime('{now}')
                                                                    )
                                                                THEN 1
                                                            ELSE 0
                                                            END
                                                    )
                                                END,
                                            seasons.unwatched_episodes
                                        ) IS NOT NULL
                                        THEN coalesce(
                                            CASE
                                                WHEN max(e.simkl_id) IS NOT NULL
                                                    THEN sum(
                                                        CASE
                                                            WHEN e.watched == 0
                                                                    AND (
                                                                        e.air_date IS NULL
                                                                        OR datetime(e.air_date) < datetime('{now}')
                                                                    )
                                                                THEN 1
                                                            ELSE 0
                                                            END
                                                    )
                                                END,
                                            seasons.unwatched_episodes
                                        )
                                    ELSE 0
                                    END AS unwatched_episodes,
                                CASE
                                    WHEN max(e.simkl_id) IS NOT NULL
                                        THEN max(e.last_watched_at)
                                    ELSE seasons.last_watched_at
                                    END AS last_watched_at
                         FROM episodes AS e
                         WHERE e.simkl_show_id = seasons.simkl_show_id
                           AND e.season = seasons.season)
            WHERE EXISTS(
                SELECT 1
                FROM episodes AS ep
                WHERE ep.simkl_show_id = seasons.simkl_show_id
                  AND ep.season = seasons.season
            )
            {where_restriction_clause}
            """
        )

    def clean_orphaned_metadata(self):
        media_meta_types = {
            "movies": ["simkl", "tmdb", "tvdb", "imdb", "fanart"],
            "episodes": ["simkl", "tmdb", "tvdb", "imdb", "fanart"],
            "seasons": ["simkl", "tmdb", "tvdb", "fanart"],
            "shows": ["simkl", "tmdb", "tvdb", "imdb", "fanart"],
        }
        for media_type in media_meta_types:
            for meta_type in media_meta_types[media_type]:
                if meta_type == "fanart":
                    self.execute_sql(self._clean_orphaned_fanart_metadata_query(media_type))
                else:
                    self.execute_sql(self._clean_orphaned_metadata_query(media_type, meta_type))

    def _clean_orphaned_metadata_query(self, media_type, meta_type):
        if media_type == "seasons" and meta_type == "simkl":
            from resources.lib.simkl.ids import season_meta_id_sql

            join_expr = f"{season_meta_id_sql('media')} = meta.id"
            return f'''
            DELETE
            FROM {media_type}_meta
            WHERE type = '{meta_type}'
              AND id IN (SELECT meta.id
                         FROM {media_type}_meta AS meta
                LEFT JOIN {media_type} AS media
                         ON {join_expr}
                         WHERE meta.type = '{meta_type}'
                           AND media.simkl_show_id IS NULL)
        '''
        return f'''
            DELETE
            FROM {media_type}_meta
            WHERE type = '{meta_type}'
              AND id IN (SELECT id
                         FROM {media_type}_meta AS meta
                LEFT JOIN {media_type} AS media
                         ON media.{meta_type}_id = meta.id
                         WHERE meta.type = '{meta_type}'
                           AND media.{meta_type}_id IS NULL)
        '''

    def _clean_orphaned_fanart_metadata_query(self, media_type):
        if media_type == "movies":
            return f'''
                DELETE
                FROM {media_type}_meta
                WHERE type = 'fanart'
                  AND id IN (SELECT id
                             FROM {media_type}_meta AS meta
                                      LEFT JOIN {media_type} AS media ON media.imdb_id = meta.id OR media.tmdb_id = meta.id
                             WHERE meta.type = 'fanart'
                               AND media.imdb_id IS NULL
                               AND media.tmdb_id IS NULL)
            '''

        return f'''
            DELETE
            FROM {media_type}_meta
            WHERE type = 'fanart'
              AND id IN (SELECT id
                         FROM {media_type}_meta AS meta
                                  LEFT JOIN {media_type} AS media ON media.tvdb_id = meta.id
                         WHERE meta.type = 'fanart'
                           AND media.tvdb_id IS NULL)
        '''

    @property
    def upsert_movie_query(self):
        return """
                WITH new(simkl_id, info, art, cast, watched, air_date,
                         last_updated, tmdb_id, tvdb_id, imdb_id, meta_hash, args,
                         last_watched_at, user_rating, simkl_status,
                         needs_update
                    ) AS (values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, FALSE))
                INSERT
                INTO movies(simkl_id, info, art, cast, watched, air_date,
                            last_updated, tmdb_id, tvdb_id, imdb_id, meta_hash, args,
                            last_watched_at, user_rating, simkl_status,
                            needs_update)
                SELECT simkl_id,
                       info,
                       art,
                       [cast],
                       coalesce(watched, 0),
                       air_date,
                       coalesce(last_updated, '1970-01-01T00:00:00'),
                       tmdb_id,
                       tvdb_id,
                       imdb_id,
                       meta_hash,
                       coalesce(args, FALSE),
                       last_watched_at,
                       user_rating,
                       simkl_status,
                       needs_update
                FROM new
                WHERE TRUE
                ON CONFLICT(simkl_id) DO UPDATE
                    SET (info, art, cast, watched, air_date,
                            last_updated, tmdb_id, tvdb_id, imdb_id, meta_hash,
                            args, last_watched_at, user_rating, simkl_status,
                            needs_update) = (SELECT coalesce(new.info, old.info),
                                                    coalesce(new.art, old.art),
                                                    coalesce(new.cast, old.cast),
                                                    coalesce(new.watched, old.watched),
                                                    coalesce(new.air_date, old.air_date),
                                                    coalesce(new.last_updated, old.last_updated),
                                                    coalesce(new.tmdb_id, old.tmdb_id),
                                                    coalesce(new.tvdb_id, old.tvdb_id),
                                                    coalesce(new.imdb_id, old.imdb_id),
                                                    coalesce(new.meta_hash, old.meta_hash),
                                                    coalesce(new.args, old.args),
                                                    coalesce(new.last_watched_at, old.last_watched_at),
                                                    coalesce(new.user_rating, old.user_rating),
                                                    coalesce(new.simkl_status, old.simkl_status),
                                                    CASE
                                                        WHEN new.info IS NOT NULL THEN FALSE
                                                        ELSE coalesce(old.needs_update, FALSE)
                                                        END AS needs_update
                                             FROM new
                                                      LEFT JOIN movies AS old
                                                                ON old.simkl_id = new.simkl_id)
                """

    @property
    def upsert_show_query(self):
        return """
            WITH new(simkl_id, info, art, cast, air_date, last_updated,
                     tmdb_id, tvdb_id, imdb_id, meta_hash,
                     season_count, episode_count,
                     args, is_airing,
                     last_watched_at, user_rating, simkl_status, catalog,
                     needs_update, needs_milling)
                     AS (VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, FALSE, TRUE))
            INSERT
            INTO shows(simkl_id, info, art, cast, air_date, last_updated,
                       tmdb_id, tvdb_id, imdb_id, meta_hash,
                       season_count, episode_count,
                       args, is_airing,
                       last_watched_at, user_rating, simkl_status, catalog,
                       needs_update, needs_milling)
            SELECT simkl_id,
                   info,
                   art,
                   [cast],
                   air_date,
                   coalesce(last_updated, '1970-01-01T00:00:00'),
                   tmdb_id,
                   tvdb_id,
                   imdb_id,
                   meta_hash,
                   coalesce(season_count, 0),
                   coalesce(episode_count, 0),
                   coalesce(args, FALSE),
                   is_airing,
                   last_watched_at,
                   user_rating,
                   simkl_status,
                   catalog,
                   needs_update,
                   needs_milling
            FROM new
            WHERE TRUE
            ON CONFLICT(simkl_id) DO UPDATE
                SET (info, art, cast, air_date, last_updated,
                        tmdb_id, tvdb_id, imdb_id, meta_hash,
                        season_count, episode_count, watched_episodes, unwatched_episodes,
                        args, is_airing,
                        last_watched_at, user_rating, simkl_status, catalog,
                        needs_update,
                        needs_milling) = (SELECT coalesce(new.info, old.info),
                                                 coalesce(new.art, old.art),
                                                 coalesce(new.cast, old.cast),
                                                 coalesce(new.air_date, old.air_date),
                                                 coalesce(new.last_updated, old.last_updated),
                                                 coalesce(new.tmdb_id, old.tmdb_id),
                                                 coalesce(new.tvdb_id, old.tvdb_id),
                                                 coalesce(new.imdb_id, old.imdb_id),
                                                 coalesce(new.meta_hash, old.meta_hash),
                                                 coalesce(new.season_count, old.season_count),
                                                 coalesce(new.episode_count, old.episode_count),
                                                 coalesce(old.watched_episodes, 0),
                                                 coalesce(old.unwatched_episodes, 0),
                                                 coalesce(new.args, old.args),
                                                 coalesce(new.is_airing, old.is_airing),
                                                 coalesce(new.last_watched_at, old.last_watched_at),
                                                 coalesce(new.user_rating, old.user_rating),
                                                 coalesce(new.simkl_status, old.simkl_status),
                                                 coalesce(old.catalog, new.catalog),
                                                 CASE
                                                     WHEN new.info IS NOT NULL THEN FALSE
                                                     ELSE coalesce(old.needs_update, FALSE)
                                                     END AS needs_update,
                                                 CASE
                                                     WHEN old.needs_milling THEN old.needs_milling
                                                     ELSE CASE
                                                              WHEN Datetime(coalesce(old.last_updated, 0))
                                                                  < Datetime(new.last_updated)
                                                                  THEN TRUE
                                                              ELSE FALSE END
                                                     END AS needs_milling
                                          FROM new
                                                   LEFT JOIN shows AS old
                                                             on old.simkl_id = new.simkl_id)
            """

    @property
    def upsert_season_query(self):
        return """
            WITH new(simkl_show_id, info, art, cast,
                     air_date, last_updated,
                     tmdb_id, tvdb_id, meta_hash, episode_count,
                     season, args,
                     last_watched_at, user_rating, catalog,
                     needs_update) AS (VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, TRUE))
            INSERT
            INTO seasons(simkl_show_id, info, art, cast,
                         air_date, last_updated,
                         tmdb_id, tvdb_id, meta_hash, episode_count,
                         season, args,
                         last_watched_at, user_rating, catalog,
                         needs_update)
            SELECT simkl_show_id,
                   info,
                   art,
                   [cast],
                   air_date,
                   coalesce(last_updated, '1970-01-01T00:00:00'),
                   tmdb_id,
                   tvdb_id,
                   meta_hash,
                   coalesce(episode_count, 0),
                   season,
                   coalesce(args, FALSE),
                   last_watched_at,
                   user_rating,
                   catalog,
                   needs_update
            FROM new
            WHERE TRUE
            ON CONFLICT(simkl_show_id, season) DO UPDATE
                SET (info, art, cast,
                        air_date, last_updated,
                        tmdb_id, tvdb_id, meta_hash, episode_count,
                        args,
                        last_watched_at, user_rating, catalog,
                        needs_update) = (SELECT coalesce(new.info, old.info),
                                                coalesce(new.art, old.art),
                                                coalesce(new.cast, old.cast),
                                                coalesce(new.air_date, old.air_date),
                                                coalesce(new.last_updated, old.last_updated),
                                                coalesce(new.tmdb_id, old.tmdb_id),
                                                coalesce(new.tvdb_id, old.tvdb_id),
                                                coalesce(new.meta_hash, old.meta_hash),
                                                coalesce(new.episode_count, old.episode_count),
                                                coalesce(new.args, old.args),
                                                coalesce(new.last_watched_at, old.last_watched_at),
                                                coalesce(new.user_rating, old.user_rating),
                                                coalesce(old.catalog, new.catalog),
                                                CASE
                                                    WHEN old.needs_update
                                                        THEN CASE
                                                                 WHEN new.info != old.info
                                                                     OR new.art != old.art
                                                                     OR new.cast != old.cast
                                                                     THEN FALSE
                                                                 ELSE old.needs_update END
                                                    ELSE CASE
                                                             WHEN Datetime(coalesce(old.last_updated, 0))
                                                                 < Datetime(new.last_updated)
                                                                 THEN TRUE
                                                             ELSE FALSE END
                                                    END AS needs_update
                                         FROM new
                                                  LEFT JOIN seasons AS old
                                                            ON old.simkl_show_id = new.simkl_show_id
                                                                AND old.season = new.season)
            """

    @property
    def upsert_episode_query(self):
        return """
            WITH new(simkl_id, simkl_show_id,
                     watched,
                     air_date, last_updated,
                     season, number,
                     tmdb_id, tvdb_id, imdb_id,
                     info, art, cast,
                     args, last_watched_at,
                     user_rating, meta_hash, catalog,
                     needs_update) AS (VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, TRUE))
            INSERT
            INTO episodes(simkl_id, simkl_show_id,
                          watched,
                          air_date, last_updated,
                          season, number,
                          tmdb_id, tvdb_id, imdb_id,
                          info, art, cast,
                          args, last_watched_at,
                          user_rating, meta_hash, catalog, needs_update)
            SELECT simkl_id,
                   simkl_show_id,
                   coalesce(watched, 0),
                   air_date,
                   coalesce(last_updated, '1970-01-01T00:00:00'),
                   season,
                   number,
                   tmdb_id,
                   tvdb_id,
                   imdb_id,
                   info,
                   art,
                   [cast],
                   coalesce(args, FALSE),
                   last_watched_at,
                   user_rating,
                   meta_hash,
                   catalog,
                   needs_update
            FROM new
            WHERE TRUE
            ON CONFLICT(simkl_show_id, season, number) DO UPDATE
                SET (simkl_id,
                        watched,
                        air_date, last_updated,
                        tmdb_id, tvdb_id, imdb_id,
                        info, art, cast,
                        args, last_watched_at,
                        user_rating, meta_hash, catalog,
                        needs_update) = (SELECT new.simkl_id,
                                                MAX(coalesce(new.watched, 0), coalesce(old.watched, 0)),
                                                coalesce(new.air_date, old.air_date),
                                                coalesce(new.last_updated, old.last_updated),
                                                coalesce(new.tmdb_id, old.tmdb_id),
                                                coalesce(new.tvdb_id, old.tvdb_id),
                                                coalesce(new.imdb_id, old.imdb_id),
                                                coalesce(new.info, old.info),
                                                coalesce(new.art, old.art),
                                                coalesce(new.cast, old.cast),
                                                coalesce(new.args, old.args),
                                                coalesce(new.last_watched_at, old.last_watched_at),
                                                coalesce(new.user_rating, old.user_rating),
                                                coalesce(new.meta_hash, old.meta_hash),
                                                coalesce(old.catalog, new.catalog),
                                                CASE
                                                    WHEN old.needs_update
                                                        THEN CASE
                                                                 WHEN new.info <> old.info
                                                                     OR new.art <> old.art
                                                                     OR new.cast <> old.cast
                                                                     THEN FALSE
                                                                 ELSE old.needs_update END
                                                    ELSE CASE
                                                             WHEN
                                                                     Datetime(coalesce(old.last_updated, 0))
                                                                     < Datetime(new.last_updated)
                                                                 THEN TRUE
                                                             ELSE FALSE END
                                                    END AS needs_update
                                         FROM new
                                                  LEFT JOIN episodes AS old
                                                            ON old.simkl_show_id = new.simkl_show_id
                                                                AND old.season = new.season
                                                                AND old.number = new.number)
            """
