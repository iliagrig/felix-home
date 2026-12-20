"""The node's settings: its own tables, then its plugins'. See docs/architecture/node.md#config."""

import re
import socket
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field

from felix_protocol import NodeName
from felix_runtime import config
from felix_sdk import Plugin


def this_computer() -> str:
    """The computer's name as a node name: `Ilias-MacBook-Pro.local` is `ilias-macbook-pro`."""
    label = socket.gethostname().split(".")[0].lower()
    return re.sub(r"[^a-z0-9]+", "-", label).strip("-")[:63].strip("-") or "node"


class NodeConfig(BaseModel, extra="forbid", frozen=True):
    name: NodeName = Field(
        default_factory=this_computer,
        description="What the hub calls this node; default: this computer's name",
    )
    room: str | None = Field(
        default=None,
        min_length=1,
        description="The room it's in, as the devices' app names it: «выключи свет» said here "
        "means this room",
    )


class VoiceConfig(BaseModel, extra="forbid", frozen=True):
    pause: float = Field(
        default=0.5,
        gt=0,
        le=5,  # rejects milliseconds such as 500
        description="Seconds without speech that end a spoken phrase",
    )
    sounds: bool = Field(
        default=True, description="A sound as Felix starts listening, and one as it stops"
    )


class NodeTables(BaseModel, extra="forbid", frozen=True):
    """The node's own tables in its file; `[providers]` and `[plugins]` are every role's."""

    node: NodeConfig = Field(default_factory=NodeConfig)
    voice: VoiceConfig = Field(default_factory=VoiceConfig)


@dataclass(frozen=True, kw_only=True)
class Config(config.Config):
    node: NodeConfig
    voice: VoiceConfig


def load(
    plugins: Sequence[Plugin],
    data: Mapping[str, Any],
    env: Mapping[str, str],
    *,
    elsewhere: Collection[str] = (),
) -> Config:
    """Checks the file's `data` against the schema; secrets come from `env`.

    `elsewhere` names the installed plugins the hub runs.
    """
    tables, loaded = config.load(
        plugins, data, env, role="node", tables=NodeTables, elsewhere=elsewhere
    )
    return Config(
        node=tables.node,
        voice=tables.voice,
        providers=loaded.providers,
        plugins=loaded.plugins,
        off=loaded.off,
    )
