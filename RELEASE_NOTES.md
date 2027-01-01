# NightOwl 1.0.4

This release focuses on reliable display behavior, safer settings recovery, and
tray scrolling across Windows display-scale changes.

## Highlights

- **More reliable tray scrolling:** wheel events use the current cursor position
  and the shell's current NightOwl icon rectangle. This avoids stale or
  DPI-derived hit-test assumptions when the icon moves or display scaling
  changes.
- **Multi-monitor overlays:** the dimming shade and warmth tint cover the
  virtual desktop and update their bounds when displays or DPI settings change.
- **Display calibration is preserved:** NightOwl no longer writes the system
  gamma ramp. Warmth uses the capture-excluded overlay instead.
- **Safer contrast handling:** NightOwl remembers the Magnification color
  effect it replaces and restores it only when NightOwl's own effect is still
  active. A newer effect from another app is left alone; failed cleanup is
  reported and can be retried.
- **More resilient settings:** invalid saved values are handled independently,
  unsupported settings versions are reported, and writes use a temporary file
  with atomic replacement.
- **Stricter local API handling:** malformed or incomplete request bodies are
  rejected explicitly, and static-file paths are checked using canonical
  containment.
- **Disconnected-monitor behavior:** presets no longer change the stored
  backlight value when DDC/CI is unavailable; software dimming and warmth can
  still be applied.
- **Updated owl icon** across the app and packaged assets.
- **Clearer screenshot expectations:** the app explains that captures omit
  NightOwl's dimming and warmth overlays.

## Other display behavior

- Brightness combines the monitor's DDC/CI backlight command, when supported,
  with a click-through desktop shade.
- Deeper dark adds extra shade; warmth adds an amber tint.
- Contrast changes the desktop picture; **50 is neutral**.
- The built-in Night, Evening, Desk, and Day presets remain available.
- Closing the window hides NightOwl in the notification area; use **Quit** to
  exit.
- Settings are saved per user in `%APPDATA%\NightOwl` and are not removed by
  uninstalling the app.

## Screenshot behavior

The shade and warmth overlays are intentionally excluded from screenshots and
screen sharing. Captures therefore show the unshaded, untinted image rather
than matching the display as it appears on the monitor. Contrast is a separate
picture effect and can affect captured pixels. NightOwl does not change the
Windows gamma ramp.

## Install and upgrade

1. Download **NightOwl-Setup.exe** from this release.
2. Run the installer. It installs per-user without an administrator prompt.
3. The installer adds a Start menu shortcut and a desktop shortcut (enabled by
   default), and configures NightOwl to start with Windows.

The setup contains the application and its bundled runtime files. Do not
download or run `NightOwl.exe` by itself. Existing per-user settings are kept
when upgrading or uninstalling.

## Requirements

- 64-bit Windows 10 or Windows 11.
- Microsoft Edge WebView2 Runtime. It is included with Windows 11 and current
  Windows 10 installations that have Edge.
- Monitor backlight changes require a display that supports DDC/CI. Software
  shade, warmth, and contrast behavior can vary with Windows, drivers, and
  display configuration.

The installer is not code-signed, so Windows may show an unknown-publisher or
SmartScreen warning.

## Verification and known limitations

- The automated regression suite covers settings persistence and validation,
  API request validation, path containment, disconnected presets, contrast
  effect ownership and cleanup, tray hit-testing, and multi-monitor geometry.
- Windows display-scale changes were checked against NightOwl's reported
  monitor state. A manual wheel-over-tray check after changing scale is still
  recommended, including the notification-area overflow.
- Screenshot capture behavior and DDC/CI responses depend on Windows capture
  paths, drivers, and monitor hardware; verify them on the target setup.
