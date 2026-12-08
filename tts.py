"""Text-to-speech: Ava (primary, experimental) then Piper Mana (fallback).

Order (v1):
  1. Ava-82M when the speaking stage is local and Ava is the configured
     primary — best-effort only, see ava_engine.py. Any Ava failure falls
     through to Piper automatically.
  2. Piper Mana (fa_IR-mana-medium) through piper-tts — verified on
     2026-12-02: the sentence «سه میلیون و دویست هزار ضربدر دو می‌شود شش
     میلیون و چهارصد هزار.» synthesized in 0.79 s into 5.05 s of real audio.
  3. When the speaking stage is API and a TTS API is configured, an
     OpenAI-TTS-compatible endpoint is used instead.
"""

import json
import logging
import os
import time
import wave

import config_store
import google_audio

LOG = logging.getLogger("voice.tts")

PIPER_DIR = os.path.join(config_store.MODELS_DIR, "piper")
PIPER_MODEL = os.path.join(PIPER_DIR, "fa_IR-mana-medium.onnx")
_PIPER_VOICE = None

# Sentence-by-sentence answers call synthesize() once per sentence. Without a
# cooldown, an API outage means every sentence waits on the same failing call.
TTS_API_COOLDOWN_SECONDS = 60
_api_down_until = 0.0


def _api_in_cooldown(now=None):
    return (now if now is not None else time.time()) < _api_down_until


def _note_api_failure(now=None):
    global _api_down_until
    _api_down_until = (now if now is not None else time.time()) + TTS_API_COOLDOWN_SECONDS


def clear_api_cooldown():
    """Forget a past API failure (called when settings change)."""
    global _api_down_until
    _api_down_until = 0.0


class TTSUnavailable(Exception):
    """A speaking failure.

    ``transient`` is True for network/HTTP/timeout errors that may clear on
    their own; config errors set it False so the API cooldown never skips a
    setup the user just fixed.
    """

    def __init__(self, message, transient=True):
        super().__init__(message)
        self.transient = transient


def _short(error, limit=180):
    """One-line, bounded reason text for a fallback note."""
    text = " ".join(str(error).split())
    return text[:limit] + ("…" if len(text) > limit else "")


def piper_status():
    """Return which Piper voice files are present."""
    files = ("fa_IR-mana-medium.onnx", "fa_IR-mana-medium.onnx.json")
    present = {f: os.path.exists(os.path.join(PIPER_DIR, f)) for f in files}
    return {"ready": all(present.values()), "files": present}


def local_voice_ready(cfg):
    """Can the chosen local voice speak right now? Falls back to Piper."""
    primary = (cfg.get("tts") or {}).get("primary", "ava")
    if primary == "tinyava":
        try:
            import tinyava_engine

            if tinyava_engine.installed():
                return True
        except Exception:
            pass
        return piper_status()["ready"]
    if primary == "ava":
        try:
            import ava_engine

            if ava_engine.status().get("runtime"):
                return True
        except Exception:
            pass
        return piper_status()["ready"]
    return piper_status()["ready"]


def _get_piper_voice():
    global _PIPER_VOICE
    if _PIPER_VOICE is not None:
        return _PIPER_VOICE
    try:
        from piper import PiperVoice
    except Exception as e:
        raise TTSUnavailable("piper-tts نصب نشده است: %s" % e)
    status = piper_status()
    if not status["ready"]:
        missing = [f for f, ok in status["files"].items() if not ok]
        raise TTSUnavailable("صدای Piper نصب نشده است (کم است: %s)" % ", ".join(missing))
    _PIPER_VOICE = PiperVoice.load(PIPER_MODEL)
    return _PIPER_VOICE


def synthesize_piper(text, out_wav):
    """Synthesize with Piper Mana. Returns (path, sample_rate, seconds)."""
    voice = _get_piper_voice()
    with wave.open(out_wav, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(voice.config.sample_rate)
        frames = 0
        for chunk in voice.synthesize(text):
            f.writeframes(chunk.audio_int16_bytes)
            frames += len(chunk.audio_int16_bytes) // 2
    seconds = frames / float(voice.config.sample_rate)
    return out_wav, voice.config.sample_rate, seconds


def _entry(raw):
    """Normalize one API chain entry (provider/model/base_url/voice)."""
    raw = raw if isinstance(raw, dict) else {}
    return {
        "provider": (raw.get("provider") or "").strip(),
        "model": (raw.get("model") or "").strip(),
        "base_url": (raw.get("base_url") or "").strip(),
        "voice": (raw.get("voice") or "").strip(),
    }


def api_candidates(cfg):
    """The API orders to try, in order: the primary entry, then fallbacks."""
    section = cfg.get("tts_api") or {}
    out = [_entry(section)]
    for raw in section.get("fallbacks") or []:
        item = _entry(raw)
        if item["provider"] and item["model"]:
            if item not in out:
                out.append(item)
    return out


def _synthesize_entry(text, cfg, env, entry, out_wav):
    """Synthesize through one OpenAI-TTS-compatible API entry."""
    import urllib.error
    import urllib.request

    provider = None
    for p in cfg.get("providers", []):
        if p.get("id") == entry.get("provider"):
            provider = p
            break
    if provider is None:
        raise TTSUnavailable(
            "برای گفتن با API ارائه‌دهنده انتخاب نشده است. "
            "در تنظیمات، کارت «گفتن» را روی API بگذار و یک ارائه‌دهنده انتخاب کن.",
            transient=False,
        )
    if "tts" not in (provider.get("capabilities") or ["chat"]):
        raise TTSUnavailable(
            "ارائه‌دهندهٔ «%s» قابلیت گفتن ندارد. یک ارائه‌دهندهٔ دیگر (مثلاً OpenAI) انتخاب کن."
            % (provider.get("name") or provider.get("id")),
            transient=False,
        )
    if not entry.get("model"):
        raise TTSUnavailable(
            "مدل گفتن خالی است. در تنظیمات، کارت «گفتن» یک مدل بنویس "
            "(مثلاً tts-1 برای OpenAI یا gemini-3.8-flash-tts برای Gemini).",
            transient=False,
        )
    key_env = provider.get("key_env") or ""
    api_key = env.get(key_env, "") if key_env else ""
    if key_env and not api_key:
        raise TTSUnavailable(
            "کلید «%s» تنظیم نشده است. از بخش ارائه‌دهنده‌ها کلیدش را ذخیره کن."
            % (provider.get("name") or provider.get("id")),
            transient=False,
        )
    base_url = (entry.get("base_url") or provider.get("base_url", "")).rstrip("/")
    voice = entry.get("voice") or "alloy"

    # Google's OpenAI-compatible surface has no /audio/speech (404). Use the
    # native generateContent path with responseModalities=["AUDIO"].
    if google_audio.is_google(provider) and not entry.get("base_url"):
        try:
            return google_audio.tts_synthesize(
                text, provider, entry["model"], voice, out_wav, api_key
            )
        except google_audio.GoogleAudioError as e:
            raise TTSUnavailable("گفتن با Gemini ممکن نشد: %s" % e)

    url = base_url + "/audio/speech"
    payload = {
        "model": entry["model"],
        "input": text,
        "voice": voice,
        "response_format": "wav",
    }
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    if api_key:
        req.add_header("Authorization", "Bearer %s" % api_key)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            audio_bytes = resp.read()
    except urllib.error.HTTPError as e:
        raise TTSUnavailable("خطای API گفتن: HTTP %s" % e.code)
    except Exception as e:
        raise TTSUnavailable("خطای اتصال به API گفتن: %s" % e)
    with open(out_wav, "wb") as f:
        f.write(audio_bytes)
    return out_wav, 22050, 0.0


def synthesize_api(text, cfg, env, out_wav):
    """Synthesize with the primary API entry (kept for older callers)."""
    return _synthesize_entry(text, cfg, env, api_candidates(cfg)[0], out_wav)


def _try_api_chain(text, cfg, env, out_wav):
    """Try every API entry in order. Returns (path, rate, index)."""
    candidates = api_candidates(cfg)
    last = None
    for index, entry in enumerate(candidates):
        try:
            path, rate, _seconds = _synthesize_entry(text, cfg, env, entry, out_wav)
            if index:
                LOG.info(
                    "speak api: fallback %d (%s/%s) answered",
                    index + 1,
                    entry["provider"],
                    entry["model"],
                )
            return path, rate, index
        except Exception as e:  # noqa: BLE001 - try the next candidate
            last = e
            LOG.warning(
                "speak api: candidate %d failed (%s/%s): %s",
                index + 1,
                entry.get("provider"),
                entry.get("model"),
                _short(e),
            )
    raise last or TTSUnavailable("هیچ مدل API برای گفتن تنظیم نشده است.", transient=False)


def synthesize_local(text, cfg, out_wav):
    """Local voice: tiny-ava, Ava or Piper. Returns (path, engine, note)."""
    primary = cfg.get("tts", {}).get("primary", "ava")
    if primary == "tinyava":
        try:
            import tinyava_engine

            path, _rate, _seconds = tinyava_engine.synthesize(
                text, out_wav, voice="mana"
            )
            return path, "tinyava", "با tiny-ava ساخته شد."
        except Exception as e:
            LOG.warning("tiny-ava failed, falling back to Piper: %s", e)
            note = "tiny-ava نشد (%s)؛ با Piper ساخته شد." % _short(e)
            try:
                synthesize_piper(text, out_wav)
                return out_wav, "piper", note
            except Exception as e2:
                raise TTSUnavailable(
                    "نه tiny-ava و نه Piper صدا نساختند: %s / %s" % (e, e2)
                )
    if primary == "ava":
        try:
            import ava_engine

            ava_engine.synthesize(text, out_wav)
            return out_wav, "ava", "با Ava ساخته شد."
        except Exception as e:
            LOG.warning("Ava failed, falling back to Piper: %s", e)
            note = "Ava نشد (%s)؛ با Piper ساخته شد." % _short(e)
            try:
                synthesize_piper(text, out_wav)
                return out_wav, "piper", note
            except Exception as e2:
                raise TTSUnavailable("نه Ava و نه Piper صدا نساختند: %s / %s" % (e, e2))
    synthesize_piper(text, out_wav)
    return out_wav, "piper", "با Piper ساخته شد."


def synthesize(text, cfg, env, out_wav):
    """Synthesize text to a wav file. Returns (path, engine, note).

    engine is one of "ava", "piper", "api", "tinyava". Ava failures fall through to
    Piper automatically; the note explains what happened in Persian. An
    explicit "api" stage never falls back to local models: the error says
    what is missing instead. "auto" tries the API first and then the local
    voice, saying why the API did not work.
    """
    stage = cfg.get("stages", {}).get("speak", "local")
    if stage == "tinyava":
        # Opt-in engine: tiny-ava v2 ONNX (see tinyava_engine.py).
        try:
            import tinyava_engine
            path, rate, _seconds = tinyava_engine.synthesize(text, out_wav, voice="mana")
            return path, "tinyava", "با tiny-ava ساخته شد."
        except ImportError:
            raise TTSUnavailable("ماژول tinyava_engine نصب نشده است.", transient=False)
        except Exception as e:
            raise TTSUnavailable("tiny-ava کار نکرد: %s" % _short(e))
    if stage == "api":
        # One endpoint, no ordering: the chain belongs to «خودکار».
        path, rate, _ = synthesize_api(text, cfg, env, out_wav)
        return path, "api", "با API ساخته شد."
    if stage == "auto":
        local_ready = local_voice_ready(cfg)
        if local_ready and _api_in_cooldown():
            # A recent transient API failure: do not pay it again for every
            # sentence. Piper (or Ava) still speaks.
            left = int(max(0, _api_down_until - time.time())) or 1
            LOG.info("speak auto: API in cooldown (%ss left); using local", left)
            path, engine, _ = synthesize_local(text, cfg, out_wav)
            return (
                path,
                engine,
                "لوکال ساخته شد؛ API اخیراً خطا داد؛ %d ثانیه صرف‌نظر شد." % left,
            )
        try:
            path, rate, index = _try_api_chain(text, cfg, env, out_wav)
            clear_api_cooldown()
            note = "با API ساخته شد." if index == 0 else "با API جایگزین ساخته شد (%d)." % (index + 1)
            return path, "api", note
        except Exception as e:
            reason = _short(e)
            if getattr(e, "transient", True):
                _note_api_failure()
            try:
                path, engine, _ = synthesize_local(text, cfg, out_wav)
            except Exception as local_error:
                raise TTSUnavailable(
                    "حالت خودکار: هیچ‌کدام از مدل‌های API جواب ندادند (%s) و لوکال هم نشد (%s)"
                    % (reason, _short(local_error))
                )
            LOG.warning("speak auto: all API candidates failed (%s); used %s", reason, engine)
            return path, engine, "لوکال ساخته شد؛ API: %s" % reason
    return synthesize_local(text, cfg, out_wav)
