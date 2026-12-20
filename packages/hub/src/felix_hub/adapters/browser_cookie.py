"""How a paired browser proves itself: an HttpOnly cookie, sent only from the hub's own page.

See docs/architecture/dashboard.md#decisions.
"""

import re
from datetime import timedelta
from http.cookies import CookieError, SimpleCookie
from typing import Final
from urllib.parse import urlsplit

from websockets.datastructures import Headers

COOKIE: Final = "felix"
SECURE_COOKIE: Final = "__Host-felix"
"""Over https: a browser lets no other host, such as a neighbour's hub, set or replace it."""
KEPT_FOR: Final = timedelta(days=365)

_OSES: Final = (
    ("iPhone", "iOS"),
    ("iPad", "iPadOS"),
    ("Android", "Android"),
    ("CrOS", "ChromeOS"),
    ("Mac OS X", "macOS"),
    ("Windows", "Windows"),
    ("Linux", "Linux"),
)
_BROWSERS: Final = (
    ("Edg", "Edge"),
    ("OPR", "Opera"),
    ("Firefox", "Firefox"),
    ("FxiOS", "Firefox"),
    ("CriOS", "Chrome"),
    ("Chrome", "Chrome"),
    ("Safari", "Safari"),
)


def secure(headers: Headers) -> bool:
    """The browser reached the hub over https: through a proxy that says so."""
    return headers.get("X-Forwarded-Proto", "").lower() == "https"


def set_cookie(token: str, headers: Headers) -> str:
    """The Set-Cookie value that keeps `token` in the browser behind `headers`."""
    name = SECURE_COOKIE if secure(headers) else COOKIE
    flags = "; Secure" if secure(headers) else ""
    age = int(KEPT_FOR.total_seconds())
    return f"{name}={token}; Path=/; Max-Age={age}; HttpOnly; SameSite=Strict{flags}"


def cookie_token(headers: Headers) -> str | None:
    """The token a paired browser's cookie holds, if it sent one."""
    jar = SimpleCookie()
    try:
        jar.load("; ".join(headers.get_all("Cookie")))
    except CookieError:
        return None
    for name in (SECURE_COOKIE, COOKIE):
        if name in jar and jar[name].value:
            return jar[name].value
    return None


def same_origin(headers: Headers) -> bool:
    """The page that opens the socket is the hub's own: another site's page sends its own
    `Origin`, and hubs under one domain are one site to SameSite."""
    origin = urlsplit(headers.get("Origin", "")).netloc.lower()
    host = (headers.get("X-Forwarded-Host") or headers.get("Host", "")).lower()
    return bool(origin) and origin == host


def browser_name(user_agent: str) -> str:
    """«Safari on macOS», from a User-Agent; «A browser» when it names neither."""
    found = (
        next((name for mark, name in _BROWSERS if re.search(rf"\b{mark}/", user_agent)), None),
        next((name for mark, name in _OSES if mark in user_agent), None),
    )
    match found:
        case (str(browser), str(os)):
            return f"{browser} on {os}"
        case (str(browser), None):
            return browser
        case (None, str(os)):
            return f"A browser on {os}"
        case _:
            return "A browser"
