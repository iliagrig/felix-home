"""The dashboard's page, as Vite built it into this package, served on the hub's port.

See docs/architecture/dashboard.md.
"""

import gzip
import mimetypes
from dataclasses import dataclass
from email.utils import formatdate
from http import HTTPStatus
from importlib.resources import files
from importlib.resources.abc import Traversable
from typing import Final

from websockets.datastructures import Headers
from websockets.http11 import Response

INDEX: Final = "index.html"
HASHED: Final = "assets/"
"""Vite names each file here by its content's hash: a change is a new name."""
SMALLEST_TO_ZIP: Final = 1024
TYPES: Final = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
    ".json": "application/json",
}
NOT_BUILT: Final = (
    "<!doctype html><meta charset=utf-8><title>Felix</title>"
    "<p>The dashboard isn't built: in the repo, run <code>uv run poe web</code>, then restart"
    " the hub.</p>"
)


@dataclass(frozen=True)
class _File:
    body: bytes
    zipped: bytes | None
    type: str


class DashboardFiles:
    """Every file read once, at start: a request never touches the disk, so no path escapes."""

    def __init__(self, root: Traversable | None = None) -> None:
        root = root or files("felix_hub") / "dashboard"
        self._files = dict(_read(root)) if root.is_dir() else {}
        if INDEX not in self._files:
            self._files[INDEX] = _file(INDEX, NOT_BUILT.encode())

    def response(self, path: str, headers: Headers) -> Response:
        """The file at `path`, `/` being the page itself; 404 for anything else."""
        name = path.removeprefix("/") or INDEX
        found = self._files.get(name)
        if found is None:
            return respond(HTTPStatus.NOT_FOUND, b"Not found.\n", "text/plain; charset=utf-8")
        zipped = found.zipped if "gzip" in headers.get("Accept-Encoding", "") else None
        response = respond(HTTPStatus.OK, zipped or found.body, found.type)
        if zipped:
            response.headers["Content-Encoding"] = "gzip"
            response.headers["Vary"] = "Accept-Encoding"
        if name.startswith(HASHED):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            response.headers["Cache-Control"] = "no-cache"
        if name == INDEX:
            response.headers["Content-Security-Policy"] = _policy(headers.get("Host", ""))
        return response


def respond(status: HTTPStatus, body: bytes, content_type: str) -> Response:
    """A plain HTTP answer, closing the connection as websockets' own do."""
    return Response(
        status.value,
        status.phrase,
        Headers(
            [
                ("Date", formatdate(usegmt=True)),
                ("Connection", "close"),
                ("Content-Length", str(len(body))),
                ("Content-Type", content_type),
                ("X-Content-Type-Options", "nosniff"),
                ("Referrer-Policy", "no-referrer"),
            ]
        ),
        body,
    )


def _policy(host: str) -> str:
    # 'self' covers ws: and wss: in today's browsers; naming them keeps older ones working.
    sockets = f" ws://{host} wss://{host}" if host else ""
    return (
        "default-src 'self'; img-src 'self' data:; "
        f"connect-src 'self'{sockets}; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
    )


def _read(root: Traversable, prefix: str = "") -> list[tuple[str, _File]]:
    found: list[tuple[str, _File]] = []
    for entry in root.iterdir():
        name = prefix + entry.name
        if entry.is_dir():
            found += _read(entry, f"{name}/")
        else:
            found.append((name, _file(name, entry.read_bytes())))
    return found


def _file(name: str, body: bytes) -> _File:
    suffix = name[name.rfind(".") :] if "." in name else ""
    kind = TYPES.get(suffix) or mimetypes.guess_type(name)[0] or "application/octet-stream"
    compressible = kind.startswith(("text/", "image/svg", "application/json"))
    zipped = gzip.compress(body, mtime=0) if compressible and len(body) >= SMALLEST_TO_ZIP else None
    return _File(body, zipped, kind)
