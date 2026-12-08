"""Tests for the sentence splitter used by the sentence-by-sentence player."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import persian_text  # noqa: E402


class SplitSentencesTest(unittest.TestCase):
    def test_splits_on_persian_and_latin_enders(self):
        parts = persian_text.split_sentences(
            "سلام و درود بر تو ای دوست. حالت چطور است این روزها؟ "
            "من خوب و سرحالم! ممنون از پرسیدنت؛ تمام شد."
        )
        self.assertEqual(len(parts), 5)
        self.assertTrue(parts[0].startswith("سلام"))
        self.assertTrue(parts[-1].endswith("تمام شد."))

    def test_keeps_punctuation_with_its_sentence(self):
        for part in persian_text.split_sentences("یکی. دوتا؟ سه‌تا!"):
            self.assertRegex(part, r"[.!?؟]$")

    def test_decimal_point_is_not_a_sentence_end(self):
        parts = persian_text.split_sentences("قیمتش ۳.۵ میلیون است. نسخه ۲.۵.۱ هم آمد.")
        self.assertEqual(len(parts), 2)
        self.assertIn("۳.۵", parts[0])
        self.assertIn("۲.۵.۱", parts[1])

    def test_short_fragments_are_glued_forward(self):
        parts = persian_text.split_sentences("باشه. الان می‌گویم چه کار کنی.")
        self.assertEqual(len(parts), 1)
        self.assertEqual(parts[0], "باشه. الان می‌گویم چه کار کنی.")

    def test_line_breaks_end_a_sentence(self):
        parts = persian_text.split_sentences("خط اول و کمی بیشتر\nخط دوم و کمی بیشتر")
        self.assertEqual(len(parts), 2)

    def test_empty_text_has_no_sentences(self):
        self.assertEqual(persian_text.split_sentences(""), [])
        self.assertEqual(persian_text.split_sentences("   \n "), [])

    def test_long_sentence_is_clamped(self):
        text = "این یک جملهٔ بسیار طولانی است که باید تکه‌تکه شود " * 8
        parts = persian_text.split_sentences(text, max_chars=100)
        self.assertGreater(len(parts), 1)
        for part in parts:
            self.assertLessEqual(len(part), 100)

    def test_clamp_prefers_a_comma(self):
        text = "،".join(["بخش" * 10] * 6)
        parts = persian_text.split_sentences(text, max_chars=60)
        self.assertGreater(len(parts), 1)
        self.assertFalse(any(p.endswith("،") for p in parts))

    def test_words_and_order_are_kept(self):
        text = "اول این را بگو، بعد آن را بگو. و در پایان همه‌چیز را جمع کن!"
        parts = persian_text.split_sentences(text)
        self.assertEqual(" ".join(parts).split(), text.split())


class SentenceStreamTest(unittest.TestCase):
    """The incremental splitter must not wait for the whole reply."""

    def test_emits_a_sentence_as_soon_as_it_is_complete(self):
        stream = persian_text.SentenceStream()
        self.assertEqual(stream.feed("سلام و درود بر تو. "), ["سلام و درود بر تو."])
        self.assertEqual(stream.feed("حال شما چطور"), [])
        self.assertEqual(stream.feed(" است؟ "), ["حال شما چطور است؟"])

    def test_waits_when_the_ender_has_no_trailing_space_yet(self):
        stream = persian_text.SentenceStream()
        self.assertEqual(stream.feed("این جمله هنوز"), [])
        self.assertEqual(stream.feed(" تمام نشده."), [])
        self.assertEqual(
            stream.feed(" ولی حالا شد. "),
            ["این جمله هنوز تمام نشده.", "ولی حالا شد."],
        )

    def test_decimal_is_not_split_between_deltas(self):
        stream = persian_text.SentenceStream()
        self.assertEqual(stream.feed("قیمتش ۳."), [])
        self.assertEqual(
            stream.feed("۵ میلیون است. "), ["قیمتش ۳.۵ میلیون است."]
        )
        self.assertEqual(stream.flush(), [])

    def test_flush_returns_the_unterminated_tail(self):
        stream = persian_text.SentenceStream()
        self.assertEqual(stream.feed("جملهٔ اول کامل است. "), ["جملهٔ اول کامل است."])
        self.assertEqual(stream.feed("و این هم آخرین جمله"), [])
        self.assertEqual(stream.flush(), ["و این هم آخرین جمله"])

    def test_short_fragment_is_held_for_the_next_sentence(self):
        stream = persian_text.SentenceStream()
        self.assertEqual(stream.feed("باشه. "), [])
        self.assertEqual(
            stream.feed("الان می‌گویم چه کار کنی. "),
            ["باشه. الان می‌گویم چه کار کنی."],
        )

    def test_short_final_fragment_is_not_lost(self):
        stream = persian_text.SentenceStream()
        self.assertEqual(stream.feed("بله. "), [])
        self.assertEqual(stream.flush(), ["بله."])


if __name__ == "__main__":
    unittest.main()
