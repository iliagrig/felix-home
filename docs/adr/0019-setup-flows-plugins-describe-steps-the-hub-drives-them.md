# 0019. Setup flows: plugins describe the steps, the hub drives them

- **Status:** Proposed
- **Date:** 2026-12-20

## Context

- Plugins need a person once: Tuya a QR scanned in its app, Spotify a login in the browser and a speaker per room.
- Today each plugin ships its own CLI, `felix-tuya link`, run on the machine where the plugin runs: at home, out of reach from a hub on a VPS.
- A web dashboard is coming for people who never open a terminal ([overview](../architecture/overview.md)). Setup written for the terminal would be written again for it.
- Keys a setup yields belong on the role that uses them ([0018](0018-devices-behind-one-port-on-the-role-that-reaches-them.md)).
- Nodes dial the hub; nothing dials a node ([node](../architecture/node.md#decisions)).

## Decision

```mermaid
flowchart LR
    I["Interfaces<br/>felix setup, the dashboard"] -->|felix.admin.v1| H["Hub<br/>drives, relays"]
    H --> R["The role that runs the plugin<br/>runs its flow, keeps its keys"]
```

- A plugin that needs a person declares a **setup flow** in `felix-sdk`: one coroutine that shows steps and gets answers.
- Steps are data of four kinds, `form`, `wait`, `done` and `failed`, so any interface can draw them.
- A flow runs on the role whose config enables the plugin. The hub drives it and relays its steps; secrets it yields stay on that role.
- Interfaces are clients of the hub over a second subprotocol on its port, `felix.admin.v1`. `felix setup <plugin>` is the first; the dashboard comes second, with the same messages.
- Plugins ship no CLIs of their own.

How it works: [setup](../architecture/setup.md).

## Consequences

- **Gain:** a plugin's setup is written once, for the terminal and the dashboard alike.
- **Gain:** everything is set up from the hub, also a node at home behind NAT.
- **Gain:** the hub's admin channel exists before the dashboard needs it.
- **Cost:** the setup messages and step kinds are public API under semver, in `felix-sdk` and `felix-protocol`.
- **Cost:** a step needs a live hub, and a node's flow needs that node online.
- **Cost:** a step richer than the four kinds waits for a new kind in every interface.

## Alternatives

| Option | Why not |
|---|---|
| A CLI per plugin, as `felix-tuya link` | Runs only where the plugin is; the dashboard writes it again |
| Home Assistant's config flows: step methods, a state machine | Built for stateless HTTP requests; one live connection lets a flow read top to bottom |
| Plugins ship their own web pages | Ties plugins to one UI; a terminal can't show them |
| Keys and choices only in config and `.env` | No QR, login or choice from a list; someone edits files on each machine |
| Interfaces talk to each role directly | Nothing dials a node; an interface would need every address |
