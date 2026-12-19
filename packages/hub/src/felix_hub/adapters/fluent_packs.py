import ast
from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from importlib.resources.abc import Traversable
from typing import Any, Final, cast, get_args
from zoneinfo import ZoneInfo

from babel import Locale
from babel.dates import format_date, format_skeleton, format_time, get_timezone_location
from babel.lists import format_list
from babel.numbers import format_decimal
from babel.units import format_unit
from fluent.runtime import FluentBundle, FluentResource
from fluent.runtime.types import FluentType, fluent_number
from fluent.syntax import ast as fluent

from felix_hub.application.replies import Arg
from felix_protocol import WEEKDAYS, Condition
from felix_protocol.arithmetic import parse

UNIT_MESSAGES: Final = frozenset({"unit_hour", "unit_minute", "unit_second"})
"""Each pack's words for the units `DURATION` says a duration in."""
DATE_WITH_YEAR: Final = "date_with_year"
"""Each pack's words for a date `DATE` says with its year: «9 мая 2027 года»."""
WITHOUT_YEAR: Final = timedelta(days=182)
"""Within half a year of today, a date needs no year: «до 9 мая» in December."""
NOMINATIVE: Final = "nominative"
EXPRESSION_MESSAGES: Final[Mapping[type[ast.AST] | str, str]] = {
    ast.Add: "expression_plus",
    ast.Sub: "expression_minus",
    ast.Mult: "expression_times",
    ast.Div: "expression_divided_by",
    ast.Pow: "expression_power",
    ast.USub: "expression_negative",
    "sqrt": "expression_sqrt",
    "percent_of": "expression_percent_of",
}
"""Each pack's words for what `EXPRESSION` says: «{ $a } плюс { $b }», «корень из { $a }»."""
CONDITION_MESSAGES: Final = frozenset(
    f"condition_{condition}" for condition in get_args(Condition.__value__)
)
"""Each pack's word for each weather `CONDITION`: «пасмурно»."""
DAYS_MESSAGES: Final = frozenset(
    {"days_every", "days_workdays", "days_weekend", "days_some"}
    | {f"day_{day}" for day in WEEKDAYS}
)
"""Each pack's words for the weekdays `DAYS` says: «по будням», «по { $list }», «средам»."""
DAY_GROUPS: Final = {
    WEEKDAYS: "days_every",
    WEEKDAYS[:5]: "days_workdays",
    WEEKDAYS[5:]: "days_weekend",
}
ALARM_LISTED: Final = "alarm_listed"
"""Each pack's words for an alarm `ALARMS` lists: «по будням в 06:30»."""


class FluentPacks:
    """Language packs in [Fluent](https://projectfluent.org): one `<language>.ftl` each.

    `DURATION($duration, case: "accusative")` says a duration in the pack's `unit_*` messages,
    joined as CLDR joins units: «1 час 30 минут»; a list of them, as CLDR joins a list:
    «4 минуты и 12 минут». `DATE` says a day and month, and the year if it's over half a year off;
    `WEEKDAY`, its weekday, or with `as: "number"` its ISO number for a pack to pick a word by:
    «в среду была», 3. `WHEN`, whether it's `past`, `today`, `tomorrow` or `future`. `PLACE` names
    a zone by its city, from CLDR: «Токио». `EXPRESSION` says an arithmetic expression in the
    pack's `expression_*` messages: «15% от 200». `TEMPERATURE` says degrees Celsius as CLDR does:
    «3 °C»; `CONDITION`, the weather in the pack's `condition_*` word. A reply starts with
    a capital letter. `DAYS` says weekdays: `once` for none, for a pack to select on, else
    «по будням» or «по понедельникам и средам» from the pack's `days_*` and `day_*` messages.
    `ALARMS` lists alarms, each in the pack's `alarm_listed`; `NAMES`, names as CLDR joins a list:
    «Кровать и Стол»; `COUNT`, how many a list has.
    See docs/architecture/dialog.md#language-packs.
    """

    def __init__(self, directory: Traversable, *, today: Callable[[], date] = date.today) -> None:
        """`today`: the home's."""
        self._today = today
        self._bundles: dict[str, FluentBundle] = {}
        self._messages: dict[str, frozenset[str]] = {}
        for file in directory.iterdir():
            if not file.name.endswith(".ftl"):
                continue
            language = file.name.removesuffix(".ftl")
            resource = FluentResource(file.read_text(encoding="utf-8"))
            if junk := [entry for entry in resource.body if isinstance(entry, fluent.Junk)]:
                raise ValueError(f"{file.name}: {junk[0].annotations[0].message}")
            # Isolation marks keep mixed-direction text apart on screens; speech would read them.
            bundle = FluentBundle(
                [language], functions=self._functions(language), use_isolating=False
            )
            bundle.add_resource(resource)
            self._bundles[language] = bundle
            self._messages[language] = frozenset(
                entry.id.name for entry in resource.body if isinstance(entry, fluent.Message)
            )

    @property
    def languages(self) -> frozenset[str]:
        return frozenset(self._bundles)

    def messages(self, language: str) -> frozenset[str]:
        return self._messages[language]

    def say(self, language: str, message: str, args: Mapping[str, Arg]) -> str:
        said = self._durations_said(language)
        values = {name: _fluent(value, said) for name, value in args.items()}
        text = self._format(language, message, values)
        return text[:1].upper() + text[1:]  # an expression may open it: "the square root of…"

    def _format(self, language: str, message: str, args: Mapping[str, object]) -> str:
        bundle = self._bundles[language]
        pattern = bundle.get_message(message).value
        if pattern is None:
            raise LookupError(f"{language}.ftl: {message} has no value")
        text, errors = bundle.format_pattern(pattern, dict(args))
        if errors:
            raise ExceptionGroup(f"{language}.ftl: can't say {message}", errors)
        return str(text)

    def _durations_said(self, language: str) -> _Said:
        def said(durations: Sequence[timedelta], case: str) -> str:
            words = [self._duration(language, duration, case) for duration in durations]
            return format_list(words, locale=language)

        return said

    def _functions(self, language: str) -> dict[str, Callable[[Any], FluentType]]:
        def say_date(day: date) -> str:
            said = format_skeleton("MMMMd", day, locale=language)
            if abs(_day(day) - self._today()) <= WITHOUT_YEAR:
                return said
            return self._format(language, DATE_WITH_YEAR, {"date": said, "year": str(day.year)})

        def weekday(day: date, **options: object) -> str | int:
            if options.get("as") == "number":
                return day.isoweekday()
            return format_date(day, "EEEE", locale=language)

        def when(day: date) -> str:
            match (_day(day) - self._today()).days:
                case 0:
                    return "today"
                case 1:
                    return "tomorrow"
                case days:
                    return "past" if days < 0 else "future"

        def temperature(degrees: int) -> str:
            return format_unit(degrees, "temperature-celsius", length="short", locale=language)

        def condition(name: str) -> str:
            return self._format(language, f"condition_{name}", {})

        def place(zone: str) -> str:
            return get_timezone_location(zone, locale=language, return_city=True)

        def expression(said: str) -> str:
            return self._expression(language, parse(said))

        def days(listed: _Listed) -> str:
            chosen = tuple(listed.values)
            if not chosen:
                return "once"
            if group := DAY_GROUPS.get(chosen):
                return self._format(language, group, {})
            names = [self._format(language, f"day_{day}", {}) for day in chosen]
            return self._format(
                language, "days_some", {"list": format_list(names, locale=language)}
            )

        def alarms(listed: _Listed) -> str:
            said = self._durations_said(language)
            items = [
                self._format(
                    language,
                    ALARM_LISTED,
                    {name: _fluent(value, said) for name, value in alarm.items()},
                )
                for alarm in listed.values
            ]
            return format_list(items, locale=language)

        def names(listed: _Listed) -> str:
            return format_list([str(name) for name in listed.values], locale=language)

        def count(listed: _Listed) -> FluentType:
            return fluent_number(len(listed.values))

        functions = {
            "DURATION": _duration,
            "DATE": say_date,
            "WEEKDAY": weekday,
            "WHEN": when,
            "PLACE": place,
            "EXPRESSION": expression,
            "TEMPERATURE": temperature,
            "CONDITION": condition,
            "DAYS": days,
            "ALARMS": alarms,
            "NAMES": names,
            "COUNT": count,
        }
        # fluent.runtime's types ask for FluentType, yet it takes strings and numbers as well.
        return cast("dict[str, Callable[[Any], FluentType]]", functions)

    def _expression(self, language: str, node: ast.expr) -> str:
        """As the user would say it, every number with all its digits: «2,5 умножить на 4»."""
        match node:
            case ast.Constant(value=number):
                return format_decimal(
                    Decimal(repr(number)), locale=language, decimal_quantization=False
                )
            case ast.BinOp(left=a, op=op, right=b):
                parts = {"a": self._expression(language, a), "b": self._expression(language, b)}
                return self._format(language, EXPRESSION_MESSAGES[type(op)], parts)
            case ast.UnaryOp(op=op, operand=a):
                parts = {"a": self._expression(language, a)}
                return self._format(language, EXPRESSION_MESSAGES[type(op)], parts)
            case ast.Call(func=ast.Name(id=function), args=args):
                parts = dict(zip("ab", (self._expression(language, a) for a in args), strict=False))
                return self._format(language, EXPRESSION_MESSAGES[function], parts)
        raise ValueError(f"can't say {ast.unparse(node)!r}")  # parse lets nothing else through

    def _duration(self, language: str, duration: timedelta, case: str) -> str:
        """In whole seconds, without the units that are 0: «1 час 30 минут», «0 секунд»."""
        minutes, seconds = divmod(round(duration.total_seconds()), 60)
        hours, minutes = divmod(minutes, 60)
        units = [("unit_hour", hours), ("unit_minute", minutes), ("unit_second", seconds)]
        parts = [(unit, n) for unit, n in units if n] or [("unit_second", 0)]
        words = [self._format(language, unit, {"n": n, "case": case}) for unit, n in parts]
        return format_list(words, style="unit-narrow", locale=language)


type _Said = Callable[[Sequence[timedelta], str], str]


class _Durations(FluentType):
    """Durations in a message: Fluent itself takes only strings, numbers and dates."""

    def __init__(self, values: Sequence[timedelta], said: _Said, case: str = NOMINATIVE) -> None:
        self.values = values
        self.said = said
        self.case = case

    def format(self, locale: Locale) -> str:  # noqa: ARG002 - the pack's language says it
        return self.said(self.values, self.case)


class _Time(FluentType):
    """A time of day, as CLDR writes it short: «07:30», "7:30 AM"."""

    def __init__(self, value: time) -> None:
        self.value = value

    def format(self, locale: Locale) -> str:
        return format_time(self.value, format="short", locale=locale)


class _Listed(FluentType):
    """Weekdays, alarms or names: `DAYS`, `ALARMS`, `NAMES` and `COUNT` say them."""

    def __init__(self, values: Sequence[Any]) -> None:
        self.values = values

    def format(self, locale: Locale) -> str:  # noqa: ARG002 - Fluent's signature
        raise TypeError("say a list with DAYS, ALARMS, NAMES or COUNT")


def _fluent(value: Arg, said: _Said) -> object:
    """In a type Fluent takes: durations wrapped, a zone as its name, a decimal with every digit."""
    match value:
        case Decimal():
            exponent = value.as_tuple().exponent
            digits = -exponent if isinstance(exponent, int) and exponent < 0 else 0
            return fluent_number(value, maximumFractionDigits=digits)
        case ZoneInfo():
            return value.key
        case timedelta():
            return _Durations([value], said)
        case time():
            return _Time(value)
        case list():
            return _list(value, said)
        case _:
            return value


def _list(values: list[Arg], said: _Said) -> FluentType:
    """Durations for `DURATION`; anything else, even none, for `DAYS`, `ALARMS`, `NAMES` and
    `COUNT`."""
    if values and all(isinstance(value, timedelta) for value in values):
        return _Durations(cast("list[timedelta]", values), said)
    return _Listed(values)


def _day(value: date) -> date:
    """An instant's day, as said where it is."""
    return value.date() if isinstance(value, datetime) else value


def _duration(durations: object, case: object = NOMINATIVE) -> FluentType:
    if not isinstance(durations, _Durations):
        raise TypeError(f"DURATION takes durations, not {type(durations).__name__}")
    return _Durations(durations.values, durations.said, str(case))
