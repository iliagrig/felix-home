from datetime import UTC, datetime

import pytest
from pydantic import TypeAdapter, ValidationError

from felix_protocol import (
    AdminReport,
    AdminRequest,
    BrowserInfo,
    BrowserRemove,
    Browsers,
    NodeInfo,
    Nodes,
    Pairing,
    PairStart,
    SetupCancel,
    Setups,
    admin_schema,
)

reports = TypeAdapter[AdminReport](AdminReport)
requests = TypeAdapter[AdminRequest](AdminRequest)
NOON = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    "report",
    [
        Nodes(nodes=(NodeInfo(name="kitchen", online=False, since=NOON),)),
        Browsers(browsers=(BrowserInfo(id=3, name="Safari on macOS", paired=NOON, you=True),)),
        Pairing(code="4F9A-2KQX", within=600),
        Setups(setups=()),
    ],
)
def test_a_report_crosses_as_json_and_back(report: Nodes | Browsers | Pairing | Setups) -> None:
    assert reports.validate_json(reports.dump_json(report)) == report


def test_requests_are_told_apart_by_type() -> None:
    assert requests.validate_json('{"type": "pair_start"}') == PairStart()
    assert requests.validate_json('{"type": "browser_remove", "id": 3}') == BrowserRemove(id=3)
    assert requests.validate_json('{"type": "setup_cancel", "flow": "f1"}') == SetupCancel(
        flow="f1"
    )


def test_a_report_is_no_request() -> None:
    with pytest.raises(ValidationError):
        requests.validate_json('{"type": "nodes", "nodes": []}')


def test_the_schema_names_both_directions() -> None:
    schema = admin_schema()
    assert schema["title"] == "AdminChannel"
    assert {"AdminReport", "AdminRequest", "SetupStep", "Pairing"} <= set(schema["$defs"])
