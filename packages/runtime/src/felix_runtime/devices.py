"""A role's device drivers, under one set of ids. See docs/architecture/devices.md."""

import logging
from collections.abc import Callable, Collection, Mapping, Sequence

from felix_runtime.config import Config
from felix_runtime.plugins import StartupError, create
from felix_sdk import Device, DeviceDriver, DeviceState, DeviceUnreachableError, Plugin

log = logging.getLogger(__name__)


class Drivers:
    """Every enabled driver's devices, each as `<driver>:<its id>`."""

    def __init__(
        self,
        drivers: Mapping[str, DeviceDriver],
        *,
        enabled: Collection[str] = (),
        start: Callable[[str], DeviceDriver] | None = None,
    ) -> None:
        """`enabled`: the drivers the config names, started or not; `start` starts one anew."""
        self._drivers = dict(drivers)
        self.enabled = frozenset(enabled) | self._drivers.keys()
        self._start = start

    def __bool__(self) -> bool:
        """Whether any driver runs."""
        return bool(self._drivers)

    def restart(self, name: str) -> str | None:
        """Starts the driver anew, as after its setup; why it can't, if it can't."""
        if name not in self.enabled or self._start is None:
            return None
        try:
            self._drivers[name] = self._start(name)
        except StartupError as error:
            self._drivers.pop(name, None)
            return str(error)
        return None

    async def devices(self) -> list[Device]:
        """A driver that fails is logged and left out: the others' devices still work."""
        found = []
        for name, driver in self._drivers.items():
            try:
                devices = await driver.devices()
            except Exception:
                log.exception("%s: can't list its devices", name)
                continue
            found += [device.model_copy(update={"id": f"{name}:{device.id}"}) for device in devices]
        return found

    async def set(self, device: str, state: DeviceState) -> None:
        """Raises DeviceUnreachableError, also for a device no driver has."""
        name, own, driver = self._driver(device)
        try:
            await driver.set(own, state)
        except DeviceUnreachableError:
            raise
        except Exception as error:
            log.exception("%s: setting %s crashed", name, own)
            raise DeviceUnreachableError(f"{name} crashed setting {own}") from error

    async def state(self, device: str) -> DeviceState:
        """Raises DeviceUnreachableError, also for a device no driver has."""
        name, own, driver = self._driver(device)
        try:
            return await driver.state(own)
        except DeviceUnreachableError:
            raise
        except Exception as error:
            log.exception("%s: reading %s crashed", name, own)
            raise DeviceUnreachableError(f"{name} crashed reading {own}") from error

    def _driver(self, device: str) -> tuple[str, str, DeviceDriver]:
        name, _, own = device.partition(":")
        if (driver := self._drivers.get(name)) is None or not own:
            raise DeviceUnreachableError(f"no driver has {device}")
        return name, own, driver


def start_drivers(plugins: Sequence[Plugin], config: Config) -> tuple[Drivers, dict[str, str]]:
    """Every enabled driver; those that can't start are left out, with why, by name."""
    providers = {
        plugin.name: provider
        for plugin in plugins
        if (provider := plugin.providers.get(DeviceDriver)) is not None
        and plugin.name in config.plugins
    }

    def start(name: str) -> DeviceDriver:
        driver = create((name, providers[name]), config)
        if not isinstance(driver, DeviceDriver):
            raise StartupError(f"device driver {name} doesn't implement DeviceDriver")
        return driver

    drivers: dict[str, DeviceDriver] = {}
    failed: dict[str, str] = {}
    for name in providers:
        try:
            drivers[name] = start(name)
        except StartupError as error:
            failed[name] = str(error)
    return Drivers(drivers, enabled=providers, start=start), failed
