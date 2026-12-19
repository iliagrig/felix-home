"""`felix-tuya link`: links Felix to a Smart Life account by a QR scanned in the app."""

import argparse
import asyncio
import sys
import time
from collections.abc import Callable, Sequence
from typing import Any, Final

import segno
from tuya_sharing import LoginControl

from felix_device_tuya.cloud import CLIENT_ID, SCHEMA, Cloud, CloudError
from felix_device_tuya.lan import Lan
from felix_device_tuya.linked import LINKED, Linked, Session, Store
from felix_sdk import state_dir

ASK: Final = "User code (Smart Life → Me → Settings → Account and Security → User Code): "
SCAN_WITHIN: Final = 300.0
"""Seconds to wait for the scan."""
POLL_EVERY: Final = 2.0
LISTEN_FOR: Final = 6.0
"""Seconds to hear devices on this network: they broadcast every few seconds."""
TOKEN_KEYS: Final = ("t", "uid", "expire_time", "access_token", "refresh_token")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="felix-tuya", description="Link Felix to your Tuya or Smart Life devices."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("link", help="scan a QR in Smart Life; keeps the devices' keys here")
    parser.parse_args(argv)
    try:
        return asyncio.run(link(Store(state_dir("tuya") / LINKED), input))
    except KeyboardInterrupt, EOFError:
        _say("\nNot linked.")
        return 1


async def link(store: Store, ask: Callable[[str], str]) -> int:
    login = LoginControl()
    user_code = ask(ASK).strip()
    answer = await asyncio.to_thread(login.qr_code, CLIENT_ID, SCHEMA, user_code)
    if not answer.get("success"):
        _say(f"Tuya refused the user code: {answer.get('msg', answer)}", error=True)
        return 1
    token = answer["result"]["qrcode"]
    _say("Scan this in Smart Life:")
    segno.make_qr(f"tuyaSmart--qrLogin?token={token}").terminal(compact=True)
    info = await _scanned(login, token, user_code)
    if info is None:
        _say(f"Nobody scanned it within {SCAN_WITHIN / 60:g} minutes; run it again.", error=True)
        return 1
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
        _say(f"Linked, but the cloud didn't list the devices: {error}", error=True)
        return 1
    store.write(Linked(session=session, devices=tuple(devices)))
    lan = Lan()
    await lan.listen()
    await asyncio.sleep(LISTEN_FOR)
    lan.close()
    heard = sum(lan.where(device.id) is not None for device in devices)
    _say(f"Linked {len(devices)} devices, {heard} found on this network:")
    width = max((len(device.name) for device in devices), default=0)
    rooms = max((len(device.room or "") for device in devices), default=0)
    for device in devices:
        _say(f"  {device.name:<{width}}  {device.room or '':<{rooms}}  {device.kind}")
    if left_out:
        _say("Left out:\n" + "".join(f"  {why}\n" for why in left_out), end="")
    _say("To switch them by voice, add [plugins.tuya] to node.toml and restart felix-node.")
    return 0


async def _scanned(login: LoginControl, token: str, user_code: str) -> dict[str, Any] | None:
    """The session, once the user has scanned the QR and confirmed in the app."""
    deadline = time.monotonic() + SCAN_WITHIN
    while time.monotonic() < deadline:
        done, info = await asyncio.to_thread(login.login_result, token, CLIENT_ID, user_code)
        if done:
            result: dict[str, Any] = info
            return result
        await asyncio.sleep(POLL_EVERY)
    return None


def _say(text: str, *, error: bool = False, end: str = "\n") -> None:
    (sys.stderr if error else sys.stdout).write(text + end)
