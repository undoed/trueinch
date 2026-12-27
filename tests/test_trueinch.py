import io
import json
import os
import unittest
from contextlib import redirect_stdout
from unittest import mock

from trueinch import backends, edid
from trueinch.backends.base import snap_divisor
from trueinch.backends.hyprland import Hyprland
from trueinch.backends.windows import Windows
from trueinch.cli import main
from trueinch.model import Monitor, parse_length, parse_size
from trueinch.solve import Options, extent, solve

HERE = os.path.dirname(__file__)


def demo(name="desk"):
    b = backends.demo(name)
    return b, b.monitors()


class Edid(unittest.TestCase):
    def test_real_panel(self):
        with open(os.path.join(HERE, "hkc_g2511p.edid"), "rb") as f:
            info = edid.parse(f.read())
        self.assertEqual(info["vendor"], "HKC")
        self.assertAlmostEqual(info["width_mm"], 540, delta=20)
        self.assertAlmostEqual(info["height_mm"], 310, delta=20)

    def test_garbage(self):
        self.assertIsNone(edid.parse(b"nope"))

    def test_aspect_ratio_is_not_a_size(self):
        self.assertFalse(edid.plausible(160, 90))
        self.assertEqual(edid.pick_size((160, 90), (0, 0)), (0, 0))


class Sizes(unittest.TestCase):
    def test_diagonal(self):
        w, h = parse_size("27in", (3840, 2160))
        self.assertAlmostEqual(w, 597.7, delta=1)
        self.assertAlmostEqual(h, 336.2, delta=1)

    def test_bare_number_is_inches(self):
        self.assertEqual(parse_size("24", (1920, 1080)), parse_size('24"', (1920, 1080)))

    def test_wxh(self):
        self.assertEqual(parse_size("59.7x33.6cm", (1, 1)), (597.0, 336.0))

    def test_length(self):
        self.assertEqual(parse_length("4cm"), 40)
        self.assertEqual(parse_length("70", "cm"), 700)


class Solve(unittest.TestCase):
    def check_fixed(self, plan, jump=6, size=3):
        for _, _, mean, _ in plan.edges("after"):
            self.assertIsNotNone(mean)
            self.assertLess(mean, jump)
        for m in plan.monitors:
            self.assertLess(abs(plan.size_error(m.name)), size)

    def test_every_demo_gets_fixed(self):
        for name in backends.DEMOS:
            with self.subTest(name):
                b, mons = demo(name)
                self.check_fixed(solve(mons, b))

    def test_reference_keeps_its_scale(self):
        b, mons = demo()
        plan = solve(mons, b, Options(reference="HDMI-A-1"))
        self.assertEqual(plan.after["HDMI-A-1"].scale, 1.0)
        self.assertGreater(plan.after["DP-1"].scale, 1.5)
        # 1.75 would be perfect but doesn't divide 3840x2160, so 1.67 it is
        self.check_fixed(plan, jump=10, size=6)

    def test_no_gaps(self):
        b, mons = demo("three")
        plan = solve(mons, b)
        order = sorted(mons, key=lambda m: plan.after[m.name].x)
        for a, c in zip(order, order[1:]):
            w, _ = extent(a, plan.after[a.name].scale, plan.space)
            self.assertEqual(plan.after[a.name].x + w, plan.after[c.name].x)

    def test_offset_moves_the_screen_up(self):
        b, mons = demo()
        flat = solve(mons, b)
        raised = solve(mons, b, Options(offsets={"HDMI-A-1": 40}))
        self.assertLess(raised.after["HDMI-A-1"].y, flat.after["HDMI-A-1"].y)
        self.check_fixed(raised)

    def test_further_away_means_bigger(self):
        b, mons = demo("three")
        near = solve(mons, b)
        far = solve(mons, b, Options(distances={"DP-1": 600, "HDMI-A-1": 900}))
        self.assertGreater(far.after["HDMI-A-1"].scale, near.after["HDMI-A-1"].scale)

    def test_already_fine(self):
        b, mons = demo()
        b.apply(solve(mons, b))
        self.assertFalse(solve(b.monitors(), b).changed)

    def test_one_screen(self):
        m = Monitor("DP-1", "x", 1920, 1080, 60, 0, 0, 1.0, 527, 296)
        plan = solve([m], backends.Fake([m]))
        self.assertFalse(plan.changed)
        self.assertEqual(plan.edges(), [])


class Snapping(unittest.TestCase):
    def test_hyprland_scales_give_whole_pixels(self):
        for w, h in [(1920, 1080), (2560, 1440), (3840, 2160), (3440, 1440), (2880, 1920), (1366, 768)]:
            m = Monitor("x", "x", w, h, 60, 0, 0, 1, 500, 300)
            for want in (0.8, 1.1, 1.3, 1.6, 1.87, 2.4):
                s = snap_divisor(m, want)
                for v in (s * 120, w / s, h / s):
                    self.assertLess(abs(v - round(v)), 1e-3, msg=f"{w}x{h} @ {s}")

    def test_windows_steps(self):
        m = Monitor("x", "x", 3840, 2160, 60, 0, 0, 1.5, 597, 336, extra={"max": 3.0})
        self.assertEqual(Windows().snap(m, 1.6), 1.5)
        self.assertEqual(Windows().snap(m, 1.7), 1.75)
        self.assertEqual(Windows().snap(m, 9), 3.0)

    def test_windows_primary_stays_at_origin(self):
        mons = [Monitor(**{**m.to_dict(), "primary": m.name == "HDMI-A-1"}) for m in backends.DEMOS["desk"]]
        fake = backends.Fake(mons)
        fake.space, fake.primary_at_origin = "device", True
        fake.snap = Windows().snap
        plan = solve(fake.monitors(), fake)
        self.assertEqual((plan.after["HDMI-A-1"].x, plan.after["HDMI-A-1"].y), (0, 0))


class Exports(unittest.TestCase):
    def test_hyprland_both_syntaxes(self):
        b, mons = demo()
        for m in mons:
            m.extra["description"] = f"Some {m.name}"
        plan = solve(mons, b)
        conf = Hyprland().export(plan, "hyprland-conf")
        lua = Hyprland().export(plan, "hyprland-lua")
        self.assertIn("monitor = desc:Some DP-1, 3840x2160@60, 0x0, 1.5", conf)
        self.assertIn('output   = "desc:Some HDMI-A-1",', lua)

    def test_hyprland_apply_commands(self):
        b, mons = demo()
        plan = solve(mons, b)
        with mock.patch("trueinch.backends.hyprland.run") as run, \
                mock.patch("trueinch.backends.hyprland.uses_lua", return_value=False):
            Hyprland().apply(plan)
        args = [c.args for c in run.call_args_list]
        self.assertEqual(args[1][:3], ("hyprctl", "keyword", "monitor"))
        self.assertTrue(args[1][3].startswith("HDMI-A-1, 1920x1080@60, 2560x"))


class Cli(unittest.TestCase):
    def run_cli(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(list(args))
        return code, out.getvalue()

    def test_show(self):
        code, out = self.run_cli("--demo", "--color", "never")
        self.assertEqual(code, 0)
        self.assertIn("cursor jumps 62 mm", out)
        self.assertIn("597 mm", out)

    def test_json(self):
        code, out = self.run_cli("--demo", "three", "--json")
        data = json.loads(out)
        self.assertEqual(len(data["screens"]), 3)
        self.assertTrue(all(e["jump_mm_after"] < 6 for e in data["edges"]))

    def test_export(self):
        code, out = self.run_cli("export", "--demo")
        self.assertIn("monitor = HDMI-A-1", out)


class WindowsStructs(unittest.TestCase):
    """Sizes from the Windows SDK. wchar_t is 4 bytes off Windows, so swap it for 2."""

    def size(self, st):
        import ctypes

        def fix(t):
            if getattr(t, "_type_", None) is ctypes.c_wchar:
                return ctypes.c_uint16 * t._length_
            if isinstance(t, type) and issubclass(t, ctypes.Structure):
                return type(t.__name__, (ctypes.Structure,), {"_fields_": [(n, fix(x)) for n, x in t._fields_]})
            return t

        return ctypes.sizeof(fix(st))

    def test_sizes(self):
        from trueinch.backends import windows as w
        for st, want in [(w.DEVMODEW, 220), (w.PATH_INFO, 72), (w.MODE_INFO, 64), (w.TARGET_NAME, 420),
                         (w.SOURCE_NAME, 84), (w.DPI_GET, 32), (w.DPI_SET, 24)]:
            self.assertEqual(self.size(st), want, st.__name__)


if __name__ == "__main__":
    unittest.main()
