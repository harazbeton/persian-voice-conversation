"""Tests for the sentence-level TTS disk cache.

Answers are spoken one sentence at a time and short sentences repeat across
turns. The cache must never serve one engine's file for another engine's
turn (a Piper wav during an API turn would silently change the voice), and
it must invalidate when the voice settings change.

Run from the package folder:
    python -m unittest tests.test_tts_cache -v
"""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tts  # noqa: E402
import tts_cache  # noqa: E402


def _write_wav(path, size=200):
    with open(path, "wb") as f:
        f.write(b"RIFF" + b"\x00" * (size - 4))
    return path


def _cfg(speak="local", primary="piper", model="tts-1", voice="alloy"):
    return {
        "stages": {"speak": speak},
        "tts": {"primary": primary},
        "tts_api": {"model": model, "voice": voice, "provider": "p1"},
    }


class TtsCacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="tts_cache_test_")
        self._old_dir = tts_cache.CACHE_DIR
        self._old_max = tts_cache.MAX_FILES
        tts_cache.CACHE_DIR = os.path.join(self.tmp, "cache")
        tts.TTS_API_COOLDOWN_SECONDS = 60
        tts.clear_api_cooldown()

    def tearDown(self):
        tts_cache.CACHE_DIR = self._old_dir
        tts_cache.MAX_FILES = self._old_max
        tts.clear_api_cooldown()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_key_is_stable_across_whitespace(self):
        cfg = _cfg()
        a = tts_cache.cache_key("سلام   دنیا", "piper", cfg)
        b = tts_cache.cache_key(" سلام دنیا ", "piper", cfg)
        self.assertEqual(a, b)

    def test_key_differs_by_text_and_engine(self):
        cfg = _cfg()
        base = tts_cache.cache_key("باشه", "piper", cfg)
        self.assertNotEqual(base, tts_cache.cache_key("حتماً", "piper", cfg))
        self.assertNotEqual(base, tts_cache.cache_key("باشه", "api", cfg))

    def test_voice_change_invalidates_the_key(self):
        a = tts_cache.cache_key("سلام", "api", _cfg(voice="alloy"))
        b = tts_cache.cache_key("سلام", "api", _cfg(voice="Kore"))
        c = tts_cache.cache_key("سلام", "api", _cfg(model="tts-2"))
        self.assertNotEqual(a, b)
        self.assertNotEqual(a, c)

    def test_store_then_lookup_roundtrip(self):
        cfg = _cfg(speak="api")
        src = _write_wav(os.path.join(self.tmp, "src.wav"))
        stored = tts_cache.store("باشه، الان انجامش می‌دهم.", "api", cfg, src)
        self.assertIsNotNone(stored)
        self.assertTrue(os.path.exists(stored))
        hit = tts_cache.lookup("باشه، الان انجامش می‌دهم.", cfg)
        self.assertIsNotNone(hit)
        self.assertEqual(hit[1], "api")
        self.assertEqual(os.path.basename(hit[0]), os.path.basename(stored))

    def test_lookup_misses_for_a_different_engine(self):
        cfg = _cfg(speak="api")
        src = _write_wav(os.path.join(self.tmp, "src.wav"))
        tts_cache.store("سلام", "piper", cfg, src)
        # speak=api only looks for API files; the Piper file must not match.
        self.assertIsNone(tts_cache.lookup("سلام", cfg))

    def test_bare_header_is_not_stored(self):
        cfg = _cfg()
        src = os.path.join(self.tmp, "tiny.wav")
        with open(src, "wb") as f:
            f.write(b"RIFF")  # 4 bytes: no audio
        self.assertIsNone(tts_cache.store("سلام", "piper", cfg, src))
        self.assertEqual(tts_cache.stats()["files"], 0)

    def test_prune_keeps_the_newest_max_files(self):
        cfg = _cfg()
        tts_cache.MAX_FILES = 3
        src = _write_wav(os.path.join(self.tmp, "src.wav"))
        for i in range(6):
            tts_cache.store("جملهٔ شمارهٔ %d" % i, "piper", cfg, src)
            os.utime(
                os.path.join(tts_cache.CACHE_DIR, "%s.wav" % tts_cache.cache_key("جملهٔ شمارهٔ %d" % i, "piper", cfg)),
                (1000 + i, 1000 + i),
            )
        tts_cache.store("تازه", "piper", cfg, src)
        self.assertLessEqual(tts_cache.stats()["files"], 3)

    def test_auto_order_prefers_local_during_cooldown(self):
        cfg = _cfg(speak="auto", primary="piper")
        with mock.patch.object(tts, "piper_status", return_value={"ready": True}):
            tts.clear_api_cooldown()
            self.assertEqual(tts_cache.engine_order(cfg)[0], "api")
            tts._note_api_failure()
            order = tts_cache.engine_order(cfg)
        self.assertEqual(order[0], "piper")
        self.assertNotIn("api", order)

    def test_stats_and_clear(self):
        cfg = _cfg()
        src = _write_wav(os.path.join(self.tmp, "src.wav"))
        tts_cache.store("یک", "piper", cfg, src)
        tts_cache.store("دو", "piper", cfg, src)
        stats = tts_cache.stats()
        self.assertEqual(stats["files"], 2)
        self.assertGreater(stats["bytes"], 0)
        self.assertEqual(tts_cache.clear(), 2)
        self.assertEqual(tts_cache.stats()["files"], 0)


if __name__ == "__main__":
    unittest.main()
