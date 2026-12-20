import pytest
from pydantic import BaseModel, TypeAdapter, ValidationError

from felix_protocol import (
    Announce,
    AnnounceEnd,
    Capability,
    Device,
    DeviceGot,
    DeviceKind,
    Devices,
    DeviceSet,
    DeviceState,
    GetDevice,
    Hello,
    HubMessage,
    NodeMessage,
    PhraseEnd,
    PhraseStart,
    SetDevice,
    Speak,
    TurnEnd,
    Wake,
    Welcome,
)

from_node = TypeAdapter[NodeMessage](NodeMessage)
from_hub = TypeAdapter[HubMessage](HubMessage)


@pytest.mark.parametrize(
    ("json", "message"),
    [
        (
            '{"type": "hello", "node": "mac", "capabilities": ["audio_in", "audio_out"]}',
            Hello(node="mac", capabilities=frozenset({Capability.AUDIO_IN, Capability.AUDIO_OUT})),
        ),
        (
            '{"type": "hello", "node": "mac", "room": "Гостиная",'
            ' "capabilities": ["audio_in", "audio_out", "devices"]}',
            Hello(
                node="mac",
                capabilities=frozenset(
                    {Capability.AUDIO_IN, Capability.AUDIO_OUT, Capability.DEVICES}
                ),
                room="Гостиная",
            ),
        ),
        (
            '{"type": "devices", "devices":'
            ' [{"id": "tuya:1", "name": "Люстра", "room": "Гостиная", "kind": "light"}]}',
            Devices(
                devices=(
                    Device(id="tuya:1", name="Люстра", room="Гостиная", kind=DeviceKind.LIGHT),
                )
            ),
        ),
        ('{"type": "device_set", "request": 7, "error": null}', DeviceSet(request=7)),
        (
            '{"type": "device_set", "request": 7, "error": "unreachable"}',
            DeviceSet(request=7, error="unreachable"),
        ),
        (
            '{"type": "device_got", "request": 8, "state": {"on": true}}',
            DeviceGot(request=8, state=DeviceState(on=True)),
        ),
        (
            '{"type": "device_got", "request": 8, "error": "unreachable"}',
            DeviceGot(request=8, error="unreachable"),
        ),
        ('{"type": "phrase_start", "turn": 1}', PhraseStart(turn=1)),
        (
            '{"type": "phrase_start", "turn": 1,'
            ' "wake": {"score": 0.64, "sure": false, "spellings": ["феликс", "felix"]}}',
            PhraseStart(turn=1, wake=Wake(score=0.64, sure=False, spellings=("феликс", "felix"))),
        ),
        (
            '{"type": "phrase_start", "turn": 2, "follow_up": true}',
            PhraseStart(turn=2, follow_up=True),
        ),
        ('{"type": "phrase_end", "turn": 1}', PhraseEnd(turn=1)),
    ],
)
def test_a_node_message_is_picked_by_its_type(json: str, message: BaseModel) -> None:
    assert from_node.validate_json(json) == message
    assert from_node.validate_json(message.model_dump_json()) == message


@pytest.mark.parametrize(
    ("json", "message"),
    [
        ('{"type": "speak", "turn": 1, "sample_rate": 24000}', Speak(turn=1, sample_rate=24_000)),
        ('{"type": "turn_end", "turn": 1, "failed": false}', TurnEnd(turn=1)),
        ('{"type": "turn_end", "turn": 1, "listen": 8}', TurnEnd(turn=1, listen=8)),
        ('{"type": "welcome", "token": "t0k3n"}', Welcome(token="t0k3n")),
        ('{"type": "announce", "sample_rate": 24000}', Announce(sample_rate=24_000)),
        ('{"type": "announce_end"}', AnnounceEnd()),
        (
            '{"type": "set_device", "request": 7, "device": "tuya:1", "state": {"on": false}}',
            SetDevice(request=7, device="tuya:1", state=DeviceState(on=False)),
        ),
        (
            '{"type": "get_device", "request": 8, "device": "tuya:1"}',
            GetDevice(request=8, device="tuya:1"),
        ),
    ],
)
def test_a_hub_message_is_picked_by_its_type(json: str, message: BaseModel) -> None:
    assert from_hub.validate_json(json) == message
    assert from_hub.validate_json(message.model_dump_json()) == message


@pytest.mark.parametrize(
    "json",
    [
        '{"type": "speak", "turn": 1, "sample_rate": 24000}',
        '{"type": "phrase_start", "turn": 0}',
        '{"type": "hello", "node": "mac", "capabilities": ["tools"]}',
        '{"type": "hello", "node": "mac"}',
        '{"type": "hello", "node": "mac", "capabilities": [], "room": ""}',
        '{"type": "device_set", "request": 1, "error": "busy"}',
        '{"type": "device_got", "request": 1}',
        '{"type": "device_got", "request": 1, "state": {}, "error": "unreachable"}',
        '{"type": "phrase_start", "turn": 1, "wake": {"score": 1, "sure": true, "spellings": []}}',
        '{"type": "phrase_start", "turn": 1,'
        ' "wake": {"score": 2, "sure": true, "spellings": ["a"]}}',
        "[]",
    ],
    ids=[
        "a hub's",
        "turn 0",
        "an unknown capability",
        "no capabilities",
        "an empty room",
        "an unknown device error",
        "neither a state nor an error",
        "a state and an error",
        "a wake without spellings",
        "a score over 1",
        "not an object",
    ],
)
def test_anything_else_from_a_node_is_refused(json: str) -> None:
    with pytest.raises(ValidationError):
        from_node.validate_json(json)


def test_a_phrase_says_its_a_follow_up_only_if_it_is() -> None:
    assert "follow_up" not in PhraseStart(turn=1).model_dump_json()


def test_a_hello_names_a_room_only_if_it_has_one() -> None:
    assert "room" not in Hello(node="mac", capabilities=frozenset()).model_dump_json()


@pytest.mark.parametrize("listen", [0, -8])
def test_a_node_listens_a_while_or_not_at_all(listen: float) -> None:
    with pytest.raises(ValidationError):
        TurnEnd(turn=1, listen=listen)


@pytest.mark.parametrize("name", ["kitchen", "ilias-macbook-pro", "pi4", "a" * 63])
def test_a_node_is_named_like_a_host(name: str) -> None:
    assert Hello(node=name, capabilities=frozenset()).node == name


@pytest.mark.parametrize("name", ["", "Kitchen", "pi.local", "-pi", "pi-", "кухня", "a" * 64])
def test_other_node_names_are_refused(name: str) -> None:
    with pytest.raises(ValidationError):
        Hello(node=name, capabilities=frozenset())
