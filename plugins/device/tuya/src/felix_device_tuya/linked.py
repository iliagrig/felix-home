"""What linking keeps: the Smart Life session and each device's local key."""

import os
import tempfile
import threading
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Any, Final

from pydantic import BaseModel, Field, ValidationError

from felix_sdk import DeviceKind

LINKED: Final = "linked.json"
"""In `state_dir("tuya")`."""


class Session(BaseModel, frozen=True):
    """As Tuya's sharing SDK takes it; the SDK refreshes `token`."""

    user_code: str
    terminal_id: str
    endpoint: str
    token: dict[str, Any]


class Point(BaseModel, frozen=True):
    """A data point a light has beside its switch."""

    code: str
    """As the cloud names it: `bright_value_v2`, `colour_data`."""
    dp: int | None
    """Its number on the LAN; None: only through the cloud."""
    low: int = 0
    high: int = 0
    """Its range, as the cloud lists it: 10 to 1000 for a brightness; a colour's saturation and
    value go up to `high`, its hue to 360."""


class LinkedDevice(BaseModel, frozen=True):
    id: str
    name: str
    room: str | None
    kind: DeviceKind
    local_key: str = Field(repr=False)
    switch: str
    """The on/off data point's code: `switch_led`, `switch_1` or `switch`."""
    dp: int | None
    """Its number on the LAN; None: the device takes commands only through the cloud."""
    mode: Point | None = None
    """`work_mode`: white, colour, scene or music."""
    brightness: Point | None = None
    white: Point | None = None
    """From warm, `low`, to cold, `high`."""
    colour: Point | None = None


class Linked(BaseModel, frozen=True):
    session: Session
    devices: tuple[LinkedDevice, ...]

    def with_token(self, token: dict[str, Any]) -> Linked:
        return self.model_copy(update={"session": self.session.model_copy(update={"token": token})})


class NotLinkedError(Exception):
    pass


class Store:
    """The linked file, readable by this user only. Threads change it one at a time: the SDK
    refreshes the token from its own."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()

    def read(self) -> Linked:
        try:
            return Linked.model_validate_json(self.path.read_bytes())
        except FileNotFoundError:
            raise NotLinkedError("not linked yet: run felix setup tuya") from None
        except ValidationError as error:
            raise NotLinkedError(f"{self.path} is broken: run felix setup tuya again") from error

    def write(self, linked: Linked) -> None:
        with self._lock:
            _write_private(self.path, linked.model_dump_json(indent=2) + "\n")

    def change(self, how: Callable[[Linked], Linked]) -> None:
        with self._lock:
            _write_private(self.path, how(self.read()).model_dump_json(indent=2) + "\n")


def _write_private(path: Path, text: str) -> None:
    """Whole or not at all, so a reader never sees half the keys."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            file.write(text)
        Path(temporary).replace(path)
    except BaseException:
        with suppress(FileNotFoundError):
            Path(temporary).unlink()
        raise
