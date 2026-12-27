"""X11 has one DPI for the whole screen, so per-monitor scaling is a trick.

Everything is rendered at the biggest scale (via Xft.dpi), and screens that
need less get shown more of the framebuffer with `xrandr --scale`. It's a bit
soft on the downscaled screens. That is X, not us.
"""

from __future__ import annotations

import os
import re

from .. import edid
from ..model import Monitor
from .base import Backend, fmt_hz, have, run, snap_steps

_OUT = re.compile(
    r"^(\S+) connected (primary )?(\d+)x(\d+)\+(-?\d+)\+(-?\d+)\s*(left|right|inverted)?.*?(?:(\d+)mm x (\d+)mm)?$"
)
_MODE = re.compile(r"^\s+(\d+)x(\d+)i?\s+(.*)$")
STEPS = [round(1 + i * 0.05, 2) for i in range(-10, 41)]  # 0.5 .. 3.0


def xft_dpi() -> float:
    try:
        m = re.search(r"Xft\.dpi:\s*([\d.]+)", run("xrdb", "-query", check=False))
        return float(m.group(1)) if m else 96.0
    except FileNotFoundError:
        return 96.0


class X11(Backend):
    name = "x11"
    export_formats = ("xrandr",)

    @staticmethod
    def detect() -> bool:
        return bool(os.environ.get("DISPLAY")) and os.environ.get("XDG_SESSION_TYPE") != "wayland" and have("xrandr")

    def monitors(self) -> list[Monitor]:
        k = xft_dpi() / 96
        out: list[Monitor] = []
        cur = None
        for line in run("xrandr", "--query").splitlines():
            m = _OUT.match(line)
            if m:
                cur = m
                continue
            mm = _MODE.match(line)
            if not (cur and mm and "*" in mm.group(3)):
                continue
            name, primary, fw, fh, x, y, rot, w_mm, h_mm = cur.groups()
            mw, mh = int(mm.group(1)), int(mm.group(2))
            rate = re.search(r"([\d.]+)\*", mm.group(3))
            rotated = rot in ("left", "right")
            fb_w = int(fh if rotated else fw)
            f = fb_w / mw   # framebuffer pixels per device pixel
            w_mm, h_mm = int(w_mm or 0), int(h_mm or 0)
            if (w_mm > h_mm) != (mw > mh):
                w_mm, h_mm = h_mm, w_mm   # some drivers report it rotated
            if not edid.plausible(w_mm, h_mm):
                w_mm = h_mm = 0
            out.append(Monitor(
                name=name, desc=name, width=mw, height=mh,
                refresh=float(rate.group(1)) if rate else 60.0,
                # store everything in "wayland" units so the solver doesn't care
                x=round(int(x) / k), y=round(int(y) / k), scale=round(k / f, 4),
                width_mm=w_mm, height_mm=h_mm, rotated=rotated, primary=bool(primary),
                extra={"rotation": rot or "normal"},
            ))
            cur = None
        return out

    def snap(self, m: Monitor, scale: float) -> float:
        return snap_steps(scale, STEPS)

    def _command(self, plan) -> tuple[list[str], int]:
        k = max(s.scale for s in plan.after.values())
        args = ["xrandr"]
        fb_w = fb_h = 0
        for m in plan.monitors:
            s = plan.after[m.name]
            f = k / s.scale
            x, y = round(s.x * k), round(s.y * k)
            w, h = m.px
            fb_w, fb_h = max(fb_w, x + round(w * f)), max(fb_h, y + round(h * f))
            args += ["--output", m.name, "--mode", f"{m.width}x{m.height}", "--rate", fmt_hz(m.refresh),
                     "--scale", f"{f:.4g}x{f:.4g}", "--pos", f"{x}x{y}"]
        args[1:1] = ["--fb", f"{fb_w}x{fb_h}"]
        return args, round(96 * k)

    def apply(self, plan) -> None:
        args, _ = self._command(plan)
        run(*args)

    def notes(self, plan) -> list[str]:
        _, dpi = self._command(plan)
        out = ["xrandr settings don't survive a restart; `trueinch export` prints the command."]
        if abs(dpi - xft_dpi()) >= 1:
            out.append(f"apps also need Xft.dpi: {dpi} (now {xft_dpi():g}). put it in ~/.Xresources and log out and in.")
        return out

    def export(self, plan, fmt: str | None = None) -> str:
        args, dpi = self._command(plan)
        return (f"# put this in ~/.Xresources so apps render at the right size:\n"
                f"#   Xft.dpi: {dpi}\n" + " ".join(args) + "\n")
