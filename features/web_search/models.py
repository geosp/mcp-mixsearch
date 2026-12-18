"""
Models for the web search feature
"""

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any, Dict, List, Literal, Optional, Sequence


def utc_now_iso() -> str:
    """Current time as an ISO 8601 string in UTC"""
    return datetime.now(UTC).isoformat()


def exception_class_chain(exc: BaseException, limit: int = 5) -> str:
    """Names of an exception and its explicit cause chain, safe to log (no message text)"""
    names: List[str] = []
    seen = set()
    current: Optional[BaseException] = exc
    while current is not None and id(current) not in seen and len(names) < limit:
        seen.add(id(current))
        names.append(type(current).__name__)
        current = current.__cause__
    if current is not None and len(names) >= limit:
        names.append("...")
    return "->".join(names)


SearchStatus = Literal["success", "partial", "empty"]
EngineStatus = Literal["success", "empty", "error", "timeout", "unsupported"]
EngineRole = Literal["primary", "fallback"]
ExtractionStatus = Literal["not_requested", "success", "empty", "error"]
ExtractionErrorCode = Literal["url_not_allowed", "fetch_failed", "timeout", "extraction_failed"]
SearchFailureReason = Literal["all_engines_failed", "no_applicable_engine"]

EXTRACTION_ERROR_MESSAGES: Dict[ExtractionErrorCode, str] = {
    "url_not_allowed": "URL is not allowed by the safety policy",
    "fetch_failed": "Could not fetch page content",
    "timeout": "Content extraction timed out",
    "extraction_failed": "Could not extract page content",
}


@dataclass
class SearchResult:
    """A single search result, optionally with extracted page content"""

    title: str
    url: str
    description: str
    full_content: str = ""
    content_preview: str = ""
    word_count: int = 0
    timestamp: str = field(default_factory=utc_now_iso)
    published_date: Optional[str] = None
    fetch_status: ExtractionStatus = "not_requested"
    error_code: Optional[ExtractionErrorCode] = None
    error: Optional[str] = None
    engines: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        """Convert to a plain dictionary"""
        return asdict(self)


@dataclass
class EngineOutcome:
    """The recorded result of one primary or fallback engine attempt"""

    engine: str
    role: EngineRole
    status: EngineStatus
    result_count: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class SearchEngineResponseError(Exception):
    """Raised when an engine returns an unrecognized or malformed results page"""


class SearchEngineBlockedError(SearchEngineResponseError):
    """Raised when an engine receives an anti-bot or blocked page"""


class SearchEngineUnexpectedResponseError(SearchEngineResponseError):
    """Raised when an engine page is neither results nor a recognized no-results page"""


class SearchExecutionError(Exception):
    """Raised by the service when no applicable search engine succeeded"""

    def __init__(self, reason: SearchFailureReason, outcomes: Sequence[EngineOutcome]):
        self.reason = reason
        self.outcomes = list(outcomes)
        super().__init__(self._message(reason))

    @staticmethod
    def _message(reason: SearchFailureReason) -> str:
        if reason == "no_applicable_engine":
            return "Search failed: no search engine supports the requested source"
        return "Search failed: all applicable search engines failed or timed out"
