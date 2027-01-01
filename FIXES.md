# NightOwl Display and Tray Fixes

## Screenshot brightness and warmth

NightOwl intentionally keeps the shade and amber tint overlays out of
screenshots using `WDA_EXCLUDEFROMCAPTURE`. The DDC/CI backlight adjustment is
also a physical monitor setting, not a change to captured pixels. Therefore
screenshots do not reproduce the dimming or warmth visible on the monitor.

**Chosen behavior:** keep the overlays excluded from captures. The app footer
now tells users that screenshots omit NightOwl's dimming and warmth. This
avoids unexpectedly including the desktop overlay in screen sharing or other
capture paths. It does not make screenshots visually match the monitor.

The Magnification contrast matrix is separate and may affect captured pixels.
The gamma ramp is now read-only to NightOwl so it does not overwrite display
calibration. A non-identity ramp can be inspected with `NightOwl.exe --check`;
an old ramp from a prior NightOwl build is not auto-restored because its
ownership cannot be distinguished safely from another tool's ramp.

## Contrast cleanup

`bridge/picture.py` captures the current Magnification color effect before
applying contrast. On release it restores that prior effect only if the active
effect still matches NightOwl's last successful matrix. If another app changed
the effect meanwhile, NightOwl leaves that newer effect alone. A failed reset
is logged, returned as failure, and can be retried.

## Tray scrolling after DPI changes

The wheel hook now gets cursor coordinates through `GetCursorPos()` and tests
them directly against the current `Shell_NotifyIconGetRect()` result. It no
longer relies on a separate taskbar-window hit test or a DPI-derived rectangle
size filter that could reject a valid tray icon rectangle. The shell icon
rectangle is queried for each wheel event, so icon movement/resizing is not
cached.

**Automated coverage:** a regression test verifies that a wheel event at the
current cursor position inside the shell icon rectangle posts the scroll
message.

**Manual Windows verification still required:** change display scale through
100%, 125%, 150%, and 200%, then scroll over the NightOwl icon in the primary
notification area and overflow area. Also test after restarting Explorer or
restarting the app. The automated test cannot reproduce every shell/DPI
coordinate behavior.

## Regression verification

Focused tests cover malformed settings, atomic settings persistence, local API
body validation, static-path traversal, disconnected preset behavior,
Magnification effect restoration/ownership, tray hit-testing, and virtual
monitor geometry:

```powershell
python -m unittest discover -s tests -v
python -m compileall -q bridge tests
npm.cmd run build
```

Capture behavior and real multi-monitor/DDC interactions require manual
verification on Windows hardware.
