from __future__ import annotations

import json
import os

from ..model import Monitor
from .base import Backend, fill_sizes, fmt_hz, fmt_scale, run

_ROT = {"90", "270", "flipped-90", "flipped-270"}


class Sway(Backend):
    """Sway and anything else that speaks its IPC (e.g. SwayFX)."""

    name = "sway"
    export_formats = ("sway", "kanshi")

    @staticmethod
    def detect() -> bool:
        return bool(os.environ.get("SWAYSOCK"))

    def monitors(self) -> list[Monitor]:
        out = []
        for d in json.loads(run("swaymsg", "-t", "get_outputs", "-r")):
            if not d.get("active"):
                continue
            mode = d["current_mode"]
            ident = " ".join(x for x in (d.get("make"), d.get("model"), d.get("serial")) if x)
            out.append(Monitor(
                name=d["name"],
                desc=" ".join(x for x in (d.get("make"), d.get("model")) if x) or d["name"],
                width=mode["width"],
                height=mode["height"],
                refresh=mode["refresh"] / 1000,
                x=d["rect"]["x"],
                y=d["rect"]["y"],
                scale=d.get("scale", 1.0),
                width_mm=0,
                height_mm=0,
                rotated=d.get("transform", "normal") in _ROT,
                extra={"ident": ident, "transform": d.get("transform", "normal")},
            ))
        fill_sizes(out)
        return out

    def apply(self, plan) -> None:
        for m in plan.monitors:
            s = plan.after[m.name]
            run("swaymsg", "output", m.name, "scale", fmt_scale(s.scale), "position", str(s.x), str(s.y))

    def notes(self, plan) -> list[str]:
        return ["sway forgets this on restart. `trueinch export` gives you config lines,",
                "`trueinch export kanshi` a kanshi profile."]

    def export(self, plan, fmt: str | None = None) -> str:
        if fmt == "kanshi":
            lines = ["profile trueinch {"]
            for m in plan.monitors:
                s = plan.after[m.name]
                lines.append(f'    output "{m.extra.get("ident") or m.name}" mode {m.width}x{m.height}@{fmt_hz(m.refresh)}Hz '
                             f"position {s.x},{s.y} scale {fmt_scale(s.scale)}")
            return "\n".join(lines + ["}"]) + "\n"
        lines = ["# trueinch"]
        for m in plan.monitors:
            s = plan.after[m.name]
            lines += [
                f'output "{m.extra.get("ident") or m.name}" {{',
                f"    mode {m.width}x{m.height}@{fmt_hz(m.refresh)}Hz",
                f"    scale {fmt_scale(s.scale)}",
                f"    position {s.x} {s.y}",
                "}",
            ]
        return "\n".join(lines) + "\n"
