"""Regression checks for per-instance pywebview command dispatch."""
from pathlib import Path
import tempfile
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
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.settings_dir = directory.name

    def api(self):
        """Keep every test off the real settings file next to gui.py."""
        return gui.AutoGCGui(settings_path=Path(self.settings_dir) / gui.SETTINGS_FILENAME)

    def test_native_webview_window_is_not_public_api_surface(self):
        api = self.api()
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
        api = self.api()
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
        api = self.api()
        with patch.object(gui.subprocess, "Popen", return_value=FakeProcess()), patch.object(gui.threading, "Thread", FakeThread):
            self.assertTrue(api.start_instance("Pie64", self.config("wave"))["ok"])
            result = api.start_instance("Pie64", self.config("replay"))
            self.assertFalse(result["ok"])
            self.assertIn("đang chạy", result["error"])


class SettingsPersistenceTests(TestCase):
    """The GUI restores the last-used configuration on the next launch."""

    def api(self, directory):
        return gui.AutoGCGui(settings_path=Path(directory) / gui.SETTINGS_FILENAME)

    def config(self, **overrides):
        config = WebviewApiTests.config(self, "wave")
        config.update({"smith_hp_threshold": "35", "skip_close_cast": "skill2",
                       "cast_mode": "custom", "boss_only_slot9": True,
                       "cast": {"skill1": {"enabled": True, "count": "3"}},
                       "boss_cast": {"skill9": True}})
        config.update(overrides)
        return config

    def test_settings_round_trip_across_restarts(self):
        with tempfile.TemporaryDirectory() as directory:
            first = self.api(directory)
            saved = first.save_settings({"defaults": self.config(),
                                         "instances": {"Pie64": self.config(mode="replay")},
                                         "last_key": "Pie64"})
            self.assertTrue(saved["ok"])
            self.assertTrue(first.settings_path.is_file())

            second = self.api(directory)  # a fresh launch
            loaded = second.load_settings()
            self.assertTrue(loaded["ok"])
            self.assertEqual(loaded["last_key"], "Pie64")
            self.assertEqual(loaded["instances"]["Pie64"]["mode"], "replay")
            self.assertEqual(loaded["defaults"]["smith_hp_threshold"], "35")
            self.assertEqual(loaded["defaults"]["skip_close_cast"], "skill2")
            self.assertTrue(loaded["defaults"]["boss_only_slot9"])
            self.assertTrue(loaded["defaults"]["cast"]["skill1"]["enabled"])
            self.assertEqual(loaded["defaults"]["cast"]["skill1"]["count"], "3")
            self.assertTrue(loaded["defaults"]["boss_cast"]["skill9"])
            self.assertFalse(loaded["defaults"]["boss_cast"]["skill1"])

    def test_missing_or_broken_file_falls_back_to_empty_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            api = self.api(directory)
            self.assertEqual(api.load_settings()["instances"], {})
            api.settings_path.write_text("{not json", encoding="utf-8")
            loaded = api.load_settings()
            self.assertTrue(loaded["ok"])
            self.assertEqual((loaded["instances"], loaded["defaults"], loaded["last_key"]), ({}, {}, ""))

    def test_unknown_keys_are_dropped_and_flags_are_coerced(self):
        with tempfile.TemporaryDirectory() as directory:
            api = self.api(directory)
            api.save_settings({"defaults": {"mode": "skip30", "tap": "false", "humanize": "true",
                                            "bogus": 1, "cast": {"skill1": {"enabled": True}},
                                            "boss_cast": {"skill9": 1}}})
            defaults = api.load_settings()["defaults"]
            self.assertEqual(defaults["mode"], "skip30")
            self.assertFalse(defaults["tap"])
            self.assertTrue(defaults["humanize"])
            self.assertNotIn("bogus", defaults)
            self.assertEqual(defaults["cast"]["skill1"], {"enabled": True, "count": "∞"})
            self.assertTrue(defaults["boss_cast"]["skill9"])

    def test_run_remembers_the_configuration_used(self):
        with tempfile.TemporaryDirectory() as directory:
            api = self.api(directory)
            config = self.config(mode="skip20")
            with patch.object(gui.subprocess, "Popen", return_value=FakeProcess()), \
                    patch.object(gui.threading, "Thread", FakeThread):
                self.assertTrue(api.start_instance("Pie64_2", config)["ok"])
            loaded = self.api(directory).load_settings()
            self.assertEqual(loaded["last_key"], "Pie64_2")
            self.assertEqual(loaded["instances"]["Pie64_2"]["mode"], "skip20")
            self.assertEqual(loaded["defaults"]["mode"], "skip20")
            self.assertTrue(loaded["instances"]["Pie64_2"]["boss_only_slot9"])

    def test_chosen_player_path_is_remembered(self):
        with tempfile.TemporaryDirectory() as directory:
            player = Path(directory) / "HD-Player.exe"
            player.touch()
            first = self.api(directory)
            first._remember_player_path(player)
            self.assertEqual(first.player_path, player)
            self.assertEqual(self.api(directory).player_path, player)
            saved = self.api(directory).load_settings()
            self.assertEqual(saved["player_path"], str(player))

    def test_read_only_folder_falls_back_to_the_home_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            blocker = Path(directory) / "not-a-folder"
            blocker.write_text("x", encoding="utf-8")
            api = gui.AutoGCGui()
            api.settings_path = blocker / gui.SETTINGS_FILENAME
            with patch.object(Path, "home", return_value=Path(directory)):
                result = api.save_settings({"defaults": self.config()})
                self.assertTrue(result["ok"])
                self.assertEqual(api.settings_path, Path(directory) / gui.SETTINGS_FILENAME)
                self.assertTrue(result["path"].endswith(gui.SETTINGS_FILENAME))

    def test_slot9_flag_reaches_the_worker_command(self):
        with tempfile.TemporaryDirectory() as directory:
            api = self.api(directory)
            spawned = []

            def fake_popen(command, **kwargs):
                spawned.append(command)
                return FakeProcess()

            with patch.object(gui.subprocess, "Popen", side_effect=fake_popen), \
                    patch.object(gui.threading, "Thread", FakeThread):
                api.start_instance("Pie64", self.config(boss_only_slot9=True,
                                                       boss_cast_enabled=True,
                                                       boss_cast={"skill1": True}))
                api.start_instance("Pie64_1", self.config(boss_only_slot9=False))
            self.assertIn("--boss-only-slot9", spawned[0])
            self.assertIn("--no-boss-only-slot9", spawned[1])
            self.assertNotIn("--boss-only-slot9", spawned[1])
