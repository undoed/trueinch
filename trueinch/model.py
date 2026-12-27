from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass, field


@dataclass
class Monitor:
    name: str               # what the backend calls it: DP-1, \\.\DISPLAY2, ...
    desc: str               # what a human calls it: "LG 27UL850"
    width: int              # native mode, before rotation
    height: int
    refresh: float
    x: int
    y: int
    scale: float
    width_mm: float         # panel size, before rotation
    height_mm: float
    rotated: bool = False   # turned 90 or 270 degrees
    primary: bool = False
    extra: dict = field(default_factory=dict)

    # sizes as they sit on the desk

    @property
    def px(self) -> tuple[int, int]:
        return (self.height, self.width) if self.rotated else (self.width, self.height)

    @property
    def mm(self) -> tuple[float, float]:
        return (self.height_mm, self.width_mm) if self.rotated else (self.width_mm, self.height_mm)

    @property
    def known_size(self) -> bool:
        return self.width_mm > 0 and self.height_mm > 0

    @property
    def ppmm(self) -> float:
        """Device pixels per millimetre."""
        if not self.known_size:
            return 96 / 25.4
        return math.hypot(self.width, self.height) / math.hypot(self.width_mm, self.height_mm)

    @property
    def ppi(self) -> float:
        return self.ppmm * 25.4

    @property
    def diagonal(self) -> float:
        return math.hypot(self.width_mm, self.height_mm) / 25.4

    def logical(self, scale: float | None = None) -> tuple[float, float]:
        s = scale or self.scale
        w, h = self.px
        return w / s, h / s

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Monitor":
        return cls(**d)


_SIZE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(in|\"|cm|mm)?\s*$")
_WXH = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*x\s*(\d+(?:\.\d+)?)\s*(mm|cm|in)?\s*$")
_UNIT = {"mm": 1.0, "cm": 10.0, "in": 25.4, '"': 25.4, None: None}


def parse_size(text: str, aspect: tuple[int, int]) -> tuple[float, float]:
    """'27in', '27"', '597x336', '59.7x33.6cm' -> (width_mm, height_mm)."""
    m = _WXH.match(text)
    if m:
        unit = _UNIT[m.group(3)] or 1.0
        return float(m.group(1)) * unit, float(m.group(2)) * unit
    m = _SIZE.match(text)
    if m:
        # a bare number is a diagonal in inches, that's how monitors are sold
        unit = _UNIT[m.group(2)] or 25.4
        diag = float(m.group(1)) * unit
        aw, ah = aspect
        k = diag / math.hypot(aw, ah)
        return aw * k, ah * k
    raise ValueError(f"can't read a size from {text!r} (try 27in or 597x336mm)")


def parse_length(text: str, default_unit: str = "mm") -> float:
    m = re.match(r"^\s*(-?\d+(?:\.\d+)?)\s*(mm|cm|in)?\s*$", text)
    if not m:
        raise ValueError(f"can't read a length from {text!r}")
    return float(m.group(1)) * _UNIT[m.group(2) or default_unit]
