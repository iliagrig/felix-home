import logging
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import tzinfo
from typing import Protocol

from pydantic import JsonValue

from felix_protocol import Actor, CommandSpec, ErrorCode, Failed, Outcome, Succeeded
from felix_sdk import Command, CommandError, Context, Home, Jobs, Music

log = logging.getLogger(__name__)


class Scheduler(Protocol):
    def of(self, plugin: str, actor: Actor, language: str) -> Jobs:
        """A command call's jobs: its plugin's, from its actor's node, said in the turn's
        language."""
        ...


@dataclass(frozen=True)
class TurnContext:
    actor: Actor
    jobs: Jobs
    zone: tzinfo
    home: Home
    music: Music


class CommandRegistry:
    """Runs commands by name. Every ending becomes an Outcome, so callers never see exceptions.

    Failure messages are for the log: they're in the plugin developer's language.
    """

    def __init__(self, commands: Iterable[Command]) -> None:
        self._commands: dict[str, Command] = {}
        for command in commands:
            if command.spec.name in self._commands:
                raise ValueError(f"two plugins define {command.spec.name!r}")
            self._commands[command.spec.name] = command

    def __contains__(self, name: object) -> bool:
        return name in self._commands

    @property
    def specs(self) -> list[CommandSpec]:
        return [command.spec for command in self._commands.values()]

    async def invoke(self, name: str, args: JsonValue, ctx: Context) -> Outcome:
        command = self._commands.get(name)
        if command is None:
            return Failed(code=ErrorCode.UNKNOWN_COMMAND, message=f"There's no command {name}.")
        try:
            result = await command.run(ctx, args)
        except CommandError as error:
            log.info("command %s failed: %s: %s", name, error.code, error.message)
            return Failed(code=error.code, message=error.message)
        except Exception:
            log.exception("command %s crashed", name)
            return Failed(code=ErrorCode.INTERNAL_ERROR, message=f"{name} crashed.")
        return Succeeded(result=result)
