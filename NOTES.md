# NightOwl — How the App Works

NightOwl is a Windows-only screen brightness app that lives in the system tray.
It dims the desktop with a click-through overlay, and optionally drives the
monitor's real backlight over DDC/CI. It is a two-part app: a **React frontend**
(rendered in a frameless pywebview window) and a **Python backend** (the
`bridge` package) that does all the Windows API work. The two talk over a local
HTTP API on `127.0.0.1:8734`.

## Architecture at a glance

```
React UI (src/)  <-- HTTP + SSE -->  bridge/server.py (stdlib http.server)
     |                                        |
     +-- fetch / EventSource (src/api.js)     +-- bridge/service.py (state)
                                                   |   +-- ddc.py      (monitor backlight via DDC/CI)
                                                   |   +-- gamma.py    (warmth via gamma ramp)
                                                   |   +-- picture.py  (contrast via magnification API)
                                                   |   +-- overlay.py  (click-through dim veil window)
                                                   |   +-- monitor.py  (panel identification)
                                                   +-- tray.py         (system tray icon, scroll-to-dim)
```

## Entry points

- **Dev (browser):** `npm run dev` → Vite serves the UI on port 5173 and proxies
  `/api` to `127.0.0.1:8734` (`vite.config.js`). `python -u -m bridge --dev`
  opens the window pointed at the Vite server.
- **From source:** `npm run build` produces `dist/`, then `NightOwl.bat` runs
  `python -u -m bridge`, which serves `dist/` itself.
- **Frozen exe:** `nightowl.py` is the PyInstaller entry point. It sets
  per-monitor DPI awareness, then calls `bridge.__main__.main`.
- **Frontend entry:** `index.html` → `src/main.jsx` mounts `<App />` into
  `#root` (React 19, Tailwind CSS 4 via `@tailwindcss/vite`, self-hosted
  Fraunces/Outfit fonts).

## Startup flow (`bridge/__main__.py`)

1. `enable_dpi()` — sets per-monitor DPI awareness via `user32` (fallback
   `shcore`).
2. `configure_stdio()` — when frozen, redirects stdout/stderr to
   `nightowl.log` in the app data dir.
3. `acquire_single_instance()` — a named mutex (`Local\NightOwlBrightness`);
   if another instance holds it, the existing window is focused instead.
4. Creates the `Service` (all state lives here) and registers `shutdown` with
   `atexit`.
5. Starts `bridge.server.serve(service, dist_dir())` — a stdlib
   `ThreadingHTTPServer` on `127.0.0.1:8734` that serves both the API and the
   built static files from `dist/` (or `_MEIPASS/dist` when frozen).
6. Opens a pywebview window (456×880, frameless, on-top, dark background)
   pointed at `/?shell=1`. Flags: `--api-only` (no window), `--dev` (Vite
   URL), `--background` (start hidden in the tray).
7. Closing the window hides it into the tray instead of exiting (unless the
   service explicitly allows close); "Quit" from the tray actually exits.

## The local API (`bridge/server.py`, client in `src/api.js`)

| Route | Method | Purpose |
|---|---|---|
| `/api/state` | GET | Full state snapshot (`service.snapshot()`, includes a `seq` counter) |
| `/api/events` | GET | Server-Sent Events stream; pushes new state snapshots |
| `/api/apply` | POST | Partial update: `brightness`, `contrast`, `veil`, `warmth` (integers only) |
| `/api/preset` | POST | Apply one of the built-in presets |
| `/api/reconnect` | POST | Re-probe the monitor (DDC/CI) |
| `/api/window` | POST | `minimize` or `close` window actions |

Everything else GET-served is static files from `dist/`.

## The service (`bridge/service.py`)

Holds the canonical state: brightness, contrast, veil (deeper-dark), warmth,
monitor info, connection status, and errors. Notable behavior:

- **Hardware access is serialized** through a worker thread (`_hardware_loop`)
  fed by a queue, so DDC/CI calls never block the HTTP threads.
- **Presets:** Night (8/55/48), Evening (40/15/32), Desk (78/0/28), Day
  (100/0/0) — brightness / veil / warmth.
- **Settings persistence** in `%APPDATA%\NightOwl\settings.json`; writes use a
  temporary file and atomic replacement. NightOwl does not write the system
  gamma ramp.
- On monitors that accept a backlight number but don't visibly change the
  picture, brightness shortfall is compensated by adding to the veil level
  (`_overlay_level`).
- Publishes state to SSE listeners (fan-out via per-listener queues) and keeps
  the tray icon status updated.

## Windows-integration modules (all ctypes, no third-party deps besides pywebview)

- **`ddc.py`** — enumerates physical monitors (`EnumPhysicalMonitors`) and
  sends DDC/CI `VCP` codes for real backlight (brightness) and hardware
  contrast via `dxva2`.
- **`gamma.py`** — read-only gamma-ramp inspection for `--check`. Warmth is
  applied with the capture-excluded overlay so Windows and other applications'
  display calibration is left untouched.
- **`picture.py`** — whole-desktop contrast using the magnification API's
  fullscreen color matrix (`MagSetFullscreenColorEffect`); 50 = neutral.
- **`overlay.py`** — the "veil": a topmost, layered, click-through
  (`WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE`) popup window
  painted black at variable alpha, plus the amber warmth tint. Both overlays
  span the virtual desktop and are excluded from captures; screenshots and
  shares therefore omit NightOwl's dimming and warmth. The NightOwl window
  itself is re-raised above the veil after each change. Handles
  `WM_DISPLAYCHANGE`/`WM_DPICHANGED` and tray-icon hotkeys.
- **`monitor.py`** — identifies the panel (manufacturer/model from
  EDID/registry, friendly name from a small known-models table), its geometry
  and current mode; drives the window title.
- **`tray.py`** — pure Win32 system tray icon (shell32): left-click/double-click
  toggles the window, right-click context menu (Hide / Quit), and a low-level
  mouse hook with live shell-icon hit testing so **scrolling over the tray icon
  changes brightness** like the Windows volume icon.

## Frontend (`src/`)

- `App.jsx` — single-screen UI: brightness slider (with a typed numeric input),
  contrast and warmth sliders, veil ("deeper dark"), presets, monitor
  connection/error states, and window minimize/close buttons (the `?shell=1`
  query param hides chrome when running inside the native window).
- `api.js` — thin fetch wrappers plus `subscribe()` using `EventSource`.
- State handling is conflict-aware: a `seq` counter drops stale snapshots, and
  updates arriving while the user is dragging/editing are deferred (tracked via
  `dragging`/`editing` refs) and reconciled after release.

## Build & packaging

- `npm run build` → `dist/` (Vite + Tailwind 4 + React).
- PyInstaller (`NightOwl.spec`) bundles `nightowl.py` + `bridge/` + `dist/`
  into `release/NightOwl.exe` with a `_internal` folder (needs `python311.dll`
  and the Edge WebView2 runtime on the machine).
- Inno Setup (`NightOwl.iss`) produces `installer/NightOwl-Setup.exe`:
  Start/desktop shortcuts, a startup entry (runs at login, stays in tray),
  no admin prompt. Not code-signed, so Windows may warn about the publisher.