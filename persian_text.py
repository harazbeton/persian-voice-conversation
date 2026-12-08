"""Persian text helpers for the voice conversation app.

Normalization fixes the small, repeatable STT slips measured on 2026-12-02
(Shenava Koochik on Amir's six recorded sentences):
  - "ضبدر" heard instead of "ضربدر"
  - "تقسیم برای" heard instead of "تقسیم بر"
It also normalizes Arabic letters to Persian ones and collapses whitespace.
Numbers stay in spoken form here; persian_itn.py (shipped with the Shenava
bundle) converts them to digits when it is present.
"""

import re

# (pattern, replacement) applied in order.
SLIP_FIXES = [
    (r"\bضبدر\b", "ضربدر"),
    (r"تقسیم برای", "تقسیم بر"),
    (r"\bزبر\b", "ضربدر"),
]

ARABIC_TO_PERSIAN = {
    "ي": "ی",
    "ك": "ک",
    "ة": "ه",
    "ؤ": "و",
    "إ": "ا",
    "أ": "ا",
    "آ": "آ",
}


def normalize(text):
    """Normalize Persian text from STT output (or user input)."""
    if not text:
        return ""
    for ch, rep in ARABIC_TO_PERSIAN.items():
        text = text.replace(ch, rep)
    for pattern, rep in SLIP_FIXES:
        text = re.sub(pattern, rep, text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


# Persian and Latin sentence enders. A newline also ends a sentence.
SENTENCE_ENDERS = ".!?؟…؛;:"


def split_sentences(text, max_chars=220, min_chars=10):
    """Split a reply into speakable pieces, in order.

    Used by the sentence-by-sentence player: each piece is synthesized and
    played while the next one is still being made, so the answer starts
    sooner than waiting for the whole paragraph.

    Rules:
      - Cut after . ! ? ؟ … ؛ ; : when whitespace (or the end) follows.
      - Never cut a decimal like ۳.۵ or a version like 2.5.1.
      - A line break ends a sentence.
      - Fragments shorter than `min_chars` are glued to the next sentence
        ("بله." plays together with what follows instead of alone).
      - A sentence longer than `max_chars` is cut at the last comma/space
        that fits, so no single TTS call gets a wall of text.
    """
    text = (text or "").strip()
    if not text:
        return []

    parts = []
    buf = []
    chars = list(text)
    for i, ch in enumerate(chars):
        if ch == "\n":
            parts.append("".join(buf))
            buf = []
            continue
        buf.append(ch)
        if ch not in SENTENCE_ENDERS:
            continue
        nxt = chars[i + 1] if i + 1 < len(chars) else ""
        # "۳.۵" and "2.5.1" are one number, not three sentences.
        if ch == "." and buf[-2:-1] and buf[-2].isdigit() and nxt.isdigit():
            continue
        # "سلام،چطوری" (no space) is a typo, not a sentence end we can trust.
        if nxt and not nxt.isspace():
            continue
        parts.append("".join(buf))
        buf = []
    tail = "".join(buf)
    if tail.strip():
        parts.append(tail)

    parts = [" ".join(p.split()) for p in parts]
    parts = [p for p in parts if p]

    # Glue very short pieces forward: "باشه." + "الان می‌گویم." plays as one.
    merged = []
    carry = ""
    for i, p in enumerate(parts):
        if carry:
            p = carry + " " + p
            carry = ""
        if len(p) < min_chars and i < len(parts) - 1:
            carry = p
            continue
        merged.append(p)
    if carry:
        if merged:
            merged[-1] = merged[-1] + " " + carry
        else:
            merged.append(carry)

    out = []
    for p in merged:
        out.extend(_clamp(p, max_chars))
    return out


class SentenceStream:
    """Incremental sentence splitter for streamed model output.

    Feed text deltas as they arrive; it returns complete sentences as soon as
    their ender and the following whitespace are visible. Call ``flush()`` at
    the end so the last (unterminated) sentence is not lost.

    The rules match :func:`split_sentences`, with one deliberate difference:
    a short fragment is held back until the next sentence instead of being
    spoken alone. That keeps "بله." from becoming a one-word TTS call while
    still letting a normal first sentence start as soon as it is complete.
    """

    def __init__(self, max_chars=220, min_chars=10):
        self.max_chars = max_chars
        self.min_chars = min_chars
        self._buf = ""
        self._carry = ""

    def feed(self, text):
        """Add a delta and return the sentences that became complete."""
        if text:
            self._buf += text
        out = []
        while True:
            cut = self._safe_cut()
            if cut is None:
                break
            piece = self._buf[:cut].strip()
            self._buf = self._buf[cut:].lstrip()
            if piece:
                out.extend(self._accept(piece))
        return out

    def flush(self):
        """Return the remaining sentences, including a held-back fragment."""
        out = []
        tail = self._buf.strip()
        self._buf = ""
        pieces = (
            split_sentences(tail, max_chars=self.max_chars, min_chars=self.min_chars)
            if tail
            else []
        )
        for piece in pieces:
            out.extend(self._accept(piece, final=True))
        if self._carry:
            out.append(self._carry)
            self._carry = ""
        return out

    def _safe_cut(self):
        """Index just after a trustworthy ender, or None to wait for more."""
        text = self._buf
        for i, ch in enumerate(text):
            if ch == "\n":
                return i + 1
            if ch not in SENTENCE_ENDERS:
                continue
            # "۳.۵" and "2.5.1" are numbers, not sentence boundaries.
            if (
                ch == "."
                and i > 0
                and i + 1 < len(text)
                and text[i - 1].isdigit()
                and text[i + 1].isdigit()
            ):
                continue
            # Wait until the ender is followed by whitespace: a delta can
            # split "2." from "5" or "سلام." from " حال شما؟".
            if i + 1 < len(text) and text[i + 1].isspace():
                return i + 1
        return None

    def _accept(self, piece, final=False):
        piece = " ".join(piece.split())
        if not piece:
            return []
        if self._carry:
            piece = self._carry + " " + piece
            self._carry = ""
        if len(piece) < self.min_chars and not final:
            self._carry = piece
            return []
        return _clamp(piece, self.max_chars)


def _clamp(sentence, max_chars):
    """Break one over-long sentence at a comma or space, keeping the order."""
    if len(sentence) <= max_chars:
        return [sentence]
    out = []
    rest = sentence
    while len(rest) > max_chars:
        window = rest[:max_chars]
        cut = max(
            window.rfind("،"),
            window.rfind("؛"),
            window.rfind(";"),
            window.rfind(" "),
        )
        if cut < max_chars // 3:
            cut = max_chars
        out.append(rest[:cut].strip(" ،,;؛"))
        rest = rest[cut:].strip(" ،,;؛")
    if rest:
        out.append(rest)
    return [p for p in out if p]


def spoken_numbers_to_digits(text):
    """Convert spoken Persian numbers to digits when persian_itn is available.

    Falls back to the input unchanged when the helper is missing.
    """
    try:
        from persian_itn import persian_itn
    except Exception:
        return text
    try:
        return persian_itn(text)
    except Exception:
        return text
