"""The window. Everything is drawn by hand on one canvas, like a drafting sheet.

Drawing goes through a small "pen" so the same scene can be rendered without
a display (tools/shot.py uses that for the README pictures).
"""

from __future__ import annotations

import math
import sys
import time

from . import backends, state
from .backends import Unsupported
from .model import parse_size
from .solve import Options, _physical_start, restore, solve

THEMES = {
    "paper": {
        "bg": "#eeeae0", "grid": "#e5e0d3", "ink": "#24231f", "soft": "#7a7466", "faint": "#cbc4b3",
        "screen": "#f6f3ea", "card": "#fffdf7", "red": "#c2412d", "blue": "#2d5d8c", "hover": "#e2ddcf",
    },
    "blueprint": {
        "bg": "#14253d", "grid": "#192c48", "ink": "#e8eef6", "soft": "#93a7c1", "faint": "#34507a",
        "screen": "#182d4a", "card": "#1d3557", "red": "#ff8f6b", "blue": "#8fd0ff", "hover": "#203b60",
    },
}

FONTS = ["JetBrains Mono", "JetBrainsMono Nerd Font", "IBM Plex Mono", "Iosevka", "Cascadia Mono",
         "Consolas", "SF Mono", "Menlo", "DejaVu Sans Mono", "Courier New"]

GAP_MM = 70            # drawn space between screens; real bezels touch
SAMPLE = (720, 450)    # the little window drawn on every screen, in logical px
KEEP_SECONDS = 15


def ease(t: float) -> float:
    return 4 * t * t * t if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


class Scene:
    """Everything the window shows. Knows nothing about Tk."""

    def __init__(self, backend, monitors, opts: Options, theme: str = "paper"):
        self.backend = backend
        self.monitors = monitors
        self.opts = opts
        self.theme = theme
        self.view = 0.0          # 0 = how it is now, 1 = after the fix
        self.overlay = None      # ("keep", seconds) / ("export", text) / ("msg", text, colour)
        self.hover = None
        self.hits: list[tuple] = []
        self.boxes: dict[str, tuple] = {}
        self.k = 1.0
        self.resolve()

    def resolve(self):
        self.plan = solve(self.monitors, self.backend, self.opts)

    @property
    def c(self):
        return THEMES[self.theme]

    def hit(self, x0, y0, x1, y1, kind, payload=None):
        self.hits.append((min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1), kind, payload))

    # ---------------------------------------------------------------- drawing

    def draw(self, pen, W: float, H: float, u: float = 1.0):
        self.hits = []
        self.boxes = {}
        c = self.c
        pen.rect(0, 0, W, H, fill=c["bg"])
        step = 24 * u
        for i in range(1, int(W / step) + 1):
            pen.line([i * step, 0, i * step, H], fill=c["grid"])
        for i in range(1, int(H / step) + 1):
            pen.line([0, i * step, W, i * step], fill=c["grid"])

        M = 36 * u
        self._header(pen, W, M, u)
        rows = len(self.monitors)
        panel_h = (76 + 28 * rows) * u
        panel_h = max(panel_h, 176 * u)
        desk = (M, M + 78 * u, W - M, H - M - panel_h - 18 * u)
        self._desk(pen, desk, u)
        self._table(pen, M, H - M - panel_h, W - M - 360 * u, H - M, u)
        self._block(pen, W - M - 336 * u, H - M - panel_h, W - M, H - M, u)
        if self.overlay:
            self._overlay(pen, W, H, desk, u)

    def _header(self, pen, W, M, u):
        c = self.c
        pen.text(M, M - 4 * u, "trueinch", 24 * u, c["ink"], "bold")
        tw = pen.measure("trueinch", 24 * u, "bold")
        n = len(self.monitors)
        sub = f"{n} screen{'s' if n != 1 else ''} · {self.backend.name}"
        pen.text(M + tw + 16 * u, M + 6 * u, sub, 13 * u, c["soft"])
        pen.text(M, M + 34 * u, "an inch is an inch on every screen. drag a screen to where it really sits; "
                 "click one to make it the one everything matches.", 12 * u, c["soft"])

        x = W - M
        for name in reversed(list(THEMES)):
            on = name == self.theme
            w = pen.measure(name, 12 * u)
            pen.text(x, M + 6 * u, name, 12 * u, c["ink"] if on else c["soft"], "bold" if on else "normal", anchor="ne")
            if on:
                pen.line([x - w, M + 24 * u, x, M + 24 * u], fill=c["ink"], width=1.2 * u)
            self.hit(x - w - 4 * u, M, x + 4 * u, M + 26 * u, "theme", name)
            x -= w + 18 * u

    def _physical(self):
        """(monitor, left_mm, bottom_mm, w_mm, h_mm), y up, in screen order."""
        plan = self.plan
        row = plan.arrangement == "row"
        order = sorted(self.monitors, key=lambda m: (plan.before[m.name].x, plan.before[m.name].y)
                       if row else (plan.before[m.name].y, plan.before[m.name].x))
        out = []
        if row:
            x = 0.0
            for m in order:
                w, h = m.mm
                out.append((m, x, _physical_start(m, "row", plan.align, self.opts.offsets), w, h))
                x += w + GAP_MM
        else:
            y = 0.0
            for m in reversed(order):
                w, h = m.mm
                out.append((m, _physical_start(m, "column", plan.align, self.opts.offsets), y, w, h))
                y += h + GAP_MM
            out.reverse()
        return out

    def _desk(self, pen, area, u):
        c, plan = self.c, self.plan
        x0, y0, x1, y1 = area
        boxes = self._physical()
        row = plan.arrangement == "row"

        minx = min(b[1] for b in boxes)
        maxx = max(b[1] + b[3] for b in boxes)
        ground = min(b[2] for b in boxes) if row else None
        miny = min(b[2] for b in boxes)
        maxy = max(b[2] + b[4] for b in boxes)
        foot = 64 * u if row else 20 * u
        head = 34 * u
        k = min((x1 - x0 - 40 * u) / max(maxx - minx, 1), (y1 - y0 - foot - head) / max(maxy - miny, 1), 2.2 * u)
        self.k = k
        ox = x0 + (x1 - x0 - (maxx - minx) * k) / 2
        base = y1 - foot

        def X(mm):
            return ox + (mm - minx) * k

        def Y(mm):
            return base - (mm - miny) * k

        # view switch, top right of the sheet
        labels = [("now", 0.0), ("after the fix", 1.0)]
        x = x1
        for text, val in reversed(labels):
            on = abs(self.view - val) < 0.5
            w = pen.measure(text, 12 * u)
            pen.text(x, y0, text, 12 * u, c["ink"] if on else c["soft"], "bold" if on else "normal", anchor="ne")
            if on:
                pen.line([x - w, y0 + 18 * u, x, y0 + 18 * u], fill=c["blue"] if val else c["red"], width=2 * u)
            self.hit(x - w - 4 * u, y0 - 4 * u, x + 4 * u, y0 + 22 * u, "view", val)
            x -= w + 18 * u
        pen.text(x, y0, "showing", 12 * u, c["faint"], anchor="ne")

        if row:
            gy = Y(ground)
            pen.line([x0, gy, x1, gy], fill=c["ink"], width=1.4 * u)
            hx = x0
            while hx < x1:
                pen.line([hx, gy + 1 * u, hx - 7 * u, gy + 8 * u], fill=c["faint"], width=1 * u)
                hx += 9 * u

        t = ease(self.view)
        for m, left, bottom, w, h in boxes:
            self._screen(pen, m, X(left), Y(bottom + h), X(left + w), Y(bottom), t, u, Y(ground) if row else None)
            if row:
                self._dim(pen, X(left), X(left + w), Y(ground) + 30 * u, f"{w:.0f} mm", u)

        self._crossings(pen, boxes, X, Y, t, u)

    def _screen(self, pen, m, sx0, sy0, sx1, sy1, t, u, ground):
        c, plan = self.c, self.plan
        hovered = self.hover == ("screen", m.name)
        self.boxes[m.name] = (sx0, sy0, sx1, sy1)
        self.hit(sx0 - 6 * u, sy0 - 6 * u, sx1 + 6 * u, sy1 + 6 * u, "screen", m.name)

        # stand down to the desk
        if ground is not None and ground - sy1 > 8 * u:
            mx = (sx0 + sx1) / 2
            pen.rect(mx - 9 * u, sy1 + 5 * u, mx + 9 * u, ground - 3 * u, fill=c["bg"], outline=c["soft"], width=1 * u)
            pen.rect(mx - 34 * u, ground - 4 * u, mx + 34 * u, ground, fill=c["soft"])

        b = 5 * u
        pen.rect(sx0 - b, sy0 - b, sx1 + b, sy1 + b, fill=c["hover"] if hovered else c["bg"],
                 outline=c["ink"], width=1.6 * u)
        pen.rect(sx0, sy0, sx1, sy1, fill=c["screen"], outline=c["ink"], width=0.8 * u)

        pad = 12 * u
        inner_w = sx1 - sx0 - 2 * pad
        lines = [
            (m.name, 13 * u, c["ink"], "bold"),
            (m.desc, 11.5 * u, c["soft"], "normal"),
            (f'{m.diagonal:.1f}"  ·  {m.ppi:.0f} ppi' if m.known_size else "size unknown, set it below",
             11.5 * u, c["soft"] if m.known_size else c["red"], "normal"),
        ]
        ty = sy0 + pad
        for text, size, colour, weight in lines:
            if sy1 - ty < 60 * u:
                break
            pen.text(sx0 + pad, ty, _fit(pen, text, size, weight, inner_w), size, colour, weight)
            ty += size * 1.45

        if m.name == plan.reference:
            # a datum flag, like on an engineering drawing
            fx = (sx0 + sx1) / 2
            pen.poly([fx - 6 * u, sy0 - b, fx + 6 * u, sy0 - b, fx, sy0 - b - 9 * u], fill=c["ink"])
            pen.line([fx, sy0 - b - 9 * u, fx, sy0 - b - 16 * u], fill=c["ink"], width=1.2 * u)
            pen.rect(fx - 10 * u, sy0 - b - 36 * u, fx + 10 * u, sy0 - b - 16 * u, fill=c["bg"], outline=c["ink"], width=1.2 * u)
            pen.text(fx, sy0 - b - 26 * u, "A", 12 * u, c["ink"], "bold", anchor="center")
            pen.text(fx - 16 * u, sy0 - b - 26 * u, "matched to this", 10.5 * u, c["soft"], anchor="e")

        # the same little window, drawn at the size this screen would show it
        s_now, s_new = plan.before[m.name].scale, plan.after[m.name].scale
        s = lerp(s_now, s_new, t)
        per_mm = self.k
        sw = SAMPLE[0] * s / m.ppmm * per_mm
        sh = SAMPLE[1] * s / m.ppmm * per_mm
        room_w, room_h = (sx1 - sx0) * 0.86, (sy1 - ty) * 0.82
        if sw > room_w or sh > room_h:
            f = min(room_w / sw, room_h / sh)
            sw, sh = sw * f, sh * f
        cx = (sx0 + sx1) / 2
        cy = ty + (sy1 - ty) / 2
        err = lerp(plan.size_error(m.name, "before"), plan.size_error(m.name), t)
        tone = c["blue"] if (t > 0.5 or abs(err) < 3) else c["red"]
        if m.name == plan.reference:
            tone = c["ink"]
        ax0, ay0, ax1, ay1 = cx - sw / 2, cy - sh / 2, cx + sw / 2, cy + sh / 2
        pen.rect(ax0, ay0, ax1, ay1, fill=c["card"], outline=tone, width=1.3 * u)
        bar = sh * 0.13
        pen.line([ax0, ay0 + bar, ax1, ay0 + bar], fill=tone, width=1 * u)
        for i in range(3):
            pen.oval(ax0 + bar * (0.35 + i * 0.55), ay0 + bar * 0.32, ax0 + bar * (0.71 + i * 0.55),
                     ay0 + bar * 0.68, outline=tone, width=0.8 * u)
        glyph = sh * 0.3
        if glyph >= 6:
            pen.text(ax0 + sw * 0.08, ay0 + bar + sh * 0.08, "Aa", glyph, tone, "bold")
        for i, frac in enumerate((0.82, 0.64, 0.74)):
            ly = ay0 + bar + sh * (0.55 + i * 0.12)
            if ly < ay1 - sh * 0.05:
                pen.line([ax0 + sw * 0.08, ly, ax0 + sw * 0.08 + sw * frac * 0.84, ly], fill=c["faint"], width=max(1, sh * 0.035))

        if m.name != plan.reference and sy1 - sy0 > 90 * u:
            word = "same size" if abs(err) < 2 else f"{abs(err):.0f}% {'bigger' if err > 0 else 'smaller'}"
            pen.text(sx1 - pad, sy1 - pad, word, 11.5 * u, tone, "bold", anchor="se")

    def _dim(self, pen, xa, xb, y, label, u):
        c = self.c
        w = pen.measure(label, 11 * u) + 14 * u
        mid = (xa + xb) / 2
        if xb - xa < w + 16 * u:
            pen.text(mid, y, label.replace(" mm", ""), 10.5 * u, c["soft"], anchor="center")
            return
        pen.line([xa, y, mid - w / 2, y], fill=c["soft"], width=1 * u)
        pen.line([mid + w / 2, y, xb, y], fill=c["soft"], width=1 * u)
        for x in (xa, xb):
            pen.line([x, y - 10 * u, x, y + 6 * u], fill=c["soft"], width=1 * u)
            pen.line([x - 4 * u, y + 4 * u, x + 4 * u, y - 4 * u], fill=c["ink"], width=1.4 * u)
        pen.text(mid, y, label, 11 * u, c["soft"], anchor="center")

    def _crossings(self, pen, boxes, X, Y, t, u):
        """The path the cursor takes from one screen into the next."""
        c, plan = self.c, self.plan
        row = plan.arrangement == "row"
        order = [b[0] for b in boxes]
        by = {b[0].name: b for b in boxes}
        jb = {(a, b_): j for a, b_, j, _ in plan.edges("before")}
        ja = {(a, b_): j for a, b_, j, _ in plan.edges("after")}

        for a, b in zip(order, order[1:]):
            before = _crossing_heights(plan, a, b, "before", by)
            after = _crossing_heights(plan, a, b, "after", by)
            mean = lerp(jb.get((a.name, b.name)) or 0, ja.get((a.name, b.name)) or 0, t)
            _, la, ba, wa, ha = by[a.name]
            _, lb, bb, wb, hb = by[b.name]

            if row:
                xa, xb = X(la + wa) + 5 * u, X(lb) - 5 * u
                xm = (xa + xb) / 2
            else:
                ya, yb = Y(ba) + 5 * u, Y(bb + hb) - 5 * u
                ym = (ya + yb) / 2

            if before is None and t < 0.5 or after is None and t >= 0.5:
                cx, cy = (xm, Y((ba + ha / 2 + bb + hb / 2) / 2)) if row else (X((la + wa / 2 + lb + wb / 2) / 2), ym)
                pen.line([cx - 6 * u, cy - 6 * u, cx + 6 * u, cy + 6 * u], fill=c["red"], width=2 * u)
                pen.line([cx - 6 * u, cy + 6 * u, cx + 6 * u, cy - 6 * u], fill=c["red"], width=2 * u)
                pen.text(cx, cy + 12 * u, "can't cross", 10.5 * u, c["red"], anchor="n")
                continue

            pairs = [(lerp(p0, p1, t), lerp(q0, q1, t))
                     for (p0, q0), (p1, q1) in zip(before or after, after or before)]
            tone = c["red"] if mean > 6 else c["blue"]
            for i, (pa, pb) in enumerate(pairs):
                w = (1.8 if i == 1 else 1.1) * u
                dash = None if i == 1 else (3, 3)
                if row:
                    ya_, yb_ = Y(pa), Y(pb)
                    pen.line([xa - 18 * u, ya_, xm, ya_, xm, yb_, xb + 18 * u, yb_], fill=tone, width=w, dash=dash)
                    pen.poly(_arrow(xb + 18 * u, yb_, 0, u), fill=tone)
                else:
                    xa_, xb_ = X(pa), X(pb)
                    pen.line([xa_, ya - 18 * u, xa_, ym, xb_, ym, xb_, yb + 18 * u], fill=tone, width=w, dash=dash)
                    pen.poly(_arrow(xb_, yb + 18 * u, 90, u), fill=tone)

            label = f"jumps {mean:.0f} mm" if mean >= 1 else "lines up"
            lw = pen.measure(label, 11 * u, "bold") + 14 * u
            if row:
                # callout above both screens, with a leader down to the path
                top = min(Y(ba + ha), Y(bb + hb)) - 30 * u
                fan_top = min(min(Y(p), Y(q)) for p, q in pairs)
                pen.line([xm, top + 10 * u, xm, fan_top - 4 * u], fill=tone, width=0.8 * u, dash=(1, 2))
                pen.oval(xm - 2.5 * u, fan_top - 6.5 * u, xm + 2.5 * u, fan_top - 1.5 * u, fill=tone)
                pen.rect(xm - lw / 2, top - 10 * u, xm + lw / 2, top + 10 * u, fill=c["bg"], outline=tone, width=1 * u)
                pen.text(xm, top, label, 11 * u, tone, "bold", anchor="center")
            else:
                right = max(max(X(p), X(q)) for p, q in pairs) + 14 * u
                pen.rect(right, ym - 10 * u, right + lw, ym + 10 * u, fill=c["bg"], outline=tone, width=1 * u)
                pen.text(right + lw / 2, ym, label, 11 * u, tone, "bold", anchor="center")

    def _table(self, pen, x0, y0, x1, y1, u):
        c, plan = self.c, self.plan
        cols = [("screen", 0), ("size", 0.30), ("density", 0.42), ("scale", 0.56), ("things look", 0.73)]
        width = x1 - x0
        pen.line([x0, y0, x1, y0], fill=c["ink"], width=1.4 * u)
        for name, f in cols:
            pen.text(x0 + width * f, y0 + 12 * u, name.upper(), 9.5 * u, c["soft"], "bold")
        y = y0 + 38 * u
        for m in plan.monitors:
            b, a = plan.before[m.name], plan.after[m.name]
            ref = m.name == plan.reference
            pen.line([x0, y - 8 * u, x1, y - 8 * u], fill=c["faint"], width=0.8 * u)
            pen.text(x0, y, _fit(pen, m.name, 12.5 * u, "bold", width * 0.12), 12.5 * u, c["ink"], "bold")
            pen.text(x0 + width * 0.12, y + 1 * u, _fit(pen, m.desc, 11 * u, "normal", width * 0.17), 11 * u, c["soft"])
            if m.known_size:
                pen.text(x0 + width * 0.30, y, f'{m.diagonal:.1f}"', 12.5 * u, c["ink"])
                pen.text(x0 + width * 0.42, y, f"{m.ppi:.0f} ppi", 12.5 * u, c["ink"])
            else:
                pen.text(x0 + width * 0.30, y, "set size", 12.5 * u, c["red"], "bold")
            self.hit(x0 + width * 0.30 - 4 * u, y - 6 * u, x0 + width * 0.56 - 8 * u, y + 20 * u, "size", m.name)

            sx = x0 + width * 0.56
            pen.text(sx, y, f"{b.scale:g}", 12.5 * u, c["ink"])
            if abs(a.scale - b.scale) > 1e-3:
                w = pen.measure(f"{b.scale:g}", 12.5 * u)
                pen.text(sx + w, y, f" → {a.scale:.3g}", 12.5 * u, c["blue"], "bold")

            lx = x0 + width * 0.73
            if ref:
                pen.text(lx, y, "reference", 12.5 * u, c["soft"])
            else:
                eb, ea = plan.size_error(m.name, "before"), plan.size_error(m.name)
                t1 = _pct(eb)
                pen.text(lx, y, t1, 12.5 * u, c["red"] if abs(eb) >= 3 else c["ink"])
                if abs(eb - ea) >= 0.5:
                    w = pen.measure(t1, 12.5 * u)
                    pen.text(lx + w, y, f" → {_pct(ea)}", 12.5 * u, c["blue"], "bold")
            y += 28 * u
        pen.line([x0, y - 8 * u, x1, y - 8 * u], fill=c["ink"], width=1.4 * u)

    def _block(self, pen, x0, y0, x1, y1, u):
        """Title block: the numbers that matter, and the buttons."""
        c, plan = self.c, self.plan
        pen.rect(x0, y0, x1, y1, fill=c["bg"], outline=c["ink"], width=1.6 * u)
        mid = (x0 + x1) / 2
        r1 = y0 + 62 * u
        r2 = r1 + 42 * u
        pen.line([x0, r1, x1, r1], fill=c["ink"], width=1 * u)
        pen.line([x0, r2, x1, r2], fill=c["ink"], width=1 * u)
        pen.line([mid, y0, mid, r1], fill=c["ink"], width=1 * u)

        jumps_b = [j for _, _, j, _ in plan.edges("before")]
        jumps_a = [j for _, _, j, _ in plan.edges("after")]
        sizes_b = [abs(plan.size_error(m.name, "before")) for m in plan.monitors]
        sizes_a = [abs(plan.size_error(m.name)) for m in plan.monitors]

        def stat(x, label, before, after, unit):
            pen.text(x + 12 * u, y0 + 10 * u, label, 9.5 * u, c["soft"], "bold")
            if before is None:
                pen.text(x + 12 * u, y0 + 28 * u, "—", 17 * u, c["soft"])
                return
            b_txt = "∞" if math.isinf(before) else f"{before:.0f}"
            pen.text(x + 12 * u, y0 + 28 * u, b_txt, 17 * u, c["red"] if before >= 3 else c["ink"], "bold")
            w = pen.measure(b_txt, 17 * u, "bold")
            if plan.changed:
                pen.text(x + 12 * u + w, y0 + 31 * u, f" → {after:.0f} {unit}", 13 * u, c["blue"], "bold")
            else:
                pen.text(x + 12 * u + w, y0 + 31 * u, f" {unit}", 13 * u, c["soft"])

        if jumps_b:
            worst_b = max((j if j is not None else math.inf) for j in jumps_b)
            worst_a = max((j if j is not None else math.inf) for j in jumps_a)
            stat(x0, "CURSOR JUMP", worst_b, worst_a, "mm")
        else:
            stat(x0, "CURSOR JUMP", None, None, "")
        stat(mid, "SIZE MISMATCH", max(sizes_b), max(sizes_a), "%")

        # align
        pen.text(x0 + 12 * u, r1 + 15 * u, "ALIGN", 9.5 * u, c["soft"], "bold")
        choices = ("top", "center", "bottom") if plan.arrangement == "row" else ("left", "center", "right")
        x = x0 + 70 * u
        for ch in choices:
            on = plan.align == ch
            w = pen.measure(ch, 12 * u, "bold" if on else "normal")
            if self.hover == ("align", ch) and not on:
                pen.rect(x - 6 * u, r1 + 9 * u, x + w + 6 * u, r1 + 33 * u, fill=c["hover"])
            if on:
                pen.rect(x - 6 * u, r1 + 9 * u, x + w + 6 * u, r1 + 33 * u, outline=c["ink"], width=1.2 * u)
            pen.text(x, r1 + 13 * u, ch, 12 * u, c["ink"] if on else c["soft"], "bold" if on else "normal")
            self.hit(x - 6 * u, r1 + 9 * u, x + w + 6 * u, r1 + 33 * u, "align", ch)
            x += w + 20 * u

        # buttons
        by0, by1 = r2 + 14 * u, min(r2 + 50 * u, y1 - 12 * u)
        x = x0 + 12 * u
        buttons = [("apply", "apply", True), ("export", "export", False)]
        if state.load():
            buttons.append(("undo", "undo", False))
        for kind, text, primary in buttons:
            w = pen.measure(text, 13 * u, "bold") + 34 * u
            hov = self.hover == ("button", kind)
            enabled = plan.changed or kind != "apply"
            if primary and enabled:
                pen.rect(x, by0, x + w, by1, fill=c["blue"] if hov else c["ink"])
                pen.text(x + w / 2, (by0 + by1) / 2, text, 13 * u, c["bg"], "bold", anchor="center")
            else:
                pen.rect(x, by0, x + w, by1, fill=c["hover"] if hov and enabled else c["bg"],
                         outline=c["ink"] if enabled else c["faint"], width=1.3 * u)
                pen.text(x + w / 2, (by0 + by1) / 2, text, 13 * u, c["ink"] if enabled else c["faint"], "bold", anchor="center")
            if enabled:
                self.hit(x, by0, x + w, by1, "button", kind)
            x += w + 10 * u
        if not plan.changed:
            pen.text(x1 - 12 * u, (by0 + by1) / 2, "all lined up", 11 * u, c["blue"], "bold", anchor="e")

    def _overlay(self, pen, W, H, desk, u):
        c = self.c
        self.hits = []   # nothing underneath is clickable while this is up
        kind = self.overlay[0]
        x0, y0, x1, y1 = desk
        if kind == "export":
            text = self.overlay[1]
            lines = text.rstrip("\n").splitlines()
            bw = min(x1 - x0, max(pen.measure(l, 12 * u) for l in lines + ["x" * 40]) + 60 * u)
            bh = min(y1 - y0 + 120 * u, (len(lines) * 19 + 110) * u)
        else:
            lines = []
            bw, bh = min(560 * u, x1 - x0), 150 * u
        bx0 = (W - bw) / 2
        by0 = y0 + 30 * u
        pen.rect(bx0 + 6 * u, by0 + 6 * u, bx0 + bw + 6 * u, by0 + bh + 6 * u, fill=c["faint"])
        pen.rect(bx0, by0, bx0 + bw, by0 + bh, fill=c["bg"], outline=c["ink"], width=1.6 * u)

        def button(x, label, action, primary=False):
            w = pen.measure(label, 13 * u, "bold") + 34 * u
            y = by0 + bh - 52 * u
            hov = self.hover == ("overlay", action)
            if primary:
                pen.rect(x - w, y, x, y + 34 * u, fill=c["blue"] if hov else c["ink"])
                pen.text(x - w / 2, y + 17 * u, label, 13 * u, c["bg"], "bold", anchor="center")
            else:
                pen.rect(x - w, y, x, y + 34 * u, fill=c["hover"] if hov else c["bg"], outline=c["ink"], width=1.3 * u)
                pen.text(x - w / 2, y + 17 * u, label, 13 * u, c["ink"], "bold", anchor="center")
            self.hit(x - w, y, x, y + 34 * u, "overlay", action)
            return x - w - 10 * u

        right = bx0 + bw - 18 * u
        if kind == "keep":
            left = self.overlay[1]
            pen.text(bx0 + 22 * u, by0 + 20 * u, "keep these settings?", 17 * u, c["ink"], "bold")
            pen.text(bx0 + 22 * u, by0 + 48 * u, f"going back in {left} second{'s' if left != 1 else ''} if you don't answer.",
                     12 * u, c["soft"])
            frac = left / KEEP_SECONDS
            pen.line([bx0, by0 + bh - 2 * u, bx0 + bw * frac, by0 + bh - 2 * u], fill=c["red"], width=3 * u)
            x = button(right, "keep", "keep", True)
            button(x, "go back", "revert")
        elif kind == "export":
            pen.text(bx0 + 22 * u, by0 + 18 * u, "make it stick", 17 * u, c["ink"], "bold")
            y = by0 + 52 * u
            for line in lines:
                if y > by0 + bh - 70 * u:
                    break
                pen.text(bx0 + 22 * u, y, line, 12 * u, c["ink"] if not line.startswith(("#", "--")) else c["soft"])
                y += 19 * u
            x = button(right, "copy", "copy", True)
            button(x, "close", "close")
        else:
            _, text, colour = self.overlay
            words, cur, rows = text.split(), "", []
            for wd in words:
                if pen.measure(cur + " " + wd, 12.5 * u) > bw - 44 * u:
                    rows.append(cur)
                    cur = wd
                else:
                    cur = (cur + " " + wd).strip()
            rows.append(cur)
            for i, r in enumerate(rows[:4]):
                pen.text(bx0 + 22 * u, by0 + 22 * u + i * 20 * u, r, 12.5 * u, c[colour] if i == 0 else c["ink"],
                         "bold" if i == 0 else "normal")
            button(right, "ok", "close", True)


def _crossing_heights(plan, a, b, which, by, fracs=(0.2, 0.5, 0.8)):
    """Physical heights (mm, as drawn) where the cursor leaves a and enters b."""
    from .solve import extent, unit_mm
    spots = plan.after if which == "after" else plan.before
    sa, sb = spots[a.name], spots[b.name]
    wa, ha = extent(a, sa.scale, plan.space)
    wb, hb = extent(b, sb.scale, plan.space)
    ua, ub = unit_mm(a, sa.scale, plan.space), unit_mm(b, sb.scale, plan.space)
    _, la, ba, _, _ = by[a.name]
    _, lb, bb, _, _ = by[b.name]
    out = []
    if plan.arrangement == "row":
        if abs(sa.x + wa - sb.x) > 2:
            return None
        lo, hi = max(sa.y, sb.y), min(sa.y + ha, sb.y + hb)
        if hi <= lo:
            return None
        for f in fracs:
            v = lo + (hi - lo) * f
            out.append((ba + (sa.y + ha - v) * ua, bb + (sb.y + hb - v) * ub))
    else:
        if abs(sa.y + ha - sb.y) > 2:
            return None
        lo, hi = max(sa.x, sb.x), min(sa.x + wa, sb.x + wb)
        if hi <= lo:
            return None
        for f in fracs:
            v = lo + (hi - lo) * f
            out.append((la + (v - sa.x) * ua, lb + (v - sb.x) * ub))
    return out


def _arrow(x, y, angle, u):
    a = math.radians(angle)
    L, Wd = 8 * u, 4 * u
    bx, by = x - L * math.cos(a), y - L * math.sin(a)
    px, py = -math.sin(a) * Wd, math.cos(a) * Wd
    return [x, y, bx + px, by + py, bx - px, by - py]


def _fit(pen, text, size, weight, width):
    if pen.measure(text, size, weight) <= width:
        return text
    while text and pen.measure(text + "…", size, weight) > width:
        text = text[:-1]
    return text + "…"


def _pct(v):
    if abs(v) < 1.5:
        return "same"
    return f"{abs(v):.0f}% {'bigger' if v > 0 else 'smaller'}"


# ------------------------------------------------------------------- Tk side

class TkPen:
    def __init__(self, canvas, family):
        import tkinter.font as tkfont
        self.cv = canvas
        self.family = family
        self._fonts = {}
        self._tkfont = tkfont

    def font(self, size, weight="normal"):
        key = (round(size), weight)
        if key not in self._fonts:
            self._fonts[key] = self._tkfont.Font(family=self.family, size=-max(1, round(size)), weight=weight)
        return self._fonts[key]

    def measure(self, text, size, weight="normal"):
        return self.font(size, weight).measure(text)

    def rect(self, x0, y0, x1, y1, fill=None, outline=None, width=1, dash=None):
        self.cv.create_rectangle(x0, y0, x1, y1, fill=fill or "", outline=outline or "",
                                 width=width if outline else 0, dash=dash or "")

    def line(self, pts, fill, width=1, dash=None):
        self.cv.create_line(*pts, fill=fill, width=width, dash=dash or "", capstyle="round", joinstyle="round")

    def poly(self, pts, fill, outline=None):
        self.cv.create_polygon(*pts, fill=fill, outline=outline or "")

    def oval(self, x0, y0, x1, y1, fill=None, outline=None, width=1):
        self.cv.create_oval(x0, y0, x1, y1, fill=fill or "", outline=outline or "", width=width)

    def text(self, x, y, s, size, fill, weight="normal", anchor="nw"):
        self.cv.create_text(x, y, text=s, fill=fill, font=self.font(size, weight), anchor=anchor)


def pick_font(families) -> str:
    have = set(families)
    for f in FONTS:
        if f in have:
            return f
    return "TkFixedFont"


class App:
    def __init__(self, root, scene: Scene):
        import tkinter as tk
        self.root = root
        self.scene = scene
        self.u = max(1.0, root.winfo_fpixels("1i") / 96) if sys.platform == "win32" else 1.0
        self.cv = tk.Canvas(root, highlightthickness=0, bd=0, bg=scene.c["bg"])
        self.cv.pack(fill="both", expand=True)
        import tkinter.font as tkfont
        self.pen = TkPen(self.cv, pick_font(tkfont.families(root)))
        self.anim = None
        self.drag = None
        self.keep_job = None
        self.saved = None

        self.cv.bind("<Configure>", lambda e: self.redraw())
        self.cv.bind("<Motion>", self.on_move)
        self.cv.bind("<Leave>", lambda e: self.set_hover(None))
        self.cv.bind("<ButtonPress-1>", self.on_press)
        self.cv.bind("<B1-Motion>", self.on_drag)
        self.cv.bind("<ButtonRelease-1>", self.on_release)
        self.cv.bind("<Double-Button-1>", self.on_double)
        root.bind("<space>", lambda e: self.animate_to(0.0 if self.scene.view > 0.5 else 1.0))
        root.bind("<Escape>", lambda e: self.close_overlay())
        root.bind("<Control-q>", lambda e: root.destroy())

    # drawing

    def redraw(self):
        self.cv.delete("all")
        self.scene.draw(self.pen, self.cv.winfo_width(), self.cv.winfo_height(), self.u)

    def animate_to(self, target):
        start, t0 = self.scene.view, time.time()
        if abs(start - target) < 1e-3:
            return

        def step():
            p = min(1.0, (time.time() - t0) / 0.45)
            self.scene.view = start + (target - start) * p
            self.redraw()
            self.anim = self.root.after(16, step) if p < 1 else None

        if self.anim:
            self.root.after_cancel(self.anim)
        step()

    # events

    def find(self, x, y):
        for x0, y0, x1, y1, kind, payload in reversed(self.scene.hits):
            if x0 <= x <= x1 and y0 <= y <= y1:
                return kind, payload
        return None

    def set_hover(self, h):
        if h != self.scene.hover:
            self.scene.hover = h
            self.redraw()

    def on_move(self, e):
        h = self.find(e.x, e.y)
        self.cv.configure(cursor={"screen": "fleur"}.get(h[0], "hand2") if h else "")
        self.set_hover(h)

    def on_press(self, e):
        h = self.find(e.x, e.y)
        self.drag = None
        if h and h[0] == "screen":
            name = h[1]
            self.drag = {"name": name, "x": e.x, "y": e.y, "start": self.scene.opts.offsets.get(name, 0.0), "moved": False}

    def on_drag(self, e):
        d = self.drag
        if not d:
            return
        row = self.scene.plan.arrangement == "row"
        delta = (d["y"] - e.y) if row else (e.x - d["x"])
        if abs(delta) > 3:
            d["moved"] = True
        if d["moved"]:
            mm = round(d["start"] + delta / self.scene.k)
            self.scene.opts.offsets[d["name"]] = mm
            self.scene.resolve()
            self.redraw()

    def on_release(self, e):
        d, self.drag = self.drag, None
        if d and d["moved"]:
            return
        h = self.find(e.x, e.y)
        if not h:
            return
        kind, payload = h
        s = self.scene
        if kind == "screen":
            s.opts.reference = payload
            s.resolve()
        elif kind == "theme":
            s.theme = payload
            self.cv.configure(bg=s.c["bg"])
        elif kind == "view":
            self.animate_to(payload)
        elif kind == "align":
            s.opts.align = payload
            s.resolve()
        elif kind == "size":
            self.ask_size(payload)
        elif kind == "button":
            getattr(self, "do_" + payload)()
        elif kind == "overlay":
            getattr(self, "ov_" + payload)()
        self.redraw()

    def on_double(self, e):
        h = self.find(e.x, e.y)
        if h and h[0] == "screen":
            self.scene.opts.offsets.pop(h[1], None)
            self.scene.resolve()
            self.redraw()

    def ask_size(self, name):
        from tkinter import simpledialog
        m = next(m for m in self.scene.monitors if m.name == name)
        text = simpledialog.askstring("trueinch", f"How big is {m.desc}?\n(27in, 23.8, or 597x336mm)", parent=self.root)
        if not text:
            return
        try:
            m.width_mm, m.height_mm = parse_size(text, (m.width, m.height))
        except ValueError as err:
            self.message(str(err))
            return
        self.scene.resolve()

    def message(self, text, colour="red"):
        self.scene.overlay = ("msg", text, colour)
        self.redraw()

    # actions

    def do_apply(self):
        s = self.scene
        self.saved = [type(m).from_dict(m.to_dict()) for m in s.monitors]
        state.save(self.saved)
        try:
            s.backend.apply(s.plan)
        except Unsupported as err:
            self.message(str(err))
            return
        except Exception as err:
            self.message(f"that went wrong: {err}. putting it back.")
            self.put_back()
            return
        s.overlay = ("keep", KEEP_SECONDS)
        self.tick_keep()

    def tick_keep(self):
        s = self.scene
        if not s.overlay or s.overlay[0] != "keep":
            return
        left = s.overlay[1]
        if left <= 0:
            self.ov_revert()
            return
        self.redraw()

        def later():
            if s.overlay and s.overlay[0] == "keep":
                s.overlay = ("keep", left - 1)
                self.tick_keep()

        self.keep_job = self.root.after(1000, later)

    def _cancel_keep(self):
        if self.keep_job:
            self.root.after_cancel(self.keep_job)
            self.keep_job = None

    def ov_keep(self):
        self._cancel_keep()
        s = self.scene
        s.overlay = None
        self.reload()
        notes = s.backend.notes(s.plan)
        if notes:
            self.message("kept. " + " ".join(notes), "blue")

    def ov_revert(self):
        self._cancel_keep()
        self.scene.overlay = None
        self.put_back()

    def put_back(self):
        s = self.scene
        try:
            s.backend.apply(restore(s.backend.monitors(), self.saved or s.monitors, s.backend))
        except Exception as err:
            self.message(f"couldn't put it back: {err}")
        self.reload()

    def do_undo(self):
        saved = state.load()
        if not saved:
            return
        s = self.scene
        try:
            s.backend.apply(restore(s.backend.monitors(), saved, s.backend))
        except Exception as err:
            self.message(str(err))
            return
        self.reload()

    def do_export(self):
        s = self.scene
        try:
            text = s.backend.export(s.plan)
        except Unsupported as err:
            self.message(str(err))
            return
        s.overlay = ("export", text)

    def ov_copy(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.scene.overlay[1])
        self.scene.overlay = None

    def ov_close(self):
        self.close_overlay()

    def close_overlay(self):
        if self.scene.overlay and self.scene.overlay[0] == "keep":
            self.ov_revert()
        self.scene.overlay = None
        self.redraw()

    def reload(self):
        s = self.scene
        sizes = {m.name: (m.width_mm, m.height_mm) for m in s.monitors}
        s.monitors = s.backend.monitors()
        for m in s.monitors:
            if not m.known_size and m.name in sizes:
                m.width_mm, m.height_mm = sizes[m.name]
        s.view = 0.0
        s.resolve()
        self.redraw()


def run(args=None) -> int:
    import tkinter as tk
    from .backends.windows import dpi_aware
    from .cli import load, options

    dpi_aware()
    try:
        backend, mons = load(args)
    except Unsupported as err:
        print(err, file=sys.stderr)
        return 2
    scene = Scene(backend, mons, options(args))

    root = tk.Tk()
    root.title("trueinch")
    u = max(1.0, root.winfo_fpixels("1i") / 96) if sys.platform == "win32" else 1.0
    root.geometry(f"{int(1120 * u)}x{int(740 * u)}")
    root.minsize(int(880 * u), int(600 * u))
    App(root, scene)
    root.mainloop()
    return 0


def main() -> int:
    """Entry point for the `trueinch-gui` launcher (no console window on Windows)."""
    from .cli import parser
    return run(parser().parse_args(["gui"] + sys.argv[1:]))
