# 0018. Devices behind one port, on the role that reaches them

- **Status:** Proposed
- **Date:** 2026-12-19

## Context

- Local protocols such as Tuya's need a machine on the home network. The hub may be on a VPS ([0001](0001-hub-and-nodes-are-roles.md)).
- Homes mix vendors: Tuya, Hue, Zigbee. Phrases and replies shouldn't be written once per vendor ([0013](0013-plugins-return-data-hub-picks-words.md)).
- Devices need keys, which shouldn't leave the home.
- [node](../architecture/node.md#capabilities) planned the smart home as commands run on a node, over `tools`.

## Decision

```mermaid
flowchart LR
    S["skill devices<br/>phrases, replies"] --> R["Hub registry<br/>device → node"]
    R -->|devices messages| N["Node at home<br/>drivers: tuya, …"]
    R --> L["Drivers on the hub,<br/>when it's at home"]
```

- A vendor's plugin is a **driver**: a provider of the `DeviceDriver` port in `felix-sdk`. It lists devices and sets their state; it has no phrases.
- One skill, `devices`, owns the commands, examples and replies for every vendor.
- A driver runs on the role whose config enables it. Every enabled driver runs at once.
- A node serves its drivers to the hub through `devices` messages, not commands over `tools`.
- The hub keeps a registry of each device and its node, across restarts.

How it works: [devices](../architecture/devices.md).

## Consequences

- **Gain:** a vendor is one driver; every phrase and language works with it.
- **Gain:** keys stay on the machine that uses them.
- **Gain:** hub at home or on a VPS is still a config change.
- **Cost:** the node grows: drivers with state and network access run on it.
- **Cost:** a node that's off takes its devices with it; Felix says so.
- **Cost:** the `devices` messages are public API under semver.

## Alternatives

| Option | Why not |
|---|---|
| The hub reaches the home through a VPN | Plumbing for every user; UDP discovery doesn't cross it |
| Vendors' cloud APIs only | Every command through someone's servers; nothing local |
| A driver's own commands, over `tools` | Phrases and replies once per vendor |
| One driver per port, as [0008](0008-providers-with-fallbacks.md) | Homes mix vendors |
