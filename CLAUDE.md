# CLAUDE.md

**Felix Home** is a self-hosted voice assistant platform (a smart speaker). One hub, nodes in rooms, everything else is a plugin.

| Name | Used for |
|---|---|
| Felix Home | The project and its repo, `felix-home` |
| `felix-*` | Its packages; `felix` and `felix-node` are its commands |
| Felix | The assistant: its voice, its wake word, how users address it |

## Repository

Layout, naming and dependency rules: [docs/architecture/repository.md](docs/architecture/repository.md).

| Command | Does |
|---|---|
| `uv sync` | Install all packages and tools |
| `uv run poe check` | Everything CI runs: style, types, dependency rules, tests, evals |
| `uv run poe evals-stt` | Speech evals on FLEURS: needs keys, costs provider minutes |
| `uv run poe evals-agent` | Agent evals on the installed skills: needs keys, costs cents |
| `uv run poe fmt` | Format and autofix |
| `uv run poe web` | Build the dashboard, which `felix hub` then serves, and the site: needs Node |
| `uv run felix hub` | Run the hub: nodes connect to it and Felix answers them |
| `uv run felix-node` | With the hub running, talk to Felix aloud: say «Феликс» or press Enter, then speak; a pause ends the phrase |
| `uv run felix chat` | Talk to Felix in text, one phrase per line |
| `uv run felix setup` | With the hub running, list the plugins to set up; `felix setup tuya` links Smart Life lights and plugs |
| `uv run felix dashboard` | With the hub running, pair this machine's browser with it and open the dashboard |
| `cd training/wakeword && uv run felix-wakeword rate Ф+еликс` | Rate a wake word; `bake` writes its model, `train` fine-tunes it |

## Design before code

A change to behavior or an API starts as a design the user approves. A typo or a rename doesn't need one.

1. Write the design as the branch's first commit and open the PR as a draft. Docs follow the system's parts, not features: a change to a part extends its doc in `docs/architecture/`; only a new part gets a new doc, from the [template](docs/architecture/template.md).
2. Discuss it until the user approves. A decision that is costly to revert also gets an [ADR](docs/adr/README.md).
3. Code follows the design. If the code needs a decision the design doesn't cover, stop and ask; don't decide and report afterwards.
4. Once merged, the doc describes how that part works and stays current like any other doc.

## Branches

`main` takes changes only through PRs with green CI, merged by rebase. It never takes a direct push or a force push.

1. Branch from an up-to-date `main`: `<type>/<topic>` with a commit type, e.g. `feat/timers`, `docs/adr-foundations`.
2. Commit on the branch as described in [Commits](#commits).
3. Push the branch and open a PR: what changed, why, how to check it. A design opens it as a draft; mark it ready when the code is done.

A branch holds one finished piece of work, sliced vertically: behavior you can run, not a layer nobody calls yet. It lives hours to a couple of days; if it grows longer, split it.

## Commits

Commit on your own, without asking, each time a logical change is done and `uv run poe check` passes.

1. Stage by path. Never `git add -A` or `git add .`.
2. Run the `sync-docs` skill: it updates the docs for the staged change and approves it.
3. Commit in a separate command. A hook rejects commits that `sync-docs` hasn't approved.

### Format

[Conventional Commits](https://www.conventionalcommits.org): `<type>(<scope>): <summary>`

```
feat(skill-timers): announce elapsed timers on the node that set them

The user may have left the room, but that node is the only place
we know they were.
```

| Type | For |
|---|---|
| `feat` | New behavior for users or plugin authors |
| `fix` | Bug fix |
| `refactor` | Code change, same behavior |
| `perf` | Faster or lighter, same behavior |
| `test` | Tests only |
| `docs` | Docs, ADRs, comments only |
| `build` | Packaging, dependencies, workspace |
| `ci` | CI workflows |
| `chore` | Anything else |

- **Scope**: the package or plugin, e.g. `sdk`, `protocol`, `hub`, `node`, `skill-timers`, `device-tuya`. Omit it when the change spans several.
- **Summary**: imperative, lowercase, no period, at most 72 characters including the prefix.
- **Body**: only when the *why* isn't obvious. Wrap at 72.
- **Breaking change** in `sdk` or `protocol`: `feat(sdk)!: …` plus a `BREAKING CHANGE:` footer.

### Size

One commit, one logical change.

- If the summary needs "and" to join two changes, make two commits.
- Tests and doc updates go in the same commit as the change they cover.
- Refactoring and behavior changes go in separate commits, refactoring first.
- Every commit passes `uv run poe check`, so any commit can be checked out or bisected.
- A lockfile change goes with the `pyproject.toml` change that caused it.

## Writing

**Maximum meaning, minimum words.** Nobody reads walls of text. Show instead of telling. Cut whatever the reader won't miss.

This applies to everything that isn't code: docs, README, ADRs, docstrings, comments, commit messages, PR descriptions, and your chat replies.

### Use the most visual form that fits

| Content | Form |
|---|---|
| Architecture, flows, dependencies | Mermaid `flowchart` |
| Interactions over time | Mermaid `sequenceDiagram` |
| States and transitions | Mermaid `stateDiagram-v2` |
| Comparisons, options, mappings | Table |
| Steps, facts, rules | List |
| Config or API usage | Code snippet |
| Reasoning that fits none of the above | Prose, at most 3 sentences per paragraph |

### Rules

- **Shortest form that keeps the meaning.** If a word, sentence or section can go without losing meaning, delete it.
- **Point first.** Lead with the answer or conclusion, then the details.
- **No filler.** No intros ("This document describes…"), recaps, restated headings, obvious caveats or hype words.
- **One fact, one place.** Link to a fact instead of repeating it.
- **Comments say *why*, never *what*.** If code needs a *what*, improve the names instead.
- **Keep diagrams small.** One idea per diagram, about 12 nodes at most. Split a diagram rather than grow it. Every diagram must render on GitHub.

### Before finishing any text

1. What can I delete without losing meaning? Delete it.
2. Which paragraph should be a list, table or diagram? Convert it.
3. Can a reader get the point in 30 seconds?

## Language

All repository content is in English.
