# Node

Felix's ears and mouth in a room, later its hands: it records a phrase, streams it to the hub and plays the answer. Understanding stays on the hub ([0001](../adr/0001-hub-and-nodes-are-roles.md)).

## Goal

Two terminals on one Mac; the node's moves to a Raspberry Pi later:

```
$ uv run felix hub
felix: nodes connect to ws://127.0.0.1:8765
mac connected
mac > который час
mac < Сейчас 14:05.
```

```
$ uv run felix-node
felix-node: connected to ws://127.0.0.1:8765 as mac
Say "Феликс" or press Enter: talk, a pause: done, Ctrl-D: quit
listening…        # «мрр↑»; Enter, "который час", a pause; the answer plays
turn 1: first audio in 0.21 s
still listening…  # 8 s for "а в Токио?" without the name; then «мрм↓»
```

## Flow

```mermaid
sequenceDiagram
    actor U as User
    participant N as Node
    participant H as Hub
    N->>H: hello: mac, audio_in, audio_out
    U->>N: Enter, "который час"
    N->>H: phrase_start 1
    loop every 0.1 s
        N->>H: audio
    end
    Note over N: VAD: a 0.5 s pause
    N->>H: phrase_end 1
    Note over H: STT → turn → TTS
    H->>N: speak 1, 24 kHz
    loop as TTS synthesizes
        H->>N: audio
        N-->>U: speaker
    end
    H->>N: turn_end 1
```

- The node streams the phrase as it's recorded: STT hears it while the user speaks.
- The phrase ends on the node, where the mic and VAD are ([0005](../adr/0005-streaming-voice-pipeline.md)).
- The node plays the answer as it arrives.
- Text stays on the hub, in its console and log: a speaker doesn't read.

Where the parts live:

```mermaid
flowchart LR
    subgraph N[felix-node]
        K["mic, speaker, Enter"] --- P["phrase end:<br/>VAD, pause"]
    end
    subgraph H[felix hub]
        L[node link] --> V["voice turn:<br/>STT, Assistant, TTS"]
    end
    P <-->|WebSocket| L
```

`packages/runtime` loads plugins and config for both. Each role runs the plugins for its ports, Silero on the node, Gladia and ElevenLabs on the hub; a role's file that sets another's plugin is an error.

## Sounds

The node tells by sound when it listens, so nobody needs its terminal:

| When | Sound | And |
|---|---|---|
| The name or Enter starts a phrase | «мрр↑», a cat perking up: 0.3 s, rising | The hub lowers the [music](music.md) |
| It goes back to waiting for the name: the follow-up window closed in silence, or none opened | «мрм↓», a cat settling: 0.4 s, falling | The music comes back up |

- None as the window opens: the answer has just ended, and a sound after every answer grows tiresome.
- The node plays them itself, at once, without a round trip to the hub.
- Synthesized in code, not recorded: no files, and pitch, length and loudness are numbers to tune. Quieter than Felix's voice.
- «мрр↑» may overlap the phrase's first word, said in one breath: «Феликс, включи…». Speech to text ignores a short tone; the live check confirms it. The Pi's speakerphone cancels its own sound.
- `[voice] sounds = false` turns both off.

## Capabilities

A node declares what it can do and gets only those messages:

| Capability | Node sends | Node gets | When |
|---|---|---|---|
| `audio_in` | A phrase's audio | The end of its turn | Now |
| `audio_out` | | Answers' audio, and [announcements](jobs.md) such as a timer's end | Now |
| `devices` | Its drivers' devices, and how setting one went | States to set | With [devices](devices.md) |
| `setup` | Its plugins' setup flows, their steps and ends | Flows to start, answers, cancels | Now: [setup](setup.md) |
| `tools` | Results of commands | Commands to run: `invoke`, `cancel` ([0007](../adr/0007-plugins-in-any-language.md)) | With plugins in other languages |
| `events` | Changes | | With plugins in other languages |

The node that sets a device needn't be the one that heard: "turn off the kitchen light", said in the bedroom, goes to the node that reaches the kitchen lamp ([devices](devices.md)).

## Protocol

JSON messages and binary audio frames over one WebSocket, subprotocol `felix.v1`:

```
node → hub  {"type": "hello", "node": "mac", "capabilities": ["audio_in", "audio_out"]}
node → hub  {"type": "phrase_start", "turn": 1}
node → hub  binary: 16-bit mono PCM at 16 kHz, 0.1 s a frame
node → hub  {"type": "phrase_end", "turn": 1}
hub → node  {"type": "speak", "turn": 1, "sample_rate": 24000}
hub → node  binary: 16-bit mono PCM at that rate
hub → node  {"type": "turn_end", "turn": 1, "failed": false, "listen": 8}
node → hub  {"type": "phrase_start", "turn": 2, "follow_up": true}   # speech within 8 s
node → hub  {"type": "listen_end", "turn": 1}                        # or silence
hub → node  {"type": "announce", "sample_rate": 24000}   # between turns, unasked
hub → node  binary: 16-bit mono PCM at that rate
hub → node  {"type": "announce_end"}
hub → node  {"type": "welcome", "token": "…"}   # only to a node that joins, then the hub closes
```

A node with `devices` also says its `room` in `hello` and exchanges `devices`, `set_device`, `device_set`, `get_device` and `device_got`: [devices](devices.md#api).

A node with `setup` exchanges `setups`, `setup_start`, `setup_step`, `setup_answer`, `setup_end` and `setup_cancel`: [setup](setup.md#api).

- The node connects; the hub never dials a node. A hub on a VPS reaches a home node through NAT, with no ports open at home.
- The node numbers turns, one at a time: the next `phrase_start` waits for `turn_end`.
- `phrase_start` carries `wake` when the [wake word](wakeword.md#api) started the phrase.
- `listen`: seconds the node hears the room once the answer has played. Speech that starts within them goes up with `follow_up`: [conversation](agent.md#conversation). Enter closes the window and starts a phrase as ever; a follow-up left unanswered prints nothing. A node without VAD ignores it.
- `listen_end`: the window closed without a phrase: silence, or an announcement. The hub brings the music back up. For a node that never sends it, an older one, the music comes back 30 s after `turn_end`.
- Binary frames belong to the open phrase, `speak` or `announce`. `speak` comes with the first audio: nothing heard or nothing to say, `turn_end` without it.
- The hub announces only between turns. Enter or the wake word during an announcement waits for its end, and the phrase starts there: without the audio from before the word.
- `failed`: the hub couldn't answer aloud. The node says so its own way: a message on the Mac, a beep on a Pi.
- Anything else is a protocol error: the hub closes the connection with a reason the node prints.
- The handshake carries the node's token: [joining](#joining).
- Pydantic models in `felix-protocol` define the messages; hub and node both import them.

## Connection

```mermaid
stateDiagram-v2
    direction LR
    [*] --> Connecting
    Connecting --> Ready: hello
    Connecting --> Connecting: refused, again in 1 s doubling to 10 s
    Ready --> Turn: Enter or the word
    Turn --> Listening: turn_end with listen
    Turn --> Ready: turn_end without
    Listening --> Turn: a follow-up, or Enter
    Listening --> Ready: silence or an announcement, listen_end
    Ready --> Announcing: announce
    Announcing --> Ready: announce_end
    Ready --> Connecting: link lost
    Turn --> Connecting: link lost
    Announcing --> Connecting: link lost
    Listening --> Connecting: link lost
```

How a lost link is noticed:

| Failure | Noticed by | Within |
|---|---|---|
| The hub restarts or crashes | Node: the connection closes | At once |
| The link dies silently: Wi-Fi, the router, the VPS's network | Both: a WebSocket ping goes unanswered | 20 s: a ping every 10 s, 10 s for its pong |
| The same, mid-phrase | Node: its ping at `phrase_start` goes unanswered | 3 s, while the user still talks |
| The hub hangs mid-turn | Node: nothing from the hub after `phrase_end` | 10 s |

- A lost link ends the turn on both sides: the node stops recording or playing and says the hub is unreachable; the hub cancels STT and TTS.
- Offline, Enter gets "hub unreachable" at once, without recording.
- Pings also keep an idle link open: routers and proxies drop a silent connection, some after 60 s.
- A second connection under a node's name replaces the first: a node that changed networks is back before the hub notices its old link is dead.
- The hub ends any phrase at 15 s, as the node does, and closes a connection that sends no `hello` within 5 s.
- Each turn's line in the hub's log carries the node's round trip, measured by the hub's pings ([timings](voice.md#latency)).

## Joining

Every node proves who it is with a token. A node on the hub's machine finds one by itself; any other joins once, with an invite ([0015](../adr/0015-nodes-join-with-an-invite.md)).

```
server$ felix invite   # in Docker: docker compose exec hub felix invite
On the node, within 10 minutes:
  felix-node join wss://felix.example.com 7KQ2-M9XD
```

```
pi$ felix-node join wss://felix.example.com 7KQ2-M9XD
felix-node: joined wss://felix.example.com as kitchen
pi$ felix-node
felix-node: connected to wss://felix.example.com as kitchen
```

```mermaid
sequenceDiagram
    participant N as Node
    participant H as Hub
    Note over N,H: felix-node join, once
    N->>H: handshake, Authorization: Bearer CODE
    H->>N: 101, if the code is fresh and unused
    N->>H: hello: kitchen
    H->>N: welcome: kitchen's token
    Note over N: saves the hub's URL and the token
    Note over N,H: felix-node, every start
    N->>H: handshake, Authorization: Bearer TOKEN
    alt its SHA-256 is kitchen's
        H->>N: 101, then hello and turns
    else unknown
        H->>N: 401: the node says why and exits
    end
```

What each side keeps, in `$XDG_STATE_HOME/felix/`, `~/.local/state/felix` by default:

| File | Holds | Written by |
|---|---|---|
| `nodes.json` | Each joined node's name and its token's SHA-256 | The hub on a join; `felix nodes remove` |
| `invites.json` | Each code's SHA-256 until it's used or 10 minutes pass | `felix invite`; the hub on a join |
| `browsers.json`, `pairings.json` | The paired browsers and their codes, as above: [dashboard](dashboard.md#pairing) | `felix dashboard`, `felix browsers remove`; the hub on a pairing |
| `jobs.json` | Replies left for later, such as a timer's end: [jobs](jobs.md) | The hub |
| `devices.json` | The devices each node reported, so they're known while it's away: [devices](devices.md#api) | The hub, at each report |
| `local-hub.json` | The hub's URL and a token for nodes on its machine; its user's eyes only | The hub, at each start |
| `joined-hub.json` | The joined hub's URL and this node's token; its user's eyes only | `felix-node join`; `felix-node leave` deletes it |

- The token travels in the handshake: the hub refuses with 401 before the WebSocket opens, so nothing a stranger sends gets parsed.
- A token is 32 random bytes; a code is 8 characters of Crockford's base32, 40 bits for one use in 10 minutes. Neither can be guessed in time, so SHA-256 suffices, and `nodes.json` holds no secret.
- A code survives retyping: case, the dash, O for 0 and I or L for 1 don't matter.
- `hello` must name the token's node. A node with the local token may take any name: whoever reads the hub's files owns the hub anyway.
- Joining again under a name replaces its token: a reinstalled Pi just joins.
- `felix nodes` lists the joined nodes. `felix nodes remove kitchen` revokes its token and drops its connection within 10 s, without a restart.
- A refused node says why and exits: retrying can't fix a token. Only the hub on its machine is retried: it writes a new token as it restarts. The hub logs refusals with the client's address, from `X-Forwarded-For` behind a proxy.
- A request that doesn't offer `felix.v1` gets 401 and only a debug line: scanners find every new hostname.
- Beyond the home network, tokens cross only TLS, ended by a proxy such as Caddy ([deployment](deployment.md)).
- A joined hub wins over the local one; `felix-node leave` goes back.

## Config

Each role reads its own file in `~/.config/felix/`: the hub `hub.toml`, the node `node.toml` ([config](config.md)). On one Mac, neither is needed. Where the hub is, the node learns by [joining](#joining).

```toml
# node.toml
[node]
name = "kitchen"  # default: this computer's name
room = "Кухня"    # «выключи свет» said here means this room; default: none, the whole home

[voice]
pause = 0.5
sounds = true   # «мрр↑» as Felix starts listening, «мрм↓» as it stops

[plugins.silero]
threshold = 0.5
```

```toml
# hub.toml
[hub]
listen = "127.0.0.1:8765"         # default
url = "wss://felix.example.com"  # what felix invite tells nodes; default: from listen
```

## Latency

| Link | Adds to a turn |
|---|---|
| One machine | ~0 |
| Network | One round trip: `phrase_end` up, the first audio down |

- To a hub on the VPS, through the tunnel: [deployment](deployment.md#latency).
- PCM takes 256 kbit/s up and 384 down, during a turn only.

## Decisions

| Question | Options | Choice, and why |
|---|---|---|
| Who connects | The hub dials nodes · nodes dial the hub | Nodes: a hub on a VPS can't reach into a home network. One outgoing connection crosses NAT with no open ports |
| Wire format | JSON with base64 audio · JSON plus binary frames · a second connection for audio | JSON plus binary frames: base64 adds a third; a second connection doubles setup and reconnects. Refines [0007](../adr/0007-plugins-in-any-language.md) |
| Audio codec | PCM · Opus | PCM: no codec on the Pi, and 256 kbit/s is little for home internet. Opus if the measured link needs it |
| Protocol version | A field in `hello` · a WebSocket subprotocol | Subprotocol `felix.v1`: the handshake refuses a mismatch and any other WebSocket client before a message is read |
| WebSocket library | websockets · aiohttp · an ASGI server | websockets (BSD-3-Clause): Gladia's plugin already uses it, it serves and connects, and its client reconnects with backoff. Compression off: deflate costs CPU and barely shrinks audio. The [dashboard](dashboard.md#decisions) is served by websockets too |
| Where the phrase ends | Node · hub | Node: the mic and VAD are there, as [0005](../adr/0005-streaming-voice-pipeline.md) says |
| What the hub sends back | Text, language and audio · audio and the end of the turn | Audio and the end of the turn: a speaker doesn't read. A node with a screen will declare `text` |
| Who opens a follow-up | The node, after every answer · the hub, through `turn_end` | The hub: it knows whether the answer was spoken and whether an agent runs to judge a follow-up |
| Turn numbers | None · the node's counter | The node's: logs match an answer to its phrase, and barge-in will cancel by number |
| Same name connects twice | Refuse · replace | Replace: a restarted node reconnects before the old link times out |
| Liveness | Own heartbeat messages · WebSocket ping and pong | Ping and pong: part of WebSocket itself, so every library answers them, microcontrollers' too. Every 10 s, not websockets' 20: a silent drop is found in 20 s, for a few bytes a second |
| Reconnecting | websockets' default, up to 60 s apart · 1 s doubling to 10 s | Up to 10 s: a node is back within 10 s of its hub, and a home has too few nodes to stampede it |
| A phrase lost with the link | Resend it after reconnecting · drop it | Drop: the user hears at once that the hub is unreachable. An answer seconds late is worse than saying it again |
| Code both roles need | Duplicated · in `sdk` · a `runtime` package | `runtime`: plugins and config load the same way in both, `sdk` is the plugin API under strict semver, and hub and node never import each other |
| Config files | One shared · one per role | One per role: each role checks every setting it reads. A shared file would make each skip the other's sections, typos included |
| `felix voice` | Keep, hub and node in one process · remove | Remove: one way to talk; two terminals on one Mac |
| Node command | `felix node` · `felix-node` | `felix-node`, from `felix-node`: a Pi installs only the node |
| Where the hub listens | Loopback only · any address | Any address: every node needs a token. Loopback was the only safe choice before tokens |
| How a node gets its token | Copied by hand into both roles' files · approved on the hub when the node asks · an invite | An invite: [0015](../adr/0015-nodes-join-with-an-invite.md) |
| A node on the hub's machine | Joins like any · no token on loopback · a token from the hub's files | From the hub's files: one Mac needs no setup, and no address is trusted. Through a tunnel or a proxy on that machine, a node still joins |
| Where the token travels | In `hello` · the handshake's `Authorization` header · the URL's query | The header: the hub refuses before the WebSocket opens, and URLs end up in logs. Any WebSocket client sets headers, an ESP32's too |
| What the hub keeps | The token · its SHA-256 · a slow hash such as Argon2 | SHA-256: a slow hash protects guessable passwords, and 256 random bits aren't guessable |
| Where joined nodes live | `hub.toml` · the hub's state | State: the hub writes it, so joining and removing need no file edits or restarts. `hub.toml` stays the user's |
| Where the node finds its hub | `[node] hub` · what joining saved | What joining saved, or the hub's local file: one place says where the hub is, and nobody types a URL twice |
| A refused token | Retry · stop | Stop with the reason, as for a mismatched protocol: retrying can't fix it, and a revoked node goes quiet |
| Node name | Configured · the computer's name | The computer's name, lowercased, up to its first dot; `[node] name` overrides it |
| Showing that Felix listens | Terminal text · a light · sounds | Sounds (user's ask, 2026-12-20): a node has no screen, and a light needs the Pi's speakerphone. The terminal keeps its text |
| Which sounds | A bell · a droplet · a cat | A cat, synthesized: Felix is a ginger cat (user's choice, 2026-12-20, from three pairs heard). Recorded ones may come with the mascot |
| Who plays them | The hub, as audio · the node | The node: at once, and the hub needn't know |
| Who says the window closed | The hub, by its clock · the node, with `listen_end` | The node: the window opens once the answer has played, which only the node knows. The hub sends `turn_end` as TTS ends, seconds earlier for a long answer |
| A hub older than `listen_end` | Ask it first · update the hub first | Hub first, as hub and node come from one release: an older hub closes the link on an unknown message |
| Round trip in the log | Each ping · each turn's line | Each turn's line: a line per ping is 8,640 a day per node, and the link matters during turns. Pings log at debug |

## Checklist

| Concern | Answer |
|---|---|
| Languages: what the user says and hears | Doesn't apply: a node carries audio, not words |
| Time: zones, daylight saving | Doesn't apply |
| Errors: what the user hears, what the logs get | A failed stage: the hub prints and logs it, the node gets `failed` and says so, then «мрм↓». A lost link: the node prints it and reconnects; a phrase without a hub isn't recorded. A protocol error closes the connection with the reason on both sides. A refused token or a stale invite: the node prints why and exits, the hub logs who. A mic that sends only silence: the node says where to allow it |
| Offline: what works without internet | A node needs its hub. A hub on the same Mac or at home needs no internet to reach it |
| Users: who asked, what they may do | The node is the actor: `Actor(node="kitchen")`, proven by its token. Per-user voices come with users |
| Security: untrusted input, secrets | A token for every node, checked before the WebSocket opens; TLS at a proxy, [above](#joining). The hub keeps tokens and codes as SHA-256; a node keeps its token readable by its user only. Every message is checked against its model; frames over 64 KiB and phrases over 15 s are cut off. Nodes are trusted once connected |
| Latency: how long, against which budget | One round trip to the hub, [above](#latency): ~0 on one machine. The sounds: at once, on the node |
| Config: what is configurable | `node.toml`: `[node] name, room`, `[voice] pause, sounds`, [drivers](devices.md), the VAD and [wake word](wakeword.md#api) plugins' settings. `hub.toml`: `[hub] listen, url`. Joined nodes are the hub's state, not config |
| Tests: how we check it, evals included | The messages' models. Hub and node, each against a fake peer over a real WebSocket on localhost. End to end: a hub and a node in one test with fake mic, speaker, STT and TTS. Lost links: a proxy in the test cuts or freezes the link, idle and mid-turn, with short timeouts. Joining: a fresh, used and expired code, a name joined again. Tokens: none, unknown, another node's, the local one, a node removed while connected. Sounds: a fake speaker hears «мрр↑» on the name and on Enter, «мрм↓» when the window closes or none opens, nothing as it opens; `listen_end` after silence and an announcement, not after Enter. By hand: two terminals on a Mac; a bad network from macOS's Network Link Conditioner; the sounds with Spotify playing |
| Plugin authors: what they have to write | Nothing new: VAD and wake word plugins run on the node |

## Out of scope

- Joining from the [dashboard](dashboard.md#slices) by a QR code: slice 4. By a code Felix says aloud: later.
- What each node may do: with users and permissions.
- TLS in the hub, for a setup without a proxy: when one needs it.
- Wake word: [its own doc](wakeword.md).
- `tools` and `events`: with plugins in other languages.
- Opus: if the measured link needs it.
- Finding the hub on the local network: the invite names it.
- The messages' JSON Schema for other languages: with the first node in another language, as [0007](../adr/0007-plugins-in-any-language.md) asks.
- Barge-in: needs echo cancellation.
- Recorded sounds, a voice for the mascot: with the mascot.
- A command for a node whose link drops: with `tools`, as a job ([0004](../adr/0004-commands-run-as-jobs.md)).
