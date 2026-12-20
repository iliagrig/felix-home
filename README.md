<p align="center">
  <img src="docs/assets/banner.svg" alt="Felix Home: a self-hosted voice assistant" width="880">
</p>

<p align="center">
  <a href="https://github.com/iliagrig/felix-home/actions/workflows/ci.yml"><img src="https://github.com/iliagrig/felix-home/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-AGPL--3.0-blue" alt="License: AGPL-3.0"></a>
  <img src="https://img.shields.io/badge/python-3.14-3776ab?logo=python&logoColor=white" alt="Python 3.14">
  <a href="https://github.com/astral-sh/uv"><img src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/uv/main/assets/badge/v0.json" alt="uv"></a>
  <img src="https://img.shields.io/badge/status-early%20development-orange" alt="Status: early development">
</p>

**A voice assistant you run yourself.** Say "Felix" and ask for a timer, an alarm, the weather or anything else: skills handle everyday requests, an LLM the rest. Felix answers in the language you spoke.

<p align="center">
  <a href="#try-it">Try it</a> · <a href="#under-the-hood">Under the hood</a> · <a href="#plugins">Plugins</a> · <a href="#roadmap">Roadmap</a>
</p>

## Talk to it

Real answers from `felix chat`:

| You say | Felix answers |
|---|---|
| What time is it in Tokyo? | It's 1:45 AM in Tokyo. |
| Set a timer for ten minutes | Timer set for 10 minutes. |
| How much time is left? | 10 minutes left. |
| What's 15 percent of 2400? | 15% of 2,400 is 360. |
| Wake me up tomorrow at 7 am | Alarm set for tomorrow at 7:00 AM. |
| Какая погода в Вене? | Вена: сейчас 10 °C, пасмурно, вероятность осадков 13%. |
| Сколько дней до Нового года? | До 1 января 14 дней. |
| Кто написал «Войну и мир»? | «Войну и мир» написал Лев Толстой. |

## Why Felix

- **Yours.** Runs on a laptop, a home server or a VPS. You choose the speech and AI providers.
- **Fast.** About 1 s from your last word to its first sound. Everyday requests are matched on your machine in ~2 ms.
- **Smart.** What the skills don't cover, an LLM agent answers, for about $0.0001 a request.
- **Conversational.** Ask a follow-up without saying "Felix" again. Each room keeps its own conversation.
- **Room-aware.** A timer rings in the room that set it. An alarm whose room is offline rings in another.
- **Bilingual.** Russian and English today; a new language is added once, for every skill.
- **Open.** Speech, AI, skills and devices are plugins. AGPL-3.0, with the plugin API under Apache-2.0.

## Try it

Needs [uv](https://docs.astral.sh/uv/). Text chat works without keys. Voice needs `GLADIA_API_KEY` and `ELEVENLABS_API_KEY` in `.env`, the agent `ANTHROPIC_API_KEY`.

```sh
git clone https://github.com/iliagrig/felix-home && cd felix-home
uv sync
uv run felix chat    # type "what time is it"; the first run downloads a 270 MB model
uv run felix hub     # to talk aloud: the hub, then in a second terminal…
uv run felix-node    # …a node: say "Felix" or press Enter, then speak
```

On a server: [run the hub in Docker](docs/guides/cloud-hub.md).

Lights and plugs on Tuya or Smart Life: `[plugins.tuya]` in the home node's `node.toml`, then `uv run felix setup tuya` on the hub's machine ([devices](docs/architecture/devices.md)).

## Under the hood

Nodes in rooms hear and speak, one hub understands and acts:

```mermaid
flowchart LR
    subgraph Node["Node · in a room"]
        W["Wake word<br/>«Феликс»"]
        S[Speaker]
    end
    subgraph Hub
        STT["Speech → text"] --> I{Intents}
        I -->|sure| K[Skills]
        I -->|not sure| A[LLM agent]
        A --> K
        K --> R[Reply]
        A --> R
        R --> TTS["Text → speech"]
    end
    W -->|audio| STT
    TTS -->|audio| S
```

| Choice | What it gives | Read |
|---|---|---|
| Every stage streams | Felix speaks before the answer is complete: 0.95–1.08 s from the last word to the first sound, measured live | [voice](docs/architecture/voice.md#latency), [0005](docs/adr/0005-streaming-voice-pipeline.md) |
| Intents by meaning | Multilingual embeddings on the CPU match everyday phrases without an LLM call | [intents](docs/architecture/intents.md), [0012](docs/adr/0012-intents-by-meaning-agent-fallback.md) |
| The agent calls the same commands | Claude Haiku 5.5 uses skills as tools: no wrong command in 200 eval turns, first sentence in 0.6 s | [agent](docs/architecture/agent.md), [0006](docs/adr/0006-agent-loop-over-commands.md) |
| Plugins return data, the hub picks words | One language pack serves every plugin | [0013](docs/adr/0013-plugins-return-data-hub-picks-words.md) |
| Our own wake word | A «Феликс» model trained in this repo on commercially clean data | [wake word](docs/architecture/wakeword.md), [0016](docs/adr/0016-wake-words-baked-and-rated-per-word.md) |
| Commands run as jobs | Timers and alarms survive a hub restart and ring on the node that set them | [jobs](docs/architecture/jobs.md), [0004](docs/adr/0004-commands-run-as-jobs.md) |
| Typed config | One file, checked against a schema composed from every plugin's | [config](docs/architecture/config.md), [0009](docs/adr/0009-config-as-typed-schema.md) |
| Microkernel, ports and adapters | The hub is a small core; providers and skills plug into its ports | [0002](docs/adr/0002-microkernel.md), [0003](docs/adr/0003-ports-and-adapters.md) |

How it's kept that way:

- `mypy --strict` and Ruff on the platform and every plugin.
- 6 import contracts guard the architecture: plugins import only the SDK, layers only downward.
- 1,300+ tests. Intent evals run in CI: a wrong command fails the build.
- CI on native amd64 and arm64 runners; the hub's Docker image is built for both.
- Design first: 17 [ADRs](docs/adr/README.md) and a doc per part, kept current with the code.

## Plugins

Each row is a plugin and can be swapped: [write one](docs/guides/write-a-plugin.md).

| Does | Plugin | Runs on |
|---|---|---|
| Wake word | Our own «Феликс» model on [livekit-wakeword](plugins/wakeword/livekit) | Node |
| Voice activity | [Silero VAD](plugins/vad/silero) | Node |
| Speech to text | [Gladia](plugins/stt/gladia) | Cloud |
| Language | [Lingua](plugins/langid/lingua) | Hub |
| Intents | Multilingual embeddings on [fastembed](plugins/embedding/fastembed) | Hub |
| Agent | [Claude](plugins/llm/anthropic) Haiku 5.5 | Cloud |
| Text to speech | [ElevenLabs](plugins/tts/elevenlabs) | Cloud |
| Skills | [Clock](plugins/skill/clock), [timers](plugins/skill/timers), [alarms](plugins/skill/alarms), [weather](plugins/skill/weather), [calculator](plugins/skill/calculator), [devices](plugins/skill/devices), [music](plugins/skill/music) | Hub |
| Devices | [Tuya and Smart Life](plugins/device/tuya): the home network, the cloud as fallback | Node at home |
| Music | [Spotify](plugins/music/spotify): its Connect speakers, one for each node | Cloud |

## Roadmap

- [x] Hub and nodes over WebSocket; the hub in Docker for amd64 and arm64
- [x] Our own wake word «Феликс», [trained in this repo](training/wakeword)
- [x] Skills: time and dates, timers, alarms, weather, calculator
- [x] LLM agent for everything else, with follow-ups without the wake word
- [ ] Node on a Raspberry Pi with a speakerphone
- [ ] Devices: lights and plugs
- [ ] Music
- [ ] Local providers, to run offline
- [ ] [Dashboard](docs/architecture/dashboard.md) in the browser, from anywhere through [Felix Cloud](docs/architecture/cloud.md)

## Develop

```sh
uv run felix config check  # checks ~/.config/felix/hub.toml
uv run poe check           # everything CI runs; needs Node for web/
uv run poe web             # builds the dashboard that felix hub serves, and the site
uv run poe evals-stt       # speech evals on FLEURS; needs GLADIA_API_KEY
uv run poe evals-agent     # agent evals on the installed skills; needs ANTHROPIC_API_KEY
```

Docs: [architecture](docs/architecture/overview.md), [repository layout](docs/architecture/repository.md), [decisions](docs/adr/README.md).

## License

[AGPL-3.0](LICENSE), except the plugin contracts `sdk` and `protocol`: [Apache-2.0](packages/sdk/LICENSE). [Why](docs/adr/0011-agpl-platform-apache-contracts.md).

Weather data by [Open-Meteo.com](https://open-meteo.com), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
