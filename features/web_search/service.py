"""
Web Search Service

Queries the cheap search engines in parallel, fuses their ranked results with
reciprocal rank fusion, falls back to the browser engine when results are
short, and extracts page content.
"""

import asyncio
import logging
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import httpx
from fake_useragent import UserAgent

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
    EngineOutcome,
    EngineRole,
    EngineStatus,
    SearchExecutionError,
    SearchResult,
    SearchStatus,
    exception_class_chain,
)
from .url_safety import URLGuard

logger = logging.getLogger(__name__)

HTTP_TIMEOUT_SECONDS = 15.0
FALLBACK_TIMEOUT_SECONDS = 30.0
PREVIEW_CHARS = 500
ALL_SOURCES = frozenset(SOURCES)


class _EngineRaisedTimeout(Exception):
    """An engine raised TimeoutError itself, distinct from the provider's own time limit"""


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
    ):
        """
        Args:
            config: Web search configuration (read from the environment if omitted)
            guard, http_client, browser: Overrides, for tests
            engines: Engines queried in parallel, for tests
            fallback_engine: Engine used when results are short, for tests. When
                engines is given and this is omitted, there is no fallback.
        """
        config = config or WebSearchConfig()
        self.max_content_length = config.max_content_length
        self.max_concurrent_requests = config.max_concurrent_requests
        self.engine_timeout = config.engine_timeout_seconds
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
        """Full web search with content extraction"""
        logger.info(
            "full_web_search starting: query_chars=%d source=%s limit=%d",
            len(query),
            filters.source,
            filters.limit,
        )

        results, status, outcomes = await self._multi_engine_search(query, filters)

        if include_content:
            await self._extract_content_concurrent(results, max_content_length)

        return {
            "query": query,
            "results": [r.to_dict() for r in results],
            "total_results": len(results),
            "status": status,
            "engine_outcomes": [o.to_dict() for o in outcomes],
        }

    async def search_summaries(self, query: str, filters: SearchFilters) -> Dict[str, Any]:
        """Lightweight search returning only summaries"""
        logger.info(
            "summaries starting: query_chars=%d source=%s limit=%d",
            len(query),
            filters.source,
            filters.limit,
        )

        results, status, outcomes = await self._multi_engine_search(query, filters)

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
        }

    async def extract_single_page(self, url: str, max_content_length: Optional[int] = None) -> str:
        """
        Extract content from a single webpage

        Raises:
            UnsafeURLError: If the URL is not a public http(s) URL
        """
        logger.info("Extracting single page: url_chars=%d", len(url))
        return await self.extractor.extract(url, max_content_length or self.max_content_length)

    async def aclose(self) -> None:
        """Close the HTTP client and the browser"""
        await self.http_client.aclose()
        await self.browser.close()

    async def _multi_engine_search(
        self, query: str, filters: SearchFilters
    ) -> Tuple[List[SearchResult], SearchStatus, List[EngineOutcome]]:
        """
        Query the cheap engines in parallel and fuse their results; run the
        fallback engine only when fewer than filters.limit results come back.
        Returns results, response status, and all primary/fallback outcomes.
        """
        runs = list(
            await asyncio.gather(
                *[
                    self._run_engine(engine, "primary", query, filters, self.engine_timeout)
                    for engine in self.engines
                ]
            )
        )
        outcomes = [outcome for outcome, _ in runs]
        lists = [(outcome.engine, results) for outcome, results in runs]
        merged = fuse_results(lists)

        # The fallback scrapes a web results page, so it can't help other sources
        if (
            len(merged) < filters.limit
            and self.fallback_engine is not None
            and filters.source == "web"
            and engine_supports_source(self.fallback_engine, filters.source)
        ):
            logger.info(
                f"{len(merged)} of {filters.limit} results; trying {self.fallback_engine.name}"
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
            raise SearchExecutionError("no_applicable_engine", outcomes)

        succeeded = [o for o in applicable if o.status in ("success", "empty")]
        if not succeeded:
            raise SearchExecutionError("all_engines_failed", outcomes)

        failed = [o for o in applicable if o.status in ("error", "timeout")]
        results = merged[: filters.limit]
        if failed:
            status: SearchStatus = "partial"
        elif results:
            status = "success"
        else:
            status = "empty"

        if not results:
            logger.warning("Search completed with no results (status=%s)", status)
        return results, status, outcomes

    @staticmethod
    async def _run_engine(
        engine: SearchEngine,
        role: EngineRole,
        query: str,
        filters: SearchFilters,
        timeout: float,
    ) -> Tuple[EngineOutcome, List[SearchResult]]:
        """Run one engine under a timeout and record its outcome"""
        if not engine_supports_source(engine, filters.source):
            logger.info("Search engine %s does not support source %r", engine.name, filters.source)
            return EngineOutcome(engine.name, role, "unsupported", 0), []

        async def search_once() -> List[SearchResult]:
            try:
                return await engine.search(query, filters)
            except TimeoutError as exc:
                raise _EngineRaisedTimeout() from exc

        start = time.monotonic()
        try:
            results = await asyncio.wait_for(search_once(), timeout)
            if not isinstance(results, list):
                raise TypeError("engine returned non-list results")
        except TimeoutError:
            logger.warning("Search engine %s timed out after %gs", engine.name, timeout)
            return EngineOutcome(engine.name, role, "timeout", 0), []
        except Exception as exc:
            logger.warning("Search engine %s failed: %s", engine.name, exception_class_chain(exc))
            return EngineOutcome(engine.name, role, "error", 0), []

        count = len(results)
        status: EngineStatus = "success" if count else "empty"
        logger.info(
            f"Search engine {engine.name}: {count} results in {time.monotonic() - start:.2f}s"
        )
        return EngineOutcome(engine.name, role, status, count), results

    async def _extract_content_concurrent(
        self, results: List[SearchResult], max_content_length: Optional[int]
    ) -> None:
        """Extract content from multiple URLs concurrently"""
        semaphore = asyncio.Semaphore(self.max_concurrent_requests)
        max_length = max_content_length or self.max_content_length

        async def extract_with_semaphore(result: SearchResult) -> None:
            async with semaphore:
                try:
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
                except Exception as exc:
                    result.full_content = ""
                    result.content_preview = ""
                    result.word_count = 0
                    result.fetch_status = "error"
                    code = classify_extraction_error(exc)
                    result.error_code = code
                    result.error = EXTRACTION_ERROR_MESSAGES[code]
                    logger.warning(
                        "Content extraction failed: code=%s exceptions=%s",
                        code,
                        exception_class_chain(exc),
                    )

        await asyncio.gather(*[extract_with_semaphore(r) for r in results])
