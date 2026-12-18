"""
Web Search Tool Implementation

Provides web search tools through the MCP protocol. Each tool advertises an ``outputSchema`` and
returns a ``ToolResult`` carrying both the human-readable Markdown (unchanged from earlier releases)
and a schema-valid ``structuredContent`` object built from the same service result.
"""

import logging
from typing import Any, Callable, Dict, Optional, TypeVar, cast

from fastmcp import FastMCP
from fastmcp.tools import ToolResult
from mcp.types import TextContent
from mcp_service_kit.utils import inject_docstring, load_instruction

from .filters import SearchFilters
from .models import SearchExecutionError, exception_class_chain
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
    """Typed wrapper for inject_docstring, which has no return annotation"""
    return cast(Callable[[F], F], inject_docstring(lambda: load_instruction(filename, __file__)))


def engines_line(result: Dict[str, Any]) -> str:
    """'Engines: A, B' line for a result, or "" when it lists no engines"""
    engines = result.get("engines")
    return f"Engines: {', '.join(engines)}\n" if engines else ""


def _log_failure(tool_name: str, code: str, exc: BaseException) -> None:
    """Log a provider failure with only safe identifiers and exception class names"""
    log = logger.error if code == "internal_error" else logger.warning
    log(
        "MCP tool %r failed: code=%s exceptions=%s",
        tool_name,
        code,
        exception_class_chain(exc),
    )


def _internal_error(tool_name: str) -> ToolResult:
    return error_envelope("internal_error", f"Tool '{tool_name}' failed with an internal error")


def _search_failure_details(exc: SearchExecutionError) -> Dict[str, Any]:
    return {
        "reason": exc.reason,
        "engine_outcomes": [
            EngineOutcomeItem.model_validate(outcome.to_dict()).model_dump(mode="json")
            for outcome in exc.outcomes
        ],
    }


def register_tool(mcp: FastMCP, web_search_service: WebSearchService) -> None:
    """
    Register web search tools with the MCP server

    Args:
        mcp: FastMCP server instance
        web_search_service: WebSearchService instance
    """

    @mcp.tool(output_schema=SearchResponse.model_json_schema())
    @docstring_from("instructions.md")
    async def full_web_search(
        query: str,
        limit: int = 5,
        include_content: bool = True,
        max_content_length: Optional[int] = None,
        top_n: Optional[int] = None,  # Alternative name for limit (for compatibility)
        recency_days: Optional[int] = None,
        source: Optional[str] = None,
        language: Optional[str] = None,
        country: Optional[str] = None,
    ) -> ToolResult:
        """Comprehensive web search with full content extraction"""
        filters = SearchFilters.from_tool_args(
            limit, top_n, recency_days, source, language, country
        )
        logger.info(
            "MCP tool full_web_search: query_chars=%d source=%s limit=%d",
            len(query),
            filters.source,
            filters.limit,
        )

        try:
            result = await web_search_service.search_and_extract(
                query=query,
                filters=filters,
                include_content=include_content,
                max_content_length=max_content_length,
            )
        except SearchExecutionError as exc:
            try:
                details = _search_failure_details(exc)
            except Exception as detail_exc:
                _log_failure("full_web_search", "internal_error", detail_exc)
                return _internal_error("full_web_search")
            _log_failure("full_web_search", "search_failed", exc)
            return error_envelope("search_failed", str(exc), details)
        except Exception as exc:
            _log_failure("full_web_search", "internal_error", exc)
            return _internal_error("full_web_search")

        try:
            response_text = f"Search completed for '{result['query']}' with {result['total_results']} results:\n\n"

            for i, search_result in enumerate(result["results"], 1):
                response_text += f"**{i}. {search_result['title']}**\n"
                response_text += f"URL: {search_result['url']}\n"
                response_text += f"Description: {search_result['description']}\n"
                response_text += engines_line(search_result)

                if search_result.get("full_content"):
                    response_text += f"\n**Full Content:**\n{search_result['full_content']}\n"
                elif search_result.get("fetch_status") == "error":
                    response_text += (
                        f"\n**Content Extraction Failed:** "
                        f"{search_result.get('error') or 'Unknown error'}\n"
                    )

                response_text += "\n---\n\n"

            logger.info(f"MCP tool full_web_search completed: {result['total_results']} results")
            model = build_search_response(result)
            return ToolResult(
                content=[TextContent(type="text", text=response_text)],
                structured_content=model.model_dump(mode="json"),
            )
        except Exception as exc:
            _log_failure("full_web_search", "internal_error", exc)
            return _internal_error("full_web_search")

    @mcp.tool(output_schema=SummaryResponse.model_json_schema())
    @docstring_from("instructions_summaries.md")
    async def get_web_search_summaries(
        query: str,
        limit: int = 5,
        top_n: Optional[int] = None,  # Alternative name for limit (for compatibility)
        recency_days: Optional[int] = None,
        source: Optional[str] = None,
        language: Optional[str] = None,
        country: Optional[str] = None,
    ) -> ToolResult:
        """Lightweight web search returning only summaries"""
        filters = SearchFilters.from_tool_args(
            limit, top_n, recency_days, source, language, country
        )
        logger.info(
            "MCP tool get_web_search_summaries: query_chars=%d source=%s limit=%d",
            len(query),
            filters.source,
            filters.limit,
        )

        try:
            result = await web_search_service.search_summaries(query=query, filters=filters)
        except SearchExecutionError as exc:
            try:
                details = _search_failure_details(exc)
            except Exception as detail_exc:
                _log_failure("get_web_search_summaries", "internal_error", detail_exc)
                return _internal_error("get_web_search_summaries")
            _log_failure("get_web_search_summaries", "search_failed", exc)
            return error_envelope("search_failed", str(exc), details)
        except Exception as exc:
            _log_failure("get_web_search_summaries", "internal_error", exc)
            return _internal_error("get_web_search_summaries")

        try:
            response_text = f"Search summaries for '{result['query']}' with {result['total_results']} results:\n\n"

            for i, summary in enumerate(result["results"], 1):
                response_text += f"**{i}. {summary['title']}**\n"
                response_text += f"URL: {summary['url']}\n"
                response_text += f"Description: {summary['description']}\n"
                response_text += engines_line(summary)
                response_text += "\n---\n\n"

            logger.info(
                f"MCP tool get_web_search_summaries completed: {result['total_results']} results"
            )
            model = build_summary_response(result)
            return ToolResult(
                content=[TextContent(type="text", text=response_text)],
                structured_content=model.model_dump(mode="json"),
            )
        except Exception as exc:
            _log_failure("get_web_search_summaries", "internal_error", exc)
            return _internal_error("get_web_search_summaries")

    @mcp.tool(output_schema=PageContent.model_json_schema())
    @docstring_from("instructions_single_page.md")
    async def get_single_web_page_content(
        url: str, max_content_length: Optional[int] = None
    ) -> ToolResult:
        """Extract content from a single webpage"""
        logger.info("MCP tool get_single_web_page_content: url_chars=%d", len(url))

        try:
            content = await web_search_service.extract_single_page(
                url=url, max_content_length=max_content_length
            )
        except UnsafeURLError as exc:
            _log_failure("get_single_web_page_content", "url_not_allowed", exc)
            return error_envelope("url_not_allowed", f"URL not allowed: {exc}")
        except Exception as exc:
            _log_failure("get_single_web_page_content", "internal_error", exc)
            return _internal_error("get_single_web_page_content")

        try:
            model = build_page_content(url, content)

            response_text = f"**Page Content from: {url}**\n\n{content}\n\n"
            response_text += f"**Word count:** {model.word_count}\n"

            logger.info(f"MCP tool get_single_web_page_content completed: {model.word_count} words")
            return ToolResult(
                content=[TextContent(type="text", text=response_text)],
                structured_content=model.model_dump(mode="json"),
            )
        except Exception as exc:
            _log_failure("get_single_web_page_content", "internal_error", exc)
            return _internal_error("get_single_web_page_content")
