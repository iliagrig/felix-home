"""The hub's settings: its own tables, then every plugin's. See docs/architecture/config.md."""

import socket
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import tzinfo
from ipaddress import ip_address
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, ValidationInfo, field_validator

from felix_runtime import config
from felix_runtime.setup import callback_of
from felix_sdk import Plugin


class HubConfig(BaseModel, extra="forbid", frozen=True):
    language: str = Field(
        default="en",
        pattern=r"^[a-z]{2,3}$",
        description="The language of a turn whose language is unknown",
    )
    timezone: str | None = Field(
        default=None,
        description="Home time zone, an IANA name like Europe/Vienna; default: the system's",
    )

    @field_validator("language")
    @classmethod
    def _has_pack(cls, language: str, info: ValidationInfo) -> str:
        languages: Collection[str] | None = (info.context or {}).get("languages")
        if languages is not None and language not in languages:
            known = ", ".join(sorted(languages))
            raise ValueError(f"no language pack for {language!r}; there are {known}")
        return language

    @field_validator("timezone")
    @classmethod
    def _known(cls, timezone: str | None) -> str | None:
        if timezone is not None:
            try:
                ZoneInfo(timezone)
            except (ZoneInfoNotFoundError, ValueError) as error:
                raise ValueError(f"unknown time zone {timezone!r}") from error
        return timezone

    listen: str = Field(
        default="127.0.0.1:8765",
        description="host:port where nodes connect; every node shows its token",
    )

    @field_validator("listen")
    @classmethod
    def _address(cls, listen: str) -> str:
        _, port = address(listen)
        if not 0 < port < 2**16:
            raise ValueError(f"no port {port}")
        return listen

    url: str | None = Field(
        default=None,
        pattern=r"^wss?://\S+$",
        description="The URL nodes join, such as a proxy's: wss://felix.example.com;"
        " default: from listen",
    )

    @property
    def reachable_at(self) -> str:
        """The URL `felix invite` tells nodes."""
        if self.url:
            return self.url
        host, port = address(self.listen)
        if _anywhere(host):
            host = socket.gethostname()
        return f"ws://[{host}]:{port}" if ":" in host else f"ws://{host}:{port}"

    @property
    def redirect_uri(self) -> str:
        """Where a login in the browser comes back to: through `url`, else on this machine."""
        return callback_of(self._through)

    @property
    def page(self) -> str:
        """Where the dashboard opens: through `url`, else on this machine."""
        parts = urlsplit(self._through)
        return urlunsplit(("https" if parts.scheme == "wss" else "http", parts.netloc, "/", "", ""))

    @property
    def _through(self) -> str:
        """The URL a browser reaches the hub at, as nodes do: `url`, else loopback."""
        if self.url:
            return self.url
        _, port = address(self.listen)
        return f"ws://127.0.0.1:{port}"

    @property
    def zone(self) -> tzinfo | None:
        """None means the system's zone, looked up when it's needed."""
        return ZoneInfo(self.timezone) if self.timezone else None


def _anywhere(host: str) -> bool:
    try:
        return ip_address(host).is_unspecified
    except ValueError:
        return False


def address(listen: str) -> tuple[str, int]:
    """`host:port` or `[ipv6]:port` as host and port."""
    host, colon, port = listen.rpartition(":")
    if not colon or not host or not port.isdigit():
        raise ValueError(f"{listen!r} isn't host:port")
    return host.removeprefix("[").removesuffix("]"), int(port)


class HubTables(BaseModel, extra="forbid", frozen=True):
    """The hub's own tables in its file; `[providers]` and `[plugins]` are every role's."""

    hub: HubConfig = Field(default_factory=HubConfig)


@dataclass(frozen=True, kw_only=True)
class Config(config.Config):
    hub: HubConfig


def load(
    plugins: Sequence[Plugin],
    data: Mapping[str, Any],
    env: Mapping[str, str],
    *,
    languages: Collection[str],
    elsewhere: Collection[str] = (),
) -> Config:
    """Checks the file's `data` against the schema; secrets come from `env`.

    `languages` are those the hub has a language pack for; `elsewhere` names the installed
    plugins the node runs.
    """
    tables, loaded = config.load(
        plugins,
        data,
        env,
        role="hub",
        tables=HubTables,
        elsewhere=elsewhere,
        context={"languages": languages},
    )
    return Config(
        hub=tables.hub,
        providers=loaded.providers,
        plugins=loaded.plugins,
        off=loaded.off,
    )


def json_schema(plugins: Sequence[Plugin]) -> dict[str, Any]:
    """The schema of the hub's file, for editors."""
    return config.json_schema(plugins, HubTables)
