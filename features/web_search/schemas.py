"""
Typed MCP output boundary models for the web search tools (issue #26, #28).

These pydantic models declare each tool's ``outputSchema``; the FastMCP tool layer renders them
alongside the unchanged human Markdown via a ``ToolResult``. They are deliberately separate from the
transport-agnostic ``SearchResult`` dataclass in ``models.py``.
"""

from typing import Any, Dict, List, Optional, Sequence

from fastmcp.tools import ToolResult
from mcp.types import TextContent
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .models import (
    EXTRACTION_ERROR_MESSAGES,
    EngineErrorCode,
    EngineRole,
    EngineStatus,
    ExtractionErrorCode,
    ExtractionStatus,
    FallbackDecision,
    FallbackReason,
    FallbackStatus,
    SearchStatus,
    utc_now_iso,
)
from .observability import current_request_id, new_request_id


class EngineOutcomeItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    engine: str
    role: EngineRole
    status: EngineStatus
    result_count: int = Field(ge=0)
    error_code: Optional[EngineErrorCode]
    retryable: bool
    upstream_status: Optional[int]

    @model_validator(mode="after")
    def _consistent_outcome(self) -> "EngineOutcomeItem":
        if self.upstream_status is not None and not (100 <= self.upstream_status <= 599):
            raise ValueError("upstream_status must be a valid HTTP status or null")
        if self.status in ("success", "empty", "unsupported"):
            if self.error_code is not None or self.retryable or self.upstream_status is not None:
                raise ValueError(
                    f"{self.status} outcome requires null error_code/upstream_status and retryable=false"
                )
        elif self.status == "timeout":
            if self.error_code != "timeout" or self.retryable:
                raise ValueError("timeout requires error_code='timeout' and retryable=false")
        elif self.status == "error":
            if self.error_code is None:
                raise ValueError("error outcome requires an error_code")
            if self.error_code in ("timeout", "blocked", "unexpected_response", "invalid_result"):
                if self.retryable:
                    raise ValueError(f"{self.error_code} must not be retryable")
        return self


class FallbackDecisionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    engine: Optional[str]
    status: FallbackStatus
    reason: FallbackReason

    @model_validator(mode="after")
    def _consistent_decision(self) -> "FallbackDecisionItem":
        allowed = {
            "not_configured": {"no_fallback_engine"},
            "not_eligible": {"fallback_unsupported_source", "source_not_web"},
            "not_needed": {"results_at_limit"},
            "attempted": {"results_below_limit"},
        }
        if self.reason not in allowed[self.status]:
            raise ValueError(
                f"fallback reason {self.reason!r} is inconsistent with status {self.status!r}"
            )
        if self.status == "not_configured" and self.engine is not None:
            raise ValueError("not_configured fallback requires engine=null")
        if self.status != "not_configured" and self.engine is None:
            raise ValueError(f"{self.status} fallback requires a configured engine name")
        return self


class SearchResultItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    url: str
    description: str
    engines: List[str]
    published_date: Optional[str]
    retrieved_at: str
    full_content: Optional[str]
    content_preview: Optional[str]
    word_count: int
    fetch_status: ExtractionStatus
    error_code: Optional[ExtractionErrorCode]
    error: Optional[str]

    @model_validator(mode="after")
    def _consistent_extraction_state(self) -> "SearchResultItem":
        if self.fetch_status in ("not_requested", "empty"):
            if (
                self.full_content is not None
                or self.content_preview is not None
                or self.word_count != 0
                or self.error_code is not None
                or self.error is not None
            ):
                raise ValueError(
                    f"{self.fetch_status} extraction requires null content/preview/error_code/error"
                    " and 0 words"
                )
        elif self.fetch_status == "success":
            if (
                self.full_content is None
                or not self.full_content.strip()
                or self.content_preview is None
                or not self.content_preview.strip()
                or self.word_count <= 0
                or self.error_code is not None
                or self.error is not None
            ):
                raise ValueError(
                    "successful extraction requires non-empty content/preview, words > 0,"
                    " no error_code/error"
                )
        elif self.fetch_status == "error":
            if (
                self.full_content is not None
                or self.content_preview is not None
                or self.word_count != 0
                or self.error_code is None
                or self.error is None
                or self.error != EXTRACTION_ERROR_MESSAGES[self.error_code]
            ):
                raise ValueError(
                    "failed extraction requires null content/preview, 0 words, a stable error_code"
                    " and its sanitized message"
                )
        return self


def _validate_search_status(
    status: SearchStatus, results: Sequence[Any], total_results: int
) -> None:
    if total_results != len(results):
        raise ValueError("total_results must equal len(results)")
    if status == "empty" and results:
        raise ValueError("status 'empty' requires no results")
    if status == "success" and not results:
        raise ValueError("status 'success' requires at least one result")


class SearchResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str
    results: List[SearchResultItem]
    total_results: int
    status: SearchStatus
    engine_outcomes: List[EngineOutcomeItem]
    fallback: FallbackDecisionItem
    request_id: str

    @model_validator(mode="after")
    def _consistent_status(self) -> "SearchResponse":
        _validate_search_status(self.status, self.results, self.total_results)
        return self


class SummaryItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    url: str
    description: str
    engines: List[str]
    published_date: Optional[str]
    retrieved_at: str


class SummaryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str
    results: List[SummaryItem]
    total_results: int
    status: SearchStatus
    engine_outcomes: List[EngineOutcomeItem]
    fallback: FallbackDecisionItem
    request_id: str

    @model_validator(mode="after")
    def _consistent_status(self) -> "SummaryResponse":
        _validate_search_status(self.status, self.results, self.total_results)
        return self


class PageContent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str
    content: str
    word_count: int
    request_id: str
    retrieved_at: str


def _blank_to_none(value: Any) -> Optional[str]:
    """An empty extracted-text value is exposed as null, not an empty string."""
    return value or None


def _build_outcomes(data: Dict[str, Any]) -> List[EngineOutcomeItem]:
    return [EngineOutcomeItem.model_validate(item) for item in data["engine_outcomes"]]


def _build_fallback(data: Dict[str, Any]) -> FallbackDecisionItem:
    raw = data["fallback"]
    if isinstance(raw, FallbackDecision):
        raw = raw.to_dict()
    return FallbackDecisionItem.model_validate(raw)


def _resolve_request_id(data: Dict[str, Any], request_id: Optional[str]) -> str:
    return request_id or data.get("request_id") or current_request_id() or new_request_id()


def build_search_response(data: Dict[str, Any], request_id: Optional[str] = None) -> SearchResponse:
    """Build the full search boundary model from a service ``search_and_extract`` dict."""
    retrieved_at = utc_now_iso()
    items = [
        SearchResultItem(
            title=result.get("title") or "",
            url=result.get("url") or "",
            description=result.get("description") or "",
            engines=result.get("engines", []) or [],
            published_date=result.get("published_date") or None,
            retrieved_at=retrieved_at,
            full_content=_blank_to_none(result.get("full_content", "")),
            content_preview=_blank_to_none(result.get("content_preview", "")),
            word_count=result.get("word_count", 0),
            fetch_status=result.get("fetch_status", "not_requested"),
            error_code=result.get("error_code") or None,
            error=result.get("error") or None,
        )
        for result in data["results"]
    ]
    return SearchResponse(
        query=data["query"],
        results=items,
        total_results=data["total_results"],
        status=data["status"],
        engine_outcomes=_build_outcomes(data),
        fallback=_build_fallback(data),
        request_id=_resolve_request_id(data, request_id),
    )


def build_summary_response(
    data: Dict[str, Any], request_id: Optional[str] = None
) -> SummaryResponse:
    retrieved_at = utc_now_iso()
    items = [
        SummaryItem(
            title=result.get("title") or "",
            url=result.get("url") or "",
            description=result.get("description") or "",
            engines=result.get("engines", []) or [],
            published_date=result.get("published_date") or None,
            retrieved_at=retrieved_at,
        )
        for result in data["results"]
    ]
    return SummaryResponse(
        query=data["query"],
        results=items,
        total_results=data["total_results"],
        status=data["status"],
        engine_outcomes=_build_outcomes(data),
        fallback=_build_fallback(data),
        request_id=_resolve_request_id(data, request_id),
    )


def build_page_content(url: str, content: str, request_id: Optional[str] = None) -> PageContent:
    return PageContent(
        url=url,
        content=content,
        word_count=len(content.split()),
        request_id=request_id or current_request_id() or new_request_id(),
        retrieved_at=utc_now_iso(),
    )


def error_envelope(
    code: str,
    message: str,
    details: Optional[Dict[str, Any]] = None,
    *,
    text: Optional[str] = None,
) -> ToolResult:
    """A tool failure: human-readable content plus the structured error the client branches on."""
    error: Dict[str, Any] = {"code": code, "message": message}
    if details is not None:
        error["details"] = details
    return ToolResult(
        content=[TextContent(type="text", text=text or message)],
        structured_content={"error": error},
        is_error=True,
    )
