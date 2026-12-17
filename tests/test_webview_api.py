"""Regression checks for per-instance pywebview command dispatch."""
from unittest import TestCase
from unittest.mock import patch

import gui


class FakeProcess:
    def __init__(self):
        self.stdout = None
        self.terminated = False

    def poll(self):
        return -15 if self.terminated else None

    def terminate(self):
        self.terminated = True


class FakeThread:
    def __init__(self, *args, **kwargs):
        pass

    def start(self):
        pass


class WebviewApiTests(TestCase):
    def test_native_webview_window_is_not_public_api_surface(self):
        api = gui.AutoGCGui()
        self.assertFalse(hasattr(api, "window"))
        self.assertIn("_window", vars(api))

    def config(self, mode):
        return {
            "mode": mode, "seconds": "0", "tap": False, "captcha": True,
            "ads": True, "humanize": True, "upgrade": "Không nâng cấp",
            "upgrade_gems": "50", "hero_slot": "3", "cast_mode": "auto", "cast": {},
            "boss_cast_enabled": False, "boss_cast": {},
        }

    def test_each_instance_gets_its_own_mode_and_stop(self):
        api = gui.AutoGCGui()
        spawned = []

        def fake_popen(command, **kwargs):
            proc = FakeProcess()
            spawned.append((command, proc))
            return proc

        with patch.object(gui.subprocess, "Popen", side_effect=fake_popen), patch.object(gui.threading, "Thread", FakeThread):
            first = api.start_instance("Pie64", self.config("wave"))
            boss_config = self.config("skip30")
            boss_config.update(boss_cast_enabled=True, boss_cast={"skill1": True, "archer2": True})
            second = api.start_instance("Pie64_1", boss_config)
            self.assertTrue(first["ok"])
            self.assertTrue(second["ok"])
            self.assertEqual(spawned[0][0][spawned[0][0].index("--mode") + 1], "wave")
            self.assertEqual(spawned[1][0][spawned[1][0].index("--mode") + 1], "skip30")
            self.assertEqual(spawned[1][0][spawned[1][0].index("--instance") + 1], "Pie64_1")
            self.assertEqual(spawned[1][0][spawned[1][0].index("--boss-cast-slots") + 1], "archer2,skill1")
            self.assertTrue(api.stop_instance("Pie64")["ok"])
            self.assertTrue(spawned[0][1].terminated)
            self.assertFalse(spawned[1][1].terminated)

    def test_rejects_duplicate_live_session_for_same_instance(self):
        api = gui.AutoGCGui()
        with patch.object(gui.subprocess, "Popen", return_value=FakeProcess()), patch.object(gui.threading, "Thread", FakeThread):
            self.assertTrue(api.start_instance("Pie64", self.config("wave"))["ok"])
            result = api.start_instance("Pie64", self.config("replay"))
            self.assertFalse(result["ok"])
            self.assertIn("đang chạy", result["error"])
