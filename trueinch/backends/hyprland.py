from __future__ import annotations

import json
import os

from .. import edid
from ..model import Monitor
from .base import Backend, fill_sizes, fmt_hz, fmt_scale, run


def _config_dir() -> str:
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "hypr")


def uses_lua() -> bool:
    # 0.55+ can be configured in Lua; the two need different syntax
    return os.path.exists(os.path.join(_config_dir(), "hyprland.lua"))


class Hyprland(Backend):
    name = "hyprland"
    export_formats = ("hyprland", "hyprland-lua", "hyprland-conf")

    @staticmethod
    def detect() -> bool:
        return bool(os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"))

    def monitors(self) -> list[Monitor]:
        out = []
        for d in json.loads(run("hyprctl", "monitors", "-j")):
            w_mm, h_mm = d.get("physicalWidth", 0), d.get("physicalHeight", 0)
            if not edid.plausible(w_mm, h_mm):
                w_mm = h_mm = 0
            out.append(Monitor(
                name=d["name"],
                desc=" ".join(x for x in (d.get("make"), d.get("model")) if x) or d["name"],
                width=d["width"],
                height=d["height"],
                refresh=d.get("refreshRate", 60.0),
                x=d["x"],
                y=d["y"],
                scale=d["scale"],
                width_mm=w_mm,
                height_mm=h_mm,
                rotated=d.get("transform", 0) % 2 == 1,
                extra={"transform": d.get("transform", 0), "description": d.get("description", "")},
            ))
        fill_sizes(out)
        return out

    def _rule(self, m: Monitor, spot, output: str | None = None) -> dict:
        return {
            "output": output or m.name,
            "mode": f"{m.width}x{m.height}@{fmt_hz(m.refresh)}",
            "position": f"{spot.x}x{spot.y}",
            "scale": fmt_scale(spot.scale),
            "transform": m.extra.get("transform", 0),
        }

    def apply(self, plan) -> None:
        lua = uses_lua()
        for m in plan.monitors:
            r = self._rule(m, plan.after[m.name])
            if lua:
                run("hyprctl", "eval", _lua(r, inline=True))
            else:
                run("hyprctl", "keyword", "monitor", _conf(r))

    def notes(self, plan) -> list[str]:
        where = "hyprland.lua" if uses_lua() else "hyprland.conf"
        return [f"this lasts until Hyprland restarts. to keep it, swap the monitor lines in {where} for",
                "the output of `trueinch export`."]

    def export(self, plan, fmt: str | None = None) -> str:
        lua = uses_lua() if fmt in (None, "hyprland") else fmt == "hyprland-lua"
        lines = ["-- trueinch" if lua else "# trueinch"]
        for m in plan.monitors:
            desc = m.extra.get("description")
            r = self._rule(m, plan.after[m.name], f"desc:{desc}" if desc else None)
            lines.append(_lua(r) if lua else "monitor = " + _conf(r))
        return "\n".join(lines) + "\n"


def _conf(r: dict) -> str:
    s = f"{r['output']}, {r['mode']}, {r['position']}, {r['scale']}"
    if r["transform"]:
        s += f", transform, {r['transform']}"
    return s


def _lua(r: dict, inline: bool = False) -> str:
    def q(v):
        return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'
    fields = [("output", q(r["output"])), ("mode", q(r["mode"])),
              ("position", q(r["position"])), ("scale", q(r["scale"]))]
    if r["transform"]:
        fields.append(("transform", str(r["transform"])))
    if inline:
        return "hl.monitor({ " + ", ".join(f"{k} = {v}" for k, v in fields) + " })"
    body = "\n".join(f"    {k:<8} = {v}," for k, v in fields)
    return "hl.monitor({\n" + body + "\n})"
