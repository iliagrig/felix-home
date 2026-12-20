import re
from collections.abc import Callable, Mapping, Sequence
from types import MappingProxyType

from pydantic import BaseModel

from felix_sdk.commands import Command, Handler, command_from
from felix_sdk.providers import Factory, Provider, provider_from
from felix_sdk.setup import (
    SetupFlow,
    SetupHandler,
    StatusHandler,
    setup_flow_from,
    with_status,
)


class Plugin:
    """Commands, job handlers, providers and a setup flow under one name. The hub finds it
    through `felix.plugins`.

    `config` is the model of the plugin's settings, under `[plugins.<name>]` in the config file;
    handlers and factories get them by asking for a parameter of that type.
    """

    def __init__(self, name: str, *, config: type[BaseModel] | None = None) -> None:
        if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
            raise ValueError(f"plugin name {name!r} must be lowercase snake_case")
        self.name = name
        self.config_model = config
        self._commands: dict[str, Command] = {}
        self._job_handlers: dict[str, Command] = {}
        self._providers: dict[type, Provider] = {}
        self._setup: SetupFlow | None = None

    @property
    def commands(self) -> Mapping[str, Command]:
        return MappingProxyType(self._commands)

    @property
    def job_handlers(self) -> Mapping[str, Command]:
        """Handlers its jobs run once due, by `<plugin>.<function name>`."""
        return MappingProxyType(self._job_handlers)

    @property
    def providers(self) -> Mapping[type, Provider]:
        """Providers by the port they implement."""
        return MappingProxyType(self._providers)

    @property
    def setup_flow(self) -> SetupFlow | None:
        """What a person goes through once to set the plugin up: docs/architecture/setup.md."""
        return self._setup

    def command[H: Handler](self, *, examples: Sequence[str] = ()) -> Callable[[H], H]:
        """Registers `handler` as `<plugin>.<function name>` and returns it unchanged."""

        def register(handler: H) -> H:
            command = command_from(self.name, handler, examples, self.config_model)
            if command.spec.name in self._commands:
                raise ValueError(f"command {command.spec.name!r} is already registered")
            self._commands[command.spec.name] = command
            return handler

        return register

    def job[H: Handler](self, handler: H) -> H:
        """Registers `handler` for this plugin's jobs to run once due and returns it unchanged.
        Unlike a command's, neither phrases nor the agent can call it."""
        job = command_from(self.name, handler, (), self.config_model)
        if job.spec.name in self._job_handlers:
            raise ValueError(f"job handler {job.spec.name!r} is already registered")
        self._job_handlers[job.spec.name] = job
        return handler

    def provider[F: Factory](self, factory: F) -> F:
        """Registers `factory` for the port its return annotation names and returns it unchanged."""
        provider = provider_from(self.name, factory, self.config_model)
        if provider.port in self._providers:
            raise ValueError(f"{self.name} already provides {provider.port.__name__}")
        self._providers[provider.port] = provider
        return factory

    def setup[H: SetupHandler](self, handler: H) -> H:
        """Registers `handler` as the plugin's setup flow and returns it unchanged."""
        if self._setup is not None:
            raise ValueError(f"{self.name} already has a setup flow")
        self._setup = setup_flow_from(self.name, handler, self.config_model)
        return handler

    def setup_status[S: StatusHandler](self, status: S) -> S:
        """Registers what a listing shows of the setup, such as «9 devices», and returns it
        unchanged; None from it: not set up."""
        if self._setup is None:
            raise ValueError(f"{self.name}: register the setup flow before its status")
        self._setup = with_status(self._setup, self.name, status, self.config_model)
        return status
