# Overview

Nodes in rooms hear and speak, one hub understands and acts, plugins do everything specific. This is the target; today a hub tells the time here or in a city and the date, counts days to a date, calculates, tells the weather, sets, checks and cancels timers and alarms, and switches [devices](devices.md), typed or spoken through a node, matching phrases by meaning.

## Context

```mermaid
flowchart LR
    U((User)) -- speaks, hears --> N["Nodes<br/>speakers in rooms"]
    U -- types, taps --> A["Dashboard<br/>in a browser"]
    N <--> H[Hub]
    A <--> H
    A <-. from anywhere .-> F["Felix Cloud<br/>optional"] <-.-> H
    H <--> D["Devices<br/>lights, plugs, media"]
    H <-. optional .-> C["Cloud AI<br/>STT, LLM, TTS"]
    H <--> X["Plugins in other processes<br/>any language, any machine"]
```

## Parts

| Part | Does | Package | Decided in |
|---|---|---|---|
| Node | [Wake word](wakeword.md), voice detection, audio in and out, local [devices](devices.md) | `felix-node` | [0001](../adr/0001-hub-and-nodes-are-roles.md) |
| Hub | The kernel: dialog, agent, commands and [jobs](jobs.md), events, config | `felix-hub` | [0002](../adr/0002-microkernel.md) |
| Plugins | Everything specific: skills such as [weather](weather.md), speech and LLM providers, devices, notifiers | `plugins/<kind>/<name>` | [0002](../adr/0002-microkernel.md) |
| Runtime | What hub and node set up alike: plugins, the config, logging, state | `felix-runtime` | [node](node.md#decisions) |
| [Dashboard](dashboard.md) | Felix in a browser: pairing, setup, later chat and settings | `web/dashboard`, served by `felix-hub` | [0021](../adr/0021-remote-access-hubs-dial-felix-cloud-which-passes-tls-through.md), [0022](../adr/0022-web-in-typescript-react-and-vite-beside-uv.md) |
| [Felix Cloud](cloud.md) | Any hub's address from anywhere, sign-in; hosted hubs later | Its own service | [0021](../adr/0021-remote-access-hubs-dial-felix-cloud-which-passes-tls-through.md) |
| `sdk` | Plugin API for Python | `felix-sdk` | [0007](../adr/0007-plugins-in-any-language.md) |
| `protocol` | The contract for every language and machine | `felix-protocol` | [0007](../adr/0007-plugins-in-any-language.md) |

## Inside the hub

```mermaid
flowchart LR
    S["STT<br/>speech → text"] --> I{Intents}
    I -->|sure| C["Commands<br/>run as jobs"]
    I -->|not sure| A["Agent<br/>LLM loop"]
    A --> C
    C <--> X[Plugins]
    C -- data --> R["Replies<br/>data → words"]
    R --> T["TTS<br/>words → speech"]
    A -- words --> T
    X -. events .-> E[Event bus]
    E -.-> X
```

- Plugins return data and never words. The hub says it in the user's language, so a new language is added once, for all plugins.
- Every stage streams, so Felix starts speaking before the answer is complete ([0005](../adr/0005-streaming-voice-pipeline.md)).
- Frequent phrases take the fast path; the [agent](agent.md) handles the rest ([0012](../adr/0012-intents-by-meaning-agent-fallback.md), [0006](../adr/0006-agent-loop-over-commands.md)).

## A turn

```mermaid
sequenceDiagram
    actor U as User
    participant N as Node
    participant H as Hub
    participant P as Plugin
    U->>N: what time is it
    N->>H: audio, from the wake word on
    Note over H: STT → text and language<br/>intents → clock.now
    H->>P: clock.now
    P-->>H: {"time": "2026-12-13T13:05:00Z"}
    Note over H: replies → "It's 14:05." in the user's language<br/>TTS → audio
    H-->>N: audio
    N-->>U: It's 14:05.
```

## Where it runs

Roles are processes, so one config picks the topology.

| Topology | Hub | Nodes | Offline |
|---|---|---|---|
| All in one | Laptop | Same laptop | With local providers |
| Home server | Server at home | Raspberry Pi in rooms | With local providers |
| Cloud hub | VPS | Raspberry Pi in rooms | No |

How a role gets onto a machine: [deployment](deployment.md).

## Across the system

Answers every part shares; a design only adds what is specific to it.

| Concern | Answer |
|---|---|
| Languages | The user speaks any supported language and hears the same one back. Plugins are language-free: data, plus English examples for matching |
| Time | Data carries instants in UTC; replies say them in the home time zone |
| Errors | Every command ends in an outcome. The hub words failures; crashes go to the log |
| Offline | A home hub with local providers works without internet ([0008](../adr/0008-providers-with-fallbacks.md)) |
| Users | Every command carries its actor. Permissions get their own ADR |
| Security | In-process plugins are trusted code. Secrets come from the environment, never the config file ([0009](../adr/0009-config-as-typed-schema.md)) |
| Latency | One second from the end of speech to the first sound ([0005](../adr/0005-streaming-voice-pipeline.md)) |
| Config | One file, checked against a schema composed from every plugin's: [config](config.md), [0009](../adr/0009-config-as-typed-schema.md) |
| Tests | Unit tests on fakes, end-to-end tests, and evals for intents and speech |

All decisions: [ADR index](../adr/README.md).
