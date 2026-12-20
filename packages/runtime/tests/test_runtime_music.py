from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel

from felix_runtime.config import Config, load
from felix_runtime.music import start_music
from felix_sdk import MusicRequest, MusicService, Playing, Plugin, VolumeChange


class Service:
    """Starts; never asked to play."""

    async def play(self, node: str, what: MusicRequest | None = None) -> Playing:
        raise NotImplementedError

    async def pause(self, node: str) -> None: ...

    async def skip(self, node: str, by: int) -> Playing:
        raise NotImplementedError

    async def volume(self, node: str, change: VolumeChange) -> int:
        raise NotImplementedError

    async def playing(self, node: str) -> Playing | None:
        raise NotImplementedError

    async def duck(self, node: str) -> None: ...

    async def unduck(self, node: str) -> None: ...


class Linked(BaseModel):
    linked: bool = True


def service_plugin(name: str, started: list[Service]) -> Plugin:
    plugin = Plugin(name, config=Linked)

    @plugin.provider
    def start(settings: Linked) -> MusicService:
        if not settings.linked:
            raise RuntimeError("its settings are broken")
        started.append(Service())
        return started[-1]

    return plugin


def config(plugins: Sequence[Plugin], data: dict[str, Any]) -> Config:
    class Tables(BaseModel):
        pass

    return load(plugins, data, {}, role="hub", tables=Tables)[1]


def test_without_a_service_nothing_plays() -> None:
    source, failed = start_music([Plugin("clock")], config([Plugin("clock")], {}))
    assert (source.name, source.service, failed) == (None, None, None)
    assert source.restart("clock") is None


def test_the_enabled_service_starts_and_starts_anew_after_its_setup() -> None:
    started: list[Service] = []
    plugins = [service_plugin("spotify", started)]
    source, failed = start_music(plugins, config(plugins, {}))
    assert (source.name, failed) == ("spotify", None)
    assert source.service is started[0]
    assert source.restart("tuya") is None
    assert source.restart("spotify") is None
    assert source.service is started[1]


def test_a_service_that_cant_start_says_why() -> None:
    plugins = [service_plugin("spotify", [])]
    source, failed = start_music(
        plugins, config(plugins, {"plugins": {"spotify": {"linked": False}}})
    )
    assert source.service is None
    assert failed == "music service spotify failed to start: its settings are broken"


def test_a_service_that_isnt_one_is_refused() -> None:
    plugin = Plugin("radio")

    @plugin.provider
    def start() -> MusicService:
        return object()  # type: ignore[return-value]

    source, failed = start_music([plugin], config([plugin], {}))
    assert source.service is None
    assert failed == "music service radio doesn't implement MusicService"
