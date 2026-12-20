# 0020. Music: one skill over a service port, Spotify through its Web API

- **Status:** Proposed
- **Date:** 2026-12-20

## Context

- Homes use different services: Spotify, radio, files. Phrases and replies shouldn't be written once per service ([0013](0013-plugins-return-data-hub-picks-words.md)), as with devices ([0018](0018-devices-behind-one-port-on-the-role-that-reaches-them.md)).
- Spotify streams only to its own clients, Spotify Connect devices: the desktop and phone apps, speakers, and Soloist, its headless client. Felix can control them through the Web API, not carry the audio.
- Each home registers its own Spotify app on the Personal tier: its owner needs Premium, 5 users at most. Refresh tokens lapse 6 months after a login.
- Spotify's Developer Policy III.3, from 2027-01-07: "Do not create an agent or assistant (including any AI agent or AI assistant)" that "enables a user to control Spotify with their voice". Felix is one.

## Decision

```mermaid
flowchart LR
    S["skill music<br/>phrases, replies"] --> P["MusicService port"]
    P --> SP["spotify on the hub<br/>Web API"]
    SP -.->|Connect| SPK["The node's speaker"]
```

- A service's plugin is a provider of the `MusicService` port in `felix-sdk`. It plays, pauses, skips, sets the volume and says what plays, on the speaker it keeps for each node; it has no phrases.
- One skill, `music`, owns the commands, examples and replies for every service.
- `spotify` runs on the hub and controls Connect devices through the Web API. No audio crosses the hub or the node.
- Each home links its own Spotify app, through the hub's [setup flow](../architecture/setup.md), and takes on III.3 by enabling `spotify`. The plugin lives in this repository.

How it works: [music](../architecture/music.md).

## Consequences

- **Gain:** a service is one provider; every phrase and language works with it.
- **Gain:** Spotify plays on any speaker the home already has, at its full quality, with nothing to install for slice 1.
- **Cost:** Spotify may cut the home's app off for III.3. Felix keeps working without music; other services stay possible behind the port.
- **Cost:** a cloud round trip per command, and to lower the music while Felix talks.
- **Cost:** a login twice a year, and a Spotify app per home to register.

## Alternatives

| Option | Why not |
|---|---|
| Felix plays the audio itself, through librespot | An unofficial client, against Spotify's terms of use, and Spotify keeps breaking it: issues through 2026 |
| A skill per service | Phrases and replies once per service |
| Felix's own Spotify app for every home | The Personal tier serves 5 users; the Business tier needs a registered business and wouldn't allow voice control either |
| No Spotify, only services that allow voice | The user's music is on Spotify (user's choice, 2026-12-20) |
