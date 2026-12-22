"""Tests for Skip selection and post-wave Hero/Tower upgrade timing."""

from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

import autoplay
from autoplay import Player, Screen, Vision, WAVE_HERO_HOME_WAIT
from tower_upgrade import TowerUpgrade


class SkipSelectionTests(unittest.TestCase):
    def test_first_verified_frame_is_selected_without_menu_delay(self):
        for mode in ("skip10", "skip20", "skip30"):
            for humanize in (False, True):
                with self.subTest(mode=mode, humanize=humanize):
                    tier = int(mode[4:])
                    player = Player(mode, lambda *args: None, humanize=humanize)
                    offer = Screen("skip", (888, 216), gems=100,
                                   skip_options=((tier, (469, 365)),))
                    action = player.feed(0, offer)
                    self.assertEqual(action.name, f"select Wave Skip {tier}")
                    self.assertIsNone(player.feed(0.3, offer))  # do not double spend

    def test_live_play_uses_fast_humanized_skip_tap(self):
        args = SimpleNamespace(mode="wave", skip=10, tap=True, humanize=True,
                               upgrade_hero=None, upgrade_tower=None, upgrade_gems=None,
                               upgrade_levels=None, auto_captcha=False, ads=False,
                               video=None, serial="device", seconds=1)
        frame = Image.new("RGB", (1280, 720))
        offer = Screen("skip", (888, 216), gems=11, skip_options=((10, (469, 365)),))
        with patch.object(autoplay, "ensure_adb_connected", return_value="device"), \
                patch.object(autoplay, "adb_frames", return_value=iter([(0, frame)])), \
                patch.object(autoplay, "foreground_window", return_value=("com.raongames.growcastle", "game")), \
                patch.object(autoplay, "Vision") as vision, \
                patch.object(autoplay, "human_tap", return_value=(469, 365)) as tap, \
                patch("builtins.print"):
            # play() refreshes the serial with dataclasses.replace.
            from emulator import EmulatorTarget
            target = EmulatorTarget(emulator="ldplayer", adb=Path("adb"), serial="device",
                                    instance="test", display_name="test")
            vision.return_value.classify.return_value = offer
            autoplay.play(args, target, lambda *args: None, None)
            self.assertEqual(vision.call_args.kwargs["skip_tier"], 10)
            self.assertEqual(tap.call_args.kwargs["duration_range"], (35, 60))
            self.assertEqual(tap.call_args.args[2], (469, 365))

    def test_waits_for_requested_button_and_then_selects_it(self):
        for tier in (10, 20, 30):
            with self.subTest(tier=tier):
                messages = []
                player = Player("wave", lambda t, m: messages.append(m), skip_waves=tier)
                unresolved = Screen("skip", (888, 216), gems=100)
                player.feed(0, unresolved)
                self.assertIsNone(player.feed(0.3, unresolved))
                self.assertIsNone(player.feed(1.0, unresolved))
                self.assertEqual(len(messages), 1)
                ready = Screen("skip", (888, 216), gems=100,
                               skip_options=((tier, (469, 365)),))
                action = player.feed(1.1, ready)
                self.assertEqual(action.name, f"select Wave Skip {tier}")
                self.assertEqual(action.point, (469, 365))

    def test_waits_when_gems_unreadable_and_closes_only_when_insufficient(self):
        player = Player("skip10", lambda *args: None)
        no_gems = Screen("skip", (888, 216), skip_options=((10, (469, 365)),))
        player.feed(0, no_gems)
        self.assertIsNone(player.feed(2, no_gems))
        action = player.feed(2.1, Screen("skip", (888, 216), gems=9))
        self.assertEqual(action.name, "close Wave Skip")

    def test_normal_wave_closes_skip_immediately_but_replay_keeps_delay(self):
        for humanize in (False, True):
            with self.subTest(mode="wave", humanize=humanize):
                player = Player("wave", lambda *args: None, humanize=humanize)
                offer = Screen("skip", (888, 216), gems=100)
                action = player.feed(0, offer)
                self.assertEqual(action.name, "close Wave Skip")
                self.assertIsNone(player.feed(0.3, offer))  # do not double close
        player = Player("replay", lambda *args: None, skip_waves=10)
        offer = Screen("skip", (888, 216), gems=100, skip_options=((10, (469, 365)),))
        self.assertIsNone(player.feed(0, offer))
        self.assertEqual(player.feed(0.3, offer).name, "close Wave Skip")

    def test_selected_skill_casts_immediately_after_closing_skip_dialog(self):
        from autoplay import CAST_SLOT_ALIASES
        for token in ("archer1", "skill1", "skill9"):
            with self.subTest(token=token):
                index = CAST_SLOT_ALIASES[token]
                player = Player("wave", lambda *args: None, skip_close_cast=index)
                offer = Screen("skip", (888, 216), gems=100,
                               skip_options=((10, (469, 365)),))
                close_action = player.feed(0, offer)
                self.assertEqual(close_action.name, "close Wave Skip")
                self.assertIsNone(player.feed(0.01, Screen("battle", ready=())))
                action = player.feed(0.02, Screen("battle", ready=(index,)))
                self.assertIn("after closing Wave Skip", action.name)
                self.assertEqual(action.point, (autoplay.SKILLS[index][1], autoplay.SKILLS[index][3]))

    def test_selected_skill_casts_on_first_battle_frame_after_skip_closes(self):
        from autoplay import CAST_SLOT_ALIASES
        index = CAST_SLOT_ALIASES["skill1"]
        player = Player("wave", lambda *args: None, skip_close_cast=index)
        offer = Screen("skip", (888, 216), gems=100)
        self.assertEqual(player.feed(0, offer).name, "close Wave Skip")
        action = player.feed(0.01, Screen("battle", ready=(index,)))
        self.assertIn("after closing Wave Skip", action.name)
        self.assertEqual(action.point, (autoplay.SKILLS[index][1], autoplay.SKILLS[index][3]))

    def test_no_selected_skill_keeps_normal_entry_delay(self):
        player = Player("wave", lambda *args: None)
        offer = Screen("skip", (888, 216), gems=100)
        player.feed(0, offer)
        player.feed(0.3, offer)
        self.assertIsNone(player.feed(0.31, Screen("battle", ready=(2,))))
        self.assertEqual(player.feed(0.46, Screen("battle", ready=(2,))).name, "cast skill 1")


class SkipVisionTests(unittest.TestCase):
    def setUp(self):
        self.vision = Vision()
        crop = np.asarray(Image.open(Path(__file__).parent / "fixtures" / "wave_skip_buttons.png").convert("RGB"))
        self.rgb = np.zeros((720, 1280, 3), dtype=np.int16)
        self.rgb[300:465, 400:880] = crop

    def test_fast_recognition_and_original_full_search(self):
        points = {10: (469, 365), 20: (639, 365), 30: (809, 365)}
        self.assertEqual(dict(self.vision.detect_skip_options(self.rgb)), points)
        for tier, point in points.items():
            with self.subTest(tier=tier):
                self.assertEqual(self.vision.detect_skip_options(self.rgb, target_tier=tier), ((tier, point),))

    def test_fast_path_checks_labels_instead_of_assuming_position(self):
        first = self.rgb[300:465, 400:550].copy()
        third = self.rgb[300:465, 740:890].copy()
        self.rgb[300:465, 400:550] = third
        self.rgb[300:465, 740:890] = first
        self.assertEqual(self.vision.detect_skip_options(self.rgb, target_tier=10), ((10, (809, 365)),))
        self.assertEqual(self.vision.detect_skip_options(self.rgb, target_tier=30), ((30, (469, 365)),))

    def test_unreadable_button_is_not_guessed(self):
        self.rgb[335:370, 430:510] = 0
        found = dict(self.vision.detect_skip_options(self.rgb, target_tier=10))
        self.assertNotIn(10, found)
        self.assertEqual(found.get(20), (639, 365))


class WaveHeroWaitTests(unittest.TestCase):
    def player(self, mode, target="hero", watch_ads=False):
        upgrade = TowerUpgrade(lambda *args: None, target=target, hero_slot=1)
        return Player(mode, lambda *args: None, tower=upgrade, watch_ads=watch_ads)

    def test_wave_waits_after_battle_even_when_no_victory_or_ads(self):
        for mode in ("wave", "skip10", "skip20", "skip30"):
            with self.subTest(mode=mode):
                player = self.player(mode)
                player.feed(0, Screen("battle"))
                home = Screen("home", gems=100, layout="hero")
                self.assertIsNone(player.feed(1, home))
                self.assertIsNone(player.feed(1 + WAVE_HERO_HOME_WAIT - 0.01, home))
                action = player.feed(1 + WAVE_HERO_HOME_WAIT, home)
                self.assertEqual((action.name, action.point), ("open Hero slot 1", (293, 92)))

    def test_wave_victory_with_ads_and_humanized_wait(self):
        import random
        upgrade = TowerUpgrade(lambda *args: None, target="hero", hero_slot=1,
                               humanize=True, rng=random.Random(123))
        player = Player("wave", lambda *args: None, tower=upgrade, watch_ads=True,
                        humanize=True, rng=random.Random(123))
        player.feed(0, Screen("battle"))
        player.feed(1, Screen("victory"))
        home = Screen("home", gems=100, layout="hero")
        self.assertIsNone(player.feed(2, home))
        self.assertIsNone(player.feed(5.9, home))
        self.assertIsNone(player.feed(6.0, home))  # first post-victory upgrade observation
        self.assertEqual(player.feed(6.8, home).name, "open Hero slot 1")

    def test_wait_restarts_if_home_is_interrupted(self):
        player = self.player("wave")
        player.feed(0, Screen("battle"))
        home = Screen("home", gems=100, layout="hero")
        player.feed(1, home)
        player.feed(3, Screen("captcha"))
        self.assertIsNone(player.feed(4, home))
        self.assertIsNone(player.feed(7.9, home))
        self.assertIsNone(player.feed(8, home))
        self.assertEqual(player.feed(8.2, home).name, "open Hero slot 1")

    def test_replay_and_tower_upgrade_timing_unchanged(self):
        for mode, target, expected in (("replay", "hero", "open Hero slot 1"),
                                       ("wave", "tower", "show castle layers")):
            with self.subTest(mode=mode, target=target):
                player = self.player(mode, target)
                player.feed(0, Screen("battle"))
                home = Screen("home", gems=100, layout="hero")
                self.assertIsNone(player.feed(1, home))
                self.assertEqual(player.feed(1.2, home).name, expected)

    def test_no_extra_wait_at_initial_home_or_for_normal_wave(self):
        home = Screen("home", gems=100, layout="hero")
        player = self.player("wave")
        self.assertIsNone(player.feed(0, home))
        self.assertEqual(player.feed(0.2, home).name, "open Hero slot 1")
        plain = Player("wave", lambda *args: None, watch_ads=False)
        plain.feed(0, Screen("battle"))
        plain.feed(1, home)
        self.assertEqual(plain.feed(1.9, home).name, "start next Battle")


class WaveTowerWaitTests(unittest.TestCase):
    def player(self, *, watch_ads=False, threshold=50):
        upgrade = TowerUpgrade(lambda *args: None, target="tower", gem_threshold=threshold)
        return Player("wave", lambda *args: None, tower=upgrade, watch_ads=watch_ads)

    def test_in_battle_threshold_arms_upgrade_after_wave_without_ad(self):
        player = self.player(watch_ads=True)
        player.feed(0, Screen("battle", gems=50))
        self.assertTrue(player.wave_tower_wait_pending)
        home = Screen("home", gems=50, layout="castle")
        self.assertIsNone(player.feed(1, home))
        self.assertIsNone(player.feed(1 + WAVE_HERO_HOME_WAIT - 0.01, home))
        action = player.feed(1 + WAVE_HERO_HOME_WAIT, home)
        self.assertEqual((action.name, action.point), ("open Castle tower", (380, 366)))
        self.assertIsNone(player.ad)

    def test_gold_offer_does_not_force_ad_before_earned_tower_upgrade(self):
        player = self.player(watch_ads=True)
        player.feed(0, Screen("battle", gems=100))
        gold = Screen("gold", (626, 649), gems=100, layout="castle")
        self.assertIsNone(player.feed(1, gold))
        self.assertEqual(player.screen, "home")
        self.assertIsNone(player.ad)
        action = player.feed(1 + WAVE_HERO_HOME_WAIT, gold)
        self.assertEqual(action.name, "open Castle tower")
        self.assertIsNone(player.ad)

    def test_below_threshold_does_not_arm_tower_upgrade(self):
        player = self.player(threshold=50)
        player.feed(0, Screen("battle", gems=49))
        self.assertFalse(player.wave_tower_wait_pending)

    def test_unreadable_frame_keeps_verified_in_battle_reading(self):
        player = self.player()
        player.feed(0, Screen("battle", gems=60))
        player.feed(0.2, Screen("battle", gems=None))
        self.assertTrue(player.wave_tower_wait_pending)

    def test_verified_insufficient_home_reading_cancels_armed_upgrade(self):
        player = self.player()
        player.feed(0, Screen("battle", gems=100))
        home = Screen("home", gems=49, layout="castle")
        self.assertIsNone(player.feed(1, home))
        action = player.feed(1.9, home)
        self.assertEqual(action.name, "start next Battle")
        self.assertFalse(player.wave_tower_wait_pending)

    def test_lower_later_battle_reading_does_not_clear_armed_wave(self):
        player = self.player()
        player.feed(0, Screen("battle", gems=60))
        player.feed(0.2, Screen("battle", gems=40))
        self.assertTrue(player.wave_tower_wait_pending)


class BattleGemVisionTests(unittest.TestCase):
    def test_battle_screen_reads_white_gem_counter(self):
        vision = Vision()
        rgb = np.asarray(
            Image.open(Path(__file__).parent / "fixtures" / "battle_wave_adb.png").convert("RGB"),
            dtype=np.int16,
        )
        with patch.object(vision, "white_gems", return_value=75) as read_gems:
            screen = vision._classify_game_screen(rgb)
        self.assertEqual(screen.name, "battle")
        self.assertEqual(screen.gems, 75)
        read_gems.assert_called_once_with(rgb)


if __name__ == "__main__":
    unittest.main()
