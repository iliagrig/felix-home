"""The web stays in step with the hub.

See docs/adr/0022-web-in-typescript-react-and-vite-beside-uv.md.
"""

import json
from pathlib import Path

from felix_protocol import admin_schema

ROOT = Path(__file__).parents[2]
SCHEMA = ROOT / "web" / "dashboard" / "src" / "protocol" / "admin.schema.json"


def test_the_dashboard_types_the_admin_channel_as_the_protocol_has_it() -> None:
    written = json.loads(SCHEMA.read_text())
    assert written == admin_schema(), "felix-protocol changed: run uv run poe web-schema"
