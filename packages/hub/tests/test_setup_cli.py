import asyncio
import io
import re
import threading
from collections.abc import Awaitable, Callable
from typing import Any, cast

import pytest
from pydantic import BaseModel

from felix_hub.adapters.node_server import NodeServer
from felix_hub.adapters.setup_cli import PASTE, SetupCliError, Terminal, setup
from felix_hub.adapters.state_files import StateFiles
from felix_hub.application.access import Access
from felix_hub.application.assistant import Assistant
from felix_hub.application.setup import SetupRelay
from felix_hub.application.voice import Voice
from felix_protocol import SetupAnswer, SetupCancel, SetupInfo, Setups, SetupStart
from felix_runtime.config import load
from felix_runtime.setup import SetupRunner
from felix_runtime.state import HubKey, directory
from felix_sdk import Plugin, Setup, SetupDone, SetupError, SetupField, SetupValue

CALLBACK = "http://127.0.0.1:8765/setup/callback"
ROOM = SetupField(name="room", label="Room", choices=("Кухня", "Гостиная"))
SECRET = SetupField(name="secret", label="Client secret", hint="from the dashboard", secret=True)


class Node:
    """A node's link that the relay knows, without a connection behind it."""

    def post_setup(self, message: SetupStart | SetupAnswer | SetupCancel) -> None:
        pass


def spotify() -> Plugin:
    plugin = Plugin("spotify")

    @plugin.setup
    async def link(setup: Setup) -> SetupDone:
        answer = await setup.form(
            ROOM,
            SECRET,
            text="Create an app",
            values=(SetupValue(label="Redirect URI", value="https://felix/setup/callback"),),
            link="https://developer.spotify.com/dashboard",
        )
        if answer["secret"] == "wrong":
            raise SetupError("Spotify refused the secret")
        await setup.wait("Log in", asyncio.sleep(0), link="https://accounts.spotify.com")
        return SetupDone(text=f"Plays in {answer['room']}")

    return plugin


def radio() -> Plugin:
    plugin = Plugin("radio")

    @plugin.setup
    async def link(setup: Setup) -> SetupDone:
        query = await setup.login("https://radio.example/login", text="Log in to Radio", within=60)
        return SetupDone(text=f"Linked {query['code']}")

    return plugin


def runner() -> SetupRunner:
    class Tables(BaseModel):
        pass

    plugins = [spotify(), radio()]
    config = load(plugins, {}, {}, role="hub", tables=Tables)[1]
    return SetupRunner(plugins, config, redirect_uri=lambda: CALLBACK)


class Typing:
    """A person at the terminal, typing `answers` in order."""

    def __init__(self, *answers: str) -> None:
        self.answers = list(answers)
        self.prompts: list[str] = []
        self.out = io.StringIO()
        self.err = io.StringIO()

    def ask(self, prompt: str) -> str:
        self.prompts.append(prompt)
        return self.answers.pop(0)

    def ask_secret(self, prompt: str) -> str:
        return self.ask(f"(hidden) {prompt}")

    @property
    def terminal(self) -> Terminal:
        return Terminal(ask=self.ask, ask_secret=self.ask_secret, out=self.out, err=self.err)


def at_a_hub[T](test: Callable[[HubKey, SetupRelay], Awaitable[T]]) -> T:
    async def main() -> T:
        no_turns = Voice(cast("Assistant", None), cast("Any", None), cast("Any", None))
        access = Access(StateFiles(directory()))
        relay = SetupRelay(runner())
        server = NodeServer(no_turns, access, setup=relay)
        async with server.serving("127.0.0.1", 0) as url:
            return await asyncio.wait_for(test(HubKey(url=url, token=access.local_token), relay), 5)

    return asyncio.run(main())


def test_a_form_shows_what_to_copy_and_open_and_takes_a_choice_by_number() -> None:
    person = Typing("3", "2", " s3cret ")
    code = at_a_hub(lambda key, _: setup(key, "spotify", None, person.terminal))
    assert code == 0
    assert person.out.getvalue() == (
        "Setting up spotify on hub.\n"
        "Create an app\n"
        "  Redirect URI: https://felix/setup/callback\n"
        "  https://developer.spotify.com/dashboard\n"
        "  1) Кухня\n"
        "  2) Гостиная\n"
        "Log in:\n"
        "  https://accounts.spotify.com\n"
        "Plays in Гостиная.\n"
    )
    assert person.prompts == ["Room: ", "Room: ", "(hidden) Client secret (from the dashboard): "]


class Pasting(Typing):
    """A person whose browser ended on a page that didn't open: they paste its address."""

    def ask(self, prompt: str) -> str:
        self.prompts.append(prompt)
        [state] = re.findall(r"state=(\S+)", self.out.getvalue())
        return f"{CALLBACK}?code=c0de&state={state}"


def test_a_login_takes_the_address_the_browser_ended_on() -> None:
    person = Pasting()
    assert at_a_hub(lambda key, _: setup(key, "radio", None, person.terminal)) == 0
    lines = person.out.getvalue().splitlines()
    assert lines[:2] == ["Setting up radio on hub.", "Log in to Radio within 1 minute:"]
    assert lines[2].startswith("  https://radio.example/login?state=")
    assert lines[3:] == ["Linked c0de."]
    assert person.prompts == ["Or paste the address your browser ended on: "]


class Browsing(Typing):
    """A person who logs in in the browser and leaves the paste prompt unanswered."""

    def __init__(self) -> None:
        super().__init__()
        self.prompted = threading.Event()
        self.gone = threading.Event()

    def ask(self, prompt: str) -> str:
        self.out.write(prompt)  # as input() does, without a line end
        self.prompted.set()
        self.gone.wait(5)
        raise EOFError


def test_a_browser_that_comes_back_first_ends_the_paste_prompts_line() -> None:
    person = Browsing()

    async def log_in(key: HubKey, relay: SetupRelay) -> int:
        flow = asyncio.create_task(setup(key, "radio", None, person.terminal))
        await asyncio.to_thread(person.prompted.wait, 5)
        [state] = re.findall(r"state=(\S+)", person.out.getvalue())
        assert relay.callback({"code": "c0de", "state": state})
        return await flow

    try:
        assert at_a_hub(log_in) == 0
    finally:
        person.gone.set()
    assert person.out.getvalue().endswith(f"{PASTE}\nLinked c0de.\n")


def test_a_failed_flow_says_why_and_exits_1() -> None:
    person = Typing("Кухня", "wrong")
    assert at_a_hub(lambda key, _: setup(key, "spotify", None, person.terminal)) == 1
    assert person.err.getvalue() == "felix: Spotify refused the secret\n"


@pytest.mark.parametrize(
    ("infos", "on", "why"),
    [
        ((), None, "nothing enables tuya: add [plugins.tuya] to the config"),
        ((SetupInfo(plugin="tuya", node="mac"),), "kitchen", "nothing enables tuya on kitchen"),
        (
            (SetupInfo(plugin="tuya", node="mac"), SetupInfo(plugin="tuya", node="kitchen")),
            None,
            "tuya is enabled on mac and kitchen: pick one with --on",
        ),
        ((SetupInfo(plugin="tuya", node="mac", online=False),), None, "mac is offline"),
    ],
    ids=["nowhere", "not on that node", "on several", "offline"],
)
def test_a_flow_starts_only_where_one_role_offers_it(
    infos: tuple[SetupInfo, ...], on: str | None, why: str
) -> None:
    async def start(key: HubKey, relay: SetupRelay) -> int:
        for info in infos:
            assert info.node is not None
            relay.reported(info.node, Setups(setups=(info,)), link := Node())
            if not info.online:
                relay.gone(info.node, link)
        return await setup(key, "tuya", on, Typing().terminal)

    with pytest.raises(SetupCliError, match=re.escape(why)):
        at_a_hub(start)


def test_the_listing_names_each_role_and_status() -> None:
    person = Typing()

    async def listed(key: HubKey, relay: SetupRelay) -> int:
        relay.reported(
            "mac", Setups(setups=(SetupInfo(plugin="tuya", status="9 devices"),)), Node()
        )
        return await setup(key, None, None, person.terminal)

    assert at_a_hub(listed) == 0
    assert person.out.getvalue() == (
        "spotify  hub  not set up\n"
        "radio    hub  not set up\n"
        "tuya     mac  9 devices\n"
    )  # fmt: skip


def test_without_a_hub_on_this_machine_it_says_to_start_one() -> None:
    with pytest.raises(SetupCliError, match="no hub runs on this machine: start felix hub first"):
        asyncio.run(setup(None, None, None))


def test_a_wrong_token_is_refused_with_the_hubs_reason() -> None:
    async def wrong(key: HubKey, _: SetupRelay) -> int:
        return await setup(key.model_copy(update={"token": "nope"}), None, None, Typing().terminal)

    with pytest.raises(SetupCliError, match="only the hub's local token sets plugins up"):
        at_a_hub(wrong)
