import pytest
from websockets.datastructures import Headers

from felix_hub.adapters.browser_cookie import browser_name, cookie_token, same_origin, set_cookie

SAFARI_MAC = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko)"
    " Version/19.1 Safari/605.1.15"
)
CHROME_ANDROID = (
    "Mozilla/5.0 (Linux; Android 16) AppleWebKit/537.36 (KHTML, like Gecko)"
    " Chrome/146.0.0.0 Mobile Safari/537.36"
)
EDGE_WINDOWS = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko)"
    " Chrome/146.0.0.0 Safari/537.36 Edg/146.0.0.0"
)
SAFARI_IPHONE = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 19_1 like Mac OS X) AppleWebKit/605.1.15"
    " (KHTML, like Gecko) Version/19.1 Mobile/15E148 Safari/604.1"
)
FIREFOX_LINUX = "Mozilla/5.0 (X11; Linux x86_64; rv:146.0) Gecko/20100101 Firefox/146.0"


@pytest.mark.parametrize(
    ("agent", "name"),
    [
        (SAFARI_MAC, "Safari on macOS"),
        (CHROME_ANDROID, "Chrome on Android"),
        (EDGE_WINDOWS, "Edge on Windows"),
        (SAFARI_IPHONE, "Safari on iOS"),
        (FIREFOX_LINUX, "Firefox on Linux"),
        ("curl/8.12", "A browser"),
        ("", "A browser"),
    ],
)
def test_a_browser_is_named_by_its_user_agent(agent: str, name: str) -> None:
    assert browser_name(agent) == name


def test_over_https_the_cookie_is_a_host_only_secure_one() -> None:
    cookie = set_cookie("t0ken", Headers({"X-Forwarded-Proto": "https"}))
    assert cookie.startswith("__Host-felix=t0ken; Path=/;")
    assert cookie.endswith("; HttpOnly; SameSite=Strict; Secure")


def test_over_http_at_home_it_is_a_plain_one() -> None:
    cookie = set_cookie("t0ken", Headers())
    assert cookie.startswith("felix=t0ken; Path=/;")
    assert "Secure" not in cookie
    assert "HttpOnly; SameSite=Strict" in cookie


@pytest.mark.parametrize(
    ("cookie", "token"),
    [
        ("felix=t0ken", "t0ken"),
        ("theme=dark; __Host-felix=s3cure", "s3cure"),
        ("theme=dark", None),
        ('felix="', None),
        ("", None),
    ],
)
def test_the_token_comes_from_either_cookie(cookie: str, token: str | None) -> None:
    assert cookie_token(Headers({"Cookie": cookie} if cookie else {})) == token


@pytest.mark.parametrize(
    ("headers", "same"),
    [
        ({"Origin": "http://127.0.0.1:8765", "Host": "127.0.0.1:8765"}, True),
        ({"Origin": "https://Felix.example.com", "Host": "felix.example.com"}, True),
        ({"Origin": "https://felix.example.com", "X-Forwarded-Host": "felix.example.com"}, True),
        ({"Origin": "https://evil.example.com", "Host": "felix.example.com"}, False),
        ({"Origin": "https://k7.hub.example.com", "Host": "q4.hub.example.com"}, False),
        ({"Host": "felix.example.com"}, False),
        ({"Origin": "null", "Host": "felix.example.com"}, False),
    ],
)
def test_only_the_hubs_own_page_opens_the_socket(headers: dict[str, str], same: bool) -> None:
    assert same_origin(Headers(headers)) is same
