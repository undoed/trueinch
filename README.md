<p align="center"><img src="docs/morph.gif" width="840" alt="trueinch showing two monitors: a window is 18% bigger on the 1080p screen and the cursor jumps 62 mm at the edge, then the same desk after the fix"></p>

# trueinch

You have a 27" 4K screen next to a 24" 1080p one. Drag a window across and it
gets a fifth bigger. Move the mouse from one to the other and it comes out 6 cm
higher than where it went in. Every OS shrugs and gives you a scale dropdown and
some rectangles to drag around until it feels about right.

The thing is, your monitors already tell the computer exactly how big they are.
trueinch reads that and:

1. **matches the scale** so one logical pixel is the same number of millimetres
   on every screen. A window is the same real size wherever you put it.
2. **lines the layout up with your desk**, so when the cursor leaves one screen
   it enters the next at the same height.

It runs on Linux (Hyprland, Sway, KDE Plasma, X11) and Windows. There's a CLI
and a window. No dependencies beyond Python.

## Install

```sh
pipx install git+https://github.com/undoed/trueinch
```

On Windows you can skip Python and grab `trueinch-gui-…-windows.exe` from the
[releases](https://github.com/undoed/trueinch/releases). Arch users have a
PKGBUILD in [`packaging/aur`](packaging/aur/PKGBUILD).

The window needs Tk. The python.org installer for Windows ships with it; on Arch it's
`pacman -S tk`, on Debian/Ubuntu `apt install python3-tk`.

## Use

```
trueinch            look at what's wrong
trueinch apply      fix it, then 15 s to say "keep" or it goes back
trueinch undo       back to how it was before the last apply
trueinch export     config that makes it survive a reboot
trueinch gui        the same, with a window
```

Here's what it prints for the desk in the gif:

```
  trueinch  2 screens · demo

  ┌────────────────────────────────────────┐
  │ DP-1 *                                 │ ┌───────────────────────────────────┐
  │ LG 27UL850                             │ │ HDMI-A-1                          │
  │ 27.0"  163 ppi                         │ │ Dell P2419H                       │
  │                                        │ │ 23.8"  93 ppi                     │
  │                                        │ │                                   │
  │                                        │ │                                   │
  │                                        │ │                                   │
  │                                        │ │                                   │
  │                                        │ │                                   │
  └────────────────────────────────────────┘ └───────────────────────────────────┘
  ▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔
  ├──────────────── 597 mm ────────────────┤ ├───────────── 527 mm ──────────────┤

             scale            text looks
  DP-1       1.5              reference
  HDMI-A-1   1 → 0.833        18% bigger → 2% smaller

  DP-1 ↔ HDMI-A-1        cursor jumps 62 mm → 3 mm
```

`trueinch --demo` shows this without touching anything. There are a few made
up desks to try: `--demo laptop`, `--demo three`.

### Telling it about your desk

It assumes the bottom edges of your screens are level, which is what most desks
look like. When that's not true:

| flag | meaning |
| --- | --- |
| `--offset HDMI-A-1=4cm` | that screen sits 4 cm higher (negative is lower, laptops usually are) |
| `--align top` / `center` | line up tops or middles instead of bottoms |
| `--ref DP-1` | keep that screen exactly as it is and fit the others to it |
| `--distance DP-1=90cm` | that one is further away, so make it bigger to look the same |
| `--size DP-2=27in` | the screen reports a wrong size (TVs and projectors love this) |
| `--ppi 110` | forget matching, aim for this density everywhere |

In the window you just drag a screen up or down to where it actually is and
click the one you want everything matched to.

<p align="center"><img src="docs/blueprint.png" width="840" alt="the window in its blueprint theme, three screens, one rotated"></p>

## What works where

| | reads | applies | sticks after reboot |
| --- | --- | --- | --- |
| Windows 10 / 11 | yes | scale and position | yes, Windows saves it |
| Hyprland (Lua or hyprlang config) | yes | `hyprctl` | paste `trueinch export` into your config |
| Sway | yes | `swaymsg` | `trueinch export`, or `trueinch export kanshi` |
| KDE Plasma 6, Wayland | yes | `kscreen-doctor` | yes, Plasma saves it |
| X11 | yes | `xrandr --scale` | `trueinch export`, plus Xft.dpi |
| GNOME, Wayland | not yet | | |

GNOME is next. If you want it sooner, Mutter's `DisplayConfig` D-Bus interface
is where it would go and a PR is very welcome.

## How it works

A monitor's EDID says how many millimetres wide the panel is. Divide the pixel
count by that and you get its density, *d* pixels per mm. With a scale *s*, one
logical pixel covers *s / d* mm. trueinch keeps that number from your reference
screen and gives every other screen the scale that hits the same number:

```
s_other = d_other × (s_ref / d_ref)
```

Then it rounds to a scale your system will actually accept. Hyprland wants
multiples of 1/120 that divide the resolution evenly, Windows wants 100, 125,
150 and so on. It tells you how far off the rounding leaves you.

For the layout it works out where each screen physically sits (bottoms level,
plus whatever offsets you gave it), converts those millimetres into logical
pixels, and places the screens edge to edge. The "cursor jumps" number comes
from walking down the shared edge and comparing, on both sides, how high above
the desk that row of pixels really is.

## Things to know

- It's only as right as the EDID. trueinch ignores the obvious lies (a lot of
  TVs report "16 × 9 cm") and asks you instead; `--size` fixes the rest.
- Matching a sharp screen to a blurry one can push the blurry one below 1x,
  which looks slightly soft on Wayland. It warns you and suggests flipping the
  reference so the sharp one scales up instead.
- On Windows the cursor moves in raw pixels, so with different densities a
  crossing can only be perfect along one line. trueinch makes that the line you
  aligned (the bottom, by default). Windows 11's "Ease cursor movement between
  displays" helps with the rest.
- Per-monitor scaling on Windows uses the same undocumented call the Settings
  app makes. Positions go through the documented API.
- `apply` always gives you 15 seconds to confirm. If the screen goes black or
  weird, do nothing and it reverts.

## Hacking

```sh
python -m unittest discover -s tests -t .
python -m trueinch --demo three
python tools/shot.py docs/desk.png --demo desk     # renders the window without opening it (needs Pillow)
```

Each backend is one file in `trueinch/backends/`. A new one needs to list
monitors and apply a plan; everything else is shared.

If it gets your screens wrong, open an issue with the output of
`trueinch --json`. That's everything it saw.

## License

MIT
