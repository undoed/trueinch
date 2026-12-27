from __future__ import annotations

import argparse
import json
import os
import sys
import time

from . import __version__, backends, draw, state
from .backends import Unsupported
from .model import parse_length, parse_size
from .solve import Options, restore, solve

USAGE = """\
trueinch [command] [options]

  (nothing)        show your screens and what's off
  apply            fix it, then ask if you want to keep it
  undo             go back to how it was before the last apply
  export [format]  print config that makes it stick after a reboot
  gui              same thing, with a window
"""

EPILOG = """\
examples:
  trueinch --demo                     see it on a made up desk
  trueinch apply --ref DP-1           keep DP-1 as is, fit the rest to it
  trueinch --offset HDMI-A-1=4cm      that screen sits 4 cm higher
  trueinch --distance DP-1=80cm       that one is further away, make it bigger
  trueinch export kanshi >> ~/.config/kanshi/config
"""


def _pairs(values: list[str], what: str) -> dict[str, str]:
    out = {}
    for v in values or []:
        if "=" not in v:
            raise SystemExit(f"{what} wants NAME=VALUE, got {v!r}")
        k, _, val = v.partition("=")
        out[k.strip()] = val.strip()
    return out


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="trueinch", usage=USAGE, epilog=EPILOG,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", nargs="?", default="show",
                   choices=["show", "apply", "undo", "export", "gui"], help=argparse.SUPPRESS)
    p.add_argument("format", nargs="?", help=argparse.SUPPRESS)
    p.add_argument("--ref", metavar="NAME", help="screen whose size everything else matches")
    p.add_argument("--align", choices=["top", "center", "bottom", "left", "right"],
                   help="which edges line up on the desk (default: bottom)")
    p.add_argument("--offset", action="append", metavar="NAME=LEN",
                   help="screen sits this much higher (or further right, if stacked). 2cm, 15mm, 1in")
    p.add_argument("--distance", action="append", metavar="NAME=LEN",
                   help="how far the screen is from your eyes. 70cm. bare numbers are cm")
    p.add_argument("--size", action="append", metavar="NAME=SIZE",
                   help="override a size the screen lies about. 27in or 597x336mm")
    p.add_argument("--ppi", type=float, metavar="N",
                   help="aim for N logical pixels per inch everywhere instead of matching a screen")
    p.add_argument("--demo", nargs="?", const="desk", metavar="NAME",
                   help="pretend screens: " + ", ".join(backends.DEMOS))
    p.add_argument("--json", action="store_true", help="machine readable")
    p.add_argument("--yes", "-y", action="store_true", help="apply without asking to keep it")
    p.add_argument("--timeout", type=int, default=15, metavar="S", help="seconds before apply reverts (15)")
    p.add_argument("--color", choices=["auto", "always", "never"], default="auto")
    p.add_argument("--version", action="version", version=f"trueinch {__version__}")
    return p


def options(a) -> Options:
    return Options(
        reference=a.ref,
        align=a.align,
        offsets={k: parse_length(v) for k, v in _pairs(a.offset, "--offset").items()},
        distances={k: parse_length(v, "cm") for k, v in _pairs(a.distance, "--distance").items()},
        ppi=a.ppi,
    )


def load(a):
    backend = backends.demo(a.demo) if a.demo else backends.detect()
    mons = backend.monitors()
    if not mons:
        raise SystemExit("no screens found. that's a new one")
    sizes = _pairs(a.size, "--size")
    for m in mons:
        if m.name in sizes:
            m.width_mm, m.height_mm = parse_size(sizes[m.name], (m.width, m.height))
    return backend, mons


def ask_keep(timeout: int, ink) -> bool:
    """Keep or revert, like the OS does after a resolution change."""
    if sys.platform == "win32":
        import msvcrt
        end = time.time() + timeout
        while time.time() < end:
            left = int(end - time.time()) + 1
            print(f"\r  keep it? [y/N]  reverting in {left:>2}s ", end="", flush=True)
            if msvcrt.kbhit():
                ch = msvcrt.getwch()
                print()
                return ch.lower() == "y"
            time.sleep(0.1)
        print()
        return False

    import select
    end = time.time() + timeout
    while True:
        left = end - time.time()
        if left <= 0:
            print()
            return False
        print(f"\r  keep it? [y/N]  reverting in {int(left) + 1:>2}s ", end="", flush=True)
        ready, _, _ = select.select([sys.stdin], [], [], min(1.0, left))
        if ready:
            return sys.stdin.readline().strip().lower() in ("y", "yes")


def as_json(plan, backend) -> str:
    return json.dumps({
        "backend": backend.name,
        "reference": plan.reference,
        "arrangement": plan.arrangement,
        "align": plan.align,
        "screens": [
            {
                **m.to_dict(),
                "ppi": round(m.ppi, 1),
                "diagonal_in": round(m.diagonal, 1),
                "after": vars(plan.after[m.name]),
                "size_error_pct": {"before": round(plan.size_error(m.name, "before"), 1),
                                   "after": round(plan.size_error(m.name), 1)},
            }
            for m in plan.monitors
        ],
        "edges": [
            {"between": [a, b], "jump_mm_before": jb, "jump_mm_after": ja}
            for (a, b, jb, _), (_, _, ja, _) in zip(plan.edges("before"), plan.edges("after"))
        ],
    }, indent=2)


def _utf8_out() -> None:
    # Windows pipes default to cp1252, which has no box-drawing characters
    for stream in (sys.stdout, sys.stderr):
        enc = (getattr(stream, "encoding", None) or "").lower().replace("-", "")
        if enc != "utf8" and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def main(argv: list[str] | None = None) -> int:
    _utf8_out()
    a = parser().parse_args(argv)
    ink = draw.ink_for(force={"always": True, "never": False}.get(a.color))

    if a.command == "gui":
        from .gui import run as run_gui
        return run_gui(a)

    try:
        backend, mons = load(a)
    except Unsupported as e:
        print(e, file=sys.stderr)
        return 2

    if a.command == "undo":
        saved = state.load()
        if not saved:
            print("nothing to undo.")
            return 1
        backend.apply(restore(mons, saved, backend))
        print("  put back how it was.")
        return 0

    plan = solve(mons, backend, options(a))

    if a.command == "export":
        try:
            sys.stdout.write(backend.export(plan, a.format))
        except Unsupported as e:
            print(e, file=sys.stderr)
            return 2
        return 0

    if a.json:
        print(as_json(plan, backend))
        return 0

    print("\n".join(draw.report(plan, backend.name, ink)))

    if a.command != "apply":
        if plan.changed and len(mons) > 1:
            print(ink.dim("  trueinch apply  to fix it") + "\n")
        return 0

    if not plan.changed:
        print("  already lined up, nothing to do.\n")
        return 0
    if not a.yes and not sys.stdin.isatty():
        print("  not a terminal, so I can't ask if it looks right. pass --yes if you're sure.", file=sys.stderr)
        return 1

    state.save(mons)
    try:
        backend.apply(plan)
    except Unsupported as e:
        print(f"  {e}", file=sys.stderr)
        return 2
    except Exception as e:  # half applied is worse than not applied
        print(f"  that went wrong ({e}), putting it back.", file=sys.stderr)
        backend.apply(restore(backend.monitors(), mons, backend))
        return 1

    if not a.yes and not ask_keep(a.timeout, ink):
        backend.apply(restore(backend.monitors(), mons, backend))
        print("  reverted.\n")
        return 0

    print("  done. " + ink.dim("`trueinch undo` puts it back."))
    for note in backend.notes(plan):
        print(ink.dim("  " + note))
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
