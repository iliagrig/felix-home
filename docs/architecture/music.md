# Music

Play, pause, skip and turn music up by voice, on the speaker of the room that asked. Spotify comes first ([0020](../adr/0020-music-one-skill-over-a-service-port.md)).

## Goal

Once, from the hub's machine:

```
$ uv run felix setup spotify
Setting up spotify on hub.
Register an app for Felix: Create app, Web API, this redirect URI. Its owner needs Premium.
  Redirect URI: https://felix.example.com/setup/callback
  https://developer.spotify.com/dashboard
Client ID (your app's Basic Information in the dashboard): 3f1c…
Log in to Spotify and allow Felix within 10 minutes:
  https://accounts.spotify.com/authorize?…
Or paste the address your browser ended on:
Linked Ilia's Spotify until 2027-06-20. Speakers on now:
  MBP-ILIA  computer
  iPhone    smartphone
```

```toml
# hub.toml
[plugins.spotify]
speakers = { mac = "MBP-ILIA" }   # the speaker each node plays on
```

Then, on the node `mac`:

```
> включи музыку
Включил.
> включи Металлику               # the agent: a name in any language and case
Включил Metallica.
> что играет?
Metallica, «Enter Sandman».
> громче
Сделал.
> дальше
Включил «Nothing Else Matters».
> пауза
Поставил на паузу.
```

## Flow

```mermaid
flowchart LR
    N["Node mac"] <-->|WebSocket| H["Hub<br/>skill music, provider spotify"]
    H -->|"Web API"| S["Spotify"]
    S -->|"Connect"| P["Speaker MBP-ILIA:<br/>the Mac's Spotify app"]
```

```mermaid
sequenceDiagram
    participant N as Node mac
    participant H as Hub
    participant A as Agent
    participant S as Spotify
    N->>H: phrase_start, as «мрр↑» plays
    H-)S: MBP-ILIA down to 20% of its volume, in steps
    N->>H: «включи Металлику»
    H->>A: no command matched
    A->>S: music.play {query: Metallica, kind: artist}: search, play on MBP-ILIA
    A-->>N: «Включил Metallica.»
    Note over N: 8 s for a follow-up, in silence
    N->>H: listen_end, as «мрм↓» plays
    H-)S: MBP-ILIA back to its volume, in steps
```

- A **music service** plays music: `spotify` is one. It provides the `MusicService` port in `felix-sdk`, on the role whose config enables it: the hub, for Spotify.
- The skill `music` owns phrases, examples and replies for every service. Services write no words ([0013](../adr/0013-plugins-return-data-hub-picks-words.md)).
- Spotify streams to a speaker it knows, a Spotify Connect device; Felix only controls it. No music crosses the hub.
- Each node plays on its own speaker, as `speakers` names it; a node without one, on the speaker playing now.
- From the name until Felix stops listening, the follow-up window included, that node's speaker plays at 20% of its volume. The node's [sounds](node.md#sounds) mark both ends.

## Slices

| Slice | Adds | Phrases |
|---|---|---|
| 1 | The port and skill; `spotify` on the hub: resume, play by name, pause, skip, volume, what's playing; lower while Felix talks; setup's login in the browser | «включи музыку», «включи Металлику», «пауза», «дальше», «громче», «что играет» |
| 2 | The queue, likes, the account's playlists by name, shuffle and repeat | «добавь в очередь», «лайкни», «включи мой плейлист Утро», «перемешай» |
| 3, with the [Pi node](node.md) | The node's own speaker: Spotify Soloist, named after its node, needs no `speakers` entry; lowered on the node, at once | |
| Later | Other services, several at once: radio, files through mpv on the node. A family's accounts, with users. One song on several speakers | «включи радио Максимум» |

## Spotify

| Step | How |
|---|---|
| Link | `felix setup spotify` on the hub: the home's own app, a PKCE login in the browser ([setup](setup.md#a-login-in-the-browser)). Tokens in `state_dir("spotify")`, readable by the hub's user only |
| Speaker | The node's entry in `speakers`, a Connect device's name, matched to its id at each command, case and kinds of space aside; none: the device playing now |
| Play by name | Search with `best_match`, then Start/Resume Playback on the speaker: a track by `uris`, an artist, album or playlist by `context_uri`. What plays, once Spotify shows it, within 2 s; else what the search found |
| Resume | Start/Resume Playback on the speaker; playing elsewhere: Transfer Playback to it; nothing to resume: the 50 latest liked songs |
| Lower | When Felix starts listening on a node whose speaker plays: Set Playback Volume down to `duck` × its volume in 3 steps, each as the last is set. When it stops listening, back in 5 steps over ~1 s, unless a command set a volume meanwhile. A failed step jumps to the end |
| Tokens | The access token renewed as it lapses, and once on a 401. The refresh token lapses 6 months after the login: `invalid_grant`, Felix says to link again |
| Failures | 403 `PREMIUM_REQUIRED`: `premium`; 404: `no_speaker`; 429, 5xx, 3 s without an answer: `unreachable`. Pausing what's paused, a 403, is no failure |

Spotify's terms, as of 2026-12-20:

| Fact | So |
|---|---|
| A Personal-tier app serves its owner and 5 users; the owner needs Premium | Each home registers its own app: Felix ships no client id |
| Refresh tokens expire 6 months after the login, refreshing or not | `felix setup spotify` twice a year; the listing shows until when |
| Developer Policy III.3, from 2027-01-07: no agent or assistant, AI ones included, that lets a user control Spotify by voice | Felix is one: a home enabling `spotify` takes that on ([0020](../adr/0020-music-one-skill-over-a-service-port.md)) |
| Soloist, Spotify's own headless Connect device: Linux arm64, armv7, x86_64, Apple Silicon. A key per Premium user; builds expire after 90 days; no redistribution | Slice 3: the person downloads it, Felix starts it |
| No API for Jam | [Out of scope](#out-of-scope) |
| Since February 2026, `/me` has no `product`, and Search gives at most 10 a type | Premium shows as a 403 `PREMIUM_REQUIRED` at the first command; one result is all `play` needs |

## API

```toml
# hub.toml
[plugins.spotify]
speakers = { mac = "MBP-ILIA", kitchen = "Kitchen" }   # node → Spotify Connect device
duck = 0.2   # the speaker's volume while Felix listens and talks, of its own; 0 pauses
```

A service, in `felix-sdk`; each method takes the node that asked, and raises `MusicError` with a `MusicFailure`:

```python
class MusicService(Protocol):
    async def play(self, node: str, what: MusicRequest | None = None) -> Playing:
        """`what` by name, the best match; None resumes."""

    async def pause(self, node: str) -> None: ...
    async def skip(self, node: str, by: int) -> Playing: ...  # 1 next, -1 previous
    async def volume(self, node: str, change: VolumeChange) -> int: ...  # 0–100, as set
    async def playing(self, node: str) -> Playing | None: ...
    async def duck(self, node: str) -> None: ...  # Felix starts listening on the node
    async def unduck(self, node: str) -> None: ...  # it stops: the window closed
```

In `felix-protocol`:

```python
class MusicKind(StrEnum):
    TRACK = "track"
    ARTIST = "artist"
    ALBUM = "album"
    PLAYLIST = "playlist"


class MusicRequest(BaseModel):
    query: str  # as the service names it, a song's artist after it: "В темноте Noize MC"
    kind: MusicKind | None = None


class Playing(BaseModel):
    title: str
    artists: tuple[str, ...]
    album: str | None
    speaker: str
    paused: bool


class MusicFailure(StrEnum):
    NOT_LINKED = "not_linked"  # none enabled, or not linked: felix setup spotify
    RELINK = "relink"  # the login lapsed
    NO_SPEAKER = "no_speaker"  # the node's isn't on, none plays
    NOT_FOUND = "not_found"
    PREMIUM = "premium"  # the account can't be controlled
    UNREACHABLE = "unreachable"  # Spotify didn't answer in 3 s
```

The skill reaches the service through `ctx.music`, bound to the caller's node as `ctx.home` is:

```python
@plugin.command(examples=["включи музыку", "продолжи", "play some music"])
async def resume(ctx: Context) -> MusicPlaying | MusicFailed:
    try:
        now = await ctx.music.play()
    except MusicError as error:
        return MusicFailed(failure=error.failure)
    return MusicPlaying(title=now.title, artists=now.artists)


@plugin.command()  # no examples: the agent's, with a name it knows in any spelling
async def play(args: MusicRequest, ctx: Context) -> MusicPlaying | MusicFailed: ...
```

| Command | Examples | Does |
|---|---|---|
| `music.resume` | «включи музыку», «продолжи», "play some music" | Resumes; nothing to resume: the liked songs |
| `music.play` | None: the agent's | A track, artist, album or playlist by name |
| `music.pause` | «пауза», «выключи музыку», "pause" | |
| `music.skip` | «дальше», «следующий трек», «предыдущий трек», "next song" | One command: the direction is parsed, as on and off are; unsaid, the next |
| `music.volume` | «громче», «тише», «громкость 30 процентов», "louder" | A `VolumeChange`, `"format": "volume"`: a level, or a step of 10, as `Brightness` reads them. «на минимум» is 10: quiet, not silent |
| `music.playing` | «что играет», «что за песня», "what's playing" | |

## Decisions

| Question | Options | Choice, and why |
|---|---|---|
| Shape | A skill per service · one skill over a port, as [devices](devices.md) | One skill over a port: phrases once; a second service adds a provider (user's choice, 2026-12-20) |
| Where a service runs | The hub · the node · either | The hub, for Spotify: a cloud API that plays on a Connect device. A service playing through the node, such as files through mpv, brings `music` messages to the node, as devices did |
| Services at once | One, as [0008](../adr/0008-providers-with-fallbacks.md) · several | One for now. Several when a second comes: a phrase or a default picks |
| Where the music plays | Through Felix's audio stream · on a Connect device | A Connect device: Spotify streams only to its own clients; hub and node carry no audio |
| Which speaker | The playing one · a table in config · chosen in the setup flow · one named like the node | The node's from `speakers`, else the playing one. A flow doesn't know the nodes. Soloist, named after its node, needs no entry |
| Accounts | One per home · one per person | One per home (user's choice): telling voices apart comes with users |
| Which repository | This one · a separate one · private | This one, `plugins/music/spotify`, despite III.3 (user's choice, 2026-12-20): the risk is the home's that enables it |
| Play by name | A parser for names · the agent | The agent: «Металлику» is Metallica to an LLM, not to a parser, and the matcher hears «включи X» as a device. ~1.2 s more ([agent](agent.md#llm-provider)) |
| «включи Металлику» against «включи музыку» | Trust the margin · evals | Evals: phrases with names must reach the agent, not `music.resume` |
| Next and previous | Two commands · one, the direction parsed | One: «следующий трек» and «предыдущий трек» embed too close for the margin, as on and off did |
| Music while Felix talks | Keep · lower · pause | Lower to `duck`, 20%: Felix hears the person and the room keeps its mood |
| How long it stays low | The turn · until Felix stops listening | Until Felix stops listening (user's ask, 2026-12-20): a follow-up is heard over quiet music too, and the music comes back with «мрм↓», not between answer and follow-up |
| How it goes down and up | At once · in steps | In steps, a fade rather than a jump (user's ask). Through the Web API each step is a call: down starts ~0.3 s after the name from the VPS, and the Mac's Spotify app adds up to ~1 s of its own. At once and smooth only on the node's own speaker, slice 3 |
| Volume | The node's · the speaker's, through the service | The speaker's: the music is there. Felix's own voice has no volume yet |
| Replies | The skill's words · the agent's | The agent words them from the data, as for every command ([agent](agent.md)) |

## Checklist

| Concern | Answer |
|---|---|
| Languages: what the user says and hears | Commands' examples in `en` and `ru`. Names in any language through the agent; titles and artists as Spotify has them |
| Time: zones, daylight saving | Doesn't apply. The relink date is UTC's: a flow doesn't get the hub's zone |
| Errors: what the user hears, what the logs get | A `MusicFailure`, worded by the agent: «Колонка на кухне выключена», «Не нашёл такого», «Spotify надо подключить заново: felix setup spotify». Spotify's status and error reason in the log |
| Offline: what works without internet | Nothing: Spotify is a cloud service |
| Users: who asked, what they may do | Whoever a node hears plays on the home's account. Accounts per person come with users |
| Security: untrusted input, secrets | Tokens in the hub's state, its user's only. PKCE: no client secret; the code at `/setup/callback` is useless without the verifier, which stays on the hub. Titles reach the agent as data |
| Latency: how long, against which budget | A matched command: one or two Web API calls, ~0.2 s each from the VPS, within the 1 s budget. By name: the agent's ~1.2 s with a command, plus search and play. Measured in evals |
| Config: what is configurable | `[plugins.spotify] speakers`, `duck`. On by default, as every plugin but drivers: it plays nothing until linked |
| Tests: how we check it, evals included | The provider against a fake Web API: search, play, resume, a missing speaker, 401, 403, 404, 429, a lapsed refresh token. The skill with the sdk's fake `MusicService`. The flow with `FakeSetup` and a fake token endpoint. Lowering: a turn on a playing node, kept low through its follow-up, back on `listen_end`, on a lost link and 30 s after `turn_end` without it; the steps down and up; the volume set mid-turn. Intent evals: each command in `en` and `ru`; phrases with names reach the agent. Agent evals: «включи Металлику» calls `music.play`. Live: the user's account, the Mac's Spotify app |
| Plugin authors: what they have to write | A `MusicService` provider and, if it needs a login, a setup flow |

## Out of scope

- Jam: Spotify has no API for it.
- One song on several speakers at once: a speaker group is the service's or the app's.
- Podcasts and audiobooks by name: slice 2 if asked; `music.play` finds tracks, artists, albums and playlists.
- Echo cancellation, so Felix hears its wake word over loud music: the Pi node's speakerphone does it in hardware.
