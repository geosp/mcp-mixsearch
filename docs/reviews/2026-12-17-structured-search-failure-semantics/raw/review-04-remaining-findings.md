# Remaining review findings - PR #29 (issue #28)

## Finding 1: Search engines can mistake blocked pages for empty results

Severity: Major

The DuckDuckGo HTML parser and Brave browser engine can return an empty list when the upstream page
is an anti-bot challenge, an unexpected response or a page whose HTML structure has changed.

The service then classifies that empty list as a legitimate empty search.

See engines.py, lines 164-238.

This is a pre-existing weakness, but it directly affects the guarantees we are trying to establish.

Recommendation: Add response recognition and deterministic tests that distinguish genuine no-match
pages from blocked or malformed upstream responses.

## Finding 2: Extraction errors expose raw exception text

Severity: Medium, security hardening

The implementation preserves raw extraction exception messages and exposes them through both
structured responses and Markdown.

See service.py, lines 316-325.

This behavior is explicitly documented, so it is not an accidental implementation oversight.
However, exception messages could contain sensitive URLs, credentials or other internal information.

I would prefer stable extraction error codes and sanitized client-facing messages, with appropriately
redacted diagnostic information retained server-side.

I have not observed an actual credential leak; this is a potential exposure identified in the code.
