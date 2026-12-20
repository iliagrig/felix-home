# 0022. Web in TypeScript: React and Vite, beside the uv workspace

- **Status:** Proposed
- **Date:** 2026-12-20

## Context

- The dashboard is a live app: steps arrive unasked, a QR is drawn, later the browser's mic streams audio ([dashboard](../architecture/dashboard.md)).
- The hub serves it as files ([0021](0021-remote-access-hubs-dial-felix-cloud-which-passes-tls-through.md)); the hub stays Python ([0010](0010-python-core-in-uv-workspace.md)).
- The landing site and `app.<domain>` come later, in the same brand.
- The page speaks `felix.admin.v1`, whose models live in `felix-protocol`.

## Decision

- TypeScript in `web/`, one pnpm workspace: `web/dashboard` with React and Vite; `web/site`, static with Astro, when it comes.
- Only static files ship. The hub serves the dashboard's build; no Node runs beside a hub.
- The page's message types are generated from `felix-protocol`'s models through their JSON Schema; CI fails when they drift.
- Biome lints and formats, `tsc` checks types, Vitest tests; `uv run poe check` runs them with the rest.
- The images build `web/` in a Node stage; a checkout builds it with `uv run poe web`.

## Consequences

- **Gain:** the largest ecosystem for UIs, browser audio and QR codes.
- **Gain:** the hub stays Python at runtime; the page is a few hundred KB of files.
- **Gain:** the page and the hub can't disagree about a message's shape.
- **Cost:** a second toolchain: Node and pnpm for whoever touches `web/`, and in CI.
- **Cost:** a second lockfile, `pnpm-lock.yaml`.

## Alternatives

| Option | Why not |
|---|---|
| A Python UI: NiceGUI, Reflex | Runs inside the hub's process, isn't static files, and can't be served by the site |
| Pages from the hub with HTMX | No toolchain, but live steps, QR codes and mic audio need script anyway |
| Svelte | Smaller bundles; a smaller ecosystem of components and contributors |
| Vue | Close to React; fewer of the libraries we'd reach for |
