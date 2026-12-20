"""Composition root: plugins → object graph → the `felix-node` command."""

import argparse
import asyncio
import sys
from collections.abc import Collection, Sequence
from importlib.metadata import entry_points
from pathlib import Path
from typing import Final

from felix_node.adapters.console import talk
from felix_node.adapters.hub_link import HubLink, HubRefusedError, JoinError, join
from felix_node.adapters.plugins import (
    PORTS,
    start_voice_activity_detector,
    start_wake_word_detector,
)
from felix_node.application.config import Config, load
from felix_node.application.listening import Listener
from felix_node.application.waking import Waker
from felix_protocol import Capability, Hello
from felix_runtime.config import ConfigError
from felix_runtime.devices import start_drivers
from felix_runtime.files import default_path, read_env, read_file, shown
from felix_runtime.logs import to_stderr
from felix_runtime.plugins import ENTRY_POINT_GROUP, StartupError, load_plugins
from felix_runtime.setup import SetupRunner, callback_of
from felix_runtime.state import (
    LOCAL_HUB,
    HubKey,
    StateError,
    directory,
    read_key,
    write_key,
)
from felix_sdk import Plugin

FILE = "node.toml"
"""The node's config file, without `--config`."""
JOINED_HUB: Final = "joined-hub.json"
"""Written by `felix-node join`: the hub this node talks to, wherever it runs."""
AUDIO: Final = frozenset({Capability.AUDIO_IN, Capability.AUDIO_OUT})


def read_config(
    plugins: Sequence[Plugin], path: Path | None, *, elsewhere: Collection[str] = ()
) -> Config:
    """The checked config; every problem in one ConfigError."""
    data = read_file(path, default=FILE)
    try:
        return load(plugins, data, read_env(Path.cwd()), elsewhere=elsewhere)
    except ConfigError as error:
        raise ConfigError(error.problems, shown(path or default_path(FILE))) from None


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="felix-node", description="Felix's ears and mouth: talk to the hub."
    )
    parser.add_argument(
        "--config", type=Path, help=f"default: {shown(default_path(FILE))}, if it exists"
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="log debug too, tracebacks included"
    )
    commands = parser.add_subparsers(
        dest="command", metavar="command", help="without one, talk to the hub"
    )
    joining = commands.add_parser("join", help="join the hub that felix invite names: once")
    joining.add_argument("url", help="the hub's, as felix invite prints it")
    joining.add_argument("code", help="the invite's, as felix invite prints it")
    commands.add_parser("leave", help="forget the joined hub: talk to one on this machine")
    args = parser.parse_args(argv)
    with to_stderr(verbose=args.verbose):
        return _main(args)


def _main(args: argparse.Namespace) -> int:
    try:
        if args.command == "leave":
            _leave()
            return 0
        installed = load_plugins(entry_points(group=ENTRY_POINT_GROUP))
        plugins = [plugin for plugin in installed if plugin.providers.keys() & PORTS]
        elsewhere = {plugin.name for plugin in installed} - {plugin.name for plugin in plugins}
        config = read_config(plugins, args.config, elsewhere=elsewhere)
        if args.command == "join":
            asyncio.run(_join(config, args.url, args.code))
        else:
            asyncio.run(_run(plugins, config))
    except (ConfigError, StartupError, StateError, HubRefusedError, JoinError) as error:
        sys.stderr.write(f"felix-node: {error}\n")
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


async def _run(plugins: Sequence[Plugin], config: Config) -> None:
    try:
        vad, without = start_voice_activity_detector(plugins, config), []
    except StartupError as error:
        vad, without = None, [f"{error}; Enter ends a phrase"]
    try:
        detector = start_wake_word_detector(plugins, config)
    except StartupError as error:
        detector = None
        without.append(f"{error}; Enter starts a phrase")
    from felix_node.adapters import audio  # noqa: PLC0415 - PortAudio loads only to run

    drivers, failed = start_drivers(plugins, config)
    without += [f"{name} is off: {reason}" for name, reason in failed.items()]
    _warn(config, *without)

    async def started_anew(name: str) -> None:
        """After its setup: the hub hears what it reaches now."""
        if (why := drivers.restart(name)) is not None:
            _warn(config, f"{name} is off: {why}")
        await link.refresh()

    setup = SetupRunner(
        plugins,
        config,
        node=config.node.name,
        after=started_anew,
        redirect_uri=lambda: callback_of(link.url),  # the hub it's linked to now
    )
    capabilities = (
        AUDIO
        | ({Capability.DEVICES} if drivers.enabled else set())
        | ({Capability.SETUP} if setup else set())
    )
    hello = Hello(node=config.node.name, capabilities=capabilities, room=config.node.room)
    speaker = audio.Speaker()
    devices = drivers if drivers.enabled else None
    flows = setup or None
    if joined := read_key(directory() / JOINED_HUB):
        link = HubLink(
            lambda: joined, hello, joined=True, speaker=speaker, devices=devices, setup=flows
        )
    else:
        find = lambda: read_key(directory() / LOCAL_HUB)  # noqa: E731 - read at each attempt
        link = HubLink(find, hello, speaker=speaker, devices=devices, setup=flows)
    listener = Listener(vad, pause=config.voice.pause)
    waker = Waker(detector) if detector else None
    linking = asyncio.create_task(link.run())
    tried = asyncio.create_task(link.tried.wait())
    try:
        # "connected" comes before the prompt, and a node the hub refuses doesn't prompt.
        await asyncio.wait([linking, tried], return_when=asyncio.FIRST_COMPLETED)
        if not linking.done():
            talking = asyncio.create_task(
                talk(
                    link,
                    listener,
                    speaker,
                    audio.Recording,
                    waker=waker,
                    sounds=config.voice.sounds,
                )
            )
            done, _ = await asyncio.wait([linking, talking], return_when=asyncio.FIRST_COMPLETED)
            talking.cancel()
            if talking in done:
                talking.result()
    finally:
        tried.cancel()
        linking.cancel()
    if linking.done():
        linking.result()  # raises why the hub refused the node


async def _join(config: Config, url: str, code: str) -> None:
    hello = Hello(node=config.node.name, capabilities=AUDIO)
    token = await join(url, code, hello)
    path = directory() / JOINED_HUB
    try:
        write_key(path, HubKey(url=url, token=token))
    except OSError as error:
        raise StateError(f"can't write {shown(path)}: {error.strerror}") from error
    sys.stdout.write(f"felix-node: joined {url} as {config.node.name}\n")


def _leave() -> None:
    path = directory() / JOINED_HUB
    try:
        path.unlink()
    except FileNotFoundError:
        sys.stdout.write("felix-node: this node joined no hub\n")
        return
    except OSError as error:
        raise StateError(f"can't delete {shown(path)}: {error.strerror}") from error
    sys.stdout.write("felix-node: left the joined hub\n")


def _warn(config: Config, *more: str) -> None:
    """Once the node runs: what it runs without."""
    reasons = [f"{name} is off: {reason}" for name, reason in config.off.items()]
    for reason in [*reasons, *more]:
        sys.stderr.write(f"felix-node: warning: {reason}\n")
