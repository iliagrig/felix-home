# Site

The landing page at `felixhome.iliagrig.com`: what Felix is, what it does, how to start. Static files from `web/site`, built with Astro ([0022](../adr/0022-web-in-typescript-react-and-vite-beside-uv.md)), served by Vercel.

## Goal

A visitor should get it without reading: you speak in a room, a hub in the cellar understands, plugins do the work, Felix answers in that room. The page shows that happening, then explains it.

| Section | Shows |
|---|---|
| Hero | «Say "Felix", and your home answers». The scene beside it: the house at dusk in cross-section, four rooms with a node each, the hub in the cellar. It plays requests by itself; a click on a phrase plays that one |
| How it works | The scene zoomed in: a room, its wire, the hub with hear → understand → act → speak. Five steps scroll past it, each lighting its part, with what it costs in time: ~1 s from the last word to Felix's voice |
| Plugins | Every part of that path as a socket with its plugins in it: speech, intents, the agent, skills, Tuya, Spotify. One empty socket, «yours», beside the dozen lines a skill takes |
| Why Felix | Yours, fast, smart, conversational, room-aware, bilingual, open: one line each |
| Start | Three steps with their commands, each linking its guide |
| Footer | GitHub, the license, English or Русский; the cat asleep |

English at `/`, Russian at `/ru/`.

### The scene

```
              ╱‾‾‾‾‾‾‾‾╲  ▮
            ╱            ╲
     ┌─────────────┬─────────────┐
     │ bedroom     │ study       │   each room: a lamp, furniture,
     │ clock  ◉    │ window  ◉   │   a node ◉ on a shelf;
     ├─────────────┼─────────────┤   the cat appears where it's called
     │ kitchen     │ living room │
     │ timer  ◉    │ speaker ◉   │
  ═══╧═════│═══════╧═════│═══════╧═══
     ┌─────┴─────────────┴─────┐
     │ HUB  hear → understand  │      the wires carry each phrase
     │      → act → speak      │      down and each answer up
     └─────────────────────────┘
```

One request, as the scene plays it:

```mermaid
sequenceDiagram
    participant R as Room: node + cat
    participant H as Hub in the cellar
    R->>R: «Felix»: the ring lights, the cat appears and listens
    R->>H: the phrase streams down the wire, words appear as heard; a pause ends it
    H->>H: hear → understand (2 ms, or the agent) → act: the plugin's name lights
    H-->>R: the device changes: the light goes out, music starts, the clock reads 07:00
    H->>R: the answer streams back up, and the cat says it
    R->>R: the ring stays on for a follow-up without the name; then it goes out, and the cat settles
```

| Room | Request | Plugin | What changes |
|---|---|---|---|
| Kitchen | Felix, turn off the kitchen light | devices · Tuya | The room goes dark |
| Kitchen | Turn it back on: no «Felix», a follow-up | devices · Tuya | The light comes back |
| Living room | Felix, play some jazz | music · Spotify | The speaker plays, notes rise |
| Kitchen | Felix, set a timer for ten minutes | timers | A timer on the wall counts down |
| Bedroom | Felix, wake me up tomorrow at 7 am | alarms | The clock reads 07:00 |
| Study | Felix, what's the weather in Vienna? | weather | Rain in the window |
| Study | The other language: «Кто написал «Войну и мир»?» on `/`, "Who wrote War and Peace?" on `/ru/` | the agent · Claude | Felix answers in the asker's language |

- It plays the requests in turn while it is on screen; a click on one stops that and plays it. The house keeps what was done: the timer runs on, the light stays off until turned back on.
- It makes no sound. Answers that `felix chat` gives are its real ones; those of devices and music are worded as the agent words them.
- What's said shows over the house as a chat: the asker's words on the left, Felix's on the right; on a phone, under the house. A bubble springs out of its tail and grows to fit each word as it surfaces; bars show the asker speaking, dots Felix thinking; the exchange floats off. Screen readers hear an exchange played by a click; each request's answer is in its button.

## Flow

```mermaid
flowchart LR
    S["web/site<br/>Astro"] -->|PR| P["Vercel preview<br/>a link per PR"]
    S -->|main| V["felixhome.iliagrig.com"]
```

- Vercel builds `web/site` from GitHub: a preview link on every PR that touches it, production from `main`.
- The hub's image builds only the dashboard; the site is Vercel's.

```sh
cd web/site
npx pnpm@12.30.1 dev     # the site at localhost:4321
```

## Decisions

| Question | Options | Choice, and why |
|---|---|---|
| Host | Vercel · Caddy on the VPS | Vercel: a preview per PR to discuss the design on, no change to the VPS's shared Caddy |
| Languages | English · Russian · both | Both, English at `/`. A first visit whose browser prefers Russian goes to `/ru/`; the switch is remembered |
| Sound | Recorded lines on a click · none | None, the user's choice (2026-12-21): a site that speaks is too much. Felix's voice comes with the browser as a node ([dashboard](dashboard.md#slices), slice 6) |
| Stopping it | Never · a Pause button | A Pause button: the loop moves for longer than 5 s |
| Look | The banner's cream · the dashboard's house at dusk | The house at dusk ([dashboard](dashboard.md#decisions)): one brand for both. The palette and the cat live in `web/brand`, which both import; the site draws its own house, the scene |
| The scene | HTML rooms · one SVG | One SVG, so it scales as a whole down to a phone; what's said over it is HTML. Its parts change through classes, its motion is CSS; the bubbles' is the Web Animations API |
| Animation library | GSAP · none | None: GSAP's license is Webflow's own, not open source, under an AGPL core; the browser's Web Animations API does the bubbles |
| The cat | A picture · the banner's SVG, animated by CSS | The banner's cat, its CSS states: no animation library, crisp at any size. One cat in the scene: it is wherever it was called |
| Motion | Effects throughout · one story | The scene plays, the path in How it works follows the scroll; nothing else moves. Under reduced motion, both change state without moving |
| Script | A framework on every section · islands | Plain HTML, and vanilla scripts: the scene, the scroll story, copying a command, the language. Under 30 KB |
| Fonts | Google Fonts · in the site | Nunito in the site: Cyrillic, no third party |
| Analytics | Vercel Analytics · none | None for now: a page about keeping data at home shouldn't count its visitors elsewhere |

## Checklist

| Concern | Answer |
|---|---|
| Languages: what the user says and hears | Every text in EN and RU; a test fails when one lacks a key |
| Time: zones, daylight saving | Doesn't apply |
| Errors: what the user hears, what the logs get | A broken link fails the build |
| Offline: what works without internet | Doesn't apply |
| Users: who asked, what they may do | Doesn't apply |
| Security: untrusted input, secrets | No input, no cookies; a picked language stays in the browser's storage. CSP without inline script or style, and without fetch |
| Latency: how long, against which budget | Lighthouse 95+ on mobile; under 300 KB. The scene pauses off screen and in a hidden tab |
| Config: what is configurable | Doesn't apply |
| Tests: how we check it, evals included | `astro check` and the build in `poe check`; both languages' keys; links |
| Plugin authors: what they have to write | Nothing |

## Out of scope

- Signing up, accounts: `app.felixhome.iliagrig.com`, with the [cloud](cloud.md).
- A blog, docs on the site: the repo's docs serve.
- A hardware page: with the Pi node.
