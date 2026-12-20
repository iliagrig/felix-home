import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import pytest
from pydantic import BaseModel

from felix_runtime.config import Config, load
from felix_runtime.devices import start_drivers
from felix_sdk import (
    Device,
    DeviceDriver,
    DeviceKind,
    DeviceState,
    DeviceUnreachableError,
    Plugin,
)

LAMP = Device(id="bf3a", name="Люстра", room="Гостиная", kind=DeviceKind.LIGHT)


@dataclass
class FakeDriver:
    devices_: list[Device] = field(default_factory=lambda: [LAMP])
    states: list[tuple[str, DeviceState]] = field(default_factory=list)
    fails: Exception | None = None

    async def devices(self) -> Sequence[Device]:
        if self.fails:
            raise self.fails
        return self.devices_

    async def set(self, device: str, state: DeviceState) -> None:
        if self.fails:
            raise self.fails
        self.states.append((device, state))

    async def state(self, device: str) -> DeviceState:
        if self.fails:
            raise self.fails
        return DeviceState(on=device == LAMP.id)


class Linked(BaseModel):
    linked: bool = True


def driver_plugin(name: str, driver: FakeDriver) -> Plugin:
    plugin = Plugin(name, config=Linked)

    @plugin.provider
    def start(settings: Linked) -> DeviceDriver:
        if not settings.linked:
            raise RuntimeError("not linked: run felix setup tuya")
        return driver

    return plugin


def config(plugins: Sequence[Plugin], data: dict[str, Any]) -> Config:
    class Tables(BaseModel):
        pass

    return load(plugins, data, {}, role="node", tables=Tables)[1]


def test_a_driver_runs_only_where_its_table_is() -> None:
    plugins = [driver_plugin("tuya", FakeDriver()), Plugin("clock")]
    assert set(config(plugins, {}).plugins) == {"clock"}
    assert set(config(plugins, {"plugins": {"tuya": {}}}).plugins) == {"clock", "tuya"}
    assert set(config(plugins, {"plugins": {"tuya": {"enabled": False}}}).plugins) == {"clock"}


def test_devices_are_known_by_their_driver_and_id() -> None:
    plugins = [driver_plugin("tuya", FakeDriver())]
    drivers, failed = start_drivers(plugins, config(plugins, {"plugins": {"tuya": {}}}))
    assert failed == {}
    assert asyncio.run(drivers.devices()) == [LAMP.model_copy(update={"id": "tuya:bf3a"})]


def test_a_set_goes_to_the_devices_driver() -> None:
    driver = FakeDriver()
    plugins = [driver_plugin("tuya", driver)]
    drivers, _ = start_drivers(plugins, config(plugins, {"plugins": {"tuya": {}}}))
    asyncio.run(drivers.set("tuya:bf3a", DeviceState(on=False)))
    assert driver.states == [("bf3a", DeviceState(on=False))]


def test_a_read_goes_to_the_devices_driver() -> None:
    plugins = [driver_plugin("tuya", FakeDriver())]
    drivers, _ = start_drivers(plugins, config(plugins, {"plugins": {"tuya": {}}}))
    assert asyncio.run(drivers.state("tuya:bf3a")) == DeviceState(on=True)


@pytest.mark.parametrize("device", ["hue:1", "tuya", "tuya:"])
def test_a_device_no_driver_has_is_unreachable(device: str) -> None:
    plugins = [driver_plugin("tuya", FakeDriver())]
    drivers, _ = start_drivers(plugins, config(plugins, {"plugins": {"tuya": {}}}))
    with pytest.raises(DeviceUnreachableError):
        asyncio.run(drivers.set(device, DeviceState(on=True)))
    with pytest.raises(DeviceUnreachableError):
        asyncio.run(drivers.state(device))


def test_a_crash_in_a_driver_is_unreachable_to_the_caller() -> None:
    plugins = [driver_plugin("tuya", FakeDriver(fails=OSError("no route to host")))]
    drivers, _ = start_drivers(plugins, config(plugins, {"plugins": {"tuya": {}}}))
    with pytest.raises(DeviceUnreachableError, match="crashed"):
        asyncio.run(drivers.set("tuya:bf3a", DeviceState(on=True)))
    with pytest.raises(DeviceUnreachableError, match="crashed"):
        asyncio.run(drivers.state("tuya:bf3a"))


def test_a_driver_that_cant_list_leaves_the_others_working() -> None:
    plugins = [
        driver_plugin("hue", FakeDriver(fails=TimeoutError())),
        driver_plugin("tuya", FakeDriver()),
    ]
    data: dict[str, Any] = {"plugins": {"hue": {}, "tuya": {}}}
    drivers, _ = start_drivers(plugins, config(plugins, data))
    assert [device.id for device in asyncio.run(drivers.devices())] == ["tuya:bf3a"]


def test_a_driver_that_cant_start_is_left_out_with_why() -> None:
    plugins = [driver_plugin("tuya", FakeDriver())]
    drivers, failed = start_drivers(
        plugins, config(plugins, {"plugins": {"tuya": {"linked": False}}})
    )
    assert not drivers
    assert failed == {
        "tuya": "device driver tuya failed to start: not linked: run felix setup tuya"
    }


def test_a_driver_left_out_starts_once_set_up() -> None:
    linked = {"now": False}
    driver = FakeDriver()
    plugin = Plugin("tuya")

    @plugin.provider
    def start() -> DeviceDriver:
        if not linked["now"]:
            raise RuntimeError("not linked")
        return driver

    drivers, failed = start_drivers([plugin], config([plugin], {"plugins": {"tuya": {}}}))
    assert (bool(drivers), set(drivers.enabled), set(failed)) == (False, {"tuya"}, {"tuya"})
    assert drivers.restart("tuya") == "device driver tuya failed to start: not linked"
    linked["now"] = True
    assert drivers.restart("tuya") is None
    assert asyncio.run(drivers.devices()) == [LAMP.model_copy(update={"id": "tuya:bf3a"})]
    assert drivers.restart("hue") is None  # not enabled here: nothing to start
