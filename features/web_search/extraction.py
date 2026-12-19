"""Readable content extraction from web pages."""

import asyncio
import json
import logging
import re
import time
from typing import Callable, Optional, Tuple

import httpx
import trafilatura
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from .block_markers import clean_html_for_extraction, html_looks_blocked, short_text_looks_blocked
from .browser import BrowserManager
from .models import EXTRACTION_ERROR_MESSAGES, ExtractionErrorCode
from .observability import current_request_id, current_result_index, safe_url_identifier
from .url_safety import UnsafeURLError, URLGuard

logger = logging.getLogger(__name__)

NETWORK_IDLE_TIMEOUT_MS = 5_000


class ExtractionError(Exception):
    """A classified extraction failure with a fixed safe client message."""

    def __init__(
        self,
        error_code: ExtractionErrorCode,
        *,
        upstream_status: Optional[int] = None,
    ):
        self.error_code = error_code
        self.upstream_status = upstream_status
        super().__init__(EXTRACTION_ERROR_MESSAGES[error_code])


def classify_extraction_error(exc: BaseException) -> ExtractionErrorCode:
    """Map an extraction failure to a stable code without exposing exception text."""
    if isinstance(exc, UnsafeURLError):
        return "url_not_allowed"
    if isinstance(exc, ExtractionError):
        return exc.error_code
    if isinstance(exc, (TimeoutError, httpx.TimeoutException, PlaywrightTimeoutError)):
        return "timeout"
    if isinstance(exc, (httpx.HTTPError, OSError, PlaywrightError)):
        return "fetch_failed"
    return "extraction_failed"


def is_meaningful_content(content: str) -> bool:
    """Whether extracted content is non-empty and not a short blocked/consent marker page."""
    stripped = (content or "").strip()
    return bool(stripped) and not short_text_looks_blocked(stripped)


def html_to_text(html: str, url: Optional[str] = None) -> str:
    """Extract the main content of an HTML page as markdown."""
    text = trafilatura.extract(
        html,
        url=url,
        output_format="markdown",
        include_comments=False,
        include_tables=True,
        favor_recall=True,
    )
    return (text or "").strip()


def truncate(content: str, max_length: Optional[int]) -> str:
    """Truncate content to max_length characters, noting the truncation."""
    if max_length and len(content) > max_length:
        return content[:max_length] + f"\n\n[Content truncated at {max_length} characters]"
    return content


def _media_type(response: httpx.Response) -> str:
    header = response.headers.get("content-type") or ""
    media_type = header.split(";", 1)[0].strip().lower()
    return media_type if re.fullmatch(r"[a-z0-9.+-]+/[a-z0-9.+-]+", media_type) else ""


def _looks_like_html(text: str) -> bool:
    lowered = text.lstrip("\ufeff \t\r\n").lower()
    if lowered.startswith("<?xml"):
        return "<html" in lowered or "<!doctype html" in lowered
    return bool(
        re.match(
            r"\s*(?:<!--.*?-->\s*)?<(?:!doctype\s+html|html|head|body|article|main|div|p|h[1-6]|section|table|ul|ol|form)\b",
            lowered,
            re.DOTALL,
        )
    )


class ContentExtractor:
    """Extracts readable content from URLs."""

    def __init__(
        self,
        http_client: httpx.AsyncClient,
        browser: BrowserManager,
        guard: URLGuard,
        user_agent: Callable[[], str],
    ):
        self._http = http_client
        self._browser = browser
        self._guard = guard
        self._user_agent = user_agent

    async def extract(self, url: str, max_length: Optional[int] = None) -> str:
        """Extract readable content from a URL.

        Raises:
            UnsafeURLError: If the URL, or a redirect, is not a public http(s) URL.
            ExtractionError: Classified extraction failure.
        """
        request_id = current_request_id()
        result_index = current_result_index()
        safe_url = safe_url_identifier(url)
        started = time.monotonic()
        try:
            await self._guard.check(url)
            content, allow_browser = await self._extract_with_http(url)
            if allow_browser:
                browser_started = time.monotonic()
                try:
                    content = await self._extract_with_browser(url)
                except ExtractionError:
                    raise
                except Exception as exc:
                    code = classify_extraction_error(exc)
                    logger.warning(
                        "extraction browser fetch failed: request_id=%s result_index=%s url=%s code=%s duration_ms=%.1f",
                        request_id,
                        result_index,
                        safe_url,
                        code,
                        (time.monotonic() - browser_started) * 1000,
                    )
                    raise ExtractionError(code) from exc
            if max_length and len(content) > max_length:
                logger.info(
                    "content truncation: request_id=%s result_index=%s original_chars=%d max_chars=%d duration_ms=%.1f",
                    current_request_id(),
                    current_result_index(),
                    len(content),
                    max_length,
                    (time.monotonic() - started) * 1000,
                )
            return truncate(content, max_length)
        except UnsafeURLError:
            logger.warning(
                "content extraction failed: request_id=%s result_index=%s url=%s code=url_not_allowed duration_ms=%.1f",
                request_id,
                result_index,
                safe_url,
                (time.monotonic() - started) * 1000,
            )
            raise
        except ExtractionError as exc:
            logger.warning(
                "content extraction failed: request_id=%s result_index=%s url=%s code=%s upstream_status=%s duration_ms=%.1f",
                request_id,
                result_index,
                safe_url,
                exc.error_code,
                exc.upstream_status,
                (time.monotonic() - started) * 1000,
            )
            raise
        finally:
            logger.info(
                "content extraction completed: request_id=%s result_index=%s url=%s duration_ms=%.1f",
                request_id,
                result_index,
                safe_url,
                (time.monotonic() - started) * 1000,
            )

    async def _extract_with_http(self, url: str) -> Tuple[str, bool]:
        request_id = current_request_id()
        result_index = current_result_index()
        safe_url = safe_url_identifier(url)
        fetch_started = time.monotonic()
        try:
            response = await self._http.get(url, headers={"User-Agent": self._user_agent()})
        except UnsafeURLError:
            raise
        except (httpx.InvalidURL, UnicodeError, ValueError) as exc:
            raise UnsafeURLError("URL is malformed") from exc
        except (httpx.TimeoutException, TimeoutError) as exc:
            logger.warning(
                "extraction http fetch failed: request_id=%s result_index=%s url=%s code=timeout duration_ms=%.1f",
                request_id,
                result_index,
                safe_url,
                (time.monotonic() - fetch_started) * 1000,
            )
            raise ExtractionError("timeout") from exc
        except (httpx.HTTPError, OSError) as exc:
            logger.warning(
                "extraction http fetch failed: request_id=%s result_index=%s url=%s code=fetch_failed duration_ms=%.1f",
                request_id,
                result_index,
                safe_url,
                (time.monotonic() - fetch_started) * 1000,
            )
            raise ExtractionError("fetch_failed") from exc

        status = response.status_code
        logger.info(
            "extraction http fetch: request_id=%s result_index=%s url=%s status=%s duration_ms=%.1f",
            request_id,
            result_index,
            safe_url,
            status,
            (time.monotonic() - fetch_started) * 1000,
        )
        if status in (401, 403, 429):
            raise ExtractionError("blocked", upstream_status=status)
        if status == 202:
            raise ExtractionError("fetch_failed", upstream_status=status)
        if status == 204:
            return "", False
        if not (200 <= status < 300):
            raise ExtractionError("fetch_failed", upstream_status=status)

        body_bytes = response.content
        if not body_bytes or not body_bytes.strip():
            return "", False

        parse_started = time.monotonic()
        media_type = _media_type(response)
        if media_type == "application/json" or media_type.endswith("+json"):
            try:
                data = json.loads(response.text)
            except (ValueError, TypeError) as exc:
                logger.warning(
                    "extraction content-type parse failed: request_id=%s result_index=%s media_type=%s code=extraction_failed duration_ms=%.1f",
                    request_id,
                    result_index,
                    media_type,
                    (time.monotonic() - parse_started) * 1000,
                )
                raise ExtractionError("extraction_failed") from exc
            content = json.dumps(data, ensure_ascii=False, indent=2)
            logger.info(
                "extraction content-type parse: request_id=%s result_index=%s url=%s media_type=%s duration_ms=%.1f",
                request_id,
                result_index,
                safe_url,
                media_type,
                (time.monotonic() - parse_started) * 1000,
            )
            return content, False

        if (
            media_type in ("text/plain", "text/markdown", "application/xml", "text/xml")
            or (
                media_type.endswith("+xml")
                and media_type != "application/xhtml+xml"
                and not media_type.startswith("image/")
            )
            or (media_type.startswith("text/") and media_type != "text/html")
        ):
            logger.info(
                "extraction content-type parse: request_id=%s result_index=%s media_type=%s duration_ms=%.1f",
                request_id,
                result_index,
                media_type,
                (time.monotonic() - parse_started) * 1000,
            )
            return response.text, False

        if media_type in ("text/html", "application/xhtml+xml") or not media_type:
            if not media_type and not _looks_like_html(response.text):
                logger.warning(
                    "extraction content-type parse failed: request_id=%s result_index=%s code=extraction_failed media_type=missing duration_ms=%.1f",
                    request_id,
                    result_index,
                    (time.monotonic() - parse_started) * 1000,
                )
                raise ExtractionError("extraction_failed")
            html = response.text
            if html_looks_blocked(html):
                raise ExtractionError("blocked", upstream_status=status)
            try:
                content = await asyncio.to_thread(
                    html_to_text, clean_html_for_extraction(html), str(response.url)
                )
            except Exception as exc:
                logger.warning(
                    "extraction content-type parse failed: request_id=%s result_index=%s media_type=text/html code=extraction_failed duration_ms=%.1f",
                    request_id,
                    result_index,
                    (time.monotonic() - parse_started) * 1000,
                )
                raise ExtractionError("extraction_failed") from exc
            logger.info(
                "extraction content-type parse: request_id=%s result_index=%s url=%s media_type=text/html duration_ms=%.1f",
                request_id,
                result_index,
                safe_url,
                (time.monotonic() - parse_started) * 1000,
            )
            return content, not content.strip()

        logger.warning(
            "extraction content-type parse failed: request_id=%s result_index=%s media_type=%s code=extraction_failed duration_ms=%.1f",
            request_id,
            result_index,
            media_type,
            (time.monotonic() - parse_started) * 1000,
        )
        raise ExtractionError("extraction_failed")

    async def _extract_with_browser(self, url: str) -> str:
        request_id = current_request_id()
        result_index = current_result_index()
        safe_url = safe_url_identifier(url)
        started = time.monotonic()
        async with self._browser.page() as page:
            try:
                navigation = await page.goto(url, wait_until="domcontentloaded")
            except PlaywrightTimeoutError as exc:
                raise ExtractionError("timeout") from exc
            except PlaywrightError as exc:
                raise ExtractionError("fetch_failed") from exc
            status = getattr(navigation, "status", None) if navigation is not None else None
            if status is not None:
                if status in (401, 403, 429):
                    raise ExtractionError("blocked", upstream_status=status)
                if not (200 <= status < 300):
                    raise ExtractionError("fetch_failed", upstream_status=status)
            try:
                await page.wait_for_load_state("networkidle", timeout=NETWORK_IDLE_TIMEOUT_MS)
            except PlaywrightTimeoutError:
                pass  # Use whatever has rendered so far
            try:
                html = await page.content()
                if html_looks_blocked(html):
                    raise ExtractionError("blocked", upstream_status=status)
                content = await asyncio.to_thread(
                    html_to_text, clean_html_for_extraction(html), url
                )
                if not content:
                    body = await page.evaluate("() => document.body ? document.body.innerText : ''")
                    if isinstance(body, str):
                        candidate = body.strip()
                        if candidate and not is_meaningful_content(candidate):
                            raise ExtractionError("blocked")
                        content = candidate
            except PlaywrightTimeoutError as exc:
                raise ExtractionError("timeout") from exc
            except PlaywrightError as exc:
                raise ExtractionError("fetch_failed") from exc
            logger.info(
                "extraction browser fetch: request_id=%s result_index=%s url=%s status=%s duration_ms=%.1f",
                request_id,
                result_index,
                safe_url,
                status,
                (time.monotonic() - started) * 1000,
            )
            return content.strip()
