"""End-to-end tests for the main voice path: POST /api/voice/turn.

The heavy parts (Shenava, the LLM gateway, Piper/Gemini TTS) are mocked, so
these tests are fast and offline. They check the contract the browser relies
on: every success and every failure returns a predictable JSON shape, the
history/last-run files are written once, and an "auto" stage reports its
fallback honestly instead of hiding it.
"""

import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app  # noqa: E402
import brain  # noqa: E402
import config_store  # noqa: E402
import stt  # noqa: E402
import tts  # noqa: E402

WAV_BYTES = b"RIFF" + (36).to_bytes(4, "little") + b"WAVE" + b"\x00" * 64


def _cfg(**stages):
    """A minimal config; stages default to the app's API setup."""
    mode = {"listen": "api", "brain": "api", "speak": "api"}
    mode.update(stages)
    return {
        "stages": mode,
        "providers": [
            {
                "id": "p1",
                "name": "OpenAI",
                "type": "api",
                "base_url": "https://api.openai.com/v1",
                "key_env": "OPENAI_API_KEY",
                "capabilities": ["chat", "stt", "tts"],
            }
        ],
        "models": [{"id": "gpt-4o-mini", "provider": "p1", "label": "mini"}],
        "active_model": "gpt-4o-mini",
        "fallback_chain": [],
        "stt_api": {"provider": "p1", "model": "whisper-1"},
        "tts_api": {"provider": "p1", "model": "tts-1", "voice": "alloy"},
        "tts": {"primary": "piper"},
        "history": {"keep_turns": 6},
        "gateway": {"rewrite_prompts": False, "category": "general"},
        "system_prompt": "",
    }


class _TurnBase(unittest.TestCase):
    """Shared setup for both the plain and the streaming turn endpoint."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.client = app.app.test_client()
        self.cfg = _cfg()
        self.patches = [
            mock.patch.object(app, "CFG", self.cfg),
            mock.patch.object(app, "_save_turn"),
            mock.patch.object(app, "_save_last_run"),
            mock.patch.object(config_store, "load_env", return_value={}),
            mock.patch.object(config_store, "AUDIO_DIR", self.tmp.name),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)

    def post(self, audio=WAV_BYTES, path="/api/voice/turn"):
        data = {}
        if audio is not None:
            data["audio"] = (io.BytesIO(audio), "speech.wav")
        return self.client.post(
            path, data=data, content_type="multipart/form-data"
        )


class VoiceTurnTest(_TurnBase):
    def test_happy_path_returns_the_full_turn(self):
        with mock.patch.object(
            stt, "transcribe", return_value=("سلام", "api", "با API شنیده شد.")
        ) as heard, mock.patch.object(
            brain,
            "chat",
            return_value={"reply": "سلام، چطوری؟", "model_used": "gpt-4o-mini", "switches": []},
        ) as think, mock.patch.object(
            tts, "synthesize", return_value=("out.wav", "api", "با API ساخته شد.")
        ) as speak:
            res = self.post()

        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertEqual(body["heard"], "سلام")
        self.assertEqual(body["reply"], "سلام، چطوری؟")
        self.assertTrue(body["audio"].startswith("/audio/out_"))
        self.assertEqual(body["stt_engine"], "api")
        self.assertEqual(body["tts_engine"], "api")
        self.assertFalse(body["stt_fallback"])
        self.assertFalse(body["tts_fallback"])
        for key in ("timings", "ram_before_mb", "ram_after_mb", "model_used", "switches"):
            self.assertIn(key, body)
        heard.assert_called_once()
        think.assert_called_once()
        speak.assert_called_once()
        app._save_turn.assert_called_once_with("سلام", "سلام، چطوری؟", "gpt-4o-mini")

    def test_missing_audio_is_a_bad_request(self):
        res = self.post(audio=None)
        self.assertEqual(res.status_code, 400)
        self.assertIn("error", res.get_json())

    def test_missing_local_model_asks_for_an_install(self):
        with mock.patch.object(
            stt, "transcribe", side_effect=stt.ModelMissing("مدل Shenava نصب نیست")
        ):
            res = self.post()
        self.assertEqual(res.status_code, 503)
        body = res.get_json()
        self.assertTrue(body["needs_install"])
        self.assertIn("Shenava", body["error"])

    def test_empty_transcript_does_not_call_the_brain(self):
        with mock.patch.object(
            stt, "transcribe", return_value=("", "local", "با Shenava لوکال شنیده شد.")
        ), mock.patch.object(brain, "chat") as think:
            res = self.post()
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.get_json()["heard"], "")
        think.assert_not_called()

    def test_brain_failure_keeps_what_was_heard(self):
        with mock.patch.object(
            stt, "transcribe", return_value=("سلام", "api", "ok")
        ), mock.patch.object(
            brain,
            "chat",
            side_effect=brain.GatewayError("همهٔ مدل‌ها جواب ندادند", ["a", "b"]),
        ), mock.patch.object(tts, "synthesize") as speak:
            res = self.post()
        self.assertEqual(res.status_code, 502)
        body = res.get_json()
        self.assertEqual(body["heard"], "سلام")
        self.assertEqual(body["attempts"], ["a", "b"])
        speak.assert_not_called()

    def test_speak_failure_returns_the_reply_as_text(self):
        with mock.patch.object(
            stt, "transcribe", return_value=("سلام", "api", "ok")
        ), mock.patch.object(
            brain,
            "chat",
            return_value={"reply": "خوبم", "model_used": "m", "switches": []},
        ), mock.patch.object(
            tts, "synthesize", side_effect=tts.TTSUnavailable("Piper نیست")
        ):
            res = self.post()
        self.assertEqual(res.status_code, 500)
        body = res.get_json()
        self.assertEqual(body["reply"], "خوبم")
        self.assertIn("گفتن", body["error"])

    def test_auto_stage_reports_its_fallback(self):
        self.cfg["stages"] = {"listen": "auto", "brain": "api", "speak": "auto"}
        with mock.patch.object(
            stt, "transcribe",
            return_value=("سلام", "local", "با Shenava لوکال شنیده شد (API: 429)"),
        ), mock.patch.object(
            brain,
            "chat",
            return_value={"reply": "بله", "model_used": "m", "switches": []},
        ), mock.patch.object(
            tts, "synthesize", return_value=("out.wav", "piper", "لوکال ساخته شد")
        ):
            res = self.post()
        body = res.get_json()
        self.assertTrue(body["stt_fallback"])
        self.assertTrue(body["tts_fallback"])
        self.assertIn("Shenava", body["stt_note"])

    def test_api_stage_is_not_reported_as_a_fallback(self):
        # An engine that is not "api" under an explicit "api" stage is a bug in
        # the engine, not an auto-mode fallback.
        self.cfg["stages"] = {"listen": "api", "brain": "api", "speak": "api"}
        with mock.patch.object(
            stt, "transcribe", return_value=("سلام", "local", "n")
        ), mock.patch.object(
            brain,
            "chat",
            return_value={"reply": "بله", "model_used": "m", "switches": []},
        ), mock.patch.object(
            tts, "synthesize", return_value=("out.wav", "piper", "n")
        ):
            body = self.post().get_json()
        self.assertFalse(body["stt_fallback"])
        self.assertFalse(body["tts_fallback"])


def fake_stream(reply, model_used="m", switches=None, partial=False):
    """A brain.chat_stream stand-in that emits the whole reply in one delta."""

    def gen(user_text, cfg, env, history=None):
        yield {"type": "delta", "text": reply}
        yield {
            "type": "done",
            "result": {
                "reply": reply,
                "model_used": model_used,
                "switches": switches or [],
                "partial": partial,
            },
        }

    return gen


def parse_sse(text):
    """Turn a Server-Sent Events body into [(event, data), ...]."""
    events = []
    for frame in text.split("\n\n"):
        frame = frame.strip()
        if not frame:
            continue
        event = "message"
        data = ""
        for line in frame.splitlines():
            if line.startswith("event:"):
                event = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data += line.split(":", 1)[1].strip()
        if data:
            events.append((event, json.loads(data)))
    return events


class StreamingTurnTest(_TurnBase):
    """The sentence-by-sentence endpoint the browser actually uses."""

    def test_sentences_arrive_one_by_one_before_done(self):
        reply = "سلام و درود. این جملهٔ دوم است. و این هم جملهٔ سوم است."
        with mock.patch.object(
            stt, "transcribe", return_value=("سلام", "api", "با API شنیده شد.")
        ), mock.patch.object(
            brain,
            "chat_stream",
            new=fake_stream(reply),
        ), mock.patch.object(
            tts,
            "synthesize",
            side_effect=lambda text, cfg, env, out: (out, "piper", "با Piper ساخته شد."),
        ) as speak:
            res = self.post(path="/api/voice/turn/stream")
            # A streamed body is produced lazily: read it while the mocks are
            # still in place, otherwise the real STT/brain/TTS run instead.
            body = res.get_data(as_text=True)

        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.mimetype.startswith("text/event-stream"))
        events = parse_sse(body)
        names = [e for e, _ in events]

        self.assertEqual(names[0], "heard")
        # Sentences now arrive before the final summary: text is shown as
        # soon as its audio exists, not after the whole reply.
        self.assertEqual(names.count("sentence"), 3)
        self.assertEqual(names[-2], "reply")
        self.assertEqual(names[-1], "done")

        sentences = [d for e, d in events if e == "sentence"]
        self.assertEqual([s["index"] for s in sentences], [0, 1, 2])
        for s in sentences:
            self.assertTrue(s["audio"].startswith("/audio/seg_"))
            self.assertTrue(s["text"])
        self.assertEqual(
            " ".join(s["text"] for s in sentences),
            " ".join(d for e, d in events if e == "reply" for d in d["sentences"]),
        )
        self.assertEqual(speak.call_count, 3)
        reply_event = [d for e, d in events if e == "reply"][0]
        self.assertEqual(reply_event["text"], reply)
        self.assertIn("timeline", reply_event)
        self.assertIn("first_token_ms", reply_event["timeline"])

    def test_brain_failure_reports_the_stage_and_stops(self):
        with mock.patch.object(
            stt, "transcribe", return_value=("سلام", "api", "ok")
        ), mock.patch.object(
            brain,
            "chat_stream",
            side_effect=brain.GatewayError("همهٔ مدل‌ها جواب ندادند", ["a"]),
        ), mock.patch.object(
            brain,
            "chat",
            side_effect=brain.GatewayError("همهٔ مدل‌ها جواب ندادند", ["a"]),
        ), mock.patch.object(tts, "synthesize") as speak:
            events = parse_sse(
                self.post(path="/api/voice/turn/stream").get_data(as_text=True)
            )
        self.assertEqual([e for e, _ in events], ["heard", "error"])
        err = events[-1][1]
        self.assertEqual(err["stage"], "brain")
        self.assertEqual(err["attempts"], ["a"])
        speak.assert_not_called()

    def test_stream_failure_falls_back_to_a_plain_reply(self):
        reply = "پاسخ بدون استریم. جملهٔ دوم هم هست."
        with mock.patch.object(
            stt, "transcribe", return_value=("سلام", "api", "ok")
        ), mock.patch.object(
            brain,
            "chat_stream",
            side_effect=brain.GatewayError("stream unavailable", ["a"]),
        ), mock.patch.object(
            brain,
            "chat",
            return_value={"reply": reply, "model_used": "m", "switches": []},
        ), mock.patch.object(
            tts, "synthesize", return_value=("out.wav", "piper", "ok")
        ):
            events = parse_sse(
                self.post(path="/api/voice/turn/stream").get_data(as_text=True)
            )
        names = [e for e, _ in events]
        self.assertEqual(names[0], "heard")
        self.assertEqual(names.count("sentence"), 2)
        self.assertEqual(names[-2], "reply")
        self.assertEqual(names[-1], "done")
        self.assertEqual(events[-2][1]["text"], reply)

    def test_speak_failure_keeps_the_sentences_already_made(self):
        reply = "جملهٔ اول کامل است. جملهٔ دوم هم کامل است."
        calls = {"n": 0}

        def fake_tts(text, cfg, env, out):
            calls["n"] += 1
            if calls["n"] == 2:
                raise tts.TTSUnavailable("Piper رفت")
            return out, "piper", "با Piper ساخته شد."

        with mock.patch.object(
            stt, "transcribe", return_value=("سلام", "api", "ok")
        ), mock.patch.object(
            brain,
            "chat_stream",
            new=fake_stream(reply),
        ), mock.patch.object(tts, "synthesize", side_effect=fake_tts):
            events = parse_sse(
                self.post(path="/api/voice/turn/stream").get_data(as_text=True)
            )
        names = [e for e, _ in events]
        self.assertEqual(names.count("sentence"), 1)
        self.assertEqual(names[-1], "error")
        err = events[-1][1]
        self.assertEqual(err["stage"], "speak")
        self.assertEqual(err["made"], 1)
        self.assertEqual(err["reply"], reply)
        self.assertIn("Piper", err["error"])

    def test_empty_transcript_is_a_soft_error(self):
        with mock.patch.object(
            stt, "transcribe", return_value=("", "local", "n")
        ), mock.patch.object(brain, "chat_stream") as think:
            events = parse_sse(
                self.post(path="/api/voice/turn/stream").get_data(as_text=True)
            )
        self.assertEqual([e for e, _ in events], ["heard", "error"])
        self.assertTrue(events[-1][1]["soft"])
        self.assertEqual(events[-1][1]["stage"], "listen")
        think.assert_not_called()

    def test_auto_fallbacks_are_reported_honestly(self):
        self.cfg["stages"] = {"listen": "auto", "brain": "api", "speak": "auto"}
        reply = "یک جملهٔ کامل برای گفتن."
        with mock.patch.object(
            stt, "transcribe", return_value=("سلام", "local", "با Shenava (API: 429)")
        ), mock.patch.object(
            brain,
            "chat_stream",
            new=fake_stream(reply),
        ), mock.patch.object(
            tts,
            "synthesize",
            return_value=("out.wav", "piper", "لوکال ساخته شد؛ API: 429"),
        ):
            events = parse_sse(
                self.post(path="/api/voice/turn/stream").get_data(as_text=True)
            )
        heard = events[0][1]
        done = events[-1][1]
        self.assertTrue(heard["fallback"])
        self.assertIn("Shenava", heard["note"])
        self.assertTrue(done["tts_fallback"])
        self.assertIn("API: 429", done["tts_note"])

    def test_missing_file_is_a_plain_bad_request(self):
        res = self.post(audio=None, path="/api/voice/turn/stream")
        self.assertEqual(res.status_code, 400)
        self.assertIn("error", res.get_json())

    def test_turn_is_saved_once(self):
        with mock.patch.object(
            stt, "transcribe", return_value=("سلام", "api", "ok")
        ), mock.patch.object(
            brain,
            "chat_stream",
            new=fake_stream("یک جمله.", model_used="m"),
        ), mock.patch.object(
            tts, "synthesize", return_value=("out.wav", "piper", "ok")
        ):
            # Consume the streamed body inside the mocks (see above).
            self.post(path="/api/voice/turn/stream").get_data()
        app._save_turn.assert_called_once_with("سلام", "یک جمله.", "m")
        app._save_last_run.assert_called_once()

    def test_cut_in_keeps_the_question_in_history(self):
        """Closing the stream early (barge-in) must not lose the question."""
        with mock.patch.object(
            stt, "transcribe", return_value=("سلام", "api", "ok")
        ), mock.patch.object(
            brain,
            "chat_stream",
            new=fake_stream("یک جمله طولانی.", model_used="m"),
        ), mock.patch.object(
            tts, "synthesize", return_value=("out.wav", "piper", "ok")
        ):
            res = self.post(path="/api/voice/turn/stream")
            iterator = iter(res.response)
            next(iterator)      # heard
            next(iterator)      # first sentence, then the browser hangs up
            iterator.close()
        app._save_turn.assert_called_once()
        user, reply, model = app._save_turn.call_args[0]
        self.assertEqual(user, "سلام")
        self.assertEqual(reply, "یک جمله طولانی.")
        self.assertEqual(model, "m")
        app._save_last_run.assert_not_called()


class TestSttEndpointTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.client = app.app.test_client()
        self.patches = [
            mock.patch.object(config_store, "load_env", return_value={}),
            mock.patch.object(config_store, "AUDIO_DIR", self.tmp.name),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)

    def test_returns_text_engine_and_note(self):
        with mock.patch.object(
            stt, "transcribe", return_value=("سلام", "api", "با API شنیده شد.")
        ):
            res = self.client.post(
                "/api/voice/test-stt",
                data={"audio": (io.BytesIO(WAV_BYTES), "a.wav")},
                content_type="multipart/form-data",
            )
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertEqual(body["text"], "سلام")
        self.assertEqual(body["engine"], "api")
        self.assertEqual(body["note"], "با API شنیده شد.")

    def test_missing_file_is_a_bad_request(self):
        res = self.client.post("/api/voice/test-stt", data={})
        self.assertEqual(res.status_code, 400)


if __name__ == "__main__":
    unittest.main()
