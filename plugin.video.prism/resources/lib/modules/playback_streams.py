"""Per-stream subtitle selection during playback."""
from __future__ import annotations

import time
from typing import Any

import xbmc
import xbmcgui

from resources.lib.modules import locale_playback
from resources.lib.modules.globals import g

_NAME_LANGUAGE_CODES = {
    "english": "eng",
    "arabic": "ara",
    "french": "fre",
    "german": "ger",
    "italian": "ita",
    "portuguese": "por",
    "russian": "rus",
    "spanish": "spa",
    "japanese": "jpn",
}

# Kodi's ISO 639-2 codes are bibliographic. Files often use the terminology code.
_ISO639_2_CANONICAL = {
    "fra": "fre",
    "deu": "ger",
    "nld": "dut",
    "ces": "cze",
    "ell": "gre",
    "slk": "slo",
    "zho": "chi",
    "sqi": "alb",
    "hye": "arm",
    "eus": "baq",
    "mya": "bur",
    "kat": "geo",
    "isl": "ice",
    "mkd": "mac",
    "mri": "mao",
    "msa": "may",
    "ron": "rum",
    "bod": "tib",
    "cym": "wel",
    "fas": "per",
}

KEYWORD_OFF = "off"
KEYWORD_DIALOG = "dialog"
KEYWORD_SIGNS_SONGS = "signs_songs"
KEYWORD_CUSTOM = "custom"

KEYWORD_MODES = (KEYWORD_OFF, KEYWORD_DIALOG, KEYWORD_SIGNS_SONGS, KEYWORD_CUSTOM)

KEYWORD_SETTING = "playback.anime.subtitlekeyword"
CUSTOM_KEYWORD_SETTING = "playback.anime.subtitlekeyword.custom"
LEGACY_SIGNS_SONGS_SETTING = "playback.anime.signsandsongs"

DIALOG_KEYWORDS = (
    "dialogue",
    "dialog",
    "full subtitle",
    "full subs",
)

SIGNS_SONGS_KEYWORDS = (
    "signs & songs",
    "signs and songs",
    "sign & song",
    "sign and song",
    "signs/songs",
    "signs",
    "songs",
    "s&s",
    "snh",
    "forced",
)

KEYWORD_LABEL_IDS = {
    KEYWORD_OFF: 31061,
    KEYWORD_DIALOG: 31062,
    KEYWORD_SIGNS_SONGS: 31057,
    KEYWORD_CUSTOM: 31064,
}


def _ensure_keyword_migration() -> None:
    if g.get_setting(KEYWORD_SETTING) is not None:
        return
    if g.get_bool_setting(LEGACY_SIGNS_SONGS_SETTING, False):
        g.set_setting(KEYWORD_SETTING, KEYWORD_SIGNS_SONGS)
    else:
        g.set_setting(KEYWORD_SETTING, KEYWORD_OFF)


def get_subtitle_keyword_mode() -> str:
    _ensure_keyword_migration()
    mode = (g.get_setting(KEYWORD_SETTING, KEYWORD_OFF) or KEYWORD_OFF).strip().lower()
    if mode in KEYWORD_MODES:
        return mode
    if mode in ("signs", "signsandsongs", "signs_and_songs"):
        return KEYWORD_SIGNS_SONGS
    return KEYWORD_OFF


def set_subtitle_keyword_mode(mode: str) -> None:
    normalized = (mode or KEYWORD_OFF).strip().lower()
    if normalized not in KEYWORD_MODES:
        normalized = KEYWORD_OFF
    g.set_setting(KEYWORD_SETTING, normalized)


def cycle_subtitle_keyword_mode() -> str:
    current = get_subtitle_keyword_mode()
    index = KEYWORD_MODES.index(current)
    next_mode = KEYWORD_MODES[(index + 1) % len(KEYWORD_MODES)]
    set_subtitle_keyword_mode(next_mode)
    return next_mode


def get_custom_subtitle_keyword() -> str:
    return (g.get_setting(CUSTOM_KEYWORD_SETTING, "") or "").strip()


def set_custom_subtitle_keyword(value: str) -> None:
    g.set_setting(CUSTOM_KEYWORD_SETTING, (value or "").strip())


def subtitle_keyword_label(mode: str | None = None) -> str:
    mode = mode or get_subtitle_keyword_mode()
    if mode == KEYWORD_CUSTOM:
        custom = get_custom_subtitle_keyword()
        if custom:
            return custom
    message_id = KEYWORD_LABEL_IDS.get(mode, KEYWORD_LABEL_IDS[KEYWORD_OFF])
    return g.get_language_string(message_id)


def keyword_mode_active(mode: str | None = None) -> bool:
    return (mode or get_subtitle_keyword_mode()) != KEYWORD_OFF


def keyword_filter_options() -> tuple[tuple[str, str], ...]:
    """Return (label, mode) pairs for the locale picker (excludes Off)."""
    return tuple(
        (subtitle_keyword_label(mode), mode)
        for mode in KEYWORD_MODES
        if mode != KEYWORD_OFF
    )


def reset_anime_stream_settings() -> None:
    set_subtitle_keyword_mode(KEYWORD_OFF)
    set_custom_subtitle_keyword("")


def _keywords_for_mode(mode: str) -> tuple[str, ...]:
    if mode == KEYWORD_DIALOG:
        return DIALOG_KEYWORDS
    if mode == KEYWORD_SIGNS_SONGS:
        return SIGNS_SONGS_KEYWORDS
    if mode == KEYWORD_CUSTOM:
        custom = get_custom_subtitle_keyword()
        return (custom.lower(),) if custom else ()
    return ()


def _subtitle_name_matches_keywords(name: str, keywords: tuple[str, ...]) -> bool:
    if not keywords:
        return False
    lower = (name or "").lower()
    return any(keyword in lower for keyword in keywords if keyword)


def _active_video_player_id() -> int:
    players = g.json_rpc("Player.GetActivePlayers")
    if isinstance(players, list):
        for entry in players:
            if isinstance(entry, dict) and entry.get("type") == "video":
                return int(entry["playerid"])
    return 1


def _get_player_properties(player_id: int) -> dict[str, Any]:
    result = g.json_rpc(
        "Player.GetProperties",
        {
            "playerid": player_id,
            "properties": [
                "subtitles",
                "currentsubtitle",
                "subtitleenabled",
                "audiostreams",
                "currentaudiostream",
            ],
        },
    )
    return result if isinstance(result, dict) else {}


def _canonical_language_code(code: str) -> str:
    lowered = code.strip().lower()
    return _ISO639_2_CANONICAL.get(lowered, lowered)


def _language_code(value: str | None) -> str | None:
    if not value:
        return None
    normalized = str(value).strip().lower()
    if normalized in ("none", "forced_only", "original", "default", "mediadefault"):
        return None
    if len(normalized) == 3 and normalized.isalpha():
        return _canonical_language_code(normalized)
    code = xbmc.convertLanguage(value, xbmc.ISO_639_2)
    if code:
        return _canonical_language_code(code)
    code = xbmc.convertLanguage(value, xbmc.ISO_639_1)
    if code:
        return _canonical_language_code(code)
    return None


def _kodi_stream_index(stream: dict, *, fallback: int | None = None) -> int:
    """Return the index Kodi expects for setSubtitleStream."""
    index = stream.get("index")
    if index is not None:
        return int(index)
    if fallback is not None:
        return int(fallback)
    return 0


def _find_keyword_stream(subtitle_streams: list[dict], keywords: tuple[str, ...]) -> int | None:
    for position, stream in enumerate(subtitle_streams):
        if not isinstance(stream, dict):
            continue
        if _subtitle_name_matches_keywords(stream.get("name") or "", keywords):
            return _kodi_stream_index(stream, fallback=position)
    return None


def _language_code_from_name(name: str | None) -> str | None:
    lower = (name or "").lower()
    if not lower:
        return None
    for keyword, code in _NAME_LANGUAGE_CODES.items():
        if keyword in lower:
            return code
    return None


def _stream_language_code(stream: dict) -> str | None:
    raw = (stream.get("language") or "").strip().lower()
    if raw and raw not in ("und", "unknown", "none"):
        if len(raw) == 3 and raw.isalpha():
            return _canonical_language_code(raw)
        code = _language_code(raw)
        if code:
            return code
    return _language_code_from_name(stream.get("name"))


def _find_language_stream(subtitle_streams: list[dict], language_code: str | None) -> int | None:
    """Prefer a non-forced track of the language, then a forced track of that language."""
    if not language_code:
        return None
    forced_index = None
    for position, stream in enumerate(subtitle_streams):
        if not isinstance(stream, dict):
            continue
        if _stream_language_code(stream) != language_code:
            continue
        index = _kodi_stream_index(stream, fallback=position)
        if stream.get("isforced"):
            if forced_index is None:
                forced_index = index
            continue
        return index
    return forced_index


def _catalog_subtitle_value(catalog: str) -> str:
    if locale_playback.uses_kodi_defaults(catalog):
        value = locale_playback.get_kodi_setting_value(locale_playback.KODI_SUBTITLE_SETTING)
    else:
        value = locale_playback.get_catalog_subtitle(catalog)
    return (value or "").strip()


def _catalog_subtitle_setting(catalog: str) -> str:
    return _catalog_subtitle_value(catalog).lower()


def _any_stream_forced(subtitle_streams: list[dict]) -> bool:
    return any(isinstance(stream, dict) and stream.get("isforced") for stream in subtitle_streams)


def _current_audio_language_code(props: dict[str, Any]) -> str | None:
    audio = props.get("currentaudiostream")
    if not isinstance(audio, dict):
        return None
    return _stream_language_code(audio)


def _ui_language_code() -> str | None:
    try:
        code = xbmc.getLanguage(xbmc.ISO_639_2)
    except Exception:
        return None
    return _language_code(code)


def _resolved_subtitle_language(catalog: str, props: dict[str, Any]) -> str | None:
    """Language to select, or None when Kodi should keep its choice."""
    raw = _catalog_subtitle_value(catalog)
    setting = raw.lower()
    if setting in ("", "none", "forced_only"):
        return None
    if setting == "original":
        return _current_audio_language_code(props)
    if setting == "default":
        return _ui_language_code()
    return _language_code(raw)


def _pick_preferred_subtitle_stream(
    subtitle_streams: list[dict],
    *,
    catalog: str,
    props: dict[str, Any],
) -> int | None:
    """If a forced track exists, pick the full track of the preferred language."""
    if not _any_stream_forced(subtitle_streams):
        return None
    language_code = _resolved_subtitle_language(catalog, props)
    if not language_code:
        return None
    return _find_language_stream(subtitle_streams, language_code)


def _pick_subtitle_stream(
    subtitle_streams: list[dict],
    *,
    catalog: str,
    keyword_mode: str,
    props: dict[str, Any],
) -> int | None:
    if not subtitle_streams:
        return None

    keywords = _keywords_for_mode(keyword_mode)
    if keywords:
        match = _find_keyword_stream(subtitle_streams, keywords)
        if match is not None:
            return match

    return _pick_preferred_subtitle_stream(subtitle_streams, catalog=catalog, props=props)


def _stream_rows(props: dict[str, Any], key: str) -> list[dict]:
    return [row for row in (props.get(key) or []) if isinstance(row, dict)]


def _remembered_stream_index(
    streams: list[dict],
    *,
    name: str,
    language: str,
    forced: bool | None = None,
) -> int | None:
    """Match a saved track by name, then by language. Subtitles keep the forced kind."""
    if not streams:
        return None
    wanted_name = (name or "").strip().casefold()
    named = [
        stream
        for stream in streams
        if wanted_name and (stream.get("name") or "").strip().casefold() == wanted_name
    ]
    pool = named
    if not pool and language:
        pool = [stream for stream in streams if _stream_language_code(stream) == language]
    if not pool:
        return None
    if forced is not None:
        same_kind = [stream for stream in pool if bool(stream.get("isforced")) == forced]
        if same_kind:
            pool = same_kind
    if language:
        same_language = [stream for stream in pool if _stream_language_code(stream) == language]
        if same_language:
            pool = same_language
    return _kodi_stream_index(pool[0])


def _select_stream(player: xbmc.Player, method_name: str, stream_index: int) -> bool:
    try:
        getattr(player, method_name)(stream_index)
    except (RuntimeError, AttributeError):
        return False
    return True


def _wait_for_release_streams(player: xbmc.Player) -> dict[str, Any]:
    props: dict[str, Any] = {}
    for _attempt in range(12):
        if not player.isPlayingVideo():
            return {}
        props = _get_player_properties(_active_video_player_id())
        if _stream_rows(props, "audiostreams") or _stream_rows(props, "subtitles"):
            return props
        time.sleep(0.5)
    return props


def capture_release_tracks(item_information: dict | None) -> None:
    """Read the streams the user has settled on and store them for this release."""
    info = item_information.get("info") if isinstance(item_information, dict) else None
    if not isinstance(info, dict) or info.get("mediatype") != g.MEDIA_EPISODE:
        return
    from resources.lib.modules.last_played_source import remember_release_tracks
    from resources.lib.simkl.ids import show_id_from_info

    show_id = show_id_from_info(info)
    props = _get_player_properties(_active_video_player_id())
    audio_streams = _stream_rows(props, "audiostreams")
    subtitle_streams = _stream_rows(props, "subtitles")
    current_audio = props.get("currentaudiostream")
    if not isinstance(current_audio, dict):
        current_audio = {}
    if not current_audio and not audio_streams and not subtitle_streams:
        return

    current_subtitle = props.get("currentsubtitle")
    if not isinstance(current_subtitle, dict):
        current_subtitle = {}
    subtitles_off = props.get("subtitleenabled") is False
    remember_release_tracks(
        show_id,
        {
            "language": _stream_language_code(current_audio) or "",
            "name": (current_audio.get("name") or "").strip(),
        },
        {
            "off": subtitles_off,
            "language": "" if subtitles_off else (_stream_language_code(current_subtitle) or ""),
            "name": "" if subtitles_off else (current_subtitle.get("name") or "").strip(),
            "forced": False if subtitles_off else bool(current_subtitle.get("isforced")),
        },
    )


def _apply_remembered_release_tracks(player: xbmc.Player) -> bool:
    """Apply the saved choice for an automatic next episode. True skips the subtitle picker."""
    item = getattr(player, "item_information", None)
    info = item.get("info") if isinstance(item, dict) else None
    if not isinstance(info, dict) or info.get("mediatype") != g.MEDIA_EPISODE:
        return False
    from resources.lib.modules.last_played_source import consume_same_release_playback
    from resources.lib.modules.last_played_source import release_tracks_for_show
    from resources.lib.simkl.ids import show_id_from_info

    show_id = show_id_from_info(info)
    if not consume_same_release_playback(show_id):
        return False
    tracks = release_tracks_for_show(show_id)
    if not tracks:
        return False

    props = _wait_for_release_streams(player)
    if not props:
        return False

    audio = tracks.get("audio") if isinstance(tracks.get("audio"), dict) else {}
    audio_index = _remembered_stream_index(
        _stream_rows(props, "audiostreams"),
        name=str(audio.get("name") or ""),
        language=str(audio.get("language") or ""),
    )
    if audio_index is not None:
        _select_stream(player, "setAudioStream", audio_index)

    subtitle = tracks.get("subtitle") if isinstance(tracks.get("subtitle"), dict) else {}
    if subtitle.get("off"):
        try:
            player.showSubtitles(False)
        except RuntimeError:
            pass
        g.log("Using remembered release tracks: subtitles off", "info")
        return True

    subtitle_index = _remembered_stream_index(
        _stream_rows(props, "subtitles"),
        name=str(subtitle.get("name") or ""),
        language=str(subtitle.get("language") or ""),
        forced=bool(subtitle.get("forced")),
    )
    if subtitle_index is None:
        return False

    try:
        player.showSubtitles(True)
    except RuntimeError:
        pass
    if _select_stream(player, "setSubtitleStream", subtitle_index):
        g.log("Using remembered release tracks", "info")
        return True
    return False


def apply_anime_streams(player: xbmc.Player, *, catalog: str = "anime") -> None:
    """Select a subtitle after playback starts for movies, TV, and anime.

    An automatic next episode from the same release uses the tracks saved at
    the end of the previous file. Otherwise the anime track name filter still
    runs first, and Prism calls setSubtitleStream only when a forced track is
    present and the preferred subtitle is a language. None and Forced only
    stay with Kodi.
    """
    if _apply_remembered_release_tracks(player):
        return

    from resources.lib.modules.catalog_profiles import normalize_catalog

    catalog = normalize_catalog(catalog)
    keyword_mode = KEYWORD_OFF
    if catalog == "anime":
        mode = get_subtitle_keyword_mode()
        if keyword_mode_active(mode):
            keyword_mode = mode

    subtitle_setting = _catalog_subtitle_setting(catalog)
    # Dub preset uses Preferred subtitle None — still allow the keyword layer.
    if keyword_mode == KEYWORD_OFF and subtitle_setting in ("none", "forced_only"):
        return

    props: dict[str, Any] = {}
    subtitle_streams: list[dict] = []

    for _attempt in range(12):
        if not player.isPlayingVideo():
            return
        props = _get_player_properties(_active_video_player_id())
        subtitle_streams = [
            row for row in (props.get("subtitles") or []) if isinstance(row, dict)
        ]
        if subtitle_streams and (
            subtitle_setting != "original" or _current_audio_language_code(props)
        ):
            break
        time.sleep(0.5)

    if not subtitle_streams:
        return

    stream_index = _pick_subtitle_stream(
        subtitle_streams,
        catalog=catalog,
        keyword_mode=keyword_mode,
        props=props,
    )
    if stream_index is None:
        return

    try:
        player.showSubtitles(True)
    except RuntimeError:
        pass

    try:
        player.setSubtitleStream(stream_index)
    except RuntimeError:
        pass


def prompt_custom_subtitle_keyword() -> bool:
    """Open keyboard to edit the custom subtitle keyword."""
    current = get_custom_subtitle_keyword()
    value = xbmcgui.Dialog().input(
        g.get_language_string(31065),
        defaultt=current,
        type=xbmcgui.INPUT_ALPHANUM,
    )
    if value is None:
        return False
    set_custom_subtitle_keyword(value.strip())
    if value.strip():
        set_subtitle_keyword_mode(KEYWORD_CUSTOM)
    return True
