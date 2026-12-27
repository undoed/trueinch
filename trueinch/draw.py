"""Draws your desk in the terminal, to scale."""

from __future__ import annotations

import os
import shutil
import sys

from .solve import Plan, _physical_start

CELL_ASPECT = 2.1   # a terminal cell is about twice as tall as it is wide


class Ink:
    def __init__(self, on: bool):
        self.on = on

    def _w(self, code: str, s: str) -> str:
        return f"\x1b[{code}m{s}\x1b[0m" if self.on else s

    def dim(self, s):  return self._w("2", s)
    def bold(self, s): return self._w("1", s)
    def red(self, s):  return self._w("38;5;167", s)
    def blue(self, s): return self._w("38;5;74", s)


def ink_for(stream=sys.stdout, force: bool | None = None) -> Ink:
    if force is not None:
        return Ink(force)
    return Ink(stream.isatty() and not os.environ.get("NO_COLOR") and os.environ.get("TERM") != "dumb")


def desk(plan: Plan, ink: Ink, width: int | None = None) -> list[str]:
    """Screens as they physically sit, bottoms on the desk line."""
    cols = min(width or shutil.get_terminal_size((100, 30)).columns, 110) - 4
    mons = sorted(plan.monitors, key=lambda m: (plan.before[m.name].x, plan.before[m.name].y)
                  if plan.arrangement == "row" else (plan.before[m.name].y, plan.before[m.name].x))
    offsets = plan.options.offsets

    if plan.arrangement == "row":
        total = sum(m.mm[0] for m in mons) + 12 * (len(mons) - 1)
        mm_col = total / cols
        mm_row = mm_col * CELL_ASPECT
        tallest = max(m.mm[1] + max(0.0, _physical_start(m, "row", plan.align, offsets)) for m in mons)
        if tallest / mm_row > 16:
            mm_row = tallest / 16
            mm_col = mm_row / CELL_ASPECT
        boxes, x = [], 0.0
        for m in mons:
            w, h = m.mm
            bottom = _physical_start(m, "row", plan.align, offsets)
            boxes.append((m, x, bottom + h, w, h))
            x += w + 12
    else:
        tallest = sum(m.mm[1] for m in mons) + 12 * (len(mons) - 1)
        mm_row = max(tallest / 22, 1)
        mm_col = mm_row / CELL_ASPECT
        widest = max(m.mm[0] for m in mons)
        if widest / mm_col > cols:
            mm_col = widest / cols
            mm_row = mm_col * CELL_ASPECT
        boxes, top = [], 0.0
        for m in reversed(mons):
            w, h = m.mm
            left = _physical_start(m, "column", plan.align, offsets)
            boxes.append((m, left, top + h, w, h))
            top += h + 12
        boxes.reverse()

    min_x = min(b[1] for b in boxes)
    max_top = max(b[2] for b in boxes)
    rows = int(round((max_top - min(b[2] - b[4] for b in boxes)) / mm_row)) + 1
    grid = [[" "] * (cols + 2) for _ in range(rows + 1)]
    colour = [[None] * (cols + 2) for _ in range(rows + 1)]

    def put(r, c, ch, tag=None):
        if 0 <= r < len(grid) and 0 <= c < len(grid[0]):
            grid[r][c] = ch
            colour[r][c] = tag

    for m, left, top, w, h in boxes:
        c0 = int(round((left - min_x) / mm_col))
        c1 = max(c0 + 6, int(round((left - min_x + w) / mm_col)) - 1)
        r0 = int(round((max_top - top) / mm_row))
        r1 = max(r0 + 3, int(round((max_top - top + h) / mm_row)) - 1)
        for c in range(c0 + 1, c1):
            put(r0, c, "─")
            put(r1, c, "─")
        for r in range(r0 + 1, r1):
            put(r, c0, "│")
            put(r, c1, "│")
        put(r0, c0, "┌"); put(r0, c1, "┐"); put(r1, c0, "└"); put(r1, c1, "┘")

        inner = c1 - c0 - 3
        ref = " *" if m.name == plan.reference else ""
        label = [
            (m.name + ref, "bold"),
            (m.desc, None),
            (f'{m.diagonal:.1f}"  {m.ppi:.0f} ppi' if m.known_size else "size unknown", "dim"),
        ]
        for i, (text, tag) in enumerate(label):
            r = r0 + 1 + i
            if r >= r1:
                break
            for j, ch in enumerate(text[:inner]):
                put(r, c0 + 2 + j, ch, tag)

    lines = []
    for r, row in enumerate(grid):
        text = "".join(row).rstrip()
        out, c = [], 0
        while c < len(text):
            tag = colour[r][c]
            end = c
            while end < len(text) and colour[r][end] == tag:
                end += 1
            chunk = text[c:end]
            out.append(getattr(ink, tag)(chunk) if tag else chunk)
            c = end
        lines.append("  " + "".join(out))
    while lines and not lines[-1].strip():
        lines.pop()

    if plan.arrangement == "row":
        lines.append("  " + ink.dim("▔" * (cols + 1)))
        # dimension line under each screen, like on a drawing
        dims = [" "] * (cols + 2)
        for m, left, top, w, h in boxes:
            c0 = int(round((left - min_x) / mm_col))
            c1 = max(c0 + 6, int(round((left - min_x + w) / mm_col)) - 1)
            label = f" {w:.0f} mm "
            if c1 - c0 + 1 < len(label) + 2:
                continue
            for c in range(c0, c1 + 1):
                dims[c] = "─"
            dims[c0], dims[c1] = "├", "┤"
            mid = c0 + (c1 - c0 + 1 - len(label)) // 2
            dims[mid:mid + len(label)] = list(label)
        lines.append("  " + ink.dim("".join(dims).rstrip()))
    return lines


def pct(v: float) -> str:
    if abs(v) < 0.5:
        return "same"
    return f"{abs(v):.0f}% {'bigger' if v > 0 else 'smaller'}"


def report(plan: Plan, backend_name: str, ink: Ink) -> list[str]:
    out = [""]
    n = len(plan.monitors)
    out.append(f"  {ink.bold('trueinch')}  {ink.dim(f'{n} screen' + ('s' if n != 1 else '') + f' · {backend_name}')}")
    out.append("")
    out += desk(plan, ink)
    out.append("")

    unknown = [m for m in plan.monitors if not m.known_size]
    if unknown:
        for m in unknown:
            out.append("  " + ink.red(f"{m.name} doesn't say how big it is.") +
                       ink.dim(f" tell me: --size {m.name}=24in"))
        out.append("")

    if n < 2:
        out.append("  only one screen here, so there's nothing to line up.")
        if plan.monitors and plan.monitors[0].known_size:
            m = plan.monitors[0]
            out.append(ink.dim(f"  for what it's worth: {m.ppi:.0f} ppi, 1 px at x{m.scale:g} is "
                               f"{m.scale / m.ppmm:.3f} mm"))
        out.append("")
        return out

    w = max(len(m.name) for m in plan.monitors) + 3
    out.append(ink.dim(f"  {'':<{w}}{'scale':<17}{'text looks':<26}"))
    for m in plan.monitors:
        b, a = plan.before[m.name], plan.after[m.name]
        is_ref = m.name == plan.reference
        sc = f"{b.scale:g}" if abs(a.scale - b.scale) < 1e-3 else f"{b.scale:g} → {a.scale:.3g}"
        if is_ref:
            looks = ink.dim("reference")
        else:
            eb, ea = plan.size_error(m.name, "before"), plan.size_error(m.name)
            now = ink.red(pct(eb)) if abs(eb) >= 3 else pct(eb)
            looks = now if abs(eb - ea) < 0.5 else f"{now} → {ink.blue(pct(ea))}"
        out.append(f"  {m.name:<{w}}{sc:<17}{looks}")
    out.append("")

    before, after = plan.edges("before"), plan.edges("after")
    for (a, b, mean_b, _), (_, _, mean_a, _) in zip(before, after):
        arrow = "↔" if plan.arrangement == "row" else "↕"
        what = f"  {a} {arrow} {b}"
        if mean_b is None:
            now = ink.red("don't touch, the cursor can't cross")
        else:
            now = (ink.red if mean_b > 10 else str)(f"cursor jumps {mean_b:.0f} mm")
        later = f"{mean_a:.0f} mm" if mean_a is not None else "?"
        out.append(f"{what:<{w + 14}}{now}" + (f" → {ink.blue(later)}" if plan.changed else ""))
    out.append("")

    soft = [m for m in plan.monitors if plan.after[m.name].scale < 1 - 1e-3]
    if soft:
        names = ", ".join(m.name for m in soft)
        sharpest = max(plan.monitors, key=lambda m: m.ppi)
        dullest = min(plan.monitors, key=lambda m: m.ppi)
        out.append(ink.dim(f"  {names} would go below 1x, which looks a little soft."))
        if dullest.name != plan.reference:
            out.append(ink.dim(f"  --ref {dullest.name} keeps it at 1x and scales {sharpest.name} up instead."))
        out.append("")
    return out
