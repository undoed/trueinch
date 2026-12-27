"""Windows, through the same calls the Settings app uses.

Positions are documented (ChangeDisplaySettingsEx). Per-monitor scale is not:
DisplayConfigSetDeviceInfo with type -4 is what Settings > Display calls when
you pick a percentage, and it has worked the same way since Windows 10 1607.
"""

from __future__ import annotations

import ctypes
import sys

from .. import edid
from ..model import Monitor
from .base import Backend

if sys.platform == "win32":
    import winreg

    user32 = ctypes.WinDLL("user32", use_last_error=True)

# the percentages Windows lets you pick, in order
DPI_STEPS = [100, 125, 150, 175, 200, 225, 250, 300, 350, 400, 450, 500]

# fixed-width on purpose: ctypes.wintypes guesses wrong off Windows, and the
# struct layouts should be checkable anywhere
DWORD = ctypes.c_uint32
LONG = BOOL = ctypes.c_int32
WORD = ctypes.c_uint16

QDC_ONLY_ACTIVE_PATHS = 2
GET_SOURCE_NAME = 1
GET_TARGET_NAME = 2
GET_DPI_SCALE = -3
SET_DPI_SCALE = -4
ENUM_CURRENT_SETTINGS = -1
DM_POSITION = 0x20
CDS_UPDATEREGISTRY = 0x01
CDS_NORESET = 0x10000000


class LUID(ctypes.Structure):
    _fields_ = [("LowPart", DWORD), ("HighPart", LONG)]


class RATIONAL(ctypes.Structure):
    _fields_ = [("Numerator", ctypes.c_uint32), ("Denominator", ctypes.c_uint32)]


class PATH_SOURCE(ctypes.Structure):
    _fields_ = [("adapterId", LUID), ("id", ctypes.c_uint32),
                ("modeInfoIdx", ctypes.c_uint32), ("statusFlags", ctypes.c_uint32)]


class PATH_TARGET(ctypes.Structure):
    _fields_ = [("adapterId", LUID), ("id", ctypes.c_uint32), ("modeInfoIdx", ctypes.c_uint32),
                ("outputTechnology", ctypes.c_uint32), ("rotation", ctypes.c_uint32),
                ("scaling", ctypes.c_uint32), ("refreshRate", RATIONAL),
                ("scanLineOrdering", ctypes.c_uint32), ("targetAvailable", BOOL),
                ("statusFlags", ctypes.c_uint32)]


class PATH_INFO(ctypes.Structure):
    _fields_ = [("sourceInfo", PATH_SOURCE), ("targetInfo", PATH_TARGET), ("flags", ctypes.c_uint32)]


class MODE_INFO(ctypes.Structure):
    # we never read modes, but QueryDisplayConfig wants room for them
    _fields_ = [("infoType", ctypes.c_uint32), ("id", ctypes.c_uint32), ("adapterId", LUID),
                ("_union", ctypes.c_uint64 * 6)]


class HEADER(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int32), ("size", ctypes.c_uint32),
                ("adapterId", LUID), ("id", ctypes.c_uint32)]


class SOURCE_NAME(ctypes.Structure):
    _fields_ = [("header", HEADER), ("viewGdiDeviceName", ctypes.c_wchar * 32)]


class TARGET_NAME(ctypes.Structure):
    _fields_ = [("header", HEADER), ("flags", ctypes.c_uint32), ("outputTechnology", ctypes.c_uint32),
                ("edidManufactureId", ctypes.c_uint16), ("edidProductCodeId", ctypes.c_uint16),
                ("connectorInstance", ctypes.c_uint32), ("monitorFriendlyDeviceName", ctypes.c_wchar * 64),
                ("monitorDevicePath", ctypes.c_wchar * 128)]


class DPI_GET(ctypes.Structure):
    _fields_ = [("header", HEADER), ("minScaleRel", ctypes.c_int32),
                ("curScaleRel", ctypes.c_int32), ("maxScaleRel", ctypes.c_int32)]


class DPI_SET(ctypes.Structure):
    _fields_ = [("header", HEADER), ("scaleRel", ctypes.c_int32)]


class DEVMODEW(ctypes.Structure):
    # display flavour of the union, flattened
    _fields_ = [
        ("dmDeviceName", ctypes.c_wchar * 32), ("dmSpecVersion", WORD),
        ("dmDriverVersion", WORD), ("dmSize", WORD), ("dmDriverExtra", WORD),
        ("dmFields", DWORD), ("dmPositionX", LONG), ("dmPositionY", LONG),
        ("dmDisplayOrientation", DWORD), ("dmDisplayFixedOutput", DWORD),
        ("dmColor", ctypes.c_short), ("dmDuplex", ctypes.c_short), ("dmYResolution", ctypes.c_short),
        ("dmTTOption", ctypes.c_short), ("dmCollate", ctypes.c_short), ("dmFormName", ctypes.c_wchar * 32),
        ("dmLogPixels", WORD), ("dmBitsPerPel", DWORD), ("dmPelsWidth", DWORD),
        ("dmPelsHeight", DWORD), ("dmDisplayFlags", DWORD),
        ("dmDisplayFrequency", DWORD), ("dmICMMethod", DWORD),
        ("dmICMIntent", DWORD), ("dmMediaType", DWORD), ("dmDitherType", DWORD),
        ("dmReserved1", DWORD), ("dmReserved2", DWORD),
        ("dmPanningWidth", DWORD), ("dmPanningHeight", DWORD),
    ]


def dpi_aware() -> None:
    """Without this Windows lies to us about pixels. Also makes the GUI sharp."""
    if sys.platform != "win32":
        return
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # per monitor v2
    except (AttributeError, OSError):
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except (AttributeError, OSError):
            pass


def _info(packet) -> None:
    err = user32.DisplayConfigGetDeviceInfo(ctypes.byref(packet))
    if err:
        raise OSError(f"DisplayConfigGetDeviceInfo failed ({err})")


def _paths() -> list[PATH_INFO]:
    n_paths, n_modes = ctypes.c_uint32(), ctypes.c_uint32()
    for _ in range(3):
        err = user32.GetDisplayConfigBufferSizes(QDC_ONLY_ACTIVE_PATHS, ctypes.byref(n_paths), ctypes.byref(n_modes))
        if err:
            raise OSError(f"GetDisplayConfigBufferSizes failed ({err})")
        paths = (PATH_INFO * n_paths.value)()
        modes = (MODE_INFO * n_modes.value)()
        err = user32.QueryDisplayConfig(QDC_ONLY_ACTIVE_PATHS, ctypes.byref(n_paths), paths,
                                        ctypes.byref(n_modes), modes, None)
        if err == 122:  # ERROR_INSUFFICIENT_BUFFER: a screen showed up in between
            continue
        if err:
            raise OSError(f"QueryDisplayConfig failed ({err})")
        return list(paths)[: n_paths.value]
    raise OSError("display config kept changing")


def _header(kind: int, size: int, src) -> HEADER:
    return HEADER(kind, size, src.adapterId, src.id)


def _read_edid(device_path: str) -> dict | None:
    # \\?\DISPLAY#GSM5B7F#5&2c0b8e1e&0&UID4352#{e6f07b5f-...}
    parts = device_path.split("#")
    if len(parts) < 3:
        return None
    key = rf"SYSTEM\CurrentControlSet\Enum\DISPLAY\{parts[1]}\{parts[2]}\Device Parameters"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as k:
            blob, _ = winreg.QueryValueEx(k, "EDID")
        return edid.parse(bytes(blob))
    except OSError:
        return None


class Windows(Backend):
    name = "windows"
    space = "device"
    primary_at_origin = True

    @staticmethod
    def detect() -> bool:
        return sys.platform == "win32"

    def monitors(self) -> list[Monitor]:
        out = []
        for p in _paths():
            src, tgt = p.sourceInfo, p.targetInfo

            sname = SOURCE_NAME(_header(GET_SOURCE_NAME, ctypes.sizeof(SOURCE_NAME), src))
            _info(sname)
            tname = TARGET_NAME(HEADER(GET_TARGET_NAME, ctypes.sizeof(TARGET_NAME), tgt.adapterId, tgt.id))
            _info(tname)
            dpi = DPI_GET(_header(GET_DPI_SCALE, ctypes.sizeof(DPI_GET), src))
            _info(dpi)

            gdi = sname.viewGdiDeviceName
            dm = DEVMODEW()
            dm.dmSize = ctypes.sizeof(DEVMODEW)
            if not user32.EnumDisplaySettingsW(gdi, ENUM_CURRENT_SETTINGS, ctypes.byref(dm)):
                continue

            rec = abs(dpi.minScaleRel)
            cur = min(max(rec + dpi.curScaleRel, 0), len(DPI_STEPS) - 1)
            top = min(rec + dpi.maxScaleRel, len(DPI_STEPS) - 1)
            rotated = dm.dmDisplayOrientation in (1, 3)
            w, h = dm.dmPelsWidth, dm.dmPelsHeight
            if rotated:
                w, h = h, w   # keep the native orientation, the model rotates it back

            info = _read_edid(tname.monitorDevicePath) or {}
            out.append(Monitor(
                name=gdi,
                desc=tname.monitorFriendlyDeviceName or info.get("name") or gdi,
                width=w, height=h,
                refresh=float(dm.dmDisplayFrequency or 60),
                x=dm.dmPositionX, y=dm.dmPositionY,
                scale=DPI_STEPS[cur] / 100,
                width_mm=info.get("width_mm", 0), height_mm=info.get("height_mm", 0),
                rotated=rotated,
                primary=dm.dmPositionX == 0 and dm.dmPositionY == 0,
                extra={"recommended": rec, "max": DPI_STEPS[top] / 100},
            ))
        return out

    def snap(self, m: Monitor, scale: float) -> float:
        top = m.extra.get("max", 5.0)
        return min((s / 100 for s in DPI_STEPS if s / 100 <= top), key=lambda s: abs(s - scale))

    def apply(self, plan) -> None:
        by_gdi = {}
        for p in _paths():
            sname = SOURCE_NAME(_header(GET_SOURCE_NAME, ctypes.sizeof(SOURCE_NAME), p.sourceInfo))
            _info(sname)
            by_gdi[sname.viewGdiDeviceName] = p.sourceInfo

        for m in plan.monitors:
            spot = plan.after[m.name]
            src = by_gdi.get(m.name)
            if src is None:
                raise OSError(f"{m.desc} went away")
            if abs(spot.scale - m.scale) > 1e-3:
                want = DPI_STEPS.index(round(spot.scale * 100))
                packet = DPI_SET(_header(SET_DPI_SCALE, ctypes.sizeof(DPI_SET), src), want - m.extra["recommended"])
                err = user32.DisplayConfigSetDeviceInfo(ctypes.byref(packet))
                if err:
                    raise OSError(f"couldn't set {round(spot.scale * 100)}% on {m.desc} ({err})")

        for m in plan.monitors:
            spot = plan.after[m.name]
            dm = DEVMODEW()
            dm.dmSize = ctypes.sizeof(DEVMODEW)
            dm.dmFields = DM_POSITION
            dm.dmPositionX, dm.dmPositionY = spot.x, spot.y
            err = user32.ChangeDisplaySettingsExW(m.name, ctypes.byref(dm), None,
                                                  CDS_UPDATEREGISTRY | CDS_NORESET, None)
            if err:
                raise OSError(f"Windows refused the new position for {m.desc} ({err})")
        user32.ChangeDisplaySettingsExW(None, None, None, 0, None)

    def export(self, plan, fmt: str | None = None) -> str:
        lines = ["Windows keeps these after `trueinch apply`, nothing to paste anywhere.", ""]
        for m in plan.monitors:
            s = plan.after[m.name]
            lines.append(f"{m.desc:<28} {round(s.scale * 100)}%   at {s.x}, {s.y}")
        return "\n".join(lines) + "\n"
