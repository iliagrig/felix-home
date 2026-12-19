"""The installed `felix` command, end to end."""

import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

FELIX = Path(sys.executable).parent / "felix"
EN_TIME = r"\d{1,2}:\d\d\N{NARROW NO-BREAK SPACE}[AP]M"


def felix(
    home: Path, *args: str, phrases: list[str] | None = None, check: bool = True
) -> subprocess.CompletedProcess[str]:
    """Runs in `home` without API keys, so the user's config file, .env and keys stay out."""
    return subprocess.run(
        [FELIX, *args],
        input="\n\n".join(phrases or []) + "\n",
        capture_output=True,
        encoding="utf-8",
        check=check,
        timeout=120,  # the first run downloads the model
        cwd=home,
        env=env(home),
    )


def env(home: Path) -> dict[str, str]:
    keyless = {name: value for name, value in os.environ.items() if not name.endswith("_API_KEY")}
    return keyless | {"XDG_CONFIG_HOME": str(home)}


def test_felix_answers_each_line_in_its_language(tmp_path: Path) -> None:
    phrases = {
        "what's the time now": rf"It's {EN_TIME}\.",
        "make me a sandwich": r"I don't understand\.",
        "подскажи, который час": r"Сейчас \d\d:\d\d\.",
        "который час в Токио": r"Токио: \d\d:\d\d\.",
        "какое сегодня число": r"Сегодня \w+, \d{1,2} \w+\.",
        "сколько дней до девятого мая": r"(До 9 мая( \d{4} года)? \d+ д(ней|ня|ень)|Это сегодня)\.",
        "сколько будет двадцать пять плюс семнадцать": r"25 плюс 17 — 42\.",
        "сколько осталось": r"Таймеров нет\.",
        "таймер на час": r"Засекаю 1 час\.",
        "отмени таймер": r"Отменил таймер на 1 час\.",
        "включи Imagine Dragons": r"Не понимаю\.",  # noqa: RUF001 - Russian
        "выключи свет": r"Не нашёл таких устройств\.",  # noqa: RUF001 - no driver in its file
    }
    chat = felix(tmp_path, "chat", phrases=list(phrases))
    assert re.fullmatch("\n".join(phrases.values()) + "\n", chat.stdout)
    assert all(line.startswith("felix: warning: ") for line in chat.stderr.splitlines())


def test_without_a_key_felix_chats_and_warns(tmp_path: Path) -> None:
    chat = felix(tmp_path, "chat", phrases=["what's the time now"])
    assert re.fullmatch(rf"It's {EN_TIME}\.\n", chat.stdout)
    assert (
        "felix: warning: gladia is off: set GLADIA_API_KEY in the environment or .env\n"
        in chat.stderr
    )


def test_without_detection_the_file_sets_the_language(tmp_path: Path) -> None:
    zone = ZoneInfo("Pacific/Kiritimati")  # UTC+14: unlikely to be the machine's zone
    config = tmp_path / "hub.toml"
    config.write_text(
        '[hub]\nlanguage = "ru"\ntimezone = "Pacific/Kiritimati"\n'
        "[plugins.lingua]\nenabled = false\n"
    )
    before = datetime.now(zone)
    chat = felix(tmp_path, "--config", str(config), "chat", phrases=["what's the time now"])
    after = datetime.now(zone)
    assert chat.stdout in {f"Сейчас {time:%H:%M}.\n" for time in (before, after)}


def test_a_typo_stops_felix_with_the_setting(tmp_path: Path) -> None:
    config = tmp_path / "felix" / "hub.toml"
    config.parent.mkdir()
    config.write_text('[hub]\nlanuage = "ru"\n')
    chat = felix(tmp_path, "chat", check=False)
    assert (chat.returncode, chat.stderr) == (
        1,
        f"felix: {config}: hub.lanuage: unknown setting\n",
    )


def test_a_timer_set_in_chat_is_said_when_it_ends(tmp_path: Path) -> None:
    chat = subprocess.Popen(
        [FELIX, "chat"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        encoding="utf-8",
        cwd=tmp_path,
        env=env(tmp_path),
    )
    assert chat.stdin
    assert chat.stdout
    reading = ThreadPoolExecutor(1)
    try:
        chat.stdin.write("поставь таймер на 1 секунду\n")
        chat.stdin.flush()
        started = reading.submit(chat.stdout.readline).result(timeout=120)
        ended = reading.submit(chat.stdout.readline).result(timeout=10)
    finally:
        chat.kill()  # ends a read that would wait forever, before the reader is waited for
        chat.wait()
        reading.shutdown()
    assert (started, ended) == ("Засекаю 1 секунду.\n", "Таймер на 1 секунду закончился.\n")
