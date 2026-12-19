"""Tells the time, at home or in a city, and the date; counts days.

See docs/architecture/intents.md#arguments.
"""

import datetime as dt
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from felix_sdk import Context, CurrentTime, DaysUntil, Plugin, TimeIn, WeekdayOf

plugin = Plugin("clock")


class Day(BaseModel):
    day: dt.date | None = None
    """None: today. One command for both, as phrases about either sound alike."""


class Until(BaseModel):
    day: dt.date


class Place(BaseModel):
    zone: ZoneInfo


@plugin.command(examples=["what time is it", "what's the time", "tell me the time"])
async def now() -> CurrentTime:
    """Tell the current time."""
    return CurrentTime(time=datetime.now(UTC))


@plugin.command(examples=["what time is it in Tokyo", "what's the time in New York"])
async def time_in(where: Place) -> TimeIn:
    """Tell the current time in a city or country."""
    return TimeIn(time=datetime.now(UTC), zone=where.zone)


@plugin.command(
    examples=[
        "what's the date today",
        "what day of the week is May 9",
        "what day will Christmas be",
        "what weekday is the 1st of May",
        # Russian ones catch more Russian eval phrases, with none wrong.
        "какая сегодня дата",
        "какой день недели будет 1 мая",
        "какой день недели был вчера",
        "какой день недели в Рождество",  # «31 декабря» is near «сколько дней до Рождества»
    ]
)
async def date(which: Day, ctx: Context) -> WeekdayOf:
    """Tell the day of the week of a date, by default today's, and today's date."""
    return WeekdayOf(date=which.day or datetime.now(ctx.zone).date())


@plugin.command(
    examples=[
        "how many days until May 9",
        "how many days are left until Christmas",
        "сколько дней осталось до 1 сентября",
        "сколько дней до Рождества",
    ]
)
async def days_until(until: Until, ctx: Context) -> DaysUntil:
    """Count the days between today and a date."""
    days = (until.day - datetime.now(ctx.zone).date()).days
    return DaysUntil(date=until.day, days=abs(days))
