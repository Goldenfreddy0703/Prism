"""One-episode anime plays immediately, with Specials beside it when that list is visible."""

from __future__ import annotations

from typing import Any


def single_episode_open_mode(
    feature_count: int,
    special_count: int,
    *,
    hide_specials: bool,
) -> str:
    """play, menu, or passthrough.

    One non-special episode is the feature. Season 0 specials do not count as that feature.
    More than one feature keeps the normal season menu.
    play and menu both leave a directory row. Scraping starts only when that row is clicked,
    so the context menu can open on it.
    """
    if feature_count == 1 and special_count > 0 and not hide_specials:
        return "menu"
    if feature_count == 1:
        return "play"
    if feature_count == 0 and special_count == 1:
        return "play"
    return "passthrough"


def _row_season(row: dict[str, Any]) -> int | None:
    info = row.get("info") if isinstance(row.get("info"), dict) else {}
    for value in (row.get("season"), info.get("season"), info.get("season_number")):
        if value is None or value == "":
            continue
        try:
            return int(value)
        except (TypeError, ValueError):
            continue
    return None


def _episode_sort_key(episode: dict[str, Any]) -> int:
    info = episode.get("info") if isinstance(episode.get("info"), dict) else {}
    for value in (info.get("number"), info.get("episode"), episode.get("number")):
        if value is None or value == "":
            continue
        try:
            return int(value)
        except (TypeError, ValueError):
            continue
    return 0


def _is_special(episode: dict[str, Any]) -> bool:
    if episode.get("type") == "special" or episode.get("episode_type") == "special":
        return True
    info = episode.get("info") if isinstance(episode.get("info"), dict) else {}
    if info.get("type") == "special" or info.get("episode_type") == "special":
        return True
    return _row_season(episode) == 0 and bool(info or episode.get("mediatype") == "episode")


def _classify_raw(raw: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    features: list[dict[str, Any]] = []
    specials: list[dict[str, Any]] = []
    for episode in raw:
        if not isinstance(episode, dict):
            continue
        if episode.get("type") == "special" or episode.get("episode_type") == "special":
            specials.append(episode)
        else:
            features.append(episode)
    return features, specials


def _simkl_counts(show_info: dict[str, Any]) -> tuple[int, int] | None:
    """(episodes, specials) from Simkl detail's total_episodes / total_specials, or None for older rows."""
    try:
        return int(show_info["episode_count"]), int(show_info["total_specials"])
    except (KeyError, TypeError, ValueError):
        return None


def _show_slug(db, show_id: int) -> str | None:
    try:
        return db._meta_slug(int(show_id), "shows")
    except Exception:
        return None


def _season_episodes(db, show_id: int, season: int, show_ctx, slug: str | None) -> list[dict[str, Any]]:
    """Playable rows for one menu season. The raw tree is already cached from the click."""

    def _keep(episode: dict[str, Any]) -> bool:
        number = _row_season(episode)
        if season == 0:
            return number == 0 or _is_special(episode)
        return number is None or number == season

    from resources.lib.pipeline.drilldown_page import build_episode_menu_rows

    built = build_episode_menu_rows(
        int(show_id),
        "anime",
        int(season),
        db=db,
        show_ctx=show_ctx if isinstance(show_ctx, dict) else None,
        slug=slug,
        paint_kwargs={
            "hide_unaired": False,
            "hide_watched": False,
            "hide_specials": False,
            "skip_watch_refresh": True,
        },
    ) or []
    episodes = [episode for episode in built if isinstance(episode, dict) and _keep(episode)]
    if episodes:
        return sorted(episodes, key=_episode_sort_key)

    getter = db.get_anime_episode_list
    stored = getter(
        show_id,
        season=season,
        hide_unaired=False,
        hide_watched=False,
        hide_specials=False,
        skip_airing_refresh=True,
        skip_update=True,
    ) or []
    episodes = [episode for episode in stored if isinstance(episode, dict) and _keep(episode)]
    return sorted(episodes, key=_episode_sort_key)


def _feature_season_number(show_id: int, rows: list[dict], slug: str | None) -> int | None:
    numbers = sorted({number for number in (_row_season(row) for row in rows) if number is not None and number > 0})
    if len(numbers) == 1:
        return numbers[0]
    from resources.lib.database.simkl_sync.milling import pull_show_seasons

    seasons = pull_show_seasons(
        int(show_id),
        "anime",
        False,
        slug=slug,
        group_by_display_season=True,
    ) or []
    numbers = sorted(
        {
            int(season["season"])
            for season in seasons
            if isinstance(season, dict) and season.get("season") is not None and int(season["season"]) > 0
        }
    )
    if len(numbers) == 1:
        return numbers[0]
    return numbers[0] if numbers else None


def _open_label(show_info: dict[str, Any], show_ctx: dict[str, Any] | None) -> str:
    from resources.lib.anime.paint import menu_display_name

    fallback = None
    if isinstance(show_ctx, dict):
        fallback = show_ctx.get("title")
    if not fallback:
        fallback = show_info.get("title") or show_info.get("tvshowtitle")
    name = menu_display_name(show_info, fallback=fallback)
    return str(name or fallback or "Anime")


def _action_args(item: dict[str, Any]) -> dict[str, Any] | None:
    from resources.lib.simkl.ids import build_action_args, parse_stored_action_args

    raw = item.get("args")
    parsed = parse_stored_action_args(raw)
    if parsed is None and isinstance(raw, dict):
        parsed = raw
    if parsed is None and item.get("simkl_id") is not None:
        parsed = build_action_args(item)
    if not isinstance(parsed, dict) or parsed.get("simkl_id") is None or not parsed.get("mediatype"):
        return None
    if parsed.get("catalog") not in ("movie", "tv", "anime"):
        parsed = dict(parsed)
        parsed["catalog"] = "anime"
    return parsed


def _display_copy(
    source: dict[str, Any],
    label: str,
    show_info: dict[str, Any],
    show_art: dict[str, Any],
) -> dict[str, Any]:
    from resources.lib.simkl.field_map import real_synopsis_text

    item = dict(source)
    info = dict(item.get("info") or {})
    info["title"] = label
    info["tvshowtitle"] = label
    if not real_synopsis_text(info):
        show_text = real_synopsis_text(show_info)
        if show_text:
            info["plot"] = show_text
            info["overview"] = show_text
    art = dict(item.get("art") or {})
    for key in ("fanart", "clearlogo", "landscape", "banner", "poster"):
        if not art.get(key) and show_art.get(key):
            art[key] = show_art[key]
    item["info"] = info
    item["art"] = art
    return item


def _movie_dialog_item(
    source: dict[str, Any],
    label: str,
    show_info: dict[str, Any],
    show_art: dict[str, Any],
) -> dict[str, Any]:
    """List item for an anime film: show metadata, not the episode record."""
    item = _display_copy(source, label, show_info, show_art)
    info = item["info"]
    for key in ("season", "episode", "tvshowtitle"):
        info.pop(key, None)
    info["mediatype"] = "movie"
    info["catalog"] = "movie"
    info["title"] = label
    for key in (
        "genre",
        "genres",
        "mpaa",
        "studio",
        "country",
        "country_origin",
        "rating",
        "ratings",
        "votes",
        "year",
        "status",
        "premiered",
    ):
        if show_info.get(key):
            info[key] = show_info[key]
    return item


def _episode_menu_item(
    source: dict[str, Any],
    label: str,
    show_info: dict[str, Any],
    show_art: dict[str, Any],
) -> dict[str, Any]:
    """Playable episode row labeled with the anime title. Season and episode stay for the scrape."""
    from resources.lib.simkl.field_map import real_synopsis_text

    item = dict(source)
    info = dict(item.get("info") or {})
    info["title"] = label
    if not real_synopsis_text(info):
        show_text = real_synopsis_text(show_info)
        if show_text:
            info["plot"] = show_text
            info["overview"] = show_text
    info["tvshowtitle"] = label
    art = dict(item.get("art") or {})
    for key in ("fanart", "clearlogo", "landscape", "banner", "poster"):
        if not art.get(key) and show_art.get(key):
            art[key] = show_art[key]
    item["info"] = info
    item["art"] = art
    return item


def _add_row(name: str, item: dict[str, Any], *, action: str, playable: bool, special_sort: str) -> bool:
    from resources.lib.modules.globals import g

    args = _action_args(item)
    if not args:
        return False
    g.add_directory_item(
        name,
        action=action,
        menu_item=item,
        action_args=args,
        is_playable=playable,
        is_folder=not playable,
        special_sort=special_sort,
    )
    return True


def _film_part(item: dict[str, Any], info: dict[str, Any], show_info: dict[str, Any]) -> dict[str, Any] | None:
    """Part context when this episode is one film of a multi-film entry (Code Geass Movies, Heaven's Feel...)."""
    from resources.lib.anime.film_parts import current_episode, part_context, split_part

    show_id = item.get("simkl_show_id") or info.get("simkl_show_id") or show_info.get("simkl_id")
    if not show_id:
        return None
    from resources.lib.modules.globals import g
    from resources.lib.pipeline.drilldown_page import load_raw_episode_tree

    try:
        raw = load_raw_episode_tree(int(show_id), "anime")
    except Exception:
        g.log_stacktrace()
        return None
    # Simkl's episode list decides: the stored row can still say "Episode 2" and the count can be stale.
    episode = current_episode(raw, item.get("simkl_id") or info.get("simkl_id"), info.get("episode"))
    if episode is None:
        return None
    part = part_context(episode.get("episode"), episode.get("title"), raw)
    if part is None:
        split = split_part(episode.get("title"), raw)
        part = split if split and split["number"] else None  # number 0 is the whole special
    if part and episode.get("date"):
        info["premiered"] = str(episode["date"])[:10]
    g.log(f"Anime film show_id={show_id} episodes={len(raw)} part={part}", "info")
    return part


def _is_multi_film(features: list[dict[str, Any]]) -> bool:
    from resources.lib.anime.film_parts import part_context

    return any(part_context(e.get("episode"), e.get("title"), features) for e in features)


def _apply_film_part(info: dict[str, Any], show_info: dict[str, Any], label: str, part: dict[str, Any]) -> None:
    """Scrape part N by the series base title and its own year; keep the part title for display and filtering."""
    from resources.lib.anime.film_parts import _FILM_PREFIX, base_title, franchise_pack, shares_series_title

    base = base_title(show_info.get("title_en") or label) or label
    info["title"] = "%s: %s" % (base, part["title"])
    info["scrape_title"] = base
    info["anime_part"] = {**part, "series": shares_series_title(show_info.get("title_en") or label)}
    # Scrapers search the first aliases only, so the real titles go before Simkl's abbreviations.
    romaji = base_title(_FILM_PREFIX.sub("", show_info.get("title_romaji") or show_info.get("originaltitle") or ""))
    own = "%s %s" % (base, part["title"])
    if part.get("split"):
        # Its collections are named after the franchise, so that name is searched too.
        pack = franchise_pack(show_info)
        info["anime_part"].update(pack)
        if pack:
            info["part_title"] = pack["pack"]
    else:
        info["part_title"] = own
    aliases = [romaji] + ([] if part.get("split") else [own]) + list(info.get("aliases") or show_info.get("aliases") or [])
    info["aliases"] = list(dict.fromkeys(a for a in aliases if a))


def _reshape_as_movie(item: dict[str, Any], show_info: dict[str, Any]) -> bool:
    """Turn a loaded episode into a movie scrape item. The playback URL stays an episode."""
    from resources.lib.simkl.field_map import real_synopsis_text

    info = item.get("info")
    if not isinstance(info, dict):
        return False
    from resources.lib.anime.titles import display_name_for_row

    # This title is searched for: no "(Dub)" label or its colour tags.
    label = display_name_for_row(show_info, fallback=show_info.get("title") or show_info.get("tvshowtitle"), apply_dub=False)
    label = str(label or "Anime")
    episode_info = dict(info)
    part = _film_part(item, info, show_info)
    year = None if part else show_info.get("year")
    if not year:
        dates = (show_info.get("premiered"), show_info.get("aired"), info.get("premiered"), info.get("aired"))
        if part:  # each film of a multi-film entry has its own release year
            dates = dates[2:] + dates[:2]
        premiered = str(next((d for d in dates if d), ""))
        year = premiered[:4] if len(premiered) >= 4 and premiered[:4].isdigit() else None
    for key in ("season", "episode", "tvshowtitle", "tvshow.year"):
        info.pop(key, None)
    info["mediatype"] = "movie"
    info["catalog"] = "movie"
    info["title"] = label
    info["originaltitle"] = show_info.get("originaltitle") or label
    for key in ("title_en", "title_romaji"):
        if show_info.get(key):
            info[key] = show_info[key]
    if year:
        info["year"] = year
    show_plot = real_synopsis_text(show_info)
    if show_plot:
        info["plot"] = show_plot
        info["overview"] = show_plot
    for key in ("mpaa", "imdb_id", "tmdb_id", "aliases", "genre", "rating"):
        if show_info.get(key):
            info[key] = show_info[key]
    if part:
        _apply_film_part(info, show_info, label, part)
        if part.get("split"):
            item["episode_info"] = episode_info
    item["catalog"] = "movie"
    return True


def present_anime_movie_feature(item: dict[str, Any], show_info: dict[str, Any] | None) -> bool:
    """Scrape and resolve an anime film as a movie. Season 0 specials stay episodes."""
    if not isinstance(item, dict) or not isinstance(show_info, dict):
        return False
    from resources.lib.simkl.catalog import is_anime_film_like

    if not is_anime_film_like(show_info):
        return False
    info = item.get("info")
    if not isinstance(info, dict) or str(info.get("mediatype") or "").lower() != "episode":
        return False
    season = info.get("season", item.get("season"))
    try:
        if int(season) == 0:
            return False
    except (TypeError, ValueError):
        return False
    return _reshape_as_movie(item, show_info)


def _painted_source(db, episode: dict[str, Any]) -> dict[str, Any]:
    from resources.lib.modules.globals import g
    from resources.lib.meta.list_paint import paint_drilldown_rows

    try:
        painted = paint_drilldown_rows(
            [dict(episode)],
            "episode",
            db,
            hide_unaired=False,
            hide_watched=False,
        )
    except Exception:
        g.log_stacktrace()
        painted = []
    return painted[0] if painted else episode


def _playable_menu_item(
    source: dict[str, Any],
    label: str,
    show_info: dict[str, Any],
    show_art: dict[str, Any],
    *,
    as_movie: bool,
) -> dict[str, Any]:
    if as_movie:
        return _movie_dialog_item(source, label, show_info, show_art)
    return _episode_menu_item(source, label, show_info, show_art)


def _show_info_art(show_ctx) -> tuple[dict[str, Any], dict[str, Any]]:
    show_info: dict[str, Any] = {}
    show_art: dict[str, Any] = {}
    if isinstance(show_ctx, dict):
        if isinstance(show_ctx.get("show_info"), dict):
            show_info = show_ctx["show_info"]
        if isinstance(show_ctx.get("show_art"), dict):
            show_art = show_ctx["show_art"]
    return show_info, show_art


def _open_mode(counts: tuple[int, int], show_info: dict[str, Any], hide_specials: bool) -> str:
    """single_episode_open_mode, except an anime film always plays: its specials are extras, reached via the context menu."""
    from resources.lib.simkl.catalog import is_anime_film_like

    mode = single_episode_open_mode(*counts, hide_specials=hide_specials)
    if mode == "menu" and is_anime_film_like(show_info):
        return "play"
    return mode


def specials_context_item(show_id: int, info: dict[str, Any] | None) -> tuple[str, str] | None:
    """("Specials", RunPlugin-able builtin) for an anime film row that has Simkl extras, else None."""
    counts = _simkl_counts(info or {})
    if not counts or counts[0] != 1 or counts[1] <= 0:
        return None
    from resources.lib.modules.globals import g

    if g.get_bool_setting("general.hideSpecials"):
        return None
    args = {"catalog": "anime", "mediatype": "season", "season": 0, "simkl_id": int(show_id)}
    url = g.create_url(g.BASE_URL, {"action": "seasonEpisodes", "action_args": args})
    import xbmc

    return xbmc.getLocalizedString(20381) or "Specials", f"ActivateWindow(Videos,{url},return)"


def list_row_plays_directly(info: dict[str, Any] | None) -> bool:
    """True when Simkl's totals say this anime is one playable item (list rows open it with playSingleAnime)."""
    if not isinstance(info, dict):
        return False
    counts = _simkl_counts(info)
    if counts is None:
        return False
    from resources.lib.modules.globals import g

    hide_specials = bool(g.get_bool_setting("general.hideSpecials"))
    return _open_mode(counts, info, hide_specials) == "play"


def _resolve_feature(show_id: int, rows: list[dict], show_ctx, db) -> tuple[str, str, dict[str, Any]] | None:
    """(mode, label, playable feature item) for a one-episode anime, or None for the normal season menu."""
    show_info, show_art = _show_info_art(show_ctx)

    from resources.lib.modules.globals import g
    from resources.lib.pipeline.drilldown_page import load_raw_episode_tree
    from resources.lib.simkl.catalog import is_anime_film_like

    hide_specials = bool(g.get_bool_setting("general.hideSpecials"))
    counts = _simkl_counts(show_info)
    if counts is not None and _open_mode(counts, show_info, hide_specials) == "passthrough":
        return None  # Simkl's totals already say "season menu": skip the episode tree load

    slug = _show_slug(db, int(show_id))
    try:
        raw = load_raw_episode_tree(int(show_id), "anime", slug=slug, db=db) or []
    except Exception:
        g.log_stacktrace()
        return None
    features, specials = _classify_raw(raw)
    if counts is None:
        counts = (len(features), len(specials))
    elif counts[0] == 1 and _is_multi_film(features):
        # Sync used to store 1 for every completed film, trilogies included: correct the row, open the menu.
        db.patch_stored_info("shows", int(show_id), {"episode_count": len(features)}, create=False)
        return None
    from resources.lib.anime.film_parts import split_part
    from resources.lib.simkl.catalog import is_anime_movie_info

    if split_part(None, features) and not is_anime_movie_info(show_info):
        return None  # Hanamonogatari: Simkl counts one special but also lists its five episodes
    mode = _open_mode(counts, show_info, hide_specials)
    if mode == "passthrough":
        return None

    g.log(
        f"Single episode open show_id={show_id} mode={mode} features={counts[0]} specials={counts[1]}",
        "info",
    )
    label = _open_label(show_info, show_ctx if isinstance(show_ctx, dict) else None)
    play_special = counts[0] == 0
    try:
        if play_special:
            episodes = _season_episodes(db, int(show_id), 0, show_ctx, slug)
        else:
            feature_season = _feature_season_number(int(show_id), rows or [], slug)
            if feature_season is None:
                return None
            episodes = _season_episodes(db, int(show_id), feature_season, show_ctx, slug)
    except Exception:
        g.log_stacktrace()
        return None
    if not episodes:
        return None

    source = _painted_source(db, episodes[0])
    feature_item = _playable_menu_item(
        source,
        label,
        show_info,
        show_art,
        as_movie=is_anime_film_like(show_info) and not play_special,
    )
    return mode, label, feature_item


def single_play_action_args(show_id: int) -> dict[str, Any] | None:
    """getSources args for the one playable item of an anime, or None when it needs the season menu."""
    from resources.lib.database.session import get_sync_database
    from resources.lib.meta.list_paint import load_show_menu_context

    resolved = _resolve_feature(int(show_id), [], load_show_menu_context(int(show_id)), get_sync_database())
    if resolved is None or resolved[0] != "play":
        return None
    return _action_args(resolved[2])


def render_single_episode_open(show_id: int, rows: list[dict], show_ctx, db, *, catalog: str) -> bool:
    """Show one playable row, or Specials beside it. False leaves the season menu alone."""
    if catalog != "anime":
        return False
    resolved = _resolve_feature(show_id, rows, show_ctx, db)
    if resolved is None:
        return False
    mode, label, feature_item = resolved
    from resources.lib.modules.globals import g

    if mode == "menu":
        specials_row = next((row for row in rows or [] if isinstance(row, dict) and _row_season(row) == 0), None)
        if specials_row is None:
            return False
        specials_info = specials_row.get("info") if isinstance(specials_row.get("info"), dict) else {}
        specials_name = str(specials_info.get("title") or "Specials")
        if not _add_row(
            specials_name,
            specials_row,
            action="seasonEpisodes",
            playable=False,
            special_sort="top",
        ):
            return False
    if not _add_row(label, feature_item, action="getSources", playable=True, special_sort="bottom"):
        g.close_directory(g.CONTENT_SEASON, sort=False)
        return True

    g.close_directory(g.CONTENT_SEASON, sort=False)
    return True
