"""Unit tests for the settings helpers, the secret migration and readiness.

Run from the package folder:
    python -m unittest discover -s tests -v

No network and no real .env write: the migration test replaces
config_store.save_env_value with a recorder.
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config_store  # noqa: E402
import google_audio  # noqa: E402
import readiness  # noqa: E402
import stt  # noqa: E402
import tts  # noqa: E402
import app  # noqa: E402


class KeyEnvTest(unittest.TestCase):
    def test_accepts_variable_names(self):
        for name in ("OPENAI_API_KEY", "GEMINI_API_KEY", "_X", "a1"):
            self.assertTrue(config_store.env_name_is_valid(name), name)

    def test_rejects_literal_secrets(self):
        for value in ("AQ.test-secret-value-1234567890", "sk-or-v1-abc", "a-b", "a.b", ""):
            self.assertFalse(config_store.env_name_is_valid(value), value)

    def test_suggest_uses_known_preset(self):
        name = config_store.suggest_env_name(
            {"name": "My Gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai"}
        )
        self.assertEqual(name, "GEMINI_API_KEY")

    def test_normalize_gemini_base_url(self):
        provider = {"base_url": "https://generativelanguage.googleapis.com/v1beta"}
        self.assertTrue(config_store._normalize_base_url(provider))
        self.assertEqual(
            provider["base_url"],
            "https://generativelanguage.googleapis.com/v1beta/openai",
        )
        self.assertFalse(config_store._normalize_base_url(provider))


class MigrationTest(unittest.TestCase):
    def test_moves_literal_key_and_repairs_provider(self):
        captured = {}
        original = config_store.save_env_value
        config_store.save_env_value = lambda k, v: captured.__setitem__(k, v)
        try:
            cfg = {
                "providers": [
                    {
                        "id": "p1",
                        "name": "GEMINI",
                        "type": "api",
                        "base_url": "https://generativelanguage.googleapis.com/v1beta",
                        "key_env": "AQ.literal-secret-value",
                    }
                ],
                "tts_api": {"provider": "p1", "model": ""},
            }
            changed, notes = config_store._migrate_config(cfg)
        finally:
            config_store.save_env_value = original

        self.assertTrue(changed)
        self.assertTrue(notes)
        provider = cfg["providers"][0]
        self.assertEqual(provider["key_env"], "GEMINI_API_KEY")
        self.assertEqual(captured["GEMINI_API_KEY"], "AQ.literal-secret-value")
        self.assertEqual(
            provider["base_url"],
            "https://generativelanguage.googleapis.com/v1beta/openai",
        )
        # Gemini now supports audio through the native API, and live calls.
        self.assertEqual(
            provider["capabilities"], ["chat", "stt", "tts", "live"]
        )
        # Empty audio fields get the verified Gemini defaults.
        self.assertEqual(cfg["tts_api"]["model"], "gemini-3.8-flash-tts")
        self.assertEqual(cfg["tts_api"]["voice"], "Kore")
        self.assertEqual(cfg["version"], 3)

    def test_leaves_valid_config_alone(self):
        cfg = {
            "version": 3,
            "providers": [
                {
                    "id": "p1",
                    "name": "OpenAI",
                    "type": "api",
                    "base_url": "https://api.openai.com/v1",
                    "key_env": "OPENAI_API_KEY",
                    "capabilities": ["chat", "stt", "tts", "live"],
                }
            ],
            "tts_api": {
                "provider": "p1",
                "model": "tts-1",
                "voice": "alloy",
                "fallbacks": [],
            },
        }
        changed, notes = config_store._migrate_config(cfg)
        self.assertFalse(changed)
        self.assertEqual(notes, [])


def _cfg(**overrides):
    cfg = {
        "stages": {"listen": "api", "brain": "api", "speak": "api"},
        "providers": [
            {
                "id": "openai",
                "name": "OpenAI",
                "type": "api",
                "base_url": "https://api.openai.com/v1",
                "key_env": "OPENAI_API_KEY",
                "capabilities": ["chat", "stt", "tts"],
            },
            {
                "id": "gemini",
                "name": "Gemini",
                "type": "api",
                "base_url": "https://example.invalid/v1",
                "key_env": "GEMINI_API_KEY",
                "capabilities": ["chat"],
            },
        ],
        "models": [{"id": "gpt-4o-mini", "provider": "openai", "label": "mini"}],
        "active_model": "gpt-4o-mini",
        "stt_api": {"provider": "openai", "model": "whisper-1", "base_url": ""},
        "tts_api": {"provider": "openai", "model": "tts-1", "base_url": "", "voice": "alloy"},
    }
    cfg.update(overrides)
    return cfg


class GoogleAudioTest(unittest.TestCase):
    def test_is_google_and_native_base(self):
        provider = {"base_url": "https://generativelanguage.googleapis.com/v1beta/openai"}
        self.assertTrue(google_audio.is_google(provider))
        self.assertEqual(
            google_audio.native_base(provider),
            "https://generativelanguage.googleapis.com/v1beta",
        )
        self.assertFalse(
            google_audio.is_google({"base_url": "https://api.openai.com/v1"})
        )

    def test_unknown_voice_falls_back_to_kore(self):
        self.assertEqual(google_audio.normalize_voice("alloy"), "Kore")
        self.assertEqual(google_audio.normalize_voice("Puck"), "Puck")
        self.assertEqual(google_audio.normalize_voice(""), "Kore")

    def test_pcm_is_wrapped_in_a_valid_wav(self):
        raw = b"\x01\x00" * 2400  # 0.1 s of 24 kHz 16-bit mono
        data = google_audio.pcm_to_wav_bytes(raw, rate=24000)
        self.assertEqual(data[:4], b"RIFF")
        self.assertEqual(data[8:12], b"WAVE")
        self.assertEqual(len(data), 44 + len(raw))


class ModelFilterTest(unittest.TestCase):
    def test_stt_keeps_transcription_models(self):
        ids = ["gemini-3.5-transcribe", "gemini-3.8-flash-tts", "gemini-3.5-flash"]
        self.assertEqual(
            app._filter_model_ids(ids, "stt", google=True),
            ["gemini-3.5-transcribe"],
        )
        ids = ["whisper-1", "tts-1", "gpt-4o"]
        self.assertEqual(app._filter_model_ids(ids, "stt", google=False), ["whisper-1"])

    def test_tts_keeps_speech_models(self):
        ids = ["tts-1", "gpt-4o"]
        self.assertEqual(
            app._filter_model_ids(ids, "tts", google=False),
            ["tts-1"],
        )
        ids = ["gemini-3.8-flash-tts", "gemini-3.5-flash"]
        self.assertEqual(
            app._filter_model_ids(ids, "tts", google=True),
            ["gemini-3.8-flash-tts"],
        )

    def test_google_tts_prefers_stable_newest(self):
        ids = [
            "gemini-2.5-flash-preview-tts",
            "gemini-3.8-flash-lite-tts",
            "gemini-3.8-flash-tts",
        ]
        self.assertEqual(
            app._filter_model_ids(ids, "tts", google=True),
            [
                "gemini-3.8-flash-tts",
                "gemini-3.8-flash-lite-tts",
                "gemini-2.5-flash-preview-tts",
            ],
        )

    def test_empty_filter_is_empty_for_audio(self):
        ids = ["custom-model-a", "custom-model-b"]
        self.assertEqual(app._filter_model_ids(ids, "stt", google=False), [])
        self.assertEqual(app._filter_model_ids(ids, "chat", google=False), ids)


class AutoStageTest(unittest.TestCase):
    """The deliberate API-first / local-second mode ("auto")."""

    def setUp(self):
        # The cooldowns are process-wide state; a failure test earlier in the
        # class must not make the next test skip the API.
        stt.clear_api_cooldown()
        tts.clear_api_cooldown()

    def test_listen_auto_uses_api_when_it_works(self):
        cfg = _cfg(stages={"listen": "auto", "brain": "api", "speak": "api"})
        with mock.patch.object(stt, "_try_api_chain", return_value=("سلام", 0)) as api, \
                mock.patch.object(stt, "transcribe_local") as local:
            text, engine, note = stt.transcribe("x.wav", cfg, {})
        self.assertEqual((text, engine), ("سلام", "api"))
        api.assert_called_once()
        local.assert_not_called()
        self.assertIn("API", note)

    def test_listen_auto_falls_back_to_local(self):
        cfg = _cfg(stages={"listen": "auto", "brain": "api", "speak": "api"})
        with mock.patch.object(stt, "_try_api_chain",
                               side_effect=stt.STTError("quota 429")), \
                mock.patch.object(stt, "shenava_status",
                                  return_value={"ready": True, "files": {}}), \
                mock.patch.object(stt, "transcribe_local",
                                  return_value="سلام لوکال"):
            text, engine, note = stt.transcribe("x.wav", cfg, {})
        self.assertEqual((text, engine), ("سلام لوکال", "local"))
        self.assertIn("quota 429", note)

    def test_listen_auto_without_local_model_says_both(self):
        cfg = _cfg(stages={"listen": "auto", "brain": "api", "speak": "api"})
        with mock.patch.object(stt, "_try_api_chain",
                               side_effect=stt.STTError("quota 429")), \
                mock.patch.object(stt, "shenava_status",
                                  return_value={"ready": False, "files": {}}):
            with self.assertRaises(stt.STTError) as caught:
                stt.transcribe("x.wav", cfg, {})
        message = str(caught.exception)
        self.assertIn("quota 429", message)
        self.assertIn("Shenava", message)

    def test_explicit_api_stage_never_touches_local(self):
        cfg = _cfg(stages={"listen": "api", "brain": "api", "speak": "api"})
        with mock.patch.object(stt, "transcribe_api",
                               side_effect=stt.STTError("401")), \
                mock.patch.object(stt, "transcribe_local") as local:
            with self.assertRaises(stt.STTError):
                stt.transcribe("x.wav", cfg, {})
        local.assert_not_called()

    def test_speak_auto_falls_back_to_local(self):
        cfg = _cfg(stages={"listen": "api", "brain": "api", "speak": "auto"})
        with mock.patch.object(tts, "_try_api_chain",
                               side_effect=tts.TTSUnavailable("no key")), \
                mock.patch.object(tts, "synthesize_local",
                                  return_value=("out.wav", "piper", "با Piper")):
            path, engine, note = tts.synthesize("سلام", cfg, {}, "out.wav")
        self.assertEqual((path, engine), ("out.wav", "piper"))
        self.assertIn("no key", note)

    def test_speak_auto_reports_when_both_fail(self):
        cfg = _cfg(stages={"listen": "api", "brain": "api", "speak": "auto"})
        with mock.patch.object(tts, "_try_api_chain",
                               side_effect=tts.TTSUnavailable("no key")), \
                mock.patch.object(tts, "synthesize_local",
                                  side_effect=tts.TTSUnavailable("piper missing")):
            with self.assertRaises(tts.TTSUnavailable) as caught:
                tts.synthesize("سلام", cfg, {}, "out.wav")
        message = str(caught.exception)
        self.assertIn("no key", message)
        self.assertIn("piper missing", message)


class ReadinessTest(unittest.TestCase):
    def test_api_everything_ready(self):
        env = {"OPENAI_API_KEY": "k"}
        report = readiness.compute(_cfg(), env, {})
        for key in ("listen", "brain", "speak"):
            self.assertEqual(report[key]["level"], "ready", key)
        self.assertFalse(report["needs_local_install"])
        self.assertTrue(report["all_ready"])

    def test_api_stage_with_chat_only_provider_fails(self):
        cfg = _cfg(stt_api={"provider": "gemini", "model": "whisper-1"})
        report = readiness.compute(cfg, {"OPENAI_API_KEY": "k", "GEMINI_API_KEY": "k"}, {})
        self.assertEqual(report["listen"]["level"], "error")
        self.assertIn("قابلیت", report["listen"]["detail"])

    def test_api_stage_with_empty_model_fails(self):
        cfg = _cfg(tts_api={"provider": "openai", "model": ""})
        report = readiness.compute(cfg, {"OPENAI_API_KEY": "k"}, {})
        self.assertEqual(report["speak"]["level"], "error")
        self.assertIn("مدل", report["speak"]["detail"])

    def test_google_native_audio_is_ready(self):
        cfg = _cfg(
            stt_api={"provider": "gemini", "model": "gemini-3.5-transcribe"},
            tts_api={
                "provider": "gemini",
                "model": "gemini-3.8-flash-tts",
                "voice": "Kore",
            },
        )
        cfg["providers"][1]["capabilities"] = ["chat", "stt", "tts"]
        report = readiness.compute(cfg, {"GEMINI_API_KEY": "k"}, {})
        self.assertEqual(report["listen"]["level"], "ready")
        self.assertEqual(report["speak"]["level"], "ready")
        self.assertFalse(report["needs_local_install"])

    def test_auto_mode_is_ready_when_both_sides_exist(self):
        cfg = _cfg(stages={"listen": "auto", "brain": "api", "speak": "auto"})
        status = {
            "shenava": {"state": "ready"},
            "piper": {"state": "ready"},
            "ava": {"state": "missing"},
        }
        report = readiness.compute(cfg, {"OPENAI_API_KEY": "k"}, status)
        self.assertEqual(report["listen"]["level"], "ready")
        self.assertEqual(report["speak"]["level"], "ready")
        self.assertFalse(report["needs_local_install"])

    def test_auto_mode_warns_but_still_works_when_api_is_down(self):
        cfg = _cfg(stages={"listen": "auto", "brain": "api", "speak": "auto"})
        status = {"shenava": {"state": "ready"}, "piper": {"state": "ready"}}
        report = readiness.compute(cfg, {}, status)
        self.assertEqual(report["listen"]["level"], "warn")
        self.assertEqual(report["speak"]["level"], "warn")
        # The local models are installed, so no install banner either.
        self.assertFalse(report["needs_local_install"])

    def test_auto_mode_errors_when_neither_side_works(self):
        cfg = _cfg(stages={"listen": "auto", "brain": "api", "speak": "auto"})
        report = readiness.compute(cfg, {}, {})
        self.assertEqual(report["listen"]["level"], "error")
        self.assertEqual(report["speak"]["level"], "error")

    def test_local_stages_need_models_but_api_only_does_not(self):
        cfg = _cfg(stages={"listen": "local", "brain": "api", "speak": "local"})
        report = readiness.compute(cfg, {"OPENAI_API_KEY": "k"}, {})
        self.assertTrue(report["needs_local_install"])
        self.assertEqual(report["listen"]["level"], "error")

        api_only = _cfg(stages={"listen": "api", "brain": "api", "speak": "api"})
        report = readiness.compute(api_only, {"OPENAI_API_KEY": "k"}, {})
        self.assertFalse(report["needs_local_install"])


class NoSilentFallbackTest(unittest.TestCase):
    def test_api_listen_without_provider_does_not_use_local(self):
        cfg = {"stages": {"listen": "api"}, "providers": [], "stt_api": {"provider": "", "model": ""}}
        with self.assertRaises(stt.STTError) as ctx:
            stt.transcribe("does-not-exist.wav", cfg, {})
        self.assertIn("API", str(ctx.exception))

    def test_api_speak_without_provider_does_not_use_local(self):
        cfg = {"stages": {"speak": "api"}, "providers": [], "tts_api": {"provider": "", "model": ""}}
        with self.assertRaises(tts.TTSUnavailable) as ctx:
            tts.synthesize("سلام", cfg, {}, "does-not-exist.wav")
        self.assertIn("API", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
