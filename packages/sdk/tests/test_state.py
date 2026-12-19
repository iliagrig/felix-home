from pathlib import Path

import pytest

from felix_sdk import state_dir


def test_a_plugins_state_is_under_xdg_state_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    assert state_dir("tuya") == tmp_path / "felix" / "tuya"


def test_a_plugins_state_is_named_as_plugins_are() -> None:
    with pytest.raises(ValueError, match="snake_case"):
        state_dir("../hub")
