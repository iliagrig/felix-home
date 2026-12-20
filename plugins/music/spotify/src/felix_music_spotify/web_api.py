"""Spotify's Web API for the linked account: its tokens, kept and renewed, and its failures as
`MusicFailure`s. See docs/architecture/music.md#spotify."""

import asyncio
import calendar
import logging
import os
import tempfile
from collections.abc import Callable, Mapping
from contextlib import suppress
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Final

import httpx
from pydantic import AwareDatetime, BaseModel, Field, ValidationError

from felix_sdk import MusicError, MusicFailure

log = logging.getLogger(__name__)

API: Final = "https://api.spotify.com/v1"
TOKEN_URL: Final = "https://accounts.spotify.com/api/token"  # noqa: S105 - an address
LINKED: Final = "linked.json"
"""In `state_dir("spotify")`."""
TIMEOUT: Final = 3.0
"""Seconds a call may take: past them, Spotify is unreachable."""
RENEW_BEFORE: Final = timedelta(minutes=1)
"""Of the access token's end: a call doesn't start with a token about to lapse."""
LOGIN_LASTS_MONTHS: Final = 6
"""Spotify's refresh tokens lapse 6 months after the login, renewed or not."""


class Tokens(BaseModel, frozen=True):
    client_id: str
    access_token: str = Field(repr=False)
    refresh_token: str = Field(repr=False)
    expires_at: AwareDatetime
    """Of the access token."""
    logged_in_at: AwareDatetime
    account: str
    """The account's name, as Spotify shows it."""
    lapsed: bool = False
    """Spotify refused the refresh token: only a new login helps."""

    @property
    def lapses_on(self) -> date:
        return _months_later(self.logged_in_at.astimezone(UTC).date(), LOGIN_LASTS_MONTHS)


class Store:
    """The tokens' file, readable by the hub's user only."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def read(self) -> Tokens | None:
        """None: not linked, or the file is broken."""
        try:
            return Tokens.model_validate_json(self.path.read_bytes())
        except FileNotFoundError:
            return None
        except ValidationError:
            log.warning("spotify: %s is broken: link again with felix setup spotify", self.path)
            return None

    def write(self, tokens: Tokens) -> None:
        """Whole or not at all, so a reader never sees half a token."""
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(dir=self.path.parent, prefix=f".{self.path.name}.")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                file.write(tokens.model_dump_json(indent=2) + "\n")
            Path(temporary).replace(self.path)
        except BaseException:
            with suppress(FileNotFoundError):
                Path(temporary).unlink()
            raise


def client(transport: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=TIMEOUT, transport=transport)


async def token(http: httpx.AsyncClient, form: Mapping[str, str]) -> dict[str, Any]:
    """From Spotify's accounts service. Raises `TokenRefusedError` with its error code; a
    `MusicError` if it doesn't answer."""
    try:
        response = await http.post(TOKEN_URL, data=dict(form))
    except httpx.HTTPError as error:
        raise MusicError(MusicFailure.UNREACHABLE, f"accounts: {error!r}") from None
    if response.is_success:
        answer: dict[str, Any] = response.json()
        return answer
    try:
        refused = response.json()
    except ValueError:
        refused = {}
    raise TokenRefusedError(
        str(refused.get("error", response.status_code)), str(refused.get("error_description", ""))
    )


class TokenRefusedError(Exception):
    def __init__(self, error: str, description: str) -> None:
        super().__init__(f"{error}: {description}" if description else error)
        self.error = error


class WebApi:
    """Calls the Web API as the linked account. Each call reads the store, so a new login counts
    at once; a lapsed access token is renewed first, and once more on a 401."""

    def __init__(
        self,
        store: Store,
        http: httpx.AsyncClient,
        *,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._store = store
        self._http = http
        self._now = now
        self._renewing = asyncio.Lock()

    async def call(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, str | int] | None = None,
        json: Mapping[str, Any] | None = None,
    ) -> Any:
        """A GET's JSON, None for an empty one; a command's None. Raises `MusicError`."""
        tokens = await self._tokens()
        response = await self._send(method, path, tokens, params, json)
        if response.status_code == httpx.codes.UNAUTHORIZED:
            tokens = await self._renew(tokens)
            response = await self._send(method, path, tokens, params, json)
        if response.is_success:
            # A command's body isn't always JSON, even when it worked: its status says it all.
            return response.json() if method == "GET" and response.content else None
        raise _failure(method, path, response)

    async def _send(
        self,
        method: str,
        path: str,
        tokens: Tokens,
        params: Mapping[str, str | int] | None,
        json: Mapping[str, Any] | None,
    ) -> httpx.Response:
        headers = {"Authorization": f"Bearer {tokens.access_token}"}
        try:
            return await self._http.request(
                method, API + path, params=params, json=json, headers=headers
            )
        except httpx.HTTPError as error:
            raise MusicError(MusicFailure.UNREACHABLE, f"{method} {path}: {error!r}") from None

    async def _tokens(self) -> Tokens:
        tokens = self._store.read()
        if tokens is None:
            raise MusicError(MusicFailure.NOT_LINKED, "not linked: felix setup spotify")
        if tokens.lapsed:
            raise MusicError(MusicFailure.RELINK, "the login lapsed: felix setup spotify")
        if tokens.expires_at - RENEW_BEFORE <= self._now():
            return await self._renew(tokens)
        return tokens

    async def _renew(self, stale: Tokens) -> Tokens:
        async with self._renewing:
            now = self._store.read()
            if now is not None and now.access_token != stale.access_token:
                return now  # renewed meanwhile, or linked anew
            form = {
                "grant_type": "refresh_token",
                "refresh_token": stale.refresh_token,
                "client_id": stale.client_id,
            }
            try:
                answer = await token(self._http, form)
            except TokenRefusedError as refused:
                if refused.error == "invalid_grant":
                    self._store.write(stale.model_copy(update={"lapsed": True}))
                    raise MusicError(MusicFailure.RELINK, str(refused)) from None
                raise MusicError(MusicFailure.UNREACHABLE, f"renewing: {refused}") from None
            renewed = stale.model_copy(
                update={
                    "access_token": answer["access_token"],
                    "refresh_token": answer.get("refresh_token", stale.refresh_token),
                    "expires_at": self._now() + timedelta(seconds=answer["expires_in"]),
                }
            )
            self._store.write(renewed)
            return renewed


def _failure(method: str, path: str, response: httpx.Response) -> MusicError:
    """Spotify's status and reason in the log; what it means for the person in the failure."""
    try:
        error = response.json().get("error", {})
    except ValueError:
        error = {}
    reason = error.get("reason", "") if isinstance(error, dict) else ""
    message = error.get("message", "") if isinstance(error, dict) else str(error)
    why = f"{method} {path}: {response.status_code} {reason} {message}".strip()
    match response.status_code, reason:
        case httpx.codes.UNAUTHORIZED, _:
            failure = MusicFailure.RELINK
        case httpx.codes.FORBIDDEN, "PREMIUM_REQUIRED":
            failure = MusicFailure.PREMIUM
        case httpx.codes.NOT_FOUND, _:
            failure = MusicFailure.NO_SPEAKER  # no active device, or the one named is gone
        case httpx.codes.TOO_MANY_REQUESTS, _:
            why += f", retry after {response.headers.get('Retry-After', '?')} s"
            failure = MusicFailure.UNREACHABLE
        case _:
            failure = MusicFailure.UNREACHABLE
    return SpotifyError(failure, why, response.status_code, reason)


class SpotifyError(MusicError):
    """A failure Spotify answered with: its status and reason, for whoever can tell them apart."""

    def __init__(self, failure: MusicFailure, why: str, status: int, reason: str) -> None:
        super().__init__(failure, why)
        self.status = status
        self.reason = reason


def _months_later(day: date, months: int) -> date:
    """The same day `months` on, or the month's last."""
    month = day.month - 1 + months
    year, month = day.year + month // 12, month % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))
