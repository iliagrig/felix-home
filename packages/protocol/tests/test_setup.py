import pytest
from pydantic import BaseModel, TypeAdapter, ValidationError

from felix_protocol import (
    HubMessage,
    NodeMessage,
    SetupAnswer,
    SetupCancel,
    SetupDone,
    SetupEnd,
    SetupFailed,
    SetupField,
    SetupForm,
    SetupInfo,
    SetupReport,
    SetupRequest,
    Setups,
    SetupStart,
    SetupStep,
    SetupValue,
    SetupWait,
)

reports = TypeAdapter[SetupReport](SetupReport)
requests = TypeAdapter[SetupRequest](SetupRequest)
from_node = TypeAdapter[NodeMessage](NodeMessage)
from_hub = TypeAdapter[HubMessage](HubMessage)

CODE = SetupField(name="code", label="User code", hint="Smart Life → Me → Settings")


@pytest.mark.parametrize(
    ("json", "message"),
    [
        (
            '{"type": "setups", "setups": [{"plugin": "tuya", "node": "mac", "status": null}]}',
            Setups(setups=(SetupInfo(plugin="tuya", node="mac"),)),
        ),
        (
            '{"type": "setups", "setups": [{"plugin": "spotify", "status": "Ilia, Premium"}]}',
            Setups(setups=(SetupInfo(plugin="spotify", status="Ilia, Premium"),)),
        ),
        (
            '{"type": "setup_step", "flow": "1", "step": {"kind": "form",'
            ' "fields": [{"name": "code", "label": "User code",'
            ' "hint": "Smart Life → Me → Settings"}]}}',
            SetupStep(flow="1", step=SetupForm(fields=(CODE,))),
        ),
        (
            '{"type": "setup_step", "flow": "1", "step": {"kind": "form",'
            ' "text": "Create an app", "link": "https://developer.spotify.com/dashboard",'
            ' "values": [{"label": "Redirect URI", "value": "https://felix/setup/callback"}],'
            ' "fields": [{"name": "client_id", "label": "Client ID"},'
            ' {"name": "room", "label": "Room", "choices": ["Кухня", "Гостиная"]}]}}',
            SetupStep(
                flow="1",
                step=SetupForm(
                    text="Create an app",
                    link="https://developer.spotify.com/dashboard",
                    values=(
                        SetupValue(label="Redirect URI", value="https://felix/setup/callback"),
                    ),
                    fields=(
                        SetupField(name="client_id", label="Client ID"),
                        SetupField(name="room", label="Room", choices=("Кухня", "Гостиная")),
                    ),
                ),
            ),
        ),
        (
            '{"type": "setup_step", "flow": "1", "step": {"kind": "wait",'
            ' "text": "Scan this in Smart Life", "qr": "tuyaSmart--qrLogin?token=t",'
            ' "within": 300}}',
            SetupStep(
                flow="1",
                step=SetupWait(
                    text="Scan this in Smart Life", qr="tuyaSmart--qrLogin?token=t", within=300
                ),
            ),
        ),
        (
            '{"type": "setup_end", "flow": "1", "step": {"kind": "done",'
            ' "text": "Linked 2 devices", "table": [["Люстра", "Гостиная", "light"]]}}',
            SetupEnd(
                flow="1",
                step=SetupDone(text="Linked 2 devices", table=(("Люстра", "Гостиная", "light"),)),
            ),
        ),
        (
            '{"type": "setup_end", "flow": "1", "step": {"kind": "failed",'
            ' "text": "Tuya refused the user code"}}',
            SetupEnd(flow="1", step=SetupFailed(text="Tuya refused the user code")),
        ),
    ],
)
def test_a_report_crosses_both_hops(json: str, message: BaseModel) -> None:
    assert reports.validate_json(json) == message
    assert from_node.validate_json(json) == message
    assert reports.validate_json(message.model_dump_json()) == message


@pytest.mark.parametrize(
    ("json", "message"),
    [
        (
            '{"type": "setup_start", "flow": "f1", "plugin": "tuya", "node": "mac"}',
            SetupStart(flow="f1", plugin="tuya", node="mac"),
        ),
        (
            '{"type": "setup_start", "flow": "f1", "plugin": "spotify"}',
            SetupStart(flow="f1", plugin="spotify"),
        ),
        (
            '{"type": "setup_answer", "flow": "f1", "values": {"code": "ab12cd"}}',
            SetupAnswer(flow="f1", values={"code": "ab12cd"}),
        ),
        ('{"type": "setup_cancel", "flow": "f1"}', SetupCancel(flow="f1")),
    ],
)
def test_a_request_crosses_both_hops(json: str, message: BaseModel) -> None:
    assert requests.validate_json(json) == message
    assert from_hub.validate_json(json) == message
    assert requests.validate_json(message.model_dump_json()) == message


@pytest.mark.parametrize(
    "json",
    [
        '{"type": "setup_step", "flow": "", "step": {"kind": "wait", "text": "Scan"}}',
        '{"type": "setup_step", "flow": "1", "step": {"kind": "form", "fields": []}}',
        '{"type": "setup_step", "flow": "1", "step": {"kind": "done", "text": "Linked"}}',
        '{"type": "setup_step", "flow": "1", "step": {"kind": "wait", "text": ""}}',
        '{"type": "setup_step", "flow": "1", "step": {"kind": "wait", "text": "Scan",'
        ' "within": 0}}',
        '{"type": "setup_step", "flow": "1", "step": {"kind": "form",'
        ' "fields": [{"name": "User code", "label": "User code"}]}}',
        '{"type": "setup_end", "flow": "1", "step": {"kind": "form",'
        ' "fields": [{"name": "code", "label": "Code"}]}}',
    ],
    ids=[
        "no flow",
        "a form without fields",
        "done before the end",
        "no text",
        "no time to wait",
        "a field named like a label",
        "a form at the end",
    ],
)
def test_a_malformed_report_is_refused(json: str) -> None:
    with pytest.raises(ValidationError):
        reports.validate_json(json)
