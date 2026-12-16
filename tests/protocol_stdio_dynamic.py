"""Stdio MCP server entry for the protocol compliance test (dynamic discovery)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests._protocol_support import build_app  # noqa: E402

if __name__ == "__main__":
    build_app("dynamic").run(transport="stdio")
