import json
import re
import threading
from datetime import UTC, datetime
from pathlib import Path

import pytest

from felix_hub.adapters.state_files import BROWSERS, INVITES, NODES, PAIRINGS, StateFiles
from felix_hub.application.access import JoinedNode, PairedBrowser
from felix_runtime.state import StateError

AT = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)


def test_without_files_nobody_joined_and_nobody_is_invited(state: Path) -> None:
    records = StateFiles(state).read()
    assert (records.nodes, records.invites, records.browsers, records.pairings) == ({},) * 4


def test_a_change_is_kept_where_only_the_hubs_user_reads_it(state: Path) -> None:
    files = StateFiles(state)
    with files.change() as records:
        records.nodes["kitchen"] = JoinedNode("ab" * 32, joined=AT)
        records.invites["cd" * 32] = AT
        records.browsers[1] = PairedBrowser("Safari on macOS", "ef" * 32, paired=AT, seen=AT)
        records.pairings["01" * 32] = AT
    kept = files.read()
    assert kept.nodes == {"kitchen": JoinedNode("ab" * 32, joined=AT)}
    assert kept.invites == {"cd" * 32: AT}
    assert kept.browsers == {1: PairedBrowser("Safari on macOS", "ef" * 32, paired=AT, seen=AT)}
    assert kept.pairings == {"01" * 32: AT}
    assert json.loads((state / NODES).read_text())["kitchen"]["token_sha256"] == "ab" * 32
    files_kept = (NODES, INVITES, BROWSERS, PAIRINGS)
    assert {(state / name).stat().st_mode & 0o777 for name in files_kept} == {0o600}
    assert state.stat().st_mode & 0o777 == 0o700


def test_a_change_that_fails_keeps_nothing(state: Path) -> None:
    files = StateFiles(state)

    def failing() -> None:
        with files.change() as records:
            records.invites["cd" * 32] = AT
            raise RuntimeError

    with pytest.raises(RuntimeError):
        failing()
    assert files.read().invites == {}


def test_changes_wait_for_each_other(state: Path) -> None:
    files = StateFiles(state)
    inside, release = threading.Event(), threading.Event()

    def first() -> None:
        with files.change() as records:
            inside.set()
            release.wait(5)
            records.invites["first"] = AT

    def second() -> None:
        with files.change() as records:
            records.invites["second"] = AT

    threads = [threading.Thread(target=first), threading.Thread(target=second)]
    threads[0].start()
    inside.wait(5)
    threads[1].start()
    threads[1].join(0.1)
    assert threads[1].is_alive()
    release.set()
    for thread in threads:
        thread.join(5)
    assert set(files.read().invites) == {"first", "second"}


def test_a_broken_file_is_named(state: Path) -> None:
    state.mkdir(parents=True)
    (state / NODES).write_text('{"kitchen": {"joined": "yesterday"}}')
    why = f"{state / NODES}: kitchen: token_sha256: field required"
    with pytest.raises(StateError, match=f"^{re.escape(why)}$"):
        StateFiles(state).read()


def test_a_directory_it_cant_write_is_named(tmp_path: Path) -> None:
    (tmp_path / "file").touch()
    files = StateFiles(tmp_path / "file" / "felix")
    with pytest.raises(StateError, match="file/felix: Not a directory"), files.change():
        pass
