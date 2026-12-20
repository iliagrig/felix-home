import socket
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from felix_hub.application.config import address, json_schema, load
from felix_runtime.config import ConfigError
from felix_sdk import Plugin

LANGUAGES = {"en", "ru"}


def test_a_file_sets_the_hub() -> None:
    data = {"hub": {"language": "ru", "timezone": "Europe/Vienna"}}
    config = load([Plugin("clock")], data, {}, languages=LANGUAGES)
    assert (config.hub.language, config.hub.zone) == ("ru", ZoneInfo("Europe/Vienna"))
    assert config.plugins == {"clock": None}


def test_the_hubs_settings_left_out_take_their_defaults() -> None:
    config = load([], {}, {}, languages=LANGUAGES)
    assert (config.hub.language, config.hub.zone) == ("en", None)
    assert address(config.hub.listen) == ("127.0.0.1", 8765)


@pytest.mark.parametrize(
    ("listen", "where"),
    [
        ("localhost:9000", ("localhost", 9000)),
        ("127.0.0.2:8765", ("127.0.0.2", 8765)),
        ("[::1]:8765", ("::1", 8765)),
        ("0.0.0.0:8765", ("0.0.0.0", 8765)),
        ("[::]:8765", ("::", 8765)),
        ("pi.local:8765", ("pi.local", 8765)),
    ],
)
def test_the_hub_listens_on_any_address(listen: str, where: tuple[str, int]) -> None:
    config = load([], {"hub": {"listen": listen}}, {}, languages=LANGUAGES)
    assert address(config.hub.listen) == where


@pytest.mark.parametrize(
    ("data", "problem"),
    [
        ({"hub": {"lanuage": "ru"}}, "hub.lanuage: unknown setting"),
        ({"hub": {"language": "Russian"}}, "hub.language: string should match pattern"),
        ({"hub": {"timezone": "Mars/Base"}}, "hub.timezone: unknown time zone 'Mars/Base'"),
        ({"hub": {"language": "xx"}}, "hub.language: no language pack for 'xx'; there are en, ru"),
        ({"hub": "ru"}, "hub: input should be a valid dictionary"),
        ({"hub": {"listen": "8765"}}, "hub.listen: '8765' isn't host:port"),
        ({"hub": {"listen": "127.0.0.1:0"}}, "hub.listen: no port 0"),
        ({"hub": {"url": "https://felix.example.com"}}, "hub.url: string should match pattern"),
        ({"voice": {"pause": 0.8}}, "voice: unknown setting"),
        ({"version": 2}, "version: this hub reads version 1, not 2"),
        ({"langauge": "ru"}, "langauge: unknown setting"),
    ],
)
def test_a_wrong_setting_is_named_with_the_reason(data: dict[str, Any], problem: str) -> None:
    with pytest.raises(ConfigError) as error:
        load([], data, {}, languages=LANGUAGES)
    [found] = error.value.problems
    assert found.startswith(problem)


def test_the_schema_holds_the_hubs_tables() -> None:
    schema = json_schema([Plugin("clock")])
    assert schema["properties"].keys() == {"version", "hub", "providers", "plugins"}
    assert schema["$defs"]["HubConfig"]["properties"].keys() == {
        "language",
        "timezone",
        "listen",
        "url",
    }


@pytest.mark.parametrize(
    ("hub", "url"),
    [
        ({}, "ws://127.0.0.1:8765"),
        ({"listen": "[::1]:9000"}, "ws://[::1]:9000"),
        ({"listen": "0.0.0.0:8765"}, "ws://pi.local:8765"),
        ({"listen": "0.0.0.0:8765", "url": "wss://felix.example.com"}, "wss://felix.example.com"),
    ],
)
def test_nodes_are_told_the_url_or_where_the_hub_listens(
    monkeypatch: pytest.MonkeyPatch, hub: dict[str, str], url: str
) -> None:
    monkeypatch.setattr(socket, "gethostname", lambda: "pi.local")
    assert load([], {"hub": hub}, {}, languages=LANGUAGES).hub.reachable_at == url


@pytest.mark.parametrize(
    ("hub", "uri"),
    [
        ({}, "http://127.0.0.1:8765/setup/callback"),
        ({"listen": "0.0.0.0:9000"}, "http://127.0.0.1:9000/setup/callback"),
        ({"url": "wss://felix.example.com"}, "https://felix.example.com/setup/callback"),
    ],
)
def test_a_login_comes_back_through_the_url_else_on_this_machine(
    hub: dict[str, str], uri: str
) -> None:
    assert load([], {"hub": hub}, {}, languages=LANGUAGES).hub.redirect_uri == uri


@pytest.mark.parametrize(
    ("hub", "page"),
    [
        ({}, "http://127.0.0.1:8765/"),
        ({"listen": "0.0.0.0:9000"}, "http://127.0.0.1:9000/"),
        ({"url": "wss://felix.example.com"}, "https://felix.example.com/"),
        ({"url": "ws://felix.local:8765"}, "http://felix.local:8765/"),
    ],
)
def test_the_dashboard_opens_through_the_url_else_on_this_machine(
    hub: dict[str, str], page: str
) -> None:
    assert load([], {"hub": hub}, {}, languages=LANGUAGES).hub.page == page
