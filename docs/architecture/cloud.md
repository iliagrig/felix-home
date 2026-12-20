# Felix Cloud

Our service around the hubs: it gives any hub an address on the internet and signs people in, and later runs hubs for those who want none of their own ([0021](../adr/0021-remote-access-hubs-dial-felix-cloud-which-passes-tls-through.md)). Optional: a hub without it loses nothing it has today.

## Goal

Slice 2, a hub at home behind NAT:

```
home$ felix cloud link
Open within 10 minutes and sign in:
  https://app.felixhome.iliagrig.com/link/7KQ2-M9XD
felix: linked: https://k7x2m9qd.hub.felixhome.iliagrig.com
```

From anywhere, `https://k7x2m9qd.hub.felixhome.iliagrig.com` → «Sign in with Felix Cloud» → the [dashboard](dashboard.md) of the hub at home. `app.felixhome.iliagrig.com` lists the account's hubs, online or not.

Slice 7, a hosted hub: `app.felixhome.iliagrig.com` → **Create a home** → `https://q4w8x2ze.hub.felixhome.iliagrig.com` → **Add a room** → `felix-node join wss://q4w8x2ze.hub.felixhome.iliagrig.com 4F9A-2KQX` on the Pi.

## Flow

```mermaid
flowchart LR
    B[Browser] -->|"TLS for k7x2m9qd.hub"| R["Router<br/>reads the name, not the data"]
    R ==>|"the tunnel it dialed"| H1["Hub at home<br/>ends TLS itself"]
    R ==>|"the tunnel it dialed"| H2["Hosted hub<br/>on our servers"]
    B -->|app.felixhome.iliagrig.com| A["Accounts<br/>sign-in, hubs"]
    H1 -.->|"control: link, sign-in"| A
```

| Part | Does | Slice |
|---|---|---|
| Router | Takes 443 and 80 for `*.hub.felixhome.iliagrig.com`, and streams each connection into its hub's tunnel by name. Never ends TLS for a hub's name | 2 |
| Accounts | Sign-in, each account's hubs, linking | 2 |
| `app.felixhome.iliagrig.com` | The account's page: its hubs, linking one, later creating one | 2 |
| Hosting | A container per home, our AI keys, the plugin catalog | 7 |

### The tunnel

```mermaid
sequenceDiagram
    participant H as Hub at home
    participant R as Router
    participant B as Browser
    H->>R: WebSocket felix.tunnel.v1, the hub's credential
    Note over H,R: one tunnel, kept open, redialed with backoff
    B->>R: TCP 443, ClientHello for k7x2m9qd.hub.felixhome.iliagrig.com
    R->>H: open stream 7
    Note over B,H: bytes both ways: TLS between the browser and the hub
    H-->>B: the page, felix.admin.v1
```

- The hub gets its certificate from Let's Encrypt by HTTP-01: the router passes port 80 of the hub's name through the tunnel too. The key never leaves the hub.
- Any traffic on the hub's port passes: the page, `felix.admin.v1`, and nodes with `felix.v1`. A node at home still joins the hub's home address; the cloud's is for a node elsewhere.

### Signing in

```mermaid
sequenceDiagram
    participant B as Browser
    participant H as Hub
    participant A as Accounts
    B->>H: GET /, no cookie
    H-->>B: the page: «Sign in with Felix Cloud»
    B->>A: /authorize?hub=k7x2m9qd&state=…
    Note over A: signed in, and the account owns this hub
    A-->>B: back to the hub's /auth/callback?code=…
    B->>H: /auth/callback?code=…&state=…
    H->>A: the code, over the tunnel's control stream
    A-->>H: ilia, the owner
    H-->>B: the cookie that pairing gives
```

- The hub trusts the cloud for who someone is, and only for its own account. Pairing by code keeps working, with or without the cloud.
- The code is good once, for a minute, and only for the hub it names.

## API

On the hub:

```sh
felix cloud link      # once: sign in, and the hub gets its address and dials the cloud
felix cloud           # the address, and whether the tunnel is up
felix cloud unlink    # the address stops working; the account forgets the hub
```

- The link is state, not config: `cloud.json` holds the hub's id, credential and address, its user's eyes only; its certificate sits beside it.
- `felix.tunnel.v1` frames carry a stream id and a kind, `open`, `data`, `window` or `close`. Stream 0 is control: linking, sign-in codes, the certificate's state.

## Hosted hubs

Slice 7. Designed now so slices 1–6 don't block it:

- One container per home, from the image self-hosters run. It links itself when created and dials the router like any hub.
- Nodes join its cloud address with an invite, as today.
- AI on our keys, counted per home: minutes of STT and TTS, LLM tokens. Limits and the subscription come from the count.
- Plugins come from a **catalog** of plugins the project has reviewed, added and removed from the dashboard without a new image. Self-hosted hubs see the same catalog and may install anything else.
- Config and keys live in the hub's state, edited from the dashboard (slice 5): nobody opens `hub.toml` on our servers.
- About 1 GB of RAM per home, always on: alarms and nodes don't wait. Sizing and the price start there.
- We see what a hosted hub sees: it runs on our servers. The sign-up page says so.

## Decisions

| Question | Options | Choice, and why |
|---|---|---|
| What the cloud sees of a self-hosted hub | It ends TLS and relays · it passes TLS through | Through: a home's codes, logins and keys never reach our servers in clear, and the router works for any traffic on the hub's port |
| Who dials | The cloud dials the hub · the hub dials the cloud | The hub: homes sit behind NAT, and nothing needs opening on the home router |
| A hub's certificate | Ours, a wildcard at the router · the hub's own | The hub's own, by HTTP-01 through the router: no DNS API needed, and the key stays home |
| A hub's address | A chosen name · a random id | 8 random characters of Crockford's base32, as codes: guessing finds nothing. Chosen names can map onto it later |
| Tunnel transport | Raw TCP framing · HTTP/2 · QUIC · a WebSocket | A WebSocket with our framing: it passes any proxy, and the hub already speaks `websockets` |
| Domain | | `felixhome.iliagrig.com`: the site at its root, accounts at `app.`, hubs at `<id>.hub.` |
| Sign-in | Passwords · email links · passkeys · GitHub; ours or a provider | GitHub, through our own OAuth app: the enthusiasts we start with have an account, and one OAuth flow needs no provider. Others come with hosted hubs |
| A hub offline | A page from the router · the browser's error | The browser's error: an offline page needs a certificate for the hub's name at the router. `app.felixhome.iliagrig.com` shows each hub's state |
| Hosted homes | One process for many · a container each | A container each: the hub stays single-home and runs the code self-hosters run |
| Where the code lives | All here, AGPL · the service private | The router, accounts, `app.` and hosting in a private repo: the service is the business, and self-hosters don't run it. Here and open: the dashboard, the site, and the hub's side, `felix cloud` and `felix.tunnel.v1`, so anyone can check what leaves their home. Private can open later; open can't close |
| Development | | On the VPS: the router on port 8443, so Caddy keeps 443; one Caddy block passes port 80 of `*.hub.felixhome.iliagrig.com` to it, for certificates. DNS: `felixhome.iliagrig.com`, `*.felixhome.iliagrig.com`, `*.hub.felixhome.iliagrig.com`. Port 443 itself once the cloud gets its own server or address |

Open, settled before slice 7's code: how a catalog plugin enters a running hub, a wheel in its state and a restart or its own process ([0007](../adr/0007-plugins-in-any-language.md)); whether AI calls pass a metering gateway or each hub counts its own; where the containers run; the price.

## Checklist

| Concern | Answer |
|---|---|
| Languages: what the user says and hears | `app.felixhome.iliagrig.com` in English and Russian, as the dashboard |
| Time: zones, daylight saving | Doesn't apply |
| Errors: what the user hears, what the logs get | `felix cloud` says why the tunnel is down; the hub logs each redial. A wrong or used link code: «This link has expired: run felix cloud link again» |
| Offline: what works without internet | Everything at home: the cloud only adds reach. Its outage costs the address, not Felix |
| Users: who asked, what they may do | An account owns its hubs and signs in to them as an admin. Sharing a home with others: with users and rights |
| Security: untrusted input, secrets | The router holds no key for a hub's name. Hubs under one domain are one site to a browser: cookies are `__Host-` and the hub checks `Origin` ([dashboard](dashboard.md#decisions)), and before others link hubs, `hub.felixhome.iliagrig.com` joins the Public Suffix List, so each hub is its own site. Each hub's credential is its own, revocable by unlinking. Sign-in codes once, for a minute, for one hub. A hub accepts tunnel streams only from the router it dialed, over TLS |
| Latency: how long, against which budget | One hop more through the router, ~10–30 ms in Europe. Voice from a node at home stays on the home network |
| Config: what is configurable | `[cloud] url`, ours by default, for anyone running their own |
| Tests: how we check it, evals included | Framing and flow control on fakes. A hub and the router in CI: a browser's TLS reaches the hub through the tunnel, a redial resumes, an unlinked hub is refused. Live: the VPS's hub and the Mac's |
| Plugin authors: what they have to write | Nothing |

## Out of scope

- Billing and its page: with hosted hubs.
- Let's Encrypt counts 50 certificates a week per registered domain, `iliagrig.com` with all its sites, until the Public Suffix List entry makes each hub its own.
- A household sharing a home: with users and rights.
