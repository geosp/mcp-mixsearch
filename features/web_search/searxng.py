"""SearXNG JSON search client and result normalization."""

from dataclasses import dataclass
from typing import Any, List, Optional, Protocol, Sequence, Tuple

import httpx

from .filters import SearchFilters
from .models import (
    EngineErrorCode,
    EngineOutcome,
    SearchEngineUnexpectedResponseError,
    SearchResult,
)

SEARXNG_ENGINE_NAME = "SearXNG"


@dataclass
class SearxngResponse:
    """Normalized SearXNG response with raw/malformed counts for status handling."""

    results: List[SearchResult]
    raw_result_count: int
    malformed_count: int
    unresponsive_engines: List[Tuple[str, str]]


class SearxngBackend(Protocol):
    async def search(self, query: str, filters: SearchFilters) -> SearxngResponse: ...

    async def aclose(self) -> None: ...


def _unexpected(
    message: str, upstream_status: Optional[int]
) -> SearchEngineUnexpectedResponseError:
    return SearchEngineUnexpectedResponseError(message, upstream_status=upstream_status)


def _string_field(item: dict[str, Any], key: str, default: str = "") -> Optional[str]:
    value = item.get(key)
    if value is None:
        return default
    if not isinstance(value, str):
        return None
    return value


def normalize_result(item: Any) -> Optional[SearchResult]:
    """Normalize one SearXNG result row, or return None for a malformed row."""
    if not isinstance(item, dict):
        return None
    url = _string_field(item, "url")
    title = _string_field(item, "title")
    description = _string_field(item, "content")
    engine = item.get("engine")
    if url is None or title is None or description is None:
        return None
    if engine is not None and not isinstance(engine, str):
        return None
    raw_engines = item.get("engines")
    if raw_engines is None:
        engines: List[str] = []
    elif isinstance(raw_engines, list) and all(isinstance(name, str) for name in raw_engines):
        engines = list(dict.fromkeys(name for name in raw_engines if name))
    else:
        return None
    if not engines and engine:
        engines = [engine]
    published = item.get("publishedDate")
    pubdate = item.get("pubdate")
    for value in (published, pubdate):
        if value is not None and not isinstance(value, str):
            return None
    published_date = next(
        (value for value in (published, pubdate) if isinstance(value, str) and value.strip()),
        None,
    )
    return SearchResult(
        title=title,
        url=url,
        description=description,
        engines=engines,
        published_date=published_date,
    )


def parse_unresponsive_engines(
    payload: Any, upstream_status: Optional[int] = None
) -> List[Tuple[str, str]]:
    raw = payload.get("unresponsive_engines") if isinstance(payload, dict) else None
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise _unexpected("searxng returned malformed unresponsive_engines", upstream_status)
    entries: List[Tuple[str, str]] = []
    for entry in raw:
        if (
            not isinstance(entry, (list, tuple))
            or len(entry) != 2
            or not isinstance(entry[0], str)
            or not entry[0].strip()
            or not isinstance(entry[1], str)
        ):
            raise _unexpected("searxng returned malformed unresponsive_engines", upstream_status)
        entries.append((entry[0].strip(), entry[1]))
    return entries


def parse_searxng_response(
    payload: Any, *, upstream_status: Optional[int] = None
) -> SearxngResponse:
    """Validate and normalize a SearXNG JSON payload."""
    if not isinstance(payload, dict):
        raise _unexpected("searxng response is not an object", upstream_status)
    raw_results = payload.get("results")
    if not isinstance(raw_results, list):
        raise _unexpected("searxng response has no results list", upstream_status)
    unresponsive = parse_unresponsive_engines(payload, upstream_status)
    results: List[SearchResult] = []
    malformed = 0
    for item in raw_results:
        result = normalize_result(item)
        if result is None:
            malformed += 1
        else:
            results.append(result)
    return SearxngResponse(
        results=results,
        raw_result_count=len(raw_results),
        malformed_count=malformed,
        unresponsive_engines=unresponsive,
    )


def classify_unresponsive_reason(reason: str) -> EngineErrorCode:
    """Conservatively map SearXNG's free-text engine reason to an existing error code."""
    text = reason.strip().lower()
    while text.startswith("suspended:"):
        text = text[len("suspended:") :].strip()
    if any(word in text for word in ("captcha", "access denied", "blocked", "forbidden")):
        return "blocked"
    if any(word in text for word in ("too many requests", "rate limit", "rate-limit", "throttl")):
        return "rate_limited"
    if any(word in text for word in ("timeout", "timed out")):
        return "timeout"
    if any(
        word in text
        for word in (
            "network error",
            "connection error",
            "dns",
            "proxy error",
            "ssl",
            "certificate",
        )
    ):
        return "network_error"
    if "http error" in text and "protocol" not in text:
        return "http_error"
    if any(word in text for word in ("parsing error", "protocol error", "unexpected crash")):
        return "unexpected_response"
    return "execution_failed"


def unresponsive_outcomes(entries: Sequence[Tuple[str, str]]) -> List[EngineOutcome]:
    """Build compatible non-retryable error outcomes for SearXNG-reported engines."""
    return [
        EngineOutcome(
            engine=name,
            role="primary",
            status="error",
            result_count=0,
            error_code=classify_unresponsive_reason(reason),
            retryable=False,
            upstream_status=None,
        )
        for name, reason in entries
    ]


class SearxngClient:
    """Small async HTTP client for a trusted SearXNG JSON endpoint."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = 15.0,
        http_client: Optional[httpx.AsyncClient] = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._client = http_client or httpx.AsyncClient(
            timeout=httpx.Timeout(timeout), follow_redirects=False
        )

    async def search(self, query: str, filters: SearchFilters) -> SearxngResponse:
        params = {"q": query, "format": "json", **filters.searxng_params()}
        response = await self._client.get(
            f"{self.base_url}/search",
            params=params,
            timeout=self.timeout,
            follow_redirects=False,
        )
        if 300 <= response.status_code < 400:
            raise _unexpected("searxng returned a redirect", response.status_code)
        response.raise_for_status()
        if response.status_code != 200:
            raise _unexpected("searxng returned an unexpected status", response.status_code)
        try:
            payload = response.json()
        except ValueError as exc:
            raise _unexpected("searxng returned invalid json", response.status_code) from exc
        return parse_searxng_response(payload, upstream_status=response.status_code)

    async def aclose(self) -> None:
        await self._client.aclose()
