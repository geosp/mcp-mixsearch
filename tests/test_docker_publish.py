"""Tests for the Docker publish workflow: which tags are pushed (R7) and when (R6)."""

from __future__ import annotations

from pathlib import Path

import pytest
import select_push_tags
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "docker-publish.yml"
IMAGE = "ghcr.io/geosp/mcp-mixsearch"
MAIN_TAGS = [f"{IMAGE}:main", f"{IMAGE}:sha-aaaaaaa", f"{IMAGE}:latest"]
VERSION_TAGS = [f"{IMAGE}:v1.2.0", f"{IMAGE}:1.2.0", f"{IMAGE}:1.2", f"{IMAGE}:1", f"{IMAGE}:sha-a"]


def test_tip_run_pushes_every_tag():
    assert select_push_tags.select(MAIN_TAGS, "A", lambda: "A") == MAIN_TAGS


def test_old_run_pushes_only_its_sha_tag():
    assert select_push_tags.select(MAIN_TAGS, "A", lambda: "B") == [f"{IMAGE}:sha-aaaaaaa"]


def test_version_run_needs_no_tip_and_pushes_every_tag():
    def no_tip() -> str:
        raise AssertionError("the tip must not be read when no moving tag is present")

    assert select_push_tags.select(VERSION_TAGS, "A", no_tip) == VERSION_TAGS


def test_unreadable_tip_fails_instead_of_skipping():
    with pytest.raises(select_push_tags.TipError):
        select_push_tags.select(MAIN_TAGS, "A", lambda: "")


def test_blank_lines_are_ignored():
    assert select_push_tags.parse_tags(f"\n{IMAGE}:main\n\n{IMAGE}:sha-a\n") == [
        f"{IMAGE}:main",
        f"{IMAGE}:sha-a",
    ]


def steps() -> list[dict]:
    workflow = yaml.safe_load(WORKFLOW.read_text())
    return workflow["jobs"]["build-and-push"]["steps"]


def step(name: str) -> tuple[int, dict]:
    for index, s in enumerate(steps()):
        if s.get("name") == name:
            return index, s
    raise AssertionError(f"no step named {name!r}")


def test_image_is_built_once_and_not_pushed_by_the_build():
    _, build = step("Build Docker image")
    assert build["with"]["load"] is True
    assert build["with"]["push"] is False
    pushing = [s for s in steps() if s.get("with", {}).get("push") not in (None, False)]
    assert pushing == []


def test_push_runs_only_after_a_passing_smoke_test_and_never_on_prs():
    smoke_index, smoke = step("Smoke test")
    login_index, login = step("Log in to GitHub Container Registry")
    push_index, push = step("Push the tested image")
    build_index, _ = step("Build Docker image")
    assert build_index < smoke_index < login_index < push_index
    for s in (smoke, login, push):
        assert "continue-on-error" not in s
        assert "always()" not in str(s.get("if", ""))
    assert "if" not in smoke
    assert login["if"] == push["if"] == "github.event_name != 'pull_request'"
    assert "select_push_tags.py" in push["run"]
    assert "docker_smoke.sh" in smoke["run"]


def test_latest_follows_the_default_branch_only():
    _, meta = step("Extract metadata (tags, labels)")
    assert meta["with"]["flavor"].strip() == "latest=false"
    tag_lines = [line.strip() for line in meta["with"]["tags"].splitlines()]
    assert "type=raw,value=latest,enable={{is_default_branch}}" in tag_lines
    assert "latest" not in tag_lines


@pytest.mark.parametrize(
    "path", ["docker/prod/docker-compose.yml", "docker/mcp/docker-compose.yml"]
)
def test_compose_files_run_the_image_as_built(path):
    service = yaml.safe_load((ROOT / path).read_text())["services"]["mcp-mixsearch"]
    assert "command" not in service
    assert "volumes" not in service
    assert "working_dir" not in service


SEARXNG_DIGEST = (
    "docker.io/searxng/searxng:2026.12.19-d32e8c0b9"
    "@sha256:fef6fc765bbf465797b1aa22373b0f034ed2b92943f39ded6d91ab6a7704b84d"
)


@pytest.mark.parametrize(
    "path", ["docker/prod/docker-compose.yml", "docker/mcp/docker-compose.yml"]
)
def test_compose_deploys_pinned_private_searxng(path):
    compose = yaml.safe_load((ROOT / path).read_text())
    services = compose["services"]
    mixed = services["mcp-mixsearch"]
    searxng = services["searxng"]
    assert "ports" not in searxng
    assert "8080" in [str(port) for port in searxng.get("expose", [])]
    assert searxng["image"] == SEARXNG_DIGEST
    environment = searxng["environment"]
    assert any("SEARXNG_SECRET=${SEARXNG_SECRET:?" in item for item in environment)
    assert "SEARXNG_BASE_URL=http://searxng:8080/" in environment
    assert "SEARXNG_BASE_URL=http://searxng:8080" in mixed["environment"]
    assert mixed["depends_on"]["searxng"]["condition"] == "service_healthy"
    assert searxng["volumes"] == ["../searxng/settings.yml:/etc/searxng/settings.yml:ro"]
    assert searxng["cap_drop"] == ["ALL"]
    assert set(searxng["cap_add"]) == {"CHOWN", "SETGID", "SETUID"}
    assert "/healthz" in " ".join(searxng["healthcheck"]["test"])
    assert searxng["logging"]["driver"] == "json-file"
    assert searxng["logging"]["options"] == {"max-size": "10m", "max-file": "3"}
    assert not (set(services) & {"valkey", "redis"})
    assert "volumes" not in compose
    for entry in environment:
        key = entry.split("=", 1)[0]
        assert not key.startswith("UWSGI_")
        assert not key.startswith("GRANIAN_")
    assert "urllib.request.urlopen" in " ".join(searxng["healthcheck"]["test"])


def test_searxng_settings_enable_json_and_effective_trial_engines():
    import stat

    settings_path = ROOT / "docker" / "searxng" / "settings.yml"
    settings = yaml.safe_load(settings_path.read_text())
    assert settings["use_default_settings"] is True
    assert "json" in settings["search"]["formats"]
    assert settings["server"]["limiter"] is False
    assert settings["server"]["public_instance"] is False
    assert "secret_key" not in settings["server"]
    assert settings["general"]["contact_url"].startswith("mailto:")
    engines = {item["name"]: item for item in settings["engines"]}
    for name in (
        "duckduckgo",
        "bing",
        "startpage",
        "qwant",
        "mojeek",
        "yahoo",
        "wikipedia",
        "wikidata",
        "arxiv",
        "github",
        "github code",
        "hackernews",
        "stackexchange",
        "pypi",
        "docker hub",
    ):
        assert engines[name]["disabled"] is False, name
    for name in ("startpage", "mojeek", "github code"):
        assert engines[name]["inactive"] is False
    assert engines["ahmia"]["disabled"] is True
    assert engines["torch"]["disabled"] is True
    assert not (stat.S_IMODE(settings_path.stat().st_mode) & 0o002)
    assert not (stat.S_IMODE(settings_path.parent.stat().st_mode) & 0o002)
