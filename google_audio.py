"""Native Google Gemini audio: speech-to-text and text-to-speech.

Why this module exists: Gemini's OpenAI-compatible surface
(``/v1beta/openai``) implements chat only. It has no
``/audio/transcriptions`` and no ``/audio/speech`` (both return 404), so
marking Gemini as "no audio" was true for that surface but wrong for the
product: Google's native API does both.

Verified on 2026-12-02 with a real key:
  - STT: ``models/gemini-3.5-transcribe:generateContent`` transcribes a
    Persian wav exactly (the older ``gemini-2.5-flash`` is closed to new
    users and answers 404).
  - TTS: ``models/gemini-3.8-flash-tts`` returns a complete WAV; older
    ``gemini-2.5-flash-preview-tts`` returns raw little-endian PCM at
    24 kHz that must be wrapped in a WAV header.

Both live on the native base (``.../v1beta``), not under ``/openai``.
"""

import base64
import json
import re
import urllib.error
import urllib.request
import wave

LOG_TAG = "voice.google_audio"

STT_PROMPT = (
    "این فایل صوتی را دقیقاً به فارسی بنویس. "
    "فقط متن شنیده‌شده را برگردان، بدون توضیح."
)
DEFAULT_TTS_VOICE = "Kore"
GEMINI_VOICES = {
    "kore", "puck", "charon", "aoede", "fenrir",
    "leda", "orus", "zephyr", "enceladus",
}


def normalize_voice(voice):
    """Return a voice Gemini accepts; unknown names fall back to Kore."""
    name = (voice or "").strip()
    if name.lower() in GEMINI_VOICES:
        return name
    return DEFAULT_TTS_VOICE


class GoogleAudioError(Exception):
    pass


def is_google(provider):
    """True when this provider points at Google's Generative Language API."""
    return "generativelanguage.googleapis.com" in (
        (provider or {}).get("base_url") or ""
    )


def native_base(provider):
    """Return the native API base (``.../v1beta``) for a Google provider."""
    base = ((provider or {}).get("base_url") or "").rstrip("/")
    if base.endswith("/openai"):
        base = base[: -len("/openai")]
    if base.endswith("/v1beta") or base.endswith("/v1"):
        return base
    return base + "/v1beta"


def _request(url, payload=None, timeout=120):
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method="POST" if data else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "ignore"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "ignore")[:300]
        try:
            message = json.loads(detail)["error"]["message"]
        except Exception:
            message = detail
        raise GoogleAudioError("HTTP %s: %s" % (e.code, message))
    except Exception as e:
        raise GoogleAudioError("اتصال به Google برقرار نشد: %s" % e)


def list_models(provider, api_key, timeout=20):
    """Return the provider's model ids from the native /models endpoint."""
    url = "%s/models?pageSize=200&key=%s" % (native_base(provider), api_key)
    data = _request(url, timeout=timeout)
    out = []
    for m in data.get("models", []) if isinstance(data, dict) else []:
        name = (m.get("name") or "").replace("models/", "")
        if name:
            out.append(name)
    return out


def _join_text(candidate):
    parts = ((candidate or {}).get("content") or {}).get("parts") or []
    return "".join(p.get("text") or "" for p in parts if isinstance(p, dict))


def stt_transcribe(path, provider, model, api_key, timeout=120):
    """Transcribe a wav file through Gemini's native generateContent."""
    if not model:
        raise GoogleAudioError(
            "مدل شنیدن خالی است. برای Gemini مثلاً gemini-3.5-transcribe را بنویس."
        )
    with open(path, "rb") as f:
        audio_bytes = f.read()
    mime = "audio/wav"
    if audio_bytes[:4] != b"RIFF":
        mime = "audio/L16"
    payload = {
        "contents": [
            {
                "parts": [
                    {"text": STT_PROMPT},
                    {
                        "inlineData": {
                            "mimeType": mime,
                            "data": base64.b64encode(audio_bytes).decode("ascii"),
                        }
                    },
                ]
            }
        ]
    }
    url = "%s/models/%s:generateContent?key=%s" % (
        native_base(provider), model, api_key)
    data = _request(url, payload, timeout=timeout)
    candidates = data.get("candidates") or []
    text = _join_text(candidates[0] if candidates else {}).strip()
    if not text:
        block = data.get("promptFeedback") or {}
        raise GoogleAudioError(
            "Gemini متنی برنگرداند%s."
            % (" (دلیل: %s)" % block.get("blockReason") if block.get("blockReason") else "")
        )
    return text


_PCM_RATE_RE = re.compile(r"rate=(\d+)")
_PCM_CHANNELS_RE = re.compile(r"channels=(\d+)")


def pcm_to_wav_bytes(raw, rate=24000, channels=1):
    """Wrap raw little-endian 16-bit PCM in a WAV container."""
    import io

    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(raw)
    return buf.getvalue()


def tts_synthesize(text, provider, model, voice, out_wav, api_key,
                   timeout=120):
    """Synthesize speech through Gemini TTS. Returns (path, rate, seconds)."""
    if not model:
        raise GoogleAudioError(
            "مدل گفتن خالی است. برای Gemini مثلاً gemini-3.8-flash-tts را بنویس."
        )
    voice = normalize_voice(voice)
    payload = {
        "contents": [{"parts": [{"text": text}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}
            },
        },
    }
    url = "%s/models/%s:generateContent?key=%s" % (
        native_base(provider), model, api_key)
    data = _request(url, payload, timeout=timeout)
    candidates = data.get("candidates") or []
    if not candidates:
        raise GoogleAudioError("Gemini صوتی برنگرداند.")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    inline = {}
    for part in parts:
        if isinstance(part, dict):
            inline = part.get("inlineData") or part.get("inline_data") or {}
            if inline.get("data"):
                break
    raw = base64.b64decode(inline.get("data") or "")
    if not raw:
        raise GoogleAudioError("Gemini دادهٔ صوتی خالی برگرداند.")

    mime = inline.get("mimeType") or inline.get("mime_type") or ""
    if raw[:4] == b"RIFF":
        # Newer TTS models return a complete WAV. Store it untouched.
        with open(out_wav, "wb") as f:
            f.write(raw)
        with wave.open(out_wav, "rb") as w:
            rate = w.getframerate()
            seconds = w.getnframes() / float(rate or 1)
        return out_wav, rate, seconds

    rate_match = _PCM_RATE_RE.search(mime)
    rate = int(rate_match.group(1)) if rate_match else 24000
    ch_match = _PCM_CHANNELS_RE.search(mime)
    channels = int(ch_match.group(1)) if ch_match else 1
    with open(out_wav, "wb") as f:
        f.write(pcm_to_wav_bytes(raw, rate=rate, channels=channels))
    seconds = len(raw) / float(rate * channels * 2)
    return out_wav, rate, seconds
