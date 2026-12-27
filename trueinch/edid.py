"""Just enough EDID to get a name and the physical size of the panel."""

from __future__ import annotations

import struct

HEADER = b"\x00\xff\xff\xff\xff\xff\xff\x00"

# Sizes that are really an aspect ratio. Projectors and some TVs do this.
_FAKE_SIZES = {(16, 9), (16, 10), (4, 3), (160, 90), (160, 100), (1600, 900)}


def parse(blob: bytes) -> dict | None:
    if len(blob) < 128 or blob[:8] != HEADER:
        return None

    mfg = struct.unpack(">H", blob[8:10])[0]
    vendor = "".join(chr(((mfg >> shift) & 0x1F) + 64) for shift in (10, 5, 0))
    product = struct.unpack("<H", blob[10:12])[0]

    name = serial = None
    dtd_w = dtd_h = 0
    for off in (54, 72, 90, 108):
        d = blob[off:off + 18]
        if d[0] or d[1]:
            # detailed timing: image size in mm lives in bytes 12-14
            if not dtd_w:
                dtd_w = d[12] | ((d[14] & 0xF0) << 4)
                dtd_h = d[13] | ((d[14] & 0x0F) << 8)
        elif d[3] == 0xFC:
            name = _text(d[5:18])
        elif d[3] == 0xFF:
            serial = _text(d[5:18])

    w_mm, h_mm = pick_size((dtd_w, dtd_h), (blob[21] * 10, blob[22] * 10))
    return {
        "vendor": vendor,
        "product": product,
        "name": name or f"{vendor} {product:04X}",
        "serial": serial,
        "width_mm": w_mm,
        "height_mm": h_mm,
    }


def pick_size(dtd: tuple[int, int], header: tuple[int, int]) -> tuple[int, int]:
    """The DTD is in mm and more precise, the header is in cm and more often right."""
    if plausible(*dtd):
        if plausible(*header):
            # some panels put garbage in the DTD; trust it only if it roughly agrees
            if abs(dtd[0] - header[0]) <= 20 and abs(dtd[1] - header[1]) <= 20:
                return dtd
            return header
        return dtd
    if plausible(*header):
        return header
    return 0, 0


def plausible(w: float, h: float) -> bool:
    if (int(w), int(h)) in _FAKE_SIZES:
        return False
    if w < 100 or h < 60:
        return False
    return 0.2 < h / w < 5


def _text(raw: bytes) -> str:
    return raw.split(b"\n")[0].decode("ascii", "replace").strip()
