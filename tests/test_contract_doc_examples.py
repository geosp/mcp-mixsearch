"""The documented contract examples must match the advertised schemas (issue #26, phase 03, R1/R2/R5).

Keeps docs/examples/tool-contract-examples.json honest: every success example validates against the
same ``outputSchema`` the server advertises, and every error example is the documented envelope shape.
"""

import json
from pathlib import Path

import jsonschema
import pytest

from features.web_search.schemas import PageContent, SearchResponse, SummaryResponse

EXAMPLES = json.loads(
    (
        Path(__file__).resolve().parent.parent / "docs" / "examples" / "tool-contract-examples.json"
    ).read_text()
)
SCHEMAS = {
    "full_web_search": SearchResponse.model_json_schema(),
    "get_web_search_summaries": SummaryResponse.model_json_schema(),
    "get_single_web_page_content": PageContent.model_json_schema(),
}
ERROR_CODES = {"url_not_allowed", "search_failed", "internal_error"}


@pytest.mark.parametrize("tool", sorted(EXAMPLES))
def test_success_examples_validate_against_advertised_schema(tool: str):
    jsonschema.validate(EXAMPLES[tool]["success"], SCHEMAS[tool])


@pytest.mark.parametrize("tool", sorted(EXAMPLES))
def test_error_examples_match_the_documented_envelope(tool: str):
    envelope = EXAMPLES[tool]["error"]
    assert set(envelope) == {"error"}
    assert envelope["error"]["code"] in ERROR_CODES
    assert isinstance(envelope["error"]["message"], str)
