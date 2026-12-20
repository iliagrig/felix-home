# Devices

Lights, plugs and heating at home, by voice, through the node that reaches them on the home network. Tuya comes first ([0018](../adr/0018-devices-behind-one-port-on-the-role-that-reaches-them.md)).

## Goal

```
$ uv run felix chat
> включи люстру
Включил.
> выключи свет на кухне
Выключил 2 устройства.
> выключи гирлянду
Гирлянда не отвечает.
> включи свет в спальне            # the Mac at home is asleep
Устройства дома сейчас недоступны.
> сделай кровать синей
Сделал.
> яркость 30 процентов             # the node's room
Сделал.
> тёплый свет
Сделал.
> горит ли свет в спальне?
Да: Кровать.
> сделай розетку синей
Розетка так не умеет.
> сделай свет синим                # nothing on, seven lamps could
Ничего не горит. Какой свет?
> стол                             # a follow-up: the agent, with the conversation
Сделал стол синим.
```

Once: `[plugins.tuya]` in the home node's `node.toml`, then from the hub's machine:

```
$ uv run felix setup tuya
Setting up tuya on mac.
User code (Smart Life → Me → Settings → Account and Security → User Code): ab12cd
Scan this in Smart Life within 5 minutes:
[QR]
Looking for the devices on the home network…
Linked 5 devices, 5 found on the home network:
  Люстра    Гостиная  light
  Лента     Гостиная  light
  Свет      Кухня     light
  Гирлянда  Гостиная  plug
  Чайник    Кухня     plug
```

## Flow

```mermaid
flowchart LR
    subgraph VPS
        H["Hub<br/>skill devices, registry"]
    end
    subgraph Home["Home network"]
        N["Node: Mac, later the Pi<br/>plugin tuya"] -->|"LAN, TCP 6668"| D["Bulbs, strips, plugs"]
    end
    H <-->|WebSocket| N
    N -. "link once; fallback" .-> C["Tuya cloud"]
```

```mermaid
sequenceDiagram
    participant S as devices.turn_off
    participant H as Hub registry
    participant N as Node at home
    participant D as Lamp
    participant C as Tuya cloud
    S->>H: Кухня, light
    H->>N: set_device, off, for each lamp
    N->>D: LAN
    alt no answer in 1 s, cloud on
        N->>C: the same, through the cloud
    end
    N-->>H: device_set
    H-->>S: 2 switched
```

- A **driver** reaches devices of one vendor: the plugin `tuya` is one. It runs where its role's config enables it: on the node at home, or on the hub when the hub is at home.
- The skill `devices` owns phrases, examples and replies for every vendor. Drivers write no words ([0013](../adr/0013-plugins-return-data-hub-picks-words.md)).
- The hub keeps a registry: each device, its node, and the node's room. It outlives restarts, so with the node off Felix still knows «люстра» and says it can't reach it.
- A set succeeds once the device reports the new state, as [0004](../adr/0004-commands-run-as-jobs.md) asks: its reply on the LAN carries it.
- Keys stay at home: the hub gets names, rooms and kinds.

## Slices

| Slice | Adds | Phrases |
|---|---|---|
| 1 | The port, registry and messages; on and off; `tuya`: link, LAN, cloud fallback; lights, strips, plugs | «включи люстру», «выключи свет на кухне», «выключи свет» |
| 2 | Brightness, colour, white; the state, read when asked | «яркость 30 процентов», «сделай синим», «тёплый свет», «ярче», «в спальне горит свет?» |
| 3 | Scenes from Smart Life | «включи режим кино» |
| Later | Devices report changes, over held connections: for the dashboard and automations. Heating: the radiator head; devices behind a Tuya gateway | «поставь батарею на 21», «сколько градусов в спальне» |

## Tuya

| Step | How |
|---|---|
| Link | `felix setup tuya`, a [setup flow](setup.md) on the node: the user code from Smart Life, a QR scanned in the app. The cloud returns each device's name, room, category, local key and data points |
| Find | UDP broadcasts on 6666, 6667 and 7000 give each device's IP and protocol version, 3.1 to 3.5. The driver listens while it runs, as IPs change, and asks as the app does when a device isn't heard. An answer to that request reaches one socket only, so every listener in the process shares what it hears: the setup flow's, beside the driver's |
| Kind | By Tuya category: `dj`, `dd`, `xdd`, `fwd`, `dc` are lights; `cz`, `pc` are plugs; `kg` switches. Others are left out and logged |
| Set | The data point for `switch_led`, `switch_1` or `switch`, through [tinytuya](https://github.com/jasonacox/tinytuya), a connection per command |
| Light | `work_mode`, then `bright_value`, `temp_value` or `colour_data`, `_v2` or not, scaled to the ranges the cloud lists per device, such as 10–1000; all in one message. In colour mode, brightness is the colour's value. The cloud takes a colour as JSON, the LAN as hex, through tinytuya's `BulbDevice` encoders: 12 digits for 0–1000 ranges, 14 for 0–255 |
| State | `status()` on the LAN, else the status the device last reported to the cloud, in ~0.1 s; the same fallback as a set |
| Fall back | No answer within 1 s a step, connecting or answering; a device not heard; one without local control, such as one asleep on a battery or behind a gateway: the cloud, if `cloud` is on. A device that failed on the LAN goes straight to the cloud for 10 minutes |
| Refresh | At each start, if the cloud answers within 30 s: names, rooms and keys changed in the app. Re-pairing a device changes its key |

Seen at home, 2026-12-19:

| Devices | On the LAN |
|---|---|
| LSC bulbs (`dj`, protocol 3.5), plug (`cz`, 3.4) | Answer in 0.06–0.4 s |
| LSC RGBIC strips (`dd`, 3.5) | Drop the connection at the handshake, keys matching the cloud's: through the cloud, ~2.6 s to the reply. Not yet tried: the Smart Life app closed, the strip power-cycled |

## API

```toml
# node.toml, on the node at home
[node]
room = "Гостиная"   # «выключи свет» said here means this room

[plugins.tuya]
cloud = true        # when the LAN fails, go through Tuya's cloud
```

A driver, in `felix-sdk`:

```python
class DeviceDriver(Protocol):
    async def devices(self) -> Sequence[Device]:
        """Device(id, name, room, kind, features): as the vendor's app names them."""

    async def set(self, device: str, state: DeviceState) -> None:
        """Returns once the device reports `state`; raises DeviceUnreachableError."""

    async def state(self, device: str) -> DeviceState:  # slice 2
        """As the device reports it now; raises DeviceUnreachableError."""
```

What a device can do and be, in `felix-protocol`; each field is optional, and None leaves it be:

```python
class Feature(StrEnum):
    BRIGHTNESS = "brightness"
    COLOUR = "colour"
    WHITE = "white"  # warm to cold


class Colour(BaseModel):
    hue: float  # 0–360
    saturation: float  # 0–1


class DeviceState(BaseModel):
    on: bool | None = None
    brightness: float | None = None  # 0.01–1
    colour: Colour | None = None  # colour mode
    white: float | None = None  # white mode: 0 warm, 1 cold
```

The skill reads `on` and a `Target` from the phrase ([intents](intents.md#arguments)), and finds and sets devices through `ctx.home`:

```python
class Switch(BaseModel):
    on: OnOff             # «включи», «выключи»
    target: DeviceTarget  # {"device": "Люстра"}, {"kind": "light", "room": "Кухня"}


@plugin.command(examples=["turn on the X", "включи X", "выключи свет на X"])
async def switch(args: Switch, ctx: Context) -> DevicesSwitched | DeviceUnreachable | …:
    devices = ctx.home.find(args.target)  # in the target's room, else the node's, else all
    failed = await ctx.home.set(devices, DeviceState(on=args.on))  # by id: unreachable, offline
```

Slice 2 adds two commands. Brightness and colour share one, as on and off do:

```python
class Adjust(BaseModel):
    model_config = ConfigDict(json_schema_extra={"minProperties": 2})  # a change, else the agent's

    target: DeviceTarget
    brightness: Brightness | None = None  # «30 процентов», «на полную», «ярче», «приглуши»
    colour: Shade | None = None  # «синим», «тёплый», «холодный белый»


@plugin.command(examples=["сделай X синим", "яркость X 30 процентов", "сделай X ярче", …])
async def adjust(args: Adjust, ctx: Context) -> DevicesAdjusted | CantAdjust | WhichDevice | …:
    ...  # reads the states first: a step goes from the brightness shown, a colour keeps it


@plugin.command(examples=["горит ли свет на X", "is the X on", …])
async def state(args: Ask, ctx: Context) -> DevicesState: ...  # names of those on, count of the rest
```

| Type | JSON Schema | Reads |
|---|---|---|
| `Brightness`, a `BrightnessChange` | `"format": "brightness"` | «30 процентов», «на полную», «максимальная», «на минимум» as a `level`; «ярче», «темнее», «приглуши» as a `step` of 25 points. The rest, «яркость две трети», is the agent's |
| `Shade`, a `Tone` | `"format": "shade"` | A colour from the word list, «красный», «синим», as a hue; «тёплый», «белый», «холодный» as a `white`. «тёплый белый» is warm |

The matcher hears a level as X and any colour as blue: «яркость X 30 процентов» fits 40, «сделай X синим» fits red ([intents](intents.md#arguments)). Whites it hears as said: they are weather words too, «холодно», "how cold is it".

`devices.known` lists names, rooms, kinds and features for the [agent](agent.md); it has no examples, so phrases never match it. The agent sets any colour by hue, «бирюзовый» too, through `devices.adjust`, and reads the state through `devices.state`.

Between node and hub, subprotocol `felix.v1` grows:

```
node → hub  {"type": "hello", "node": "mac", "room": "Гостиная", "capabilities": ["audio_in", "audio_out", "devices"]}
node → hub  {"type": "devices", "devices": [{"id": "tuya:bf3a…", "name": "Люстра", "room": "Гостиная", "kind": "light"}]}
hub → node  {"type": "set_device", "request": 7, "device": "tuya:bf3a…", "state": {"on": false}}
node → hub  {"type": "device_set", "request": 7, "error": null}   # or "unreachable"
hub → node  {"type": "get_device", "request": 8, "device": "tuya:bf3a…"}
node → hub  {"type": "device_got", "request": 8, "state": {"on": true}}   # or "error": "unreachable"
```

- `devices` follows each `hello` and replaces what the node reported before.
- The hub waits 5 s for `device_set` or `device_got`, then counts the device unreachable; a later one is dropped.
- `set_device` or `get_device` to a node without `devices`, or an answer to a request never sent or of another type, is a protocol error.
- The hub keeps the devices in [`devices.json`](node.md#joining). An unreadable one stops the hub, naming the file.

## Decisions

| Question | Options | Choice, and why |
|---|---|---|
| Where drivers run | The hub · the node at home · either, by config | Either: the LAN needs a machine at home, and a hub at home is one. [0018](../adr/0018-devices-behind-one-port-on-the-role-that-reaches-them.md) |
| Phrases per vendor | Each driver has commands · one skill over a port | One skill: examples and replies once; Hue or Zigbee later add a driver, not phrases |
| Node to hub | Commands over `tools` · `devices` messages | `devices`: the node serves a port, not commands. `tools` stays for plugins in other languages ([0007](../adr/0007-plugins-in-any-language.md)) |
| Several drivers | One per port, as [0008](../adr/0008-providers-with-fallbacks.md) · all at once | All at once: a home has Tuya and Hue side by side |
| Names in phrases | As said · heard as X | X, as places in [intents](intents.md#arguments): «включи X» matches whatever the lamp is called |
| Russian forms | Word lists · Snowball stems · pymorphy3 | Snowball (`snowballstemmer`, BSD-3-Clause): «люстру» and «Люстра» share «люстр», «на кухне» and «Кухня» share «кухн»; pure Python, 20+ languages. pymorphy3 is Russian only and ships dictionaries |
| On and off | Two commands · one, `on` read from the verb | One, `devices.switch`: «включи X» and «выключи X» embed too close for the matcher's margin, as timers' start and cancel did |
| A lamp called «Свет» | A name · the kind | The kind: «погаси свет в гостиной» means the lights there, not the lamp «Свет» in the kitchen |
| «выключи свет» without a room | The whole home · the node's room · ask | The node's room; a node without one means the whole home |
| A room the home hasn't, «на кухне» | The node's room · the agent | The agent: it knows the rooms as named, «Hauptschlafzimmer» for «спальня», and asks otherwise. The node's room would switch off the wrong lights |
| Brightness and colour | A command each · one, `devices.adjust` | One: «сделай X ярче» and «сделай X синим» embed too close for the margin; the parsers tell them apart, as on and off |
| Colours | A word list · any colour name · numbers | A list per language, a dozen colours and three whites; the agent sets the rest by hue |
| «ярче», «темнее» | A step from the state · fixed levels | 25 points from the state the device reports, read first: one more LAN round trip, ~0.1 s |
| A light that's off, told a colour or brightness | Stays off · turns on | Turns on, already blue: «сделай кровать синей» means to see blue |
| A kind, «сделай свет синим», «яркость 30 процентов» | Every light · those on · ask | Those on, as the user sees them; their states are read first, at once. None on: the only one that can, turned on; several, Felix asks, «Ничего не горит. Какой свет?», and the agent takes the answer as a follow-up, with the conversation ([agent](agent.md#conversation)) |
| A device without the feature | Fail · skip it | Skip it; if none of the target can, «Розетка так не умеет» |
| A colour, as the matcher hears it | As said · as X · as blue | As blue: colour words outweigh the rest, so «сделай X красным» missed «сделай X синим»; as X, «сделай свет X» sounds like «включи свет в X» |
| State | Read when asked · reports over held connections | Read when asked: held connections lock out the app on some devices. Reports come with the dashboard |
| Names in replies | Inflected · nominative only · none | A success names nothing: the user just said it. A failure starts with the name as the app has it: «Гирлянда не отвечает». The agent words its own |
| Tuya library | tinytuya · own asyncio protocol · localtuya's | tinytuya (MIT): protocols 3.1–3.5, maintained. It blocks, so calls run in threads |
| Connection | Held open · per command | Per command: some devices take one local connection at a time, and a held one locks out the app's. Held, for reports, [later](#slices) |
| Cloud | Never · fallback · only | Fallback, `cloud = true` by default: a battery device answers only through the cloud. `false` keeps every command on the LAN |
| Keys at rest | Environment · the plugin's state file | A file in the node's state, `$XDG_STATE_HOME/felix/tuya/linked.json`, only its user may read it: keys come from linking, not from a person, and a home has dozens |
| How a plugin finds its state | Its own path · the sdk names it | The sdk: `state_dir("tuya")`, the same for the driver and its setup flow |
| Linking | A command of the node · the plugin's own CLI · a setup flow | A [setup flow](setup.md): `felix setup tuya` from the hub's machine, also to a node at home, and the dashboard later |
| Whose app registration links | Home Assistant's · a Tuya developer account per user · Felix's own | Home Assistant's for now, Felix's own before a public release: [below](#whose-registration-links) |
| Names and rooms | The vendor's · Felix's own · both, synced | The vendor's now. With the dashboard, Felix's over them: the hub keeps a name, room and aliases per device id, and the vendor's still come in where Felix has none. Renaming in Smart Life shows up at the next start |

### Whose registration links

Tuya's QR login, through [tuya-device-sharing-sdk](https://github.com/tuya/tuya-device-sharing-sdk) (MIT), is Tuya's API for Home Assistant: it takes HA's client id and calls `…/home-assistant/qrcode/tokens`.

| Option | For the user | Catch |
|---|---|---|
| **Home Assistant's id, for now** | A QR, a minute | Felix poses as Home Assistant: fine at home, not for a public release |
| A Tuya developer account per user | An IoT platform project, ~15 minutes, as `tinytuya wizard` does | Its cloud API trial lapses every few months; the LAN keeps working |
| **Felix's own registration, before a release** | A QR, a minute | Tuya has to grant one; unknown if and when |

The client id is a constant in the plugin. Switching it touches only linking: homes linked under HA's id link once more for the cloud, and the LAN keeps working meanwhile, as local keys belong to the devices.

## Checklist

| Concern | Answer |
|---|---|
| Languages: what the user says and hears | Names and rooms as the app has them, in any language; stems in `en` and `ru`. Kind, colour and brightness words, «свет», «синий», «ярче», "light", "blue", "brighter", from each language's word list. Replies in each pack |
| Time: zones, daylight saving | Doesn't apply |
| Errors: what the user hears, what the logs get | A name or room Felix doesn't know: the parser finds nothing, so the agent answers. No answer on the LAN or the cloud: `unreachable`, «Гирлянда не отвечает». Some of several fail: the first failure is said. The node off: `devices_offline`. Each failure is logged with the device's id and IP |
| Offline: what works without internet | Everything, with a hub at home and `cloud = false`, once linked. A hub on a VPS needs the internet anyway |
| Users: who asked, what they may do | Whoever a node hears may switch any device. Permissions come with users; locks and cameras wait for them |
| Security: untrusted input, secrets | Local keys and the Tuya session stay on the node, readable by its user only. The hub sees names, rooms and kinds. Names from the app reach the agent as data |
| Latency: how long, against which budget | The LAN set, plus a hub–node round trip, within the 1 s budget: 0.06–0.4 s measured [at home](#tuya). An adjust reads the states first, all at once: one more round trip. A fallback waits up to 2 s on the LAN, then 2.5 s for the cloud: within the hub's 5 |
| Config: what is configurable | `[node] room`; `[plugins.tuya] cloud` |
| Tests: how we check it, evals included | The driver against a fake LAN and a fake cloud: set, read, timeout, fallback, `cloud = false`, unknown category, a light set in one message. The adjust: those on, the only one, asking, steps from the brightness shown. The parser on tables in `en` and `ru`. Intent evals with device names. End to end: a hub and a node with a fake driver; the node dropping mid-command. Live: the user's bulbs, strips and plugs, through the Mac |
| Plugin authors: what they have to write | A driver: a `DeviceDriver` provider that lists devices with their features, sets a state and reads it. No phrases, no words. Slice 2 adds `state()`: `felix-sdk` 0.2, a breaking change for drivers |

## Out of scope

- Setup from the dashboard: with the dashboard.
- Renaming and rooms in Felix: with the dashboard, as [Decisions](#decisions) says.
- Automations: «когда я ухожу», on a schedule. «Выключи свет через час» comes as a job handler ([jobs](jobs.md)).
- Two nodes at home reaching the same device.
- Locks, cameras, alarms: they need permissions and confirmation.
- Other vendors: Hue, Zigbee2MQTT, Matter. Each is a driver.
