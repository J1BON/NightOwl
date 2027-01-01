"""NightOwl state: dimming, contrast, and warmth."""

from __future__ import annotations

import json
import logging
import os
import queue
import tempfile
import threading

from bridge.ddc import BRIGHTNESS, Ddc, DdcError
from bridge.picture import reset as reset_picture
from bridge.picture import set_contrast as set_picture_contrast
from bridge.monitor import describe, geometry, identify
from bridge.overlay import Veil, raise_topmost

_log = logging.getLogger("nightowl.service")

VEIL_MAX = 100
PRESETS = (
    {"id": "night", "label": "Night", "brightness": 8, "veil": 55, "warmth": 48},
    {"id": "evening", "label": "Evening", "brightness": 40, "veil": 15, "warmth": 32},
    {"id": "desk", "label": "Desk", "brightness": 78, "veil": 0, "warmth": 28},
    {"id": "day", "label": "Day", "brightness": 100, "veil": 0, "warmth": 0},
)

DDC_ERROR = "This monitor didn't answer. Turn on DDC/CI in its menu, then try again."


def app_dir() -> str:
    root = os.environ.get("APPDATA") or os.path.expanduser("~")
    folder = os.path.join(root, "NightOwl")
    os.makedirs(folder, exist_ok=True)
    return folder


def _clamp(value: int, limit: int) -> int:
    return max(0, min(limit, int(value)))


def _overlay_level(brightness: int, veil: int) -> int:
    """This panel accepts a backlight number and does not change the picture.

    Brightness therefore dims the desktop directly. Deeper dark adds on top.
    """
    shortfall = _clamp(100 - int(brightness), 100)
    return _clamp(int(veil) + shortfall, VEIL_MAX)


def _match_preset(brightness: int, veil: int, warmth: int) -> str | None:
    for preset in PRESETS:
        if preset["brightness"] == brightness and preset["veil"] == veil and preset["warmth"] == warmth:
            return preset["id"]
    return None


class Service:
    def __init__(self) -> None:
        self.ddc = Ddc()
        self.veil_window = Veil(self.nudge_brightness, self.raise_app)
        self.veil_window.on_open = self.show_window
        self.veil_window.on_quit = self.request_quit
        self.veil_window.on_display_change = self._on_display_change
        self.allow_close = False
        self.hub_listeners: list[queue.Queue] = []
        self._listeners_lock = threading.Lock()
        self._lock = threading.Lock()
        self._hw: queue.Queue = queue.Queue()
        self._worker = threading.Thread(target=self._hardware_loop, name="nightowl-ddc", daemon=True)
        self._save_timer: threading.Timer | None = None
        self._window = None
        self._settings_path = os.path.join(app_dir(), "settings.json")
        self._saved = self._read_settings()
        self._touched = bool(self._saved)
        self.shell = False
        self.connected = False
        self.error: str | None = None
        self.brightness = 0
        self.brightness_max = 100
        self.contrast = 50
        self.contrast_max = 100
        self.veil = 0
        self.warmth = 0
        self.preset: str | None = None
        self.monitor = {"title": "Display", "model": "", "detail": "", "mode": ""}
        self._seq = 0
        self._closed = False

    def start(self) -> None:
        if not reset_picture():
            _log.error("The contrast color effect could not be reset before startup.")
        self.veil_window.start()
        self._worker.start()
        self.refresh_monitor(apply_saved=True)

    def shutdown(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._save_timer:
            self._save_timer.cancel()
            self._save_timer = None
        self.veil_window.stop()
        self._hw.put(None)
        if self._worker.is_alive() and threading.current_thread() is not self._worker:
            self._worker.join(timeout=2)
        if not reset_picture():
            _log.error("The contrast color effect could not be reset during shutdown.")
        if self._touched:
            self._save_now()
        self.ddc.close()

    def _on_display_change(self) -> None:
        info = describe(identify(), geometry())
        with self._lock:
            self.monitor = info
            snap = self._snapshot()
        self._publish(snap)

    def attach_window(self, window) -> None:
        self._window = window
        with self._lock:
            self.shell = True
            snap = self._snapshot()
        self._publish(snap)
        self.raise_app()

    def subscribe(self) -> queue.Queue:
        listener: queue.Queue = queue.Queue(maxsize=32)
        with self._listeners_lock:
            self.hub_listeners.append(listener)
        listener.put(self.snapshot_json())
        return listener

    def unsubscribe(self, listener: queue.Queue) -> None:
        with self._listeners_lock:
            if listener in self.hub_listeners:
                self.hub_listeners.remove(listener)

    def snapshot(self) -> dict:
        with self._lock:
            return self._snapshot()

    def snapshot_json(self) -> str:
        return json.dumps(self.snapshot(), separators=(",", ":"))

    def refresh_monitor(self, apply_saved: bool = False) -> dict:
        info = describe(identify(), geometry())
        try:
            current, maximum = self.ddc.get_vcp(BRIGHTNESS)
        except DdcError:
            with self._lock:
                self.connected = False
                self.monitor = info
                self.error = DDC_ERROR
                if apply_saved:
                    self.brightness = _clamp(int(self._saved.get("brightness", 100)), self.brightness_max)
                    self.contrast = _clamp(int(self._saved.get("contrast", 50)), 100)
                    self.veil = _clamp(int(self._saved.get("veil", 0) or 0), VEIL_MAX)
                    self.warmth = _clamp(int(self._saved.get("warmth", 0) or 0), 100)
                    self.preset = _match_preset(self.brightness, self.veil, self.warmth)
                contrast_value = self.contrast
                veil_level = self.veil
                warmth_level = self.warmth
                snap = self._snapshot()
            if contrast_value != 50:
                self._hw.put(("contrast", contrast_value))
            self._paint(snap["brightness"], veil_level, warmth_level)
            self.veil_window.note(snap["brightness"], osd=False)
            self._publish(snap)
            return snap

        saved_brightness = self._saved.get("brightness") if apply_saved else None
        saved_contrast = self._saved.get("contrast") if apply_saved else None
        saved_veil = _clamp(int(self._saved.get("veil", 0)), VEIL_MAX) if apply_saved else self.veil
        saved_warmth = _clamp(int(self._saved.get("warmth", 0)), 100) if apply_saved else self.warmth
        brightness = int(current)
        contrast_value = self.contrast
        if saved_brightness is not None:
            brightness = _clamp(int(saved_brightness), int(maximum) or 100)
        if saved_contrast is not None:
            contrast_value = _clamp(int(saved_contrast), 100)

        with self._lock:
            self.connected = True
            self.error = None
            self.monitor = info
            self.brightness_max = int(maximum) or 100
            self.contrast_max = 100
            self.brightness = brightness
            self.contrast = contrast_value
            self.veil = saved_veil
            self.warmth = saved_warmth
            self.preset = _match_preset(self.brightness, self.veil, self.warmth)
            snap = self._snapshot()

        if saved_brightness is not None and brightness != int(current):
            self._hw.put(("brightness", brightness))
        if contrast_value != 50:
            self._hw.put(("contrast", contrast_value))
        self._paint(snap["brightness"], snap["veil"], saved_warmth)
        self.veil_window.note(snap["brightness"], osd=False)
        self._publish(snap)
        return snap

    def apply(self, partial: dict) -> dict:
        hardware: list[tuple[str, int]] = []
        veil_level = None
        warmth_level = None
        with self._lock:
            if "brightness" in partial:
                self.brightness = _clamp(int(partial["brightness"]), self.brightness_max)
                if self.connected:
                    hardware.append(("brightness", self.brightness))
                    if self.error == DDC_ERROR:
                        self.error = None
            if "contrast" in partial:
                self.contrast = _clamp(int(partial["contrast"]), self.contrast_max or 100)
                hardware.append(("contrast", self.contrast))
            if "veil" in partial:
                self.veil = _clamp(int(partial["veil"]), VEIL_MAX)
                veil_level = self.veil
            if "warmth" in partial:
                self.warmth = _clamp(int(partial["warmth"]), 100)
                warmth_level = self.warmth
            self.preset = _match_preset(self.brightness, self.veil, self.warmth)
            snap = self._snapshot()
        for item in hardware:
            self._hw.put(item)
        self._paint(snap["brightness"], snap["veil"], snap["warmth"])
        if "brightness" in partial:
            self.veil_window.note(snap["brightness"])
        self._schedule_save()
        self._publish(snap)
        return snap

    def apply_preset(self, preset_id: str) -> dict:
        preset = next((item for item in PRESETS if item["id"] == preset_id), None)
        if preset is None:
            raise KeyError(preset_id)
        with self._lock:
            connected = self.connected
            brightness = self.brightness
        return self.apply(
            {
                "brightness": preset["brightness"] if connected else brightness,
                "veil": preset["veil"],
                "warmth": preset["warmth"],
            }
        )

    def nudge_brightness(self, delta: int) -> None:
        if self._closed:
            return
        with self._lock:
            self.brightness = _clamp(self.brightness + delta, self.brightness_max)
            self.preset = _match_preset(self.brightness, self.veil, self.warmth)
            value = self.brightness
            veil_level = self.veil
            connected = self.connected
            snap = self._snapshot()
        if connected:
            self._hw.put(("brightness", value))
        self._paint(value, veil_level, snap["warmth"])
        self.veil_window.note(value)
        self._schedule_save()
        self._publish(snap)

    def _paint(self, brightness: int, veil: int, warmth: int) -> None:
        self.veil_window.set_level(_overlay_level(brightness, veil))
        self.veil_window.set_warmth(warmth)

    def minimize(self) -> None:
        window = self._window
        if window is not None:
            window.minimize()

    def hide_window(self) -> None:
        window = self._window
        if window is None:
            return
        try:
            window.hide()
        except Exception:
            pass

    def show_window(self) -> None:
        window = self._window
        if window is not None:
            try:
                window.show()
            except Exception:
                pass
        self.raise_app()

    def request_quit(self) -> None:
        self.allow_close = True
        window = self._window
        if window is not None:
            try:
                window.destroy()
                return
            except Exception:
                pass
        self.shutdown()

    def close_window(self) -> None:
        self.hide_window()

    def raise_app(self) -> None:
        raise_topmost(_window_handle(self._window))

    def _hardware_loop(self) -> None:
        while True:
            item = self._hw.get()
            if item is None:
                if not reset_picture():
                    _log.error("The contrast color effect could not be reset by the hardware worker.")
                return
            pending = [item]
            while True:
                try:
                    nxt = self._hw.get_nowait()
                except queue.Empty:
                    break
                if nxt is None:
                    if not reset_picture():
                        _log.error("The contrast color effect could not be reset by the hardware worker.")
                    return
                pending.append(nxt)
            latest: dict[str, int] = {}
            for key, value in pending:
                latest[key] = value
            for key, value in latest.items():
                if key == "contrast":
                    set_picture_contrast(value)
                    continue
                try:
                    self.ddc.set_vcp(BRIGHTNESS, value)
                except DdcError:
                    self._read_back(key)

    def _read_back(self, key: str) -> None:
        if key != "brightness":
            return
        try:
            current, _maximum = self.ddc.get_vcp(BRIGHTNESS)
        except DdcError:
            with self._lock:
                self.connected = False
                self.error = DDC_ERROR
                snap = self._snapshot()
            self._publish(snap)
            return
        with self._lock:
            self.brightness = int(current)
            self.connected = True
            self.error = DDC_ERROR
            self.preset = _match_preset(self.brightness, self.veil, self.warmth)
            snap = self._snapshot()
        self._publish(snap)

    def _snapshot(self) -> dict:
        self._seq += 1
        return {
            "seq": self._seq,
            "shell": self.shell,
            "connected": self.connected,
            "error": self.error,
            "hotkeys": self.veil_window.hotkeys,
            "brightness": self.brightness,
            "brightnessMax": self.brightness_max,
            "contrast": self.contrast,
            "contrastMax": self.contrast_max,
            "veil": self.veil,
            "veilMax": VEIL_MAX,
            "warmth": self.warmth,
            "warmthMax": 100,
            "preset": self.preset,
            "presets": [dict(item) for item in PRESETS],
            "monitor": dict(self.monitor),
        }

    def _publish(self, snap: dict) -> None:
        payload = json.dumps(snap, separators=(",", ":"))
        with self._listeners_lock:
            listeners = list(self.hub_listeners)
        for listener in listeners:
            try:
                listener.put_nowait(payload)
            except queue.Full:
                try:
                    listener.get_nowait()
                except queue.Empty:
                    pass
                try:
                    listener.put_nowait(payload)
                except queue.Full:
                    pass

    def _schedule_save(self) -> None:
        self._touched = True
        if self._save_timer:
            self._save_timer.cancel()
        self._save_timer = threading.Timer(0.35, self._save_now)
        self._save_timer.daemon = True
        self._save_timer.start()

    def _save_now(self) -> None:
        with self._lock:
            payload = {
                "version": 4,
                "brightness": self.brightness,
                "contrast": self.contrast,
                "veil": self.veil,
                "warmth": self.warmth,
            }
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                "w",
                encoding="utf-8",
                dir=os.path.dirname(self._settings_path),
                prefix=".settings-",
                suffix=".tmp",
                delete=False,
            ) as handle:
                temp_path = handle.name
                json.dump(payload, handle, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_path, self._settings_path)
            temp_path = None
            self._saved = payload
        except OSError as exc:
            _log.error("Could not save NightOwl settings: %s", exc)
        finally:
            if temp_path is not None:
                try:
                    os.unlink(temp_path)
                except FileNotFoundError:
                    pass
                except OSError as exc:
                    _log.warning("Could not remove temporary settings file: %s", exc)

    def _read_settings(self) -> dict:
        try:
            with open(self._settings_path, encoding="utf-8") as handle:
                data = json.load(handle)
        except FileNotFoundError:
            return {}
        except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            _log.warning("Ignoring unreadable NightOwl settings: %s", exc)
            return {}
        if not isinstance(data, dict):
            _log.warning("Ignoring NightOwl settings that are not a JSON object.")
            return {}
        version = _saved_integer(data.get("version", 1))
        if version is None or version < 1 or version > 4:
            _log.warning("Ignoring NightOwl settings with an unsupported version.")
            return {}
        normalized = {"version": 4}
        if version < 2:
            # The stored backlight number never changed this panel's picture.
            normalized["brightness"] = 100
        elif "brightness" in data:
            value = _saved_integer(data["brightness"])
            if value is not None:
                normalized["brightness"] = _clamp(value, 65535)
            else:
                _log.warning("Ignoring invalid saved brightness.")
        if version < 4:
            # Earlier builds copied the monitor's DDC contrast (75) into
            # desktop contrast, where 50 is the normal picture.
            normalized["contrast"] = 50
        elif "contrast" in data:
            value = _saved_integer(data["contrast"])
            if value is not None:
                normalized["contrast"] = _clamp(value, 100)
            else:
                _log.warning("Ignoring invalid saved contrast.")
        for key in ("veil", "warmth"):
            if key in data:
                value = _saved_integer(data[key])
                if value is not None:
                    normalized[key] = _clamp(value, 100)
                else:
                    _log.warning("Ignoring invalid saved %s.", key)
        return normalized


def _saved_integer(value) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


def _window_handle(window):
    if window is None:
        return None
    native = getattr(window, "native", None)
    if native is None:
        return None
    handle = getattr(native, "Handle", None)
    if handle is None:
        return None
    if hasattr(handle, "ToInt64"):
        return handle.ToInt64()
    try:
        return int(handle)
    except (TypeError, ValueError):
        return None
