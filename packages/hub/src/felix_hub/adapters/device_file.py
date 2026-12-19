"""The devices each node reaches, in the hub's state directory, so they survive a restart.

See docs/architecture/devices.md.
"""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Final

from pydantic import TypeAdapter

from felix_protocol import Device
from felix_runtime.state import StateError, read_json, write_private

DEVICES: Final = "devices.json"

_owners: Final = TypeAdapter(dict[str, list[Device]])


class DeviceFile:
    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self) -> dict[str, list[Device]]:
        try:
            return read_json(self._path, _owners) or {}
        except OSError as error:
            raise StateError(f"{self._path}: {error.strerror}") from error

    def save(self, owners: Mapping[str, Sequence[Device]]) -> None:
        data = {owner: list(devices) for owner, devices in owners.items()}
        try:
            write_private(self._path, _owners.dump_json(data, indent=2).decode() + "\n")
        except OSError as error:
            raise StateError(f"{self._path}: {error.strerror}") from error
