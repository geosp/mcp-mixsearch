"""
Web Search Service

Queries the cheap search engines in parallel, fuses their ranked results with
reciprocal rank fusion, falls back to the browser engine when results are
short, and extracts page content.
"""

import asyncio
import logging
import time
from dataclasses import replace
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

import httpx
from fake_useragent import UserAgent
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from config import WebSearchConfig

from .browser import BrowserManager
from .engines import (
    BraveApiEngine,
    BraveBrowserEngine,
    DdgsEngine,
    DuckDuckGoHtmlEngine,
    SearchEngine,
)
from .extraction import ContentExtractor, classify_extraction_error
from .filters import SOURCES, SearchFilters
from .fusion import fuse_results
from .models import (
    EXTRACTION_ERROR_MESSAGES,
    EngineErrorCode,
    EngineOutcome,
    EngineRole,
    FallbackDecision,
    SearchEngineUnexpectedResponseError,
    SearchExecutionError,
    SearchResult,
    SearchStatus,
    exception_class_chain,
)
from .observability import current_request_id, request_scope, result_index_scope
from .row_validation import validate_rows
from .url_safety import (
    ProviderURLResolver,
    UnsafeURLError,
    URLGuard,
    URLResolutionTimeout,
)

logger = logging.getLogger(__name__)

HTTP_TIMEOUT_SECONDS = 15.0
FALLBACK_TIMEOUT_SECONDS = 30.0
URL_RESOLUTION_TIMEOUT_SECONDS = 5.0
URL_RESOLUTION_MAX_HOPS = 5
RETRY_MAX_ATTEMPTS = 2
RETRY_BASE_DELAY_SECONDS = 0.5
RETRY_MAX_DELAY_SECONDS = 5.0
MIN_RETRY_ATTEMPT_SECONDS = 0.05
PREVIEW_CHARS = 500
ALL_SOURCES = frozenset(SOURCES)


class _EngineRaisedTimeout(Exception):
    """An engine raised TimeoutError itself, distinct from the provider's own time limit"""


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
        exc, (TimeoutError, asyncio.TimeoutError, PlaywrightTimeoutError)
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


def engine_supports_source(engine: SearchEngine, source: str) -> bool:
    """Whether an engine supports a source; test engines without a declaration support all"""
    declared = getattr(engine, "supported_sources", None)
    supported = frozenset(declared) if declared is not None else ALL_SOURCES
    return source in supported


class WebSearchService:
    def __init__(
        self,
        config: Optional[WebSearchConfig] = None,
        *,
        guard: Optional[URLGuard] = None,
        http_client: Optional[httpx.AsyncClient] = None,
        browser: Optional[BrowserManager] = None,
        engines: Optional[Sequence[SearchEngine]] = None,
        fallback_engine: Optional[SearchEngine] = None,
        resolver: Optional[ProviderURLResolver] = None,
    ):
        """
        Args:
            config: Web search configuration (read from the environment if omitted)
            guard, http_client, browser: Overrides, for tests
            engines: Engines queried in parallel, for tests
            fallback_engine: Engine used when results are short, for tests. When
                engines is given and this is omitted, there is no fallback.
            resolver: Provider URL resolver, for tests
        """
        config = config or WebSearchConfig()
        self.max_content_length = config.max_content_length
        self.max_concurrent_requests = config.max_concurrent_requests
        self.engine_timeout = config.engine_timeout_seconds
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
        self.engines: List[SearchEngine]
        self.fallback_engine: Optional[SearchEngine]
        if engines is None:
            self.engines = self._build_engines(config)
            self.fallback_engine = fallback_engine or BraveBrowserEngine(self.browser)
        else:
            self.engines = list(engines)
            self.fallback_engine = fallback_engine

    def _random_user_agent(self) -> str:
        return self._ua.random

    def _build_engines(self, config: WebSearchConfig) -> List[SearchEngine]:
        """The cheap engines, queried in parallel on every search"""
        engines: List[SearchEngine] = []
        if config.brave_api_key:
            engines.append(BraveApiEngine(config.brave_api_key, self.http_client))
        engines += [
            DdgsEngine(config.ddgs_backend),
            DuckDuckGoHtmlEngine(self.http_client, self._random_user_agent),
        ]
        return engines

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

            results, status, outcomes, fallback = await self._multi_engine_search(query, filters)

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

            results, status, outcomes, fallback = await self._multi_engine_search(query, filters)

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
        """Close the HTTP client and the browser"""
        await self.http_client.aclose()
        await self.browser.close()

    async def _multi_engine_search(
        self, query: str, filters: SearchFilters
    ) -> Tuple[List[SearchResult], SearchStatus, List[EngineOutcome], FallbackDecision]:
        """
        Query the cheap engines in parallel and fuse their results; run the
        fallback engine only when fewer than filters.limit results come back.
        Returns results, response status, outcomes, and the fallback decision.
        """
        request_id = current_request_id()
        runs = list(
            await asyncio.gather(
                *[
                    self._run_engine(
                        engine,
                        "primary",
                        query,
                        filters,
                        self.engine_timeout,
                    )
                    for engine in self.engines
                ]
            )
        )
        outcomes = [outcome for outcome, _ in runs]
        lists = [(outcome.engine, results) for outcome, results in runs]
        merged = fuse_results(lists)

        decision_start = time.monotonic()
        fallback = self._decide_fallback(filters, len(merged))
        logger.info(
            "fallback decision: request_id=%s engine=%s status=%s reason=%s duration_ms=%.1f",
            current_request_id(),
            fallback.engine,
            fallback.status,
            fallback.reason,
            (time.monotonic() - decision_start) * 1000,
        )
        if fallback.status == "attempted" and self.fallback_engine is not None:
            logger.info(
                "%d of %d results; trying %s: request_id=%s",
                len(merged),
                filters.limit,
                self.fallback_engine.name,
                current_request_id(),
            )
            outcome, results = await self._run_engine(
                self.fallback_engine,
                "fallback",
                query,
                filters,
                FALLBACK_TIMEOUT_SECONDS,
            )
            outcomes.append(outcome)
            lists.append((outcome.engine, results))
            merged = fuse_results(lists)

        applicable = [o for o in outcomes if o.status != "unsupported"]
        if not applicable:
            raise SearchExecutionError("no_applicable_engine", outcomes, fallback, request_id)

        succeeded = [o for o in applicable if o.status in ("success", "empty")]
        if not succeeded:
            raise SearchExecutionError("all_engines_failed", outcomes, fallback, request_id)

        failed = [o for o in applicable if o.status in ("error", "timeout")]
        results = merged[: filters.limit]
        if failed:
            status: SearchStatus = "partial"
        elif results:
            status = "success"
        else:
            status = "empty"

        if not results:
            logger.warning(
                "Search completed with no results: status=%s request_id=%s",
                status,
                current_request_id(),
            )
        return results, status, outcomes, fallback

    def _decide_fallback(self, filters: SearchFilters, merged_count: int) -> FallbackDecision:
        engine = self.fallback_engine
        if engine is None:
            return FallbackDecision(None, "not_configured", "no_fallback_engine")
        if filters.source != "web":
            return FallbackDecision(engine.name, "not_eligible", "source_not_web")
        if not engine_supports_source(engine, "web"):
            return FallbackDecision(engine.name, "not_eligible", "fallback_unsupported_source")
        if merged_count >= filters.limit:
            return FallbackDecision(engine.name, "not_needed", "results_at_limit")
        return FallbackDecision(engine.name, "attempted", "results_below_limit")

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

    async def _run_engine(
        self,
        engine: SearchEngine,
        role: EngineRole,
        query: str,
        filters: SearchFilters,
        timeout: float,
    ) -> Tuple[EngineOutcome, List[SearchResult]]:
        """Run one engine under retry/deadline/resolution bounds and record its outcome."""
        request_id = current_request_id()
        started = time.monotonic()
        if not engine_supports_source(engine, filters.source):
            logger.info(
                "Search engine %s does not support source %r: request_id=%s duration_ms=%.1f",
                engine.name,
                filters.source,
                request_id,
                (time.monotonic() - started) * 1000,
            )
            return EngineOutcome(engine.name, role, "unsupported", 0), []

        async def search_once() -> List[SearchResult]:
            try:
                return await engine.search(query, filters)
            except TimeoutError as exc:
                raise _EngineRaisedTimeout() from exc

        deadline = time.monotonic() + timeout
        attempts = 0
        last_info: Optional[_EngineErrorInfo] = None
        results: Optional[List[SearchResult]] = None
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
                engine.name,
                attempts,
                request_id,
            )
            try:
                candidate = await asyncio.wait_for(search_once(), remaining)
                if not isinstance(candidate, list):
                    raise SearchEngineUnexpectedResponseError("engine returned non-list results")
                results = candidate
                break
            except TimeoutError:
                last_info = _EngineErrorInfo("timeout", False)
                deadline_timed_out = True
                logger.warning(
                    "Search engine %s timed out after %gs: request_id=%s attempts=%d duration_ms=%.1f",
                    engine.name,
                    timeout,
                    request_id,
                    attempts,
                    (time.monotonic() - attempt_start) * 1000,
                )
                results = None
                break
            except Exception as exc:
                elapsed_ms = (time.monotonic() - attempt_start) * 1000
                last_info = classify_engine_error(exc)
                logger.warning(
                    "Search engine %s failed: %s: request_id=%s attempt=%d code=%s upstream_status=%s retryable=%s duration_ms=%.1f",
                    engine.name,
                    exception_class_chain(exc),
                    request_id,
                    attempts,
                    last_info.error_code,
                    last_info.upstream_status,
                    last_info.retryable,
                    elapsed_ms,
                )
                results = None
                if (
                    last_info.retryable
                    and last_info.error_code != "timeout"
                    and attempts < self.retry_max_attempts
                ):
                    delay = (
                        last_info.retry_after_seconds
                        if last_info.retry_after_seconds is not None
                        else min(
                            self.retry_base_delay_seconds * (2 ** (attempts - 1)),
                            self.retry_max_delay_seconds,
                        )
                    )
                    remaining_after = deadline - time.monotonic()
                    if delay + MIN_RETRY_ATTEMPT_SECONDS <= remaining_after:
                        logger.info(
                            "Retrying search engine %s in %.2fs: request_id=%s next_attempt=%d",
                            engine.name,
                            delay,
                            request_id,
                            attempts + 1,
                        )
                        await asyncio.sleep(delay)
                        continue
                break

        if results is None:
            if last_info is None:
                last_info = _EngineErrorInfo("execution_failed", True)
            is_timeout = deadline_timed_out and last_info.error_code == "timeout"
            if is_timeout:
                logger.warning(
                    "Search engine outcome: request_id=%s engine=%s role=%s status=timeout code=timeout upstream_status=%s retryable=false result_count=0 duration_ms=%.1f",
                    request_id,
                    engine.name,
                    role,
                    last_info.upstream_status,
                    (time.monotonic() - started) * 1000,
                )
                return (
                    EngineOutcome(
                        engine.name, role, "timeout", 0, "timeout", False, last_info.upstream_status
                    ),
                    [],
                )
            logger.warning(
                "Search engine outcome: request_id=%s engine=%s role=%s status=error code=%s upstream_status=%s retryable=%s result_count=0 duration_ms=%.1f",
                request_id,
                engine.name,
                role,
                last_info.error_code,
                last_info.upstream_status,
                last_info.retryable,
                (time.monotonic() - started) * 1000,
            )
            return (
                EngineOutcome(
                    engine.name,
                    role,
                    "error",
                    0,
                    last_info.error_code,
                    last_info.retryable,
                    last_info.upstream_status,
                ),
                [],
            )

        valid_rows, rejected_reasons = validate_rows(results)
        resolution_start = time.monotonic()
        accepted, resolution_timeout = await self._resolve_rows(
            valid_rows, probe_budget=[filters.limit]
        )
        resolution_ms = (time.monotonic() - resolution_start) * 1000
        rejected_count = len(rejected_reasons) + (len(valid_rows) - len(accepted))
        logger.info(
            "search engine validation: request_id=%s engine=%s accepted=%d rejected=%d resolution_timeout=%s validation_reasons=%s duration_ms=%.1f",
            request_id,
            engine.name,
            len(accepted),
            rejected_count,
            resolution_timeout,
            ",".join(sorted(set(rejected_reasons))) or "none",
            resolution_ms,
        )
        if accepted:
            elapsed = time.monotonic() - started
            logger.info(
                "Search engine %s: %d results in %.2fs: request_id=%s duration_ms=%.1f rejected_count=%d",
                engine.name,
                len(accepted),
                elapsed,
                request_id,
                elapsed * 1000,
                rejected_count,
            )
            return (
                EngineOutcome(engine.name, role, "success", len(accepted), None, False, None),
                accepted,
            )
        if resolution_timeout and valid_rows:
            logger.warning(
                "Search engine %s resolution timed out: request_id=%s rejected_count=%d duration_ms=%.1f",
                engine.name,
                request_id,
                rejected_count,
                (time.monotonic() - started) * 1000,
            )
            return EngineOutcome(engine.name, role, "error", 0, "timeout", False, None), []
        if results:
            logger.warning(
                "Search engine %s returned no valid rows: request_id=%s rejected_count=%d duration_ms=%.1f",
                engine.name,
                request_id,
                rejected_count,
                (time.monotonic() - started) * 1000,
            )
            return EngineOutcome(engine.name, role, "error", 0, "invalid_result", False, None), []
        elapsed = time.monotonic() - started
        logger.info(
            "Search engine %s: 0 results in %.2fs: request_id=%s duration_ms=%.1f",
            engine.name,
            elapsed,
            request_id,
            elapsed * 1000,
        )
        return EngineOutcome(engine.name, role, "empty", 0), []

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
