import ctypes
import http.client
import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from bridge import picture
from bridge.gamma import identity_ramp
from bridge.monitor import geometry, virtual_geometry
from bridge.server import _is_within, make_handler
from bridge.service import Service
from bridge import tray as tray_module


class RegressionTests(unittest.TestCase):
    def test_corrupt_and_invalid_settings_are_ignored_per_field(self):
        with tempfile.TemporaryDirectory() as folder:
            service = Service.__new__(Service)
            service._settings_path = str(Path(folder) / "settings.json")
            Path(service._settings_path).write_text(
                '{"version": 4, "brightness": "broken", "contrast": 140, "veil": 20.5}',
                encoding="utf-8",
            )

            self.assertEqual(
                service._read_settings(),
                {"version": 4, "contrast": 100},
            )

            Path(service._settings_path).write_text('{"version": "broken"}', encoding="utf-8")
            self.assertEqual(service._read_settings(), {})
            Path(service._settings_path).write_text("{", encoding="utf-8")
            self.assertEqual(service._read_settings(), {})

    def test_settings_save_replaces_file_atomically(self):
        with tempfile.TemporaryDirectory() as folder:
            service = Service.__new__(Service)
            service._settings_path = str(Path(folder) / "settings.json")
            service._lock = threading.Lock()
            service.brightness = 42
            service.contrast = 50
            service.veil = 10
            service.warmth = 5
            Path(service._settings_path).write_text('{"old": true}', encoding="utf-8")

            service._save_now()

            saved = json.loads(Path(service._settings_path).read_text(encoding="utf-8"))
            self.assertEqual(saved["brightness"], 42)
            self.assertEqual(saved["warmth"], 5)
            self.assertEqual(list(Path(folder).glob(".settings-*.tmp")), [])

    def test_preset_preserves_brightness_when_disconnected(self):
        service = Service.__new__(Service)
        service._lock = threading.Lock()
        service.connected = False
        service.brightness = 37
        service.apply = lambda partial: partial

        self.assertEqual(
            service.apply_preset("night"),
            {"brightness": 37, "veil": 55, "warmth": 48},
        )

    def test_static_root_check_rejects_sibling_prefix(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "dist"
            sibling = Path(folder) / "dist-private"
            root.mkdir()
            sibling.mkdir()

            self.assertFalse(_is_within((sibling / "secret.txt").resolve(), root.resolve()))
            self.assertTrue(_is_within((root / "index.html").resolve(), root.resolve()))

    def test_virtual_geometry_contains_primary_monitor(self):
        primary = geometry()
        virtual = virtual_geometry()

        self.assertLessEqual(virtual["left"], primary["left"])
        self.assertLessEqual(virtual["top"], primary["top"])
        self.assertGreaterEqual(virtual["right"], primary["right"])
        self.assertGreaterEqual(virtual["bottom"], primary["bottom"])

    def test_gamma_identity_ramp_is_read_only_utility(self):
        ramp = identity_ramp()
        self.assertEqual(len(ramp), 768)
        self.assertEqual(ramp[0], 0)
        self.assertEqual(ramp[255], 65535)

    def test_contrast_release_restores_previous_effect(self):
        current = [0.0] * 25
        for index in range(5):
            current[index * 5 + index] = 1.0

        def read_effect(pointer):
            target = ctypes.cast(pointer, ctypes.POINTER(ctypes.c_float * 25)).contents
            for index, value in enumerate(current):
                target[index] = value
            return True

        def set_effect(pointer):
            target = ctypes.cast(pointer, ctypes.POINTER(ctypes.c_float * 25)).contents
            current[:] = list(target)
            return True

        picture._ready = False
        picture._previous_effect = None
        picture._last_effect = None
        with (
            patch.object(picture._mag, "MagInitialize", return_value=True),
            patch.object(picture._mag, "MagUninitialize", return_value=True),
            patch.object(picture._mag, "MagSetFullscreenColorEffect", side_effect=set_effect),
            patch.object(picture, "_get_fullscreen_effect", side_effect=read_effect),
        ):
            self.assertTrue(picture.set_contrast(75))
            self.assertTrue(picture.set_contrast(50))

        self.assertEqual(current, [1.0 if i % 6 == 0 else 0.0 for i in range(25)])
        picture._ready = False
        picture._previous_effect = None
        picture._last_effect = None

    def test_contrast_release_leaves_an_external_effect_untouched(self):
        current = [0.0] * 25
        for index in range(5):
            current[index * 5 + index] = 1.0

        def read_effect(pointer):
            target = ctypes.cast(pointer, ctypes.POINTER(ctypes.c_float * 25)).contents
            for index, value in enumerate(current):
                target[index] = value
            return True

        def set_effect(pointer):
            target = ctypes.cast(pointer, ctypes.POINTER(ctypes.c_float * 25)).contents
            current[:] = list(target)
            return True

        picture._ready = False
        picture._previous_effect = None
        picture._last_effect = None
        with (
            patch.object(picture._mag, "MagInitialize", return_value=True),
            patch.object(picture._mag, "MagUninitialize", return_value=True),
            patch.object(picture._mag, "MagSetFullscreenColorEffect", side_effect=set_effect),
            patch.object(picture, "_get_fullscreen_effect", side_effect=read_effect),
        ):
            self.assertTrue(picture.set_contrast(75))
            current[0] = 0.75
            self.assertTrue(picture.set_contrast(50))

        self.assertEqual(current[0], 0.75)
        picture._ready = False
        picture._previous_effect = None
        picture._last_effect = None

    def test_contrast_release_failure_is_reported_and_retryable(self):
        current = [0.0] * 25
        for index in range(5):
            current[index * 5 + index] = 1.0

        def read_effect(pointer):
            target = ctypes.cast(pointer, ctypes.POINTER(ctypes.c_float * 25)).contents
            for index, value in enumerate(current):
                target[index] = value
            return True

        def set_effect(pointer):
            target = ctypes.cast(pointer, ctypes.POINTER(ctypes.c_float * 25)).contents
            current[:] = list(target)
            return True

        calls = 0

        def flaky_set_effect(pointer):
            nonlocal calls
            calls += 1
            if calls == 2:
                return False
            return set_effect(pointer)

        picture._ready = False
        picture._previous_effect = None
        picture._last_effect = None
        with (
            patch.object(picture._mag, "MagInitialize", return_value=True),
            patch.object(picture._mag, "MagUninitialize", return_value=True),
            patch.object(picture._mag, "MagSetFullscreenColorEffect", side_effect=flaky_set_effect),
            patch.object(picture, "_get_fullscreen_effect", side_effect=read_effect),
        ):
            self.assertTrue(picture.set_contrast(75))
            self.assertFalse(picture.set_contrast(50))
            self.assertTrue(picture._ready)
            self.assertTrue(picture.set_contrast(50))

        self.assertFalse(picture._ready)
        picture._previous_effect = None
        picture._last_effect = None

    def test_http_rejects_malformed_content_length_and_traversal(self):
        class FakeService:
            def snapshot(self):
                return {}

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "dist"
            sibling = Path(folder) / "dist-private"
            root.mkdir()
            sibling.mkdir()
            (root / "index.html").write_text("safe", encoding="utf-8")
            (sibling / "secret.txt").write_text("secret", encoding="utf-8")

            server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(FakeService(), root))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                connection = http.client.HTTPConnection(*server.server_address, timeout=2)
                connection.request("GET", "/%2e%2e/dist-private/secret.txt")
                response = connection.getresponse()
                self.assertEqual(response.read(), b"safe")
                connection.close()

                connection = http.client.HTTPConnection(*server.server_address, timeout=2)
                connection.request(
                    "POST",
                    "/api/window",
                    body=b"{}",
                    headers={"Content-Length": "invalid", "Connection": "close"},
                )
                response = connection.getresponse()
                self.assertEqual(response.status, 400)
                self.assertIn(b"Content-Length", response.read())
                connection.close()

                connection = http.client.HTTPConnection(*server.server_address, timeout=2)
                connection.request(
                    "POST",
                    "/api/window",
                    body=b"",
                    headers={"Content-Length": "100001", "Connection": "close"},
                )
                response = connection.getresponse()
                self.assertEqual(response.status, 413)
                response.read()
                connection.close()
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

    def test_tray_wheel_hit_test_uses_shell_icon_rect_at_current_cursor(self):
        tray = tray_module.Tray(None, None, lambda _step: None)
        tray.hwnd = 1
        tray.ok = True
        tray._icon_rect = lambda: tray_module.RECT(100, 100, 124, 124)
        info = tray_module.MSLLHOOKSTRUCT()
        info.mouseData = 120 << 16
        posted = []

        def get_cursor_pos(pointer):
            point = ctypes.cast(pointer, ctypes.POINTER(tray_module.POINT)).contents
            point.x, point.y = 110, 110
            return True

        with (
            patch.object(tray_module.user32, "GetCursorPos", side_effect=get_cursor_pos),
            patch.object(tray_module.user32, "PostMessageW", side_effect=lambda *args: posted.append(args) or True),
            patch.object(tray_module.user32, "CallNextHookEx", return_value=0),
        ):
            result = tray._mouse(0, tray_module.WM_MOUSEWHEEL, ctypes.pointer(info))

        self.assertEqual(result, 1)
        self.assertEqual(posted[0][1], tray_module.WM_APP_SCROLL)


if __name__ == "__main__":
    unittest.main()
