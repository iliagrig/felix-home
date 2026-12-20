# Deployment

How a role gets onto a machine: as a container image for amd64 and arm64 ([0014](../adr/0014-roles-ship-as-container-images.md)). Today: the hub's image on a VPS behind Caddy, and the node's on a Raspberry Pi at home, joined to it.

## Goal

```
server$ cd /opt/felix   # compose.yaml, hub.toml and .env, from deploy/examples/cloud-hub
server$ docker compose up -d
server$ docker compose exec hub felix invite
On the node, within 10 minutes:
  felix-node join wss://felix.srv.iliagrig.com 7KQ2-M9XD
server$ docker compose logs -f
hub-1  | felix: nodes connect to ws://0.0.0.0:8765
hub-1  | mac joined
hub-1  | mac connected
hub-1  | mac > который час
hub-1  | mac < Сейчас 14:05.
hub-1  | mac: turn 1: text in 0.31 s, first sentence in 0.31 s, first audio in 0.52 s, round trip 41 ms
```

```
mac$ uv run felix-node join wss://felix.srv.iliagrig.com 7KQ2-M9XD
felix-node: joined wss://felix.srv.iliagrig.com as mac
mac$ uv run felix-node
felix-node: connected to wss://felix.srv.iliagrig.com as mac
Say "Феликс" or press Enter: talk, a pause: done, Ctrl-D: quit
listening…
turn 1: first audio in 0.58 s
```

```
pi$ cd /opt/felix   # compose.yaml and node.toml, from deploy/examples/pi-node
pi$ docker compose run --rm node join wss://felix.srv.iliagrig.com 7KQ2-M9XD
felix-node: joined wss://felix.srv.iliagrig.com as kitchen
pi$ docker compose up -d
pi$ docker compose logs -f
node-1  | felix-node: connected to wss://felix.srv.iliagrig.com as kitchen
node-1  | Say "Феликс": talk, a pause: done
node-1  | woke: 0.84
node-1  | turn 1: first audio in 0.62 s
node-1  | still listening…
```

The timings are the voice turn's: [voice](voice.md#latency).

## Flow

```mermaid
flowchart LR
    N["felix-node<br/>at home"] == "wss://felix.srv.iliagrig.com" ==> C
    subgraph V["VPS, arm64"]
        C["Caddy<br/>TLS on 443"] -->|"127.0.0.1:8765"| H["hub container<br/>own bridge network"]
    end
    H --> G[Gladia]
    H --> E[ElevenLabs]
    H --> A[Anthropic]
```

- Caddy ends TLS with its automatic certificate and passes the WebSocket on to the hub's port, published on the server's loopback only.
- The hub checks the node's token ([joining](node.md#joining)).
- In its own bridge network, the hub can't reach the server's loopback services, Caddy's admin API among them.
- A Caddy reload closes the WebSockets; nodes reconnect within a second.
- An SSH tunnel to `127.0.0.1:8765` still works: its node joins `ws://127.0.0.1:8765`.

How an image gets built:

```mermaid
flowchart LR
    P[PR or main] --> A["amd64 runner:<br/>poe check, build, smoke test"]
    P --> R["arm64 runner:<br/>poe check, build, smoke test"]
    A -->|main only| G["ghcr.io/iliagrig/felix-hub<br/>one tag, both architectures"]
    R -->|main only| G
```

[`smoke-test.sh`](../../deploy/docker/smoke-test.sh) runs the image locked down, as compose does, with the example `hub.toml` and a state volume: `felix config check` passes, a node joins by invite and stays connected with its token, and one without is refused.

## The image

`deploy/docker/hub.Dockerfile` builds it with uv from the lockfile; uv itself stays out of the image. Layers go from the rarest change to the most frequent, so an update of our code alone pulls a few MB:

| Layer | Holds | Changes with |
|---|---|---|
| Base | `python:3.14-slim-trixie`, pinned by digest | A new digest |
| Packages | Third-party packages of the hub and the built-in plugins it runs. No node, no Silero, no dev tools | `uv.lock` |
| Models | Fetched at build by `felix prepare`: the image starts without downloads | A model's pinned revision |
| Our code | The hub, `runtime`, `sdk`, `protocol`, the plugins | Every commit |

It runs as user 10001, reads its config from `/config/felix/hub.toml`, mounted from the host, and keeps its state, the joined nodes, timers and devices, in a volume at `/var/lib/felix`. A layer whose files didn't change keeps its digest, so an update doesn't pull it: CI keeps the build cache, and model files get fixed times.

1.1 GB unpacked, 0.5 GB to pull: packages 0.58 GB, half of it lingua's language models; the embedding model 0.3 GB; our code 1 MB.

`felix prepare` starts what `felix hub` starts, so each plugin fetches its models, and exits. Keys aren't needed: a provider without its key stays off.

[`deploy/examples/cloud-hub`](../../deploy/examples/cloud-hub/) runs it: `compose.yaml` in a bridge network, locked down as [decided](#decisions), with `hub.toml` and `.env` beside it. Every step, updates included: [the guide](../guides/cloud-hub.md).

## The node on a Pi

What we build and test on; any 64-bit Pi OS machine with a USB sound device runs the same image:

| Part | Pick |
|---|---|
| Computer | Raspberry Pi 5, 2 GB, with its 27 W power supply and active cooler |
| Mic and speaker | One USB speakerphone with echo cancellation in hardware: Jabra Speak2 40 |
| OS | Raspberry Pi OS Lite, 64-bit, Docker from Docker's own repository |

`deploy/docker/node.Dockerfile` builds `ghcr.io/iliagrig/felix-node` as the hub's is built, [above](#the-image): the same base, user, paths and tags. Its packages are the node's, Silero's and the wake word's; their models ship inside them, so it has no models layer. ALSA's and PortAudio's libraries come from Debian.

```mermaid
flowchart LR
    S["Speakerphone<br/>USB"] --> D["/dev/snd"]
    D --> A["ALSA's default device<br/>ALSA_CARD names the card"]
    A --> N["felix-node<br/>container"]
```

- The container gets `/dev/snd` and the `audio` group, nothing else of the host. Pi OS Lite runs no sound server.
- `ALSA_CARD` in `compose.yaml` names the speakerphone's card, as `aplay -l` shows it. ALSA's default device then goes there and converts rates: 16 kHz in, the TTS's 24 kHz out.
- The node opens the default devices, as on the Mac: `node.toml` names no device.
- No terminal, so no keys: the word starts a phrase, and [sounds](node.md#without-a-terminal) say what the Mac prints.
- Docker starts it at boot and restarts it after a crash; `docker compose down` stops it cleanly.
- On the Mac, the word and VAD take 0.2 GB and 6% of a core; on the Pi, to measure. With the OS and Docker, ~0.5 GB of the 2.

## On our VPS

| What | Where |
|---|---|
| Docker | 29.10 and Compose 5.8, from Docker's own apt repository |
| `/etc/docker/daemon.json` | `"ip": "127.0.0.1"`: a published port listens on loopback unless it names an address. Logs rotate at 2 × 5 MB |
| `compose.yaml`, `hub.toml` | `/opt/felix` |
| Joined nodes | The `felix_state` volume |
| Keys | `/opt/felix/.env`, readable by root only |
| `/etc/caddy/Caddyfile` | `felix.srv.iliagrig.com { reverse_proxy 127.0.0.1:8765 }`, beside the server's other sites |

Docker adds a bridge for the hub and its iptables chains, and turns IP forwarding on with the `FORWARD` policy set to `DROP`. The server has no firewall and forwards nothing else, so its other services don't notice. Only Caddy faces the internet, on 80 and 443 as before.

## Latency

A hub on the VPS is closer to its providers and one round trip from home:

| From | To the VPS | Gladia, TCP connect | ElevenLabs, TCP connect |
|---|---|---|---|
| The VPS | | 105 ms | 6 ms |
| The Mac, away from home | 33–276 ms, 95 on average | 308 ms | 208 ms |
| The Mac, at home | To measure | | |

A turn through the tunnel, from a 5 s recorded phrase sent in real time five times, counted from `phrase_end` ([timings](voice.md#latency)):

| Measured on | Text | First audio |
|---|---|---|
| The hub on the VPS | 0.06–0.09 s | 0.19–0.27 s; 0.41 s on a new ElevenLabs connection |
| The node, the Mac away from home, ping 76–160 ms | | 0.34–0.40 s; 0.55 and 0.73 s when the link stalled |

- The hub hears sooner than on the Mac, where text took 0.12–0.14 s.
- The link adds 0.1–0.15 s, and its stalls up to 0.5 s.
- From home: ten spoken phrases through Caddy, to measure. TLS adds its handshake once per connection, not per turn.

## Decisions

| Question | Options | Choice, and why |
|---|---|---|
| How the hub ships | A clone and systemd · a container image · a PyPI package | An image: [0014](../adr/0014-roles-ship-as-container-images.md) |
| Base image | `python:3.14-slim` · Alpine · distroless | Slim: onnxruntime, lingua and tokenizers ship glibc wheels, which Alpine's musl can't load. Distroless has no Python 3.14 and no shell to debug in |
| Models | Downloaded at first start into a volume · in the image | In the image: it starts offline, and its state stays small. Its own layer, so updates don't pull it again |
| Network | The host's · a bridge, its port published on the server's loopback | A bridge: the hub can't reach the server's loopback services, such as Caddy's admin API. Host networking served only while the hub took tokenless nodes on loopback. Inside the bridge it listens on `0.0.0.0`: every node needs a token anyway |
| Registry | Docker Hub · GHCR | GHCR: next to the repo, CI pushes with its own token, no pull limits for public images |
| Tags | `latest` · `main` and `sha-…` · versions | `main` and `sha-…` until the first release: `main` follows the branch, `sha-…` pins a commit to roll back to |
| Building arm64 | QEMU on an amd64 runner · a native arm64 runner | Native, `ubicloud-standard-2-arm`: as fast as amd64, and the same runner runs the tests on arm64 |
| Keys | Baked in · `env_file` · Docker secrets | `env_file`: the hub reads keys from the environment ([0009](../adr/0009-config-as-typed-schema.md)). Secrets would need the hub to read files |
| Hardening | Docker's defaults · locked down | Locked down: user 10001, a read-only root, no capabilities, no new privileges. The hub writes only its state volume |
| Memory | Unlimited · `mem_limit` | 1.5 GB: the hub takes 0.8 GB idle on a Mac, and a leak mustn't starve a server's other services |
| Logs | json-file, rotated · journald | json-file, rotated in `compose.yaml`: works on any host, `docker compose logs` reads it |
| Docker on our VPS | Docker's own repo · Ubuntu's packages · Podman | Docker's own repo: the newest Docker and Compose, as Docker's docs install them, and apt updates them. Podman runs the same image |
| How the node reaches it | Open the port · an SSH tunnel · Caddy with `wss://` | Caddy at `felix.srv.iliagrig.com`: no SSH on the node, and the server already serves 443 with certificates. The tunnel was the way in before tokens |
| TLS | In the hub · at a proxy | At a proxy: [0015](../adr/0015-nodes-join-with-an-invite.md) |
| Updates | By hand · Watchtower · CI deploys | By hand: one command. Auto-updates need releases first |
| The Pi | Zero 2 W · 4 · 5 with 1 GB · 5 with 2 GB | 5 with 2 GB: the node and Docker take ~0.5 GB, so 1 GB leaves little room. A Pi 4 costs nearly as much at half the speed; a Zero 2 W's 512 MB barely fits Docker |
| Mic and speaker | A USB mic and a speaker · a mic HAT · a USB speakerphone | A speakerphone: one plug, mics made for a room, and echo cancellation in hardware, which [barge-in](node.md#out-of-scope) needs. A HAT's driver must follow every kernel |
| Sound into the container | A sound server's socket · ALSA's devices | ALSA's devices: Pi OS Lite runs no sound server, and one node needs no mixing beyond ALSA's |
| Which sound device | A setting in `node.toml` · `ALSA_CARD` | `ALSA_CARD`: ALSA's default device converts rates and works for any ALSA program, `aplay` included. The node stays unaware of devices |
| Starting at boot | A systemd unit · Docker's restart policy | Docker's: `restart: unless-stopped`, as for the hub |

## Checklist

| Concern | Answer |
|---|---|
| Languages: what the user says and hears | Doesn't apply |
| Time: zones, daylight saving | Servers run in UTC; `[hub] timezone` says the home's. Timings use each machine's own clock |
| Errors: what the user hears, what the logs get | Errors and crashes go to the container's log. Docker restarts a crashed hub, waiting longer each time, up to a minute. `docker compose run --rm hub config check` finds config errors before a restart. While the hub or Caddy is down, the node says the hub is unreachable; a refused token stops it with the reason |
| Offline: what works without internet | Nothing: a cloud hub needs internet at both ends ([overview](overview.md#where-it-runs)). The image needs none to start |
| Users: who asked, what they may do | Each node proves who it is with the token it got by joining ([node](node.md#joining)) |
| Security: untrusted input, secrets | Only Caddy faces the internet, with TLS; the hub refuses a node without its token. The container runs locked down in its own network, [above](#decisions). Keys live in a root-only file on the server, never in the image or the repo. The state volume holds only the tokens' hashes |
| Latency: how long, against which budget | One round trip from home on top of the [voice turn](voice.md#latency), while STT and TTS get closer: [above](#latency) |
| Config: what is configurable | `hub.toml` and `.env` beside `compose.yaml`, `[hub] url` the proxy's address; the image tag; the proxy's site. On the Pi: `node.toml` and `ALSA_CARD` beside its `compose.yaml` |
| Tests: how we check it, evals included | CI on amd64 and arm64: `poe check`, then each image built and smoke-tested on each, tokens included; the node's joins the hub's and starts without a sound card. By hand: the hub on the VPS, ten phrases from the Pi through Caddy, its CPU and memory from `docker stats` |
| Plugin authors: what they have to write | A plugin fetches its models when its provider starts, so `felix prepare` bakes them in. At runtime the file system is read-only. A Python plugin outside the repo gets a derived image ([0014](../adr/0014-roles-ship-as-container-images.md)) |

## Out of scope

- Setting up the Pi itself: the OS, Wi-Fi and Docker are steps in its guide, `docs/guides/pi-node.md`, written with the code.
- Releases, version tags and auto-updates.
- Deploying from CI.
- Backups: losing the state volume only means the nodes join again.
- Monitoring.
