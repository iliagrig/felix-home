from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal
from importlib.resources import files
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from felix_hub.adapters.fluent_packs import (
    ALARM_LISTED,
    CONDITION_MESSAGES,
    DATE_WITH_YEAR,
    DAYS_MESSAGES,
    EXPRESSION_MESSAGES,
    UNIT_MESSAGES,
    FluentPacks,
)
from felix_hub.application.replies import HUB_MESSAGES, KINDS, Replies
from felix_protocol import (
    REPLY_KINDS,
    WEEKDAYS,
    AlarmCancelled,
    AlarmInPast,
    AlarmRinging,
    Alarms,
    AlarmSet,
    Calculated,
    CannotCalculate,
    CantAdjust,
    CurrentTime,
    DaysUntil,
    DevicesAdjusted,
    DevicesOffline,
    DevicesState,
    DevicesSwitched,
    DeviceUnreachable,
    ListedAlarm,
    MusicFailed,
    MusicFailure,
    MusicPaused,
    MusicPlaying,
    MusicVolume,
    NoAlarms,
    NoDevices,
    NoForecast,
    NoSuchAlarm,
    NoSuchTimer,
    NothingPlaying,
    NoTimers,
    NowPlaying,
    Reply,
    SoonestAlarmCancelled,
    SoonestTimerCancelled,
    Succeeded,
    TimeIn,
    TimerCancelled,
    TimerElapsed,
    TimersLeft,
    TimerStarted,
    WeatherNow,
    WeatherOn,
    WeekdayOf,
    WhichAlarm,
    WhichDevice,
    WhichTimer,
)

THURSDAY = date(2026, 12, 17)
PACKS = FluentPacks(files("felix_hub") / "language", today=lambda: THURSDAY)
VIENNA_WINTER = timezone(timedelta(hours=1))
VIENNA = ZoneInfo("Europe/Vienna")
TOMORROW_AT_7 = datetime(2026, 12, 18, 7, tzinfo=VIENNA)
WORKDAYS = frozenset(WEEKDAYS[:5])
SAMPLES: dict[type[Reply], Reply] = {
    CurrentTime: CurrentTime(time=datetime(2026, 12, 13, 13, 5, tzinfo=UTC)),
    TimeIn: TimeIn(time=datetime(2026, 12, 13, 13, 5, tzinfo=UTC), zone=ZoneInfo("Asia/Tokyo")),
    WeekdayOf: WeekdayOf(date=date(2027, 5, 9)),
    DaysUntil: DaysUntil(date=date(2027, 5, 9), days=143),
    Calculated: Calculated(expression="25 + 17", result=Decimal(42)),
    CannotCalculate: CannotCalculate(reason="division_by_zero"),
    WeatherNow: WeatherNow(temperature=3, condition="overcast", precipitation_chance=80),
    WeatherOn: WeatherOn(
        date=date(2026, 12, 18), low=2, high=7, condition="rain", precipitation_chance=60
    ),
    NoForecast: NoForecast(date=date(2027, 5, 9)),
    TimerStarted: TimerStarted(duration=timedelta(minutes=5)),
    TimerElapsed: TimerElapsed(duration=timedelta(minutes=5)),
    TimersLeft: TimersLeft(left=[timedelta(minutes=4, seconds=52)]),
    NoTimers: NoTimers(),
    TimerCancelled: TimerCancelled(duration=timedelta(minutes=5)),
    SoonestTimerCancelled: SoonestTimerCancelled(duration=timedelta(minutes=5)),
    NoSuchTimer: NoSuchTimer(duration=timedelta(minutes=10)),
    WhichTimer: WhichTimer(),
    AlarmSet: AlarmSet(at=TOMORROW_AT_7),
    AlarmInPast: AlarmInPast(at=TOMORROW_AT_7),
    AlarmRinging: AlarmRinging(at=TOMORROW_AT_7),
    Alarms: Alarms(alarms=(ListedAlarm(at=TOMORROW_AT_7, days=WORKDAYS),)),
    NoAlarms: NoAlarms(),
    AlarmCancelled: AlarmCancelled(at=TOMORROW_AT_7),
    SoonestAlarmCancelled: SoonestAlarmCancelled(at=TOMORROW_AT_7),
    NoSuchAlarm: NoSuchAlarm(time=time(7)),
    WhichAlarm: WhichAlarm(),
    DevicesSwitched: DevicesSwitched(on=True, count=2),
    DevicesState: DevicesState(on=("Кровать",), off=1),
    DevicesAdjusted: DevicesAdjusted(count=1),
    CantAdjust: CantAdjust(name="Розетка"),
    WhichDevice: WhichDevice(),
    DeviceUnreachable: DeviceUnreachable(name="Люстра"),
    DevicesOffline: DevicesOffline(),
    NoDevices: NoDevices(),
    MusicPlaying: MusicPlaying(title="Enter Sandman", artists=("Metallica",)),
    MusicPaused: MusicPaused(),
    MusicVolume: MusicVolume(level=30),
    NowPlaying: NowPlaying(title="Enter Sandman", artists=("Metallica",)),
    NothingPlaying: NothingPlaying(),
    MusicFailed: MusicFailed(failure=MusicFailure.NO_SPEAKER),
}


def test_felix_speaks_english_and_russian() -> None:
    assert PACKS.languages == {"en", "ru"}


@pytest.mark.parametrize("language", sorted(PACKS.languages))
def test_every_pack_has_every_message(language: str) -> None:
    assert PACKS.messages(language) == (
        HUB_MESSAGES
        | KINDS.keys()
        | UNIT_MESSAGES
        | {DATE_WITH_YEAR}
        | set(EXPRESSION_MESSAGES.values())
        | CONDITION_MESSAGES
        | DAYS_MESSAGES
        | {ALARM_LISTED}
    )


@pytest.mark.parametrize("language", sorted(PACKS.languages))
@pytest.mark.parametrize("kind", REPLY_KINDS)
def test_every_kind_renders_in_every_language(language: str, kind: type[Reply]) -> None:
    assert SAMPLES.keys() == set(REPLY_KINDS)
    replies = Replies(PACKS, default="en", zone=UTC)
    assert replies.outcome(Succeeded(result=SAMPLES[kind].model_dump(mode="json")), language)


@pytest.mark.parametrize(
    ("language", "said"), [("en", "It's 2:05\N{NARROW NO-BREAK SPACE}PM."), ("ru", "Сейчас 14:05.")]
)
def test_time_is_said_the_locales_way(language: str, said: str) -> None:
    time = datetime(2026, 12, 13, 14, 5, tzinfo=VIENNA_WINTER)
    assert PACKS.say(language, "current_time", {"time": time}) == said


@pytest.mark.parametrize(
    ("zone", "ru", "en"),
    [
        ("Asia/Tokyo", "Токио: 22:05.", "It's 10:05\N{NARROW NO-BREAK SPACE}PM in Tokyo."),
        (
            "America/New_York",
            "Нью-Йорк: 08:05.",
            "It's 8:05\N{NARROW NO-BREAK SPACE}AM in New York.",
        ),
        ("Asia/Kolkata", "Калькутта: 18:35.", "It's 6:35\N{NARROW NO-BREAK SPACE}PM in Kolkata."),
    ],
)
def test_a_citys_time_is_said_there_not_at_home(zone: str, ru: str, en: str) -> None:
    replies = Replies(PACKS, default="en", zone=VIENNA_WINTER)
    reply = TimeIn(time=datetime(2026, 12, 17, 13, 5, tzinfo=UTC), zone=ZoneInfo(zone))
    result = Succeeded(result=reply.model_dump(mode="json"))
    assert (replies.outcome(result, "ru"), replies.outcome(result, "en")) == (ru, en)


@pytest.mark.parametrize(
    ("duration", "started", "elapsed"),
    [
        (timedelta(minutes=1), "Засекаю 1 минуту.", "Таймер на 1 минуту закончился."),
        (timedelta(minutes=21), "Засекаю 21 минуту.", "Таймер на 21 минуту закончился."),
        (timedelta(minutes=2, seconds=30), "Засекаю 2 минуты 30 секунд.", None),
        (timedelta(hours=1, minutes=30), "Засекаю 1 час 30 минут.", None),
        (timedelta(hours=24), "Засекаю 24 часа.", None),
        (timedelta(seconds=1, milliseconds=400), "Засекаю 1 секунду.", None),
    ],
)
def test_a_duration_is_said_in_the_case_the_message_asks_for(
    duration: timedelta, started: str, elapsed: str | None
) -> None:
    assert PACKS.say("ru", "timer_started", {"duration": duration}) == started
    if elapsed:
        assert PACKS.say("ru", "timer_elapsed", {"duration": duration}) == elapsed


@pytest.mark.parametrize(
    ("duration", "said"),
    [
        (timedelta(minutes=1), "Timer set for 1 minute."),
        (timedelta(hours=1, minutes=30), "Timer set for 1 hour 30 minutes."),
        (timedelta(0), "Timer set for 0 seconds."),
    ],
)
def test_units_join_the_locales_way(duration: timedelta, said: str) -> None:
    assert PACKS.say("en", "timer_started", {"duration": duration}) == said


@pytest.mark.parametrize(
    ("reply", "said"),
    [
        (TimerCancelled(duration=timedelta(minutes=1)), "Отменил таймер на 1 минуту."),
        (
            SoonestTimerCancelled(duration=timedelta(minutes=5)),
            "Отменил ближайший таймер на 5 минут.",
        ),
        (NoSuchTimer(duration=timedelta(minutes=21)), "Таймера на 21 минуту нет."),
    ],
)
def test_a_cancelled_timer_is_said_in_the_accusative(reply: Reply, said: str) -> None:
    replies = Replies(PACKS, default="en", zone=UTC)
    assert replies.outcome(Succeeded(result=reply.model_dump(mode="json")), "ru") == said


@pytest.mark.parametrize(
    ("language", "said"),
    [
        ("en", "4 minutes 52 seconds and 12 minutes left."),
        ("ru", "Ещё 4 минуты 52 секунды и 12 минут."),
    ],
)
def test_durations_are_said_as_a_list(language: str, said: str) -> None:
    left = [timedelta(minutes=4, seconds=52), timedelta(minutes=12)]
    replies = Replies(PACKS, default="en", zone=UTC)
    result = TimersLeft(left=left).model_dump(mode="json")
    assert replies.outcome(Succeeded(result=result), language) == said


@pytest.mark.parametrize(
    ("reply", "ru", "en"),
    [
        (
            WeekdayOf(date=THURSDAY),
            "Сегодня четверг, 17 декабря.",
            "Today is Thursday, December 17.",
        ),
        (
            WeekdayOf(date=date(2027, 5, 9)),
            "9 мая будет воскресенье.",
            "May 9 is a Sunday.",
        ),
        (
            WeekdayOf(date=date(2026, 12, 16)),
            "16 декабря была среда.",
            "December 16 was a Wednesday.",
        ),
        (
            WeekdayOf(date=date(2026, 1, 1)),
            "1 января 2026 года был четверг.",
            "January 1, 2026 was a Thursday.",
        ),
        (DaysUntil(date=date(2027, 5, 9), days=143), "До 9 мая 143 дня.", "143 days until May 9."),
        (
            DaysUntil(date=date(2026, 12, 18), days=1),
            "До 18 декабря 1 день.",
            "1 day until December 18.",
        ),
        (DaysUntil(date=THURSDAY, days=0), "Это сегодня.", "That's today."),
        (
            DaysUntil(date=date(2026, 12, 12), days=5),
            "С 12 декабря прошло 5 дней.",  # noqa: RUF001 - Russian
            "December 12 was 5 days ago.",
        ),
    ],
)
def test_a_date_is_said_in_its_tense(reply: Reply, ru: str, en: str) -> None:
    replies = Replies(PACKS, default="en", zone=UTC)
    result = Succeeded(result=reply.model_dump(mode="json"))
    assert (replies.outcome(result, "ru"), replies.outcome(result, "en")) == (ru, en)


def test_only_a_duration_can_be_said_as_one() -> None:
    with pytest.raises(ExceptionGroup, match="timer_started"):
        PACKS.say("en", "timer_started", {"duration": "PT5M"})


def test_a_missing_value_is_an_error_not_a_guess() -> None:
    with pytest.raises(ExceptionGroup, match="current_time"):
        PACKS.say("en", "current_time", {})


def test_a_broken_pack_fails_at_load(tmp_path: Path) -> None:
    (tmp_path / "en.ftl").write_text("done = {\n")
    with pytest.raises(ValueError, match=r"en\.ftl"):
        FluentPacks(tmp_path)


@pytest.mark.parametrize(
    ("reply", "ru", "en"),
    [
        (
            Calculated(expression="25 + 17", result=Decimal(42)),
            "25 плюс 17 — 42.",
            "25 plus 17 is 42.",
        ),
        (
            Calculated(expression="100 / 3", result=Decimal("33.33"), approximate=True),
            "100 разделить на 3 — примерно 33,33.",
            "100 divided by 3 is about 33.33.",
        ),
        (
            Calculated(expression="1 / 300", result=Decimal("0.0033"), approximate=True),
            "1 разделить на 300 — примерно 0,0033.",
            "1 divided by 300 is about 0.0033.",
        ),
        (
            Calculated(expression="percent_of(15, 200)", result=Decimal(30)),
            "15% от 200 — 30.",
            "15% of 200 is 30.",
        ),
        (
            Calculated(expression="sqrt(144)", result=Decimal(12)),
            "Корень из 144 — 12.",
            "The square root of 144 is 12.",
        ),
        (
            Calculated(expression="2.5 * 4 - 2 ** 3", result=Decimal(2)),
            "2,5 умножить на 4 минус 2 в степени 3 — 2.",
            "2.5 times 4 minus 2 to the power of 3 is 2.",
        ),
        (
            Calculated(expression="-5 + 3", result=Decimal(-2)),
            "Минус 5 плюс 3 — -2.",
            "Minus 5 plus 3 is -2.",
        ),
        (
            Calculated(expression="1000000 / 4", result=Decimal(250000)),
            "1 000 000 разделить на 4 — 250 000.".replace(" 000", "\N{NO-BREAK SPACE}000"),
            "1,000,000 divided by 4 is 250,000.",
        ),
        (
            CannotCalculate(reason="division_by_zero"),
            "На ноль делить нельзя.",  # noqa: RUF001 - Russian
            "You can't divide by zero.",
        ),
        (CannotCalculate(reason="too_big"), "Слишком большое число.", "That number is too big."),
        (
            CannotCalculate(reason="not_real"),
            "В действительных числах ответа нет.",  # noqa: RUF001 - Russian
            "There's no real answer.",
        ),
    ],
)
def test_a_calculation_is_said_with_its_expression(reply: Reply, ru: str, en: str) -> None:
    replies = Replies(PACKS, default="en", zone=UTC)
    result = Succeeded(result=reply.model_dump(mode="json"))
    assert (replies.outcome(result, "ru"), replies.outcome(result, "en")) == (ru, en)


TOKYO = ZoneInfo("Asia/Tokyo")
LONDON = ZoneInfo("Europe/London")


@pytest.mark.parametrize(
    ("reply", "ru", "en"),
    [
        (
            WeatherNow(temperature=3, condition="overcast", precipitation_chance=80),
            "Сейчас 3 °C, пасмурно, вероятность осадков 80%.",
            "It's 3°C, overcast, 80% chance of precipitation.",
        ),
        (
            WeatherNow(temperature=-12, condition="clear", precipitation_chance=0, zone=TOKYO),
            "Токио: сейчас -12 °C, ясно, вероятность осадков 0%.",
            "Tokyo: it's -12°C, clear, 0% chance of precipitation.",
        ),
        (
            WeatherOn(date=THURSDAY, low=-3, high=1, condition="snow", precipitation_chance=90),
            "Сегодня от -3 до 1 °C, снег, вероятность осадков 90%.",
            "Today: -3 to 1°C, snow, 90% chance of precipitation.",
        ),
        (
            WeatherOn(
                date=date(2026, 12, 18), low=2, high=7, condition="drizzle", precipitation_chance=60
            ),
            "Завтра от 2 до 7 °C, морось, вероятность осадков 60%.",
            "Tomorrow: 2 to 7°C, drizzle, 60% chance of precipitation.",
        ),
        (
            WeatherOn(
                date=date(2026, 12, 19), low=4, high=9, condition="rain", precipitation_chance=70
            ),
            "Суббота, 19 декабря: от 4 до 9 °C, дождь, вероятность осадков 70%.",
            "Saturday, December 19: 4 to 9°C, rain, 70% chance of precipitation.",
        ),
        (
            WeatherOn(
                date=date(2026, 12, 18),
                low=4,
                high=9,
                condition="partly_cloudy",
                precipitation_chance=10,
                zone=LONDON,
            ),
            "Лондон, завтра: от 4 до 9 °C, переменная облачность, вероятность осадков 10%.",
            "London, tomorrow: 4 to 9°C, partly cloudy, 10% chance of precipitation.",
        ),
        (
            WeatherOn(
                date=date(2026, 12, 19),
                low=4,
                high=9,
                condition="thunderstorm",
                precipitation_chance=70,
                zone=LONDON,
            ),
            "Лондон, суббота, 19 декабря: от 4 до 9 °C, гроза, вероятность осадков 70%.",
            "London, Saturday, December 19: 4 to 9°C, thunderstorm, 70% chance of precipitation.",
        ),
        (
            NoForecast(date=date(2027, 5, 9)),
            "На 9 мая прогноза нет.",  # noqa: RUF001 - Russian
            "There's no forecast for May 9.",
        ),
    ],
)
def test_the_weather_is_said_for_its_day_and_place(reply: Reply, ru: str, en: str) -> None:
    replies = Replies(PACKS, default="en", zone=UTC)
    result = Succeeded(result=reply.model_dump(mode="json"))
    assert (replies.outcome(result, "ru"), replies.outcome(result, "en")) == (ru, en)


@pytest.mark.parametrize(
    ("day", "said"),
    [
        (date(2026, 12, 18), "18 декабря будет пятница."),
        (date(2026, 12, 19), "19 декабря будет суббота."),
    ],
)
def test_tomorrow_is_the_future_to_a_message_that_doesnt_tell_it(day: date, said: str) -> None:
    replies = Replies(PACKS, default="en", zone=UTC)
    assert (
        replies.outcome(Succeeded(result=WeekdayOf(date=day).model_dump(mode="json")), "ru") == said
    )


@pytest.mark.parametrize(
    ("language", "said"),
    [
        ("en", "Sorry, I'm saying it here: the bedroom speaker is off."),
        ("ru", "Извини, говорю отсюда: колонка «bedroom» выключена."),
    ],
)
def test_a_job_said_elsewhere_says_whose_it_was(language: str, said: str) -> None:
    assert Replies(PACKS, default="en", zone=UTC).said_elsewhere("bedroom", language) == said


AM = "\N{NARROW NO-BREAK SPACE}AM"
PM = "\N{NARROW NO-BREAK SPACE}PM"


@pytest.mark.parametrize(
    ("reply", "ru", "en"),
    [
        (
            AlarmSet(at=datetime(2026, 12, 18, 6, tzinfo=UTC)),
            "Будильник на завтра, 07:00.",
            f"Alarm set for tomorrow at 7:00{AM}.",
        ),
        (
            AlarmSet(at=datetime(2026, 12, 17, 19, tzinfo=VIENNA)),
            "Будильник на сегодня, 19:00.",
            f"Alarm set for today at 7:00{PM}.",
        ),
        (
            AlarmSet(at=datetime(2026, 12, 25, 7, tzinfo=VIENNA)),
            "Будильник на 25 декабря, 07:00.",
            f"Alarm set for December 25 at 7:00{AM}.",
        ),
        (
            AlarmSet(at=TOMORROW_AT_7.replace(hour=6, minute=30), days=WORKDAYS),
            "Будильник по будням, 06:30.",
            f"Alarm set on weekdays at 6:30{AM}.",
        ),
        (
            AlarmSet(at=TOMORROW_AT_7, days=frozenset(WEEKDAYS)),
            "Будильник каждый день, 07:00.",
            f"Alarm set every day at 7:00{AM}.",
        ),
        (
            AlarmSet(at=TOMORROW_AT_7, days=frozenset(WEEKDAYS[5:])),
            "Будильник по выходным, 07:00.",
            f"Alarm set on weekends at 7:00{AM}.",
        ),
        (
            AlarmSet(at=TOMORROW_AT_7, days=frozenset({"wednesday", "monday"})),
            "Будильник по понедельникам и средам, 07:00.",
            f"Alarm set on Mondays and Wednesdays at 7:00{AM}.",
        ),
        (
            AlarmInPast(at=datetime(2026, 12, 17, 7, tzinfo=VIENNA)),
            "Сегодня уже позже 07:00.",
            f"It's already past 7:00{AM} today.",
        ),
        (
            AlarmInPast(at=datetime(2026, 12, 16, 7, tzinfo=VIENNA)),
            "16 декабря уже прошло.",
            "December 16 has already passed.",
        ),
        (AlarmRinging(at=TOMORROW_AT_7), "Будильник, 07:00.", f"Alarm: 7:00{AM}."),
        (
            Alarms(alarms=(ListedAlarm(at=TOMORROW_AT_7),)),
            "Будильник: завтра в 07:00.",
            f"Alarm: tomorrow at 7:00{AM}.",
        ),
        (
            Alarms(
                alarms=(
                    ListedAlarm(at=TOMORROW_AT_7.replace(hour=6, minute=30), days=WORKDAYS),
                    ListedAlarm(at=TOMORROW_AT_7),
                )
            ),
            "Будильники: по будням в 06:30 и завтра в 07:00.",
            f"Alarms: on weekdays at 6:30{AM} and tomorrow at 7:00{AM}.",
        ),
        (NoAlarms(), "Будильников нет.", "There are no alarms."),
        (
            AlarmCancelled(at=TOMORROW_AT_7),
            "Отменил будильник на завтра, 07:00.",
            f"Alarm for tomorrow at 7:00{AM} cancelled.",
        ),
        (
            SoonestAlarmCancelled(at=TOMORROW_AT_7, days=WORKDAYS),
            "Отменил ближайший будильник по будням, 07:00.",
            f"Soonest alarm on weekdays at 7:00{AM} cancelled.",
        ),
        (
            NoSuchAlarm(time=time(7)),
            "Будильника на 07:00 нет.",
            f"There's no alarm for 7:00{AM}.",
        ),
    ],
)
def test_an_alarm_is_said_with_its_day_and_the_homes_time(reply: Reply, ru: str, en: str) -> None:
    replies = Replies(PACKS, default="en", zone=VIENNA)
    result = Succeeded(result=reply.model_dump(mode="json"))
    assert (replies.outcome(result, "ru"), replies.outcome(result, "en")) == (ru, en)


@pytest.mark.parametrize(
    ("reply", "ru", "en"),
    [
        (DevicesState(on=(), off=1), "Нет.", "No."),
        (DevicesState(on=(), off=3), "Нет, всё выключено.", "No, they're all off."),
        (DevicesState(on=("Кровать",), off=0), "Да: Кровать.", "Yes: Кровать."),
        (
            DevicesState(on=("Кровать", "Стол", "Розетка"), off=4),
            "Да: Кровать, Стол и Розетка.",
            "Yes: Кровать, Стол, and Розетка.",
        ),
    ],
)
def test_a_state_names_those_on(reply: Reply, ru: str, en: str) -> None:
    replies = Replies(PACKS, default="en", zone=UTC)
    result = Succeeded(result=reply.model_dump(mode="json"))
    assert (replies.outcome(result, "ru"), replies.outcome(result, "en")) == (ru, en)


def test_a_list_is_said_only_through_a_function(tmp_path: Path) -> None:
    (tmp_path / "en.ftl").write_text("listed = On { $days }.\n")
    with pytest.raises(TypeError, match="DAYS"):
        FluentPacks(tmp_path).say("en", "listed", {"days": ["monday"]})


@pytest.mark.parametrize(
    ("reply", "ru", "en"),
    [
        (
            MusicPlaying(title="Under Pressure", artists=("Queen", "David Bowie")),
            "Включил: Queen и David Bowie, «Under Pressure».",
            "Playing Under Pressure by Queen and David Bowie.",
        ),
        (
            NowPlaying(
                title="One", artists=("Metallica",), album="…And Justice for All", paused=True
            ),
            "Metallica, «One», на паузе.",
            "One by Metallica, paused.",
        ),
        (MusicVolume(level=21), "Громкость 21 процент.", "Volume 21 percent."),
        (MusicVolume(level=100), "Громкость 100 процентов.", "Volume 100 percent."),
        (
            MusicFailed(failure=MusicFailure.NO_SPEAKER),
            "Колонка для музыки выключена.",
            "The music speaker is off.",
        ),
        (
            MusicFailed(failure=MusicFailure.UNREACHABLE),
            "Музыка сейчас не отвечает.",
            "Music isn't answering right now.",
        ),
    ],
)
def test_music_is_said_by_its_artists_and_title(reply: Reply, ru: str, en: str) -> None:
    replies = Replies(PACKS, default="en", zone=UTC)
    result = Succeeded(result=reply.model_dump(mode="json"))
    assert (replies.outcome(result, "ru"), replies.outcome(result, "en")) == (ru, en)
