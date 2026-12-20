"""Messages between a node and its hub over one WebSocket. See docs/architecture/node.md#protocol.

Binary frames between them carry audio: 16-bit mono PCM.
"""

from enum import StrEnum
from typing import Annotated, Final, Literal

from pydantic import BaseModel, Field, model_validator

from felix_protocol.devices import Device, DeviceState
from felix_protocol.setup import (
    SetupAnswer,
    SetupCancel,
    SetupEnd,
    Setups,
    SetupStart,
    SetupStep,
)

SUBPROTOCOL: Final = "felix.v1"
SAMPLE_RATE: Final = 16_000
"""Of a phrase's audio."""
LONGEST_PHRASE: Final = 15.0
"""Seconds that end any phrase: noise that never pauses mustn't stream to the cloud forever."""
LARGEST_FRAME: Final = 64 * 1024
"""Bytes: a larger frame closes the connection."""

type NodeName = Annotated[str, Field(pattern=r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")]
"""A hostname's first label, lowercased: `kitchen`, `ilias-macbook-pro`."""
type Turn = Annotated[int, Field(ge=1)]
"""The node's count of its phrases."""


class Capability(StrEnum):
    AUDIO_IN = "audio_in"
    """Sends phrases."""
    AUDIO_OUT = "audio_out"
    """Plays answers."""
    DEVICES = "devices"
    """Reaches devices: reports them, sets them. See docs/architecture/devices.md."""
    SETUP = "setup"
    """Runs plugins' setup flows: reports them, runs them. See docs/architecture/setup.md."""


class Hello(BaseModel, frozen=True):
    """A node's first message."""

    type: Literal["hello"] = "hello"
    node: NodeName
    capabilities: frozenset[Capability]
    room: str | None = Field(
        default=None, min_length=1, exclude_if=lambda room: room is None, examples=["Гостиная"]
    )
    """Where the node is, as the devices' rooms are named: «выключи свет» said here means it."""


class Wake(BaseModel, frozen=True):
    """The wake word started a phrase. See docs/architecture/wakeword.md#two-stages."""

    score: float = Field(ge=0, le=1)
    sure: bool
    """Above any negative: the hub needn't find the word in the transcript."""
    spellings: tuple[Annotated[str, Field(min_length=1)], ...] = Field(min_length=1)
    """How speech to text writes the word, lowercased: the hub looks for one of these."""


class PhraseStart(BaseModel, frozen=True):
    """The phrase's audio follows, until `PhraseEnd`."""

    type: Literal["phrase_start"] = "phrase_start"
    turn: Turn
    wake: Wake | None = None
    """None after Enter or a follow-up."""
    follow_up: bool = Field(default=False, exclude_if=lambda follow_up: not follow_up)
    """Speech that started within `TurnEnd.listen` of the last answer, without the wake word."""


class PhraseEnd(BaseModel, frozen=True):
    type: Literal["phrase_end"] = "phrase_end"
    turn: Turn


class Speak(BaseModel, frozen=True):
    """The answer's audio follows, until `TurnEnd`."""

    type: Literal["speak"] = "speak"
    turn: Turn
    sample_rate: int = Field(gt=0)


class TurnEnd(BaseModel, frozen=True):
    """The hub is done with the turn: the node may start the next one."""

    type: Literal["turn_end"] = "turn_end"
    turn: Turn
    failed: bool = False
    """The hub couldn't answer aloud."""
    listen: float | None = Field(default=None, gt=0)
    """Seconds the node hears the room once the answer has played: speech that starts within them
    goes up as a follow-up."""


class ListenEnd(BaseModel, frozen=True):
    """`turn`'s window, which `TurnEnd.listen` opened, closed without a phrase: silence, or an
    announcement."""

    type: Literal["listen_end"] = "listen_end"
    turn: Turn


class Announce(BaseModel, frozen=True):
    """Between turns, unasked, such as a timer's end: its audio follows, until `AnnounceEnd`."""

    type: Literal["announce"] = "announce"
    sample_rate: int = Field(gt=0)


class AnnounceEnd(BaseModel, frozen=True):
    type: Literal["announce_end"] = "announce_end"


class Welcome(BaseModel, frozen=True):
    """To a node that joined with an invite: the token it shows from now on. Then the hub
    closes the connection."""

    type: Literal["welcome"] = "welcome"
    token: str = Field(min_length=1)


class Devices(BaseModel, frozen=True):
    """What the node's drivers reach, after each hello: the hub forgets what it sent before."""

    type: Literal["devices"] = "devices"
    devices: tuple[Device, ...]


class SetDevice(BaseModel, frozen=True):
    """Set a device the node reported: `device_set` answers."""

    type: Literal["set_device"] = "set_device"
    request: int = Field(ge=1)
    """The hub's count of its requests on this connection."""
    device: str
    state: DeviceState


class DeviceSet(BaseModel, frozen=True):
    """Once the device reports the state; or why it didn't."""

    type: Literal["device_set"] = "device_set"
    request: int = Field(ge=1)
    error: Literal["unreachable"] | None = None


class GetDevice(BaseModel, frozen=True):
    """Read a device the node reported: `device_got` answers."""

    type: Literal["get_device"] = "get_device"
    request: int = Field(ge=1)
    """Counted with `set_device`'s."""
    device: str


class DeviceGot(BaseModel, frozen=True):
    """The device's state as it reports it now; or why it didn't."""

    type: Literal["device_got"] = "device_got"
    request: int = Field(ge=1)
    state: DeviceState | None = None
    error: Literal["unreachable"] | None = None

    @model_validator(mode="after")
    def _says_one(self) -> DeviceGot:
        if (self.state is None) == (self.error is None):
            raise ValueError("a state or an error, not both")
        return self


type NodeMessage = Annotated[
    Hello
    | PhraseStart
    | PhraseEnd
    | ListenEnd
    | Devices
    | DeviceSet
    | DeviceGot
    | Setups
    | SetupStep
    | SetupEnd,
    Field(discriminator="type"),
]
type HubMessage = Annotated[
    Speak
    | TurnEnd
    | Announce
    | AnnounceEnd
    | Welcome
    | SetDevice
    | GetDevice
    | SetupStart
    | SetupAnswer
    | SetupCancel,
    Field(discriminator="type"),
]
