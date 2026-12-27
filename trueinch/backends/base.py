from __future__ import annotations

import glob
import math
import os
import shutil
import subprocess

from .. import edid
from ..model import Monitor


class Unsupported(RuntimeError):
    pass


class Backend:
    name = "?"
    space = "logical"
    primary_at_origin = False
    can_apply = True
    export_formats: tuple[str, ...] = ()

    @staticmethod
    def detect() -> bool:
        return False

    def monitors(self) -> list[Monitor]:
        raise NotImplementedError

    def snap(self, m: Monitor, scale: float) -> float:
        return snap_divisor(m, scale)

    def apply(self, plan) -> None:
        raise Unsupported(f"{self.name} can't apply settings yet, use `trueinch export`")

    def export(self, plan, fmt: str | None = None) -> str:
        raise Unsupported(f"nothing to export for {self.name}")

    def notes(self, plan) -> list[str]:
        """Things to say after a successful apply."""
        return []


def run(*cmd: str, check: bool = True) -> str:
    res = subprocess.run(cmd, capture_output=True, text=True)
    if check and res.returncode != 0:
        raise RuntimeError(f"{cmd[0]} failed: {(res.stderr or res.stdout).strip()}")
    return res.stdout


def have(cmd: str) -> bool:
    return shutil.which(cmd) is not None


def snap_divisor(m: Monitor, scale: float, lo: float = 0.5, hi: float = 4.0) -> float:
    """Closest scale that is a multiple of 1/120 and leaves a whole-pixel logical size.

    Wayland's fractional-scale protocol speaks in 120ths, and Hyprland refuses
    scales where width/scale isn't an integer. Other compositors don't care,
    but whole pixels never hurt anyone.
    """
    w, h = m.width, m.height
    g = math.gcd(w, h) * 120
    best = None
    for k in range(int(lo * 120), int(hi * 120) + 1):
        if g % k:
            continue
        s = k / 120
        if best is None or abs(s - scale) < abs(best - scale):
            best = s
    return best if best is not None else round(scale * 120) / 120


def snap_steps(scale: float, steps) -> float:
    return min(steps, key=lambda s: abs(s - scale))


def fmt_scale(s: float) -> str:
    return f"{s:.6f}".rstrip("0").rstrip(".")


def fmt_hz(hz: float) -> str:
    return f"{hz:.3f}".rstrip("0").rstrip(".")


# The kernel hands out EDIDs per connector. Wayland compositors use the same
# connector names, so this is how anything that doesn't report a physical
# size gets one.

def drm_edids() -> dict[str, dict]:
    found = {}
    for path in sorted(glob.glob("/sys/class/drm/card*-*/edid")):
        try:
            with open(path, "rb") as f:
                info = edid.parse(f.read())
        except OSError:
            continue
        if info:
            connector = os.path.basename(os.path.dirname(path)).split("-", 1)[1]
            found[connector] = info
    return found


def fill_sizes(monitors: list[Monitor]) -> None:
    missing = [m for m in monitors if not m.known_size]
    if not missing:
        return
    edids = drm_edids()
    for m in missing:
        info = edids.get(m.name)
        if info and info["width_mm"]:
            m.width_mm, m.height_mm = info["width_mm"], info["height_mm"]
