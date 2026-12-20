import gzip
from pathlib import Path

import pytest
from websockets.datastructures import Headers

from felix_hub.adapters.dashboard_files import NOT_BUILT, DashboardFiles

PAGE = b"<!doctype html><title>Felix</title>" + b"<p>page</p>" * 200
SCRIPT = b"console.log('felix')"


@pytest.fixture
def built(tmp_path: Path) -> Path:
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_bytes(PAGE)
    (tmp_path / "assets" / "index-B1x.js").write_bytes(SCRIPT)
    (tmp_path / "favicon.svg").write_bytes(b"<svg/>")
    return tmp_path


def get(files: DashboardFiles, path: str, **headers: str) -> tuple[int, Headers, bytes]:
    response = files.response(path, Headers({"Host": "felix.example.com", **headers}))
    return response.status_code, response.headers, bytes(response.body)


def test_the_root_is_the_page_never_cached_and_kept_to_itself(built: Path) -> None:
    status, headers, body = get(DashboardFiles(built), "/")
    assert (status, body) == (200, PAGE)
    assert headers["Content-Type"] == "text/html; charset=utf-8"
    assert headers["Cache-Control"] == "no-cache"
    policy = headers["Content-Security-Policy"]
    assert "default-src 'self'" in policy
    assert "connect-src 'self' ws://felix.example.com wss://felix.example.com" in policy
    assert "frame-ancestors 'none'" in policy
    assert headers["X-Content-Type-Options"] == "nosniff"


def test_hashed_assets_are_cached_for_a_year(built: Path) -> None:
    status, headers, body = get(DashboardFiles(built), "/assets/index-B1x.js")
    assert (status, body) == (200, SCRIPT)
    assert headers["Content-Type"] == "text/javascript; charset=utf-8"
    assert headers["Cache-Control"] == "public, max-age=31536000, immutable"
    assert "Content-Security-Policy" not in headers


def test_text_goes_gzipped_to_a_browser_that_takes_it(built: Path) -> None:
    files = DashboardFiles(built)
    _, headers, body = get(files, "/", **{"Accept-Encoding": "gzip, br"})
    assert headers["Content-Encoding"] == "gzip"
    assert headers["Content-Length"] == str(len(body))
    assert gzip.decompress(body) == PAGE
    _, headers, body = get(files, "/")
    assert "Content-Encoding" not in headers
    assert body == PAGE


@pytest.mark.parametrize("path", ["/nope", "/../pyproject.toml", "/assets/", "/index.html/x"])
def test_anything_else_is_not_found(built: Path, path: str) -> None:
    assert get(DashboardFiles(built), path)[0] == 404


def test_an_unbuilt_dashboard_says_how_to_build_it(tmp_path: Path) -> None:
    status, _, body = get(DashboardFiles(tmp_path / "dashboard"), "/")
    assert (status, body) == (200, NOT_BUILT.encode())
