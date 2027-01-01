"""Whole-desktop contrast.

The panel accepts a contrast number and does not change the picture, and the
graphics-card contrast control does not change the pixels Windows draws.
This applies a color matrix to the desktop itself. 50 is the normal picture.
"""

from __future__ import annotations

import ctypes
import logging
import threading
from ctypes import wintypes

_log = logging.getLogger("nightowl.picture")

_mag = ctypes.WinDLL("magnification", use_last_error=True)
_mag.MagInitialize.restype = wintypes.BOOL
_mag.MagUninitialize.restype = wintypes.BOOL
_mag.MagSetFullscreenColorEffect.argtypes = [ctypes.c_void_p]
_mag.MagSetFullscreenColorEffect.restype = wintypes.BOOL
_get_fullscreen_effect = getattr(_mag, "MagGetFullscreenColorEffect", None)
if _get_fullscreen_effect is not None:
    _get_fullscreen_effect.argtypes = [ctypes.c_void_p]
    _get_fullscreen_effect.restype = wintypes.BOOL

_lock = threading.Lock()
_ready = False
_previous_effect = None
_last_effect = None


def _read_effect():
    if _get_fullscreen_effect is None:
        return None
    effect = (ctypes.c_float * 25)()
    if not _get_fullscreen_effect(ctypes.cast(effect, ctypes.c_void_p)):
        return None
    return effect


def _same_effect(left, right) -> bool:
    return all(abs(a - b) <= 1e-6 for a, b in zip(left, right))


def _matrix(level: int) -> ctypes.Array:
    """Contrast with a fixed pivot so the white point never moves.

    50 is neutral (gain 1). Below 50 the range compresses toward black with no
    shift, so midtones darken but white stays 1.0. Above 50 the range expands
    from black (gain > 1, shift = 1 - gain), so white stays 1.0 and light grays
    darken instead of clipping. The magnification effect is composited into
    DWM, so any white-point drift would land in every screenshot; anchoring
    both ends keeps captures clean at every level.
    """
    clamped = max(0, min(100, int(level)))
    # Pivot contrast: 50 is neutral, 0 collapses everything to black, 100
    # spreads the range to full scale. Black stays anchored at 0 and white at
    # 1.0, so the white point never moves and screenshots keep clean whites.
    gain = clamped / 50  # 0 at black, 1 at neutral, 2 at maximum
    shift = 0.0 if clamped <= 50 else 1.0 - gain
    return (ctypes.c_float * 25)(
        gain, 0, 0, 0, 0,
        0, gain, 0, 0, 0,
        0, 0, gain, 0, 0,
        0, 0, 0, 1, 0,
        shift, shift, shift, 0, 1,
    )


def _ensure() -> bool:
    global _ready, _previous_effect
    if _ready:
        return True
    _ready = bool(_mag.MagInitialize())
    if not _ready:
        _log.warning("MagInitialize failed; contrast stays off.")
        return False
    _previous_effect = _read_effect()
    if _previous_effect is None:
        _log.warning("Could not read the existing Magnification color effect; contrast stays off.")
        if not _mag.MagUninitialize():
            _log.error("MagUninitialize failed after reading the existing effect failed.")
        _ready = False
        return False
    return _ready


def _release() -> bool:
    global _ready, _previous_effect, _last_effect
    if not _ready:
        return True
    if _last_effect is not None:
        current = _read_effect()
        if current is None:
            _log.error("Could not inspect the Magnification color effect; leaving it unchanged.")
            return False
        if _same_effect(current, _last_effect):
            if not _mag.MagSetFullscreenColorEffect(ctypes.cast(_previous_effect, ctypes.c_void_p)):
                _log.error("Could not restore the previous Magnification color effect.")
                return False
    if not _mag.MagUninitialize():
        _log.error("MagUninitialize failed while releasing the contrast effect.")
        _last_effect = None
        return False
    _ready = False
    _previous_effect = None
    _last_effect = None
    return True


def set_contrast(level: int) -> bool:
    global _last_effect
    clamped = max(0, min(100, int(level)))
    with _lock:
        if clamped == 50:
            # Leave DWM untouched when contrast is neutral so screenshots and
            # color management stay completely unfiltered.
            return _release()
        if not _ensure():
            return False
        matrix = _matrix(clamped)
        applied = bool(_mag.MagSetFullscreenColorEffect(ctypes.cast(matrix, ctypes.c_void_p)))
        if not applied:
            _log.warning("MagSetFullscreenColorEffect failed for contrast %d; the picture stays unfiltered.", clamped)
        else:
            _last_effect = matrix
        return applied


def reset() -> bool:
    with _lock:
        return _release()
