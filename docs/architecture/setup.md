# Setup

Linking an account, scanning a QR, choosing a speaker: a plugin describes the steps, the hub walks a person through them in whatever interface they use, the terminal now and the web dashboard later ([0019](../adr/0019-setup-flows-plugins-describe-steps-the-hub-drives-them.md)).

## Goal

From the hub's machine, also on a VPS while the plugin runs on the node at home:

```
server$ docker compose exec hub felix setup
tuya   mac   not set up

server$ docker compose exec hub felix setup tuya
Setting up tuya on mac.
User code (Smart Life → Me → Settings → Account and Security → User Code): ab12cd
Scan this in Smart Life within 5 minutes:
[QR]
Looking for the devices on the home network…
Linked 9 devices, 7 found on the home network:
  Люстра    Гостиная  light
  Гирлянда  Гостиная  plug
  …

server$ docker compose exec hub felix setup
tuya   mac   9 devices
```

«Включи люстру» works at once: no restart, no file to edit. On one Mac, `uv run felix setup tuya`.

## Flow

```mermaid
flowchart LR
    CLI["felix setup<br/>terminal, now"] -->|felix.admin.v1| H["Hub<br/>drives flows, relays steps"]
    WEB["Web dashboard<br/>later"] -.->|felix.admin.v1| H
    H --> HP["Hub's plugins<br/>spotify, with music"]
    H -->|"felix.v1, setup"| N["Node at home<br/>tuya"]
```

```mermaid
sequenceDiagram
    actor U as Admin
    participant C as felix setup tuya
    participant H as Hub
    participant N as Node mac
    participant T as Tuya cloud
    C->>H: connect: felix.admin.v1, the local token
    H-->>C: setups: tuya on mac
    C->>H: setup_start tuya
    H->>N: setup_start
    Note over H: relays every step and answer
    N-->>C: setup_step form: user code
    U->>C: ab12cd
    C->>N: setup_answer
    N->>T: a QR token
    N-->>C: setup_step wait: QR, 5 minutes
    U->>T: scans in Smart Life
    N->>T: session, devices, keys
    Note over N: linked.json, the driver starts anew
    N->>H: devices, setups
    N-->>C: setup_end done: 9 devices
```

- A flow runs on the role whose config enables the plugin: Tuya's on the node at home, where its keys stay; Spotify's on the hub.
- The hub drives every flow: nodes dial only the hub, and an interface needs one address.
- An interface is a client of the hub, over the admin channel. `felix setup` is the first; the dashboard speaks the same messages.
- Once a flow is done, its role starts the plugin's driver or [music service](music.md) anew and lists its flows again: the devices reach the hub within a second. A driver that couldn't start for want of setup counts as enabled meanwhile, so its node declares `devices` from the start.

## Steps

| Kind | Shows | Waits for | Terminal | Dashboard |
|---|---|---|---|---|
| `form` | Text; values to copy; a link; fields: text, secret, choice | The person's answer | Prompts, one per field | A form, copy buttons |
| `wait` | Text; a QR or a link to open; for a login, a field to paste the address | The plugin: a scan, a login, a search; at most `within` seconds | The QR drawn in the terminal; the link | The QR as an image; a button |
| `done` | Text; a table | | Lines | A card |
| `failed` | Why, for the person | | stderr, exit code 1 | An error |

Tuya uses `form`, `wait` twice and `done`. Spotify, with [music](#slices), adds a login in the browser: `wait` with a link and a callback, below.

### A login in the browser

For Spotify, with music. Its PKCE verifier and tokens stay on the role; only the code crosses, useless without the verifier.

| Where the hub is | Redirect URI the person registers | How the code reaches the flow |
|---|---|---|
| Behind a proxy with TLS, as on the VPS | `https://<[hub] url>/setup/callback` | The hub answers it and hands the query to the flow whose `state` matches |
| At home, the browser on its machine | `http://127.0.0.1:8765/setup/callback` | The same |
| At home, the browser elsewhere | The same | The page doesn't open; the person pastes its address into the step's field |

```python
answer = await setup.form(CLIENT_ID, values=[SetupValue("Redirect URI", setup.redirect_uri)])
query = await setup.login(authorize_url(answer["client_id"], challenge), within=600)
tokens = await exchange(query["code"], verifier)  # the verifier never left the hub
```

- `setup.redirect_uri` is the table's: `[hub] url` as `https`, else the loopback address on the hub's port. On a node, the same of the hub it dialed.
- `setup.login(link, text=, within=)` adds a fresh `state` to the link, shows a `wait` with `"login": true`, and returns the query the browser came back with, `state` left out.
- The hub reads `state` from a login step's link as it relays it. Its `/setup/callback` hands a matching query to that flow as a `setup_answer`, to a node too, once, and answers «Done: back to Felix»; any other gets 404.
- A pasted address comes as `setup_answer {"address": "…"}`: the role takes the query from it and checks `state`. Another login's fails the flow.

## API

A plugin, in `felix-sdk`:

```python
plugin = Plugin("tuya", config=TuyaConfig)
CODE = SetupField(name="code", label="User code", hint="Smart Life → Me → Settings → …")


@plugin.setup
async def link(setup: Setup, config: TuyaConfig) -> SetupDone:
    answer = await setup.form(CODE)
    token = await qr_token(answer["code"])  # raises SetupError("Tuya refused the user code: …")
    qr = f"tuyaSmart--qrLogin?token={token}"
    session = await setup.wait("Scan this in Smart Life", scanned(token), qr=qr, within=300)
    ...
    return SetupDone(text=f"Linked {len(devices)} devices", table=rows)


@plugin.setup_status
def status() -> str | None:
    """What `felix setup` lists; None: not set up."""
```

- `setup.form(*fields, text=, values=, link=)` returns an answer per field, by name, stripped.
- `setup.wait(text, awaitable, qr=, link=, within=)` shows the step, awaits the plugin's own awaitable, returns its result. Past `within`, it raises TimeoutError: the flow fails, unless the plugin catches it to say why in its own words.
- `SetupError("…")` ends the flow as `failed` with that sentence. Anything else: `tuya failed: see mac's log`, the traceback in that log.
- The flow and its status ask for their parameters by type, as a command does ([config](config.md#api)).
- In a plugin's tests, `felix_sdk.testing.FakeSetup` answers its forms and logins and keeps its steps.

The CLI:

```sh
felix setup                    # each plugin with a flow: where, and its status
felix setup tuya               # run its flow
felix setup tuya --on kitchen  # when several roles enable it
```

Messages, in `felix-protocol`; the same on both hops, the hub relaying them between `felix.admin.v1` and a node's `felix.v1`:

```
hub → admin  {"type": "setups", "setups": [{"plugin": "tuya", "node": "mac", "status": null}]}
admin → hub  {"type": "setup_start", "flow": "f1", "plugin": "tuya", "node": "mac"}
hub → admin  {"type": "setup_step", "flow": "f1", "step": {"kind": "form", "fields": [{"name": "code", "label": "User code", "hint": "…"}]}}
admin → hub  {"type": "setup_answer", "flow": "f1", "values": {"code": "ab12cd"}}
hub → admin  {"type": "setup_step", "flow": "f1", "step": {"kind": "wait", "text": "Scan this in Smart Life", "qr": "tuyaSmart--qrLogin?token=…", "within": 300}}
hub → admin  {"type": "setup_end", "flow": "f1", "step": {"kind": "done", "text": "Linked 9 devices, …", "table": [["Люстра", "Гостиная", "light"]]}}
admin → hub  {"type": "setup_cancel", "flow": "f1"}
```

- `node` names where a flow runs; none: the hub. Whoever starts a flow names it, uniquely on its connection; the hub renames flows on a node's link, where several interfaces may meet.
- A node with flows declares the capability `setup` and sends `setups` after `hello` and after each flow, as it sends `devices`: the hub lists them at once. A node that left since shows with `"online": false`.
- `setup_cancel` stops a flow; no `setup_end` follows.
- The admin channel is a second subprotocol on the hub's port, `felix.admin.v1`. It takes the hub's local token, from the hub's files, so `felix setup` runs on the hub's machine or in its container; or a paired browser's cookie ([dashboard](dashboard.md#pairing)). A node's token is refused there, and admin messages on `felix.v1` are a protocol error.

## Decisions

| Question | Options | Choice, and why |
|---|---|---|
| Where a flow runs | The interface's machine · the role that runs the plugin | The role: keys stay where they're used, and a VPS reaches a home node only through its link |
| Who drives | Each interface talks to each role · the hub | The hub: nodes dial only the hub ([node](node.md#decisions)), and an interface needs one address |
| How interfaces reach the hub | An HTTP API · a second WebSocket subprotocol · a Unix socket | `felix.admin.v1` on the hub's port: steps come unasked, a scan or a login, and the proxy and tokens are there already. A socket wouldn't reach the dashboard |
| Who may set up, now | The local token · its own admin token | The local token: whoever reads the hub's files owns the hub. The dashboard pairs for its own, with the dashboard |
| Flow API | Step methods, a state machine, as Home Assistant's config flows · one coroutine | One coroutine: it reads top to bottom, as `felix-tuya link` did. Home Assistant needs step methods because each step is a separate HTTP request; ours is one live connection |
| Step kinds | Free-form UI · JSON Schema forms · a few kinds | Four kinds: codes, QRs, logins and choices fit them, and a terminal draws them as well as a page. A schema form has no QR or wait |
| Words in steps | Message ids in Fluent · English from the plugin | English from the plugin, used as gettext uses its source strings: translations come with the dashboard, keyed by that text, and the API stays. Not the hub's packs: [0013](../adr/0013-plugins-return-data-hub-picks-words.md) covers what Felix says, and these words are the plugin's own, such as where Smart Life keeps the user code |
| Which roles offer a flow | Every role with the plugin installed · those whose config enables it | Those whose config enables it: in the workspace every plugin is installed everywhere, and [0018](../adr/0018-devices-behind-one-port-on-the-role-that-reaches-them.md) already says where a driver runs |
| After a flow | Restart the role · start the plugin's driver anew | Its driver or music service: nothing else stops, and the devices come back within a second |
| What the hub lists | Ask each role · each role reports | Each reports `setups`, as `devices`: listing is instant and shows nodes that left since the hub started |
| The interface leaves mid-flow | The flow goes on · it's cancelled | Cancelled: a QR or a login waiting for nobody |
| A second start of the same flow | Refuse · replace | Replace, as a node's second connection does: the first interface hears why |
| A step's time limit | The hub's · the plugin's | The plugin's `within`: Tuya's QR lasts 5 minutes, a login may take longer |
| Plugins' own CLIs | Keep `felix-tuya link` · remove | Remove: one way in, `felix setup`, also for a plugin on a node far away |

## Checklist

| Concern | Answer |
|---|---|
| Languages: what the user says and hears | Steps in English, the plugin's words. Translations with the dashboard, [above](#decisions). Names from vendors' apps as they are |
| Time: zones, daylight saving | Doesn't apply |
| Errors: what the user hears, what the logs get | `failed` with the plugin's sentence; an unexpected error names the role whose log has the traceback. The node offline or leaving mid-flow: `mac is offline`. Past `within`: «Nothing came in time: start again», unless the plugin says it in its own words. A wrong answer, such as one outside a field's choices, fails the flow with what was wrong. The CLI exits 1 on any of them |
| Offline: what works without internet | Setup needs the hub. A flow may need its vendor's cloud: Tuya's QR does |
| Users: who asked, what they may do | Whoever reads the hub's files. Users and their rights come with the dashboard |
| Security: untrusted input, secrets | Only the local token or a paired browser opens `felix.admin.v1`; nodes can't send admin messages. Keys a flow gets stay on its role. The hub relays steps without logging them; `secret` fields aren't echoed or logged. A plugin checks what the person typed. Step text is plain text: the dashboard escapes it |
| Latency: how long, against which budget | A step crosses the hub in one hop: ~0.1 s to a node from the VPS. No budget: a person reads and types |
| Config: what is configurable | Nothing new: a plugin is enabled as before, `[plugins.tuya]` in `node.toml` |
| Tests: how we check it, evals included | A flow against the sdk's fake `Setup`. The runner: steps, answers, `within`, cancel, `SetupError`, a crash. The messages' models. The admin channel over a real WebSocket: no token, a node's token, list, relay to a fake node, the interface or node leaving mid-flow. The terminal drawing each kind. End to end: a hub, a node and a fake Tuya cloud, `felix setup tuya` links and the devices reach the hub. Live: the user's Smart Life, from the VPS to the Mac at home |
| Plugin authors: what they have to write | A coroutine under `@plugin.setup`, and `@plugin.setup_status` for the listing. No CLI of their own |

## Slices

| Slice | Adds |
|---|---|
| 1 | The sdk's `Setup`, the messages, `felix.admin.v1`, `felix setup`; Tuya's flow replaces `felix-tuya link` |
| 2, with music | `wait` for a login in the browser: the hub's `/setup/callback`, a pasted address; Spotify's flow |
| With the dashboard | Pairing it with the hub for its own token; a hub at home with no public address dials out to [Felix Cloud](cloud.md), and the messages don't change; translations; enabling plugins; keys now in `.env`, such as weather's, as `secret` fields |

## Out of scope

- The dashboard itself: hosting, accounts, pairing: [dashboard](dashboard.md).
- Enabling a plugin from an interface: it writes config, and `hub.toml` is read-only in Docker. With the dashboard.
- Translations of steps: with the dashboard, [above](#decisions).
- Flows in plugins in other languages: the messages are the contract, with `tools` ([0007](../adr/0007-plugins-in-any-language.md)).
- Felix's own Tuya registration: [devices](devices.md#whose-registration-links). Only the flow's client id changes.
