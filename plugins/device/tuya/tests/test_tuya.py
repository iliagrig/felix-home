import asyncio
import json
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
import tinytuya
from tuya_sharing import CustomerDevice, DeviceFunction

from felix_device_tuya import TuyaConfig, device_driver, light, link, plugin
from felix_device_tuya.cloud import Cloud, CloudError, from_cloud
from felix_device_tuya.driver import Tuya
from felix_device_tuya.lan import Found, Lan, LanError
from felix_device_tuya.linked import (
    LINKED,
    Linked,
    LinkedDevice,
    NotLinkedError,
    Point,
    Session,
    Store,
)
from felix_protocol import SetupForm, SetupWait
from felix_sdk import (
    Colour,
    Device,
    DeviceDriver,
    DeviceKind,
    DeviceState,
    DeviceUnreachableError,
    Feature,
    SetupDone,
    SetupError,
)
from felix_sdk.testing import FakeSetup

SESSION = Session(user_code="ab12cd", terminal_id="t", endpoint="https://x", token={"t": 1})
BULB = {
    "mode": Point(code="work_mode", dp=21),
    "brightness": Point(code="bright_value_v2", dp=22, low=10, high=1000),
    "white": Point(code="temp_value_v2", dp=23, low=0, high=1000),
    "colour": Point(code="colour_data_v2", dp=24, low=0, high=1000),
}
CLOUD_ONLY = {role: point.model_copy(update={"dp": None}) for role, point in BULB.items()}
CHANDELIER = LinkedDevice(
    id="bf1", name="Люстра", room="Гостиная", kind=DeviceKind.LIGHT, local_key="k1",
    switch="switch_led", dp=20, **BULB,
)  # fmt: skip
GARLAND = LinkedDevice(
    id="bf2", name="Гирлянда", room="Гостиная", kind=DeviceKind.PLUG, local_key="k2",
    switch="switch_1", dp=None,
)  # fmt: skip
ON = DeviceState(on=True)


def run[T](test: Callable[[], Awaitable[T]]) -> T:
    return asyncio.run(asyncio.wait_for(test(), timeout=5))


def function(code: str, values: str = "{}") -> DeviceFunction:
    return DeviceFunction(code=code, type="", values=values, desc="", name=code)


RANGE = '{"min":10,"max":1000,"scale":0,"step":1}'
COLOUR = '{"h":{"min":0,"max":360},"s":{"min":0,"max":1000},"v":{"min":0,"max":1000}}'
LIGHT_FUNCTIONS = {
    "switch_led": function("switch_led"),
    "work_mode": function("work_mode", '{"range":["white","colour","scene","music"]}'),
    "bright_value_v2": function("bright_value_v2", RANGE),
    "temp_value_v2": function("temp_value_v2", '{"min":0,"max":1000}'),
    "colour_data_v2": function("colour_data_v2", COLOUR),
}


def raw(**fields: Any) -> CustomerDevice:
    """A device as the sharing SDK lists it."""
    device: dict[str, Any] = {
        "id": "bf1", "name": "Люстра", "category": "dj", "local_key": "k1", "sub": False,
        "support_local": True, "function": LIGHT_FUNCTIONS, "status": {"switch_led": True},
        "local_strategy": {
            dp: {"status_code": code}
            for dp, code in [(20, "switch_led"), (21, "work_mode"), (22, "bright_value_v2"),
                             (23, "temp_value_v2"), (24, "colour_data_v2")]
        },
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
        ({"sub": True}, CHANDELIER.model_copy(update={"dp": None, **CLOUD_ONLY})),
        ({"category": "kg", "function": {}, "status": {"switch": False},
          "local_strategy": {"1": {"status_code": "switch"}}},
         CHANDELIER.model_copy(update={
             "kind": DeviceKind.SWITCH, "switch": "switch", "dp": 1, **dict.fromkeys(BULB)
         })),
        ({"category": "dd", "function": {
            "switch_led": function("switch_led"), "bright_value": function("bright_value", RANGE),
            "colour_data": function("colour_data", COLOUR), "temp_value": function("temp_value"),
         }},
         CHANDELIER.model_copy(update={
             "mode": None, "white": Point(code="temp_value", dp=None),
             "brightness": Point(code="bright_value", dp=None, low=10, high=1000),
             "colour": Point(code="colour_data", dp=None, high=1000),
         })),
    ],
    ids=["a light", "a plug only the cloud sets", "behind a gateway", "a switch", "a strip"],
)  # fmt: skip
def test_the_cloud_lists_what_felix_switches_and_how(
    fields: dict[str, Any], linked: LinkedDevice
) -> None:
    assert from_cloud(raw(**fields), linked.room) == linked


@pytest.mark.parametrize(
    ("fields", "why"),
    [
        ({"category": "wkf"}, "category 'wkf' isn't a light, plug or switch"),
        (
            {"function": {"bright_value": function("bright_value")}, "status": {}},
            "no on/off data point",
        ),
    ],
)
def test_the_cloud_leaves_out_what_felix_cant_switch(fields: dict[str, Any], why: str) -> None:
    assert from_cloud(raw(**fields), None) == why


@dataclass
class FakeCloud:
    listed: list[LinkedDevice] = field(default_factory=lambda: [CHANDELIER, GARLAND])
    left_out: list[tuple[str, str]] = field(default_factory=list)
    fails: bool = False
    hangs: bool = False
    sent: list[tuple[str, dict[str, object]]] = field(default_factory=list)

    async def devices(self) -> tuple[list[LinkedDevice], list[tuple[str, str]]]:
        if self.fails:
            raise CloudError("token expired")
        return self.listed, self.left_out

    async def send(self, device: str, values: dict[str, object]) -> None:
        if self.hangs:
            await asyncio.Event().wait()
        if self.fails:
            raise CloudError("device is offline")
        self.sent.append((device, values))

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
    sets: list[tuple[str, Found, dict[int, object]]] = field(default_factory=list)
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

    async def set(self, device: LinkedDevice, found: Found, dps: dict[int, object]) -> None:
        if self.fails:
            raise LanError(f"{found.ip}: Network Error: Device Unreachable")
        self.sets.append((device.id, found, dps))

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
        Device(
            id="bf1",
            name="Большая люстра",
            room="Гостиная",
            kind=DeviceKind.LIGHT,
            features=frozenset(Feature),
        )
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
    assert lan.sets == [("bf1", Found("192.168.1.20", 3.3), {20: True})]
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
    assert cloud.sent == [(device, {switch: False})]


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
    assert lan.sets == [("bf1", Found("192.168.1.20", 3.3), {20: True})]


def test_without_the_cloud_the_lan_is_tried_each_time(store: Store) -> None:
    lan = FakeLan(fails=True)
    driver = tuya(store, FakeCloud(), lan, use_cloud=False)

    async def set_twice() -> None:
        with pytest.raises(DeviceUnreachableError):
            await driver.set("bf1", ON)
        lan.fails = False
        await driver.set("bf1", ON)

    run(set_twice)
    assert lan.sets == [("bf1", Found("192.168.1.20", 3.3), {20: True})]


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
    with pytest.raises(DeviceUnreachableError, match="run felix setup tuya again"):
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


BLUE_AT_HALF = DeviceState(on=True, brightness=0.5, colour=Colour(hue=240))
WHITE_AT_60 = DeviceState(on=True, brightness=0.6, white=0.3)


@pytest.mark.parametrize(
    ("state", "lan", "cloud"),
    [
        (
            BLUE_AT_HALF,
            {20: True, 24: "00f003e801f4", 21: "colour"},
            {"switch_led": True, "colour_data_v2": '{"h": 240, "s": 1000, "v": 500}',
             "work_mode": "colour"},
        ),
        (
            WHITE_AT_60,
            {20: True, 23: 300, 21: "white", 22: 600},
            {"switch_led": True, "temp_value_v2": 300, "work_mode": "white",
             "bright_value_v2": 600},
        ),
        (DeviceState(brightness=0.01), {22: 10}, {"bright_value_v2": 10}),
    ],
    ids=["a colour, its value the brightness", "a white", "within the range"],
)  # fmt: skip
def test_a_light_is_set_in_one_message(
    state: DeviceState, lan: dict[int, object], cloud: dict[str, object]
) -> None:
    values = light.commands(CHANDELIER, state)
    assert (light.on_lan(values), light.in_cloud(values)) == (lan, cloud)


@pytest.mark.parametrize(
    ("values", "state"),
    [
        (
            light.from_lan(CHANDELIER, {"20": True, "21": "colour", "24": "00f003e801f4"}),
            BLUE_AT_HALF,
        ),
        (
            {"switch_led": True, "work_mode": "colour",
             "colour_data_v2": '{"h":240,"s":1000,"v":500}'},
            BLUE_AT_HALF,
        ),
        (
            {"switch_led": True, "work_mode": "white", "bright_value_v2": 600,
             "temp_value_v2": 300},
            WHITE_AT_60,
        ),
        ({"switch_led": False, "work_mode": "scene", "bright_value_v2": 10}, DeviceState(
            on=False, brightness=0.01)),
    ],
    ids=["a colour on the LAN", "a colour in the cloud", "a white", "a scene"],
)  # fmt: skip
def test_a_lights_state_is_read_as_it_shows(values: dict[str, object], state: DeviceState) -> None:
    assert light.state(CHANDELIER, values) == state


def test_a_point_the_lan_hasnt_goes_through_the_cloud_without_failing_the_lan(
    store: Store,
) -> None:
    strip = CHANDELIER.model_copy(update=CLOUD_ONLY)
    cloud, lan = FakeCloud(listed=[strip]), FakeLan()
    driver = tuya(store, cloud, lan)

    async def set_twice() -> None:
        await driver.devices()
        await driver.set("bf1", BLUE_AT_HALF)
        await driver.set("bf1", DeviceState(on=False))

    run(set_twice)
    assert [values for _, values in cloud.sent] == [
        light.in_cloud(light.commands(strip, BLUE_AT_HALF))
    ]
    assert lan.sets == [("bf1", Found("192.168.1.20", 3.3), {20: False})]


def test_linked_keys_are_readable_by_this_user_only(store: Store) -> None:
    store.change(lambda linked: linked.with_token({"t": 2}))
    assert store.read().session.token == {"t": 2}
    assert store.path.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize(
    ("content", "why"),
    [
        (None, "not linked yet: run felix setup tuya"),
        ("{}", "is broken: run felix setup tuya again"),
    ],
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


async def heard(device: str, ip: str, *, asking: Lan | None = None) -> Found | None:
    """Where a Lan listening on a port of its own finds `device` broadcasting from `ip`, as
    `asking`, another Lan, sees it."""
    port = free_port()
    lan = Lan(ports=(port,), broadcast="127.0.0.1")
    await lan.listen()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
        sender.sendto(b"noise", ("127.0.0.1", port))
        sender.sendto(broadcast(device, ip, "3.5"), ("127.0.0.1", port))
    found = None
    for _ in range(100):
        if found := (asking or lan).where(device):
            break
        await asyncio.sleep(0.01)
    lan.close()
    return found


def test_devices_are_found_by_their_broadcasts() -> None:
    assert run(lambda: heard("bf1", "192.168.1.20")) == Found("192.168.1.20", 3.5)


def test_a_lan_knows_what_another_in_the_process_heard() -> None:
    assert run(lambda: heard("bf9", "192.168.1.29", asking=Lan(ports=()))) == Found(
        "192.168.1.29", 3.5
    )


def test_a_device_that_doesnt_answer_on_the_lan_fails_there() -> None:
    with pytest.raises(LanError, match=r"^127\.0\.0\.1: "):
        run(lambda: Lan().set(CHANDELIER, Found("127.0.0.1", 3.3), {20: True}))
    with pytest.raises(LanError, match=r"^127\.0\.0\.1: "):
        run(lambda: Lan().status(CHANDELIER, Found("127.0.0.1", 3.3)))


class Login:
    """Tuya's QR login: scanned at the second poll, if at all."""

    def __init__(self, *, refuses: bool = False, scans: bool = True) -> None:
        self.refuses = refuses
        self.scans = scans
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
        if self.polls < 2 or not self.scans:
            return False, {"success": False}
        info = {"t": 1, "uid": "u", "expire_time": 7200, "access_token": "a", "refresh_token": "r"}
        return True, info | {"terminal_id": "t", "endpoint": "https://x", "username": "me"}


def linking(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, login: Login, cloud: FakeCloud | None = None
) -> tuple[FakeSetup, Callable[[], Awaitable[SetupDone]]]:
    """Tuya's flow with the user code ` ab12cd `, and its steps."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr(link, "LoginControl", lambda: login)
    monkeypatch.setattr(link, "Cloud", lambda *_, **__: cloud or FakeCloud())
    monkeypatch.setattr(link, "Lan", FakeLan)
    monkeypatch.setattr(link, "POLL_EVERY", 0)
    monkeypatch.setattr(link, "LISTEN_FOR", 0)
    setup = FakeSetup(answers=[{"code": " ab12cd "}])
    flow = plugin.setup_flow
    assert flow is not None
    return setup, lambda: flow.run(setup)


def test_linking_keeps_the_session_and_lists_the_devices(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    heater = ("Обогреватель", "category 'wkf' isn't a light, plug or switch")
    setup, flow = linking(monkeypatch, tmp_path, Login(), FakeCloud(left_out=[heater]))
    assert run(flow) == SetupDone(
        text="Linked 2 devices, 1 found on the home network",
        table=(
            ("Люстра", "Гостиная", "light"),
            ("Гирлянда", "Гостиная", "plug"),
            ("Обогреватель", "", "left out: category 'wkf' isn't a light, plug or switch"),
        ),
    )
    assert setup.steps == [
        SetupForm(fields=(link.USER_CODE,)),
        SetupWait(
            text="Scan this in Smart Life", qr="tuyaSmart--qrLogin?token=qr-token", within=300
        ),
        SetupWait(text="Looking for the devices on the home network"),
    ]
    linked = Store(tmp_path / "felix" / "tuya" / LINKED).read()
    assert linked.session.token == {
        "t": 1, "uid": "u", "expire_time": 7200, "access_token": "a", "refresh_token": "r"
    }  # fmt: skip
    assert linked.devices == (CHANDELIER, GARLAND)
    assert plugin.setup_flow is not None
    assert plugin.setup_flow.status() == "2 devices"


@pytest.mark.parametrize(
    ("login", "cloud", "why"),
    [
        (Login(refuses=True), FakeCloud(), "Tuya refused the user code: user code is invalid"),
        (Login(scans=False), FakeCloud(), "Nobody scanned the QR in time: start again"),
        (Login(), FakeCloud(fails=True), "Linked, but the cloud didn't list the devices: token"),
    ],
)
def test_a_link_that_fails_says_why_and_keeps_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, login: Login, cloud: FakeCloud, why: str
) -> None:
    monkeypatch.setattr(link, "SCAN_WITHIN", 0.05)
    _, flow = linking(monkeypatch, tmp_path, login, cloud)
    with pytest.raises(SetupError, match=f"^{why}"):
        run(flow)
    assert plugin.setup_flow is not None
    assert plugin.setup_flow.status() is None
