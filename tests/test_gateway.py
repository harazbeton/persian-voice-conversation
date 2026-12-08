"""Unit tests for the gateway (brain.py) — no network, no keys.

Run from the package folder:
    python -m unittest discover -s tests -v

The fake transport fails the first model with HTTP 429 (quota exhaustion)
and answers on the second model. The tests assert:
  1. the reply comes from the second model,
  2. a switch is logged,
  3. the conversation summary is carried to the second model,
  4. an empty/null reply is also treated as a failure,
  5. all models failing raises GatewayError.
"""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import brain  # noqa: E402


def _cfg():
    return {
        "providers": [
            {
                "id": "openrouter",
                "name": "OpenRouter",
                "type": "api",
                "base_url": "https://openrouter.ai/api/v1",
                "key_env": "OPENROUTER_API_KEY",
            }
        ],
        "models": [
            {"id": "model-a", "provider": "openrouter", "label": "A"},
            {"id": "model-b", "provider": "openrouter", "label": "B"},
        ],
        "active_model": "model-a",
        "fallback_chain": ["model-a", "model-b"],
        "system_prompt": "جواب کوتاه بده.",
        "gateway": {"rewrite_prompts": False, "category": "general"},
    }


class FakeTransport:
    """Records every call; behaviour set per test."""

    def __init__(self, script):
        # script: {model_id: ("ok", reply) | ("http", code) | ("empty",)}
        self.script = script
        self.calls = []

    def __call__(self, url, payload, api_key=None, auth_hook=None, timeout=60):
        model = payload["model"]
        self.calls.append({"model": model, "messages": payload["messages"]})
        kind = self.script.get(model, ("ok", "پاسخ پیش‌فرض"))
        if kind[0] == "http":
            return None, (kind[1], "simulated")
        if kind[0] == "empty":
            return {"choices": [{"message": {"content": None}}]}, None
        return {"choices": [{"message": {"content": kind[1]}}], "usage": {}}, None


class GatewayTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        brain.LOG_PATH = os.path.join(self.tmp.name, "gateway_log.jsonl")
        self.env = {"OPENROUTER_API_KEY": "test-key-never-real"}

    def tearDown(self):
        self.tmp.cleanup()

    def test_switch_on_429_carries_summary(self):
        fake = FakeTransport(
            {"model-a": ("http", 429), "model-b": ("ok", "شش میلیون و چهارصد هزار.")}
        )
        orig = brain._post_json
        brain._post_json = fake
        try:
            history = [
                {"user": "سلام", "assistant": "سلام! چطور می‌توانم کمک کنم؟"},
                {"user": "سه میلیون ضربدر دو", "assistant": "شش میلیون."},
            ]
            result = brain.chat("سه میلیون و دویست هزار ضربدر دو", _cfg(), self.env, history=history)
        finally:
            brain._post_json = orig
        self.assertEqual(result["reply"], "شش میلیون و چهارصد هزار.")
        self.assertEqual(result["model_used"], "model-b")
        self.assertEqual(len(result["switches"]), 1)
        self.assertEqual(result["switches"][0]["reason"], "http-429")
        self.assertTrue(result["switches"][0]["summary_carried"])
        # The second call must contain the summary as a system message.
        second_messages = fake.calls[1]["messages"]
        summaries = [m for m in second_messages if m["role"] == "system" and "خلاصهٔ گفت‌وگو" in m["content"]]
        self.assertEqual(len(summaries), 1)
        # And the switch must be logged to disk.
        with open(brain.LOG_PATH, "r", encoding="utf-8") as f:
            logged = [json.loads(line) for line in f if line.strip()]
        self.assertEqual(len(logged), 1)
        self.assertEqual(logged[0]["from"], "model-a")
        self.assertEqual(logged[0]["to"], "model-b")

    def test_empty_reply_switches(self):
        fake = FakeTransport({"model-a": ("empty",), "model-b": ("ok", "سلام!")})
        orig = brain._post_json
        brain._post_json = fake
        try:
            result = brain.chat("سلام", _cfg(), self.env, history=[])
        finally:
            brain._post_json = orig
        self.assertEqual(result["model_used"], "model-b")
        self.assertEqual(result["switches"][0]["reason"], "empty-reply")

    def test_all_fail_raises(self):
        fake = FakeTransport({"model-a": ("http", 429), "model-b": ("http", 503)})
        orig = brain._post_json
        brain._post_json = fake
        try:
            with self.assertRaises(brain.GatewayError):
                brain.chat("سلام", _cfg(), self.env, history=[])
        finally:
            brain._post_json = orig

    def test_summary_builder(self):
        summary = brain.build_summary(
            [
                {"user": "سلام", "assistant": "سلام!"},
                {"user": "هوا چطور است؟", "assistant": "آفتابی است."},
            ]
        )
        self.assertIn("خلاصهٔ گفت‌وگو", summary)
        self.assertIn("هوا چطور است؟", summary)


class FakeStream:
    """Minimal stand-in for the HTTP response returned by _open_stream."""

    def __init__(self, chunks=None, content_type="text/event-stream", fail_after=None):
        self.chunks = chunks or []
        self.headers = {"Content-Type": content_type}
        self.fail_after = fail_after
        self.closed = False

    def __iter__(self):
        for i, chunk in enumerate(self.chunks):
            if self.fail_after is not None and i >= self.fail_after:
                raise OSError("connection dropped")
            yield (
                "data: " + json.dumps({"choices": [{"delta": {"content": chunk}}]}) + "\n\n"
            ).encode("utf-8")
        yield b"data: [DONE]\n\n"

    def read(self):
        return json.dumps(
            {"choices": [{"message": {"content": "".join(self.chunks)}}]}
        ).encode("utf-8")

    def close(self):
        self.closed = True


class ChatStreamTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        brain.LOG_PATH = os.path.join(self.tmp.name, "gateway_log.jsonl")
        self.env = {"OPENROUTER_API_KEY": "test-key-never-real"}

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, opener, history=None):
        orig = brain._open_stream
        brain._open_stream = opener
        try:
            events = list(brain.chat_stream("سلام", _cfg(), self.env, history=history or []))
        finally:
            brain._open_stream = orig
        return events

    def test_streams_deltas_then_done(self):
        fake = FakeStream(["سلام! ", "چطور می‌توانم کمک کنم؟"])

        def opener(url, payload, api_key=None, auth_hook=None, timeout=60):
            self.assertTrue(payload["stream"])
            return fake, None

        events = self._run(opener)
        deltas = [e["text"] for e in events if e["type"] == "delta"]
        self.assertEqual(deltas, ["سلام! ", "چطور می‌توانم کمک کنم؟"])
        self.assertEqual(events[-1]["type"], "done")
        self.assertEqual(
            events[-1]["result"]["reply"], "سلام! چطور می‌توانم کمک کنم؟"
        )
        self.assertEqual(events[-1]["result"]["model_used"], "model-a")
        self.assertTrue(fake.closed)

    def test_switches_before_any_text(self):
        calls = {"n": 0}

        def opener(url, payload, api_key=None, auth_hook=None, timeout=60):
            calls["n"] += 1
            if calls["n"] == 1:
                return None, (429, "quota")
            return FakeStream(["از مدل دوم."]), None

        events = self._run(
            opener,
            history=[{"user": "سلام", "assistant": "سلام! چطور کمک کنم؟"}],
        )
        self.assertEqual(events[0]["type"], "delta")
        done = events[-1]["result"]
        self.assertEqual(done["model_used"], "model-b")
        self.assertEqual(done["switches"][0]["reason"], "http-429")
        self.assertTrue(done["switches"][0]["summary_carried"])

    def test_partial_answer_is_kept_when_the_stream_drops(self):
        fake = FakeStream(["سلام! ", "ادامه"], fail_after=1)

        def opener(url, payload, api_key=None, auth_hook=None, timeout=60):
            return fake, None

        events = self._run(opener)
        self.assertEqual([e["text"] for e in events if e["type"] == "delta"], ["سلام! "])
        done = events[-1]["result"]
        self.assertEqual(done["reply"], "سلام!")
        self.assertTrue(done["partial"])
        self.assertIn("connection", done["error"])

    def test_plain_json_answer_is_accepted(self):
        fake = FakeStream(["یک پاسخ کامل."], content_type="application/json")

        def opener(url, payload, api_key=None, auth_hook=None, timeout=60):
            return fake, None

        events = self._run(opener)
        self.assertEqual([e["text"] for e in events if e["type"] == "delta"], ["یک پاسخ کامل."])
        self.assertEqual(events[-1]["result"]["reply"], "یک پاسخ کامل.")

    def test_rejected_stream_retries_with_the_plain_endpoint(self):
        def opener(url, payload, api_key=None, auth_hook=None, timeout=60):
            return None, (400, "stream not supported")

        def plain(url, payload, api_key=None, auth_hook=None, timeout=60):
            self.assertNotIn("stream", payload)
            return {"choices": [{"message": {"content": "پاسخ بدون استریم."}}]}, None

        orig_open = brain._open_stream
        orig_post = brain._post_json
        brain._open_stream = opener
        brain._post_json = plain
        try:
            events = list(brain.chat_stream("سلام", _cfg(), self.env, history=[]))
        finally:
            brain._open_stream = orig_open
            brain._post_json = orig_post
        self.assertEqual(
            [e["text"] for e in events if e["type"] == "delta"],
            ["پاسخ بدون استریم."],
        )
        self.assertTrue(events[-1]["result"]["stream_fallback"])

    def test_all_models_failing_raises(self):
        def opener(url, payload, api_key=None, auth_hook=None, timeout=60):
            return None, (503, "busy")

        with self.assertRaises(brain.GatewayError):
            self._run(opener)


if __name__ == "__main__":
    unittest.main()
