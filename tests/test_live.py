"""Unit tests for the realtime live-call protocol bridge (no network)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import live  # noqa: E402


class ProviderKindTest(unittest.TestCase):
    def test_detects_openai(self):
        provider = {"id": "p", "name": "OpenAI", "base_url": "https://api.openai.com/v1"}
        self.assertEqual(live.provider_kind(provider), "openai")
        self.assertTrue(live.supports(provider))

    def test_detects_gemini(self):
        provider = {
            "id": "p",
            "name": "GEMINI",
            "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        }
        self.assertEqual(live.provider_kind(provider), "gemini")

    def test_unknown_provider_is_not_live(self):
        provider = {"id": "x", "name": "X", "base_url": "https://example.invalid/v1"}
        self.assertIsNone(live.provider_kind(provider))
        self.assertFalse(live.supports(provider))


class ConnectionTest(unittest.TestCase):
    def test_openai_connection_uses_realtime_and_key_header(self):
        provider = {"id": "p", "name": "OpenAI", "base_url": "https://api.openai.com/v1"}
        info = live.build_connection(
            provider, {"model": "gpt-realtime", "voice": "nova"}, "secret"
        )
        self.assertIn("/v1/realtime?model=gpt-realtime", info["uri"])
        self.assertEqual(info["headers"]["Authorization"], "Bearer secret")
        self.assertEqual(info["input_rate"], 24000)
        self.assertEqual(info["output_rate"], 24000)
        setup = info["setup"][0]
        self.assertEqual(setup["type"], "session.update")
        self.assertEqual(setup["session"]["voice"], "nova")

    def test_gemini_connection_puts_key_in_query_and_models_prefix(self):
        provider = {
            "id": "p",
            "name": "GEMINI",
            "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        }
        info = live.build_connection(provider, {"model": "gemini-live-2.5-flash-preview"}, "k")
        self.assertIn("key=k", info["uri"])
        self.assertEqual(info["headers"], {})
        self.assertEqual(info["input_rate"], 16000)
        self.assertEqual(info["setup"][0]["setup"]["model"], "models/gemini-live-2.5-flash-preview")

    def test_unknown_provider_raises(self):
        with self.assertRaises(ValueError):
            live.build_connection({"id": "x", "name": "X", "base_url": ""}, {}, "k")


class NormalizeOpenAITest(unittest.TestCase):
    def test_audio_delta(self):
        events = live.normalize_event(
            "openai", {"type": "response.audio.delta", "delta": "AAA="}
        )
        self.assertEqual(events[0]["type"], "audio")
        self.assertEqual(events[0]["sample_rate"], 24000)

    def test_transcript_delta(self):
        events = live.normalize_event(
            "openai",
            {"type": "response.audio_transcript.delta", "delta": "سلام"},
        )
        self.assertEqual(events[0], {"type": "assistant_text", "text": "سلام", "delta": True})

    def test_user_transcription_and_turn_end(self):
        events = live.normalize_event(
            "openai",
            {
                "type": "conversation.item.input_audio_transcription.completed",
                "transcript": "وقت بخیر",
            },
        )
        self.assertEqual(events[0], {"type": "user_text", "text": "وقت بخیر"})
        events = live.normalize_event("openai", {"type": "response.done"})
        self.assertEqual(events[0], {"type": "turn_end"})

    def test_error_is_reported(self):
        events = live.normalize_event(
            "openai", {"type": "error", "error": {"message": "bad key"}}
        )
        self.assertEqual(events[0]["type"], "error")
        self.assertIn("bad key", events[0]["message"])


class NormalizeGeminiTest(unittest.TestCase):
    def test_setup_complete(self):
        self.assertEqual(
            live.normalize_event("gemini", {"setupComplete": {}})[0],
            {"type": "ready"},
        )

    def test_audio_and_transcripts(self):
        msg = {
            "serverContent": {
                "modelTurn": {
                    "parts": [
                        {"inlineData": {"data": "AAAA"}},
                        {"text": "فکر داخلی", "thought": True},
                        {"text": "سلام"},
                    ]
                },
                "inputTranscription": {"text": "خوبی؟"},
                "outputTranscription": {"text": "خوبم"},
                "turnComplete": True,
            }
        }
        events = live.normalize_event("gemini", msg)
        kinds = [e["type"] for e in events]
        self.assertIn("audio", kinds)
        self.assertIn("user_text", kinds)
        self.assertIn("assistant_text", kinds)
        self.assertEqual(kinds[-1], "turn_end")
        assistant_texts = [e["text"] for e in events if e["type"] == "assistant_text"]
        self.assertNotIn("فکر داخلی", assistant_texts)
        audio = next(e for e in events if e["type"] == "audio")
        self.assertEqual(audio["sample_rate"], 24000)

    def test_interrupted(self):
        events = live.normalize_event(
            "gemini", {"serverContent": {"interrupted": True}}
        )
        self.assertEqual(events[0], {"type": "interrupted"})


class ProbeTest(unittest.TestCase):
    def test_unknown_provider_reports_error(self):
        result = live.probe(
            {"id": "x", "name": "X", "base_url": ""}, {}, "k", timeout=1
        )
        self.assertFalse(result["ok"])
        self.assertTrue(result["detail"])
        self.assertIn("model", result)
        self.assertIn("audio_bytes", result)


class EncodeTest(unittest.TestCase):
    def test_key_never_reaches_logs_or_client(self):
        session = live.LiveSession(None, {}, {}, "supersecret")

        self.assertIn("***", session._scrub(Exception("boom supersecret")))
        self.assertNotIn("supersecret", session._scrub(Exception("boom supersecret")))
        # No key configured: message passes through untouched.
        session2 = live.LiveSession(None, {}, {}, "")
        self.assertEqual(session2._scrub(Exception("boom")), "boom")
        frame = live.encode_audio("openai", "AAAA")
        self.assertEqual(frame["type"], "input_audio_buffer.append")
        self.assertEqual(frame["audio"], "AAAA")

    def test_gemini_audio(self):
        frame = live.encode_audio("gemini", "AAAA")
        # The audio field is a single object (not a list) - the proto field
        # "audio" is not repeating.
        chunk = frame["realtimeInput"]["audio"]
        self.assertEqual(chunk["mimeType"], "audio/pcm;rate=16000")
        self.assertEqual(chunk["data"], "AAAA")

    def test_text_frames(self):
        frames = live.text_frames("openai", "سلام")
        self.assertEqual(frames[0]["type"], "conversation.item.create")
        self.assertEqual(frames[1]["type"], "response.create")
        self.assertEqual(live.text_frames("openai", ""), [])

    def test_gemini_text_uses_client_content(self):
        frames = live.text_frames("gemini", "سلام")
        self.assertIn("clientContent", frames[0])
        self.assertTrue(frames[0]["clientContent"]["turnComplete"])


if __name__ == "__main__":
    unittest.main()
