# Intents

A phrase in any language → the command it asks for, by meaning; when unsure, no command.

## Goal

```
$ uv run felix chat
> what's the time now
It's 2:05 PM.
> подскажи, который час
Сейчас 14:05.
> таймер на полтора часа
Засекаю 1 час 30 минут.
> который час в Токио
Токио: 22:05.
> сколько дней до девятого мая
До 9 мая 143 дня.
> сколько будет пятнадцать процентов от двухсот
15% от 200 — 30.
> поставь таймер
Не понимаю.
```

## Flow

At start, the hub embeds every command's examples once:

```mermaid
sequenceDiagram
    participant B as Bootstrap
    participant P as Plugins
    participant E as Embedder
    participant M as Matcher
    B->>P: load
    P-->>B: commands, one embedder provider
    B->>E: create: loads the model
    B->>M: examples of every command
    M->>E: embed examples
    E-->>M: vectors
```

A turn:

```mermaid
flowchart LR
    T[phrase] --> X["a place as X"] --> E[embed] --> N["nearest example<br/>of each command"]
    N --> S{"best ≥ threshold<br/>and ahead of the<br/>runner-up by margin?"}
    S -->|yes| C[the command]
    S -->|no| U["not understood<br/>the agent, later"]
```

## Arguments

A matched command reads its arguments from the phrase, through parsers picked by each argument's JSON Schema ([0012](../adr/0012-intents-by-meaning-agent-fallback.md)):

```mermaid
flowchart LR
    T["таймер на<br/>полтора часа"] --> M["matcher:<br/>timers.start"] --> P{"a parser for each<br/>argument's format"}
    P -->|"every required<br/>one found"| C["timers.start<br/>{duration: PT1H30M}"]
    P -->|"one missing"| U[not understood]
```

| Type in the args model | JSON Schema | Reads |
|---|---|---|
| `timedelta` | `"format": "duration"` | «5 минут», «двадцать одну минуту», «на полтора часа», "an hour and a half" |
| `date` | `"format": "date"` | «послезавтра», «девятого мая», «в пятницу», «через неделю», «до Нового года», "the 4th of July" |
| `ZoneInfo` | `"format": "zoneinfo"` | «в Токио», «в Нью-Йорке», «в Японии», "in London" |
| `Arithmetic` | `"format": "arithmetic"` | «двадцать пять плюс семнадцать», «15 процентов от 200», «корень из 144», "12 times 7", "2.5 × 4" |
| `time` | `"format": "time"` | «в 7 утра», «на 7:30», «в половине восьмого», «без пятнадцати семь», «в 2 дня», "at 7 am", "half past six" |
| `TwelveHour` | `"format": "twelve_hour"` | Beside a `time`: true for «в 7», as it may be 19:00; false for «в 7 утра» or «в 19:00» |
| `Weekdays` | `"format": "weekdays"` | «по будням», «каждый день», «по понедельникам и средам», "every Monday and Wednesday"; not «в понедельник», which is a date |
| `DeviceTarget` | `"format": "device_target"` | «люстру», «настольную лампу», «свет на кухне», «все розетки», "the desk lamp", "the lights in the office": [devices](devices.md) |
| `OnOff` | `"format": "on_off"` | «включи», «зажги» as true; «выключи», «погаси» as false; "turn the lamp off" |
| `Brightness` | `"format": "brightness"` | «30 процентов», «на полную», «на минимум» as a level; «ярче», «приглуши» as a step: [devices](devices.md#api) |
| `Shade` | `"format": "shade"` | «синим», «голубой», "cyan" as a hue; «тёплый», «белый», «холодный» as a white |
| `Volume` | `"format": "volume"` | «громкость 30 процентов», «на полную», «на минимум» as a level; «громче», «тише» as a step of 10: [music](music.md#api) |
| `Skip` | `"format": "skip"` | «дальше», «следующий трек», "next" as 1; «предыдущий», «назад», "back" as -1 |

- The parser reads the turn's language. Numbers in words come from number-parser; units and fractions, from the language's word list beside its pack:

```toml
# packages/hub/src/felix_hub/language/ru.toml: words Felix understands
[duration.units]
second = ["секунда", "секунду", "секунды", "секунд", "сек"]
minute = ["минута", "минуту", "минуты", "минут", "минутку", "мин"]
hour = ["час", "часа", "часов"]

[duration.fractions]
"0.5" = ["пол", "половина", "половину", "половиной"]  # «полчаса», «час с половиной»
"1.5" = ["полтора", "полторы"]
```

- Units never reach number-parser: it reads "second" as 2.
- Dates come from dateparser: months, ordinals, relative days and years. The word list adds what it misses: holidays and weekdays in other cases, «до пятницы». «Сейчас» names no day, though dateparser reads it as today: «какая сейчас погода» is the weather now.
- A time of day comes from the word list too: dateparser read 2 of 10 Russian ones. It's no date: «на 7:30» names no day, «на 9 мая в 10 утра» names May 9.
- A bare number is a time only after «в», «на» or "at", or with «утра», «часов»: «засеки 3 минуты» and «через 3 дня» hold none.
- A date is read against the home's today, in `hub.timezone`. Without a year, it's the nearest one today or later: «до 9 мая» in December means next May. A weekday is the next one after today.
- A place is a city named for its time zone, ~450 of them: «Новосибирск», «Нью-Йорк», «Токио». Or a country, ~250: its only zone, or CLDR's primary one, as for China. Russia, the US and others with several zones need a city.
- The matcher hears a place as X, in phrases and in examples in every pack's language: «который час в Лондоне» → «который час в X». So the example with Tokyo covers every city.
- An expression, `Arithmetic` in `felix-protocol`, is Python's syntax, cut down: numbers, `+ - * / **`, `sqrt(x)`, `percent_of(p, x)`. «пятнадцать процентов от двухсот» → `percent_of(15, 200)`, "seven squared" → `7 ** 2`. «пять» alone is no expression.
- Operations and decimals in words come from the word list; digits and symbols, «2,5 × 4» or "15%", work in any language:

```toml
# ru.toml
[arithmetic]  # between numbers, before one or after it
"+" = ["плюс", "прибавить"]
"*" = ["умножить на", "помножить на"]
percent_of = ["процентов от", "процента от"]
sqrt = ["корень из"]
squared = ["в квадрате"]

[arithmetic.decimals]  # «3 целых 5 десятых»
point = ["целых", "целая"]
"10" = ["десятых", "десятая"]
```

- The matcher hears an expression's numbers as X: «сколько будет X плюс X». Numbers outside one stay as said.
- Device names and rooms are the home's devices' own, matched by their Snowball stems: «люстру» is «Люстра», «в гостиной» is «Гостиная». The matcher hears them as X: «включи X». A kind word, «свет» or «розетки», comes from the word list and means every device of the kind; so does a lamp called «Свет». Two devices, rooms or kinds in one phrase are the agent's, and so is a room the home hasn't: «на кухне», after a word from the list's `places`.
- City, country, month and weekday names come from CLDR, so every language has them. The word list says how a name changes with its case:

```toml
# ru.toml
[inflection]  # «Москва» → «Москве», «Япония» → «Японии», «пятница» → «пятницы»
drop = ["а", "я", "ь", "й"]
endings = ["е", "и", "у", "ю", "ы", "ой", "ей", "ом", "ем", "ии", "ию"]

[date.holidays]  # fixed dates; Christmas is 12-25 in en.toml
"01-01" = ["новый год"]
"01-07" = ["рождество"]
```

- A command whose required argument no parser reads stays unmatched, as before. So does one whose phrase gives fewer than its schema's `minProperties`: «сделай X бирюзовым» names no shade the list has, so the agent sets it.
- A brightness or volume level is heard as X: «яркость X 30 процентов». A colour is heard as the language's blue, not as X, which would make «сделай свет красным» sound like «включи свет в X».
- Evals give a command with arguments a table, phrase by phrase; a wrong argument fails like a wrong command:

```toml
# evals/intents/ru.toml
["timers.start"]
"поставь таймер на 5 минут" = { duration = "PT5M" }
"таймер на полтора часа" = { duration = "PT1H30M" }
```

## Embedding provider

The model runs behind a port in the sdk; a provider plugin implements it, as [0008](../adr/0008-providers-with-fallbacks.md) requires. This is the first provider port.

Measured on 9 typical commands with 3 English examples each; 24 paraphrases and 12 near misses per language, such as "который час в Токио":

| Model | Download | Top-1 en / ru | Hits with no wrong action, en / ru | Per phrase | Memory |
|---|---|---|---|---|---|
| paraphrase-multilingual-MiniLM-L12-v2 | 224 MB | 24 / 21 | 17 / 17 | 1.4 ms | 0.7 GB |
| paraphrase-multilingual-mpnet-base-v2 | 1.1 GB | 24 / 24 | 20 / 22 | 4.2 ms | 1.5 GB |
| **the same, int8** | **266 MB** | **24 / 23** | **20 / 22** | **1.8 ms** | **0.8 GB** |
| Qwen3-Embedding-0.6B, int8 | 1.1 GB | 22 / 22 | 12 / 7 | 124 ms | |
| potion-multilingual-128M, static | 512 MB | 21 / 14 | 9 / 4 | < 0.1 ms | |

Out of 24, on an Apple M-series CPU through ONNX Runtime.

With the clock as the only command, nothing competes with it, so the threshold alone keeps near misses out:

| Clock examples | Closest near miss | Threshold with no wrong action | Paraphrases that pass |
|---|---|---|---|
| English | "which date is it", 0.76 | 0.77 | 8 of 12 |
| English and Russian | "таймер на час", 0.88 | 0.89 | 4 of 12 |

Examples in the user's language also pull in phrases that only share words with them. So evals, not intuition, decide when a language gets its own examples.

## API

A provider plugin:

```python
from felix_sdk import Embedder, Plugin

plugin = Plugin("fastembed")


@plugin.provider
def embedder() -> Embedder:
    return FastEmbedder()
```

The port in the sdk:

```python
class Embedder(Protocol):
    """Phrases to vectors: close meanings, close vectors."""

    @property
    def threshold(self) -> float: ...  # the nearest example is at least this similar

    @property
    def margin(self) -> float: ...  # and this far ahead of the runner-up command

    async def embed(self, texts: Sequence[str]) -> list[list[float]]: ...
```

Skills don't change: `examples` stay plain phrases, in any language. An argument's type says what to read:

```python
from felix_sdk import Arithmetic, Calculated, CannotCalculate


class Calculation(BaseModel):
    expression: Arithmetic  # "25 + 17", "percent_of(15, 200)"


@plugin.command(examples=["what's 2 plus 2", "what is 15 percent of 200"])
async def calculate(what: Calculation) -> Calculated | CannotCalculate: ...
```

Evals, one file per language:

```toml
# evals/intents/ru.toml: phrases by the command they must run; none: no command
"clock.now" = ["подскажи, который час", "сколько сейчас времени"]
none = ["таймер на час", "который час в Урюпинске", "во сколько закрывается магазин"]
```

## Decisions

| Question | Options | Choice, and why |
|---|---|---|
| Model | The table above | paraphrase-multilingual-mpnet-base-v2, int8: the best on both languages at MiniLM's cost. Apache-2.0, revision pinned |
| Runtime | sentence-transformers on PyTorch · fastembed on ONNX Runtime · our own ONNX code | fastembed (Apache-2.0): no PyTorch, any model by name for evals, maintained by Qdrant |
| Where it runs | A hub adapter · a provider plugin | Plugin `plugins/embedding/fastembed`: [0008](../adr/0008-providers-with-fallbacks.md) and [0012](../adr/0012-intents-by-meaning-agent-fallback.md) call the model a provider |
| How a plugin offers a provider | `@plugin.provides(EMBEDDER)` with a port token · a decorator per port · the factory's return annotation names the port | Return annotation, as commands pick parameters by type. mypy rejects a Protocol passed as `type[P]` |
| Matching | Nearest example · centroid per command · trained classifier | Nearest example of each command: a new example works at once, no training |
| Threshold and margin | Global · per model · per command | Per model, declared by its provider and set by evals; `[plugins.fastembed]` in the [config](config.md) overrides them |
| Example languages | English only · any language · a map per language | Any language in one list. English first; another language only if its evals improve |
| Several embedders installed | The first · config picks · error | `[providers] embedder` in the [config](config.md) picks; without it, an error naming them |
| None installed | Fall back to exact matching · error | An error naming the plugin to install: a second matcher would be kept only for this |
| Vector math | Pure Python · numpy | numpy in the hub (BSD-3-Clause): 500 examples × 768 numbers per phrase |
| Arguments | The LLM · a regex per command · parsers by JSON Schema | Parsers by schema, as [0012](../adr/0012-intents-by-meaning-agent-fallback.md) says: a plugin writes a type, not a grammar; instant and offline |
| A required argument missing | The runner-up command · not understood | Not understood: the phrase asked for this command, so another would be a wrong action. The agent tries, later |
| Numbers in words | Our own tables · number-parser · text2num | number-parser (BSD-3-Clause): Russian and English, «двадцать одну» included, pure Python. No release since 2023, so it stays behind the parser. text2num has no Russian |
| Duration words | In code · a word list per language beside its pack | Beside the pack: a new language brings what Felix says and what it understands in one folder |
| Dates | Our own parser on CLDR · dateparser | dateparser (BSD-3-Clause): «девятого мая», «через неделю», "the 4th of July" in about 1 ms, in 200 languages. Its gaps, holidays and «до пятницы», are word lists |
| Places | CLDR's zone cities and countries · GeoNames | CLDR, through babel: named in every language, no new data. «Пекин» or «Дели» name no zone: GeoNames waits for a skill that needs them |
| A country with several zones | Its first zone · CLDR's primary zone · a city | The primary zone: Shanghai for China. Without one, a city: Russia's first zone is Astrakhan |
| Case forms of names | pymorphy3 · endings beside the pack | Endings: pymorphy's Russian dictionary is CC BY-SA, and names need only a few endings |
| A place argument | `ZoneInfo` · a place type in the sdk | `ZoneInfo`: all the clock needs, and the weather, as tzdata has its city's coordinates: [weather](weather.md#decisions) |
| A place in the phrase | Embedded as said · more examples · heard as X | X: as said, the city outweighed the question. Examples with Tokyo missed London; more cities caught only those, and Moscow sent «во сколько поезд в Москву» to the clock |
| An expression's form | A JSON tree · two operands and an operator · Python's syntax, cut down | Python's: one string the hub reads and says, the plugin evaluates with `ast`, and an LLM writes unaided. Percent is `percent_of`: `%` reads as modulo |
| Numbers in the phrase | Embedded as said · heard as X everywhere · as X in an expression | As X in an expression. As said, 2 of 12 sums reached the threshold on English examples; as X, 10. Everywhere sent «на какой день недели выпадает 31 декабря» to `days_until` |
| Precedence | Left to right, as said · arithmetic's | Arithmetic's: «2 плюс 2 умножить на 2» is 6, as Google says |
| A date without a year | This year's · the nearest today or later | The nearest: «сколько дней до 9 мая» in December counts to next May |
| Today's date and a date's weekday | Two commands · one, today by default | One, `clock.date`: the model hears them alike, and two sent «какой день недели был 1 января» to today, a wrong answer |

## Checklist

| Concern | Answer |
|---|---|
| Languages: what the user says and hears | Any of the model's ~50 languages on the way in; arguments in those with a word list, `en` and `ru`. Place, month and weekday names in any CLDR language; digits and arithmetic symbols in any. Evals in both |
| Time: zones, daylight saving | Dates are read against the home's today, in `hub.timezone`. Zones and DST come from the IANA database |
| Errors: what the user hears, what the logs get | Unsure: "I don't understand." No embedder, or the first download fails: the hub doesn't start and says why |
| Offline: what works without internet | Everything after the model's first download |
| Users: who asked, what they may do | Doesn't apply: the same for every user |
| Security: untrusted input, secrets | ONNX files are data, not code, unlike pickled PyTorch weights. Downloaded over HTTPS at a pinned revision. Phrases stay on the hub. An expression is parsed by `ast` against a whitelist, never `eval`: it may come from the LLM later |
| Latency: how long, against which budget | About 2 ms per phrase of the 1 s budget, on a worker thread so the event loop keeps serving. Examples embed at start: 500 in 0.5 s. A date or an expression takes about 1 ms, a place 0.6 ms; dateparser adds 0.5 s to the start |
| Config: what is configurable | The provider, in `[providers] embedder`; threshold and margin, in `[plugins.fastembed]`. Models cache in `$XDG_CACHE_HOME/felix`, by default `~/.cache/felix` |
| Tests: how we check it, evals included | The matcher on a fake embedder. Evals with the real model in `poe check`: any wrong command or argument fails, hits are reported. Each parser on tables of phrases in `en` and `ru`. End to end in `en` and `ru`. CI caches the model |
| Plugin authors: what they have to write | Skills: a few English examples, as today; an argument typed as in [the table](#arguments) is read from the phrase. Providers: one factory with the port as return annotation |

## Out of scope

- Detecting a turn's language: the next branch. lingua picked it right in 72 of 72 phrases, in 0.2 ms.
- Cities without a zone, «Пекин»; device names: with the skills that need them.
- Arithmetic said verb first, «раздели 100 на 7», "multiply 6 by 7"; fractions in words, «две трети»; percent change, "200 plus 15%"; follow-ups, «а теперь на 2».
- Movable holidays such as Easter; days since a date.
- Unsure phrases, learning new examples, wording results without a kind: the [agent](agent.md).
- Provider fallbacks, health checks, decorators: with the second provider.
- Catching requests for capabilities nobody provides, beyond the threshold: if evals show the need.
