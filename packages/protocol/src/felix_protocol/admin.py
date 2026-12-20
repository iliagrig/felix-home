"""What an admin interface and the hub say over `ADMIN_SUBPROTOCOL` besides setup flows: the
rooms, the paired browsers, pairing another one. See docs/architecture/dashboard.md.
"""

from typing import Annotated, Any, Final, Literal

from pydantic import AwareDatetime, BaseModel, Field, TypeAdapter
from pydantic.json_schema import GenerateJsonSchema
from pydantic_core import CoreSchema
from pydantic_core.core_schema import DataclassField, ModelField, TypedDictField

from felix_protocol.nodes import NodeName
from felix_protocol.setup import SetupAnswer, SetupCancel, SetupEnd, Setups, SetupStart, SetupStep

PAIR_HEADER: Final = "X-Felix-Pair"
"""The header a page sends a pairing code in, to `/pair` on the hub's port."""
PAIR_PATH: Final = "/pair"


class NodeInfo(BaseModel, frozen=True):
    name: NodeName
    online: bool
    since: AwareDatetime | None = None
    """Online: since it connected. Offline: since it left, if the hub saw it leave."""


class Nodes(BaseModel, frozen=True):
    """Every node the hub knows: joined or connected. Sent as an admin connects and on each
    change."""

    type: Literal["nodes"] = "nodes"
    nodes: tuple[NodeInfo, ...]


class BrowserInfo(BaseModel, frozen=True):
    id: int
    name: str
    """From its User-Agent: «Safari on macOS»."""
    paired: AwareDatetime
    seen: AwareDatetime | None = None
    """When it last connected."""
    you: bool = False
    """The browser this list goes to."""


class Browsers(BaseModel, frozen=True):
    """The paired browsers. Sent as an admin connects and on each change."""

    type: Literal["browsers"] = "browsers"
    browsers: tuple[BrowserInfo, ...]


class PairStart(BaseModel, frozen=True):
    """Pair another browser, such as a phone: the hub answers `pairing`."""

    type: Literal["pair_start"] = "pair_start"


class Pairing(BaseModel, frozen=True):
    """A code that pairs one browser, once, within `within` seconds. The page links it from its
    own address, `/#pair=CODE`: the hub can't know which one the browser used."""

    type: Literal["pairing"] = "pairing"
    code: str
    within: float = Field(gt=0)


class BrowserRemove(BaseModel, frozen=True):
    """Revoke a paired browser: the hub drops its connections at once."""

    type: Literal["browser_remove"] = "browser_remove"
    id: int


type AdminRequest = Annotated[
    SetupStart | SetupAnswer | SetupCancel | PairStart | BrowserRemove,
    Field(discriminator="type"),
]
"""From an admin interface to the hub."""
type AdminReport = Annotated[
    Setups | SetupStep | SetupEnd | Nodes | Browsers | Pairing, Field(discriminator="type")
]
"""From the hub to an admin interface."""


class AdminChannel(BaseModel, frozen=True):
    """Both directions of `ADMIN_SUBPROTOCOL`, for its JSON Schema: never sent itself."""

    report: AdminReport
    request: AdminRequest


def admin_schema() -> dict[str, Any]:
    """`ADMIN_SUBPROTOCOL`'s messages as JSON Schema, for interfaces in other languages: the
    dashboard's types are generated from it."""
    return TypeAdapter(AdminChannel).json_schema(mode="serialization", schema_generator=_AsSent)


class _AsSent(GenerateJsonSchema):
    """Every field required, as `model_dump_json` writes each; titles only for the messages and
    their parts, as generators make a named type of every title."""

    def field_is_required(
        self,
        field: ModelField | DataclassField | TypedDictField,  # noqa: ARG002 - pydantic's hook
        total: bool,  # noqa: ARG002 - pydantic's hook
    ) -> bool:
        return True

    def field_title_should_be_set(self, schema: CoreSchema) -> bool:  # noqa: ARG002 - pydantic's hook
        return False
