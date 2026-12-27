from __future__ import annotations

import json
import os

from .. import edid
from ..model import Monitor
from .base import Backend, fill_sizes, fmt_scale, have, run


class KDE(Backend):
    """Plasma on Wayland, through kscreen-doctor."""

    name = "kde"
    export_formats = ("kde",)

    @staticmethod
    def detect() -> bool:
        return "KDE" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper() \
            and os.environ.get("XDG_SESSION_TYPE") == "wayland" and have("kscreen-doctor")

    def monitors(self) -> list[Monitor]:
        data = json.loads(run("kscreen-doctor", "-j"))
        out = []
        for o in data.get("outputs", []):
            if not (o.get("enabled") and o.get("connected")):
                continue
            mode = next((md for md in o.get("modes", []) if md.get("id") == o.get("currentModeId")), None)
            if not mode:
                continue
            size_mm = o.get("sizeMM") or {}
            w_mm, h_mm = size_mm.get("width", 0), size_mm.get("height", 0)
            if not edid.plausible(w_mm, h_mm):
                w_mm = h_mm = 0
            out.append(Monitor(
                name=o["name"],
                desc=o.get("model") or o["name"],
                width=mode["size"]["width"],
                height=mode["size"]["height"],
                refresh=mode.get("refreshRate", 60.0),
                x=o["pos"]["x"],
                y=o["pos"]["y"],
                scale=o.get("scale", 1.0),
                width_mm=w_mm,
                height_mm=h_mm,
                # kscreen rotation: 1 none, 2 left, 4 inverted, 8 right
                rotated=o.get("rotation", 1) in (2, 8),
                primary=o.get("priority") == 1,
            ))
        fill_sizes(out)
        return out

    def _args(self, plan) -> list[str]:
        args = []
        for m in plan.monitors:
            s = plan.after[m.name]
            args += [f"output.{m.name}.scale.{fmt_scale(s.scale)}", f"output.{m.name}.position.{s.x},{s.y}"]
        return args

    def apply(self, plan) -> None:
        run("kscreen-doctor", *self._args(plan))

    def export(self, plan, fmt: str | None = None) -> str:
        # Plasma remembers whatever kscreen-doctor sets, so this is all there is
        return "kscreen-doctor " + " ".join(self._args(plan)) + "\n"
