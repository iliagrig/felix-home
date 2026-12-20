# Dashboard

Felix in a browser. The hub serves the page, a browser pairs with the hub once, and what the terminal does today moves here, slice by slice ([0021](../adr/0021-remote-access-hubs-dial-felix-cloud-which-passes-tls-through.md), [0022](../adr/0022-web-in-typescript-react-and-vite-beside-uv.md)).

## Goal

Slice 1, on the VPS:

```
server$ docker compose exec hub felix dashboard
Open within 10 minutes, in the browser that will manage Felix:
  https://felix.srv.iliagrig.com/#pair=7KQ2-M9XD
```

The page opens on the home, the rooms drawn as a house at dusk:

```
Felix
          ╱‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾╲
     ┌───────────────┬───────────────┐
     │ mac       ◡   │ kitchen   ─   │   a lamp on: Felix is here
     │ Felix is here │ asleep since  │   dark: its cat sleeps
     │           🐈  │ 14:05     💤  │
     └───────────────┴───────────────┘
Plugins
  tuya       on mac       9 devices    [Set up again]
  spotify    on the hub   not set up   [Set up]
Browsers
  Safari on macOS  this one            Remove
  Chrome on Android                    Remove
  [Add a browser]
```

**Set up** walks the same steps as `felix setup tuya`: the user code, the QR as an image, «Linked 9 devices». **Add a browser** shows a pairing QR for a phone. On one Mac, `uv run felix dashboard` opens the page itself.

## Flow

```mermaid
flowchart LR
    B[Browser] -->|"GET /, /assets/*, /pair"| H[Hub]
    B <-->|"felix.admin.v1, the cookie"| H
    C["felix setup, felix dashboard"] -->|"felix.admin.v1, the local token"| H
    H <-->|felix.v1| N[Nodes]
```

From anywhere, through [Felix Cloud](cloud.md), it is the same page and the same messages.

### Pairing

```mermaid
sequenceDiagram
    actor U as Admin
    participant C as felix dashboard
    participant B as Browser
    participant H as Hub
    U->>C: felix dashboard
    Note over C: a code for 10 minutes, as felix invite writes one
    C-->>U: https://felix.example.com/#pair=7KQ2-M9XD
    U->>B: opens it
    B->>H: GET /
    H-->>B: the page; the code stays in the fragment
    B->>H: GET /pair, X-Felix-Pair: 7KQ2-M9XD
    H-->>B: 204, Set-Cookie: the browser's token, HttpOnly, SameSite=Strict
    B->>H: WebSocket felix.admin.v1, with the cookie
    H-->>B: nodes, setups, browsers
```

- A code pairs a browser or joins a node, never both: a browser's waits in `pairings.json`, a node's in `invites.json`.
- The browser's token is 32 random bytes; the hub keeps its SHA-256 in `browsers.json`, with a name from the User-Agent, when it paired and when it was last seen.
- The cookie comes with the WebSocket handshake, so the hub refuses a stranger before the socket opens, as it does a node ([joining](node.md#joining)).
- Removing a browser revokes its token and drops its connection within 10 s.

## API

The CLI:

```sh
felix dashboard               # a pairing link for 10 minutes; on the hub's machine, opens it
felix browsers                # the paired browsers
felix browsers remove 3       # revoke one
```

The link is `[hub] url` as `https`, else the loopback address on the hub's port. Only a loopback link opens by itself, and only on a desktop: on a server, Python's `webbrowser` would start a text browser in the terminal.

HTTP on the hub's port, GET only:

| Path | Answers |
|---|---|
| `/`, `/assets/*` | The page. `index.html` never cached; assets named by their hash, cached for a year; text gzipped when asked |
| `/pair` | A fresh browser code in `X-Felix-Pair`: 204 and the cookie. Anything else: 401 |
| `/setup/callback` | As before: [setup](setup.md#a-login-in-the-browser) |
| A WebSocket upgrade | `felix.v1` for nodes; `felix.admin.v1` for the local token or a paired browser's cookie |

New messages on `felix.admin.v1`, in `felix-protocol`:

```
hub → admin  {"type": "nodes", "nodes": [{"name": "kitchen", "online": false, "since": "2026-12-20T13:05:00Z"}]}
hub → admin  {"type": "browsers", "browsers": [{"id": 3, "name": "Safari on macOS", "seen": "…", "you": true}]}
admin → hub  {"type": "pair_start"}
hub → admin  {"type": "pairing", "code": "4F9A-2KQX", "within": 600}
admin → hub  {"type": "browser_remove", "id": 3}
```

- The hub sends `nodes`, `setups` and `browsers` on connect and again on each change.
- The page links a `pairing` code from its own address, `/#pair=4F9A-2KQX`: behind a proxy or the cloud, the hub can't know which one the browser used.
- Setup flows are unchanged: [setup](setup.md#api).
- The page's types are generated from `felix_protocol.admin_schema()`, the channel's JSON Schema; `uv run poe web-schema` writes it after a change, and a test fails until then.

## Decisions

| Question | Options | Choice, and why |
|---|---|---|
| Who serves the page | Felix Cloud · the hub | The hub: it works at home without internet, behind one's own domain, and through the cloud alike ([0021](../adr/0021-remote-access-hubs-dial-felix-cloud-which-passes-tls-through.md)) |
| Its API | REST · `felix.admin.v1` | The admin channel: one API for the CLI and the page, and steps arrive unasked |
| HTTP server | aiohttp or Starlette beside the WebSocket · `websockets` itself | `websockets`, which already answers `/setup/callback`: one port, one origin, no new dependency. It parses only GET, and the page needs nothing else |
| How a browser proves itself | A token in `localStorage`, sent in the first message · a cookie | An HttpOnly cookie: a browser can't set headers on a WebSocket, a cookie arrives with the handshake, and no script can read it |
| Another site's page opening the socket | SameSite · an Origin check | Both: the cookie is `SameSite=Strict`, and `felix.admin.v1` with a cookie needs the page's own `Origin`. Hubs under one [cloud](cloud.md) domain are the same site to a browser, so SameSite alone wouldn't stop a neighbour's hub |
| A neighbour's hub setting our cookie | A plain name · `__Host-` | `__Host-felix` over https: a browser lets no other host set or replace it |
| The first pairing | A password · a code from the CLI | A code, as nodes join: nothing to choose or leak. Signing in with an account comes with the [cloud](cloud.md) |
| Where the code travels | The query · the fragment | The fragment: never sent with the GET, so no log or proxy sees it, and link previews don't spend it |
| Who may do what | Rights per browser · one kind of admin | One kind of admin. Users and rights get their own ADR ([overview](overview.md#across-the-system)) |
| Fonts, images, QR | A CDN · in the page | In the page: it works offline and asks no third party |
| Language | English · the browser's | The browser's, English or Russian. Steps stay in the plugin's English until slice 3 ([setup](setup.md#decisions)) |
| Look | Cards with status dots · the home itself | A house at dusk: a room's lamp is on while its node is online, dark with the cat asleep when not, every light out while the hub is gone. The brand's ginger cat and Nunito, which has Cyrillic. Lights coming on are the one motion, none under reduced motion |
| Where the build goes | Committed · built | Vite builds into `felix_hub`'s package; git ignores it. The image builds it in a Node stage; a checkout runs `uv run poe web` once. A hub without it serves a page that says so |

## Checklist

| Concern | Answer |
|---|---|
| Languages: what the user says and hears | The page in English or Russian, by the browser. Plugins' steps in English until slice 3; device names as the vendor's app has them |
| Time: zones, daylight saving | Messages carry UTC; the page shows the browser's zone |
| Errors: what the user hears, what the logs get | The hub gone: «Felix isn't answering: reconnecting…», retried with backoff. A refused cookie: the page asks to pair again. A failed step: its sentence. The hub logs refused pairings and browsers with their address |
| Offline: what works without internet | Everything on the home network: files, fonts and QRs come from the hub. Only a plugin's flow may need its vendor's cloud |
| Users: who asked, what they may do | Each paired browser is an admin: everything `felix setup` may do |
| Security: untrusted input, secrets | Cookie HttpOnly, SameSite=Strict, `__Host-` and Secure over https. Origin checked. Tokens and codes as nodes': SHA-256 at rest, codes for 10 minutes, once, per kind. CSP `default-src 'self'`, no inline script, `frame-ancestors 'none'`. Step text rendered as text. Over plain http on a home network the cookie crosses in clear, as a node's token does ([0015](../adr/0015-nodes-join-with-an-invite.md)) |
| Latency: how long, against which budget | The page under 1 s on the home network: under 150 KB of script, gzipped. Steps as in [setup](setup.md#checklist) |
| Config: what is configurable | Nothing new: the page's address follows `[hub] url` |
| Tests: how we check it, evals included | Hub: files and headers; pairing with a fresh, used, expired or node's code and none; the cookie admitted, a wrong Origin refused; a removed browser dropped. Web: Vitest for each step kind and the admin client on a fake socket; types from `felix-protocol` checked for drift. End to end: Playwright in Chromium, a hub, a fake node and a fake plugin: pair, set up, remove. Live: the Mac, then the VPS |
| Plugin authors: what they have to write | Nothing: their setup flows show as they are |

## Slices

| Slice | Adds | Replaces |
|---|---|---|
| 1 | Pairing, rooms, plugins' setup flows, browsers | `felix setup` |
| 2 | [Felix Cloud](cloud.md): a hub's address from anywhere, signing in with an account | Pairing, for those with an account |
| 3 | Chat; rooms with their devices, switched by a tap; steps in the page's language | `felix chat` |
| 4 | A node invited with a QR | `felix invite` |
| 5 | Settings: forms from the [config](config.md) schema, keys as secret fields, plugins enabled and disabled; config moves into the hub's state | Editing `hub.toml` and `.env` |
| 6 | The browser as a node: talk to Felix through its mic | `felix-node` on a laptop |
| 7 | [Hosted hubs](cloud.md#hosted-hubs), the plugin catalog | |

## Out of scope

- Users and rights: their own ADR.
- A phone app: the page works on a phone.
- Plugins' own pages: steps are data ([0019](../adr/0019-setup-flows-plugins-describe-steps-the-hub-drives-them.md)).
- The landing site: its own change, `web/site`.
