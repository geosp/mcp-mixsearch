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
MODELS = {
    "full_web_search": SearchResponse,
    "get_web_search_summaries": SummaryResponse,
    "get_single_web_page_content": PageContent,
}
SCHEMAS = {tool: model.model_json_schema() for tool, model in MODELS.items()}
SUCCESS_KEYS = {"success", "partial", "empty"}
ERROR_CODES = {
    "url_not_allowed",
    "search_failed",
    "internal_error",
    "extraction_blocked",
    "fetch_failed",
    "timeout",
    "extraction_failed",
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
    MODELS[tool].model_validate(example)


@pytest.mark.parametrize("tool", sorted(EXAMPLES))
def test_error_examples_match_the_documented_envelope(tool: str):
    errors = {
        kind: value
        for kind, value in EXAMPLES[tool].items()
        if isinstance(value, dict) and "error" in value
    }
    assert errors
    for envelope in errors.values():
        _validate_envelope(envelope, tool)


def _validate_envelope(envelope: dict, tool: str | None = None):
    assert set(envelope) == {"error"}
    error = envelope["error"]
    assert set(error) <= {"code", "message", "details"}
    assert {"code", "message"} <= set(error)
    assert error["code"] in ERROR_CODES
    assert isinstance(error["message"], str) and error["message"]
    assert "secret" not in error["message"].lower()
    if "details" in error:
        assert isinstance(error["details"], dict)
    if error["code"] == "search_failed":
        if tool is not None:
            assert tool in SEARCH_TOOLS
        details = error["details"]
        assert details["reason"] in {"all_engines_failed", "no_applicable_engine"}
        assert details["engine_outcomes"]
        for outcome in details["engine_outcomes"]:
            EngineOutcomeItem.model_validate(outcome)


def _assert_fallback_semantics(envelope: dict, is_error: bool = False) -> None:
    if is_error:
        details = envelope.get("error", {}).get("details", {}) or {}
        outcomes = details.get("engine_outcomes", []) or []
        fallback = details.get("fallback")
    else:
        outcomes = envelope.get("engine_outcomes", []) or []
        fallback = envelope.get("fallback")
    if not isinstance(fallback, dict):
        return
    fallback_outcomes = [o for o in outcomes if o.get("role") == "fallback"]
    if fallback_outcomes:
        assert fallback["status"] == "attempted"
        assert fallback["engine"] == fallback_outcomes[-1]["engine"]
    else:
        assert fallback["status"] != "attempted"
    if fallback["status"] == "not_configured":
        assert fallback["engine"] is None
    if fallback["status"] in ("not_needed", "not_eligible"):
        assert not fallback_outcomes


@pytest.mark.parametrize("tool", sorted(EXAMPLES))
def test_examples_fallback_decisions_match_outcomes(tool: str):
    for kind, value in EXAMPLES[tool].items():
        if not isinstance(value, dict):
            continue
        if "error" in value:
            _assert_fallback_semantics(value, is_error=True)
        elif kind in SUCCESS_KEYS:
            _assert_fallback_semantics(value)


def test_tool_contract_markdown_examples_validate():
    import re

    text = (Path(__file__).resolve().parent.parent / "docs" / "tool-contract.md").read_text()
    blocks = list(re.finditer(r"```json\n(.*?)\n```", text, re.S))
    assert blocks
    for match in blocks:
        example = json.loads(match.group(1))
        headings = list(re.finditer(r"^## .*$", text[: match.start()], re.M))
        heading = headings[-1].group(0) if headings else ""
        tool = None
        for candidate in SCHEMAS:
            if candidate in heading:
                tool = candidate
                break
        if "error" in example:
            _validate_envelope(example, tool)
            _assert_fallback_semantics(example, is_error=True)
        elif "query" in example:
            assert tool in SEARCH_TOOLS, (heading, example)
            jsonschema.validate(example, SCHEMAS[tool])
            MODELS[tool].model_validate(example)
            _assert_fallback_semantics(example)
        elif "content" in example:
            assert tool == "get_single_web_page_content", heading
            jsonschema.validate(example, SCHEMAS[tool])
            MODELS[tool].model_validate(example)
        else:
            raise AssertionError(f"unrecognized example: {example}")
