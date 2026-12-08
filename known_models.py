"""Known free OpenRouter models, refreshed 2026-12-02.

The free list churns within days (on 2026-11-28 there were 10 free chat
models; by 2026-12-02 Particle-1 had left and a tool-call model had joined),
so this list is a starting point, not a promise. Use refresh() to fetch the
current list from OpenRouter (no key needed) before offering models to add.
"""

import json
import urllib.request

MODELS_URL = "https://openrouter.ai/api/v1/models"
CHECKED_DATE = "2026-12-02"

# (model id, modality, note)
FREE_MODELS_2026_12_02 = [
    ("baidu/ernie-5.5-flash-preview:free", "text->text", "مغز اصلی نسخهٔ اول — تست‌شده"),
    ("google/gemma-4-31b-it:free", "text->text", "جایگزین — سقف رایگان تنگ است"),
    ("google/gemma-4-26b-a4b-it:free", "text->text", ""),
    ("liquid/lfm-3-1.7b:free", "text->text", "خیلی کوچک و سریع"),
    ("recursive/flint-v1.0:free", "text->text", ""),
    ("nvidia/nemotron-3.5-lightning:free", "text->text", "مدل استدلالی — برای جواب گفتاری مناسب نیست"),
    ("nvidia/nemotron-3-ultra-550b-a55b:free", "text->text", ""),
    ("nvidia/nemotron-3.5-super-vl:free", "text+image+video->text", "چندرسانه‌ای"),
    ("nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free", "text->text", "مدل استدلالی — برای جواب گفتاری مناسب نیست"),
    ("scaledown/toolcall:free", "text->text", "ابزارمحور — برای مکالمهٔ ساده مناسب نیست"),
]

# Models verified unsuitable for spoken answers (return reasoning only).
REASONING_MODELS = {
    "nvidia/nemotron-3.5-lightning:free",
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
}

# Speech-to-text models offered by OpenAI-compatible endpoints. Gemini uses
# its native generateContent path (see google_audio.py), so its entries are
# real Gemini model ids, not Whisper names.
STT_MODELS = {
    "openai": ["whisper-1", "gpt-4o-mini-transcribe", "gpt-4o-transcribe"],
    "groq": ["whisper-large-v3", "whisper-large-v3-turbo"],
    "gemini": [
        "gemini-3.5-transcribe",
        "gemini-3.5-flash-lite",
        "gemini-3-flash-preview",
        "gemini-flash-latest",
    ],
}

# Text-to-speech models. Gemini's newer TTS models return a full WAV; the
# 2.5 previews return raw PCM that google_audio wraps.
TTS_MODELS = {
    "openai": ["tts-1", "tts-1-hd", "gpt-4o-mini-tts"],
    "gemini": [
        "gemini-3.8-flash-tts",
        "gemini-3.8-flash-lite-tts",
        "gemini-3.1-flash-tts-preview",
        "gemini-2.5-flash-preview-tts",
        "gemini-2.5-pro-preview-tts",
    ],
}

# Common OpenAI-compatible voice names (used only as suggestions).
TTS_VOICES = ["alloy", "echo", "fable", "onyx", "nova", "shimmer"]

# Gemini prebuilt voices.
TTS_VOICES_GEMINI = [
    "Kore", "Puck", "Charon", "Aoede", "Fenrir",
    "Leda", "Orus", "Zephyr", "Enceladus",
]


def _is_google(provider):
    return "generativelanguage.googleapis.com" in (
        (provider or {}).get("base_url") or ""
    )


def stt_models_for(provider):
    """Suggested STT models for this provider (before the live list loads)."""
    if _is_google(provider):
        return list(STT_MODELS["gemini"])
    base = ((provider or {}).get("base_url") or "").lower()
    if "groq" in base:
        return list(STT_MODELS["groq"])
    if "openai" in base:
        return list(STT_MODELS["openai"])
    return flat_stt_models()


def tts_models_for(provider):
    """Suggested TTS models for this provider (before the live list loads)."""
    if _is_google(provider):
        return list(TTS_MODELS["gemini"])
    if "openai" in ((provider or {}).get("base_url") or "").lower():
        return list(TTS_MODELS["openai"])
    return flat_tts_models()


def tts_voices_for(provider):
    """Voice names accepted by this provider."""
    if _is_google(provider):
        return list(TTS_VOICES_GEMINI)
    return list(TTS_VOICES)


def flat_stt_models():
    out = []
    for values in STT_MODELS.values():
        for value in values:
            if value not in out:
                out.append(value)
    return out


def flat_tts_models():
    out = []
    for values in TTS_MODELS.values():
        for value in values:
            if value not in out:
                out.append(value)
    return out


def refresh():
    """Fetch the current free-model list from OpenRouter (no key needed)."""
    req = urllib.request.Request(MODELS_URL, method="GET")
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    free = []
    for m in data.get("data", []):
        p = m.get("pricing", {})
        if not m["id"].endswith(":free"):
            continue
        if str(p.get("prompt")) != "0" or str(p.get("completion")) != "0":
            continue
        free.append((m["id"], m.get("architecture", {}).get("modality", "")))
    return free
