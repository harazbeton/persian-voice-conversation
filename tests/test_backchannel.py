"""Tests for the optional thinking backchannel.

While the brain is silent (still thinking) the stream can emit short
"backchannel" filler events so the user knows the assistant is working.
These must never appear once real tokens arrive, and the feature must be
off by default.

Run from the package folder:
    python -m unittest tests.test_backchannel -v
"""

import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app  # noqa: E402


def _source(delay, text="سلام"):
    """A fake chat_stream that waits ``delay`` seconds, then sends one turn."""

    def gen():
        if delay:
            time.sleep(delay)
        yield {"type": "delta", "text": text}
        yield {
            "type": "done",
            "result": {"reply": text, "model_used": "m", "switches": []},
        }

    return gen()


def _types(events):
    return [e.get("type") for e in events]


class BackchannelStreamTest(unittest.TestCase):
    def test_disabled_is_a_passthrough(self):
        events = list(
            app.backchannel_stream(
                _source(0), {"enabled": False, "delay_ms": 10, "interval_ms": 10}
            )
        )
        self.assertEqual(_types(events), ["delta", "done"])

    def test_missing_config_is_a_passthrough(self):
        events = list(app.backchannel_stream(_source(0), None))
        self.assertEqual(_types(events), ["delta", "done"])

    def test_a_fast_reply_never_gets_filler(self):
        events = list(
            app.backchannel_stream(
                _source(0),
                {"enabled": True, "delay_ms": 500, "interval_ms": 500, "text": "..."},
            )
        )
        self.assertEqual(_types(events), ["delta", "done"])

    def test_filler_arrives_before_the_first_token(self):
        cfg = {"enabled": True, "delay_ms": 60, "interval_ms": 60, "text": "صبر"}
        events = list(app.backchannel_stream(_source(0.25), cfg))
        types = _types(events)
        # At least one filler, and it must come before any delta.
        self.assertIn("backchannel", types)
        self.assertLess(types.index("backchannel"), types.index("delta"))
        # Every filler carries a non-empty text.
        for e in events:
            if e.get("type") == "backchannel":
                self.assertTrue(e["text"])

    def test_all_source_events_survive(self):
        cfg = {"enabled": True, "delay_ms": 40, "interval_ms": 40, "text": "..."}
        events = list(app.backchannel_stream(_source(0.12), cfg))
        self.assertEqual(_types(events)[-2:], ["delta", "done"])
        self.assertEqual([e for e in events if e.get("type") == "delta"][0]["text"], "سلام")

    def test_interval_governs_after_the_first_filler(self):
        # 0.3s thinking, first filler at 0.1s then every 0.1s -> more than one.
        cfg = {"enabled": True, "delay_ms": 100, "interval_ms": 100, "text": "..."}
        events = list(app.backchannel_stream(_source(0.35), cfg))
        self.assertGreaterEqual(_types(events).count("backchannel"), 2)


if __name__ == "__main__":
    unittest.main()
