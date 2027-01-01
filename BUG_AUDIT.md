# NightOwl Major Bug Audit

This audit's actionable source findings have been addressed. The current
implementation and focused regression tests were reviewed on 2027-01-01.

## Resolved findings

1. **System gamma ramp was overwritten at startup.** NightOwl no longer writes
   the gamma ramp. Warmth remains an overlay, and `--check` reads the ramp
   without changing it. This preserves calibration from Windows and other
   display tools. A non-identity ramp left by an older NightOwl build cannot be
   safely auto-restored because the old builds did not record ownership; use
   `NightOwl.exe --check` to diagnose it.
2. **Malformed settings could abort startup.** Settings fields are now parsed
   and bounded independently, unsupported versions are ignored with a warning,
   and settings writes use a flushed temporary file followed by atomic replace.
3. **Static file path containment used a string prefix.** The server now checks
   canonical path containment and safely falls back to the app shell for an
   escaped or invalid path.
4. **Presets changed backlight state while DDC/CI was disconnected.** The
   backend preserves the current brightness and applies only the software
   veil/warmth values in that state.
5. **Contrast could replace another Magnification color effect.** NightOwl now
   captures the prior effect, restores it only while the active effect still
   matches the one NightOwl applied, and leaves a different external effect
   untouched.
6. **Contrast cleanup failures reported success.** Reset now returns failure,
   logs the failure, and remains retryable instead of uninitializing after a
   failed restore.
7. **Malformed API bodies lacked consistent validation.** The local server
   rejects invalid/missing/negative/oversized `Content-Length`, incomplete
   bodies, malformed UTF-8/JSON, and non-object JSON with explicit HTTP errors.
8. **Overlays covered only one monitor.** Veil and warmth windows now use the
   union of attached monitor bounds and recompute it on display/DPI changes.
9. **There was no regression suite.** Focused tests now cover settings,
   atomic writes, path traversal, malformed API headers, disconnected presets,
   contrast-effect ownership/retry, and monitor geometry.

## Verification and remaining manual checks

- `python -m unittest discover -s tests -v`
- `python -m compileall -q bridge tests`
- `npm.cmd run build`
- On Windows, verify capture expectations with Print Screen, Snipping Tool,
  Game Bar, and screen sharing.
- On multi-monitor systems, verify overlay coverage with monitors positioned
  left, right, and above the primary at different Windows scale factors.
- Verify tray scrolling after changing Windows scale and after taskbar restart.
- DDC/CI reconnect and actual monitor hardware behavior still require a monitor
  that supports the relevant VCP commands.
