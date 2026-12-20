import asyncio
from collections.abc import Awaitable, Callable

import pytest
from pydantic import BaseModel

from felix_protocol import SetupForm, SetupWait
from felix_sdk import Plugin, Setup, SetupDone, SetupError, SetupField, SetupValue
from felix_sdk.testing import FakeSetup

CODE = SetupField(name="code", label="User code")


class Linking(BaseModel):
    cloud: bool = True


def run[T](test: Callable[[], Awaitable[T]]) -> T:
    return asyncio.run(asyncio.wait_for(test(), timeout=5))


def linking() -> Plugin:
    plugin = Plugin("tuya", config=Linking)

    @plugin.setup
    async def link(setup: Setup, config: Linking) -> SetupDone:
        answer = await setup.form(CODE, values=(SetupValue(label="App", value="Felix"),))
        if answer["code"] == "bad":
            raise SetupError("Tuya refused the user code")
        token = await setup.wait(
            "Scan this in Smart Life", asyncio.sleep(0, "t"), qr="qr", within=1
        )
        return SetupDone(text=f"Linked with {token}, cloud {config.cloud}")

    @plugin.setup_status
    def status(config: Linking) -> str | None:
        return "9 devices" if config.cloud else None

    return plugin


def test_a_flow_runs_with_its_settings_and_shows_each_step() -> None:
    flow = linking().setup_flow
    assert flow is not None
    setup = FakeSetup(answers=[{"code": " ab12cd "}])
    done = run(lambda: flow.configured(Linking(cloud=False)).run(setup))
    assert done == SetupDone(text="Linked with t, cloud False")
    assert setup.steps == [
        SetupForm(fields=(CODE,), values=(SetupValue(label="App", value="Felix"),)),
        SetupWait(text="Scan this in Smart Life", qr="qr", within=1),
    ]


def test_a_flow_fails_with_a_sentence_for_the_person() -> None:
    flow = linking().setup_flow
    assert flow is not None
    with pytest.raises(SetupError, match="Tuya refused the user code"):
        run(lambda: flow.configured(Linking()).run(FakeSetup(answers=[{"code": "bad"}])))


def test_a_status_reads_the_settings() -> None:
    flow = linking().setup_flow
    assert flow is not None
    assert flow.configured(Linking()).status() == "9 devices"
    assert flow.configured(Linking(cloud=False)).status() is None


def test_a_wait_past_its_time_raises_timeout() -> None:
    async def never() -> None:
        await asyncio.Event().wait()

    with pytest.raises(TimeoutError):
        run(lambda: FakeSetup().wait("Scan", never(), within=0.01))


def test_a_fake_login_comes_back_with_the_next_answer() -> None:
    setup = FakeSetup(answers=[{"code": "c0de"}])
    link = f"https://accounts.example/authorize?redirect_uri={setup.redirect_uri}"
    assert run(lambda: setup.login(link, within=60)) == {"code": "c0de"}
    assert setup.steps == [
        SetupWait(text="Log in and allow Felix", link=link, within=60, login=True)
    ]


def test_a_plugin_without_a_flow_has_none() -> None:
    assert Plugin("clock").setup_flow is None


async def plain(_setup: Setup) -> SetupDone:
    return SetupDone(text="Done")


def test_a_flow_without_a_status_lists_none() -> None:
    plugin = Plugin("spotify")
    plugin.setup(plain)
    assert plugin.setup_flow is not None
    assert plugin.setup_flow.status() is None


def sync(_setup: Setup) -> SetupDone:
    return SetupDone(text="Done")


async def without_setup() -> SetupDone:
    return SetupDone(text="Done")


async def asks_a_string(_setup: Setup, code: str) -> SetupDone:
    return SetupDone(text=code)


async def returns_nothing(_setup: Setup) -> None:
    return None


@pytest.mark.parametrize(
    ("handler", "why"),
    [
        (sync, "must be an async def"),
        (without_setup, "must take a Setup"),
        (asks_a_string, "'code' must be the Setup or the plugin's config"),
        (returns_nothing, "must return SetupDone"),
    ],
)
def test_a_malformed_flow_is_refused(handler: Callable[..., object], why: str) -> None:
    with pytest.raises(TypeError, match=why):
        Plugin("tuya").setup(handler)  # type: ignore[type-var]


def test_a_plugin_has_one_flow_and_its_status_comes_after_it() -> None:
    plugin = Plugin("tuya")
    with pytest.raises(ValueError, match="register the setup flow before its status"):
        plugin.setup_status(lambda: None)
    plugin.setup(plain)
    with pytest.raises(ValueError, match="already has a setup flow"):
        plugin.setup(plain)


async def async_status() -> str:
    return "9 devices"


def test_a_status_is_read_at_once() -> None:
    plugin = Plugin("tuya")
    plugin.setup(plain)
    with pytest.raises(TypeError, match="must be a plain def"):
        plugin.setup_status(async_status)  # type: ignore[type-var]
