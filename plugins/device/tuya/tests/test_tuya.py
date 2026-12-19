import asyncio
import json
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
import tinytuya
from tuya_sharing import CustomerDevice

from felix_device_tuya import TuyaConfig, device_driver, link
from felix_device_tuya.cloud import Cloud, CloudError, from_cloud
from felix_device_tuya.driver import Tuya
from felix_device_tuya.lan import Found, Lan, LanError
from felix_device_tuya.linked import LINKED, Linked, LinkedDevice, NotLinkedError, Session, Store
from felix_sdk import Device, DeviceDriver, DeviceKind, DeviceState, DeviceUnreachableError

SESSION = Session(user_code="ab12cd", terminal_id="t", endpoint="https://x", token={"t": 1})
CHANDELIER = LinkedDevice(
    id="bf1", name="Люстра", room="Гостиная", kind=DeviceKind.LIGHT, local_key="k1",
    switch="switch_led", dp=20,
)  # fmt: skip
GARLAND = LinkedDevice(
    id="bf2", name="Гирлянда", room="Гостиная", kind=DeviceKind.PLUG, local_key="k2",
    switch="switch_1", dp=None,
)  # fmt: skip
ON = DeviceState(on=True)


def run[T](test: Callable[[], Awaitable[T]]) -> T:
    return asyncio.run(asyncio.wait_for(test(), timeout=5))


def raw(**fields: Any) -> CustomerDevice:
    """A device as the sharing SDK lists it."""
    device: dict[str, Any] = {
        "id": "bf1", "name": "Люстра", "category": "dj", "local_key": "k1", "sub": False,
        "support_local": True, "function": {"switch_led": {}, "bright_value_v2": {}},
        "status": {"switch_led": True}, "local_strategy": {20: {"status_code": "switch_led"}},
    }  # fmt: skip
    return CustomerDevice(**(device | fields))


@pytest.mark.parametrize(
    ("fields", "linked"),
    [
        ({}, CHANDELIER),
        (
            {"id": "bf2", "name": "Гирлянда", "category": "cz", "local_key": "k2",
             "function": {"switch_1": {}}, "support_local": False, "local_strategy": {}},
            GARLAND,
        ),
        ({"sub": True}, CHANDELIER.model_copy(update={"dp": None})),
        ({"category": "kg", "function": {}, "status": {"switch": False},
          "local_strategy": {"1": {"status_code": "switch"}}},
         CHANDELIER.model_copy(update={"kind": DeviceKind.SWITCH, "switch": "switch", "dp": 1})),
    ],
    ids=["a light", "a plug only the cloud sets", "behind a gateway", "a switch"],
)  # fmt: skip
def test_the_cloud_lists_what_felix_switches_and_how(
    fields: dict[str, Any], linked: LinkedDevice
) -> None:
    assert from_cloud(raw(**fields), linked.room) == linked


@pytest.mark.parametrize(
    ("fields", "why"),
    [
        ({"category": "wkf"}, "category 'wkf' isn't a light, plug or switch"),
        ({"function": {"bright_value": {}}, "status": {}}, "no on/off data point"),
    ],
)
def test_the_cloud_leaves_out_what_felix_cant_switch(fields: dict[str, Any], why: str) -> None:
    assert from_cloud(raw(**fields), None) == why


@dataclass
class FakeCloud:
    listed: list[LinkedDevice] = field(default_factory=lambda: [CHANDELIER, GARLAND])
    fails: bool = False
    hangs: bool = False
    sent: list[tuple[str, str, object]] = field(default_factory=list)

    async def devices(self) -> tuple[list[LinkedDevice], list[str]]:
        if self.fails:
            raise CloudError("token expired")
        return self.listed, []

    async def send(self, device: str, code: str, value: object) -> None:
        if self.hangs:
            await asyncio.Event().wait()
        if self.fails:
            raise CloudError("device is offline")
        self.sent.append((device, code, value))

    async def status(self, device: str) -> dict[str, object]:
        if self.fails:
            raise CloudError("device is offline")
        statuses: dict[str, dict[str, object]] = {
            "bf1": {"switch_led": False},
            "bf2": {"switch_1": True},
        }
        return statuses.get(device, {})


@dataclass
class FakeLan:
    found: dict[str, Found] = field(default_factory=lambda: {"bf1": Found("192.168.1.20", 3.3)})
    fails: bool = False
    listening: bool = False
    asked: int = 0
    sets: list[tuple[str, Found, bool]] = field(default_factory=list)
    dps: dict[str, dict[str, object]] = field(
        default_factory=lambda: {"bf1": {"20": True, "21": "white"}}
    )

    async def listen(self) -> None:
        self.listening = True

    def ask(self) -> None:
        self.asked += 1

    def where(self, device: str) -> Found | None:
        return self.found.get(device)

    def close(self) -> None:
        self.listening = False

    async def set(self, device: LinkedDevice, found: Found, on: bool) -> None:
        if self.fails:
            raise LanError(f"{found.ip}: Network Error: Device Unreachable")
        self.sets.append((device.id, found, on))

    async def status(self, device: LinkedDevice, found: Found) -> dict[str, object]:
        if self.fails:
            raise LanError(f"{found.ip}: Network Error: Device Unreachable")
        return self.dps.get(device.id, {})


@pytest.fixture
def store(tmp_path: Path) -> Store:
    linked = Store(tmp_path / LINKED)
    linked.write(Linked(session=SESSION, devices=(CHANDELIER, GARLAND)))
    return linked


def tuya(
    store: Store, cloud: FakeCloud, lan: FakeLan | None = None, *, use_cloud: bool = True
) -> Tuya:
    return Tuya(store.read(), store, cloud, lan or FakeLan(), use_cloud=use_cloud)


def test_names_rooms_and_keys_come_fresh_from_the_cloud_at_start(store: Store) -> None:
    renamed = CHANDELIER.model_copy(update={"name": "Большая люстра", "local_key": "new"})
    lan = FakeLan()
    driver = tuya(store, FakeCloud(listed=[renamed]), lan)
    devices = run(driver.devices)
    assert devices == [
        Device(id="bf1", name="Большая люстра", room="Гостиная", kind=DeviceKind.LIGHT)
    ]
    assert store.read().devices == (renamed,)
    assert lan.listening


def test_without_the_cloud_the_devices_are_those_linked(
    store: Store, caplog: pytest.LogCaptureFixture
) -> None:
    devices = run(tuya(store, FakeCloud(fails=True)).devices)
    assert [device.name for device in devices] == ["Люстра", "Гирлянда"]
    assert "devices as linked, the cloud didn't answer: token expired" in caplog.text


def test_a_device_on_this_network_is_set_on_it(store: Store) -> None:
    cloud, lan = FakeCloud(), FakeLan()
    run(lambda: tuya(store, cloud, lan).set("bf1", ON))
    assert lan.sets == [("bf1", Found("192.168.1.20", 3.3), True)]
    assert cloud.sent == []


@pytest.mark.parametrize(
    ("device", "lan"),
    [
        ("bf1", FakeLan(fails=True)),
        ("bf1", FakeLan(found={})),
        ("bf2", FakeLan()),
    ],
    ids=["no answer on the LAN", "not heard on it", "only the cloud sets it"],
)
def test_otherwise_the_cloud_sets_it(store: Store, device: str, lan: FakeLan) -> None:
    cloud = FakeCloud()
    run(lambda: tuya(store, cloud, lan).set(device, DeviceState(on=False)))
    switch = {"bf1": "switch_led", "bf2": "switch_1"}[device]
    assert cloud.sent == [(device, switch, False)]


def test_a_device_that_failed_on_the_lan_goes_straight_to_the_cloud_for_a_while(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    cloud, lan = FakeCloud(), FakeLan(fails=True)
    driver = tuya(store, cloud, lan)

    async def set_twice() -> None:
        await driver.set("bf1", ON)
        lan.fails = False
        await driver.set("bf1", ON)
        monkeypatch.setattr("felix_device_tuya.driver.LAN_AGAIN_AFTER", 0)
        await driver.set("bf1", ON)

    run(set_twice)
    assert len(cloud.sent) == 2
    assert lan.sets == [("bf1", Found("192.168.1.20", 3.3), True)]


def test_without_the_cloud_the_lan_is_tried_each_time(store: Store) -> None:
    lan = FakeLan(fails=True)
    driver = tuya(store, FakeCloud(), lan, use_cloud=False)

    async def set_twice() -> None:
        with pytest.raises(DeviceUnreachableError):
            await driver.set("bf1", ON)
        lan.fails = False
        await driver.set("bf1", ON)

    run(set_twice)
    assert lan.sets == [("bf1", Found("192.168.1.20", 3.3), True)]


def test_a_device_not_heard_makes_the_lan_ask_for_devices(store: Store) -> None:
    lan = FakeLan(found={})
    run(lambda: tuya(store, FakeCloud(), lan).set("bf1", ON))
    assert lan.asked == 1


@pytest.mark.parametrize(
    ("cloud", "use_cloud", "why"),
    [
        (FakeCloud(), False, r"^Люстра: 192\.168\.1\.20: Network Error: Device Unreachable$"),
        (FakeCloud(fails=True), True, r"^Люстра: the cloud: device is offline$"),
        (FakeCloud(hangs=True), True, r"^Люстра: the cloud: no answer within 0\.01 s$"),
    ],
    ids=["cloud off", "cloud fails", "cloud hangs"],
)
def test_a_device_neither_way_reaches_is_unreachable(
    store: Store, monkeypatch: pytest.MonkeyPatch, cloud: FakeCloud, use_cloud: bool, why: str
) -> None:
    monkeypatch.setattr("felix_device_tuya.driver.CLOUD_WITHIN", 0.01)
    driver = tuya(store, cloud, FakeLan(fails=True), use_cloud=use_cloud)
    with pytest.raises(DeviceUnreachableError, match=why):
        run(lambda: driver.set("bf1", ON))


def test_a_device_linking_didnt_find_is_unreachable(store: Store) -> None:
    with pytest.raises(DeviceUnreachableError, match="run felix-tuya link again"):
        run(lambda: tuya(store, FakeCloud()).set("bf9", ON))


def test_a_state_without_on_sets_nothing(store: Store) -> None:
    cloud, lan = FakeCloud(), FakeLan()
    run(lambda: tuya(store, cloud, lan).set("bf1", DeviceState()))
    assert (lan.sets, cloud.sent) == ([], [])


@pytest.mark.parametrize(
    ("device", "lan", "state"),
    [
        ("bf1", FakeLan(), DeviceState(on=True)),
        ("bf1", FakeLan(fails=True), DeviceState(on=False)),
        ("bf1", FakeLan(dps={"bf1": {"21": "white"}}), DeviceState(on=False)),
        ("bf2", FakeLan(), DeviceState(on=True)),
    ],
    ids=["on the LAN", "no answer there", "no switch in its answer", "only the cloud has it"],
)
def test_a_state_is_read_as_a_set_is_made(
    store: Store, device: str, lan: FakeLan, state: DeviceState
) -> None:
    assert run(lambda: tuya(store, FakeCloud(), lan).state(device)) == state


@pytest.mark.parametrize(
    ("cloud", "use_cloud", "why"),
    [
        (FakeCloud(), False, r"^Люстра: 192\.168\.1\.20: Network Error: Device Unreachable$"),
        (FakeCloud(fails=True), True, r"^Гирлянда: the cloud: device is offline$"),
    ],
    ids=["cloud off", "cloud fails"],
)
def test_a_state_neither_way_reads_is_unreachable(
    store: Store, cloud: FakeCloud, use_cloud: bool, why: str
) -> None:
    device = "bf1" if not use_cloud else "bf2"
    driver = tuya(store, cloud, FakeLan(fails=True), use_cloud=use_cloud)
    with pytest.raises(DeviceUnreachableError, match=why):
        run(lambda: driver.state(device))


@pytest.mark.parametrize(
    ("response", "read"),
    [
        (
            {"success": True, "result": [{"online": True, "status": [
                {"code": "switch_led", "value": True}, {"code": "work_mode", "value": "white"}
            ]}]},
            {"switch_led": True, "work_mode": "white"},
        ),
        ({"success": True, "result": [{"online": False, "status": []}]}, "offline"),
        ({"success": False, "msg": "permission deny"}, "refused the request"),
        ({"success": True, "result": []}, "a status not as expected"),
    ],
    ids=["online", "offline", "refused", "no such device"],
)  # fmt: skip
def test_the_cloud_reads_a_status_as_the_device_last_reported_it(
    monkeypatch: pytest.MonkeyPatch, response: dict[str, Any], read: dict[str, object] | str
) -> None:
    class Api:
        def get(self, path: str, params: dict[str, str]) -> dict[str, Any]:
            assert (path, params) == ("/v1.0/m/life/ha/devices/detail", {"devIds": "bf1"})
            return response

    class Manager:
        def __init__(self, *_: object) -> None:
            self.customer_api = Api()

    monkeypatch.setattr("felix_device_tuya.cloud.Manager", Manager)
    cloud = Cloud(SESSION, on_token=lambda _: None)
    if isinstance(read, str):
        with pytest.raises(CloudError, match=read):
            run(lambda: cloud.status("bf1"))
    else:
        assert run(lambda: cloud.status("bf1")) == read


def test_linked_keys_are_readable_by_this_user_only(store: Store) -> None:
    store.change(lambda linked: linked.with_token({"t": 2}))
    assert store.read().session.token == {"t": 2}
    assert store.path.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize(
    ("content", "why"),
    [(None, "not linked yet: run felix-tuya link"), ("{}", "is broken: run felix-tuya link again")],
)
def test_a_missing_or_broken_link_says_to_link(
    tmp_path: Path, content: str | None, why: str
) -> None:
    if content is not None:
        (tmp_path / LINKED).write_text(content)
    with pytest.raises(NotLinkedError, match=why):
        Store(tmp_path / LINKED).read()


def test_the_driver_starts_from_what_linking_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    with pytest.raises(NotLinkedError):
        device_driver(TuyaConfig())
    Store(tmp_path / "felix" / "tuya" / LINKED).write(Linked(session=SESSION, devices=()))
    assert isinstance(device_driver(TuyaConfig()), DeviceDriver)


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


def broadcast(device: str, ip: str, version: str) -> bytes:
    """As a device on protocol 3.5 says where it is."""
    body = json.dumps({"gwId": device, "ip": ip, "version": version}).encode()
    message = tinytuya.TuyaMessage(0, 0x13, None, body, 0, True, tinytuya.PREFIX_6699_VALUE, True)
    packet: bytes = tinytuya.pack_message(message, hmac_key=tinytuya.udpkey)
    return packet


def test_devices_are_found_by_their_broadcasts() -> None:
    port = free_port()

    async def hear() -> Found | None:
        lan = Lan(ports=(port,), broadcast="127.0.0.1")
        await lan.listen()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as device:
            device.sendto(b"noise", ("127.0.0.1", port))
            device.sendto(broadcast("bf1", "192.168.1.20", "3.5"), ("127.0.0.1", port))
        for _ in range(100):
            if found := lan.where("bf1"):
                break
            await asyncio.sleep(0.01)
        lan.close()
        return found

    assert run(hear) == Found("192.168.1.20", 3.5)


def test_a_device_that_doesnt_answer_on_the_lan_fails_there() -> None:
    with pytest.raises(LanError, match=r"^127\.0\.0\.1: "):
        run(lambda: Lan().set(CHANDELIER, Found("127.0.0.1", 3.3), True))
    with pytest.raises(LanError, match=r"^127\.0\.0\.1: "):
        run(lambda: Lan().status(CHANDELIER, Found("127.0.0.1", 3.3)))


class Login:
    """Tuya's QR login: scanned at the second poll."""

    def __init__(self, *, refuses: bool = False) -> None:
        self.refuses = refuses
        self.polls = 0

    def qr_code(self, client_id: str, schema: str, user_code: str) -> dict[str, Any]:
        assert (client_id, schema, user_code) == ("HA_3y9q4ak7g4ephrvke", "haauthorize", "ab12cd")
        if self.refuses:
            return {"success": False, "msg": "user code is invalid"}
        return {"success": True, "result": {"qrcode": "qr-token"}}

    def login_result(
        self, token: str, client_id: str, user_code: str
    ) -> tuple[bool, dict[str, Any]]:
        assert (token, client_id, user_code) == ("qr-token", "HA_3y9q4ak7g4ephrvke", "ab12cd")
        self.polls += 1
        if self.polls < 2:
            return False, {"success": False}
        info = {"t": 1, "uid": "u", "expire_time": 7200, "access_token": "a", "refresh_token": "r"}
        return True, info | {"terminal_id": "t", "endpoint": "https://x", "username": "me"}


def linking(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, login: Login) -> tuple[int, Store]:
    monkeypatch.setattr(link, "LoginControl", lambda: login)
    monkeypatch.setattr(link, "Cloud", lambda *_, **__: FakeCloud())
    monkeypatch.setattr(link, "Lan", FakeLan)
    monkeypatch.setattr(link, "POLL_EVERY", 0)
    monkeypatch.setattr(link, "LISTEN_FOR", 0)
    store = Store(tmp_path / LINKED)
    return asyncio.run(link.link(store, lambda _: " ab12cd\n")), store


def test_linking_keeps_the_session_and_lists_the_devices(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, store = linking(monkeypatch, tmp_path, Login())
    assert code == 0
    linked = store.read()
    assert linked.session.token == {
        "t": 1, "uid": "u", "expire_time": 7200, "access_token": "a", "refresh_token": "r"
    }  # fmt: skip
    assert linked.devices == (CHANDELIER, GARLAND)
    out = capsys.readouterr().out
    assert out.startswith("Scan this in Smart Life:\n")
    assert out.endswith(
        "Linked 2 devices, 1 found on this network:\n"
        "  Люстра    Гостиная  light\n"
        "  Гирлянда  Гостиная  plug\n"
        "To switch them by voice, add [plugins.tuya] to node.toml and restart felix-node.\n"
    )


def test_a_refused_user_code_links_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, store = linking(monkeypatch, tmp_path, Login(refuses=True))
    assert code == 1
    assert not store.path.exists()
    assert capsys.readouterr().err == "Tuya refused the user code: user code is invalid\n"
