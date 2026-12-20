# 0021. Remote access: hubs dial Felix Cloud, which passes TLS through

- **Status:** Proposed
- **Date:** 2026-12-20

## Context

- People who never open a terminal need a page for Felix: setup, rooms, later chat and settings.
- Most hubs sit at home behind NAT. A page served over https can't open `ws://` to a home network, and nothing reaches in from outside.
- Self-hosting is about keeping the home's data at home. Setup steps carry codes, logins and keys ([0019](0019-setup-flows-plugins-describe-steps-the-hub-drives-them.md)).
- Hosted hubs with a subscription are the goal, and self-hosted hubs must work as well through the same service.
- Today TLS ends at a proxy in front of the hub ([0015](0015-nodes-join-with-an-invite.md)).

## Decision

```mermaid
flowchart LR
    B[Browser] --> R["Felix Cloud's router<br/>routes by name, never decrypts"]
    R ==> H["Any hub: at home, on a VPS, hosted<br/>serves the page, ends TLS"]
    B -. at home, or one's own domain .-> H
```

- **The hub serves the dashboard** on its port: the same page at home, behind one's own domain, and through the cloud.
- **A linked hub dials Felix Cloud** and keeps a tunnel open. It gets an address, `<id>.hub.<domain>`, and the router streams each connection to that name through the tunnel.
- **The router never ends TLS for a hub's name.** The hub holds its own certificate and ends TLS itself on that path; behind a proxy and at home, 0015 holds.
- **People sign in to the cloud with an account.** A hub trusts it for who someone is, only for its own account. Pairing by code stays.
- **Hosted hubs** run the same image, one container per home, linked and tunneled the same way.
- The cloud is optional: a hub without it loses nothing it has today.

How it works: [dashboard](../architecture/dashboard.md), [cloud](../architecture/cloud.md).

## Consequences

- **Gain:** a hub behind NAT is reachable from anywhere, with no port to open.
- **Gain:** for a self-hosted hub, our servers see names and byte counts, never the home's data.
- **Gain:** one path for self-hosted and hosted hubs: the router doesn't care where a hub runs.
- **Gain:** homes keep working when the cloud is down; only remote access stops.
- **Cost:** we run a service: uptime, abuse, Let's Encrypt's limits per domain.
- **Cost:** the hub learns TLS, certificates and a tunnel.
- **Cost:** an offline hub's address shows the browser's error, not our page.
- **Cost:** a hosted hub's data is on our servers, by nature.

## Alternatives

| Option | Why not |
|---|---|
| The cloud ends TLS and relays admin messages | Simpler, but every home's codes and keys pass our servers in clear: what self-hosters leave clouds for |
| A central page that connects to the hub itself | An https page can't open `ws://` to a home network; works only for hubs with their own domain |
| No cloud: port forwarding, a VPN, Tailscale | Fine for some enthusiasts and still possible; no path to hosted hubs or a one-click start |
| The cloud dials the hubs | Homes sit behind NAT |
| One hub process for many homes | A second code path that self-hosters never run |
