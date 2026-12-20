"""A role's music service: the one its config picks, started anew after its setup. See
docs/architecture/music.md."""

from collections.abc import Callable, Sequence

from felix_runtime.config import Config
from felix_runtime.plugins import StartupError, choose_provider, create
from felix_sdk import MusicService, Plugin


class MusicSource:
    """The role's music service; `service` is None while none is enabled or it can't start."""

    def __init__(
        self, name: str | None = None, start: Callable[[], MusicService] | None = None
    ) -> None:
        self.name = name
        self._start = start
        self.service: MusicService | None = None

    def restart(self, name: str) -> str | None:
        """Starts the service anew, as after its setup; why it can't, if it can't."""
        if name != self.name or self._start is None:
            return None
        try:
            self.service = self._start()
        except StartupError as error:
            self.service = None
            return str(error)
        return None


def start_music(plugins: Sequence[Plugin], config: Config) -> tuple[MusicSource, str | None]:
    """The chosen service, started; why it couldn't start, if it couldn't."""
    if (chosen := choose_provider(plugins, config, MusicService)) is None:
        return MusicSource(), None
    name = chosen[0]

    def start() -> MusicService:
        if not isinstance(service := create(chosen, config), MusicService):
            raise StartupError(f"music service {name} doesn't implement MusicService")
        return service

    source = MusicSource(name, start)
    return source, source.restart(name)
