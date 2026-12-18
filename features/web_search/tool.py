"""
Web Search Tool Implementation

Provides web search tools through the MCP protocol. Each tool advertises an ``outputSchema`` and
returns a ``ToolResult`` carrying human-readable Markdown and a schema-valid ``structuredContent``
object built from the same service result.
"""

import functools
import logging
import time
from typing import Any, Callable, Dict, Optional, TypeVar, cast

from fastmcp import FastMCP
from fastmcp.tools import ToolResult
from mcp.types import TextContent
from mcp_service_kit.utils import inject_docstring, load_instruction

from .extraction import ExtractionError
from .filters import SearchFilters
from .models import (
    EXTRACTION_ERROR_MESSAGES,
    FallbackDecision,
    SearchExecutionError,
    exception_class_chain,
)
from .observability import current_request_id, new_request_id, request_scope
from .schemas import (
    EngineOutcomeItem,
    PageContent,
    SearchResponse,
    SummaryResponse,
    build_page_content,
    build_search_response,
    build_summary_response,
    error_envelope,
)
from .service import WebSearchService
from .url_safety import UnsafeURLError

logger = logging.getLogger(__name__)

F = TypeVar("F", bound=Callable[..., Any])


def docstring_from(filename: str) -> Callable[[F], F]:
    """Typed wrapper for inject_docstring, which has no return annotation."""
    return cast(Callable[[F], F], inject_docstring(lambda: load_instruction(filename, __file__)))


def request_scoped(func: F) -> F:
    """Bind one request_id for a tool invocation."""

    @functools.wraps(func)
    async def wrapper(*args: Any, **kwargs: Any) -> Any:
        with request_scope():
            return await func(*args, **kwargs)

    return cast(F, wrapper)


def engines_line(result: Dict[str, Any]) -> str:
    """'Engines: A, B' line for a result, or '' when it lists no engines."""
    engines = result.get("engines")
    return f"Engines: {', '.join(engines)}\n" if engines else ""


def _log_failure(
    tool_name: str,
    code: str,
    exc: BaseException,
    request_id: Optional[str] = None,
    duration_ms: float = 0.0,
) -> None:
    """Log a provider failure with only safe identifiers and exception class names."""
    log = logger.error if code == "internal_error" else logger.warning
    log(
        "MCP tool %r failed: code=%s exceptions=%s request_id=%s duration_ms=%.1f",
        tool_name,
        code,
        exception_class_chain(exc),
        request_id or "none",
        duration_ms,
    )


def _format_outcome(outcome: Dict[str, Any]) -> str:
    parts = [
        f"- {outcome.get('engine')} ({outcome.get('role')}): {outcome.get('status')}, "
        f"results={outcome.get('result_count')}"
    ]
    if outcome.get("error_code"):
        parts.append(f"code={outcome['error_code']}")
    if outcome.get("upstream_status") is not None:
        parts.append(f"upstream_status={outcome['upstream_status']}")
    parts.append(f"retryable={'true' if outcome.get('retryable') else 'false'}")
    return ", ".join(parts)


def _format_fallback(decision: Any) -> str:
    raw = decision.to_dict() if isinstance(decision, FallbackDecision) else decision
    return f"{raw.get('engine') or 'none'} ({raw.get('status')}: {raw.get('reason')})"


def _provider_error_text(code: str, message: str, details: Optional[Dict[str, Any]]) -> str:
    lines = [f"Error code: {code}", message]
    if not details:
        return "\n".join(lines)
    if details.get("request_id"):
        lines.append(f"Request ID: {details['request_id']}")
    if code == "search_failed":
        lines.append("Engine outcomes:")
        lines.extend(_format_outcome(item) for item in details.get("engine_outcomes", []))
        lines.append(f"Reason: {details.get('reason')}")
        lines.append(f"Fallback: {_format_fallback(details.get('fallback'))}")
    return "\n".join(lines)


def _diagnostics_footer(result: Dict[str, Any]) -> str:
    lines = [
        f"Status: {result.get('status')}",
        "Engine outcomes:",
        *[_format_outcome(item) for item in result.get("engine_outcomes", [])],
        f"Fallback: {_format_fallback(result.get('fallback'))}",
        f"Request ID: {result.get('request_id')}",
    ]
    return "\n".join(lines) + "\n"


def _search_failure_details(
    exc: SearchExecutionError, request_id: Optional[str] = None
) -> Dict[str, Any]:
    fallback = exc.fallback or FallbackDecision(
        engine=None, status="not_configured", reason="no_fallback_engine"
    )
    return {
        "reason": exc.reason,
        "engine_outcomes": [
            EngineOutcomeItem.model_validate(outcome.to_dict()).model_dump(mode="json")
            for outcome in (exc.outcomes or [])
        ],
        "fallback": fallback.to_dict(),
        "request_id": request_id or exc.request_id,
    }


def _internal_error(tool_name: str, request_id: Optional[str] = None) -> ToolResult:
    rid = request_id or current_request_id() or new_request_id()
    message = f"Tool '{tool_name}' failed with an internal error"
    details = {"request_id": rid}
    return error_envelope(
        "internal_error",
        message,
        details,
        text=_provider_error_text("internal_error", message, details),
    )


def _success_result(model: Any, text: str) -> ToolResult:
    return ToolResult(
        content=[TextContent(type="text", text=text)],
        structured_content=model.model_dump(mode="json"),
    )


@request_scoped
async def _call_full_web_search(
    web_search_service: WebSearchService,
    query: str,
    limit: int,
    include_content: bool,
    max_content_length: Optional[int],
    top_n: Optional[int],
    recency_days: Optional[int],
    source: Optional[str],
    language: Optional[str],
    country: Optional[str],
) -> ToolResult:
    started = time.monotonic()
    request_id = current_request_id() or new_request_id()
    filters = SearchFilters.from_tool_args(limit, top_n, recency_days, source, language, country)
    logger.info(
        "MCP tool full_web_search: request_id=%s query_chars=%d source=%s limit=%d",
        request_id,
        len(query),
        filters.source,
        filters.limit,
    )
    try:
        result = await web_search_service.search_and_extract(
            query,
            filters,
            include_content=include_content,
            max_content_length=max_content_length,
        )
    except SearchExecutionError as exc:
        try:
            details = _search_failure_details(exc, request_id)
        except Exception as detail_exc:
            _log_failure(
                "full_web_search",
                "internal_error",
                detail_exc,
                request_id,
                (time.monotonic() - started) * 1000,
            )
            return _internal_error("full_web_search", request_id)
        message = str(exc)
        logger.warning(
            "MCP tool %r failed: code=%s exceptions=%s request_id=%s duration_ms=%.1f",
            "full_web_search",
            "search_failed",
            exception_class_chain(exc),
            request_id,
            (time.monotonic() - started) * 1000,
        )
        return error_envelope(
            "search_failed",
            message,
            details,
            text=_provider_error_text("search_failed", message, details),
        )
    except Exception as exc:
        _log_failure(
            "full_web_search",
            "internal_error",
            exc,
            request_id,
            (time.monotonic() - started) * 1000,
        )
        return _internal_error("full_web_search", request_id)
    result["request_id"] = request_id

    response_text = (
        f"Search completed for '{result['query']}' with {result['total_results']} results:\n\n"
    )
    for index, item in enumerate(result.get("results") or [], 1):
        response_text += f"**{index}. {item.get('title', '')}**\n"
        response_text += f"URL: {item.get('url', '')}\n"
        response_text += f"Description: {item.get('description', '')}\n"
        response_text += engines_line(item)
        if item.get("full_content"):
            response_text += f"\n**Full Content:**\n{item['full_content']}\n"
        elif item.get("fetch_status") == "error":
            response_text += (
                f"\n**Content Extraction Failed:** {item.get('error') or 'Unknown error'}\n"
            )
        response_text += "\n---\n\n"
    text = response_text + _diagnostics_footer(result)
    try:
        response = build_search_response(result, request_id=request_id)
    except Exception as exc:
        _log_failure(
            "full_web_search",
            "internal_error",
            exc,
            request_id,
            (time.monotonic() - started) * 1000,
        )
        return _internal_error("full_web_search", request_id)
    logger.info(
        "MCP tool full_web_search completed: request_id=%s status=%s results=%d duration_ms=%.1f",
        request_id,
        response.status,
        response.total_results,
        (time.monotonic() - started) * 1000,
    )
    return _success_result(response, text)


@request_scoped
async def _call_summaries(
    web_search_service: WebSearchService,
    query: str,
    limit: int,
    top_n: Optional[int],
    recency_days: Optional[int],
    source: Optional[str],
    language: Optional[str],
    country: Optional[str],
) -> ToolResult:
    started = time.monotonic()
    request_id = current_request_id() or new_request_id()
    filters = SearchFilters.from_tool_args(limit, top_n, recency_days, source, language, country)
    logger.info(
        "MCP tool get_web_search_summaries: request_id=%s query_chars=%d source=%s limit=%d",
        request_id,
        len(query),
        filters.source,
        filters.limit,
    )
    try:
        result = await web_search_service.search_summaries(query, filters)
    except SearchExecutionError as exc:
        try:
            details = _search_failure_details(exc, request_id)
        except Exception as detail_exc:
            _log_failure(
                "get_web_search_summaries",
                "internal_error",
                detail_exc,
                request_id,
                (time.monotonic() - started) * 1000,
            )
            return _internal_error("get_web_search_summaries", request_id)
        logger.warning(
            "MCP tool %r failed: code=%s exceptions=%s request_id=%s duration_ms=%.1f",
            "get_web_search_summaries",
            "search_failed",
            exception_class_chain(exc),
            request_id,
            (time.monotonic() - started) * 1000,
        )
        return error_envelope(
            "search_failed",
            str(exc),
            details,
            text=_provider_error_text("search_failed", str(exc), details),
        )
    except Exception as exc:
        _log_failure(
            "get_web_search_summaries",
            "internal_error",
            exc,
            request_id,
            (time.monotonic() - started) * 1000,
        )
        return _internal_error("get_web_search_summaries", request_id)
    result["request_id"] = request_id

    response_text = (
        f"Search summaries for '{result['query']}' with {result['total_results']} results:\n\n"
    )
    for index, item in enumerate(result.get("results") or [], 1):
        response_text += f"**{index}. {item.get('title', '')}**\n"
        response_text += f"URL: {item.get('url', '')}\n"
        response_text += f"Description: {item.get('description', '')}\n"
        response_text += engines_line(item)
        response_text += "\n---\n\n"
    text = response_text + _diagnostics_footer(result)
    try:
        response = build_summary_response(result, request_id=request_id)
    except Exception as exc:
        _log_failure(
            "get_web_search_summaries",
            "internal_error",
            exc,
            request_id,
            (time.monotonic() - started) * 1000,
        )
        return _internal_error("get_web_search_summaries", request_id)
    logger.info(
        "MCP tool get_web_search_summaries completed: request_id=%s status=%s results=%d duration_ms=%.1f",
        request_id,
        response.status,
        response.total_results,
        (time.monotonic() - started) * 1000,
    )
    return _success_result(response, text)


@request_scoped
async def _call_single_page(
    web_search_service: WebSearchService,
    url: str,
    max_content_length: Optional[int],
) -> ToolResult:
    started = time.monotonic()
    request_id = current_request_id() or new_request_id()
    logger.info(
        "MCP tool get_single_web_page_content: request_id=%s url_chars=%d",
        request_id,
        len(url),
    )
    try:
        content = await web_search_service.extract_single_page(
            url, max_content_length=max_content_length
        )
    except UnsafeURLError as exc:
        details: Dict[str, Any] = {"request_id": request_id}
        logger.warning(
            "MCP tool %r failed: code=url_not_allowed request_id=%s duration_ms=%.1f",
            "get_single_web_page_content",
            request_id,
            (time.monotonic() - started) * 1000,
        )
        message = f"URL not allowed: {exc}"
        return error_envelope(
            "url_not_allowed",
            message,
            details,
            text=_provider_error_text("url_not_allowed", message, details),
        )
    except Exception as exc:
        extraction_code = exc.error_code if isinstance(exc, ExtractionError) else None
        if isinstance(extraction_code, str) and extraction_code in EXTRACTION_ERROR_MESSAGES:
            provider_code = (
                "extraction_blocked" if extraction_code == "blocked" else extraction_code
            )
            message = EXTRACTION_ERROR_MESSAGES[cast(Any, extraction_code)]
            error_details: Dict[str, Any] = {"request_id": request_id}
            upstream_status = getattr(exc, "upstream_status", None)
            if upstream_status is not None:
                error_details["upstream_status"] = upstream_status
            logger.warning(
                "MCP tool %r failed: code=%s request_id=%s duration_ms=%.1f",
                "get_single_web_page_content",
                provider_code,
                request_id,
                (time.monotonic() - started) * 1000,
            )
            return error_envelope(
                provider_code,
                message,
                error_details,
                text=_provider_error_text(provider_code, message, error_details),
            )
        _log_failure(
            "get_single_web_page_content",
            "internal_error",
            exc,
            request_id,
            (time.monotonic() - started) * 1000,
        )
        return _internal_error("get_single_web_page_content", request_id)

    page = build_page_content(url, content, request_id=request_id)
    text = f"**Page Content from: {url}**\n\n{content}\n\n**Word count:** {page.word_count}\n"
    logger.info(
        "MCP tool get_single_web_page_content completed: request_id=%s words=%d duration_ms=%.1f",
        request_id,
        page.word_count,
        (time.monotonic() - started) * 1000,
    )
    return _success_result(page, text)


def register_tool(mcp: FastMCP, web_search_service: WebSearchService) -> None:
    """Register web search tools with the MCP server."""

    @mcp.tool(output_schema=SearchResponse.model_json_schema())
    @docstring_from("instructions.md")
    async def full_web_search(
        query: str,
        limit: int = 5,
        include_content: bool = True,
        max_content_length: Optional[int] = None,
        top_n: Optional[int] = None,
        recency_days: Optional[int] = None,
        source: Optional[str] = None,
        language: Optional[str] = None,
        country: Optional[str] = None,
    ) -> ToolResult:
        """Comprehensive web search with full content extraction."""
        return await _call_full_web_search(
            web_search_service,
            query,
            limit,
            include_content,
            max_content_length,
            top_n,
            recency_days,
            source,
            language,
            country,
        )

    @mcp.tool(output_schema=SummaryResponse.model_json_schema())
    @docstring_from("instructions_summaries.md")
    async def get_web_search_summaries(
        query: str,
        limit: int = 5,
        top_n: Optional[int] = None,
        recency_days: Optional[int] = None,
        source: Optional[str] = None,
        language: Optional[str] = None,
        country: Optional[str] = None,
    ) -> ToolResult:
        """Lightweight web search returning only summaries."""
        return await _call_summaries(
            web_search_service, query, limit, top_n, recency_days, source, language, country
        )

    @mcp.tool(output_schema=PageContent.model_json_schema())
    @docstring_from("instructions_single_page.md")
    async def get_single_web_page_content(
        url: str, max_content_length: Optional[int] = None
    ) -> ToolResult:
        """Extract content from a single webpage."""
        return await _call_single_page(web_search_service, url, max_content_length)
