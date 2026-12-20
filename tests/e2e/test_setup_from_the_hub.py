"""`felix setup` on the hub's machine sets up a driver on a node at home: its devices work at once,
with no restart."""

import asyncio
import io
from collections.abc import Sequence
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from felix_hub.adapters.node_server import NodeServer
from felix_hub.adapters.setup_cli import Terminal, setup
from felix_hub.adapters.state_files import StateFiles
from felix_hub.application.access import Access
from felix_hub.application.home import Registry
from felix_hub.application.setup import SetupRelay
from felix_hub.application.voice import Voice
from felix_hub.bootstrap import build_assistant, read_config
from felix_node.adapters.hub_link import HubLink
from felix_protocol import Actor, Capability, Hello
from felix_runtime.config import Config, load
from felix_runtime.devices import start_drivers
from felix_runtime.plugins import ENTRY_POINT_GROUP, load_plugins
from felix_runtime.setup import SetupRunner
from felix_runtime.state import HubKey, directory
from felix_sdk import (
    Device,
    DeviceDriver,
    DeviceKind,
    DeviceState,
    Plugin,
    Setup,
    SetupDone,
    SetupError,
    SetupField,
    Transcript,
)

LIGHT = Device(id="1", name="Свет", room="Кухня", kind=DeviceKind.LIGHT)


class Lamps:
    def __init__(self) -> None:
        self.sets: list[tuple[str, DeviceState]] = []

    async def devices(self) -> Sequence[Device]:
        return [LIGHT]

    async def set(self, device: str, state: DeviceState) -> None:
        self.sets.append((device, state))

    async def state(self, device: str) -> DeviceState:
        raise NotImplementedError


def lamps_plugin(lamps: Lamps, linked: set[str]) -> Plugin:
    """A vendor's driver that starts only once linked, by a code and a scan."""
    plugin = Plugin("lamps")

    @plugin.provider
    def driver() -> DeviceDriver:
        if not linked:
            raise RuntimeError("not linked: run felix setup lamps")
        return lamps

    @plugin.setup
    async def link(setup: Setup) -> SetupDone:
        answer = await setup.form(SetupField(name="code", label="User code"))
        if answer["code"] != "ab12cd":
            raise SetupError("The vendor refused the user code")
        await setup.wait("Scan this in the app", asyncio.sleep(0), qr="token", within=300)
        linked.add(answer["code"])
        return SetupDone(text="Linked 1 device", table=(("Свет", "Кухня", "light"),))

    @plugin.setup_status
    def status() -> str | None:
        return "1 device" if linked else None

    return plugin


class Ears:
    async def transcribe(self, audio: Any, among: Any) -> Transcript:  # noqa: ARG002 - the port's signature
        return Transcript("", None)


class Mouth:
    sample_rate = 16_000

    async def synthesize(self, text: str, language: str) -> Any:  # noqa: ARG002 - the port's signature
        yield text.encode()


def node_config(plugins: Sequence[Plugin]) -> Config:
    class Tables(BaseModel):
        pass

    return load(plugins, {"plugins": {"lamps": {}}}, {}, role="node", tables=Tables)[1]


def test_a_driver_set_up_from_the_hub_works_on_its_node_at_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)  # no .env of the user's
    lamps = Lamps()
    vendor = lamps_plugin(lamps, set())
    out, err = io.StringIO(), io.StringIO()
    asked: list[str] = []

    def type_code(prompt: str) -> str:
        asked.append(prompt)
        return " ab12cd "

    terminal = Terminal(ask=type_code, out=out, err=err)

    async def hub_and_node() -> tuple[int, int, str]:
        plugins = load_plugins(entry_points(group=ENTRY_POINT_GROUP))
        home = Registry()
        assistant, _ = await build_assistant(plugins, read_config(plugins, None), home=home)
        access = Access(StateFiles(directory()))
        server = NodeServer(Voice(assistant, Ears(), Mouth()), access, home, SetupRelay())
        async with server.serving("127.0.0.1", 0) as url:
            key = HubKey(url=url, token=access.local_token)
            config = node_config([vendor])
            drivers, _ = start_drivers([vendor], config)

            async def started_anew(name: str) -> None:
                drivers.restart(name)
                await link.refresh()

            runner = SetupRunner([vendor], config, node="kitchen", after=started_anew)
            capabilities = frozenset({Capability.DEVICES, Capability.SETUP})
            hello = Hello(node="kitchen", capabilities=capabilities, room="Кухня")
            link = HubLink(lambda: key, hello, devices=drivers, setup=runner)
            linking = asyncio.create_task(link.run())
            await link.tried.wait()
            while not server.connected:  # noqa: ASYNC110 - the server has no event for it
                await asyncio.sleep(0.01)
            listed = await setup(key, None, None, terminal)
            done = await setup(key, "lamps", None, terminal)
            while not home.devices:  # noqa: ASYNC110 - the registry has no event for it
                await asyncio.sleep(0.01)
            switched = await assistant.answer("включи свет на кухне", actor=Actor(node="kitchen"))
            said = await switched.text()
            await setup(key, None, None, terminal)
            linking.cancel()
            return listed, done, said

    listed, done, said = asyncio.run(asyncio.wait_for(hub_and_node(), timeout=60))
    assert (listed, done, said) == (0, 0, "Включил.")
    assert lamps.sets == [("1", DeviceState(on=True))]
    assert asked == ["User code: "]
    shown = out.getvalue()
    assert shown.startswith(
        "lamps  kitchen  not set up\n"
        "Setting up lamps on kitchen.\n"
        "Scan this in the app within 5 minutes:\n"
    )
    assert shown.endswith("Linked 1 device:\n  Свет  Кухня  light\nlamps  kitchen  1 device\n")
    assert err.getvalue() == ""
