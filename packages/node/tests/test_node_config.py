import socket
from typing import Any

import pytest

from felix_node.application import config
from felix_node.application.config import load
from felix_runtime.config import ConfigError


def test_a_file_names_the_node_its_room_and_its_pause() -> None:
    node = {"name": "kitchen", "room": "Кухня"}
    loaded = load([], {"node": node, "voice": {"pause": 0.8}}, {})
    assert (loaded.node.name, loaded.node.room, loaded.voice.pause) == ("kitchen", "Кухня", 0.8)


def test_without_a_file_the_node_is_this_computer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(socket, "gethostname", lambda: "Ilias-MacBook-Pro.local")
    assert load([], {}, {}).node.name == "ilias-macbook-pro"


@pytest.mark.parametrize(
    ("host", "name"),
    [("raspberrypi", "raspberrypi"), ("My_PC", "my-pc"), ("-pi-.lan", "pi"), ("___", "node")],
)
def test_any_computers_name_makes_a_node_name(
    monkeypatch: pytest.MonkeyPatch, host: str, name: str
) -> None:
    monkeypatch.setattr(socket, "gethostname", lambda: host)
    assert config.this_computer() == name


@pytest.mark.parametrize(
    ("data", "problem"),
    [
        ({"node": {"name": "Kitchen"}}, "node.name: string should match pattern"),
        ({"node": {"hub": "ws://127.0.0.1:8765"}}, "node.hub: unknown setting"),
        ({"node": {"room": ""}}, "node.room: string should have at least 1 character"),
        ({"voice": {"pause": 500}}, "voice.pause: input should be less than or equal to 5"),
        ({"hub": {"listen": "127.0.0.1:8765"}}, "hub: unknown setting"),
        ({"version": 2}, "version: this node reads version 1, not 2"),
    ],
)
def test_a_wrong_setting_is_named_with_the_reason(data: dict[str, Any], problem: str) -> None:
    with pytest.raises(ConfigError) as error:
        load([], data, {})
    [found] = error.value.problems
    assert found.startswith(problem)


def test_a_plugin_the_hub_runs_is_named_so() -> None:
    with pytest.raises(ConfigError) as error:
        load([], {"plugins": {"gladia": {}, "gladiator": {}}}, {}, elsewhere={"gladia"})
    assert error.value.problems == (
        "plugins.gladia: the node doesn't run it",
        "plugins.gladiator: no such plugin installed",
    )
