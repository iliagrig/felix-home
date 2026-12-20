"""Setting a plugin up: the steps a person goes through, in any interface.

The same messages cross both hops: between an admin interface and the hub, over
`ADMIN_SUBPROTOCOL`, and between the hub and the node that runs the flow. See
docs/architecture/setup.md.
"""

from typing import Annotated, Final, Literal

from pydantic import BaseModel, Field

ADMIN_SUBPROTOCOL: Final = "felix.admin.v1"
CALLBACK_PATH: Final = "/setup/callback"
"""Where on the hub's port a login in the browser comes back to."""

type FlowId = Annotated[str, Field(min_length=1, max_length=64)]
"""Chosen by whoever starts the flow: unique on its connection."""
type Text = Annotated[str, Field(min_length=1)]
"""Plain text, never markup: an interface escapes it."""


class SetupField(BaseModel, frozen=True):
    """What a form asks."""

    name: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")]
    """The key its answer comes under."""
    label: Text
    hint: Text | None = None
    """Where to find it: «Smart Life → Me → Settings → …»."""
    secret: bool = False
    """Not echoed, not logged."""
    choices: tuple[Text, ...] = ()
    """If any, the answer is one of them."""


class SetupValue(BaseModel, frozen=True):
    """A value the person copies elsewhere, such as a redirect URI into a vendor's dashboard."""

    label: Text
    value: Text


class SetupForm(BaseModel, frozen=True):
    """Shows what to do, asks its fields, waits for `setup_answer`."""

    kind: Literal["form"] = "form"
    text: Text | None = None
    values: tuple[SetupValue, ...] = ()
    link: Text | None = None
    """A page to open, such as the vendor's dashboard."""
    fields: tuple[SetupField, ...] = Field(min_length=1)


class SetupWait(BaseModel, frozen=True):
    """Shows what to do while the plugin waits for it: a scan, a login, a search."""

    kind: Literal["wait"] = "wait"
    text: Text
    qr: Text | None = None
    """What the QR encodes, drawn by the interface."""
    link: Text | None = None
    within: float | None = Field(default=None, gt=0)
    """Seconds the plugin waits at most."""
    login: bool = False
    """`link` logs in in the browser, which comes back to the hub; the interface offers a field to
    paste the address the browser ended on, for when that page doesn't open."""


class SetupDone(BaseModel, frozen=True):
    kind: Literal["done"] = "done"
    text: Text
    table: tuple[tuple[str, ...], ...] = ()
    """What was set up, a row each: a device's name, room and kind."""


class SetupFailed(BaseModel, frozen=True):
    kind: Literal["failed"] = "failed"
    text: Text
    """Why, for the person: «Tuya refused the user code: …»."""


type SetupStepKind = Annotated[SetupForm | SetupWait, Field(discriminator="kind")]
type SetupEndKind = Annotated[SetupDone | SetupFailed, Field(discriminator="kind")]


class SetupInfo(BaseModel, frozen=True):
    plugin: str
    node: str | None = None
    """Where its flow runs; None: on the hub."""
    status: Text | None = None
    """«9 devices»; None: not set up."""
    online: bool = True
    """False: the node left since it reported."""


class Setups(BaseModel, frozen=True):
    """The plugins a role can set up: from a node after `hello` and after each flow; from the hub
    to an admin as it connects, for every role."""

    type: Literal["setups"] = "setups"
    setups: tuple[SetupInfo, ...]


class SetupStart(BaseModel, frozen=True):
    type: Literal["setup_start"] = "setup_start"
    flow: FlowId
    plugin: str
    node: str | None = None
    """Where to run it, as `setups` listed it; None: on the hub."""


class SetupStep(BaseModel, frozen=True):
    type: Literal["setup_step"] = "setup_step"
    flow: FlowId
    step: SetupStepKind


class SetupAnswer(BaseModel, frozen=True):
    """To the last `form`: a value for each of its fields. To a `login`: the query the browser
    came back with, or `address`, the one it ended on, pasted."""

    type: Literal["setup_answer"] = "setup_answer"
    flow: FlowId
    values: dict[str, str]


class SetupEnd(BaseModel, frozen=True):
    """The flow is over: nothing more about it crosses."""

    type: Literal["setup_end"] = "setup_end"
    flow: FlowId
    step: SetupEndKind


class SetupCancel(BaseModel, frozen=True):
    """The interface gave up: the flow stops, and no `setup_end` follows."""

    type: Literal["setup_cancel"] = "setup_cancel"
    flow: FlowId


type SetupRequest = Annotated[SetupStart | SetupAnswer | SetupCancel, Field(discriminator="type")]
"""Towards the role that runs a flow: from an admin to the hub, from the hub to a node."""
type SetupReport = Annotated[Setups | SetupStep | SetupEnd, Field(discriminator="type")]
"""From the role that runs a flow: from a node to the hub, from the hub to an admin."""
