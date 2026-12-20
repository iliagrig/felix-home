"""A plugin's setup flow: the steps a person goes through once, such as linking an account.

See docs/architecture/setup.md.
"""

import inspect
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from typing import Protocol

from pydantic import BaseModel

from felix_protocol import SetupDone, SetupField, SetupValue

type SetupHandler = Callable[..., Awaitable[SetupDone]]
type StatusHandler = Callable[..., str | None]


class SetupError(Exception):
    """Ends the flow as failed; the message is for the person: «Tuya refused the user code»."""


class Setup(Protocol):
    """How a flow talks to the person, in whatever interface they use."""

    @property
    def redirect_uri(self) -> str:
        """Where a `login` comes back to, on the hub: the person registers it with the vendor."""
        ...

    async def form(
        self,
        *fields: SetupField,
        text: str | None = None,
        values: Sequence[SetupValue] = (),
        link: str | None = None,
    ) -> dict[str, str]:
        """Shows `text`, `values` to copy and a `link` to open; returns an answer for each field,
        by its name, stripped of surrounding spaces."""
        ...

    async def wait[T](
        self,
        text: str,
        until: Awaitable[T],
        *,
        qr: str | None = None,
        link: str | None = None,
        within: float | None = None,
    ) -> T:
        """Shows `text`, a `qr` to scan or a `link` to open while `until` runs; returns its result.

        Past `within` seconds, cancels it and raises TimeoutError.
        """
        ...

    async def login(
        self, link: str, *, text: str = "Log in and allow Felix", within: float | None = None
    ) -> dict[str, str]:
        """Shows `text` and `link`, a fresh `state` added to it; returns the query the browser came
        back to `redirect_uri` with, each parameter once, `state` checked and left out.

        Past `within` seconds, raises TimeoutError.
        """
        ...


@dataclass(frozen=True)
class SetupFlow:
    """A plugin's flow and its status, with the settings each asks for."""

    handler: SetupHandler
    setup_param: str
    config_param: str | None = None
    status_handler: StatusHandler | None = None
    status_config_param: str | None = None
    config: BaseModel | None = None

    def configured(self, config: BaseModel | None) -> SetupFlow:
        """This flow with its plugin's settings, which its functions get if they ask."""
        return replace(self, config=config)

    async def run(self, setup: Setup) -> SetupDone:
        return await self.handler(**{self.setup_param: setup}, **self._config(self.config_param))

    def status(self) -> str | None:
        """What a listing shows: «9 devices»; None: not set up."""
        if self.status_handler is None:
            return None
        return self.status_handler(**self._config(self.status_config_param))

    def _config(self, param: str | None) -> dict[str, BaseModel]:
        if param is None:
            return {}
        if self.config is None:
            raise RuntimeError(f"{self.handler.__qualname__} runs without its plugin's settings")
        return {param: self.config}


def setup_flow_from(
    plugin: str, handler: SetupHandler, config_model: type[BaseModel] | None
) -> SetupFlow:
    """Parameters are picked by type: a `Setup`, and the plugin's config if it asks."""
    where = f"{plugin}: {handler.__qualname__}"
    if not inspect.iscoroutinefunction(handler):
        raise TypeError(f"{where} must be an async def")
    hints = inspect.get_annotations(handler, eval_str=True)
    setup_param = config_param = None
    for name in inspect.signature(handler).parameters:
        hint = hints.get(name)
        if hint is Setup and setup_param is None:
            setup_param = name
        elif config_model is not None and hint is config_model and config_param is None:
            config_param = name
        else:
            raise TypeError(f"{where}: {name!r} must be the Setup or the plugin's config")
    if setup_param is None:
        raise TypeError(f"{where} must take a Setup")
    if hints.get("return") is not SetupDone:
        raise TypeError(f"{where} must return SetupDone")
    return SetupFlow(handler, setup_param, config_param)


def with_status(
    flow: SetupFlow, plugin: str, status: StatusHandler, config_model: type[BaseModel] | None
) -> SetupFlow:
    where = f"{plugin}: {status.__qualname__}"
    if inspect.iscoroutinefunction(status):
        raise TypeError(f"{where} must be a plain def: a listing reads it at once")
    hints = inspect.get_annotations(status, eval_str=True)
    config_param = None
    for name in inspect.signature(status).parameters:
        if config_model is not None and hints.get(name) is config_model and config_param is None:
            config_param = name
        else:
            raise TypeError(f"{where}: {name!r} must be the plugin's config")
    return replace(flow, status_handler=status, status_config_param=config_param)
