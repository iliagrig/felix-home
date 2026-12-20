# Repository

## Layout

A folder appears with its first code. The tree shows the target.

```
felix-home/
├── packages/                 # platform
│   ├── sdk/                  # plugin API: ports, commands, events, test fakes
│   ├── protocol/             # messages among hub, nodes, plugins + JSON Schema for other languages
│   ├── runtime/              # plugins, config, logging and state, for hub and node
│   ├── hub/                  # kernel: dialog, agent, jobs, state
│   └── node/                 # audio, wake word, local devices
├── plugins/                  # everything swappable, one package each
│   ├── skill/                # clock, timers, weather, home, music
│   ├── stt/                  # gladia, faster-whisper
│   ├── tts/                  # elevenlabs, piper
│   ├── vad/                  # silero
│   ├── llm/                  # anthropic, ollama
│   ├── embedding/            # fastembed
│   ├── langid/               # lingua
│   ├── wakeword/             # livekit: runs a baked wake word model
│   ├── device/               # tuya
│   ├── music/                # spotify
│   ├── notify/               # phone push, messengers
│   └── media/                # mpv
├── web/                      # TypeScript, one pnpm workspace
│   ├── brand/                # the palette, the cat, the house: the look the others import
│   ├── dashboard/            # Felix in a browser: React + Vite, built into felix-hub
│   └── site/                 # the landing site: Astro, static
├── training/                 # tools that make our models, Apache-2.0, each its own uv project
│   └── wakeword/             # wake words: rate, bake, train, calibrate
├── deploy/
│   ├── docker/               # hub and node images, amd64 + arm64
│   └── examples/             # cloud-hub, home-server, all-in-one
├── docs/
│   ├── architecture/         # how each part works, one doc per part
│   ├── adr/                  # decision records
│   ├── guides/               # install, write a plugin
│   ├── assets/               # images for the README and docs
│   └── reference/            # config and protocol, generated
├── evals/
│   ├── agent/                # phrase → commands run, reply language, time to first sentence
│   ├── intents/              # phrase → expected command, per language
│   ├── langid/               # phrase → its language
│   ├── stt/                  # FLEURS clips → WER, language, latency, VAD cut-offs
│   └── wakeword/             # held-out clips → misses, false alarms an hour, thresholds
├── tests/                    # cross-package: repo conventions, end-to-end
├── .github/                  # CI
└── .claude/                  # Claude Code skills and hooks
```

### Inside an app (`hub`, `node`)

```
packages/hub/
├── pyproject.toml
├── src/felix_hub/
│   ├── domain/               # entities, events, rules; no I/O
│   ├── application/          # use cases, dialog pipeline, internal ports
│   ├── adapters/             # SQLite, WebSocket, HTTP, CLI
│   └── bootstrap.py          # composition root: config → plugins → object graph
└── tests/
```

Each layer imports only the layers below it: `bootstrap → adapters → application → domain`.

## Naming

| Folder | Distribution | Import |
|---|---|---|
| `packages/<name>` | `felix-<name>` | `felix_<name>` |
| `plugins/<kind>/<name>` | `felix-<kind>-<name>` | `felix_<kind>_<name>` |
| `training/<name>` | `felix-training-<name>` | `felix_training_<name>` |

Example: `plugins/device/tuya` → `felix-device-tuya` → `felix_device_tuya`.

## Dependency rules

Arrow = may import.

```mermaid
flowchart TD
    hub --> sdk
    hub --> runtime
    hub --> protocol
    node --> sdk
    node --> runtime
    node --> protocol
    runtime --> sdk
    sdk --> protocol
    plugins["plugins/*"] --> sdk
```

- `hub` and `node` never import each other; they talk only through `protocol`. What both need, such as loading plugins and config, lives in `runtime`.
- Apps load plugins through entry points, never by import.
- `sdk` and `protocol` are public contracts: strict semver.

## Enforcement

| Rule | Checked by |
|---|---|
| Dependency rules, layers | import-linter, contracts in `pyproject.toml` |
| Naming, typed packages, license, import-linter coverage, relative links in docs, ADR numbering, index and updates, what images install | `tests/repo/` |
| Style, types | ruff, mypy `--strict` |
| The web: style, types, tests, the build, the site's links | Biome, `tsc`, Vitest, Vite, `astro check`, `site/scripts/links.ts`: `poe web-check` |
| Training tools: Apache-2.0, their own lockfile, their types and tests | `tests/repo/`, `poe training` in each tool's environment |
| No phrase runs the wrong command | `evals/intents/` |
| Everything passes on amd64 and arm64; images start locked down and take a node | CI on both, [`smoke-test.sh`](../../deploy/docker/smoke-test.sh) |
| `main` only through PRs with green CI, rebase merge | GitHub ruleset on `main` |
| Docs updated in the same commit | `sync-docs` skill; a Claude Code hook rejects commits it hasn't approved |

A new package adds its contracts in the same change. All checks: `uv run poe check`.
