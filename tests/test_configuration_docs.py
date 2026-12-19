from pathlib import Path

from config import WebSearchConfig

ROOT = Path(__file__).resolve().parent.parent


def test_ddgs_backend_docs_match_defaults_and_limits():
    env_example = (ROOT / ".env.example").read_text()
    active_env = [
        line.strip()
        for line in env_example.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    assert not any(line.startswith("DDGS_BACKEND=") for line in active_env)
    assert "startpage" in env_example
    assert "pass through" in env_example

    description = WebSearchConfig.model_fields["ddgs_backend"].description or ""
    assert "optional" in description.lower()
    assert "startpage" in description
    assert "auto" in description
    assert "pass through" in description

    for name in ("README.md", "CHANGELOG.md", "docs/decision-log.md"):
        text = (ROOT / name).read_text()
        assert "startpage" in text
        assert "/go/v1/" in text
        assert "pass through" in text
        assert "empty" in text
        assert "not retried" in text
        assert "202" in text
        assert "two-attempt" in text
