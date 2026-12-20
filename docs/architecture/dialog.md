# Dialog

One turn: a phrase comes in, a reply in the same language goes out. Plugins return data; the hub picks the words.

## Goal

```
$ uv run felix chat
> what time is it
It's 2:05 PM.
> который час
Сейчас 14:05.
> включи Imagine Dragons
Не понимаю.
```

Russian phrases on the way in: [intents](intents.md).

## Flow

```mermaid
sequenceDiagram
    participant I as Chat or voice
    participant A as Assistant
    participant D as Language detector
    participant M as Intents
    participant C as Commands
    participant P as Plugin
    participant R as Replies
    I->>A: turn: text, actor, language STT heard if spoken
    A->>D: text, among en and ru
    D-->>A: ru
    A->>M: text
    M-->>A: clock.now
    A->>C: invoke clock.now
    C->>P: now()
    P-->>C: CurrentTime(time)
    C-->>A: succeeded, kind current_time
    A->>R: outcome, language
    R-->>A: Сейчас 14:05.
    A-->>I: reply
```

How replies pick the words:

```mermaid
flowchart LR
    S[succeeded] --> K{reply kind?}
    K -->|yes| P["the kind's message<br/>from the language pack"]
    K -->|no| L["the LLM words the data<br/>arrives with the agent"]
    L -.->|until then| D["the done message"]
    F[failed] --> E["the failed message"]
```

## Reply kinds

A reply kind is a result the hub knows how to say in every language. Kinds live in `felix-protocol`, so a plugin in any language can return one.

| Kind | Fields | en | ru |
|---|---|---|---|
| `current_time` | `time`: instant with offset | It's 2:05 PM. | Сейчас 14:05. |
| `time_in` | `time`; `zone`, where it's said | It's 8:05 AM in New York. | Нью-Йорк: 08:05. |
| `weekday_of` | `date` | May 9 is a Sunday. Today is Thursday, December 17. | 9 мая будет воскресенье. Сегодня четверг, 17 декабря. |
| `days_until` | `date`; `days` between it and today | 143 days until May 9. | До 9 мая 143 дня. |
| `calculated` | `expression`; `result`, rounded to 2 places, or to 2 significant digits below 0.01; `approximate` if it was | 25 plus 17 is 42. 100 divided by 3 is about 33.33. | 25 плюс 17 — 42. 100 разделить на 3 — примерно 33,33. |
| `cannot_calculate` | `reason`: `division_by_zero`, `too_big` over 10¹⁵, or `not_real` | You can't divide by zero. | На ноль делить нельзя. |
| `weather_now` | `temperature`, °C; `condition`; today's `precipitation_chance`, %; `zone`, none at home | It's 3°C, overcast, 80% chance of precipitation. | Сейчас 3 °C, пасмурно, вероятность осадков 80%. |
| `weather_on` | `date`; `low`, `high`, °C; `condition`; `precipitation_chance`; `zone` | Tomorrow: 2 to 7°C, rain, 60% chance of precipitation. | Завтра от 2 до 7 °C, дождь, вероятность осадков 60%. |
| `no_forecast` | `date`: past, or beyond the forecast | There's no forecast for May 9. | На 9 мая прогноза нет. |
| `timer_started` | `duration` | Timer set for 5 minutes. | Засекаю 5 минут. |
| `timer_elapsed` | `duration`: as set | The timer for 5 minutes is done. | Таймер на 5 минут закончился. |
| `timers_left` | `left`: durations, soonest first | 4 minutes 52 seconds left. | Ещё 4 минуты 52 секунды. |
| `timer_cancelled` | `duration`: as set | Timer for 5 minutes cancelled. | Отменил таймер на 5 минут. |
| `soonest_timer_cancelled` | `duration`: as set | Soonest timer for 5 minutes cancelled. | Отменил ближайший таймер на 5 минут. |
| `no_such_timer` | `duration`: as said | There's no timer for 10 minutes. | Таймера на 10 минут нет. |
| `no_timers` | | There are no timers. | Таймеров нет. |
| `which_timer` | | There are several timers: say which, by its duration. | Таймеров несколько: скажите, на сколько тот, что отменить. |
| `alarm_set` | `at`: its first ring; `days` it repeats on, none: once | Alarm set for tomorrow at 7:00 AM. Alarm set on weekdays at 6:30 AM. | Будильник на завтра, 07:00. Будильник по будням, 06:30. |
| `alarm_in_past` | `at`: the time asked for, gone | It's already past 7:00 AM today. | Сегодня уже позже 07:00. |
| `alarm_ringing` | `at`: the time it was set for | Alarm: 7:00 AM. | Будильник, 07:00. |
| `alarms` | `alarms`: each one's next ring `at` and `days`, soonest first | Alarms: on weekdays at 6:30 AM and tomorrow at 7:00 AM. | Будильники: по будням в 06:30 и завтра в 07:00. |
| `alarm_cancelled` | `at`, `days`: as set | Alarm for tomorrow at 7:00 AM cancelled. | Отменил будильник на завтра, 07:00. |
| `soonest_alarm_cancelled` | `at`, `days`: as set | Soonest alarm for tomorrow at 7:00 AM cancelled. | Отменил ближайший будильник на завтра, 07:00. |
| `no_such_alarm` | `time`: as said | There's no alarm for 7:00 AM. | Будильника на 07:00 нет. |
| `no_alarms` | | There are no alarms. | Будильников нет. |
| `which_alarm` | | There are several alarms: say which, by its time. | Будильников несколько: скажите, на какое время тот, что отменить. |
| `devices_switched` | `on`; `count` of devices | Turned off. Turned off 2 devices. | Выключил. Выключил 2 устройства. |
| `device_unreachable` | `name`, as its app has it | Гирлянда isn't answering. | Гирлянда не отвечает. |
| `devices_offline` | | I can't reach the devices at home right now. | Устройства дома сейчас недоступны. |
| `no_devices` | | I found no such devices. | Не нашёл таких устройств. |
| `music_playing` | `title`; `artists`, as the service names them | Playing One by Metallica. | Включил: Metallica, «One». |
| `music_paused` | | Paused. | Поставил на паузу. |
| `music_volume` | `level`, 0–100 | Volume 30 percent. | Громкость 30 процентов. |
| `now_playing` | `title`, `artists`, `album`; `paused` | One by Metallica, paused. | Metallica, «One», на паузе. |
| `nothing_playing` | | Nothing's playing. | Сейчас ничего не играет. |
| `music_failed` | `failure`: a `MusicFailure` | The music speaker is off. | Колонка для музыки выключена. |

The hub's own messages:

| Message | When | en | ru |
|---|---|---|---|
| `done` | Success with no kind to say | Done. | Готово. |
| `not_understood` | No command matched, and no [agent](agent.md) runs | I don't understand. | Не понимаю. |
| `failed` | Any failure, the agent's before it said anything too | That didn't work. | Не получилось. |
| `said_elsewhere` | After a [job](jobs.md#flow) said on another node, its own being off; `node`: its own | Sorry, I'm saying it here: the bedroom speaker is off. | Извини, говорю отсюда: колонка «bedroom» выключена. |

- A result is either a reply kind, possibly subclassed to add fields for other callers, or the plugin's own model.
- A kind joins the vocabulary when a plugin needs it and it isn't specific to that plugin. Its PR adds its message to every pack.

## Language packs

One [Fluent](https://projectfluent.org) file per language in the hub: `packages/hub/src/felix_hub/language/<code>.ftl`.

```ftl
current_time = Сейчас { DATETIME($time, timeStyle: "short") }.
done = Готово.
not_understood = Не понимаю.
failed = Не получилось.
```

- Plural rules and date, time and number formats come from each language's CLDR data.
- `DURATION` splits a duration into hours, minutes and seconds, says each with the pack's `unit_*` message and joins them as CLDR joins units: «1 час 30 минут». A list of durations becomes a list: «4 минуты и 12 минут».

```ftl
timer_started = Засекаю { DURATION($duration, case: "accusative") }.
timers_left = Ещё { DURATION($left) }.

unit_minute = { $case ->
        [accusative] { $n -> [one] { $n } минуту [few] { $n } минуты *[many] { $n } минут }
       *[nominative] { $n -> [one] { $n } минута [few] { $n } минуты *[many] { $n } минут }
    }
```

- `DATE` says a day and month, plus the year if it's over half a year off, through the pack's `date_with_year`: «9 мая», «1 января 2026 года». `WEEKDAY`: «воскресенье»; with `as: "number"`, 1 to 7 from Monday, for words that agree with the day.
- `WHEN` tells a date `past`, `today`, `tomorrow` or `future` at home, so a pack picks the tense; a message without `tomorrow` takes its default:

```ftl
weekday_of = { WHEN($date) ->
        [past] { DATE($date) } { WEEKDAY($date, as: "number") -> [3] была  *[other] был } { WEEKDAY($date) }.
        [today] Сегодня { WEEKDAY($date) }, { DATE($date) }.
       *[future] { DATE($date) } будет { WEEKDAY($date) }.
    }
time_in = { PLACE($zone) }: { DATETIME($time, timeStyle: "short") }.
```

- Instants are said in the home time zone, or in the kind's `zone`. `PLACE` names a zone by its city, from CLDR: «Токио». A time of day is said as CLDR writes it short: «07:00», "7:00 AM".
- `DAYS` says weekdays through the pack's `days_*` and `day_*` messages: «каждый день», «по будням», «по понедельникам и средам». None selects as `once`. `ALARMS` lists alarms, each through the pack's `alarm_listed`; `NAMES` joins names as CLDR joins a list: «Кровать и Стол»; `COUNT` selects on how many a list has:

```ftl
alarms = { COUNT($alarms) -> [one] Будильник *[other] Будильники }: { ALARMS($alarms) }.
alarm_listed = { DAYS($days) ->
        [once] { WHEN($at) -> [tomorrow] завтра *[other] { DATE($at) } }
       *[other] { DAYS($days) }
    } в { DATETIME($at, timeStyle: "short") }
```

- `EXPRESSION` says an [arithmetic expression](intents.md#arguments) through the pack's `expression_*` messages, its numbers as the language writes them:

```ftl
calculated = { EXPRESSION($expression) } — { $approximate ->
        [true] примерно { $result }
       *[false] { $result }
    }.
expression_percent_of = { $a }% от { $b }
expression_sqrt = корень из { $a }
```

- A decimal is said with every digit it has, as the plugin rounded it. A yes-or-no field selects as `true` or `false`; an empty one, as `none`.
- `TEMPERATURE` says degrees with CLDR's unit: «3 °C», "3°C". `CONDITION` says the weather, one of `clear`, `partly_cloudy`, `overcast`, `fog`, `drizzle`, `rain`, `snow`, `thunderstorm`, in the pack's `condition_*` word: «пасмурно».
- A reply starts with a capital letter, as an expression may open it: "The square root of 144 is 12."
- The languages Felix speaks are the packs that exist: `en` and `ru` to start.

## Language of a turn

```mermaid
flowchart LR
    T[turn's text] --> D{"detector, among<br/>the packs' languages"}
    D -->|sure| L[turn language]
    D -->|"unsure, failed<br/>or none installed"| V{"STT heard<br/>a language?"}
    V -->|"yes: voice"| L
    V -->|"no: typed"| H[hub.language]
    H --> L
```

- The text's language wins over STT's: STT labels a whole phrase by its first words, so a Russian one opening with "Sultan Morocco" came out `en`.
- The detector chooses only among languages with a pack: Felix answers in no other, and among few languages even "ok" or "да" comes out right.
- With one pack, nothing is detected.
- Latin words in a phrase with another script are names, as in "включи Imagine Dragons"; detection ignores them.
- A reply uses the pack of the turn's language, or `hub.language`'s if it has none.

### Language detector

A port in the sdk; the provider plugin `plugins/langid/lingua` implements it, as [0008](../adr/0008-providers-with-fallbacks.md) requires.

Measured on the 42 intents eval phrases plus 18 short ones such as "ok", "next song", "да" and "громче"; for languages sharing a script, 31 German and French ones added:

| Detector | Among all its languages, wrong of 60 | Among en, ru, wrong of 60 | Among en, de, fr, ru, wrong of 91 | Mixed, right of 7 | Per phrase | Memory | Installed |
|---|---|---|---|---|---|---|---|
| **lingua** | 1, unsure 35 | **0** | **1, unsure 8** | 3; **7 with names ignored** | 0.004 ms | **3 MB** | 304 MB |
| py3langid | 14 | 0 | 6 | 7 | 0.14 ms | 121 MB | 4 MB |
| fastText lid.176 | 3 | 1 | 3 | 7 | 0.014 ms | 3 MB | 1 MB |
| langdetect | 18 | | | | 0.6 ms | 65 MB | |
| Script: Cyrillic or Latin | 0 | 0 | 31 | 2 | | 0 | 0 |

Mixed: Russian commands with Latin names, such as "открой YouTube". lingua at minimum relative distance 0.2; at 0 it is never unsure, and gets 13 and 3 wrong: "ok" → Zulu. On an Apple M-series CPU.

## API

A plugin returns a kind and writes no words:

```python
from felix_sdk import CurrentTime, Plugin

plugin = Plugin("clock")


@plugin.command(examples=["what time is it", "what's the time"])
async def now() -> CurrentTime:
    """Tell the current time."""
    return CurrentTime(time=datetime.now(UTC))
```

A language detector returns one of the languages it is given, or None when unsure:

```python
@runtime_checkable
class LanguageDetector(Protocol):
    async def detect(self, text: str, among: Collection[str]) -> str | None: ...
```

A failure carries a code for callers and a message for the log. The user hears the pack's `failed`:

```python
raise CommandError("no_alarm", "no alarm is set")
```

## Decisions

| Question | Options | Choice, and why |
|---|---|---|
| Who picks the words | Plugin templates per language, as in the skeleton · plugin writes English, the hub translates · hub vocabulary of kinds, the LLM for the rest · the LLM for every reply | Kinds plus the LLM. Plugins write no words; common replies are instant, exact and offline in every language: [0013](../adr/0013-plugins-return-data-hub-picks-words.md) |
| Message format | `str.format` · gettext · ICU MessageFormat · Fluent | Fluent: plural rules per language, CLDR formats, built for translators. `fluent.runtime` (Apache-2.0) has had no release since 2023 but works on Python 3.14; it stays behind the pack adapter so it can be replaced |
| Where kinds live | `sdk` · `protocol` | `protocol`: plugins in any language return them. `sdk` re-exports them |
| Where packs live | In the hub · a plugin per language | In the hub while languages are few and change with the vocabulary |
| Plugin error messages | Spoken · logged | Logged: they're in the developer's language |
| Language of a turn | Configured · per turn | Per turn: detected, else STT's, else `hub.language` |
| Voice: STT's language or the text's | STT's · the text's, else STT's | The text's: we answer the text. STT mislabeled 1 of 40 [FLEURS](voice.md#evals) clips; detection got it right. Gladia's `code_switching` fixes its label too, but costs 1–2 points of WER |
| Detect among | Every language · the packs' languages | The packs': among all, short phrases come out wrong or unsure, and Felix can't answer in a language without a pack |
| Detector | lingua · py3langid · fastText lid.176 · langdetect · script only | lingua (Apache-2.0): the fewest mistakes where languages share a script, can say "unsure", 3 MB in memory. It installs 304 MB, as its wheel holds every language. fastText's model is CC-BY-SA-3.0; a script check can't tell English from German |
| Where it runs | A hub adapter · a provider plugin | Plugin `plugins/langid/lingua`: a capability with alternatives, as [0008](../adr/0008-providers-with-fallbacks.md) says. Uninstalled or `enabled = false`: every typed turn is in `hub.language`, a spoken one in STT's |
| Unsure | `hub.language` · the conversation's last language | STT's with voice, else `hub.language`, the home's usual language. The plugin is unsure below a minimum relative distance of 0.2: an unsure answer falls back to the likely language, a wrong one doesn't |
| Mixed scripts | The whole phrase · Latin words in another script are names | Names: artists and apps keep their Latin spelling in Russian. lingua alone says "включи Spotify" is English |
| `chat --language` | Keep · remove | Remove: detection replaces it |
| Saying durations | babel's CLDR units · units in the pack | In the pack: Russian needs the case, «засекаю 1 минуту», and babel reads no cases from CLDR |
| Saying dates | Fluent's `DATETIME` · our `DATE` and `WEEKDAY` | Ours: fluent.runtime's `DATETIME` takes only `dateStyle` and `timeStyle`, and those say «9 мая 2027 г.» |
| Tense | One wording · the pack picks with `WHEN` | `WHEN`: «9 мая будет воскресенье», «было» |
| Saying a result | The result alone · the expression too | The expression too: Felix may hear «пятьдесят» for «пятнадцать», and the user can't see what it heard |
| Who rounds | The plugin · the hub | The plugin: precision is part of the answer. The hub says every digit it gets |
| Naming a place | The zone's city · as the user said it · not at all | The zone's city: repeating it confirms what was heard. In the nominative, «Токио: 22:05», as CLDR has no locative for «в Токио». «в Японии» gets Tokyo, its zone's city |

## Checklist

| Concern | Answer |
|---|---|
| Languages: what the user says and hears | Any language with a pack, detected per turn. Plugins carry no words. `en` and `ru` to start |
| Time: zones, daylight saving | Kinds carry instants with an offset. Packs say them in the home zone, or the kind's `zone`, looked up at reply time so DST is right, in the locale's 12- or 24-hour format. `WHEN` compares with the home's today |
| Errors: what the user hears, what the logs get | The user hears the pack's `failed`. Plugin messages and crashes go to the log. A failed detection is logged; the turn goes on as if unsure |
| Offline: what works without internet | Packs and lingua work offline. A result without a kind needs the LLM; offline it gets `done` |
| Users: who asked, what they may do | Unchanged: the actor travels with the command. Per-user language comes with users |
| Security: untrusted input, secrets | Plugins send data, not templates, so nothing they send is executed as a format. Phrases stay on the hub |
| Latency: how long, against which budget | Detecting and formatting take well under a millisecond each: 0.03 ms to detect a spoken sentence. The first detection loads two language models: 7 ms |
| Config: what is configurable | `hub.language` and `hub.timezone` in the [config](config.md); `[providers] language_detector` picks among several detectors |
| Tests: how we check it, evals included | Every pack has every message; every kind renders in every language. `evals/langid`: every intents phrase plus short and mixed ones; any wrong language fails, unsure ones are reported. `evals/stt`: the turn's language on real speech, [voice](voice.md#evals). End to end: `en` and `ru` in one chat |
| Plugin authors: what they have to write | Return a kind when one fits. No reply files. A detector: one method |

## Out of scope

- Wording results without a kind with the LLM: with the first plugin that returns one, [agent](agent.md#out-of-scope).
- The language STT hears: [voice](voice.md).
- Taking an unsure turn's language from its [conversation](agent.md#conversation): if unsure turns go wrong.
- Limiting detection to the languages a home speaks: once two packs share a script.
- Error kinds such as `not_found`: once a failure needs words of its own. «Таймеров нет» is a result, `no_timers`.
- Per-user language and a 12- or 24-hour preference: with users.
- A city's date when it differs from home's: «Токио: 2:05» doesn't say it's tomorrow there.
