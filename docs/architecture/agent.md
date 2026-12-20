# Agent

When the fast path isn't sure, an LLM answers: in words, or by running commands and saying what came of them ([0006](../adr/0006-agent-loop-over-commands.md), [0012](../adr/0012-intents-by-meaning-agent-fallback.md)).

## Goal

```
$ uv run felix chat
> который час в Токио
В Токио сейчас 22:05.          # the fast path: clock.time_in, no LLM
> кто написал «Войну и мир»
Лев Толстой.                   # the agent, in words
> поставь таймер на 10 минут и скажи, какая завтра погода
Поставил таймер на 10 минут. Завтра от −2 до +3, облачно.   # the agent: two commands
> включи музыку
Музыку я пока не включаю.      # the agent: no command fits
```

By voice, the hub logs when the first sentence was ready:

```
mac > кто написал «Войну и мир»
mac < Лев Толстой.
mac: turn 4: text in 0.31 s, first sentence in 0.92 s, first audio in 1.60 s
```

## Flow

`Assistant.answer` calls the agent where it says "not understood" today:

```mermaid
sequenceDiagram
    participant I as Chat or voice
    participant A as Assistant
    participant M as Intents
    participant G as Agent
    participant L as LLM
    participant C as Commands
    I->>A: turn: text, actor, language STT heard
    A->>M: text
    M-->>A: none
    A->>G: text, language, actor
    G->>L: prompt, tools
    L-->>G: call timers-start
    G->>C: invoke timers.start
    C-->>G: succeeded
    G->>L: the result
    L-->>G: text, as it's written
    G-->>A: text, as it's written
    A-->>I: answer: language, text as it's written
```

The loop:

```mermaid
flowchart LR
    P[phrase] --> S["LLM step"]
    S --> T{"calls tools?"}
    T -->|yes| C["run the commands<br/>in parallel"] --> S
    T -->|no| D[answer]
    S -.->|"a limit"| X["cancel: the text so far,<br/>or the failed message"]
```

Where the parts live:

```mermaid
flowchart LR
    A[Assistant] --> G["Agent<br/>hub application"]
    G --> C[Commands]
    G --> L["LanguageModel<br/>port in sdk"]
    P["plugins/llm/*"] -. implements .-> L
```

By voice, Felix speaks the first sentence while the LLM writes the rest ([0005](../adr/0005-streaming-voice-pipeline.md)):

```mermaid
sequenceDiagram
    participant G as Agent
    participant V as Voice turn
    participant T as Text to speech
    participant N as Node
    G-->>V: "В Токио сейчас"
    G-->>V: " 22:05. Там"
    Note over V: a sentence ends
    V->>T: В Токио сейчас 22:05.
    T-->>V: audio
    V-->>N: audio
    G-->>V: " уже вечер."
    Note over V: the text ends
    V->>T: Там уже вечер.
```

- A sentence ends at `.`, `!`, `?` or `…` followed by a space, or at a line break; the text's end ends the last one.
- Sentences synthesize in order, one request each, as ElevenLabs takes a text per call ([voice](voice.md#decisions)).
- A fast-path answer is one piece, so it speaks as today.

## Conversation

Felix remembers each node's last 10 minutes, and after an answer hears the room 8 s more without its name ([0017](../adr/0017-conversations-memory-per-node-and-follow-ups.md)):

```
mac > какая погода в Париже
mac < В Париже 5 градусов, облачно.
mac > а в Лондоне                       # a follow-up: no name, within 8 s of the answer
mac < В Лондоне 7 градусов, дождь.
mac: follow-up not for Felix: dropped    # "Маша, одевайся"
```

```mermaid
sequenceDiagram
    actor U as User
    participant N as Node
    participant H as Hub
    participant G as Agent
    H->>N: speak 4, audio, turn_end 4, listen 8
    Note over N: the answer has played: VAD hears the room
    U->>N: "а в Лондоне"
    N->>H: phrase_start 5, follow_up
    H->>G: the phrase, the conversation, a follow-up
    alt for Felix
        G-->>H: text
        H->>N: speak 5, audio, turn_end 5, listen 8
    else for someone else
        G-->>H: ignore
        H->>N: turn_end 5
        Note over N: back to the word
    end
```

| Memory | Rule |
|---|---|
| Whose | Each node's; `felix chat` keeps its own |
| What it holds | Each turn's phrase without the name, and the reply as spoken. The fast path's turns too: «а в Лондоне?» may follow either |
| What it leaves out | Commands and their results: the reply says what came of them. Dropped wakes, follow-ups for someone else, and an answer cut off before its end |
| How long | 10 minutes from its last turn, at most 20 turns. In memory: a restart forgets |
| Who reads it | The agent: earlier turns come as messages before the phrase. The fast path matches the phrase alone |

Follow-ups:

- **The window:** 8 s from the end of the answer's audio. Speech must start within it; the phrase may run longer. Each answered follow-up opens another.
- **The hub opens it:** `turn_end` carries `listen` after a spoken answer, and only while an agent runs, as only the agent judges follow-ups. Nothing heard, a dropped wake, an ignored follow-up or `failed`: no window.
- **Straight to the agent:** a follow-up skips the fast path, which can't tell who «который час?» was for.
- **The name:** a follow-up that names Felix among its first three words, spelled as in the node's last wake, is addressed: the hub strips the name, and the turn goes on like a wake's, fast path first.
- **For someone else:** the agent calls `ignore` as its first output. The turn ends without `speak`, the window closes, and the hub logs one INFO line without the words. When in doubt, silence: a missed follow-up costs saying «Феликс»; an answer to someone else interrupts them.
- **Text first:** an `ignore` after text or a command just ends the turn: neither can be taken back.
- **An announcement** closes the window: a phrase mustn't record it.
- **The sign:** the Mac prints `still listening…`. A Pi's comes with the Pi node.

## Prompt

| Part | Holds | Changes |
|---|---|---|
| System | Who Felix is. Speech, not text: one or two short sentences, no markdown, lists or links; only the answer, no working out. Act only through tools; say so when none fits, never pretend. Compute through tools: arithmetic, the time elsewhere, days between dates. Earlier turns come first: a phrase may lean on them, their commands are done, and their replies stand: the calls behind them aren't shown. Ask back in a few words when a request is ambiguous: the node hears the answer. A follow-up may be meant for someone else in the room: unless it's clearly for you, call `ignore` | Never |
| Tools | Every command: `clock-now`, its docstring, its arguments' JSON Schema. Then `ignore`, which says nothing | When plugins change |
| Conversation | The node's earlier turns: each phrase as a user message, each reply as an assistant one | A turn appends two |
| Message | The phrase, the language to answer in, the home's time and zone: `Thursday 2026-12-17 14:05, Europe/Vienna`; `Follow-up: yes` for a phrase without the name | Every turn |

- The system prompt is the hub's, in English. The reply language is a fact in the message, so the prompt stays one.
- Unchanging parts come first, so providers cache them. The conversation grows at the end: a provider may cache up to its last turn.
- `ignore` isn't a command: the hub handles it.
- The agent words the whole reply itself, reply kinds included: it combines several results and the user's own words.
- An argument type the LLM can't guess says its syntax in its JSON Schema: `Arithmetic` describes Python's, with `sqrt` and `percent_of`.

## Limits

| Limit | Value | Why |
|---|---|---|
| LLM steps per turn | 4 | Two rounds of tools and an answer; more means a loop |
| Time per turn | 8 s | Longer is silence on a speaker; long work is a background job, later. The node waits [10 s](node.md#connection) for the hub, so 2 s remain to speak the `failed` message |
| Output per step | 1,000 tokens | Thinking included: the longest step measured took 140 |

A limit cancels the run. The user hears the text written so far, or the `failed` message if there is none.

## LLM provider

Claude Haiku 5.5, adaptive thinking at effort `low`: no wrong command in 200 turns, the first sentence in 0.6 s for an answer in words and 1.2 s with a command, $0.0001 a turn.

Measured from the Hetzner VPS on 2026-12-17: our prompt, 3.3k tokens, cached; 10 phrases per language, half needing commands faked as lights, timers, weather and music; 10 rounds, the variants alternating.

| Thinking | Language | First sentence, words | First sentence, command | Commands right | Speakable |
|---|---|---|---|---|---|
| Off | ru | 0.66 / 0.84 / 1.03 | 0.96 / 1.18 / 1.46 | 100 of 100 | 57 of 100 |
| Off | en | 0.63 / 0.78 / 1.13 | 1.25 / 1.58 / 2.18 | 100 of 100 | 79 of 100 |
| Adaptive, low | ru | 0.60 / 0.92 / 2.61 | 1.26 / 1.61 / 3.12 | 100 of 100 | 91 of 100 |
| Adaptive, low | en | 0.60 / 1.17 / 1.46 | 1.21 / 1.44 / 1.55 | 100 of 100 | 96 of 100 |

Seconds from the request: median / p90 / worst. A command takes two steps: the call, then the reply.

- Thinking off, the model thinks aloud: «Vienna in December is UTC+1. Tokyo is UTC+9… В Токио сейчас 22:05.», or says the call before making it.
- Adaptive thinks in 1 turn of 6. Its unspeakable replies all come from turns where it didn't think: 17 × 23 worked out aloud in 9 of 10.
- By voice, an agent turn is the fast path's ~1.0 s ([voice](voice.md#latency)) plus 0.6 s, or 1.2 s with a command: past the ~1.5 s [0004](../adr/0004-commands-run-as-jobs.md) lets voice hold. Accepted, for replies that aren't templates.

Not measured, for lack of keys; each needs a plugin first:

| Model | Per 1M tokens, in / out | First answer token, published | EU hosting | On the list for |
|---|---|---|---|---|
| OpenAI gpt-6-luna, no reasoning | $0.10 / $0.50 | 1.65 s | Through sales, +10% | Price; tool use |
| Cerebras gpt-oss-120b, low reasoning | $0.35 / $0.75, unofficial | 0.57 s | No | The fastest published |
| Mistral Small 4 | $0.15 / $0.60 | 1.54 s | Yes, by default | EU hosting |

Out:

| Option | Why not |
|---|---|
| Gemini 3.5 Flash-Lite | Thinking can't be turned off: 4.4 s |
| Groq gpt-oss-120b | Cerebras' model, slower, no parallel tool calls |
| The larger model of each | 2–20 s to the first answer token |
| A local model on the VPS | Its 4 cores read a 1,500-token prompt in ~35 s. Belongs on a home hub with a GPU |
| OpenAI realtime, speech to speech | One vendor for the whole turn ([0005](../adr/0005-streaming-voice-pipeline.md)); $10 / $20 for audio |

A new provider is picked as Claude was:

1. No wrong command in `en` or `ru`.
2. The fastest first sentence from the VPS: median, then the worst.
3. Price, then EU hosting.

## API

The port in the sdk: one step, streamed. The hub runs the loop.

```python
@dataclass(frozen=True)
class Tool:
    name: str  # letters, digits, _ and -: clock-now
    description: str
    parameters: JsonSchema


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    args: JsonValue


@dataclass(frozen=True)
class ToolResult:
    call: str  # ToolCall.id
    content: JsonValue
    failed: bool = False


@dataclass(frozen=True)
class Replay:
    """The step as its provider needs it back, such as its thinking. The hub doesn't read it."""

    content: JsonValue


@dataclass(frozen=True)
class Message:
    role: Literal["user", "assistant"]
    text: str = ""
    calls: Sequence[ToolCall] = ()  # the assistant's
    results: Sequence[ToolResult] = ()  # the user's, answering them
    replay: Replay | None = None  # the assistant's, sent back unchanged


@runtime_checkable
class LanguageModel(Protocol):
    def respond(
        self, system: str, messages: Sequence[Message], tools: Sequence[Tool]
    ) -> AsyncIterator[str | ToolCall | Replay]:
        """One step: text as it's written, the tools it calls, then its replay, if any.

        `system` and `tools` stay the same from turn to turn: a provider may cache them.
        """
        ...
```

Claude needs its thinking back with the results of the calls it thought about, signed; another provider may need nothing, or its own reasoning items.

A provider plugin, as for any port, `plugins/llm/anthropic`:

```python
class AnthropicConfig(BaseModel):
    api_key: SecretStr = secret("ANTHROPIC_API_KEY")
    model: str = "claude-haiku-5-5"
    effort: Literal["low", "medium", "high"] = "low"


plugin = Plugin("anthropic", config=AnthropicConfig)


@plugin.provider
def language_model(config: AnthropicConfig) -> LanguageModel:
    return Claude(config)
```

The answer becomes a stream; a pack's message is one piece:

```python
class Answer:
    language: str
    said: str  # what has been read so far, for the log
    whole: bool  # a pack's message: spoken at once, not a sentence at a time
    ignored: bool  # a follow-up the agent judged not for Felix; known once the text ends

    def __aiter__(self) -> AsyncIterator[str]: ...  # the text as it's written; read once


class Assistant:
    async def answer(
        self, text: str, *, actor: Actor, heard_in: str | None = None, follow_up: bool = False
    ) -> Answer: ...  # joins actor.node's conversation
```

The agent's events, for chat, voice and later the [dashboard](dashboard.md), as 0006 says:

```python
type AgentEvent = TextDelta | ToolStarted | ToolFinished | Done
```

Skills don't change. The docstring is what the LLM reads to choose a command, so it says what the command does:

```python
@plugin.command(examples=["what time is it"])
async def now() -> CurrentTime:
    """Tell the current time."""
```

```toml
# hub.toml
[providers]
language_model = ["anthropic"]   # only when several are installed

[plugins.anthropic]
model = "claude-haiku-5-5"
effort = "low"
```

Without its key, the plugin is off with a warning, and a phrase the fast path misses gets "Не понимаю." as today.

## Evals

`evals/agent` runs the agent alone, without the fast path, on what it gets in use: questions in words, several commands in one phrase, commands no plugin has, arithmetic and dates said oddly. The tools are the installed skills' commands, run for real: weather asks Open-Meteo. The home has one lamp, in the kitchen.

```toml
# evals/agent/ru.toml: phrase → the commands it must run; [] answers in words only
"кто написал «Войну и мир»" = []
"закажи пиццу" = []
"поставь таймер на 10 минут и скажи, какая завтра погода" = [
    { "timers.start" = { duration = "PT10M" } },
    { "weather.forecast" = { day = "+1" } },
]
"сколько будет 17 на 23" = [{ "calculator.calculate" = { expression = "17 * 23" } }]
```

A date is days from the run's today; an expression matches by its value. Arguments a phrase doesn't name keep their defaults: the home's weather has no `zone`.

Conversations: the agent answers the earlier phrases first, so their replies are real, then the phrase that leans on them, by name or as a follow-up. A made-up reply misleads: given «Токио: 22:05» at another hour, the agent asked Tokyo's time again to correct itself. A follow-up for someone else must run nothing and say nothing:

```toml
# evals/agent/ru.toml
[[conversation]]
before = ["какая погода в Париже"]
phrase = "а в Лондоне"
expected = [{ "weather.forecast" = { zone = "Europe/London" } }]

[[conversation]]
before = ["который час"]
phrase = "Маша, одевайся, мы опаздываем"
follow_up = true
expected = "ignore"
```

```
$ uv run poe evals-agent        # every provider whose key is set; cents
agent anthropic en: 35 phrases, right 35, wrong 0, missed 0, others' follow-ups answered 0 of 10, Felix's ignored 0 of 5, language 24 of 25, speakable 25, first sentence 1.50 s median, at most 2.63
agent anthropic ru: 35 phrases, right 35, wrong 0, missed 0, others' follow-ups answered 0 of 10, Felix's ignored 0 of 5, language 25 of 25, speakable 25, first sentence 1.30 s median, at most 2.92
```

| Measure | Fails when |
|---|---|
| Commands: the right ones with the right arguments | Any wrong command runs: a wrong action is worse than none |
| Follow-ups for someone else: answered | Over 1 in 10: Felix interrupts |
| Follow-ups for Felix: ignored | Over 1 in 5: the name every time again |
| Language: the reply's, by the language detector | Any is wrong |
| Speakable: no markdown, at most two sentences | Any isn't |
| First sentence: from the request to the first sentence | Never: the network varies |

- The first sentence above is from a Mac, with a command in 14 of 20 phrases: a command adds a step. The slowest are weather turns: Open-Meteo drops some connects from home, and the plugin retries.
- «391.» and «12.» have no language to detect: those count as unsure, not wrong.
- Every installed provider whose key is set runs, as in `evals/stt`.
- On demand, like `evals/stt`: it needs keys and costs cents.

## Decisions

| Question | Options | Choice, and why |
|---|---|---|
| Where the loop runs | The hub · the provider · a framework | The hub, as 0006 says: limits, events and cancellation work alike for every provider |
| Port shape | Our own messages and stream · OpenAI's chat format · each vendor's types | Our own, small: a vendor maps to it in one plugin and keeps caching and thinking settings to itself; what it needs back travels as a `Replay`. OpenAI's format is a vendor's, and its fields drift |
| Tool names | `clock.now` · `clock-now` | `clock-now`: vendors allow only letters, digits, `_` and `-`. Command names have no `-`, so the mapping is reversible |
| Which commands are tools | Every one · those the actor may run · the nearest by meaning | Every one: a handful now. The actor's, with permissions; the nearest, past ~30 commands |
| Who words the reply | The LLM · packs, for kinds | The LLM: it joins results and the user's words, and isn't a template. Packs stay the fast path's. Costs a step, ~0.6 s, after each command |
| The time | In the message · only through `clock.now` | In the message: «завтра» becomes a date for `weather.forecast` without a step |
| Who computes | The LLM · commands | Commands: calculator, clock. Computing, the LLM thinks first or thinks aloud, and may differ from what the fast path says |
| Memory | Each turn alone · per node · per home | Per node, 10 minutes, the user's choice: a room holds one conversation. Each turn alone made "а в Лондоне?" mean nothing |
| What memory holds | Phrases and replies · also calls and results | Phrases and replies: the reply says what came of a command, in fewer tokens. The agent runs a command again if it needs more |
| Follow-ups | None · after a question back · after every answer | After every answer, the user's choice: «а в Лондоне?» follows any answer, not only a question |
| Window | 5 s · 8 s · minutes | 8 s: time to think of the next question. Longer sends more of the room's talk to STT and the LLM |
| Who judges a follow-up | The LLM, on its text and the conversation · an acoustic model · nobody: answer all | The LLM: it works now, without data. An acoustic model needs recordings of household talk; later |
| A follow-up on the fast path | Fast path first · the agent only | The agent only: the fast path can't tell who a phrase is for |
| How the agent stays silent | A tool, `ignore` · a reserved reply | A tool: structured, and it arrives before a word is spoken |
| Answer | Text · a stream of text | A stream: chat prints as the LLM writes, voice speaks the first sentence early. The fast path yields one piece |
| Sentence splitter | pysbd · our own rule | Our own: it cuts a stream as it arrives; pysbd takes whole texts. The prompt asks for plain sentences, so abbreviations are rare |
| Limits | Configured · constants | Constants, until someone needs another value |
| Thinking | Off · adaptive | Adaptive at effort `low`: off, the model thinks aloud in the reply ([LLM provider](#llm-provider)). The provider's setting |
| First plugin | Anthropic's SDK · one plugin for OpenAI-compatible APIs | Anthropic's SDK: the compatible endpoint drops caching and thinking settings. gpt-6-luna, Cerebras, Mistral and a local llama.cpp server take the OpenAI format: one plugin with a `base_url`, when one of them is needed |
| No LLM | An error · as today | As today: misses get `not_understood`; a missing key warns, as for any plugin |

## Checklist

| Concern | Answer |
|---|---|
| Languages: what the user says and hears | The reply is in the turn's language, any with a pack; the prompt is English. Evals in `en` and `ru` |
| Time: zones, daylight saving | Each message carries the home's local time, weekday and zone, looked up at the turn, so DST is right |
| Errors: what the user hears, what the logs get | The provider fails or a limit hits: the text so far or `failed`; the log names it, `mac: agent failed: …`. A failed command reaches the LLM as its code, and the LLM says it in words |
| Offline: what works without internet | The fast path, as today. A local model later, on a home hub with a GPU |
| Users: who asked, what they may do | Commands run as the turn's actor, as on the fast path. Every command is a tool until permissions |
| Security: untrusted input, secrets | The phrase and tool results are untrusted: an injected phrase runs only what its speaker could ask for. Phrases the fast path misses and every follow-up leave the hub, with the node's conversation: text, its language and the time; no audio. A follow-up for someone else stays out of the memory. The key comes from the environment |
| Latency: how long, against which budget | See [LLM provider](#llm-provider). A follow-up always takes the agent: ~0.6 s more than the fast path, 1.2 s with a command |
| Config: what is configurable | `[providers] language_model`; `model` and `effort` in the provider's `[plugins.<name>]`. Limits, the memory's 10 minutes and the 8 s window are constants |
| Tests: how we check it, evals included | The loop on a fake `LanguageModel` in `felix_sdk.testing`: tools, parallel calls, each limit, failures, cancellation. The splitter in `en` and `ru`. The memory: per node, 10 minutes, 20 turns, what it leaves out. Follow-ups: the window opens and closes, `ignore` ends a turn silently. The plugin against a fake API server. Chat end to end on the fake. Intents evals: «а в Лондоне?» and «а завтра?» aren't sure on the fast path. [Evals](#evals) on demand |
| Plugin authors: what they have to write | Skills: a docstring that says what the command does. An LLM provider: `respond` |

## Out of scope

- Background jobs for long work: with jobs ([0004](../adr/0004-commands-run-as-jobs.md)).
- Telling who's addressed by voice: an acoustic model, once household recordings exist.
- Turning follow-ups off: a setting, when someone wants it.
- Interrupting Felix while it speaks: needs echo cancellation.
- Learning phrases as examples ([0012](../adr/0012-intents-by-meaning-agent-fallback.md)): "который час в Токио" may run `clock.now`, but must not become its example. It needs a rule for when a phrase means exactly its command.
- Wording a fast-path result without a kind: with the first plugin that returns one.
- A filler phrase while the agent works: if waiting ~2.2 s for a command bothers users.
- Fallbacks to a second provider and a local model: with them.
- Confirming risky commands, such as unlocking a door: with permissions.
