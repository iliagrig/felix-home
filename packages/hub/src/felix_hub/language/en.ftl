## Hub messages

done = Done.
not_understood = I don't understand.
failed = That didn't work.
said_elsewhere = Sorry, I'm saying it here: the { $node } speaker is off.

## Reply kinds

current_time = It's { DATETIME($time, timeStyle: "short") }.
time_in = It's { DATETIME($time, timeStyle: "short") } in { PLACE($zone) }.
weekday_of = { WHEN($date) ->
        [past] { DATE($date) } was a { WEEKDAY($date) }.
        [today] Today is { WEEKDAY($date) }, { DATE($date) }.
       *[future] { DATE($date) } is a { WEEKDAY($date) }.
    }
days_until = { WHEN($date) ->
        [past] { DATE($date) } was { $days } { $days ->
            [one] day
           *[other] days
        } ago.
        [today] That's today.
       *[future] { $days } { $days ->
            [one] day
           *[other] days
        } until { DATE($date) }.
    }
calculated = { EXPRESSION($expression) } is { $approximate ->
        [true] about { $result }
       *[false] { $result }
    }.
cannot_calculate = { $reason ->
        [division_by_zero] You can't divide by zero.
        [too_big] That number is too big.
       *[not_real] There's no real answer.
    }
weather_now = { $zone ->
        [none] It's { TEMPERATURE($temperature) }, { CONDITION($condition) }, { $precipitation_chance }% chance of precipitation.
       *[other] { PLACE($zone) }: it's { TEMPERATURE($temperature) }, { CONDITION($condition) }, { $precipitation_chance }% chance of precipitation.
    }
weather_on = { $zone ->
        [none] { WHEN($date) ->
            [today] Today
            [tomorrow] Tomorrow
           *[other] { WEEKDAY($date) }, { DATE($date) }
        }: { $low } to { TEMPERATURE($high) }, { CONDITION($condition) }, { $precipitation_chance }% chance of precipitation.
       *[other] { PLACE($zone) }, { WHEN($date) ->
            [today] today
            [tomorrow] tomorrow
           *[other] { WEEKDAY($date) }, { DATE($date) }
        }: { $low } to { TEMPERATURE($high) }, { CONDITION($condition) }, { $precipitation_chance }% chance of precipitation.
    }
no_forecast = There's no forecast for { DATE($date) }.
timer_started = Timer set for { DURATION($duration) }.
timer_elapsed = The timer for { DURATION($duration) } is done.
timers_left = { DURATION($left) } left.
no_timers = There are no timers.
timer_cancelled = Timer for { DURATION($duration) } cancelled.
soonest_timer_cancelled = Soonest timer for { DURATION($duration) } cancelled.
no_such_timer = There's no timer for { DURATION($duration) }.
which_timer = There are several timers: say which, by its duration.
alarm_set = Alarm set { DAYS($days) ->
        [once] for { WHEN($at) ->
            [today] today
            [tomorrow] tomorrow
           *[other] { DATE($at) }
        }
       *[other] { DAYS($days) }
    } at { DATETIME($at, timeStyle: "short") }.
alarm_in_past = { WHEN($at) ->
        [today] It's already past { DATETIME($at, timeStyle: "short") } today.
       *[other] { DATE($at) } has already passed.
    }
alarm_ringing = Alarm: { DATETIME($at, timeStyle: "short") }.
alarms = { COUNT($alarms) ->
        [one] Alarm
       *[other] Alarms
    }: { ALARMS($alarms) }.
no_alarms = There are no alarms.
alarm_cancelled = Alarm { DAYS($days) ->
        [once] for { WHEN($at) ->
            [today] today
            [tomorrow] tomorrow
           *[other] { DATE($at) }
        }
       *[other] { DAYS($days) }
    } at { DATETIME($at, timeStyle: "short") } cancelled.
soonest_alarm_cancelled = Soonest alarm { DAYS($days) ->
        [once] for { WHEN($at) ->
            [today] today
            [tomorrow] tomorrow
           *[other] { DATE($at) }
        }
       *[other] { DAYS($days) }
    } at { DATETIME($at, timeStyle: "short") } cancelled.
no_such_alarm = There's no alarm for { $time }.
which_alarm = There are several alarms: say which, by its time.
devices_switched = { $on ->
        [true] Turned on
       *[false] Turned off
    }{ $count ->
        [1] {""}
       *[other] {" "}{ $count } devices
    }.
devices_state = { COUNT($on) ->
        [0] No{ $off ->
            [1] {""}
           *[other] , they're all off
        }.
       *[other] Yes: { NAMES($on) }.
    }
devices_adjusted = Done.
cant_adjust = { $name } can't do that.
which_device = Nothing's on. Which light?
device_unreachable = { $name } isn't answering.
devices_offline = I can't reach the devices at home right now.
no_devices = I found no such devices.
music_playing = Playing { $title } by { NAMES($artists) }.
music_paused = Paused.
music_volume = Volume { $level } percent.
now_playing = { $title } by { NAMES($artists) }{ $paused ->
        [true] , paused
       *[false] {""}
    }.
nothing_playing = Nothing's playing.
music_failed = { $failure ->
        [not_linked] Music isn't set up.
        [relink] Music needs linking again.
        [no_speaker] The music speaker is off.
        [not_found] I found nothing like that.
        [premium] This account doesn't let me control music.
       *[unreachable] Music isn't answering right now.
    }

## For EXPRESSION: $a and $b as said

expression_plus = { $a } plus { $b }
expression_minus = { $a } minus { $b }
expression_times = { $a } times { $b }
expression_divided_by = { $a } divided by { $b }
expression_power = { $a } to the power of { $b }
expression_percent_of = { $a }% of { $b }
expression_sqrt = the square root of { $a }
expression_negative = minus { $a }

## For CONDITION: the weather

condition_clear = clear
condition_partly_cloudy = partly cloudy
condition_overcast = overcast
condition_fog = fog
condition_drizzle = drizzle
condition_rain = rain
condition_snow = snow
condition_thunderstorm = thunderstorm

## For DAYS: the weekdays an alarm repeats on; $list of day_* joined

days_every = every day
days_workdays = on weekdays
days_weekend = on weekends
days_some = on { $list }
day_monday = Mondays
day_tuesday = Tuesdays
day_wednesday = Wednesdays
day_thursday = Thursdays
day_friday = Fridays
day_saturday = Saturdays
day_sunday = Sundays

## For ALARMS: an alarm in a list

alarm_listed = { DAYS($days) ->
        [once] { WHEN($at) ->
            [today] today
            [tomorrow] tomorrow
           *[other] { DATE($at) }
        }
       *[other] { DAYS($days) }
    } at { DATETIME($at, timeStyle: "short") }

## For DATE: a date with its year

date_with_year = { $date }, { $year }

## Units for DURATION: $n of the unit

unit_hour = { $n ->
        [one] { $n } hour
       *[other] { $n } hours
    }
unit_minute = { $n ->
        [one] { $n } minute
       *[other] { $n } minutes
    }
unit_second = { $n ->
        [one] { $n } second
       *[other] { $n } seconds
    }
