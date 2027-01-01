"""Read the active display gamma ramp for diagnostics.

NightOwl applies warmth with a capture-excluded overlay and does not write the
system gamma ramp, preserving calibration owned by Windows or other software.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes

gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

gdi32.CreateDCW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p]
gdi32.CreateDCW.restype = wintypes.HDC
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.DeleteDC.restype = wintypes.BOOL
gdi32.GetDeviceGammaRamp.argtypes = [wintypes.HDC, ctypes.c_void_p]
gdi32.GetDeviceGammaRamp.restype = wintypes.BOOL


class GammaError(RuntimeError):
    pass


def identity_ramp() -> ctypes.Array:
    ramp = (ctypes.c_ushort * 768)()
    for i in range(256):
        value = int(round(i * 65535 / 255))
        ramp[i] = ramp[256 + i] = ramp[512 + i] = value
    return ramp


def read_ramp() -> ctypes.Array:
    ramp = (ctypes.c_ushort * 768)()
    hdc = gdi32.CreateDCW("DISPLAY", None, None, None)
    if not hdc:
        raise GammaError("No display device.")
    try:
        if not gdi32.GetDeviceGammaRamp(hdc, ramp):
            raise GammaError("Windows didn't share the color ramp.")
    finally:
        gdi32.DeleteDC(hdc)
    return ramp
