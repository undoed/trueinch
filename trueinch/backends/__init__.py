from __future__ import annotations

import json
import os

from ..model import Monitor
from .base import Backend, Unsupported
from .hyprland import Hyprland
from .kde import KDE
from .sway import Sway
from .windows import Windows
from .x11 import X11

ALL = [Windows, Hyprland, Sway, KDE, X11]

# The most common way people end up here: a 4K 27" next to an old 1080p 24".
DEMOS = {
    "desk": [
        Monitor("DP-1", "LG 27UL850", 3840, 2160, 60.0, 0, 0, 1.5, 597, 336),
        Monitor("HDMI-A-1", "Dell P2419H", 1920, 1080, 60.0, 2560, 0, 1.0, 527, 296),
    ],
    "laptop": [
        Monitor("eDP-1", "Framework 13", 2880, 1920, 120.0, 0, 0, 2.0, 285, 190),
        Monitor("DP-2", "Dell U2723QE", 3840, 2160, 60.0, 1440, 0, 1.5, 597, 336),
    ],
    "three": [
        Monitor("DP-2", "AOC 24G2", 1920, 1080, 144.0, 0, 0, 1.0, 527, 296, rotated=True),
        Monitor("DP-1", "Samsung Odyssey G7 32", 2560, 1440, 240.0, 1080, 0, 1.0, 698, 393, primary=True),
        Monitor("HDMI-A-1", "ASUS VG249Q", 1920, 1080, 144.0, 3640, 0, 1.0, 531, 299),
    ],
}


class Fake(Backend):
    """Pretend screens, for --demo, tests and screenshots."""

    name = "demo"

    def __init__(self, monitors: list[Monitor]):
        self._monitors = monitors

    def monitors(self) -> list[Monitor]:
        return [Monitor.from_dict(m.to_dict()) for m in self._monitors]

    def apply(self, plan) -> None:
        for m in self._monitors:
            s = plan.after[m.name]
            m.scale, m.x, m.y = s.scale, s.x, s.y

    def export(self, plan, fmt: str | None = None) -> str:
        return Hyprland().export(plan, fmt or "hyprland-conf")


def demo(name: str = "desk") -> Fake:
    if name not in DEMOS:
        raise SystemExit(f"no demo called {name!r}, there's " + ", ".join(DEMOS))
    return Fake([Monitor.from_dict(m.to_dict()) for m in DEMOS[name]])


def from_file(path: str) -> Fake:
    with open(path) as f:
        return Fake([Monitor.from_dict(d) for d in json.load(f)])


def detect() -> Backend:
    fake = os.environ.get("TRUEINCH_FAKE")
    if fake:
        return from_file(fake)
    for cls in ALL:
        if cls.detect():
            return cls()
    raise Unsupported(
        "couldn't tell what's drawing your screens.\n"
        "trueinch knows Windows, Hyprland, Sway, KDE Plasma (Wayland) and X11.\n"
        "GNOME on Wayland isn't there yet. `trueinch --demo` shows what it does."
    )


__all__ = ["ALL", "Backend", "Unsupported", "detect", "demo", "from_file"]
