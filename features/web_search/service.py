"""
Web Search Service

Queries the configured SearXNG instance, validates and resolves returned result
URLs through the existing safety guard, and extracts page content.
"""

import asyncio
import logging
import time
from dataclasses import replace
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, Dict, List, Optional, Tuple

import httpx
from fake_useragent import UserAgent

from config import WebSearchConfig

from .browser import BrowserManager
from .extraction import ContentExtractor, classify_extraction_error
from .filters import SearchFilters
from .models import (
    EXTRACTION_ERROR_MESSAGES,
    EngineErrorCode,
    EngineOutcome,
    FallbackDecision,
    SearchEngineUnexpectedResponseError,
    SearchExecutionError,
    SearchResult,
    SearchStatus,
    exception_class_chain,
)
from .observability import current_request_id, request_scope, result_index_scope
from .row_validation import dedupe_results, validate_rows
from .searxng import (
    SEARXNG_ENGINE_NAME,
    SearxngBackend,
    SearxngClient,
    SearxngResponse,
    unresponsive_outcomes,
)
from .url_safety import (
    ProviderURLResolver,
    UnsafeURLError,
    URLGuard,
    URLResolutionTimeout,
)

logger = logging.getLogger(__name__)

HTTP_TIMEOUT_SECONDS = 15.0
URL_RESOLUTION_TIMEOUT_SECONDS = 5.0
URL_RESOLUTION_MAX_HOPS = 5
RESOLUTION_LOOKAHEAD = 10
RETRY_MAX_ATTEMPTS = 2
RETRY_BASE_DELAY_SECONDS = 0.5
RETRY_MAX_DELAY_SECONDS = 5.0
MIN_RETRY_ATTEMPT_SECONDS = 0.05
PREVIEW_CHARS = 500
NO_FALLBACK = FallbackDecision(None, "not_configured", "no_fallback_engine")


class _EngineRaisedTimeout(Exception):
    """The SearXNG client raised TimeoutError itself, distinct from the request deadline."""


class _EngineErrorInfo:
    __slots__ = ("error_code", "retryable", "upstream_status", "retry_after_seconds")

    def __init__(
        self,
        error_code: EngineErrorCode,
        retryable: bool,
        upstream_status: Optional[int] = None,
        retry_after_seconds: Optional[float] = None,
    ):
        self.error_code = error_code
        self.retryable = retryable
        self.upstream_status = upstream_status
        self.retry_after_seconds = retry_after_seconds


def parse_retry_after(value: Optional[str]) -> Optional[float]:
    if not value:
        return None
    text = value.strip()
    try:
        seconds = float(text)
    except ValueError:
        try:
            dt = parsedate_to_datetime(text)
        except (TypeError, ValueError, OverflowError):
            return None
        if dt is None:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        seconds = (dt - datetime.now(UTC)).total_seconds()
    if seconds < 0:
        return 0.0
    return seconds


def classify_engine_error(exc: BaseException) -> _EngineErrorInfo:
    from .models import (
        SearchEngineBlockedError,
        SearchEngineExecutionError,
        SearchEngineRateLimitError,
        SearchEngineResponseError,
        SearchEngineTimeoutError,
        SearchEngineUnexpectedResponseError,
    )

    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        retry_after = parse_retry_after(exc.response.headers.get("retry-after"))
        if status == 429:
            return _EngineErrorInfo("rate_limited", True, status, retry_after)
        if status in (401, 403):
            return _EngineErrorInfo("blocked", False, status)
        if status == 408:
            return _EngineErrorInfo("http_error", True, status, retry_after)
        if status >= 500:
            return _EngineErrorInfo("http_error", True, status, retry_after)
        if status >= 400:
            return _EngineErrorInfo("http_error", False, status)
        return _EngineErrorInfo("unexpected_response", False, status)
    if isinstance(exc, _EngineRaisedTimeout) or isinstance(
        exc, (TimeoutError, asyncio.TimeoutError)
    ):
        return _EngineErrorInfo("timeout", False)
    if isinstance(exc, httpx.TimeoutException):
        return _EngineErrorInfo("timeout", False)
    if isinstance(exc, SearchEngineTimeoutError):
        return _EngineErrorInfo("timeout", False, exc.upstream_status, exc.retry_after_seconds)
    if isinstance(exc, SearchEngineRateLimitError):
        return _EngineErrorInfo("rate_limited", True, exc.upstream_status, exc.retry_after_seconds)
    if isinstance(exc, SearchEngineBlockedError):
        return _EngineErrorInfo("blocked", False, exc.upstream_status)
    if isinstance(exc, SearchEngineUnexpectedResponseError):
        return _EngineErrorInfo("unexpected_response", False, exc.upstream_status)
    if isinstance(exc, SearchEngineExecutionError):
        return _EngineErrorInfo(
            "execution_failed", True, exc.upstream_status, exc.retry_after_seconds
        )
    if isinstance(exc, SearchEngineResponseError):
        return _EngineErrorInfo("execution_failed", True, exc.upstream_status)
    if isinstance(exc, (httpx.HTTPError, OSError)):
        return _EngineErrorInfo("network_error", True)
    return _EngineErrorInfo("execution_failed", True)


class WebSearchService:
    def __init__(
        self,
        config: Optional[WebSearchConfig] = None,
        *,
        guard: Optional[URLGuard] = None,
        http_client: Optional[httpx.AsyncClient] = None,
        browser: Optional[BrowserManager] = None,
        searxng_client: Optional[SearxngBackend] = None,
        searxng_http_client: Optional[httpx.AsyncClient] = None,
        resolver: Optional[ProviderURLResolver] = None,
    ):
        """
        Args:
            config: Web search configuration (read from the environment if omitted)
            guard, http_client, browser: Overrides, for tests
            searxng_client: SearXNG backend override, for tests
            searxng_http_client: httpx.AsyncClient override for the SearXNG client, for tests
            resolver: Provider URL resolver, for tests
        """
        config = config or WebSearchConfig()
        self.max_content_length = config.max_content_length
        self.max_concurrent_requests = config.max_concurrent_requests
        self.searxng_timeout = config.searxng_timeout_seconds
        self.url_resolution_timeout = URL_RESOLUTION_TIMEOUT_SECONDS
        self.retry_max_attempts = RETRY_MAX_ATTEMPTS
        self.retry_base_delay_seconds = RETRY_BASE_DELAY_SECONDS
        self.retry_max_delay_seconds = RETRY_MAX_DELAY_SECONDS
        self._ua = UserAgent()

        self.guard = guard or URLGuard(allow_private=config.allow_private_urls)
        self.http_client = http_client or httpx.AsyncClient(
            timeout=HTTP_TIMEOUT_SECONDS,
            follow_redirects=True,
            event_hooks={"request": [self.guard.httpx_hook]},
        )
        self.browser = browser or BrowserManager(self.guard, self._random_user_agent)
        self.extractor = ContentExtractor(
            self.http_client, self.browser, self.guard, self._random_user_agent
        )
        self.resolver = resolver or ProviderURLResolver(
            self.http_client,
            self.guard,
            max_hops=URL_RESOLUTION_MAX_HOPS,
            max_concurrency=config.max_concurrent_requests,
        )
        self.searxng_client: SearxngBackend = searxng_client or SearxngClient(
            config.searxng_base_url,
            timeout=self.searxng_timeout,
            http_client=searxng_http_client,
        )

    def _random_user_agent(self) -> str:
        return self._ua.random

    async def search_and_extract(
        self,
        query: str,
        filters: SearchFilters,
        include_content: bool = True,
        max_content_length: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Full web search with content extraction."""
        with request_scope() as request_id:
            start = time.monotonic()
            logger.info(
                "full_web_search starting: request_id=%s query_chars=%d source=%s limit=%d",
                request_id,
                len(query),
                filters.source,
                filters.limit,
            )

            results, status, outcomes, fallback = await self._search(query, filters)

            if include_content:
                await self._extract_content_concurrent(results, max_content_length)

            logger.info(
                "full_web_search completed: request_id=%s status=%s results=%d duration_ms=%.1f",
                request_id,
                status,
                len(results),
                (time.monotonic() - start) * 1000,
            )
            return {
                "query": query,
                "results": [r.to_dict() for r in results],
                "total_results": len(results),
                "status": status,
                "engine_outcomes": [o.to_dict() for o in outcomes],
                "fallback": fallback.to_dict(),
                "request_id": request_id,
            }

    async def search_summaries(self, query: str, filters: SearchFilters) -> Dict[str, Any]:
        """Lightweight search returning only summaries."""
        with request_scope() as request_id:
            start = time.monotonic()
            logger.info(
                "summaries starting: request_id=%s query_chars=%d source=%s limit=%d",
                request_id,
                len(query),
                filters.source,
                filters.limit,
            )

            results, status, outcomes, fallback = await self._search(query, filters)

            logger.info(
                "summaries completed: request_id=%s status=%s results=%d duration_ms=%.1f",
                request_id,
                status,
                len(results),
                (time.monotonic() - start) * 1000,
            )
            return {
                "query": query,
                "results": [
                    {
                        "title": r.title,
                        "url": r.url,
                        "description": r.description,
                        "timestamp": r.timestamp,
                        "published_date": r.published_date,
                        "engines": r.engines,
                    }
                    for r in results
                ],
                "total_results": len(results),
                "status": status,
                "engine_outcomes": [o.to_dict() for o in outcomes],
                "fallback": fallback.to_dict(),
                "request_id": request_id,
            }

    async def extract_single_page(self, url: str, max_content_length: Optional[int] = None) -> str:
        """
        Extract content from a single webpage

        Raises:
            UnsafeURLError: If the URL is not a public http(s) URL
        """
        with request_scope() as request_id:
            start = time.monotonic()
            logger.info("Extracting single page: request_id=%s url_chars=%d", request_id, len(url))
            try:
                with result_index_scope(1):
                    return await self.extractor.extract(
                        url, max_content_length or self.max_content_length
                    )
            finally:
                logger.info(
                    "Single page extraction completed: request_id=%s duration_ms=%.1f",
                    request_id,
                    (time.monotonic() - start) * 1000,
                )

    async def aclose(self) -> None:
        """Close the SearXNG client, HTTP client and browser, attempting every close."""
        try:
            await self.searxng_client.aclose()
        finally:
            try:
                await self.http_client.aclose()
            finally:
                await self.browser.close()

    async def _search(
        self, query: str, filters: SearchFilters
    ) -> Tuple[List[SearchResult], SearchStatus, List[EngineOutcome], FallbackDecision]:
        request_id = current_request_id()
        response, failure = await self._run_searxng(query, filters)
        if response is None:
            outcomes = [failure] if failure is not None else []
            raise SearchExecutionError("all_engines_failed", outcomes, NO_FALLBACK, request_id)
        valid_rows, rejected_reasons = validate_rows(response.results)
        candidates = valid_rows[: filters.limit + RESOLUTION_LOOKAHEAD]
        resolution_start = time.monotonic()
        accepted, resolution_timeout = await self._resolve_rows(
            candidates, probe_budget=[len(candidates)]
        )
        deduped = dedupe_results(accepted)
        results = deduped[: filters.limit]
        resolution_ms = (time.monotonic() - resolution_start) * 1000
        rejected_count = (
            response.malformed_count + len(rejected_reasons) + (len(candidates) - len(accepted))
        )
        skipped_beyond_window = max(0, len(valid_rows) - len(candidates))
        logger.info(
            "searxng validation: request_id=%s raw_results=%d malformed=%d valid=%d candidates=%d resolved=%d unique=%d returned=%d rejected=%d skipped_beyond_window=%d resolution_timeout=%s validation_reasons=%s duration_ms=%.2f",
            request_id,
            response.raw_result_count,
            response.malformed_count,
            len(valid_rows),
            len(candidates),
            len(accepted),
            len(deduped),
            len(results),
            rejected_count,
            skipped_beyond_window,
            resolution_timeout,
            ",".join(sorted(set(rejected_reasons))) or "none",
            resolution_ms,
        )
        if results:
            outcome = EngineOutcome(
                SEARXNG_ENGINE_NAME, "primary", "success", len(results), None, False, None
            )
        elif response.raw_result_count == 0:
            outcome = EngineOutcome(SEARXNG_ENGINE_NAME, "primary", "empty", 0)
        elif resolution_timeout and candidates:
            outcome = EngineOutcome(
                SEARXNG_ENGINE_NAME, "primary", "error", 0, "timeout", False, None
            )
        else:
            outcome = EngineOutcome(
                SEARXNG_ENGINE_NAME, "primary", "error", 0, "invalid_result", False, None
            )
        outcomes = [outcome] + unresponsive_outcomes(response.unresponsive_engines)
        succeeded = [o for o in outcomes if o.status in ("success", "empty")]
        if not succeeded:
            raise SearchExecutionError("all_engines_failed", outcomes, NO_FALLBACK, request_id)
        failed = [o for o in outcomes if o.status in ("error", "timeout")]
        if failed:
            status: SearchStatus = "partial"
        elif results:
            status = "success"
        else:
            status = "empty"
        if not results:
            logger.warning(
                "Search completed with no results: status=%s request_id=%s", status, request_id
            )
        return results, status, outcomes, NO_FALLBACK

    async def _resolve_rows(
        self, rows: List[SearchResult], probe_budget: Optional[List[int]] = None
    ) -> Tuple[List[SearchResult], bool]:
        if not rows:
            return [], False
        selected: List[SearchResult] = []
        for result in rows:
            try:
                needs_probe = self.resolver.needs_network_probe(result.url)
            except Exception:
                continue
            if probe_budget is not None and needs_probe:
                if probe_budget[0] <= 0:
                    continue
                probe_budget[0] -= 1
            selected.append(result)
        if not selected:
            return [], False
        tasks = [asyncio.create_task(self._resolve_one(result)) for result in selected]
        try:
            done, pending = await asyncio.wait(tasks, timeout=self.url_resolution_timeout)
        except BaseException:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise
        saw_timeout = bool(pending)
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        accepted: List[SearchResult] = []
        for task in tasks:
            if task in pending or task.cancelled():
                continue
            if task not in done:
                continue
            exc = task.exception()
            if exc is not None:
                continue
            resolved, reason = task.result()
            if resolved is not None:
                accepted.append(resolved)
            elif reason == "timeout":
                saw_timeout = True
        return accepted, saw_timeout

    async def _resolve_one(
        self, result: SearchResult
    ) -> Tuple[Optional[SearchResult], Optional[str]]:
        try:
            resolved_url = await self.resolver.resolve(result.url)
        except URLResolutionTimeout:
            return None, "timeout"
        except UnsafeURLError:
            return None, "unsafe"
        except Exception:
            return None, "invalid"
        return replace(result, url=resolved_url), None

    async def _run_searxng(
        self, query: str, filters: SearchFilters
    ) -> Tuple[Optional[SearxngResponse], Optional[EngineOutcome]]:
        """Run the SearXNG request under retry/deadline bounds and record its outcome."""
        request_id = current_request_id()
        started = time.monotonic()

        async def search_once() -> SearxngResponse:
            try:
                return await self.searxng_client.search(query, filters)
            except TimeoutError as exc:
                raise _EngineRaisedTimeout() from exc

        deadline = time.monotonic() + self.searxng_timeout
        attempts = 0
        last_info: Optional[_EngineErrorInfo] = None
        response: Optional[SearxngResponse] = None
        deadline_timed_out = False
        while attempts < self.retry_max_attempts:
            attempts += 1
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                last_info = _EngineErrorInfo("timeout", False)
                deadline_timed_out = True
                break
            attempt_start = time.monotonic()
            logger.info(
                "Search engine %s attempt %d started: request_id=%s",
                SEARXNG_ENGINE_NAME,
                attempts,
                request_id,
            )
            try:
                candidate = await asyncio.wait_for(search_once(), remaining)
                if not isinstance(candidate, SearxngResponse):
                    raise SearchEngineUnexpectedResponseError(
                        "searxng client returned non-response"
                    )
                response = candidate
                break
            except TimeoutError:
                last_info = _EngineErrorInfo("timeout", False)
                deadline_timed_out = True
                logger.warning(
                    "Search engine %s timed out after %gs: request_id=%s attempts=%d duration_ms=%.1f",
                    SEARXNG_ENGINE_NAME,
                    self.searxng_timeout,
                    request_id,
                    attempts,
                    (time.monotonic() - attempt_start) * 1000,
                )
                response = None
                break
            except Exception as exc:
                elapsed_ms = (time.monotonic() - attempt_start) * 1000
                last_info = classify_engine_error(exc)
                logger.warning(
                    "Search engine %s failed: %s: request_id=%s attempt=%d code=%s upstream_status=%s retryable=%s duration_ms=%.1f",
                    SEARXNG_ENGINE_NAME,
                    exception_class_chain(exc),
                    request_id,
                    attempts,
                    last_info.error_code,
                    last_info.upstream_status,
                    last_info.retryable,
                    elapsed_ms,
                )
                response = None
                if (
                    last_info.retryable
                    and last_info.error_code != "timeout"
                    and attempts < self.retry_max_attempts
                ):
                    raw_delay = (
                        last_info.retry_after_seconds
                        if last_info.retry_after_seconds is not None
                        else self.retry_base_delay_seconds * (2 ** (attempts - 1))
                    )
                    delay = min(raw_delay, self.retry_max_delay_seconds)
                    remaining_after = deadline - time.monotonic()
                    if delay + MIN_RETRY_ATTEMPT_SECONDS <= remaining_after:
                        logger.info(
                            "Retrying search engine %s in %.2fs: request_id=%s next_attempt=%d",
                            SEARXNG_ENGINE_NAME,
                            delay,
                            request_id,
                            attempts + 1,
                        )
                        await asyncio.sleep(delay)
                        continue
                break

        if response is None:
            if last_info is None:
                last_info = _EngineErrorInfo("execution_failed", True)
            is_timeout = deadline_timed_out and last_info.error_code == "timeout"
            if is_timeout:
                logger.warning(
                    "Search engine outcome: request_id=%s engine=%s role=primary status=timeout code=timeout upstream_status=%s retryable=false result_count=0 duration_ms=%.1f",
                    request_id,
                    SEARXNG_ENGINE_NAME,
                    last_info.upstream_status,
                    (time.monotonic() - started) * 1000,
                )
                return None, EngineOutcome(
                    SEARXNG_ENGINE_NAME,
                    "primary",
                    "timeout",
                    0,
                    "timeout",
                    False,
                    last_info.upstream_status,
                )
            logger.warning(
                "Search engine outcome: request_id=%s engine=%s role=primary status=error code=%s upstream_status=%s retryable=%s result_count=0 duration_ms=%.1f",
                request_id,
                SEARXNG_ENGINE_NAME,
                last_info.error_code,
                last_info.upstream_status,
                last_info.retryable,
                (time.monotonic() - started) * 1000,
            )
            return None, EngineOutcome(
                SEARXNG_ENGINE_NAME,
                "primary",
                "error",
                0,
                last_info.error_code,
                last_info.retryable,
                last_info.upstream_status,
            )
        return response, None

    async def _extract_content_concurrent(
        self, results: List[SearchResult], max_content_length: Optional[int]
    ) -> None:
        """Extract content from multiple URLs concurrently"""
        semaphore = asyncio.Semaphore(self.max_concurrent_requests)
        max_length = max_content_length or self.max_content_length

        async def extract_with_semaphore(index: int, result: SearchResult) -> None:
            request_id = current_request_id()
            started = time.monotonic()
            async with semaphore:
                try:
                    with result_index_scope(index):
                        content = await self.extractor.extract(result.url, max_length)
                    result.full_content = content
                    if content.strip():
                        result.content_preview = (
                            content[:PREVIEW_CHARS] + "..."
                            if len(content) > PREVIEW_CHARS
                            else content
                        )
                        result.word_count = len(content.split())
                        result.fetch_status = "success"
                    else:
                        result.full_content = ""
                        result.content_preview = ""
                        result.word_count = 0
                        result.fetch_status = "empty"
                    result.error_code = None
                    result.error = None
                    logger.info(
                        "content extraction result: request_id=%s result_index=%d status=%s words=%d duration_ms=%.1f",
                        request_id,
                        index,
                        result.fetch_status,
                        result.word_count,
                        (time.monotonic() - started) * 1000,
                    )
                except Exception as exc:
                    result.full_content = ""
                    result.content_preview = ""
                    result.word_count = 0
                    result.fetch_status = "error"
                    code = classify_extraction_error(exc)
                    result.error_code = code
                    result.error = EXTRACTION_ERROR_MESSAGES[code]
                    logger.warning(
                        "content extraction failed: request_id=%s result_index=%d code=%s exceptions=%s duration_ms=%.1f",
                        request_id,
                        index,
                        code,
                        exception_class_chain(exc),
                        (time.monotonic() - started) * 1000,
                    )

        await asyncio.gather(
            *[extract_with_semaphore(index, result) for index, result in enumerate(results, 1)]
        )
