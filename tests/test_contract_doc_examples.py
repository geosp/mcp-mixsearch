"""The documented contract examples must match the advertised schemas (issues #26, #28)."""

import json
from pathlib import Path

import jsonschema
import pytest

from features.web_search.schemas import (
    EngineOutcomeItem,
    PageContent,
    SearchResponse,
    SummaryResponse,
)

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
SUCCESS_KEYS = {"success", "partial", "empty"}
ERROR_CODES = {
    "url_not_allowed",
    "search_failed",
    "internal_error",
    "invalid_arguments",
    "unknown_tool",
    "tool_error",
    "authorization_error",
    "output_validation_failed",
}
SEARCH_TOOLS = {"full_web_search", "get_web_search_summaries"}


@pytest.mark.parametrize("tool", sorted(EXAMPLES))
def test_all_examples_cover_success_and_error(tool: str):
    assert set(EXAMPLES[tool]) & SUCCESS_KEYS
    assert any(isinstance(value, dict) and "error" in value for value in EXAMPLES[tool].values())


@pytest.mark.parametrize("tool", sorted(EXAMPLES))
@pytest.mark.parametrize("kind", sorted(SUCCESS_KEYS))
def test_success_examples_validate_against_advertised_schema(tool: str, kind: str):
    example = EXAMPLES[tool].get(kind)
    if example is None:
        pytest.skip(f"{tool} has no {kind} example")
    jsonschema.validate(example, SCHEMAS[tool])


@pytest.mark.parametrize("tool", sorted(EXAMPLES))
def test_error_examples_match_the_documented_envelope(tool: str):
    errors = {
        kind: value
        for kind, value in EXAMPLES[tool].items()
        if isinstance(value, dict) and "error" in value
    }
    assert errors
    for kind, envelope in errors.items():
        assert set(envelope) == {"error"}, (tool, kind)
        error = envelope["error"]
        assert set(error) <= {"code", "message", "details"}, (tool, kind)
        assert {"code", "message"} <= set(error), (tool, kind)
        assert error["code"] in ERROR_CODES, (tool, kind, error["code"])
        assert isinstance(error["message"], str) and error["message"]
        assert "secret" not in error["message"].lower()
        if "details" in error:
            assert isinstance(error["details"], dict)
        if error["code"] == "search_failed":
            assert tool in SEARCH_TOOLS
            details = error["details"]
            assert details["reason"] in {"all_engines_failed", "no_applicable_engine"}
            assert details["engine_outcomes"]
            for outcome in details["engine_outcomes"]:
                EngineOutcomeItem.model_validate(outcome)


def _validate_envelope(envelope: dict):
    assert set(envelope) == {"error"}
    error = envelope["error"]
    assert set(error) <= {"code", "message", "details"}
    assert error["code"] in ERROR_CODES
    assert isinstance(error["message"], str) and error["message"]
    if error["code"] == "search_failed":
        assert error["details"]["reason"] in {"all_engines_failed", "no_applicable_engine"}
        assert error["details"]["engine_outcomes"]
        for outcome in error["details"]["engine_outcomes"]:
            EngineOutcomeItem.model_validate(outcome)


def test_tool_contract_markdown_examples_validate():
    import re

    text = (Path(__file__).resolve().parent.parent / "docs" / "tool-contract.md").read_text()
    blocks = re.findall(r"```json\n(.*?)\n```", text, re.S)
    assert blocks
    for block in blocks:
        example = json.loads(block)
        if "error" in example:
            _validate_envelope(example)
        elif "query" in example:
            first = example["results"][0] if example["results"] else None
            if first is not None and "full_content" not in first:
                jsonschema.validate(example, SCHEMAS["get_web_search_summaries"])
            else:
                jsonschema.validate(example, SCHEMAS["full_web_search"])
        elif "content" in example:
            jsonschema.validate(example, SCHEMAS["get_single_web_page_content"])
        else:
            raise AssertionError(f"unrecognized example: {example}")
