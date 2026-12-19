"""What a role and its plugins keep across restarts, such as keys from linking an account."""

import os
import re
from pathlib import Path


def state_home() -> Path:
    """`$XDG_STATE_HOME/felix`, `~/.local/state/felix` by default."""
    home = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state"
    return Path(home) / "felix"


def state_dir(plugin: str) -> Path:
    """Where `plugin` keeps its files: `state_home() / plugin`. Create it with mode 0o700, so
    only this user reads it."""
    if not re.fullmatch(r"[a-z][a-z0-9_]*", plugin):
        raise ValueError(f"plugin name {plugin!r} must be lowercase snake_case")
    return state_home() / plugin
