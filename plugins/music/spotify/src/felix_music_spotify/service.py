"""Spotify as a `MusicService`: each node's speaker a Spotify Connect device. See
docs/architecture/music.md#spotify."""

import asyncio
import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Final

import httpx
from pydantic import BaseModel

from felix_music_spotify.web_api import SpotifyError, WebApi
from felix_sdk import MusicError, MusicFailure, MusicKind, MusicRequest, Playing, VolumeChange

log = logging.getLogger(__name__)

KINDS: Final = ",".join(kind.value for kind in MusicKind)
LIKED: Final = 50
"""Liked songs that play when there's nothing to resume."""
PAUSED: Final = -1
"""What a node's speaker goes back to when `duck` paused it."""


@dataclass(frozen=True)
class Settle:
    """How a command waits for Spotify to show what it did: it takes a moment."""

    every: float = 0.25
    within: float = 2.0


@dataclass(frozen=True)
class Fade:
    """How the volume goes down as Felix starts listening, and back up as it stops."""

    down: int = 3
    """Steps, each as the last is set: down at once."""
    up: int = 5
    every: float = 0.2
    """Between steps up: back over ~1 s."""


class _Named(BaseModel):
    name: str = ""


class _Owner(BaseModel):
    display_name: str | None = None


class _Item(BaseModel):
    """A track, artist, album or playlist; an episode plays as a track."""

    uri: str
    name: str
    type: str = "track"
    artists: tuple[_Named, ...] = ()
    album: _Named | None = None
    owner: _Owner | None = None
    """Of a playlist."""


class _Device(BaseModel):
    id: str | None = None
    name: str
    is_active: bool = False
    volume_percent: int | None = None


class _Context(BaseModel):
    uri: str


class _State(BaseModel):
    device: _Device
    is_playing: bool = False
    item: _Item | None = None
    context: _Context | None = None


class Spotify:
    """One account; a node plays on the device `speakers` names for it, else on the active one."""

    def __init__(
        self,
        api: WebApi,
        speakers: Mapping[str, str],
        *,
        duck: float,
        settle: Settle = Settle(),
        fade: Fade = Fade(),
    ) -> None:
        self._api = api
        self._speakers = {node: _plain(name) for node, name in speakers.items()}
        self._duck = duck
        self._settle = settle
        self._fade = fade
        self._restore: dict[str, tuple[str, int]] = {}
        """Each lowered node's device and the volume it goes back to; `PAUSED`: it plays again."""

    async def play(self, node: str, what: MusicRequest | None = None) -> Playing:
        device = await self._speaker(node)
        if what is not None:
            found = await self._search(what)
            key, value = (
                ("uris", [found.uri]) if found.type == "track" else ("context_uri", found.uri)
            )
            await self._play(device, {key: value})
            return await self._shown(lambda state: _plays(state, found.uri), _guess(found, device))
        now = await self._state()
        if now is not None and now.item is not None:
            if now.device.id == device.id:
                await self._play(device, None)
            else:
                transfer = {"device_ids": [_id(device)], "play": True}
                await self._api.call("PUT", "/me/player", json=transfer)
            item = now.item
            return await self._shown(
                lambda state: state.is_playing and state.device.id == device.id,
                _playing(item, device.name),
            )
        liked = await self._api.call("GET", "/me/tracks", params={"limit": LIKED})
        uris = [entry["track"]["uri"] for entry in liked.get("items", []) if entry.get("track")]
        if not uris:
            raise MusicError(MusicFailure.NOT_FOUND, "nothing to resume, and no liked songs")
        await self._play(device, {"uris": uris})
        return await self._shown(lambda state: _plays(state, uris[0]))

    async def pause(self, node: str) -> None:
        device = await self._speaker(node)
        if self._restore.get(node, ("", 0))[1] == PAUSED:
            del self._restore[node]  # paused while Felix talks: it stays so after
        try:
            await self._api.call("PUT", "/me/player/pause", params={"device_id": _id(device)})
        except SpotifyError as error:
            if error.status != httpx.codes.FORBIDDEN or error.reason == "PREMIUM_REQUIRED":
                raise
            log.info("spotify: nothing to pause on %s: %s", device.name, error)

    async def skip(self, node: str, by: int) -> Playing:
        device = await self._speaker(node)
        before = await self._state()
        if before is None or before.item is None:
            raise MusicError(MusicFailure.NO_SPEAKER, "nothing plays to skip")
        was = before.item.uri
        command = "/me/player/next" if by > 0 else "/me/player/previous"
        await self._api.call("POST", command, params={"device_id": _id(device)})
        return await self._shown(lambda state: state.item is not None and state.item.uri != was)

    async def volume(self, node: str, change: VolumeChange) -> int:
        device = await self._speaker(node)
        now = device.volume_percent
        if (restore := self._restore.get(node)) and restore[1] != PAUSED:
            now = restore[1]
            del self._restore[node]  # the turn sets it: no going back after
        level = change.level
        if level is None:
            level = max(0, min(100, (now or 0) + (change.step or 0)))
        await self._set_volume(_id(device), level)
        return level

    async def playing(self, node: str) -> Playing | None:  # noqa: ARG002 - one account plays one thing
        state = await self._state()
        if state is None or state.item is None:
            return None
        return _playing(state.item, state.device.name, paused=not state.is_playing)

    async def duck(self, node: str) -> None:
        state = await self._state()
        if state is None or not state.is_playing or state.device.id is None:
            return
        if (named := self._speakers.get(node)) and _plain(state.device.name) != named:
            return  # it plays elsewhere: nothing to lower here
        device = state.device.id
        if self._duck == 0:
            self._restore[node] = (device, PAUSED)
            await self._api.call("PUT", "/me/player/pause", params={"device_id": device})
        elif (volume := state.device.volume_percent) is not None:
            self._restore[node] = (device, volume)
            await self._fade_to(device, volume, self._lowered(volume), steps=self._fade.down)

    async def unduck(self, node: str) -> None:
        if (restore := self._restore.pop(node, None)) is None:
            return
        device, level = restore
        if level == PAUSED:
            await self._api.call("PUT", "/me/player/play", params={"device_id": device})
        else:
            lowered = self._lowered(level)
            await self._fade_to(device, lowered, level, steps=self._fade.up, every=self._fade.every)

    def _lowered(self, volume: int) -> int:
        return round(volume * self._duck)

    async def _fade_to(
        self, device: str, start: int, end: int, *, steps: int, every: float = 0
    ) -> None:
        """From `start` to `end` in `steps`, `every` seconds apart; a step that fails jumps to
        the end."""
        levels = [round(start + (end - start) * step / steps) for step in range(1, steps)]
        for level in dict.fromkeys(level for level in levels if level not in {start, end}):
            try:
                await self._set_volume(device, level)
            except MusicError:
                break
            await asyncio.sleep(every)
        await self._set_volume(device, end)

    async def _speaker(self, node: str) -> _Device:
        answer = await self._api.call("GET", "/me/player/devices")
        devices = [_Device.model_validate(device) for device in answer.get("devices", [])]
        named = self._speakers.get(node)
        for device in devices:
            if device.id is not None and (
                _plain(device.name) == named if named else device.is_active
            ):
                return device
        if named:
            raise MusicError(MusicFailure.NO_SPEAKER, f"{node}'s speaker isn't on")
        raise MusicError(MusicFailure.NO_SPEAKER, f"{node} names no speaker, and none plays")

    async def _search(self, what: MusicRequest) -> _Item:
        kinds = what.kind.value if what.kind else KINDS
        params: dict[str, str | int] = {"q": what.query, "type": kinds, "limit": 1}
        if what.kind is None:
            params["best_match"] = "true"
        answer = await self._api.call("GET", "/search", params=params)
        if what.kind is None:
            found = (answer.get("best_match") or {}).get("items") or []
        else:
            found = (answer.get(f"{what.kind.value}s") or {}).get("items") or []
        if not (found := [item for item in found if item]):
            raise MusicError(MusicFailure.NOT_FOUND, f"nothing called {what.query!r}")
        return _Item.model_validate(found[0])

    async def _play(self, device: _Device, body: dict[str, object] | None) -> None:
        await self._api.call("PUT", "/me/player/play", params={"device_id": _id(device)}, json=body)

    async def _set_volume(self, device: str, level: int) -> None:
        params: dict[str, str | int] = {"volume_percent": level, "device_id": device}
        await self._api.call("PUT", "/me/player/volume", params=params)

    async def _state(self) -> _State | None:
        """None: nothing plays or holds anything, on any of the account's devices."""
        answer = await self._api.call("GET", "/me/player")
        return None if answer is None else _State.model_validate(answer)

    async def _shown(
        self, done: Callable[[_State], bool], meanwhile: Playing | None = None
    ) -> Playing:
        """What plays once Spotify shows the command `done`; if it doesn't in time, `meanwhile`,
        else what it shows."""
        deadline = time.monotonic() + self._settle.within
        while True:
            state = await self._state()
            if state is not None and state.item is not None and done(state):
                return _playing(state.item, state.device.name, paused=not state.is_playing)
            if time.monotonic() >= deadline:
                break
            await asyncio.sleep(self._settle.every)
        if meanwhile is not None:
            return meanwhile
        if state is None or state.item is None:
            raise MusicError(MusicFailure.NO_SPEAKER, "nothing plays after the command")
        return _playing(state.item, state.device.name, paused=not state.is_playing)


def _plays(state: _State, uri: str) -> bool:
    return (state.context is not None and state.context.uri == uri) or (
        state.item is not None and state.item.uri == uri
    )


def _playing(item: _Item, speaker: str, *, paused: bool = False) -> Playing:
    return Playing(
        title=item.name,
        artists=tuple(artist.name for artist in item.artists),
        album=item.album.name if item.album else None,
        speaker=speaker,
        paused=paused,
    )


def _guess(found: _Item, device: _Device) -> Playing:
    """What a search found, as playing: an artist's or a playlist's name as its title."""
    match found.type:
        case "artist":
            return Playing(title=found.name, artists=(found.name,), speaker=device.name)
        case "playlist":
            owner = (found.owner.display_name,) if found.owner and found.owner.display_name else ()
            return Playing(title=found.name, artists=owner, speaker=device.name)
        case "album":
            return _playing(found, device.name).model_copy(update={"album": found.name})
        case _:
            return _playing(found, device.name)


def _plain(name: str) -> str:
    """A speaker's name as a user types it: the Mac's own is `MacBook Pro\xa0— Ilia`."""
    return " ".join(name.split()).casefold()


def _id(device: _Device) -> str:
    if device.id is None:
        raise MusicError(MusicFailure.NO_SPEAKER, f"{device.name} takes no commands")
    return device.id
