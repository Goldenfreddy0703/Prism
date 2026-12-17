"""MDBList Media Info Batch client (calendar gap-fill). The simkl_cdn.db builder keeps its own copy."""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from email.message import Message
from typing import Any

MDBLIST_BASE = "https://api.mdblist.com"
DEFAULT_BATCH_SIZE = 200  # MDBList Media Info Batch max per request
DEFAULT_SLEEP = 0.75
USER_AGENT = "plugin.video.prism/simkl-discover-builder"


@dataclass(frozen=True)
class MdblistRateLimitState:
    limit: int | None = None
    remaining: int | None = None
    reset: int | None = None
    retry_after: int | None = None


@dataclass(frozen=True)
class MdblistBatchResponse:
    items: list[dict[str, Any]]
    rate_limit: MdblistRateLimitState


class MdblistRateLimitError(Exception):
    """Daily MDBList API quota exceeded (HTTP 429)."""

    def __init__(self, message: str, *, state: MdblistRateLimitState | None = None) -> None:
        super().__init__(message)
        self.state = state or MdblistRateLimitState()


def _header_int(headers: Message | Any, name: str) -> int | None:
    raw = headers.get(name) if headers is not None else None
    if raw is None:
        return None
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        return None


def _parse_rate_limit_headers(headers: Message | Any) -> MdblistRateLimitState:
    return MdblistRateLimitState(
        limit=_header_int(headers, "X-RateLimit-Limit"),
        remaining=_header_int(headers, "X-RateLimit-Remaining"),
        reset=_header_int(headers, "X-RateLimit-Reset"),
        retry_after=_header_int(headers, "Retry-After"),
    )


def resolve_mdblist_api_key(explicit: str | None = None) -> str:
    if explicit:
        return explicit
    from resources.lib.meta.provider_settings import mdblist_calendar_enabled

    if not mdblist_calendar_enabled():
        return ""
    try:
        from resources.lib.database.keys import get_api_key

        key = get_api_key("MDBList")
        if key:
            return key
    except Exception:
        pass
    return ""


def _parse_int_id(raw: Any) -> int | None:
    if raw is None:
        return None
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        return None


def _non_empty_str(v: Any) -> str | None:
    if v is None:
        return None
    if isinstance(v, str) and not v.strip():
        return None
    return str(v)


def _imdb_id(raw: Any) -> str | None:
    s = _non_empty_str(raw)
    if not s:
        return None
    s = s.strip().lower()
    return s if s.startswith("tt") else None


def _mdblist_id(raw: Any) -> str | None:
    s = _non_empty_str(raw)
    return s.strip() if s else None


def lookup_target(catalog: str, ids: dict[str, Any]) -> tuple[str, str, str | int] | None:
    if catalog == "movie":
        candidates = [
            ("tmdb", "movie", _parse_int_id(ids.get("tmdb"))),
            ("imdb", "movie", _imdb_id(ids.get("imdb"))),
            ("tvdb", "movie", _parse_int_id(ids.get("tvdb"))),
            ("simkl", "movie", _parse_int_id(ids.get("simkl") or ids.get("simkl_id"))),
            ("mdblist", "movie", _mdblist_id(ids.get("mdblist"))),
        ]
    elif catalog == "tv":
        candidates = [
            ("tmdb", "show", _parse_int_id(ids.get("tmdb"))),
            ("tvdb", "show", _parse_int_id(ids.get("tvdb"))),
            ("imdb", "show", _imdb_id(ids.get("imdb"))),
            ("simkl", "show", _parse_int_id(ids.get("simkl") or ids.get("simkl_id"))),
            ("mdblist", "show", _mdblist_id(ids.get("mdblist"))),
        ]
    elif catalog == "anime":
        candidates = [
            ("mal", "any", _parse_int_id(ids.get("mal"))),
            ("tmdb", "show", _parse_int_id(ids.get("tmdb"))),
            ("tvdb", "show", _parse_int_id(ids.get("tvdb"))),
            ("imdb", "show", _imdb_id(ids.get("imdb"))),
            ("mdblist", "any", _mdblist_id(ids.get("mdblist"))),
        ]
    else:
        return None

    for provider, media_type, lookup_id in candidates:
        if lookup_id is not None:
            return (provider, media_type, lookup_id)
    return None


def response_lookup_id(provider: str, ids_obj: dict[str, Any]) -> str | int | None:
    if provider == "tmdb":
        return _parse_int_id(ids_obj.get("tmdb"))
    if provider == "mal":
        return _parse_int_id(ids_obj.get("mal"))
    if provider == "imdb":
        return _imdb_id(ids_obj.get("imdb"))
    if provider == "tvdb":
        return _parse_int_id(ids_obj.get("tvdb"))
    if provider == "simkl":
        return _parse_int_id(ids_obj.get("simkl"))
    if provider == "mdblist":
        return _mdblist_id(ids_obj.get("mdblist"))
    return None


def mdblist_ratings_to_map(ratings: list[dict[str, Any]] | None) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if not ratings:
        return out
    for entry in ratings:
        if not isinstance(entry, dict):
            continue
        src = entry.get("source")
        if not src:
            continue
        out[str(src)] = {
            "rating": entry.get("value"),
            "score": entry.get("score"),
            "votes": entry.get("votes"),
        }
    return out


def mdblist_batch_response(
    api_key: str,
    provider: str,
    media_type: str,
    ids: list[str | int],
    *,
    timeout: float = 120.0,
    retries: int = 3,
) -> MdblistBatchResponse:
    """POST Media Info Batch — one API request for up to 200 ids (see mdblist.apib)."""
    if not ids or not api_key:
        return MdblistBatchResponse(items=[], rate_limit=MdblistRateLimitState())
    url = f"{MDBLIST_BASE}/{provider}/{media_type}/?apikey={api_key}"
    body = json.dumps({"ids": ids}).encode("utf-8")
    last_err: Exception | None = None
    for attempt in range(retries):
        req = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                rate_limit = _parse_rate_limit_headers(resp.headers)
                data = json.loads(resp.read().decode("utf-8"))
            items = [x for x in data if isinstance(x, dict)] if isinstance(data, list) else []
            return MdblistBatchResponse(items=items, rate_limit=rate_limit)
        except urllib.error.HTTPError as exc:
            last_err = exc
            state = _parse_rate_limit_headers(exc.headers)
            if exc.code == 429:
                detail = ""
                try:
                    payload = json.loads(exc.read().decode("utf-8"))
                    if isinstance(payload, dict):
                        detail = str(payload.get("error") or payload.get("detail") or "").strip()
                except Exception:
                    detail = ""
                message = detail or "Daily MDBList API limit exceeded"
                if state.retry_after:
                    message = f"{message} (retry after {state.retry_after}s)"
                raise MdblistRateLimitError(message, state=state) from exc
            if exc.code in (502, 503) and attempt + 1 < retries:
                time.sleep(2.0 * (attempt + 1))
                continue
            raise
        except urllib.error.URLError as exc:
            last_err = exc
            if attempt + 1 < retries:
                time.sleep(2.0 * (attempt + 1))
                continue
            raise
    if last_err:
        raise last_err
    return MdblistBatchResponse(items=[], rate_limit=MdblistRateLimitState())
