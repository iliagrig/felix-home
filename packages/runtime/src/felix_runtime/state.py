"""What a role keeps across restarts, such as how a node reaches its hub.

See docs/architecture/node.md#joining.
"""

import contextlib
import os
import tempfile
from pathlib import Path
from typing import Final

from pydantic import BaseModel, TypeAdapter, ValidationError

from felix_sdk.state import state_home

LOCAL_HUB: Final = "local-hub.json"
"""Written by the hub at each start, for nodes on its machine."""


class StateError(Exception):
    """A state file is unreadable; the message names it."""


class HubKey(BaseModel, frozen=True):
    """Where a hub is, and the token it takes from a node."""

    url: str
    token: str


_keys: Final = TypeAdapter(HubKey)


def directory() -> Path:
    """`$XDG_STATE_HOME/felix`, `~/.local/state/felix` by default."""
    return state_home()


def read_json[T](path: Path, kind: TypeAdapter[T]) -> T | None:
    """The file's content; None if there's no file."""
    try:
        return kind.validate_json(path.read_bytes())
    except FileNotFoundError:
        return None
    except ValidationError as error:
        [first, *_] = error.errors()
        where = "".join(f"{part}: " for part in first["loc"])
        raise StateError(f"{path}: {where}{first['msg'][:1].lower()}{first['msg'][1:]}") from None


def read_key(path: Path) -> HubKey | None:
    return read_json(path, _keys)


def write_private(path: Path, text: str) -> None:
    """Readable by this user only, and whole or not at all: a reader never sees half a file."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            file.write(text)
        Path(temporary).replace(path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            Path(temporary).unlink()
        raise


def write_key(path: Path, key: HubKey) -> None:
    write_private(path, key.model_dump_json(indent=2) + "\n")
