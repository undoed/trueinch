"""Remembers what things looked like before the last apply, for `trueinch undo`."""

from __future__ import annotations

import json
import os
import sys

from .model import Monitor


def _dir() -> str:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return os.path.join(base, "trueinch")


def path() -> str:
    return os.path.join(_dir(), "before.json")


def save(monitors: list[Monitor]) -> None:
    os.makedirs(_dir(), exist_ok=True)
    tmp = path() + ".tmp"
    with open(tmp, "w") as f:
        json.dump([m.to_dict() for m in monitors], f, indent=2)
    os.replace(tmp, path())


def load() -> list[Monitor] | None:
    try:
        with open(path()) as f:
            return [Monitor.from_dict(d) for d in json.load(f)]
    except (OSError, ValueError, TypeError):
        return None
