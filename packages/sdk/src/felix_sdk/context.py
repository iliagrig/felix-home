from datetime import tzinfo
from typing import Protocol

from felix_protocol import Actor
from felix_sdk.devices import Home
from felix_sdk.jobs import Jobs
from felix_sdk.music import Music


class Context(Protocol):
    """What a command handler can see and do. The hub provides it."""

    @property
    def actor(self) -> Actor: ...

    @property
    def jobs(self) -> Jobs:
        """Replies to say later on the caller's node, such as a timer's end, or handlers to run
        then, such as an alarm's."""
        ...

    @property
    def zone(self) -> tzinfo:
        """The home's time zone: today is `datetime.now(ctx.zone).date()`."""
        ...

    @property
    def home(self) -> Home:
        """The home's devices: docs/architecture/devices.md."""
        ...

    @property
    def music(self) -> Music:
        """The home's music, on the caller's node's speaker: docs/architecture/music.md."""
        ...
