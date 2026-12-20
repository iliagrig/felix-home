# Site

The landing page at `felixhome.iliagrig.com`: what Felix is, how it sounds, how to start. Static files from `web/site`, built with Astro ([0022](../adr/0022-web-in-typescript-react-and-vite-beside-uv.md)), served by Vercel.

## Goal

One page, top to bottom:

| Section | Shows |
|---|---|
| Hero | The ginger cat, breathing; it perks up and listens as the pointer nears. «A voice assistant you run yourself». **Get started**, **GitHub** |
| Listen | Real exchanges from `felix chat`, each with ▶: the phrase as text, Felix's answer in its own voice |
| Why Felix | Yours, fast, smart, conversational, room-aware, bilingual, open: the README's points, one line each |
| How it works | Rooms hear, the hub understands, skills act: the dashboard's lit house, its lights coming on as it scrolls into view |
| What it does | Time, timers, alarms, weather, calculator, lights and plugs, music, and the agent for the rest |
| Start | The hub in Docker, a node on a Mac or a Pi, «Феликс»: three steps, each linking its guide |
| Footer | GitHub, the license, English or Русский |

English at `/`, Russian at `/ru/`.

## Flow

```mermaid
flowchart LR
    S["web/site<br/>Astro"] -->|PR| P["Vercel preview<br/>a link per PR"]
    S -->|main| V["felixhome.iliagrig.com"]
    A["web/site/scripts/voice.ts<br/>once, with a key"] -->|"answers as MP3, committed"| S
```

- Vercel builds `web/site` from GitHub: a preview link on every PR that touches it, production from `main`.
- The answers' audio is made once by a script through ElevenLabs, with the voice and model Felix speaks with, and committed: a build needs no key.
- The hub's image builds only the dashboard; the site is Vercel's.

```sh
cd web/site
npx pnpm@12.30.1 dev     # the site at localhost:4321
npx pnpm@12.30.1 voice   # records answers that have no MP3 yet; --again for all
```

## Decisions

| Question | Options | Choice, and why |
|---|---|---|
| Host | Vercel · Caddy on the VPS | Vercel: a preview per PR to discuss the design on, no change to the VPS's shared Caddy |
| Languages | English · Russian · both | Both, English at `/`. A first visit whose browser prefers Russian goes to `/ru/`; the switch is remembered |
| How it sounds | Text only · recorded answers · a live demo | Recorded answers: they sell the voice and cost nothing per visit. A live demo comes with the browser as a node ([dashboard](dashboard.md#slices), slice 6) |
| Audio format | Opus · MP3 | MP3, mono 64 kbps: Safari plays Ogg Opus unreliably, and an answer is ~25 KB, loaded on ▶ |
| Look | The banner's cream · the dashboard's house at dusk | The house at dusk ([dashboard](dashboard.md#decisions)): one brand for both. The palette, the cat and the house live in `web/brand`, which both import |
| The cat | A picture · the banner's SVG, animated by CSS | The banner's cat, its CSS states: no animation library, crisp at any size |
| Script | A framework on every section · islands | Plain HTML, and small vanilla scripts: the cat, the lights, the player, the language. 2 KB in all |
| Fonts | Google Fonts · in the site | Nunito in the site: Cyrillic, no third party |
| Analytics | Vercel Analytics · none | None for now: a page about keeping data at home shouldn't count its visitors elsewhere |

## Checklist

| Concern | Answer |
|---|---|
| Languages: what the user says and hears | Every text in EN and RU; a test fails when one lacks a key. Answers recorded in both |
| Time: zones, daylight saving | Doesn't apply |
| Errors: what the user hears, what the logs get | A broken link fails the build |
| Offline: what works without internet | Doesn't apply |
| Users: who asked, what they may do | Doesn't apply |
| Security: untrusted input, secrets | No input, no cookies; a picked language stays in the browser's storage. The voice script reads `ELEVENLABS_API_KEY` from `.env`; nothing secret is committed. CSP without inline script |
| Latency: how long, against which budget | Lighthouse 95+ on mobile; under 300 KB before audio, which loads on ▶ |
| Config: what is configurable | Doesn't apply |
| Tests: how we check it, evals included | `astro check` and the build in `poe check`; both languages' keys; links |
| Plugin authors: what they have to write | Nothing |

## Out of scope

- Signing up, accounts: `app.felixhome.iliagrig.com`, with the [cloud](cloud.md).
- A blog, docs on the site: the repo's docs serve.
- A hardware page: with the Pi node.
