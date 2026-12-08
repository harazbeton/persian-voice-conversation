"""Tests for the listening/speaking API fallback chains.

The settings page lets each audio stage keep an ordered chain: the primary API
entry, then extra fallback entries. These tests pin the order, the skip rules,
and the honest note when a fallback answered instead of the primary.
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config_store  # noqa: E402
import stt  # noqa: E402
import tts  # noqa: E402


class CandidatesTest(unittest.TestCase):
    def test_stt_chain_order_and_incomplete_entries(self):
        cfg = {
            "stt_api": {
                "provider": "openai",
                "model": "whisper-1",
                "base_url": "",
                "fallbacks": [
                    {"provider": "groq", "model": "whisper-large-v3"},
                    {"provider": "", "model": "ignored"},
                    {"provider": "openai", "model": "whisper-1"},
                    {"provider": "groq", "model": ""},
                ],
            }
        }
        chain = stt.api_candidates(cfg)
        self.assertEqual(
            [(e["provider"], e["model"]) for e in chain],
            [("openai", "whisper-1"), ("groq", "whisper-large-v3")],
        )

    def test_tts_chain_keeps_the_voice(self):
        cfg = {
            "tts_api": {
                "provider": "openai",
                "model": "tts-1",
                "voice": "alloy",
                "fallbacks": [
                    {"provider": "google", "model": "gemini-3.8-flash-tts", "voice": "Kore"}
                ],
            }
        }
        chain = tts.api_candidates(cfg)
        self.assertEqual(chain[1]["voice"], "Kore")
        self.assertEqual(chain[1]["provider"], "google")


class SttChainTest(unittest.TestCase):
    def setUp(self):
        stt.clear_api_cooldown()

    def tearDown(self):
        stt.clear_api_cooldown()

    def _cfg(self):
        return {
            "stages": {"listen": "api"},
            "stt_api": {
                "provider": "a",
                "model": "one",
                "fallbacks": [{"provider": "b", "model": "two"}],
            },
        }

    def test_falls_through_to_the_next_candidate(self):
        seen = []

        def fake(path, cfg, env, entry):
            seen.append(entry["model"])
            if entry["model"] == "one":
                raise stt.STTError("HTTP 503", transient=True)
            return "متن جایگزین"

        with mock.patch.object(stt, "_transcribe_entry", side_effect=fake):
            text, index = stt._try_api_chain("x.wav", self._cfg(), {})

        self.assertEqual(seen, ["one", "two"])
        self.assertEqual(text, "متن جایگزین")
        self.assertEqual(index, 1)

    def test_auto_note_names_the_fallback(self):
        cfg = self._cfg()
        cfg["stages"]["listen"] = "auto"

        def fake(path, cfg, env, entry):
            if entry["model"] == "one":
                raise stt.STTError("HTTP 503", transient=True)
            return "متن"

        with mock.patch.object(stt, "_transcribe_entry", side_effect=fake), \
                mock.patch.object(
                    stt, "shenava_status", return_value={"ready": True}
                ):
            text, engine, note = stt.transcribe("x.wav", cfg, {})

        self.assertEqual(engine, "api")
        self.assertIn("جایگزین", note)

    def test_auto_uses_local_after_every_api_candidate_fails(self):
        cfg = {
            "stages": {"listen": "auto"},
            "stt_api": {
                "provider": "a",
                "model": "one",
                "fallbacks": [{"provider": "b", "model": "two"}],
            },
        }
        with mock.patch.object(
            stt, "shenava_status", return_value={"ready": True}
        ), mock.patch.object(
            stt, "_transcribe_entry", side_effect=stt.STTError("HTTP 503")
        ), mock.patch.object(stt, "transcribe_local", return_value="لوکال"):
            text, engine, note = stt.transcribe("x.wav", cfg, {})

        self.assertEqual((text, engine), ("لوکال", "local"))
        self.assertIn("API", note)


class TtsChainTest(unittest.TestCase):
    def setUp(self):
        tts.clear_api_cooldown()

    def tearDown(self):
        tts.clear_api_cooldown()

    def _cfg(self):
        return {
            "stages": {"speak": "api"},
            "tts_api": {
                "provider": "a",
                "model": "one",
                "voice": "alloy",
                "fallbacks": [{"provider": "b", "model": "two", "voice": "Kore"}],
            },
        }

    def test_falls_through_and_keeps_the_fallback_voice(self):
        seen = []

        def fake(text, cfg, env, entry, out_wav):
            seen.append((entry["model"], entry["voice"]))
            if entry["model"] == "one":
                raise tts.TTSUnavailable("HTTP 429", transient=True)
            return out_wav, 24000, 0.0

        with mock.patch.object(tts, "_synthesize_entry", side_effect=fake):
            path, rate, index = tts._try_api_chain("سلام", self._cfg(), {}, "out.wav")

        self.assertEqual(seen, [("one", "alloy"), ("two", "Kore")])
        self.assertEqual(index, 1)
        self.assertEqual(path, "out.wav")

    def test_auto_note_names_the_fallback(self):
        cfg = self._cfg()
        cfg["stages"]["speak"] = "auto"

        def fake(text, cfg, env, entry, out_wav):
            if entry["model"] == "one":
                raise tts.TTSUnavailable("HTTP 429", transient=True)
            return out_wav, 24000, 0.0

        with mock.patch.object(tts, "_synthesize_entry", side_effect=fake):
            path, engine, note = tts.synthesize("سلام", cfg, {}, "out.wav")

        self.assertEqual(engine, "api")
        self.assertIn("جایگزین", note)

    def test_auto_uses_local_after_every_api_candidate_fails(self):
        cfg = self._cfg()
        cfg["stages"]["speak"] = "auto"
        with mock.patch.object(
            tts, "piper_status", return_value={"ready": True}
        ), mock.patch.object(
            tts, "_synthesize_entry", side_effect=tts.TTSUnavailable("HTTP 429")
        ), mock.patch.object(
            tts, "synthesize_local", return_value=("out.wav", "piper", "لوکال")
        ):
            path, engine, note = tts.synthesize("سلام", cfg, {}, "out.wav")

        self.assertEqual(engine, "piper")
        self.assertIn("API", note)


class SanitizeTest(unittest.TestCase):
    def test_drops_blank_and_duplicate_entries(self):
        import app  # imported here so stt/tts tests stay import-light

        section = {
            "fallbacks": [
                {"provider": "openai", "model": "whisper-1", "base_url": ""},
                "not-a-dict",
                {"provider": "", "model": "no-provider"},
                {"provider": "groq", "model": ""},
                {"provider": "openai", "model": "whisper-1", "base_url": ""},
                {"provider": " groq ", "model": " whisper-large-v3 ", "voice": " Kore "},
            ]
        }
        out = app._clean_audio_fallbacks(section, keep_voice=True)
        self.assertEqual(
            out,
            [
                {"provider": "openai", "model": "whisper-1", "base_url": "", "voice": ""},
                {"provider": "groq", "model": "whisper-large-v3", "base_url": "", "voice": "Kore"},
            ],
        )

    def test_stt_entries_do_not_carry_a_voice(self):
        import app

        section = {"fallbacks": [{"provider": "openai", "model": "whisper-1", "voice": "Kore"}]}
        out = app._clean_audio_fallbacks(section, keep_voice=False)
        self.assertNotIn("voice", out[0])


class MigrationTest(unittest.TestCase):
    def test_old_config_gains_an_empty_chain(self):
        cfg = {
            "stt_api": {"provider": "", "model": "", "base_url": ""},
            "tts_api": {"provider": "", "model": "", "base_url": "", "voice": "alloy"},
            "providers": [],
        }
        changed, _notes = config_store._migrate_config(cfg)
        self.assertTrue(changed)
        self.assertEqual(cfg["stt_api"]["fallbacks"], [])
        self.assertEqual(cfg["tts_api"]["fallbacks"], [])


if __name__ == "__main__":
    unittest.main()
