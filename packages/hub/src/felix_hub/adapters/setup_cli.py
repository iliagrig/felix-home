"""`felix setup`: walks a person through a plugin's setup flow in the terminal.

An admin client of the running hub, over `felix.admin.v1`. See docs/architecture/setup.md.
"""

import asyncio
import getpass
import io
import sys
import threading
from collections.abc import Callable, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Final, TextIO

import segno
from pydantic import TypeAdapter, ValidationError
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidStatus
from websockets.typing import Subprotocol

from felix_protocol import (
    ADMIN_SUBPROTOCOL,
    LARGEST_FRAME,
    AdminReport,
    SetupAnswer,
    SetupCancel,
    SetupDone,
    SetupEnd,
    SetupField,
    SetupForm,
    SetupInfo,
    Setups,
    SetupStart,
    SetupStep,
    SetupWait,
)
from felix_runtime.state import HubKey

FLOW: Final = "1"
"""The one flow this command runs."""
HUB: Final = "hub"
"""How `--on` and the listing name the hub."""
PASTE: Final = "Or paste the address your browser ended on: "

_reports: Final = TypeAdapter[AdminReport](AdminReport)


class SetupCliError(Exception):
    """The command can't go on; the message says why and what to do."""


@dataclass
class Terminal:
    """Where the command reads and writes; a test gives its own."""

    ask: Callable[[str], str] = input
    ask_secret: Callable[[str], str] = getpass.getpass
    out: TextIO = field(default_factory=lambda: sys.stdout)
    err: TextIO = field(default_factory=lambda: sys.stderr)

    def say(self, text: str) -> None:
        self.out.write(text + "\n")
        self.out.flush()


async def setup(
    hub: HubKey | None, plugin: str | None, on: str | None, terminal: Terminal | None = None
) -> int:
    """Lists what can be set up, or runs `plugin`'s flow; the exit status."""
    terminal = terminal or Terminal()
    if hub is None:
        raise SetupCliError("no hub runs on this machine: start felix hub first")
    async with await _connect(hub) as connection:
        listing = await _receive(connection)
        if not isinstance(listing, Setups):
            raise SetupCliError(f"the hub sent {listing.type} before its listing")
        if plugin is None:
            _list(listing.setups, terminal)
            return 0
        target = _target(listing.setups, plugin, on)
        terminal.say(f"Setting up {plugin} on {_where(target)}.")
        start = SetupStart(flow=FLOW, plugin=plugin, node=target.node)
        await connection.send(start.model_dump_json())
        try:
            return await _follow(connection, terminal)
        except KeyboardInterrupt, EOFError, asyncio.CancelledError:
            await connection.send(SetupCancel(flow=FLOW).model_dump_json())
            raise


async def _connect(hub: HubKey) -> ClientConnection:
    try:
        return await connect(
            hub.url,
            additional_headers={"Authorization": f"Bearer {hub.token}"},
            subprotocols=[Subprotocol(ADMIN_SUBPROTOCOL)],
            compression=None,
            max_size=LARGEST_FRAME,
        )
    except InvalidStatus as error:
        body = (error.response.body or b"").decode(errors="replace").strip()
        raise SetupCliError(f"the hub at {hub.url} refused: {body or error}") from None
    except (OSError, TimeoutError, InvalidHandshake) as error:
        raise SetupCliError(f"can't reach the hub at {hub.url}: {error}") from None


async def _receive(connection: ClientConnection) -> Setups | SetupStep | SetupEnd:
    try:
        frame = await connection.recv()
    except ConnectionClosed:
        raise SetupCliError(f"the hub closed the connection: {_closed(connection)}") from None
    try:
        report = _reports.validate_json(frame)
    except ValidationError:
        raise SetupCliError(f"the hub sent {str(frame)[:60]!r}") from None
    match report:
        case Setups() | SetupStep() | SetupEnd():
            return report
        case _:  # the rooms and browsers, for the dashboard
            return await _receive(connection)


def _list(setups: Sequence[SetupInfo], terminal: Terminal) -> None:
    if not setups:
        terminal.say("Nothing to set up: no enabled plugin has a setup flow.")
        return
    rows = [
        (info.plugin, _where(info), info.status or "not set up", "" if info.online else "offline")
        for info in setups
    ]
    _table(rows, terminal, indent="")


def _target(setups: Sequence[SetupInfo], plugin: str, on: str | None) -> SetupInfo:
    offers = [info for info in setups if info.plugin == plugin]
    if on is not None:
        offers = [info for info in offers if _where(info) == on]
    if not offers:
        where = f" on {on}" if on else ""
        raise SetupCliError(
            f"nothing enables {plugin}{where}: add [plugins.{plugin}] to the config of the role"
            " that runs it, hub.toml or node.toml, and restart it"
        )
    if len(offers) > 1:
        roles = " and ".join(_where(info) for info in offers)
        raise SetupCliError(f"{plugin} is enabled on {roles}: pick one with --on")
    [target] = offers
    if not target.online:
        raise SetupCliError(f"{target.node} is offline")
    return target


async def _follow(connection: ClientConnection, terminal: Terminal) -> int:
    """Shows each step, answers each form; the exit status once the flow ends."""
    pasted: threading.Event | None = None
    while True:
        received = await _receive(connection)
        if isinstance(received, Setups):
            continue  # a listing the hub sent again
        if pasted is not None and not pasted.is_set():
            terminal.say("")  # the browser came back: the paste prompt's line ends unanswered
        pasted = None
        match received:
            case SetupStep(step=SetupForm() as form):
                values = await asyncio.to_thread(_fill, form, terminal)
                await connection.send(SetupAnswer(flow=FLOW, values=values).model_dump_json())
            case SetupStep(step=SetupWait() as wait):
                _show_wait(wait, terminal)
                if wait.login:
                    pasted = _take_paste(connection, terminal)
            case SetupEnd(step=SetupDone() as done):
                terminal.say(done.text + (":" if done.table else "."))
                _table(done.table, terminal)
                return 0
            case SetupEnd(step=failed):
                terminal.err.write(f"felix: {failed.text}\n")
                return 1


def _fill(form: SetupForm, terminal: Terminal) -> dict[str, str]:
    if form.text:
        terminal.say(form.text)
    for value in form.values:
        terminal.say(f"  {value.label}: {value.value}")
    if form.link:
        terminal.say(f"  {form.link}")
    return {field.name: _ask(field, terminal) for field in form.fields}


def _ask(field: SetupField, terminal: Terminal) -> str:
    hint = f" ({field.hint})" if field.hint else ""
    if field.choices:
        for number, choice in enumerate(field.choices, 1):
            terminal.say(f"  {number}) {choice}")
    ask = terminal.ask_secret if field.secret else terminal.ask
    while True:
        answer = ask(f"{field.label}{hint}: ").strip()
        if field.choices and answer.isdigit() and 1 <= int(answer) <= len(field.choices):
            return field.choices[int(answer) - 1]
        if answer and (not field.choices or answer in field.choices):
            return answer


def _show_wait(wait: SetupWait, terminal: Terminal) -> None:
    within = f" within {_duration(wait.within)}" if wait.within else ""
    shown = wait.qr or wait.link
    terminal.say(f"{wait.text}{within}" + (":" if shown else "…"))
    if wait.qr:
        drawn = io.StringIO()
        segno.make_qr(wait.qr).terminal(out=drawn, compact=True)
        terminal.out.write(drawn.getvalue())
    if wait.link:
        terminal.say(f"  {wait.link}")


def _take_paste(connection: ClientConnection, terminal: Terminal) -> threading.Event:
    """Reads a pasted address while the hub waits for the browser; the event is set once the
    person presses Enter. In a daemon thread: input can't be cancelled, so a browser that comes
    back first leaves it waiting until the exit."""
    loop = asyncio.get_running_loop()
    pasted = threading.Event()

    def read() -> None:
        try:
            address = terminal.ask(PASTE).strip()
        except EOFError:
            return
        finally:
            pasted.set()
        if address:
            answer = SetupAnswer(flow=FLOW, values={"address": address}).model_dump_json()
            with suppress(RuntimeError):  # the loop is closed: the flow ended meanwhile
                asyncio.run_coroutine_threadsafe(connection.send(answer), loop)

    threading.Thread(target=read, name="paste", daemon=True).start()
    return pasted


def _table(rows: Sequence[Sequence[str]], terminal: Terminal, *, indent: str = "  ") -> None:
    widths = [
        max(len(row[i]) if i < len(row) else 0 for row in rows) for i in range(_columns(rows))
    ]
    for row in rows:
        cells = [cell.ljust(width) for cell, width in zip(row, widths, strict=False)]
        terminal.say(indent + "  ".join(cells).rstrip())


def _columns(rows: Sequence[Sequence[str]]) -> int:
    return max((len(row) for row in rows), default=0)


def _duration(seconds: float) -> str:
    minutes = seconds / 60
    if minutes >= 1 and minutes.is_integer():
        return f"{minutes:g} minute" + ("" if minutes == 1 else "s")
    return f"{seconds:g} seconds"


def _where(info: SetupInfo) -> str:
    return info.node or HUB


def _closed(connection: ClientConnection) -> str:
    closed = connection.protocol.close_exc
    if closed.rcvd and closed.rcvd.reason:
        return closed.rcvd.reason
    return "no reason given"
