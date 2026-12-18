"""Row-shape validation for engine results before URL resolution and fusion."""

import re
from typing import List, Optional, Sequence, Tuple

from .models import SearchResult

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
            raise TypeError("engine returned a non-SearchResult item")
        reason = rejection_reason(result)
        if reason is not None:
            rejected.append(reason)
        else:
            accepted.append(result)
    return accepted, rejected
