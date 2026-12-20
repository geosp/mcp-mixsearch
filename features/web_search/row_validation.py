"""Row-shape validation, canonical URL normalization and duplicate merge for search results."""

import re
from dataclasses import replace
from typing import Dict, List, Optional, Sequence, Tuple
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .models import SearchResult

TRACKING_PARAMS = frozenset(
    {
        "gclid",
        "dclid",
        "fbclid",
        "msclkid",
        "yclid",
        "mc_cid",
        "mc_eid",
        "_ga",
        "_gl",
        "igshid",
        "ref_src",
    }
)

_DEFAULT_PORTS = {"http": 80, "https": 443}

MAX_TITLE_CHARS = 300
MAX_DESCRIPTION_CHARS = 4000
MIN_SEPARATOR_SEGMENTS = 4
TITLE_SEPARATOR_RE = re.compile(r"\s(?:-|\||—|–|::)\s")


def rejection_reason(result: SearchResult) -> Optional[str]:
    """Return a safe reason code when a converted engine row is structurally invalid."""
    url = result.url
    if not isinstance(url, str) or not url.strip():
        return "missing_url"
    if len(url.split()) != 1 or any(ch.isspace() for ch in url.strip()):
        return "multiple_urls"
    title = result.title if isinstance(result.title, str) else ""
    description = result.description if isinstance(result.description, str) else ""
    if not isinstance(result.title, str) or not isinstance(result.description, str):
        return "malformed_fields"
    if len(title) > MAX_TITLE_CHARS:
        return "merged_title"
    segments = [
        segment.strip().lower() for segment in TITLE_SEPARATOR_RE.split(title) if segment.strip()
    ]
    if len(segments) >= MIN_SEPARATOR_SEGMENTS and len(set(segments)) < len(segments):
        return "merged_title"
    if len(description) > MAX_DESCRIPTION_CHARS:
        return "merged_description"
    return None


def validate_rows(
    results: Sequence[object],
) -> Tuple[List[SearchResult], List[str]]:
    """Accept structurally valid SearchResult rows and return safe rejection reasons."""
    accepted: List[SearchResult] = []
    rejected: List[str] = []
    for result in results:
        if not isinstance(result, SearchResult):
            rejected.append("malformed_item")
            continue
        reason = rejection_reason(result)
        if reason is not None:
            rejected.append(reason)
        else:
            accepted.append(result)
    return accepted, rejected


def _is_tracking_param(key: str) -> bool:
    key = key.lower()
    return key.startswith("utm_") or key in TRACKING_PARAMS


def normalize_url(url: str) -> str:
    """Canonical key for duplicate detection; never returned to clients."""
    url = url.strip()
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return url

    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if scheme not in _DEFAULT_PORTS or not host:
        return url

    if host.startswith("www."):
        host = host[4:]
    netloc = host if port is None or port == _DEFAULT_PORTS[scheme] else f"{host}:{port}"

    path = parts.path or "/"
    if len(path) > 1 and path.endswith("/"):
        path = path[:-1]

    query = urlencode(
        sorted(
            (key, value)
            for key, value in parse_qsl(parts.query, keep_blank_values=True)
            if not _is_tracking_param(key)
        )
    )
    return urlunsplit((scheme, netloc, path, query, ""))


def dedupe_results(results: Sequence[SearchResult]) -> List[SearchResult]:
    """Deduplicate by canonical URL preserving rank order and merged provenance."""
    order: List[str] = []
    grouped: Dict[str, SearchResult] = {}
    for result in results:
        if not isinstance(result.url, str) or not result.url.strip():
            continue
        key = normalize_url(result.url)
        existing = grouped.get(key)
        if existing is None:
            grouped[key] = replace(result, engines=list(result.engines))
            order.append(key)
            continue
        if not existing.title.strip() and result.title.strip():
            existing.title = result.title
        if len(result.description) > len(existing.description):
            existing.description = result.description
        if existing.published_date is None and result.published_date:
            existing.published_date = result.published_date
        for engine in result.engines:
            if engine not in existing.engines:
                existing.engines.append(engine)
    return [grouped[key] for key in order]
