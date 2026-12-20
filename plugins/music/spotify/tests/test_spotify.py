import asyncio
import base64
import hashlib
import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import httpx
import pytest

from felix_music_spotify import SpotifyConfig, plugin
from felix_music_spotify.link import link, status
from felix_music_spotify.service import Fade, Settle, Spotify
from felix_music_spotify.web_api import Store, Tokens, WebApi
from felix_protocol import SetupForm, SetupWait
from felix_sdk import (
    MusicError,
    MusicFailure,
    MusicKind,
    MusicRequest,
    MusicService,
    Playing,
    SetupError,
    VolumeChange,
)
from felix_sdk.testing import FakeSetup

NOW = datetime(2026, 12, 20, 12, tzinfo=UTC)
VOLUME = re.compile(r"volume_percent=(\d+)")
MAC: dict[str, Any] = {"id": "mac-id", "name": "MBP-ILIA", "type": "Computer", "is_active": True}
PHONE: dict[str, Any] = {
    "id": "phone-id",
    "name": "iPhone",
    "type": "Smartphone",
    "is_active": False,
}
SANDMAN: dict[str, Any] = {
    "uri": "spotify:track:sandman",
    "name": "Enter Sandman",
    "type": "track",
    "artists": [{"name": "Metallica"}],
    "album": {"name": "Metallica"},
}
NOTHING_ELSE: dict[str, Any] = SANDMAN | {
    "uri": "spotify:track:nothing-else",
    "name": "Nothing Else Matters",
}
ONE: dict[str, Any] = SANDMAN | {
    "uri": "spotify:track:one",
    "name": "One",
    "album": {"name": "…And Justice"},
}
METALLICA: dict[str, Any] = {
    "uri": "spotify:artist:metallica",
    "name": "Metallica",
    "type": "artist",
}
TRACKS = {track["uri"]: track for track in (SANDMAN, NOTHING_ELSE, ONE)}


@dataclass
class FakeWebApi:
    """Spotify's Web API and accounts service for one account, its devices and its player."""

    devices: list[dict[str, Any]] = field(default_factory=lambda: [MAC | {}, PHONE | {}])
    volume: dict[str, int] = field(default_factory=lambda: {"mac-id": 50, "phone-id": 80})
    item: dict[str, Any] | None = None
    device: str = "mac-id"
    playing: bool = False
    context: str | None = None
    liked: list[str] = field(default_factory=list)
    found: dict[str, Any] = field(default_factory=dict)
    """What search answers."""
    contexts: dict[str, dict[str, Any]] = field(default_factory=dict)
    """The first track each artist, album or playlist plays."""
    queue: list[dict[str, Any]] = field(default_factory=lambda: [NOTHING_ELSE, ONE])
    access_tokens: set[str] = field(default_factory=lambda: {"live"})
    refresh_tokens: set[str] = field(default_factory=lambda: {"refresh"})
    commands_say: bytes = b""
    """A body for the player's commands that worked, which Spotify sometimes sends: not JSON."""
    failing: dict[str, httpx.Response | httpx.HTTPError] = field(default_factory=dict)
    """By "METHOD /path": what it answers once instead."""
    calls: list[str] = field(default_factory=list)
    """"METHOD /path?query body", in order, the accounts service's too."""

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/v1")
        query = dict(parse_qsl(request.url.query.decode()))
        body = request.content.decode()
        self.calls.append(
            f"{request.method} {path}{'?' if query else ''}{_query(query)} {body}".strip()
        )
        if request.url.host == "accounts.spotify.com":
            return self._token(dict(parse_qsl(body)))
        if (failing := self.failing.pop(f"{request.method} {path}", None)) is not None:
            if isinstance(failing, httpx.HTTPError):
                raise failing
            return failing
        if request.headers["Authorization"].removeprefix("Bearer ") not in self.access_tokens:
            return _error(401, "The access token expired")
        return self._player(request.method, path, query, json.loads(body) if body else None)

    def _token(self, form: dict[str, str]) -> httpx.Response:
        if form["grant_type"] == "authorization_code":
            if form["code"] != "c0de":
                return httpx.Response(
                    400,
                    json={
                        "error": "invalid_grant",
                        "error_description": "Invalid authorization code",
                    },
                )
            self.verifier = form["code_verifier"]
            return httpx.Response(
                200, json={"access_token": "live", "refresh_token": "refresh", "expires_in": 3600}
            )
        if form["refresh_token"] not in self.refresh_tokens:
            return httpx.Response(400, json={"error": "invalid_grant"})
        self.access_tokens.add("renewed")
        return httpx.Response(200, json={"access_token": "renewed", "expires_in": 3600})

    def _player(  # noqa: PLR0911, PLR0912 - one answer per endpoint
        self, method: str, path: str, query: dict[str, str], body: Any
    ) -> httpx.Response:
        match method, path:
            case "GET", "/me":
                return httpx.Response(200, json={"display_name": "Ilia", "id": "ilia"})
            case "GET", "/me/player/devices":
                devices = [
                    device
                    | {
                        "volume_percent": self.volume[device["id"]],
                        "is_active": device["id"] == self.device,
                    }
                    for device in self.devices
                ]
                return httpx.Response(200, json={"devices": devices})
            case "GET", "/me/player":
                if self.item is None:
                    return httpx.Response(204)
                return httpx.Response(200, json=self._state())
            case "GET", "/me/tracks":
                return httpx.Response(
                    200, json={"items": [{"track": {"uri": uri}} for uri in self.liked]}
                )
            case "GET", "/search":
                return httpx.Response(200, json=self.found)
            case "PUT", "/me/player/play":
                self._play(query.get("device_id", self.device), body)
            case "PUT", "/me/player":
                self.device, self.playing = body["device_ids"][0], True
            case "PUT", "/me/player/pause":
                if not self.playing:
                    return _error(403, "Player command failed: Restriction violated", "UNKNOWN")
                self.playing = False
            case "POST", "/me/player/next":
                self.item, self.playing = self.queue.pop(0), True
            case "POST", "/me/player/previous":
                self.item, self.playing = SANDMAN, True
            case "PUT", "/me/player/volume":
                self.volume[query["device_id"]] = int(query["volume_percent"])
            case _:
                return _error(404, "Service not found")
        return (
            httpx.Response(200, content=self.commands_say)
            if self.commands_say
            else httpx.Response(204)
        )

    def _play(self, device: str, body: dict[str, Any] | None) -> None:
        self.device, self.playing = device, True
        if body and "uris" in body:
            self.item, self.context = TRACKS[body["uris"][0]], None
        elif body and "context_uri" in body:
            self.item, self.context = self.contexts[body["context_uri"]], body["context_uri"]

    def _state(self) -> dict[str, Any]:
        [device] = [device for device in self.devices if device["id"] == self.device]
        return {
            "device": device | {"is_active": True, "volume_percent": self.volume[self.device]},
            "is_playing": self.playing,
            "item": self.item,
            "context": {"uri": self.context} if self.context else None,
        }


def _error(status: int, message: str, reason: str | None = None) -> httpx.Response:
    error: dict[str, Any] = {"status": status, "message": message}
    if reason:
        error["reason"] = reason
    return httpx.Response(status, json={"error": error})


def _query(query: dict[str, str]) -> str:
    return "&".join(f"{name}={value}" for name, value in query.items())


def linked(store: Store, **changes: Any) -> Tokens:
    tokens = Tokens(
        client_id="c1",
        access_token="live",
        refresh_token="refresh",
        expires_at=NOW + timedelta(hours=1),
        logged_in_at=NOW,
        account="Ilia",
    ).model_copy(update=changes)
    store.write(tokens)
    return tokens


def run[T](test: Callable[[], Awaitable[T]]) -> T:
    return asyncio.run(asyncio.wait_for(test(), timeout=5))


@dataclass
class Home:
    """A hub's Spotify on the fake API: the node `mac` plays on MBP-ILIA."""

    tmp_path: Path
    fake: FakeWebApi = field(default_factory=FakeWebApi)
    speakers: dict[str, str] = field(default_factory=lambda: {"mac": "MBP-ILIA"})
    duck: float = 0.2
    now: datetime = NOW

    @property
    def store(self) -> Store:
        return Store(self.tmp_path / "linked.json")

    def run[T](self, use: Callable[[Spotify], Awaitable[T]]) -> T:
        async def main() -> T:
            transport = httpx.MockTransport(self.fake.handle)
            async with httpx.AsyncClient(transport=transport) as http:
                api = WebApi(self.store, http, now=lambda: self.now)
                spotify = Spotify(
                    api, self.speakers, duck=self.duck, settle=Settle(0, 0), fade=Fade(every=0)
                )
                return await use(spotify)

        return run(main)

    def fails(self, use: Callable[[Spotify], Awaitable[object]]) -> MusicFailure:
        with pytest.raises(MusicError) as failed:
            self.run(use)
        return failed.value.failure


@pytest.fixture
def home(tmp_path: Path) -> Home:
    home = Home(tmp_path)
    linked(home.store)
    return home


def test_a_name_plays_its_best_match_on_the_nodes_speaker(home: Home) -> None:
    home.fake.found = {"best_match": {"items": [METALLICA]}, "artists": {"items": [METALLICA]}}
    home.fake.contexts = {METALLICA["uri"]: SANDMAN}
    home.fake.device = "phone-id"  # it played elsewhere
    playing = home.run(lambda spotify: spotify.play("mac", MusicRequest(query="Metallica")))
    assert playing == Playing(
        title="Enter Sandman", artists=("Metallica",), album="Metallica", speaker="MBP-ILIA"
    )
    assert (
        "GET /search?q=Metallica&type=track,artist,album,playlist&limit=1&best_match=true"
        in home.fake.calls
    )
    assert (
        'PUT /me/player/play?device_id=mac-id {"context_uri":"spotify:artist:metallica"}'
        in home.fake.calls
    )


def test_a_track_asked_for_plays_alone(home: Home) -> None:
    home.fake.found = {"tracks": {"items": [ONE]}}
    what = MusicRequest(query="One", kind=MusicKind.TRACK)
    assert home.run(lambda spotify: spotify.play("mac", what)).title == "One"
    assert "GET /search?q=One&type=track&limit=1" in home.fake.calls
    assert 'PUT /me/player/play?device_id=mac-id {"uris":["spotify:track:one"]}' in home.fake.calls


def test_what_spotify_doesnt_show_in_time_is_said_as_found(home: Home) -> None:
    home.fake.found = {"best_match": {"items": [METALLICA]}}
    home.fake.contexts = {METALLICA["uri"]: SANDMAN}
    home.fake.failing["GET /me/player"] = httpx.Response(204)  # not yet
    playing = home.run(lambda spotify: spotify.play("mac", MusicRequest(query="Metallica")))
    assert playing == Playing(title="Metallica", artists=("Metallica",), speaker="MBP-ILIA")


@pytest.mark.parametrize(
    "found", [{}, {"best_match": {"items": []}}, {"best_match": {"items": [None]}}]
)
def test_a_name_nothing_matches_isnt_found(home: Home, found: dict[str, Any]) -> None:
    home.fake.found = found
    assert (
        home.fails(lambda spotify: spotify.play("mac", MusicRequest(query="Zzz")))
        is MusicFailure.NOT_FOUND
    )


def test_resume_plays_what_was_paused_on_the_speaker(home: Home) -> None:
    home.fake.item = ONE
    playing = home.run(lambda spotify: spotify.play("mac"))
    assert (playing.title, playing.paused) == ("One", False)
    assert "PUT /me/player/play?device_id=mac-id" in home.fake.calls


def test_a_command_that_worked_works_whatever_its_body(home: Home) -> None:
    home.fake.item, home.fake.commands_say = ONE, b"ok"

    async def resume_and_pause(spotify: Spotify) -> Playing | None:
        await spotify.play("mac")
        await spotify.pause("mac")
        return await spotify.playing("mac")

    playing = home.run(resume_and_pause)
    assert playing is not None
    assert playing.paused


def test_resume_brings_what_plays_elsewhere_to_the_nodes_speaker(home: Home) -> None:
    home.fake.item, home.fake.device, home.fake.playing = ONE, "phone-id", True
    playing = home.run(lambda spotify: spotify.play("mac"))
    assert (playing.title, playing.speaker) == ("One", "MBP-ILIA")
    assert 'PUT /me/player {"device_ids":["mac-id"],"play":true}' in home.fake.calls


def test_with_nothing_to_resume_the_liked_songs_play(home: Home) -> None:
    home.fake.liked = [NOTHING_ELSE["uri"], SANDMAN["uri"]]
    assert home.run(lambda spotify: spotify.play("mac")).title == "Nothing Else Matters"
    assert "GET /me/tracks?limit=50" in home.fake.calls


def test_with_nothing_to_resume_and_no_liked_songs_nothing_is_found(home: Home) -> None:
    assert home.fails(lambda spotify: spotify.play("mac")) is MusicFailure.NOT_FOUND


@pytest.mark.parametrize(
    ("speakers", "active"),
    [({"mac": "Kitchen"}, "mac-id"), ({}, "none")],
    ids=["its speaker is off", "none named, none plays"],
)
def test_without_a_speaker_nothing_plays(home: Home, speakers: dict[str, str], active: str) -> None:
    home.speakers, home.fake.device = speakers, active
    assert home.fails(lambda spotify: spotify.play("mac")) is MusicFailure.NO_SPEAKER


def test_a_speaker_is_found_by_its_name_as_typed(home: Home) -> None:
    home.fake.devices = [MAC | {"name": "MacBook Pro\xa0— Ilia"}]
    home.speakers, home.fake.item = {"mac": "macbook pro — ilia"}, ONE
    assert home.run(lambda spotify: spotify.play("mac")).speaker == "MacBook Pro\xa0— Ilia"


def test_a_node_without_a_speaker_plays_on_the_active_one(home: Home) -> None:
    home.speakers, home.fake.device, home.fake.item = {}, "phone-id", ONE
    assert home.run(lambda spotify: spotify.play("kitchen")).speaker == "iPhone"


def test_pause_and_what_plays(home: Home) -> None:
    home.fake.item, home.fake.playing = ONE, True

    async def pause(spotify: Spotify) -> Playing | None:
        await spotify.pause("mac")
        await spotify.pause("mac")  # already paused: Spotify refuses, nothing to do
        return await spotify.playing("mac")

    assert home.run(pause) == Playing(
        title="One", artists=("Metallica",), album="…And Justice", speaker="MBP-ILIA", paused=True
    )


def test_nothing_plays(home: Home) -> None:
    assert home.run(lambda spotify: spotify.playing("mac")) is None


@pytest.mark.parametrize(("by", "title"), [(1, "Nothing Else Matters"), (-1, "Enter Sandman")])
def test_skip_says_what_plays_next(home: Home, by: int, title: str) -> None:
    home.fake.item, home.fake.playing = ONE, True
    assert home.run(lambda spotify: spotify.skip("mac", by)).title == title


def test_nothing_to_skip(home: Home) -> None:
    assert home.fails(lambda spotify: spotify.skip("mac", 1)) is MusicFailure.NO_SPEAKER


@pytest.mark.parametrize(
    ("change", "level"),
    [(VolumeChange(step=10), 60), (VolumeChange(step=-60), 0), (VolumeChange(level=30), 30)],
)
def test_volume_steps_from_the_speakers_own(home: Home, change: VolumeChange, level: int) -> None:
    assert home.run(lambda spotify: spotify.volume("mac", change)) == level
    assert home.fake.volume["mac-id"] == level


def test_a_turn_lowers_the_nodes_speaker_and_restores_it(home: Home) -> None:
    home.fake.item, home.fake.playing = ONE, True
    heard: list[int] = []

    async def turn(spotify: Spotify) -> None:
        await spotify.duck("mac")
        heard.append(home.fake.volume["mac-id"])
        await spotify.unduck("mac")
        heard.append(home.fake.volume["mac-id"])

    home.run(turn)
    assert heard == [10, 50]
    assert volumes(home) == [37, 23, 10, 18, 26, 34, 42, 50]


def test_a_step_that_fails_jumps_to_the_end(home: Home) -> None:
    home.fake.item, home.fake.playing = ONE, True
    home.fake.failing["PUT /me/player/volume"] = _error(429, "API rate limit exceeded")
    home.run(lambda spotify: spotify.duck("mac"))
    assert volumes(home) == [37, 10]
    assert home.fake.volume["mac-id"] == 10


def volumes(home: Home) -> list[int]:
    """Each volume the speaker was asked for, in order."""
    return [int(level) for call in home.fake.calls for level in VOLUME.findall(call)]


def test_a_volume_set_mid_turn_stays_and_steps_from_before_it(home: Home) -> None:
    home.fake.item, home.fake.playing = ONE, True

    async def turn(spotify: Spotify) -> None:
        await spotify.duck("mac")
        await spotify.volume("mac", VolumeChange(step=10))
        await spotify.unduck("mac")

    home.run(turn)
    assert home.fake.volume["mac-id"] == 60


def test_a_duck_of_0_pauses_for_the_turn(home: Home) -> None:
    home.fake.item, home.fake.playing, home.duck = ONE, True, 0
    heard: list[bool] = []

    async def turn(spotify: Spotify) -> None:
        await spotify.duck("mac")
        heard.append(home.fake.playing)
        await spotify.unduck("mac")
        heard.append(home.fake.playing)

    home.run(turn)
    assert heard == [False, True]
    assert home.fake.volume["mac-id"] == 50


@pytest.mark.parametrize(
    ("device", "playing"), [("phone-id", True), ("mac-id", False)], ids=["elsewhere", "paused"]
)
def test_a_turn_lowers_nothing_that_doesnt_play_on_its_node(
    home: Home, device: str, playing: bool
) -> None:
    home.fake.item, home.fake.device, home.fake.playing = ONE, device, playing

    async def turn(spotify: Spotify) -> None:
        await spotify.duck("mac")
        await spotify.unduck("mac")

    home.run(turn)
    assert [call for call in home.fake.calls if call.startswith("PUT")] == []


def test_a_lapsed_access_token_is_renewed_first(home: Home) -> None:
    linked(home.store, expires_at=NOW + timedelta(seconds=30))
    home.run(lambda spotify: spotify.playing("mac"))
    assert (
        home.fake.calls[0]
        == "POST /api/token grant_type=refresh_token&refresh_token=refresh&client_id=c1"
    )
    tokens = home.store.read()
    assert tokens is not None
    assert (tokens.access_token, tokens.refresh_token) == ("renewed", "refresh")
    assert tokens.expires_at == NOW + timedelta(hours=1)


def test_a_refused_token_is_renewed_once_and_the_call_made_again(home: Home) -> None:
    home.fake.access_tokens = set()  # revoked early
    home.run(lambda spotify: spotify.playing("mac"))
    assert [call.split(" ")[:2] for call in home.fake.calls] == [
        ["GET", "/me/player"],
        ["POST", "/api/token"],
        ["GET", "/me/player"],
    ]


def test_a_lapsed_login_asks_to_link_again_and_spotify_isnt_asked_again(home: Home) -> None:
    home.fake.refresh_tokens = set()
    linked(home.store, expires_at=NOW)
    assert home.fails(lambda spotify: spotify.playing("mac")) is MusicFailure.RELINK
    calls = len(home.fake.calls)
    assert home.fails(lambda spotify: spotify.playing("mac")) is MusicFailure.RELINK
    assert len(home.fake.calls) == calls
    assert status(store=home.store) == "Ilia: the login lapsed, link again"


def test_unlinked_nothing_plays(tmp_path: Path) -> None:
    assert Home(tmp_path).fails(lambda spotify: spotify.play("mac")) is MusicFailure.NOT_LINKED


@pytest.mark.parametrize(
    ("answer", "failure"),
    [
        (
            _error(403, "Player command failed: Premium required", "PREMIUM_REQUIRED"),
            MusicFailure.PREMIUM,
        ),
        (
            _error(404, "Player command failed: No active device found", "NO_ACTIVE_DEVICE"),
            MusicFailure.NO_SPEAKER,
        ),
        (httpx.Response(429, headers={"Retry-After": "30"}), MusicFailure.UNREACHABLE),
        (_error(502, "Bad gateway"), MusicFailure.UNREACHABLE),
        (httpx.ReadTimeout("3 s"), MusicFailure.UNREACHABLE),
        (httpx.ConnectError("no route"), MusicFailure.UNREACHABLE),
    ],
    ids=["premium", "no device", "rate limited", "502", "timeout", "offline"],
)
def test_spotifys_failures_say_what_they_mean_for_the_person(
    home: Home, answer: httpx.Response | httpx.HTTPError, failure: MusicFailure
) -> None:
    home.fake.failing["PUT /me/player/volume"] = answer
    assert home.fails(lambda spotify: spotify.volume("mac", VolumeChange(level=30))) is failure


def test_linking_logs_in_with_pkce_and_lists_the_speakers(tmp_path: Path) -> None:
    fake, store = FakeWebApi(), Store(tmp_path / "linked.json")
    setup = FakeSetup(answers=[{"client_id": "c1"}, {"code": "c0de"}])

    def http() -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(fake.handle))

    done = run(lambda: link(setup, store=store, http=http, now=lambda: NOW))
    assert done.text == "Linked Ilia's Spotify until 2027-06-20. Speakers on now"
    assert done.table == (("MBP-ILIA", "computer"), ("iPhone", "smartphone"))
    [form, login] = setup.steps
    assert isinstance(form, SetupForm)
    assert form.values[0].value == "http://127.0.0.1:8765/setup/callback"
    assert isinstance(login, SetupWait)
    assert (login.text, login.within) == ("Log in to Spotify and allow Felix", 600)
    query = dict(parse_qsl(urlsplit(login.link or "").query))
    assert query["redirect_uri"] == "http://127.0.0.1:8765/setup/callback"
    assert query["scope"].split() == [
        "user-read-playback-state",
        "user-modify-playback-state",
        "user-read-currently-playing",
        "user-library-read",
    ]
    digest = hashlib.sha256(fake.verifier.encode()).digest()
    assert query["code_challenge"] == base64.urlsafe_b64encode(digest).decode().rstrip("=")
    assert status(store=store) == "Ilia until 2027-06-20"
    assert (tmp_path / "linked.json").stat().st_mode & 0o077 == 0


@pytest.mark.parametrize(
    ("came_back", "why"),
    [
        ({"error": "access_denied"}, "Spotify didn't let Felix in: access_denied"),
        ({"code": "stale"}, "Spotify refused the login: invalid_grant: Invalid authorization code"),
    ],
)
def test_a_refused_login_says_why(tmp_path: Path, came_back: dict[str, str], why: str) -> None:
    fake = FakeWebApi()
    setup = FakeSetup(answers=[{"client_id": "c1"}, came_back])

    def http() -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(fake.handle))

    with pytest.raises(SetupError, match=why):
        run(lambda: link(setup, store=Store(tmp_path / "linked.json"), http=http))


def test_unlinked_has_no_status(tmp_path: Path) -> None:
    assert status(store=Store(tmp_path / "linked.json")) is None


@pytest.mark.parametrize(
    ("logged_in", "lapses"),
    [
        (datetime(2026, 8, 31, tzinfo=UTC), date(2027, 2, 28)),
        (datetime(2026, 5, 2, tzinfo=UTC), date(2026, 11, 2)),
    ],
)
def test_a_login_lapses_6_months_on(tmp_path: Path, logged_in: datetime, lapses: date) -> None:
    assert linked(Store(tmp_path / "linked.json"), logged_in_at=logged_in).lapses_on == lapses


def test_the_plugin_provides_a_music_service_that_starts_unlinked() -> None:
    service = plugin.providers[MusicService].create(SpotifyConfig())
    assert isinstance(service, MusicService)
