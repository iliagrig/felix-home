"""Tuya and Smart Life devices: the home network first, the cloud as fallback. See
docs/architecture/devices.md#tuya."""

from typing import Any

from pydantic import BaseModel, Field

from felix_device_tuya import link
from felix_device_tuya.cloud import Cloud
from felix_device_tuya.driver import Tuya
from felix_device_tuya.lan import Lan
from felix_device_tuya.linked import LINKED, Store
from felix_sdk import DeviceDriver, Plugin, state_dir


class TuyaConfig(BaseModel):
    cloud: bool = Field(
        default=True,
        description="When the home network fails, go through Tuya's cloud; "
        "false keeps every command on the home network",
    )


plugin = Plugin("tuya", config=TuyaConfig)
plugin.setup(link.link)
plugin.setup_status(link.status)


@plugin.provider
def device_driver(config: TuyaConfig) -> DeviceDriver:
    store = Store(state_dir("tuya") / LINKED)
    linked = store.read()

    def keep(token: dict[str, Any]) -> None:
        store.change(lambda now: now.with_token(token))

    cloud = Cloud(linked.session, on_token=keep)
    return Tuya(linked, store, cloud, Lan(), use_cloud=config.cloud)
