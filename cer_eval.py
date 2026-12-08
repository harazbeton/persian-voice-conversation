"""Character error rate (CER) for Persian TTS, measured by listening back.

The pattern comes from Ava-Voice: synthesize a known sentence, transcribe the
audio with the local ASR, and compare the two strings. CER is an objective
number for "does it pronounce this correctly?", instead of a feeling.

This module holds the text math and the sentence set; the CLI lives in
``tools/eval_tts_cer.py``.
"""

import re
import unicodedata

# 20 sentences chosen to hit the failure modes Persian TTS actually has:
# numbers, ezafe chains, compound verbs, homographs (کتاب/کتب), names,
# colloquial replies, and a long sentence for prosody.
SENTENCES = [
    "سلام، حال شما چطور است؟",
    "باشه، الان انجامش می‌دهم.",
    "سه میلیون و دویست هزار ضربدر دو می‌شود شش میلیون و چهارصد هزار.",
    "کتاب را روی میز گذاشتم.",
    "من به مدرسه رفتم و دوستم را دیدم.",
    "هوای امروز تهران آفتابی و گرم است.",
    "لطفاً فردا ساعت ده صبح تماس بگیرید.",
    "این محصول چهل و دو هزار تومان است.",
    "نمی‌دانم چرا قطار دیر رسید.",
    "او گفت که فردا نمی‌آید.",
    "شما می‌توانید از این لینک استفاده کنید.",
    "من به خانهٔ پدرم رفتم.",
    "خواهرم در دانشگاه شیراز درس می‌خواند.",
    "این خبر فوق‌العاده بود.",
    "مدیرعامل شرکت در جلسه حاضر شد.",
    "دو کیلو سیب و یک کیلو پرتقال بخر.",
    "ساعت هشت و نیم شب به من زنگ بزن.",
    "من عاشق موسیقی سنتی ایرانی هستم.",
    "هزینهٔ ارسال به عهدهٔ خریدار است.",
    "ببخشید، می‌شود دوباره توضیح بدهید؟",
]

_PUNCT = re.compile(r"[.,!?؟…؛;:\"'«»()\[\]{}—–-]")
_DIACRITICS = re.compile(r"[\u064B-\u0652\u0670]")
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def normalize_for_cer(text):
    """Normalize text so CER compares sounds, not spelling variants.

    Removes punctuation and diacritics, unifies Arabic/Persian letters and
    digits, turns ZWNJ into a space, and collapses whitespace.
    """
    if not text:
        return ""
    text = unicodedata.normalize("NFC", text)
    text = text.translate(_DIGITS)
    text = text.replace("ي", "ی").replace("ك", "ک")
    text = text.replace("\u200c", " ")
    text = _DIACRITICS.sub("", text)
    text = _PUNCT.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def edit_distance(a, b):
    """Levenshtein distance over characters (insert/delete/substitute)."""
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(
                min(
                    previous[j] + 1,          # delete
                    current[j - 1] + 1,       # insert
                    previous[j - 1] + (ca != cb),  # substitute
                )
            )
        previous = current
    return previous[-1]


def cer(reference, hypothesis):
    """Character error rate in [0, 1+] (0 is perfect)."""
    ref = normalize_for_cer(reference)
    hyp = normalize_for_cer(hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0
    return edit_distance(ref, hyp) / float(len(ref))


def summarize(rows):
    """Mean/median CER and synthesis speed for a list of result rows."""
    scored = [r for r in rows if r.get("cer") is not None]
    if not scored:
        return {"count": 0, "mean_cer": None, "median_cer": None}
    values = sorted(r["cer"] for r in scored)
    mid = len(values) // 2
    median = (
        values[mid]
        if len(values) % 2
        else (values[mid - 1] + values[mid]) / 2.0
    )
    synth = [r["synth_ms"] for r in scored if r.get("synth_ms") is not None]
    return {
        "count": len(values),
        "mean_cer": sum(values) / len(values),
        "median_cer": median,
        "mean_synth_ms": (sum(synth) / len(synth)) if synth else None,
        "worst": max(scored, key=lambda r: r["cer"])["reference"],
    }
