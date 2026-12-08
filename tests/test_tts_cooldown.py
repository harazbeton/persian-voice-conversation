"""Tests for the speaking stage's API cooldown.

Answers are synthesized one sentence at a time, so an API outage would make
every sentence wait on the same failing call. A transient failure starts a
short cooldown during which Piper/Ava speak directly. Config errors must not
start that cooldown, and a missing local voice must not let the cooldown hide
the API.

Run from the package folder:
    python -m unittest tests.test_tts_cooldown -v
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tts  # noqa: E402


def _cfg():
    return {"stages": {"speak": "auto"}}


class TtsCooldownTest(unittest.TestCase):
    def setUp(self):
        tts.clear_api_cooldown()
        tts.TTS_API_COOLDOWN_SECONDS = 60

    def tearDown(self):
        tts.clear_api_cooldown()
        tts.TTS_API_COOLDOWN_SECONDS = 60

    def test_transient_failure_starts_cooldown_and_next_sentence_skips_the_api(self):
        calls = {"api": 0}

        def failing_api(text, cfg, env, out_wav):
            calls["api"] += 1
            raise tts.TTSUnavailable("HTTP 429: quota", transient=True)

        with mock.patch.object(
            tts, "piper_status", return_value={"ready": True}
        ), mock.patch.object(tts, "_try_api_chain", side_effect=failing_api), mock.patch.object(
            tts, "synthesize_local", return_value=("out.wav", "piper", "با Piper")
        ) as local:
            first = tts.synthesize("جملهٔ اول", _cfg(), {}, "out.wav")
            second = tts.synthesize("جملهٔ دوم", _cfg(), {}, "out.wav")

        self.assertEqual(first[1], "piper")
        self.assertEqual(second[1], "piper")
        # The first sentence tried the API; the second skipped it via cooldown.
        self.assertEqual(calls["api"], 1)
        self.assertEqual(local.call_count, 2)
        self.assertIn("صرف‌نظر", second[2])
        self.assertTrue(tts._api_in_cooldown())

    def test_config_error_does_not_start_a_cooldown(self):
        with mock.patch.object(
            tts, "piper_status", return_value={"ready": True}
        ), mock.patch.object(
            tts,
            "_try_api_chain",
            side_effect=tts.TTSUnavailable("کلید تنظیم نشده است", transient=False),
        ), mock.patch.object(
            tts, "synthesize_local", return_value=("out.wav", "piper", "با Piper")
        ):
            path, engine, note = tts.synthesize("سلام", _cfg(), {}, "out.wav")

        self.assertEqual(engine, "piper")
        self.assertFalse(tts._api_in_cooldown())

    def test_success_clears_an_expired_cooldown(self):
        tts._note_api_failure()
        tts._api_down_until = 0.0  # expired, so the API is tried again
        with mock.patch.object(
            tts, "piper_status", return_value={"ready": True}
        ), mock.patch.object(
            tts, "_try_api_chain", return_value=("out.wav", 22050, 0)
        ):
            path, engine, note = tts.synthesize("سلام", _cfg(), {}, "out.wav")

        self.assertEqual(engine, "api")
        self.assertEqual(tts._api_down_until, 0.0)

    def test_cooldown_does_not_hide_the_api_when_no_local_voice_exists(self):
        tts._note_api_failure()  # cooldown is active
        with mock.patch.object(
            tts, "piper_status", return_value={"ready": False}
        ), mock.patch.object(
            tts, "_try_api_chain", return_value=("out.wav", 22050, 0)
        ) as api:
            path, engine, note = tts.synthesize("سلام", _cfg(), {}, "out.wav")

        self.assertEqual(engine, "api")
        api.assert_called_once()


if __name__ == "__main__":
    unittest.main()
