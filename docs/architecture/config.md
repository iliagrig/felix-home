# Config

One file per role holds every setting of that role and its plugins, checked against one schema at startup; secrets stay in the environment. Decided in [0009](../adr/0009-config-as-typed-schema.md).

## Goal

```toml
# ~/.config/felix/hub.toml
#:schema ./schema.json
version = 1

[hub]
language = "ru"             # when a turn's language is unknown
timezone = "Europe/Vienna"  # home; a VPS clock runs in UTC

[plugins.fastembed]
threshold = 0.8
```

```
$ uv run felix chat
> what time is it
Сейчас 14:05.

$ uv run felix chat   # with "lanuage" in the file
felix: ~/.config/felix/hub.toml: hub.lanuage: unknown setting
```

## Flow

```mermaid
flowchart LR
    F["hub.toml"] --> L{validate}
    E["environment and .env<br/>secrets only"] --> L
    H["hub model"] --> S["one schema"]
    P["each plugin's model"] --> S
    S --> L
    S --> J["JSON Schema<br/>for editors"]
    L -->|valid| C["typed settings<br/>for the hub and each plugin"]
    L -->|invalid| X["stop: file, setting, reason"]
```

## API

A plugin declares its settings as a pydantic model; a command or provider factory asks for them by type, as it asks for `Context`:

```python
class WeatherConfig(BaseModel):
    city: str
    api_key: SecretStr = secret("OPENWEATHER_API_KEY")


plugin = Plugin("weather", config=WeatherConfig)


@plugin.command(examples=["what's the weather"])
async def now(config: WeatherConfig) -> Weather: ...
```

The hub's file has one table per part:

| Table | Holds |
|---|---|
| `version` | The schema version, 1 |
| `[hub]` | `language`; `timezone`, which commands get as `ctx.zone`; `listen` and `url`: where nodes connect and what `felix invite` tells them ([node](node.md#config)); a login in the browser comes back through `url` ([setup](setup.md#a-login-in-the-browser)), and the dashboard opens there ([dashboard](dashboard.md#api)) |
| `[providers]` | Providers per port in order of preference, e.g. `embedder = ["fastembed"]`, `language_detector = ["lingua"]`, `language_model = ["anthropic"]` ([0008](../adr/0008-providers-with-fallbacks.md)) |
| `[plugins.<name>]` | That plugin's settings, plus `enabled = false` to turn it off |

The node's file has `[node]`, `[voice]` and its plugins: [node](node.md#config). Joined nodes and tokens are state, not config: [joining](node.md#joining).

The CLI:

```sh
felix --config path/to/hub.toml chat
felix config check            # validate and exit
felix config schema > schema.json
```

## Decisions

| Question | Options | Choice, and why |
|---|---|---|
| File format | TOML · YAML · JSON | TOML: Python reads it with no dependency, types are explicit, comments are allowed. Taplo-based editors autocomplete it from `#:schema`. YAML is familiar from Home Assistant, but needs a library and guesses types: `no` becomes `false` |
| Secrets | `${VAR}` in the file · the plugin names the variable · `FELIX_<PLUGIN>_<FIELD>` | The plugin names it with `secret("OPENAI_API_KEY")`: standard names work as they are, and a secret in the file is an error, so the file can be shared |
| `.env` | None · python-dotenv · pydantic-settings | python-dotenv (BSD-3-Clause): read from the working directory without touching the process environment; the environment wins |
| File location | Working directory · XDG · flag | `--config`, else `$XDG_CONFIG_HOME/felix/hub.toml`, the node's `node.toml` ([node](node.md#config)). No file: defaults |
| Unknown settings | Ignore · error | Error: a typo must not fall back to a default silently |
| Which plugins run | Listed in config · every installed one | Every installed one; `enabled = false` turns one off ([0002](../adr/0002-microkernel.md)). A [device driver](devices.md) runs only where its table is: on two roles it would reach the same devices twice |
| A plugin's required setting missing | Skip the plugin · stop | Stop and name the setting, as 0009 says |
| A plugin's key missing from the environment | Stop · the plugin is off, with a warning | Off, with a warning: keys differ per machine, and Felix starts with what it has. What can't run without the plugin stops and names the key |
| How code gets settings | A global object · asked for by type | By type: a handler sees only its plugin's settings, and tests pass them directly |
| The home's zone for a command | A plugin setting · kinds the hub completes · `ctx.zone` | `ctx.zone`, from `hub.timezone`: one setting for all; the clock's «сегодня» and alarms' «в 7 утра» are the home's |
| Provider choice | Config only · the one installed unless config lists | The one installed; with several, `[providers]` picks |
| Version | None · required · default 1 | Default 1: a newer version than the hub knows stops startup |

## Checklist

| Concern | Answer |
|---|---|
| Languages: what the user says and hears | `hub.language` is the fallback for a turn. Config messages are in English, for the admin |
| Time: zones, daylight saving | `hub.timezone` is an IANA name, checked at startup; default: the system's, as `TZ` or `/etc/localtime` names it. A cloud hub needs it: its container runs in UTC |
| Errors: what the user hears, what the logs get | Startup stops with `file: setting: reason` and exit code 1, no traceback. A missing key warns: `felix: warning: weather is off: set OPENWEATHER_API_KEY in the environment or .env` |
| Offline: what works without internet | Everything: the file and `.env` are local |
| Users: who asked, what they may do | One config per hub. Per-user settings come with users |
| Security: untrusted input, secrets | Secrets only in the environment or `.env`, which git ignores. `SecretStr` hides them in logs and reprs |
| Latency: how long, against which budget | Read once at startup |
| Config: what is configurable | This doc |
| Tests: how we check it, evals included | The loader on sample files: valid, typo, missing setting, secret in the file, missing key, unknown plugin, newer version. End to end: language and timezone from a file |
| Plugin authors: what they have to write | Optionally a pydantic model, `config=` on the plugin, and a parameter of that type |

## Out of scope

- Editing from the [dashboard](dashboard.md#slices): slice 5, the config moving into the hub's state, as `hub.toml` is read-only in Docker.
- Migrations: with the first change to the schema.
- `docs/reference/config.md` generated from the schema: when several plugins have settings.
- Overriding any setting from the environment, for Docker: with the images.
- Node settings: with the node.
- Reloading without a restart.
