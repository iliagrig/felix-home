"""Tuya's setup flow: links Felix to a Smart Life account by a QR scanned in the app."""

import asyncio
from typing import Any, Final

from tuya_sharing import LoginControl

from felix_device_tuya.cloud import CLIENT_ID, SCHEMA, Cloud, CloudError
from felix_device_tuya.lan import Lan
from felix_device_tuya.linked import LINKED, Linked, LinkedDevice, NotLinkedError, Session, Store
from felix_sdk import Setup, SetupDone, SetupError, SetupField, state_dir

USER_CODE: Final = SetupField(
    name="code",
    label="User code",
    hint="Smart Life → Me → Settings → Account and Security → User Code",
)
SCAN_WITHIN: Final = 300.0
"""Seconds Tuya keeps the QR valid."""
POLL_EVERY: Final = 2.0
LISTEN_FOR: Final = 6.0
"""Seconds to hear devices on the home network: they broadcast every few seconds."""
TOKEN_KEYS: Final = ("t", "uid", "expire_time", "access_token", "refresh_token")


async def link(setup: Setup) -> SetupDone:
    store = _store()
    login = LoginControl()
    user_code = (await setup.form(USER_CODE))["code"]
    answer = await asyncio.to_thread(login.qr_code, CLIENT_ID, SCHEMA, user_code)
    if not answer.get("success"):
        raise SetupError(f"Tuya refused the user code: {answer.get('msg', answer)}")
    token = answer["result"]["qrcode"]
    try:
        info = await setup.wait(
            "Scan this in Smart Life",
            _scanned(login, token, user_code),
            qr=f"tuyaSmart--qrLogin?token={token}",
            within=SCAN_WITHIN,
        )
    except TimeoutError:
        raise SetupError("Nobody scanned the QR in time: start again") from None
    session = Session(
        user_code=user_code,
        terminal_id=info["terminal_id"],
        endpoint=info["endpoint"],
        token={key: info[key] for key in TOKEN_KEYS},
    )
    cloud = Cloud(session, on_token=lambda new: store.change(lambda now: now.with_token(new)))
    try:
        devices, left_out = await cloud.devices()
    except CloudError as error:
        raise SetupError(f"Linked, but the cloud didn't list the devices: {error}") from error
    store.write(Linked(session=session, devices=tuple(devices)))
    heard = await setup.wait("Looking for the devices on the home network", _heard(devices))
    rows = [(device.name, device.room or "", device.kind.value) for device in devices]
    rows += [(name, "", f"left out: {why}") for name, why in left_out]
    return SetupDone(
        text=f"Linked {len(devices)} devices, {heard} found on the home network",
        table=tuple(rows),
    )


def status() -> str | None:
    try:
        return f"{len(_store().read().devices)} devices"
    except NotLinkedError:
        return None


def _store() -> Store:
    return Store(state_dir("tuya") / LINKED)


async def _scanned(login: LoginControl, token: str, user_code: str) -> dict[str, Any]:
    """The session, once the user has scanned the QR and confirmed in the app."""
    while True:
        done, info = await asyncio.to_thread(login.login_result, token, CLIENT_ID, user_code)
        if done:
            result: dict[str, Any] = info
            return result
        await asyncio.sleep(POLL_EVERY)


async def _heard(devices: list[LinkedDevice]) -> int:
    lan = Lan()
    await lan.listen()
    try:
        await asyncio.sleep(LISTEN_FOR)
    finally:
        lan.close()
    return sum(lan.where(device.id) is not None for device in devices)
