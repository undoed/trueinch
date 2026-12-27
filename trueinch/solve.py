"""The actual idea.

Two numbers decide how big things look on a screen: its pixel density and the
scale you gave it. Pick scales so one logical pixel covers the same number of
millimetres everywhere, and a window is the same size on both screens.

Then the layout. Compositors stitch screens together edge to edge in logical
pixels, with no idea that the 27" sits on the desk next to a 24" and their
bottoms line up. So the cursor leaves one screen at 12 cm off the desk and
comes in on the other at 16. If the scales match and the screens are placed
the way they physically sit, it crosses at the same height.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .model import Monitor

LOGICAL = "logical"   # wayland compositors, x11 after conversion
DEVICE = "device"     # windows: positions are in real pixels

ROW_ALIGN = ("top", "center", "bottom")
COL_ALIGN = ("left", "center", "right")


@dataclass
class Options:
    reference: str | None = None
    align: str | None = None                                  # default: bottom for a row, center for a column
    offsets: dict[str, float] = field(default_factory=dict)   # mm; up for a row, right for a column
    distances: dict[str, float] = field(default_factory=dict) # mm from your eyes
    ppi: float | None = None                                  # aim for this many logical px per inch


@dataclass
class Spot:
    scale: float
    x: int
    y: int


@dataclass
class Plan:
    monitors: list[Monitor]
    space: str
    reference: str
    arrangement: str
    align: str
    before: dict[str, Spot]
    after: dict[str, Spot]
    options: Options

    def monitor(self, name: str) -> Monitor:
        return next(m for m in self.monitors if m.name == name)

    def size_error(self, name: str, which: str = "after") -> float:
        """How much bigger things look here than on the reference, in percent."""
        spots = self.after if which == "after" else self.before
        ref = self.monitor(self.reference)
        m = self.monitor(name)
        here = spots[name].scale / m.ppmm / _dist(self.options, m, ref)
        there = spots[ref.name].scale / ref.ppmm
        return (here / there - 1) * 100

    def edges(self, which: str = "after") -> list[tuple[str, str, float | None, float | None]]:
        spots = self.after if which == "after" else self.before
        return edge_jumps(self.monitors, spots, self.space, self.arrangement, self.align, self.options.offsets)

    @property
    def changed(self) -> bool:
        return any(
            abs(self.before[n].scale - s.scale) > 1e-3 or (self.before[n].x, self.before[n].y) != (s.x, s.y)
            for n, s in self.after.items()
        )


def unit_mm(m: Monitor, scale: float, space: str) -> float:
    """Millimetres covered by one unit of the layout's coordinate system."""
    return (scale if space == LOGICAL else 1.0) / m.ppmm


def extent(m: Monitor, scale: float, space: str) -> tuple[float, float]:
    return m.logical(scale) if space == LOGICAL else tuple(map(float, m.px))


def arrangement(monitors: list[Monitor]) -> str:
    if len(monitors) < 2:
        return "row"
    cx = [m.x + extent(m, m.scale, LOGICAL)[0] / 2 for m in monitors]
    cy = [m.y + extent(m, m.scale, LOGICAL)[1] / 2 for m in monitors]
    return "column" if max(cy) - min(cy) > max(cx) - min(cx) else "row"


def pick_reference(monitors: list[Monitor], wanted: str | None) -> Monitor:
    if wanted:
        for m in monitors:
            if wanted in (m.name, m.desc) or wanted.lower() in m.desc.lower():
                return m
        raise SystemExit(f"no screen called {wanted!r}. try one of: " + ", ".join(m.name for m in monitors))
    for m in monitors:
        if m.primary:
            return m
    return min(monitors, key=lambda m: (m.x, m.y))


def _dist(opts: Options, m: Monitor, ref: Monitor) -> float:
    d_ref = opts.distances.get(ref.name)
    d = opts.distances.get(m.name, d_ref)
    if not d or not d_ref:
        return 1.0
    return d / d_ref


def wanted_scale(m: Monitor, ref: Monitor, opts: Options) -> float:
    k = _dist(opts, m, ref)
    if opts.ppi:
        return m.ppi / opts.ppi * k
    # mm per logical pixel on the reference, carried over to this screen
    return m.ppmm * (ref.scale / ref.ppmm) * k


def solve(monitors: list[Monitor], backend, opts: Options | None = None) -> Plan:
    opts = opts or Options()
    space = backend.space
    ref = pick_reference(monitors, opts.reference)
    arr = arrangement(monitors)
    align = opts.align or ("bottom" if arr == "row" else "center")
    allowed = ROW_ALIGN if arr == "row" else COL_ALIGN
    if align not in allowed:
        # people say "bottom" for stacked screens too; map it over
        align = dict(zip(ROW_ALIGN, COL_ALIGN)).get(align) or dict(zip(COL_ALIGN, ROW_ALIGN)).get(align, align)

    scales = {}
    for m in monitors:
        if m is ref and not opts.ppi:
            scales[m.name] = backend.snap(m, m.scale)
        else:
            scales[m.name] = backend.snap(m, wanted_scale(m, ref, opts))

    after = layout(monitors, scales, space, arr, align, opts.offsets)
    if getattr(backend, "primary_at_origin", False):
        p = next((m for m in monitors if m.primary), ref)
        ox, oy = after[p.name].x, after[p.name].y
        for s in after.values():
            s.x -= ox
            s.y -= oy

    before = {m.name: Spot(m.scale, m.x, m.y) for m in monitors}
    return Plan(monitors, space, ref.name, arr, align, before, after, opts)


def _order(monitors: list[Monitor], spots: dict[str, Spot] | None, arr: str) -> list[Monitor]:
    def key(m):
        s = spots[m.name] if spots else Spot(m.scale, m.x, m.y)
        return (s.x, s.y) if arr == "row" else (s.y, s.x)
    return sorted(monitors, key=key)


def layout(monitors, scales, space, arr, align, offsets) -> dict[str, Spot]:
    spots: dict[str, Spot] = {}
    run = 0.0
    for m in _order(monitors, None, arr):
        s = scales[m.name]
        w, h = extent(m, s, space)
        lift = offsets.get(m.name, 0.0) / unit_mm(m, s, space)
        if arr == "row":
            cross = {"top": 0.0, "center": -h / 2, "bottom": -h}[align] - lift
            spots[m.name] = Spot(s, int(run), round(cross))
            run += w
        else:
            cross = {"left": 0.0, "center": -w / 2, "right": -w}[align] + lift
            spots[m.name] = Spot(s, round(cross), int(run))
            run += h
    mx = min(p.x for p in spots.values())
    my = min(p.y for p in spots.values())
    for p in spots.values():
        p.x -= mx
        p.y -= my
    return spots


def _physical_start(m: Monitor, arr: str, align: str, offsets: dict[str, float]) -> float:
    """Where the screen's far edge sits on the desk, in mm.

    For a row: height of the bottom edge, up is positive.
    For a column: x of the left edge, right is positive.
    """
    w, h = m.mm
    size = h if arr == "row" else w
    base = {"top": -size, "bottom": 0.0, "left": 0.0, "right": -size}.get(align, -size / 2)
    return base + offsets.get(m.name, 0.0)


def edge_jumps(monitors, spots, space, arr, align, offsets, samples: int = 64):
    """For each pair of neighbours: how far the cursor jumps on the desk, in mm.

    Returns (left, right, mean_mm, max_mm). The numbers are None when the two
    screens don't touch at all in the layout.
    """
    out = []
    ordered = _order(monitors, spots, arr)
    for a, b in zip(ordered, ordered[1:]):
        sa, sb = spots[a.name], spots[b.name]
        wa, ha = extent(a, sa.scale, space)
        wb, hb = extent(b, sb.scale, space)
        if arr == "row":
            touching = abs(sa.x + wa - sb.x) <= 2
            lo, hi = max(sa.y, sb.y), min(sa.y + ha, sb.y + hb)
        else:
            touching = abs(sa.y + ha - sb.y) <= 2
            lo, hi = max(sa.x, sb.x), min(sa.x + wa, sb.x + wb)
        if not touching or hi <= lo:
            out.append((a.name, b.name, None, None))
            continue

        ua, ub = unit_mm(a, sa.scale, space), unit_mm(b, sb.scale, space)
        pa, pb = _physical_start(a, arr, align, offsets), _physical_start(b, arr, align, offsets)
        diffs = []
        for i in range(samples):
            t = lo + (hi - lo) * (i + 0.5) / samples
            if arr == "row":
                da = pa + (sa.y + ha - t) * ua
                db = pb + (sb.y + hb - t) * ub
            else:
                da = pa + (t - sa.x) * ua
                db = pb + (t - sb.x) * ub
            diffs.append(abs(da - db))
        out.append((a.name, b.name, sum(diffs) / len(diffs), max(diffs)))
    return out


def restore(monitors: list[Monitor], saved: list[Monitor], backend) -> Plan:
    """A plan that puts things back the way `saved` had them."""
    plan = solve(monitors, backend)
    old = {m.name: m for m in saved}
    for m in monitors:
        o = old.get(m.name)
        plan.after[m.name] = Spot(o.scale, o.x, o.y) if o else Spot(m.scale, m.x, m.y)
    return plan
