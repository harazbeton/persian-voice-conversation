"""Tests for the listening stage's API cooldown and local warm-up.

When the API is down, "auto" listening should stop paying the failed call on
every turn: a transient failure starts a short cooldown during which Shenava
answers directly. Config errors must NOT start that cooldown, so fixing a key
or model takes effect immediately.

Run from the package folder:
    python -m unittest tests.test_stt_cooldown -v
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import stt  # noqa: E402


def _cfg():
    return {"stages": {"listen": "auto"}}


class ApiCooldownTest(unittest.TestCase):
    def setUp(self):
        stt.clear_api_cooldown()
        stt.API_COOLDOWN_SECONDS = 60

    def tearDown(self):
        stt.clear_api_cooldown()
        stt.API_COOLDOWN_SECONDS = 60

    def test_transient_failure_starts_cooldown_and_next_turn_skips_the_api(self):
        calls = {"api": 0}

        def failing_api(path, cfg, env):
            calls["api"] += 1
            raise stt.STTError("HTTP 503: busy", transient=True)

        with mock.patch.object(
            stt, "shenava_status", return_value={"ready": True}
        ), mock.patch.object(stt, "_try_api_chain", side_effect=failing_api), mock.patch.object(
            stt, "transcribe_local", return_value="متن"
        ) as local:
            first = stt.transcribe("x.wav", _cfg(), {})
            second = stt.transcribe("x.wav", _cfg(), {})

        self.assertEqual(first[1], "local")
        self.assertEqual(second[1], "local")
        # The first turn tried the API; the second skipped it via cooldown.
        self.assertEqual(calls["api"], 1)
        self.assertEqual(local.call_count, 2)
        self.assertIn("صرف‌نظر", second[2])
        self.assertTrue(stt._api_in_cooldown())

    def test_config_error_does_not_start_a_cooldown(self):
        with mock.patch.object(
            stt, "shenava_status", return_value={"ready": True}
        ), mock.patch.object(
            stt,
            "_try_api_chain",
            side_effect=stt.STTError("کلید تنظیم نشده است", transient=False),
        ), mock.patch.object(stt, "transcribe_local", return_value="متن"):
            text, engine, note = stt.transcribe("x.wav", _cfg(), {})

        self.assertEqual(engine, "local")
        self.assertFalse(stt._api_in_cooldown())

    def test_success_clears_an_expired_cooldown(self):
        # Pretend a past failure happened, then let it expire; a successful
        # API call should reset the marker to zero.
        stt._note_api_failure()
        stt._api_down_until = 0.0  # expired, so the API is tried again
        with mock.patch.object(
            stt, "shenava_status", return_value={"ready": True}
        ), mock.patch.object(stt, "_try_api_chain", return_value=("از API", 0)):
            text, engine, note = stt.transcribe("x.wav", _cfg(), {})

        self.assertEqual(engine, "api")
        self.assertEqual(text, "از API")
        self.assertEqual(stt._api_down_until, 0.0)

    def test_auto_without_local_and_api_down_raises(self):
        with mock.patch.object(
            stt, "shenava_status", return_value={"ready": False}
        ), mock.patch.object(
            stt, "_try_api_chain", side_effect=stt.STTError("HTTP 503")
        ):
            with self.assertRaises(stt.STTError):
                stt.transcribe("x.wav", _cfg(), {})


class WarmLocalTest(unittest.TestCase):
    def test_warm_is_a_noop_when_the_model_is_missing(self):
        with mock.patch.object(
            stt, "shenava_status", return_value={"ready": False}
        ):
            self.assertFalse(stt.warm_local())

    def test_warm_reports_true_when_the_recognizer_loads(self):
        with mock.patch.object(
            stt, "shenava_status", return_value={"ready": True}
        ), mock.patch.object(stt, "_get_recognizer", return_value=object()):
            self.assertTrue(stt.warm_local())


if __name__ == "__main__":
    unittest.main()
