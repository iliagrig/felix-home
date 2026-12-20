"""Composition root: plugins → object graph → the `felix` command."""

import argparse
import asyncio
import json
import os
import sys
import webbrowser
from collections.abc import Collection, Sequence
from datetime import date, datetime
from importlib.metadata import entry_points
from importlib.resources import files
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit

from felix_hub.adapters.cli import chat
from felix_hub.adapters.dates import Dates
from felix_hub.adapters.device_file import DEVICES, DeviceFile
from felix_hub.adapters.device_targets import (
    BrightnessWords,
    DeviceTargets,
    OnOffWords,
    ShadeWords,
)
from felix_hub.adapters.durations import Durations
from felix_hub.adapters.expressions import Expressions
from felix_hub.adapters.fluent_packs import FluentPacks
from felix_hub.adapters.job_file import JOBS, JobFile
from felix_hub.adapters.music_words import SkipWords, VolumeWords
from felix_hub.adapters.node_server import RECHECK_EVERY, NodeServer
from felix_hub.adapters.plugins import (
    PORTS,
    choose_embedder,
    start_embedder,
    start_language_detector,
    start_language_model,
    start_speech_to_text,
    start_text_to_speech,
)
from felix_hub.adapters.setup_cli import SetupCliError, setup
from felix_hub.adapters.state_files import StateFiles
from felix_hub.adapters.system_zone import system_zone
from felix_hub.adapters.times import Times, TwelveHours
from felix_hub.adapters.weekdays import Weekdays
from felix_hub.adapters.zones import Zones
from felix_hub.application.access import INVITE_FOR, PAIR_FOR, Access
from felix_hub.application.agent import Agent
from felix_hub.application.arguments import Arguments, Parser
from felix_hub.application.assistant import Assistant
from felix_hub.application.commands import CommandRegistry
from felix_hub.application.config import Config, address, json_schema, load
from felix_hub.application.home import HUB, Registry
from felix_hub.application.intents import SemanticMatcher
from felix_hub.application.jobs import InMemory, Jobs, JobStore
from felix_hub.application.music import HubMusic
from felix_hub.application.replies import Replies
from felix_hub.application.setup import SetupRelay
from felix_hub.application.voice import Voice
from felix_protocol import Actor
from felix_runtime.config import ConfigError
from felix_runtime.devices import Drivers, start_drivers
from felix_runtime.files import default_path, read_env, read_file, shown
from felix_runtime.logs import to_stderr
from felix_runtime.music import MusicSource, start_music
from felix_runtime.plugins import (
    ENTRY_POINT_GROUP,
    StartupError,
    choose_provider,
    load_plugins,
)
from felix_runtime.setup import SetupRunner
from felix_runtime.state import LOCAL_HUB, HubKey, StateError, directory, read_key, write_key
from felix_sdk import LanguageDetector, LanguageModel, Plugin, SpeechToText, TextToSpeech

PACKS = files("felix_hub") / "language"
FILE = "hub.toml"
"""The hub's config file, without `--config`."""


async def build_assistant(
    plugins: Sequence[Plugin],
    config: Config,
    store: JobStore | None = None,
    home: Registry | None = None,
    music: HubMusic | None = None,
) -> tuple[Assistant, Jobs]:
    """With its jobs, kept in `store`, else in memory; the devices `home` knows; and `music`."""
    home = home or Registry()
    active = [plugin for plugin in plugins if plugin.name in config.plugins]
    commands = CommandRegistry(
        command.configured(config.plugins[plugin.name])
        for plugin in active
        for command in plugin.commands.values()
    )
    zone = config.hub.zone or system_zone()

    def today() -> date:
        return datetime.now(zone).date()

    packs = FluentPacks(PACKS, today=today)
    replies = Replies(packs, default=config.hub.language, zone=zone)
    times = Times(PACKS)
    parsers: dict[str, Parser] = {
        "duration": Durations(PACKS),
        "date": Dates(PACKS, today=today, times=times),
        "time": times,
        "twelve_hour": TwelveHours(times),
        "weekdays": Weekdays(PACKS),
        "zoneinfo": Zones(PACKS),
        "arithmetic": Expressions(PACKS),
        "device_target": DeviceTargets(PACKS, lambda: home.devices),
        "on_off": OnOffWords(PACKS),
        "brightness": BrightnessWords(PACKS),
        "shade": ShadeWords(PACKS),
        "volume": VolumeWords(PACKS),
        "skip": SkipWords(PACKS),
    }
    arguments = Arguments(parsers)
    matcher = await SemanticMatcher.create(
        start_embedder(plugins, config), commands.specs, arguments, languages=packs.languages
    )
    handlers = CommandRegistry(
        handler.configured(config.plugins[plugin.name])
        for plugin in active
        for handler in plugin.job_handlers.values()
    )
    jobs = Jobs(store or InMemory(), replies, handlers, home=home, music=music)
    detector = start_language_detector(plugins, config)
    model = start_language_model(plugins, config)
    agent = (
        None
        if model is None
        else Agent(model, commands, jobs, zone=lambda: replies.zone, home=home, music=music)
    )
    assistant = Assistant(
        matcher, commands, replies, jobs, detector=detector, agent=agent, home=home, music=music
    )
    return assistant, jobs


def runs(plugin: Plugin) -> bool:
    """The hub runs every plugin but those whose only providers are for the node."""
    return bool(plugin.commands or not plugin.providers or plugin.providers.keys() & PORTS)


def read_config(
    plugins: Sequence[Plugin], path: Path | None, *, elsewhere: Collection[str] = ()
) -> Config:
    """The checked config; every problem in one ConfigError."""
    data = read_file(path, default=FILE)
    source = shown(path or default_path(FILE))
    languages = FluentPacks(PACKS).languages
    try:
        return load(plugins, data, read_env(Path.cwd()), languages=languages, elsewhere=elsewhere)
    except ConfigError as error:
        raise ConfigError(error.problems, source) from None


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="felix", description="Talk to Felix.")
    parser.add_argument(
        "--config", type=Path, help=f"default: {shown(default_path(FILE))}, if it exists"
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="log debug too, tracebacks included"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("hub", help="answer the nodes that connect; Ctrl-C to quit")
    commands.add_parser("chat", help="type phrases, read answers; Ctrl-D to quit")
    commands.add_parser(
        "prepare", help="fetch what the plugins need to start, such as models, and exit"
    )
    commands.add_parser("invite", help="print how a node joins: once, within 10 minutes")
    nodes = commands.add_parser("nodes", help="list the joined nodes, or remove one")
    removing = nodes.add_subparsers(dest="action", metavar="action").add_parser(
        "remove", help="revoke the node's token: the hub drops it within 10 s"
    )
    removing.add_argument("name")
    commands.add_parser(
        "dashboard", help="print a link that pairs a browser: once, within 10 minutes"
    )
    browsers = commands.add_parser("browsers", help="list the paired browsers, or remove one")
    removing = browsers.add_subparsers(dest="action", metavar="action").add_parser(
        "remove", help="revoke the browser's cookie: the hub drops it within 10 s"
    )
    removing.add_argument("id", type=int)
    setting_up = commands.add_parser(
        "setup", help="list the plugins to set up, or set one up, such as linking an account"
    )
    setting_up.add_argument("plugin", nargs="?", help="without one, list them")
    setting_up.add_argument(
        "--on", metavar="NODE", help="the node that runs it, or hub: when several do"
    )
    config = commands.add_parser("config", help="check the config or print its JSON Schema")
    actions = config.add_subparsers(dest="action", required=True)
    actions.add_parser("check", help="find every problem in the config and exit")
    actions.add_parser("schema", help="print the JSON Schema of the config file, for editors")
    args = parser.parse_args(argv)
    with to_stderr(verbose=args.verbose):
        return _main(args)


def _main(args: argparse.Namespace) -> int:
    try:
        installed = load_plugins(entry_points(group=ENTRY_POINT_GROUP))
        plugins = [plugin for plugin in installed if runs(plugin)]
        elsewhere = {plugin.name for plugin in installed} - {plugin.name for plugin in plugins}
        if args.command == "config" and args.action == "schema":
            sys.stdout.write(json.dumps(json_schema(plugins), indent=2, ensure_ascii=False) + "\n")
            return 0
        return _command(args, plugins, read_config(plugins, args.config, elsewhere=elsewhere))
    except (ConfigError, StartupError, StateError) as error:
        sys.stderr.write(f"felix: {error}\n")
        return 1
    except KeyboardInterrupt:
        return 130


def _command(args: argparse.Namespace, plugins: Sequence[Plugin], config: Config) -> int:
    """Runs a command that needs the config; returns its exit status."""
    if args.command == "config":
        _check(plugins, config)
    elif args.command == "invite":
        _invite(config)
    elif args.command == "nodes":
        return _remove(args.name) if args.action == "remove" else _list(config)
    elif args.command == "dashboard":
        _dashboard(config)
    elif args.command == "browsers":
        return _remove_browser(args.id) if args.action == "remove" else _browsers(config)
    elif args.command == "setup":
        return _setup(args.plugin, args.on)
    else:
        run = {"hub": _hub, "chat": _chat, "prepare": _prepare}[args.command]
        asyncio.run(run(plugins, config))
    return 0


def _check(plugins: Sequence[Plugin], config: Config) -> None:
    choose_embedder(plugins, config)
    for port in (LanguageDetector, LanguageModel, SpeechToText, TextToSpeech):
        choose_provider(plugins, config, port)
    _warn(config)
    sys.stdout.write("config: ok\n")


async def _hub(plugins: Sequence[Plugin], config: Config) -> None:
    stt = start_speech_to_text(plugins, config)
    tts = start_text_to_speech(plugins, config)
    home = Registry(DeviceFile(directory() / DEVICES))
    source = play(plugins, config)
    music = HubMusic(lambda: source.service)
    store = JobFile(directory() / JOBS)
    assistant, jobs = await build_assistant(plugins, config, store, home, music)
    _warn(config)
    drivers = await drive(plugins, config, home)

    async def started_anew(name: str) -> None:
        """After its setup."""
        if (why := drivers.restart(name) or source.restart(name)) is not None:
            sys.stderr.write(f"felix: warning: {name} is off: {why}\n")
        elif drivers:
            home.report(HUB, await drivers.devices(), drivers)

    redirect_uri = config.hub.redirect_uri
    relay = SetupRelay(
        SetupRunner(plugins, config, after=started_anew, redirect_uri=lambda: redirect_uri)
    )
    access = Access(StateFiles(directory()))
    server = NodeServer(Voice(assistant, stt, tts), access, home, relay, music)
    try:
        async with server.serving(*address(config.hub.listen)) as url:
            local = _offer_locally(HubKey(url=_here(url), token=access.local_token))
            try:
                sys.stdout.write(f"felix: nodes connect to {url}\n")
                sys.stdout.flush()
                await jobs.run(server)
            finally:
                local.unlink(missing_ok=True)
    except OSError as error:
        raise StartupError(f"can't listen on {config.hub.listen}: {error.strerror}") from error


def _offer_locally(key: HubKey) -> Path:
    """Where nodes on this machine find the hub and its local token."""
    path = directory() / LOCAL_HUB
    try:
        write_key(path, key)
    except OSError as error:
        raise StartupError(f"can't write {shown(path)}: {error.strerror}") from error
    return path


def _here(url: str) -> str:
    """The URL as a node on this machine reaches it: any address includes loopback."""
    parts = urlsplit(url)
    try:
        host = ip_address(parts.hostname or "")
    except ValueError:
        return url
    if not host.is_unspecified:
        return url
    loopback = "127.0.0.1" if host.version == 4 else "[::1]"  # noqa: PLR2004 - IPv4
    return f"{parts.scheme}://{loopback}:{parts.port}"


def _invite(config: Config) -> None:
    code = Access(StateFiles(directory())).invite()
    minutes = INVITE_FOR.seconds // 60
    sys.stdout.write(
        f"On the node, within {minutes} minutes:\n"
        f"  felix-node join {config.hub.reachable_at} {code}\n"
    )


def _list(config: Config) -> int:
    joined = Access(StateFiles(directory())).joined()
    if not joined:
        sys.stdout.write("No node joined yet; felix invite adds one.\n")
    width = max(map(len, joined), default=0)
    for name, node in joined.items():
        when = node.joined.astimezone(config.hub.zone)
        sys.stdout.write(f"{name:<{width}}  joined {when:%Y-%m-%d %H:%M}\n")
    return 0


def _setup(plugin: str | None, on: str | None) -> int:
    try:
        return asyncio.run(setup(read_key(directory() / LOCAL_HUB), plugin, on))
    except SetupCliError as error:
        sys.stderr.write(f"felix: {error}\n")
        return 1


def _remove(name: str) -> int:
    if not Access(StateFiles(directory())).remove(name):
        sys.stderr.write(f"felix: no node joined as {name}\n")
        return 1
    sys.stdout.write(f"Removed {name}: the hub drops it within {RECHECK_EVERY:g} s.\n")
    return 0


def _dashboard(config: Config) -> None:
    code = Access(StateFiles(directory())).pairing_code()
    link = f"{config.hub.page}#pair={code}"
    minutes = PAIR_FOR.seconds // 60
    sys.stdout.write(
        f"Open within {minutes} minutes, in the browser that will manage Felix:\n  {link}\n"
    )
    if urlsplit(link).hostname == "127.0.0.1" and _has_screen():
        webbrowser.open(link)


def _has_screen() -> bool:
    """A desktop's browser may open; on a server, `webbrowser` would start lynx in the terminal."""
    return sys.platform in {"darwin", "win32"} or any(
        os.environ.get(name) for name in ("DISPLAY", "WAYLAND_DISPLAY")
    )


def _browsers(config: Config) -> int:
    paired = Access(StateFiles(directory())).browsers()
    if not paired:
        sys.stdout.write("No browser paired yet; felix dashboard pairs one.\n")
    ids = max((len(str(browser)) for browser in paired), default=0)
    names = max((len(info.name) for info in paired.values()), default=0)
    zone = config.hub.zone
    for browser, info in paired.items():
        line = f"{browser:>{ids}}  {info.name:<{names}}"
        line += f"  paired {info.paired.astimezone(zone):%Y-%m-%d %H:%M}"
        if info.seen:
            line += f", seen {info.seen.astimezone(zone):%Y-%m-%d %H:%M}"
        sys.stdout.write(f"{line}\n")
    return 0


def _remove_browser(browser: int) -> int:
    if not Access(StateFiles(directory())).remove_browser(browser):
        sys.stderr.write(f"felix: no browser {browser} is paired\n")
        return 1
    sys.stdout.write(f"Removed browser {browser}: the hub drops it within {RECHECK_EVERY:g} s.\n")
    return 0


async def _prepare(plugins: Sequence[Plugin], config: Config) -> None:
    """Starts what the hub starts, so each plugin fetches its models. A missing key is no error:
    a container image is built without keys."""
    for port, start in ((SpeechToText, start_speech_to_text), (TextToSpeech, start_text_to_speech)):
        if choose_provider(plugins, config, port):
            start(plugins, config)
    await build_assistant(plugins, config)
    sys.stdout.write("felix: ready\n")


async def _chat(plugins: Sequence[Plugin], config: Config) -> None:
    home = Registry()
    source = play(plugins, config)
    music = HubMusic(lambda: source.service)
    assistant, jobs = await build_assistant(plugins, config, home=home, music=music)
    _warn(config)
    await drive(plugins, config, home)
    await chat(assistant, jobs, actor=Actor(node="cli"))


async def drive(plugins: Sequence[Plugin], config: Config, home: Registry) -> Drivers:
    """Starts the hub's own device drivers, if its file names any: their devices join `home`."""
    drivers, failed = start_drivers(plugins, config)
    for name, reason in failed.items():
        sys.stderr.write(f"felix: warning: {name} is off: {reason}\n")
    if drivers:
        home.report(HUB, await drivers.devices(), drivers)
    return drivers


def play(plugins: Sequence[Plugin], config: Config) -> MusicSource:
    """Starts the hub's music service, if one is enabled."""
    source, failed = start_music(plugins, config)
    if failed is not None:
        sys.stderr.write(f"felix: warning: {source.name} is off: {failed}\n")
    return source


def _warn(config: Config) -> None:
    """Once Felix runs: what it runs without."""
    for name, reason in config.off.items():
        sys.stderr.write(f"felix: warning: {name} is off: {reason}\n")
