"""Render the GUI to a PNG without opening a window. Used for the README.

    python tools/shot.py docs/desk.png --demo desk [--theme blueprint] [--view 1]

Needs Pillow and a monospace TTF (found through fc-match). The app itself
doesn't need either.
"""

import argparse
import math
import os
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from trueinch import backends  # noqa: E402
from trueinch.gui import Scene  # noqa: E402
from trueinch.model import parse_length  # noqa: E402
from trueinch.solve import Options  # noqa: E402

ANCHOR = {"nw": "la", "n": "ma", "ne": "ra", "w": "lm", "center": "mm", "e": "rm", "sw": "ld", "s": "md", "se": "rd"}


def font_file(weight):
    style = ":bold" if weight == "bold" else ":regular"
    for fam in ("JetBrains Mono", "JetBrainsMono Nerd Font", "DejaVu Sans Mono"):
        path = subprocess.run(["fc-match", "-f", "%{file}", fam + style], capture_output=True, text=True).stdout
        if path and fam.split()[0].lower() in os.path.basename(path).lower():
            return path
    return path


class PilPen:
    def __init__(self, img):
        self.d = ImageDraw.Draw(img)
        self.files = {w: font_file(w) for w in ("normal", "bold")}
        self.cache = {}

    def font(self, size, weight="normal"):
        key = (round(size), weight)
        if key not in self.cache:
            self.cache[key] = ImageFont.truetype(self.files[weight], max(1, round(size)))
        return self.cache[key]

    def measure(self, text, size, weight="normal"):
        return self.d.textlength(text, font=self.font(size, weight))

    def rect(self, x0, y0, x1, y1, fill=None, outline=None, width=1, dash=None):
        self.d.rectangle([min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)], fill=fill,
                         outline=outline, width=max(1, round(width)) if outline else 0)

    def line(self, pts, fill, width=1, dash=None):
        xy = list(zip(pts[::2], pts[1::2]))
        w = max(1, round(width))
        if not dash:
            self.d.line(xy, fill=fill, width=w, joint="curve")
            return
        on, off = dash[0] * w * 1.5, dash[1] * w * 1.5
        for (ax, ay), (bx, by) in zip(xy, xy[1:]):
            L = math.hypot(bx - ax, by - ay)
            t = 0.0
            while t < L:
                e = min(t + on, L)
                self.d.line([(ax + (bx - ax) * t / L, ay + (by - ay) * t / L),
                             (ax + (bx - ax) * e / L, ay + (by - ay) * e / L)], fill=fill, width=w)
                t = e + off

    def poly(self, pts, fill, outline=None):
        self.d.polygon(list(zip(pts[::2], pts[1::2])), fill=fill, outline=outline)

    def oval(self, x0, y0, x1, y1, fill=None, outline=None, width=1):
        self.d.ellipse([x0, y0, x1, y1], fill=fill, outline=outline, width=max(1, round(width)))

    def text(self, x, y, s, size, fill, weight="normal", anchor="nw"):
        self.d.text((x, y), s, fill=fill, font=self.font(size, weight), anchor=ANCHOR[anchor])


def main():
    p = argparse.ArgumentParser()
    p.add_argument("out")
    p.add_argument("--demo", default="desk")
    p.add_argument("--theme", default="paper")
    p.add_argument("--view", type=float, default=0.0)
    p.add_argument("--size", default="1120x740")
    p.add_argument("--scale", type=int, default=2, help="pixel density of the output")
    p.add_argument("--offset", action="append", default=[])
    p.add_argument("--overlay", choices=["keep", "export"])
    p.add_argument("--animate", action="store_true", help="write a looping gif of now -> after")
    a = p.parse_args()

    backend = backends.demo(a.demo)
    opts = Options(offsets={k: parse_length(v) for k, v in (o.split("=") for o in a.offset)})
    scene = Scene(backend, backend.monitors(), opts, a.theme)
    scene.view = a.view
    if a.overlay == "keep":
        scene.overlay = ("keep", 11)
    elif a.overlay == "export":
        scene.overlay = ("export", backend.export(scene.plan))

    W, H = map(int, a.size.split("x"))
    ss = a.scale * 2   # draw big, shrink for smooth edges

    def frame(view):
        scene.view = view
        img = Image.new("RGB", (W * ss, H * ss))
        scene.draw(PilPen(img), W * ss, H * ss, ss)
        return img.resize((W * a.scale, H * a.scale), Image.LANCZOS)

    if not a.animate:
        frame(a.view).save(a.out)
        print(a.out)
        return

    steps = 14
    views = [0.0] + [i / steps for i in range(1, steps)] + [1.0] + [1 - i / steps for i in range(1, steps)]
    hold = {0: 1600, steps: 2200}
    frames = [frame(v) for v in views]
    durations = [hold.get(i, 40) for i in range(len(views))]
    # one palette for every frame, built from both ends so red and blue survive
    both = Image.new("RGB", (frames[0].width * 2, frames[0].height))
    both.paste(frames[0], (0, 0))
    both.paste(frames[steps], (frames[0].width, 0))
    pal = both.quantize(colors=192, method=Image.MAXCOVERAGE)
    frames = [f.quantize(palette=pal, dither=Image.NONE) for f in frames]
    frames[0].save(a.out, save_all=True, append_images=frames[1:], duration=durations, loop=0, optimize=True)
    print(a.out)


if __name__ == "__main__":
    main()
