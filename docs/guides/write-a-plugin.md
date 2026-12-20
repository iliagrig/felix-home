# Write a plugin

A plugin is a Python package that exposes a `Plugin` through the `felix.plugins` entry point. The smallest complete one is [clock](../../plugins/skill/clock/).

## Layout

```
plugins/skill/clock/
├── pyproject.toml
├── src/felix_skill_clock/
│   └── __init__.py          # the plugin and its commands
└── tests/
```

Folder and package names follow the [naming rules](../architecture/repository.md#naming).

## Register

```toml
[project.entry-points."felix.plugins"]
clock = "felix_skill_clock:plugin"
```

The entry point's name is the plugin's name.

## Commands

```python
plugin = Plugin("clock")


@plugin.command(examples=["what time is it", "what's the time"])
async def now() -> CurrentTime:
    """Tell the current time."""
    return CurrentTime(time=datetime.now(UTC))
```

- The command's name is `<plugin>.<function>`: `clock.now`.
- Parameters are picked by type, so ask only for what you use: a `Context` parameter gets the caller and the home's time zone, the plugin's config model its [settings](#settings), any other pydantic model the arguments.
- Return a pydantic model, one of several (`-> TimersLeft | NoTimers`), or `None`. Callers get it as JSON.
- The docstring describes the command. `examples` are a few English phrases; Felix matches other wordings and languages [by meaning](../architecture/intents.md). An argument of a type [intents](../architecture/intents.md#arguments) lists, such as `timedelta`, is read from the phrase; a command that requires another type isn't matched.
- Raise `CommandError(code, message)` for an expected failure. Callers get the code, the log gets the message.

## Replies

Plugins write no words. Return a reply kind such as `CurrentTime` when one fits, and Felix says it in the user's language; for any other result it says "Done." How: [dialog](../architecture/dialog.md).

## Later

A command can leave a reply for later, such as a timer's end. Felix says it on the node that asked, in the turn's language, even after a restart:

```python
ending = TimerElapsed(duration=timer.duration)
await ctx.jobs.schedule(datetime.now(UTC) + timer.duration, announce=ending)
```

Or a handler to run then, whose reply Felix says. A repeating alarm sets its next ring there; neither phrases nor the agent can call it:

```python
@plugin.job
async def ring(alarm: Ring, ctx: Context) -> AlarmRinging: ...


await ctx.jobs.schedule(at, run=ring, args=alarm)
```

`ctx.jobs.scheduled()` lists the plugin's jobs from that node, soonest first; `ctx.jobs.cancel(job)` cancels one. How: [jobs](../architecture/jobs.md).

## Settings

```python
class WeatherConfig(BaseModel):
    city: str
    api_key: SecretStr = secret("OPENWEATHER_API_KEY")


plugin = Plugin("weather", config=WeatherConfig)
```

Users set them under `[plugins.weather]` in the [config file](../architecture/config.md). A `secret()` comes only from the named environment variable or `.env`, never from the file; without it, the plugin is off and Felix warns.

## Providers

A plugin can also provide a capability the hub or a node needs, such as embeddings for [intents](../architecture/intents.md), a [language detector](../architecture/dialog.md#language-detector), an [LLM](../architecture/agent.md#api) for the agent, or voice activity detection, speech to text and text to speech for [voice](../architecture/voice.md#api). Annotate a factory with the port it returns:

```python
@plugin.provider
def embedder() -> Embedder:
    return FastEmbedder()
```

The hub calls the factory only if it picks this plugin, so load models there, not at import. A factory can ask for the plugin's settings, like a command.

A `DeviceDriver` reaches devices of one vendor: it lists them with their `features`, sets a `DeviceState` and reads it. It runs on the role whose config file has its table, `[plugins.<name>]`, beside every other driver ([devices](../architecture/devices.md#api)). Keys from linking an account go in `state_dir("<name>")`, readable by its user only.

A `MusicService` plays music on the speaker it keeps for each node, on the hub: one runs, as `[providers] music_service` picks. Commands reach it through `ctx.music`, bound to the caller's node; it raises `MusicError` with why, and lowers a node's speaker while Felix listens and talks there ([music](../architecture/music.md#api)).

## Setup

A plugin that needs a person once, to link an account or pick a speaker, declares a flow. `felix setup <plugin>` walks them through it on the role that runs the plugin, and so will the dashboard:

```python
@plugin.setup
async def link(setup: Setup) -> SetupDone:
    answer = await setup.form(SetupField(name="code", label="User code", hint="Smart Life → Me"))
    scanned = login(answer["code"])
    session = await setup.wait("Scan this in Smart Life", scanned, qr=qr, within=300)
    ...
    return SetupDone(text="Linked 9 devices")


@plugin.setup_status
def status() -> str | None:
    return f"{len(devices)} devices" if linked() else None
```

A login in the browser is `await setup.login(authorize_url)`: the query it came back to `setup.redirect_uri` with. Raise `SetupError("…")` with a sentence for the person when it fails. Keep what it yields in `state_dir("<name>")`; once it's done, the role starts the plugin's driver or music service anew. How: [setup](../architecture/setup.md).

## Test

Handlers stay plain functions, so call them directly. `FakeContext` from `felix_sdk.testing` stands in for the hub; its `jobs` keep what a command schedules, and its `music` plays one speaker. `FakeSetup` answers a setup flow's forms and logins and keeps its steps.

```python
def test_now_is_aware() -> None:
    assert asyncio.run(now()).time.tzinfo is not None
```

## Try

```sh
uv sync
uv run felix chat
```

In this repo, also add the package to import-linter in `pyproject.toml`; `tests/repo/` fails until you do.
