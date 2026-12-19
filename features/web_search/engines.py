"""
Search engines

Each engine turns a query and SearchFilters into SearchResults. The service
queries the Brave Search API (when a key is configured), the ddgs metasearch
library and DuckDuckGo HTML in parallel, and scrapes search.brave.com in the
browser only as a fallback. An engine that can't handle a source returns [].
"""

import asyncio
import html
import logging
import re
from typing import Any, Callable, Dict, List, Optional, Protocol
from urllib.parse import urlencode, urlsplit

import httpx
from bs4 import BeautifulSoup
from ddgs import DDGS
from ddgs.exceptions import (
    DDGSException,
    RatelimitException,
)
from ddgs.exceptions import (
    TimeoutException as DdgsTimeoutException,
)
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from .block_markers import (
    SEARCH_ENGINE_BLOCKED_SELECTORS,
    page_text_looks_blocked,
)
from .browser import BrowserManager
from .filters import SearchFilters
from .models import (
    SearchEngineBlockedError,
    SearchEngineExecutionError,
    SearchEngineRateLimitError,
    SearchEngineTimeoutError,
    SearchEngineUnexpectedResponseError,
    SearchResult,
    utc_now_iso,
)

logger = logging.getLogger(__name__)

_TAG_RE = re.compile(r"<[^>]+>")

NO_RESULTS_PAGE_PHRASES = (
    "no results",
    "no results found",
    "no results.",
    "did not match any",
    "didn't match any",
    "try different keywords",
)
NO_RESULTS_SELECTORS = (
    ".no-results",
    ".result--no-result",
    ".results--empty",
    "[data-testid='no-results']",
)


def _page_has_blocked_text(page_text: str) -> bool:
    return page_text_looks_blocked(page_text)


def _page_has_no_results_text(page_text: str) -> bool:
    lower = page_text.lower()
    return any(phrase in lower for phrase in NO_RESULTS_PAGE_PHRASES)


def _classify_empty_page(
    page_text: str, *, blocked_dom: bool = False, no_results_dom: bool = False
) -> List[SearchResult]:
    """Return [] for a recognized no-results page; raise for blocked/unrecognized pages."""
    if blocked_dom or (not no_results_dom and _page_has_blocked_text(page_text)):
        raise SearchEngineBlockedError("search engine returned a blocked or anti-bot page")
    if no_results_dom or _page_has_no_results_text(page_text):
        return []
    raise SearchEngineUnexpectedResponseError("search engine returned an unrecognized results page")


def strip_tags(text: str) -> str:
    """Remove HTML tags and unescape entities"""
    return html.unescape(_TAG_RE.sub("", text or "")).strip()


class SearchEngine(Protocol):
    """A search backend"""

    name: str
    supported_sources: frozenset[str]

    async def search(self, query: str, filters: SearchFilters) -> List[SearchResult]: ...


class BraveApiEngine:
    """Official Brave Search API (https://api.search.brave.com)"""

    name = "BraveAPI"
    supported_sources = frozenset({"web", "news"})
    WEB_URL = "https://api.search.brave.com/res/v1/web/search"
    NEWS_URL = "https://api.search.brave.com/res/v1/news/search"

    def __init__(self, api_key: str, http_client: httpx.AsyncClient):
        self._api_key = api_key
        self._http = http_client

    async def search(self, query: str, filters: SearchFilters) -> List[SearchResult]:
        if filters.source not in self.supported_sources:
            return []  # Images and videos are left to the next engine

        is_news = filters.source == "news"
        response = await self._http.get(
            self.NEWS_URL if is_news else self.WEB_URL,
            params={"q": query, **filters.brave_api_params()},
            headers={"Accept": "application/json", "X-Subscription-Token": self._api_key},
        )
        response.raise_for_status()
        try:
            data = response.json()
        except (ValueError, TypeError) as exc:
            raise SearchEngineUnexpectedResponseError(
                "brave api returned malformed json", upstream_status=response.status_code
            ) from exc
        if not isinstance(data, dict):
            raise SearchEngineUnexpectedResponseError(
                "brave api returned an unexpected payload", upstream_status=response.status_code
            )
        if is_news:
            raw_items = data.get("results", [])
        else:
            web = data.get("web", {})
            if web is None:
                web = {}
            if not isinstance(web, dict):
                raise SearchEngineUnexpectedResponseError(
                    "brave api returned an unexpected web payload",
                    upstream_status=response.status_code,
                )
            raw_items = web.get("results", [])
        if not isinstance(raw_items, list) or any(not isinstance(item, dict) for item in raw_items):
            raise SearchEngineUnexpectedResponseError(
                "brave api returned malformed items", upstream_status=response.status_code
            )
        for item in raw_items:
            for key in ("title", "url", "description", "age"):
                value = item.get(key)
                if value is not None and not isinstance(value, str):
                    raise SearchEngineUnexpectedResponseError(
                        "brave api result field has an invalid type",
                        upstream_status=response.status_code,
                    )
        items = raw_items
        return [
            SearchResult(
                title=strip_tags(item.get("title", "")),
                url=item.get("url", ""),
                description=strip_tags(item.get("description", "")),
                timestamp=utc_now_iso(),
                published_date=item.get("age") or None,
            )
            for item in items[: filters.limit]
        ]


def convert_ddgs_result(item: Dict[str, Any], method: str) -> SearchResult:
    """Convert a ddgs result dict to a SearchResult; the fields differ per method."""
    field_map = {
        "news": ("title", "url", "body", "date"),
        "images": ("title", "url", "source", "image"),
        "videos": ("title", "content", "description", "published"),
    }
    expected = field_map.get(method, ("title", "href", "body"))
    for key in expected:
        value = item.get(key)
        if value is not None and not isinstance(value, str):
            raise SearchEngineUnexpectedResponseError("ddgs result field has an invalid type")
    title = item.get("title", "")
    if method == "news":
        return SearchResult(
            title=title,
            url=_preserve_ddg_redirect(item.get("url", "")),
            description=item.get("body", ""),
            timestamp=utc_now_iso(),
            published_date=item.get("date") or None,
        )
    if method == "images":
        description = " | ".join(part for part in (item.get("source"), item.get("image")) if part)
        return SearchResult(
            title=title, url=_preserve_ddg_redirect(item.get("url", "")), description=description
        )
    if method == "videos":
        return SearchResult(
            title=title,
            url=_preserve_ddg_redirect(item.get("content", "")),
            description=item.get("description", ""),
            published_date=item.get("published") or None,
        )
    return SearchResult(
        title=title,
        url=_preserve_ddg_redirect(item.get("href", "")),
        description=item.get("body", ""),
    )


DDGS_DEFAULT_WEB_BACKEND = "startpage"


class DdgsEngine:
    """ddgs metasearch library"""

    name = "DDGS"
    supported_sources = frozenset({"web", "news", "images", "videos"})

    def __init__(self, backend: Optional[str] = None, ddgs_factory: Callable[[], Any] = DDGS):
        """
        Args:
            backend: ddgs backend(s); None/blank uses startpage for web and auto otherwise
            ddgs_factory: Creates the DDGS client, for tests
        """
        self._backend = backend
        self._ddgs_factory = ddgs_factory

    def _resolve_backend(self, source: str) -> str:
        backend = (self._backend or "").strip()
        if backend:
            return backend
        return DDGS_DEFAULT_WEB_BACKEND if source == "web" else "auto"

    async def search(self, query: str, filters: SearchFilters) -> List[SearchResult]:
        method = "text" if filters.source == "web" else filters.source
        kwargs = filters.ddgs_kwargs(self._resolve_backend(filters.source))
        logger.info("DDGS %s search requested", method)

        def run() -> List[Dict[str, Any]]:
            return list(getattr(self._ddgs_factory(), method)(query, **kwargs))

        try:
            raw_results = await asyncio.to_thread(run)
        except DdgsTimeoutException as exc:
            raise SearchEngineTimeoutError("ddgs request timed out") from exc
        except RatelimitException as exc:
            raise SearchEngineRateLimitError("ddgs rate limited") from exc
        except DDGSException as exc:
            if str(exc).strip() == "No results found.":
                return []
            inner = exc.args[0] if exc.args else None
            if isinstance(inner, DdgsTimeoutException):
                raise SearchEngineTimeoutError("ddgs request timed out") from exc
            if isinstance(inner, RatelimitException):
                raise SearchEngineRateLimitError("ddgs rate limited") from exc
            if isinstance(inner, httpx.HTTPStatusError) and inner.response.status_code == 429:
                raise SearchEngineRateLimitError("ddgs rate limited", upstream_status=429) from exc
            raise SearchEngineExecutionError("ddgs execution failed") from exc
        if not isinstance(raw_results, list) or any(
            not isinstance(item, dict) for item in raw_results
        ):
            raise SearchEngineUnexpectedResponseError("ddgs returned malformed result rows")
        return [convert_ddgs_result(item, method) for item in raw_results]


def is_brave_url(url: str) -> bool:
    """Whether a URL points back at Brave itself (e.g. its AI answer links)"""
    host = (urlsplit(url).hostname or "").lower()
    return host == "brave.com" or host.endswith(".brave.com")


class BraveBrowserEngine:
    """Scrapes search.brave.com in the shared browser"""

    name = "Brave"
    supported_sources = frozenset({"web"})
    SEARCH_URL = "https://search.brave.com/search"
    EXTRACT_JS = """
        () => {
            const results = [];
            document.querySelectorAll('.snippet').forEach(el => {
                const titleEl = el.querySelector('a');
                const descEl = el.querySelector('.snippet-description, .snippet-content');
                if (titleEl && descEl) {
                    results.push({
                        title: titleEl.textContent.trim(),
                        url: titleEl.href,
                        description: descEl.textContent.trim()
                    });
                }
            });
            const bodyText = document.body ? document.body.innerText : '';
            const blocked = !!document.querySelector(
                '.captcha, #captcha, [class*="captcha"], [id*="captcha"],' +
                '.anomaly, #anomaly, [class*="anomaly"], [id*="anomaly"]'
            );
            return { results, bodyText: bodyText.slice(0, 4000), blocked };
        }
    """

    def __init__(self, browser: BrowserManager):
        self._browser = browser

    async def search(self, query: str, filters: SearchFilters) -> List[SearchResult]:
        if filters.source not in self.supported_sources:
            return []  # The results page only lists web results

        url = f"{self.SEARCH_URL}?{urlencode({'q': query, 'spellcheck': '1', **filters.brave_web_params()})}"
        logger.info("Browser-based Brave search requested")

        async with self._browser.page() as page:
            await page.goto(url, wait_until="domcontentloaded")
            try:
                await page.wait_for_load_state("networkidle", timeout=5_000)
            except PlaywrightTimeoutError:
                pass
            payload = await page.evaluate(self.EXTRACT_JS)

        if not isinstance(payload, dict):
            raise SearchEngineUnexpectedResponseError("search engine returned an unexpected page")
        raw_results = payload.get("results")
        body_text = payload.get("bodyText")
        blocked = payload.get("blocked", False)
        if (
            not isinstance(raw_results, list)
            or not isinstance(body_text, str)
            or not isinstance(blocked, bool)
        ):
            raise SearchEngineUnexpectedResponseError("search engine returned an unexpected page")

        results: List[SearchResult] = []
        for item in raw_results:
            if not isinstance(item, dict):
                continue
            title, result_url, description = (
                item.get("title"),
                item.get("url"),
                item.get("description"),
            )
            if (
                not isinstance(title, str)
                or not isinstance(result_url, str)
                or not isinstance(description, str)
            ):
                continue
            if is_brave_url(result_url):
                continue
            results.append(SearchResult(title=title, url=result_url, description=description))

        if results:
            return results[: filters.limit]
        return _classify_empty_page(body_text, blocked_dom=bool(blocked))


def _preserve_ddg_redirect(href: str) -> str:
    """Make protocol-relative provider redirects absolute for centralized resolver validation."""
    if isinstance(href, str) and href.startswith("//"):
        return "https:" + href
    return href


def parse_ddg_html(page: str, limit: int) -> List[SearchResult]:
    """Parse results from a DuckDuckGo HTML response.

    A genuine no-match page returns []. Anti-bot/blocked pages, pages whose result nodes are
    malformed, and unrecognized HTML raise SearchEngineResponseError subclasses so the service
    records an engine error instead of a legitimate empty result.
    """
    soup = BeautifulSoup(page, "lxml")
    result_nodes = soup.select(".result")
    results = []
    for result in result_nodes:
        title_el = result.select_one(".result__title a")
        snippet_el = result.select_one(".result__snippet")
        if title_el and snippet_el and title_el.get("href"):
            results.append(
                SearchResult(
                    title=title_el.get_text().strip(),
                    url=_preserve_ddg_redirect(str(title_el["href"])),
                    description=snippet_el.get_text().strip(),
                )
            )
        if len(results) >= limit:
            break
    if results:
        return results

    page_text = soup.get_text(" ", strip=True)
    blocked_dom = bool(soup.select(", ".join(SEARCH_ENGINE_BLOCKED_SELECTORS)))
    no_results_dom = bool(soup.select(", ".join(NO_RESULTS_SELECTORS)))
    if result_nodes and not no_results_dom and not blocked_dom:
        if _page_has_blocked_text(page_text):
            raise SearchEngineBlockedError("search engine returned a blocked or anti-bot page")
        raise SearchEngineUnexpectedResponseError(
            "search engine returned malformed result elements"
        )
    return _classify_empty_page(page_text, blocked_dom=blocked_dom, no_results_dom=no_results_dom)


class DuckDuckGoHtmlEngine:
    """Scrapes the DuckDuckGo HTML results page"""

    name = "DuckDuckGo"
    supported_sources = frozenset({"web"})
    SEARCH_URL = "https://html.duckduckgo.com/html/"

    def __init__(self, http_client: httpx.AsyncClient, user_agent: Callable[[], str]):
        self._http = http_client
        self._user_agent = user_agent

    async def search(self, query: str, filters: SearchFilters) -> List[SearchResult]:
        if filters.source not in self.supported_sources:
            return []  # The HTML page only lists web results

        response = await self._http.get(
            self.SEARCH_URL,
            params={"q": query, **filters.ddg_html_params()},
            headers={"User-Agent": self._user_agent()},
        )
        response.raise_for_status()
        if response.status_code == 202:
            raise SearchEngineRateLimitError(
                "search engine returned a throttled response", upstream_status=202
            )
        if response.status_code != 200:
            raise SearchEngineUnexpectedResponseError(
                "search engine returned an unexpected HTTP status",
                upstream_status=response.status_code,
            )
        return parse_ddg_html(response.text, filters.limit)
