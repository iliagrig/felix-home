"""Spotify's setup flow: links the home's own Spotify app to its account, by a PKCE login in
the browser. See docs/architecture/music.md#spotify."""

import base64
import hashlib
import secrets
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Final
from urllib.parse import urlencode

import httpx

from felix_music_spotify.web_api import (
    LINKED,
    Store,
    TokenRefusedError,
    Tokens,
    WebApi,
    client,
    token,
)
from felix_sdk import MusicError, Setup, SetupDone, SetupError, SetupField, SetupValue, state_dir

AUTHORIZE: Final = "https://accounts.spotify.com/authorize"
DASHBOARD: Final = "https://developer.spotify.com/dashboard"
SCOPES: Final = " ".join(
    (
        "user-read-playback-state",
        "user-modify-playback-state",
        "user-read-currently-playing",
        "user-library-read",  # the liked songs, when there's nothing to resume
    )
)
CLIENT_ID: Final = SetupField(
    name="client_id", label="Client ID", hint="your app's Basic Information in the dashboard"
)
LOGIN_WITHIN: Final = 600.0


async def link(
    setup: Setup,
    *,
    store: Store | None = None,
    http: Callable[[], httpx.AsyncClient] = client,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> SetupDone:
    store = store or _store()
    client_id = (
        await setup.form(
            CLIENT_ID,
            text="Register an app for Felix: Create app, Web API, this redirect URI. "
            "Its owner needs Premium.",
            values=(SetupValue(label="Redirect URI", value=setup.redirect_uri),),
            link=DASHBOARD,
        )
    )["client_id"]
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    authorize = f"{AUTHORIZE}?" + urlencode(
        {
            "client_id": client_id,
            "response_type": "code",
            "redirect_uri": setup.redirect_uri,
            "code_challenge_method": "S256",
            "code_challenge": challenge.decode().rstrip("="),
            "scope": SCOPES,
        }
    )
    query = await setup.login(
        authorize, text="Log in to Spotify and allow Felix", within=LOGIN_WITHIN
    )
    if "code" not in query:
        raise SetupError(f"Spotify didn't let Felix in: {query.get('error', 'no code came back')}")
    form = {
        "grant_type": "authorization_code",
        "code": query["code"],
        "redirect_uri": setup.redirect_uri,
        "client_id": client_id,
        "code_verifier": verifier,
    }
    async with http() as session:
        try:
            answer = await token(session, form)
        except TokenRefusedError as refused:
            raise SetupError(f"Spotify refused the login: {refused}") from None
        except MusicError as error:
            raise SetupError(f"Spotify didn't answer: {error}") from None
        logged_in = now()
        tokens = Tokens(
            client_id=client_id,
            access_token=answer["access_token"],
            refresh_token=answer["refresh_token"],
            expires_at=logged_in + timedelta(seconds=answer["expires_in"]),
            logged_in_at=logged_in,
            account="",
        )
        store.write(tokens)
        api = WebApi(store, session, now=now)
        try:
            me = await api.call("GET", "/me")
            devices = (await api.call("GET", "/me/player/devices")).get("devices", [])
        except MusicError as error:
            raise SetupError(f"Linked, but Spotify didn't show the account: {error}") from None
    account = me.get("display_name") or me.get("id") or "the account"
    linked = tokens.model_copy(update={"account": account})
    store.write(linked)
    until = f"Linked {account}'s Spotify until {linked.lapses_on.isoformat()}"
    if not devices:
        return SetupDone(text=f"{until}. No speaker is on now: open Spotify on one")
    rows = tuple((device["name"], device.get("type", "").lower()) for device in devices)
    return SetupDone(text=f"{until}. Speakers on now", table=rows)


def status(*, store: Store | None = None) -> str | None:
    tokens = (store or _store()).read()
    if tokens is None:
        return None
    if tokens.lapsed:
        return f"{tokens.account}: the login lapsed, link again"
    return f"{tokens.account} until {tokens.lapses_on.isoformat()}"


def _store() -> Store:
    return Store(state_dir("spotify") / LINKED)
