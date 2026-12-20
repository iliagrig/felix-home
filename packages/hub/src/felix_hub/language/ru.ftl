## Hub messages

done = Готово.
not_understood = Не понимаю.
failed = Не получилось.
said_elsewhere = Извини, говорю отсюда: колонка «{ $node }» выключена.

## Reply kinds

current_time = Сейчас { DATETIME($time, timeStyle: "short") }.
time_in = { PLACE($zone) }: { DATETIME($time, timeStyle: "short") }.
weekday_of = { WHEN($date) ->
        [past] { DATE($date) } { WEEKDAY($date, as: "number") ->
            [3] была
            [5] была
            [6] была
            [7] было
           *[other] был
        } { WEEKDAY($date) }.
        [today] Сегодня { WEEKDAY($date) }, { DATE($date) }.
       *[future] { DATE($date) } будет { WEEKDAY($date) }.
    }
days_until = { WHEN($date) ->
        [past] С { DATE($date) } { $days ->
            [one] прошёл { $days } день
            [few] прошло { $days } дня
           *[many] прошло { $days } дней
        }.
        [today] Это сегодня.
       *[future] До { DATE($date) } { $days } { $days ->
            [one] день
            [few] дня
           *[many] дней
        }.
    }
calculated = { EXPRESSION($expression) } — { $approximate ->
        [true] примерно { $result }
       *[false] { $result }
    }.
cannot_calculate = { $reason ->
        [division_by_zero] На ноль делить нельзя.
        [too_big] Слишком большое число.
       *[not_real] В действительных числах ответа нет.
    }
weather_now = { $zone ->
        [none] Сейчас { TEMPERATURE($temperature) }, { CONDITION($condition) }, вероятность осадков { $precipitation_chance }%.
       *[other] { PLACE($zone) }: сейчас { TEMPERATURE($temperature) }, { CONDITION($condition) }, вероятность осадков { $precipitation_chance }%.
    }
weather_on = { $zone ->
        [none] { WHEN($date) ->
            [today] Сегодня
            [tomorrow] Завтра
           *[other] { WEEKDAY($date) }, { DATE($date) }:
        } от { $low } до { TEMPERATURE($high) }, { CONDITION($condition) }, вероятность осадков { $precipitation_chance }%.
       *[other] { PLACE($zone) }, { WHEN($date) ->
            [today] сегодня
            [tomorrow] завтра
           *[other] { WEEKDAY($date) }, { DATE($date) }
        }: от { $low } до { TEMPERATURE($high) }, { CONDITION($condition) }, вероятность осадков { $precipitation_chance }%.
    }
no_forecast = На { DATE($date) } прогноза нет.
timer_started = Засекаю { DURATION($duration, case: "accusative") }.
timer_elapsed = Таймер на { DURATION($duration, case: "accusative") } закончился.
timers_left = Ещё { DURATION($left) }.
no_timers = Таймеров нет.
timer_cancelled = Отменил таймер на { DURATION($duration, case: "accusative") }.
soonest_timer_cancelled = Отменил ближайший таймер на { DURATION($duration, case: "accusative") }.
no_such_timer = Таймера на { DURATION($duration, case: "accusative") } нет.
which_timer = Таймеров несколько: скажите, на сколько тот, что отменить.
alarm_set = Будильник { DAYS($days) ->
        [once] на { WHEN($at) ->
            [today] сегодня
            [tomorrow] завтра
           *[other] { DATE($at) }
        }
       *[other] { DAYS($days) }
    }, { DATETIME($at, timeStyle: "short") }.
alarm_in_past = { WHEN($at) ->
        [today] Сегодня уже позже { DATETIME($at, timeStyle: "short") }.
       *[other] { DATE($at) } уже прошло.
    }
alarm_ringing = Будильник, { DATETIME($at, timeStyle: "short") }.
alarms = { COUNT($alarms) ->
        [one] Будильник
       *[other] Будильники
    }: { ALARMS($alarms) }.
no_alarms = Будильников нет.
alarm_cancelled = Отменил будильник { DAYS($days) ->
        [once] на { WHEN($at) ->
            [today] сегодня
            [tomorrow] завтра
           *[other] { DATE($at) }
        }
       *[other] { DAYS($days) }
    }, { DATETIME($at, timeStyle: "short") }.
soonest_alarm_cancelled = Отменил ближайший будильник { DAYS($days) ->
        [once] на { WHEN($at) ->
            [today] сегодня
            [tomorrow] завтра
           *[other] { DATE($at) }
        }
       *[other] { DAYS($days) }
    }, { DATETIME($at, timeStyle: "short") }.
no_such_alarm = Будильника на { $time } нет.
which_alarm = Будильников несколько: скажите, на какое время тот, что отменить.
devices_switched = { $on ->
        [true] Включил
       *[false] Выключил
    }{ $count ->
        [1] {""}
       *[other] {" "}{ $count } { $count ->
            [one] устройство
            [few] устройства
           *[many] устройств
        }
    }.
devices_state = { COUNT($on) ->
        [0] Нет{ $off ->
            [1] {""}
           *[other] , всё выключено
        }.
       *[other] Да: { NAMES($on) }.
    }
devices_adjusted = Сделал.
cant_adjust = { $name } так не умеет.
which_device = Ничего не горит. Какой свет?
device_unreachable = { $name } не отвечает.
devices_offline = Устройства дома сейчас недоступны.
no_devices = Не нашёл таких устройств.
music_playing = Включил: { NAMES($artists) }, «{ $title }».
music_paused = Поставил на паузу.
music_volume = Громкость { $level } { $level ->
        [one] процент
        [few] процента
       *[many] процентов
    }.
now_playing = { NAMES($artists) }, «{ $title }»{ $paused ->
        [true] , на паузе
       *[false] {""}
    }.
nothing_playing = Сейчас ничего не играет.
music_failed = { $failure ->
        [not_linked] Музыка не подключена.
        [relink] Музыку надо подключить заново.
        [no_speaker] Колонка для музыки выключена.
        [not_found] Не нашёл такого.
        [premium] Этот аккаунт не даёт управлять музыкой.
       *[unreachable] Музыка сейчас не отвечает.
    }

## For EXPRESSION: $a and $b as said

expression_plus = { $a } плюс { $b }
expression_minus = { $a } минус { $b }
expression_times = { $a } умножить на { $b }
expression_divided_by = { $a } разделить на { $b }
expression_power = { $a } в степени { $b }
expression_percent_of = { $a }% от { $b }
expression_sqrt = корень из { $a }
expression_negative = минус { $a }

## For CONDITION: the weather

condition_clear = ясно
condition_partly_cloudy = переменная облачность
condition_overcast = пасмурно
condition_fog = туман
condition_drizzle = морось
condition_rain = дождь
condition_snow = снег
condition_thunderstorm = гроза

## For DAYS: the weekdays an alarm repeats on; $list of day_* joined

days_every = каждый день
days_workdays = по будням
days_weekend = по выходным
days_some = по { $list }
day_monday = понедельникам
day_tuesday = вторникам
day_wednesday = средам
day_thursday = четвергам
day_friday = пятницам
day_saturday = субботам
day_sunday = воскресеньям

## For ALARMS: an alarm in a list

alarm_listed = { DAYS($days) ->
        [once] { WHEN($at) ->
            [today] сегодня
            [tomorrow] завтра
           *[other] { DATE($at) }
        }
       *[other] { DAYS($days) }
    } в { DATETIME($at, timeStyle: "short") }

## For DATE: a date with its year

date_with_year = { $date } { $year } года

## Units for DURATION: $n of the unit, in $case

unit_hour = { $n ->
        [one] { $n } час
        [few] { $n } часа
       *[many] { $n } часов
    }
unit_minute = { $case ->
        [accusative] { $n ->
            [one] { $n } минуту
            [few] { $n } минуты
           *[many] { $n } минут
        }
       *[nominative] { $n ->
            [one] { $n } минута
            [few] { $n } минуты
           *[many] { $n } минут
        }
    }
unit_second = { $case ->
        [accusative] { $n ->
            [one] { $n } секунду
            [few] { $n } секунды
           *[many] { $n } секунд
        }
       *[nominative] { $n ->
            [one] { $n } секунда
            [few] { $n } секунды
           *[many] { $n } секунд
        }
    }
