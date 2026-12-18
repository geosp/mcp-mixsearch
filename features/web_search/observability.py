"""Request correlation, safe log identifiers and third-party log redaction."""

import logging
import re
import secrets
import traceback
from contextlib import contextmanager
from contextvars import ContextVar, Token
from typing import Iterator, Optional
from urllib.parse import urlsplit

_request_id: ContextVar[Optional[str]] = ContextVar("request_id", default=None)
_result_index: ContextVar[Optional[int]] = ContextVar("result_index", default=None)

_URL_RE = re.compile(
    r"https?://\S+"
    r"|//(?:[^\s'\"<>/@]+@)?"
    r"(?:\[[0-9a-zA-Z:.%_-]+\]|\d{1,3}(?:\.\d{1,3}){3}"
    r"|localhost|[a-z0-9-]+(?:\.[a-z0-9-]+)+|[a-z0-9-]+(?=[:/?#]))"
    r"(?::\d+)?[^\s'\"<>]*",
    re.IGNORECASE,
)


def new_request_id() -> str:
    """Generate a short opaque request identifier."""
    return secrets.token_hex(8)


def current_request_id() -> Optional[str]:
    """Return the request id for the current async task, if any."""
    return _request_id.get()


def current_result_index() -> Optional[int]:
    return _result_index.get()


@contextmanager
def result_index_scope(result_index: Optional[int]) -> Iterator[None]:
    token = _result_index.set(result_index)
    try:
        yield
    finally:
        _result_index.reset(token)


def set_request_id(request_id: str) -> Token[Optional[str]]:
    return _request_id.set(request_id)


def reset_request_id(token: Token[Optional[str]]) -> None:
    _request_id.reset(token)


@contextmanager
def request_scope(request_id: Optional[str] = None) -> Iterator[str]:
    """Bind a request id for one tool/service call and restore the previous value afterwards."""
    rid = request_id or current_request_id() or new_request_id()
    token = set_request_id(rid)
    try:
        yield rid
    finally:
        reset_request_id(token)


def safe_url_identifier(url: str) -> str:
    """A log-safe URL identifier."""
    try:
        parts = urlsplit(url)
        scheme = parts.scheme.lower()
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError:
        return "redacted-url"
    if not scheme or not host:
        return "redacted-url"
    if port is not None and not (
        (scheme == "http" and port == 80) or (scheme == "https" and port == 443)
    ):
        return f"{scheme}://{host}:{port}"
    return f"{scheme}://{host}"


def _redact_urls(text: str) -> str:
    return _URL_RE.sub(lambda match: safe_url_identifier(match.group(0)), text)


class _ThirdPartyRedactionFilter(logging.Filter):
    """Redact URL query/path details from third-party log messages and tracebacks."""

    _prefixes = ("primp", "ddgs", "httpx", "httpcore")

    def filter(self, record: logging.LogRecord) -> bool:
        name = record.name or ""
        if any(name == p or name.startswith(f"{p}.") for p in self._prefixes):
            try:
                message = record.getMessage()
            except Exception:
                message = str(record.msg)
            if record.exc_info:
                try:
                    traceback_text = "".join(traceback.format_exception(*record.exc_info))
                except Exception:
                    traceback_text = str(record.exc_info[1])
                message = f"{message}\n{_redact_urls(traceback_text)}"
                record.exc_info = None
                record.exc_text = None
            if record.stack_info:
                record.stack_info = _redact_urls(record.stack_info)
            record.msg = _redact_urls(message)
            record.args = ()
        return True


_THIRD_PARTY_FILTER = _ThirdPartyRedactionFilter()


def configure_third_party_logging() -> None:
    """Suppress INFO URL logs from primp/ddgs and redact URLs in any remaining records."""
    logger_dict = logging.root.manager.loggerDict
    names = {"primp", "ddgs", "httpx", "httpcore"}
    for name in list(logger_dict):
        if name in names or name.startswith(("primp.", "ddgs.", "httpx.", "httpcore.")):
            names.add(name)
    for name in names:
        third_party_logger = logging.getLogger(name)
        third_party_logger.setLevel(logging.WARNING)
        if _THIRD_PARTY_FILTER not in third_party_logger.filters:
            third_party_logger.addFilter(_THIRD_PARTY_FILTER)
    root = logging.getLogger()
    for handler in root.handlers:
        if _THIRD_PARTY_FILTER not in handler.filters:
            handler.addFilter(_THIRD_PARTY_FILTER)
