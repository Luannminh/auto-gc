from dataclasses import replace
import unittest
from unittest.mock import patch, sentinel

import bluestacks_captcha as live
from captcha import Result, SLOT_NAMES


class CaptchaSelectionTests(unittest.TestCase):
    def test_guess_only_when_automatic_and_settled(self):
        result = Result(0, 2, None, None, 0)
        with patch.object(live, 'tap_cup') as tap, \
                patch.object(live._CAPTCHA_RNG, 'randrange', return_value=3) as random_slot:
            self.assertFalse(live.select_live_cup('adb', 'device', result, sentinel.board, allow_guess=False))
            self.assertFalse(live.select_live_cup('adb', 'device', replace(result, settled=False),
                                                 sentinel.board, allow_guess=True))
            with self.assertRaisesRegex(RuntimeError, 'stale'):
                live.select_live_cup('adb', 'device', result, sentinel.board, allow_guess=True, age=5)
            tap.assert_not_called()
            random_slot.assert_not_called()
            self.assertTrue(live.select_live_cup('adb', 'device', result, sentinel.board, allow_guess=True))
            random_slot.assert_called_once_with(len(SLOT_NAMES))
            tap.assert_called_once_with('adb', 'device', replace(result, final_slot=3), sentinel.board)

    def test_prediction_takes_priority(self):
        result = Result(0, 2, 1, 4, 6)
        with patch.object(live, 'tap_cup') as tap, patch.object(live._CAPTCHA_RNG, 'randrange') as random_slot:
            self.assertTrue(live.select_live_cup('adb', 'device', result, sentinel.board, allow_guess=True))
            random_slot.assert_not_called()
            tap.assert_called_once_with('adb', 'device', result, sentinel.board)
