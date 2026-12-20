"""Reply kinds: results the hub can say in every language. See docs/adr/0013."""

from datetime import date, time, timedelta
from decimal import Decimal
from typing import Annotated, Final, Literal
from zoneinfo import ZoneInfo

from pydantic import AwareDatetime, BaseModel, Field

from felix_protocol.arithmetic import Arithmetic
from felix_protocol.music import MusicFailure
from felix_protocol.times import Weekdays


class Reply(BaseModel, frozen=True):
    """A result the hub can say in every language.

    Subclass a kind to add fields for other callers; the hub says only the kind's own fields.
    """

    kind: str


class CurrentTime(Reply, frozen=True):
    """The time now."""

    kind: Literal["current_time"] = "current_time"
    time: AwareDatetime


class TimeIn(Reply, frozen=True):
    """The time now in `zone`, named by its city."""

    kind: Literal["time_in"] = "time_in"
    time: AwareDatetime
    zone: ZoneInfo


class WeekdayOf(Reply, frozen=True):
    """The day of the week `date` falls on; for today, the date too."""

    kind: Literal["weekday_of"] = "weekday_of"
    date: date


class DaysUntil(Reply, frozen=True):
    """`days` between today, at home, and `date`, before or after it."""

    kind: Literal["days_until"] = "days_until"
    date: date
    days: int = Field(ge=0)


class Calculated(Reply, frozen=True):
    """An expression and its result, rounded as it should be said."""

    kind: Literal["calculated"] = "calculated"
    expression: Arithmetic
    result: Decimal
    approximate: bool = False
    """Whether `result` was rounded: «примерно 33,33»."""


class CannotCalculate(Reply, frozen=True):
    """An expression without an answer to say."""

    kind: Literal["cannot_calculate"] = "cannot_calculate"
    reason: Literal["division_by_zero", "too_big", "not_real"]


type Condition = Literal[
    "clear", "partly_cloudy", "overcast", "fog", "drizzle", "rain", "snow", "thunderstorm"
]
"""The weather in a word each pack has."""
type Celsius = int
type Percent = Annotated[int, Field(ge=0, le=100)]


class WeatherNow(Reply, frozen=True):
    """The weather now at home, or in `zone`, named by its city."""

    kind: Literal["weather_now"] = "weather_now"
    temperature: Celsius
    condition: Condition
    precipitation_chance: Percent
    """Today's."""
    zone: ZoneInfo | None = None


class WeatherOn(Reply, frozen=True):
    """The weather on `date` at home, or in `zone`."""

    kind: Literal["weather_on"] = "weather_on"
    date: date
    low: Celsius
    high: Celsius
    condition: Condition
    precipitation_chance: Percent
    zone: ZoneInfo | None = None


class NoForecast(Reply, frozen=True):
    """No forecast for `date`: it's past, or too far ahead."""

    kind: Literal["no_forecast"] = "no_forecast"
    date: date


class TimerStarted(Reply, frozen=True):
    """A timer started: it ends after `duration`."""

    kind: Literal["timer_started"] = "timer_started"
    duration: timedelta


class TimerElapsed(Reply, frozen=True):
    """A timer ended; `duration` is what it was set to."""

    kind: Literal["timer_elapsed"] = "timer_elapsed"
    duration: timedelta


class TimersLeft(Reply, frozen=True):
    """How long each running timer has left, soonest first."""

    kind: Literal["timers_left"] = "timers_left"
    left: list[timedelta] = Field(min_length=1)


class NoTimers(Reply, frozen=True):
    """No timer is running."""

    kind: Literal["no_timers"] = "no_timers"


class TimerCancelled(Reply, frozen=True):
    """A timer is cancelled; `duration` is what it was set to."""

    kind: Literal["timer_cancelled"] = "timer_cancelled"
    duration: timedelta


class SoonestTimerCancelled(Reply, frozen=True):
    """Of several timers set to `duration`, the one ending first is cancelled."""

    kind: Literal["soonest_timer_cancelled"] = "soonest_timer_cancelled"
    duration: timedelta


class NoSuchTimer(Reply, frozen=True):
    """No timer is set to `duration`, so none is cancelled."""

    kind: Literal["no_such_timer"] = "no_such_timer"
    duration: timedelta


class WhichTimer(Reply, frozen=True):
    """Several timers run, so none is cancelled until the user says which."""

    kind: Literal["which_timer"] = "which_timer"


class AlarmSet(Reply, frozen=True):
    """An alarm is set: it rings `at`, then on its `days`, if it has any."""

    kind: Literal["alarm_set"] = "alarm_set"
    at: AwareDatetime
    days: Weekdays = frozenset()


class AlarmInPast(Reply, frozen=True):
    """`at`, today, has passed, so no alarm is set."""

    kind: Literal["alarm_in_past"] = "alarm_in_past"
    at: AwareDatetime


class AlarmRinging(Reply, frozen=True):
    """An alarm rings; `at` is the time it was set for."""

    kind: Literal["alarm_ringing"] = "alarm_ringing"
    at: AwareDatetime


class ListedAlarm(BaseModel, frozen=True):
    """An alarm as `Alarms` lists it: its next ring, and its `days` if it repeats."""

    at: AwareDatetime
    days: Weekdays = frozenset()


class Alarms(Reply, frozen=True):
    """The alarms set, soonest first."""

    kind: Literal["alarms"] = "alarms"
    alarms: Annotated[tuple[ListedAlarm, ...], Field(min_length=1)]


class NoAlarms(Reply, frozen=True):
    """No alarm is set."""

    kind: Literal["no_alarms"] = "no_alarms"


class AlarmCancelled(Reply, frozen=True):
    """An alarm is cancelled: the one that would ring `at`, and on its `days`."""

    kind: Literal["alarm_cancelled"] = "alarm_cancelled"
    at: AwareDatetime
    days: Weekdays = frozenset()


class SoonestAlarmCancelled(Reply, frozen=True):
    """Of several alarms at that time of day, the one ringing first is cancelled."""

    kind: Literal["soonest_alarm_cancelled"] = "soonest_alarm_cancelled"
    at: AwareDatetime
    days: Weekdays = frozenset()


class NoSuchAlarm(Reply, frozen=True):
    """No alarm is set for `time`, so none is cancelled."""

    kind: Literal["no_such_alarm"] = "no_such_alarm"
    time: time


class WhichAlarm(Reply, frozen=True):
    """Several alarms are set, so none is cancelled until the user says which."""

    kind: Literal["which_alarm"] = "which_alarm"


class DevicesSwitched(Reply, frozen=True):
    """`count` devices are turned on or off: the user just named them, so the reply needn't."""

    kind: Literal["devices_switched"] = "devices_switched"
    on: bool
    count: int = Field(ge=1)


class DevicesState(Reply, frozen=True):
    """Of the devices asked about, the names of those on, as their app has them, each once; how
    many are off."""

    kind: Literal["devices_state"] = "devices_state"
    on: tuple[str, ...]
    off: int = Field(ge=0)


class DevicesAdjusted(Reply, frozen=True):
    """`count` devices show the brightness or shade asked for: the user just named them."""

    kind: Literal["devices_adjusted"] = "devices_adjusted"
    count: int = Field(ge=1)


class CantAdjust(Reply, frozen=True):
    """None of the devices asked about has the brightness or colour asked for: the first is
    `name`d as its app has it."""

    kind: Literal["cant_adjust"] = "cant_adjust"
    name: str = Field(min_length=1)


class WhichDevice(Reply, frozen=True):
    """A kind was asked for, none of its devices is on, and several could be: Felix asks which,
    and the agent takes the answer."""

    kind: Literal["which_device"] = "which_device"


class DeviceUnreachable(Reply, frozen=True):
    """The device `name`d as its app has it didn't answer: the first of those that didn't."""

    kind: Literal["device_unreachable"] = "device_unreachable"
    name: str = Field(min_length=1)


class DevicesOffline(Reply, frozen=True):
    """The node that reaches the devices isn't connected."""

    kind: Literal["devices_offline"] = "devices_offline"


class NoDevices(Reply, frozen=True):
    """No device is called that, or none of that kind is in the room."""

    kind: Literal["no_devices"] = "no_devices"


class MusicPlaying(Reply, frozen=True):
    """The speaker plays `title` by `artists`, as the service names them: resumed, found or
    skipped to."""

    kind: Literal["music_playing"] = "music_playing"
    title: str
    artists: tuple[str, ...]


class MusicPaused(Reply, frozen=True):
    """The speaker's music is paused."""

    kind: Literal["music_paused"] = "music_paused"


class MusicVolume(Reply, frozen=True):
    """The speaker plays at `level`, 0 to 100."""

    kind: Literal["music_volume"] = "music_volume"
    level: int = Field(ge=0, le=100)


class NowPlaying(Reply, frozen=True):
    """What the speaker plays, or holds paused."""

    kind: Literal["now_playing"] = "now_playing"
    title: str
    artists: tuple[str, ...]
    album: str | None = None
    paused: bool = False


class NothingPlaying(Reply, frozen=True):
    """No speaker of the home's account plays or holds anything."""

    kind: Literal["nothing_playing"] = "nothing_playing"


class MusicFailed(Reply, frozen=True):
    """The music service couldn't do it, and why."""

    kind: Literal["music_failed"] = "music_failed"
    failure: MusicFailure


REPLY_KINDS: Final[tuple[type[Reply], ...]] = (
    CurrentTime,
    TimeIn,
    WeekdayOf,
    DaysUntil,
    Calculated,
    CannotCalculate,
    WeatherNow,
    WeatherOn,
    NoForecast,
    TimerStarted,
    TimerElapsed,
    TimersLeft,
    NoTimers,
    TimerCancelled,
    SoonestTimerCancelled,
    NoSuchTimer,
    WhichTimer,
    AlarmSet,
    AlarmInPast,
    AlarmRinging,
    Alarms,
    NoAlarms,
    AlarmCancelled,
    SoonestAlarmCancelled,
    NoSuchAlarm,
    WhichAlarm,
    DevicesSwitched,
    DevicesState,
    DevicesAdjusted,
    CantAdjust,
    WhichDevice,
    DeviceUnreachable,
    DevicesOffline,
    NoDevices,
    MusicPlaying,
    MusicPaused,
    MusicVolume,
    NowPlaying,
    NothingPlaying,
    MusicFailed,
)
