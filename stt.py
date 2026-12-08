"""Speech-to-text: Shenava (local) or a Whisper-compatible API.

Local listening runs whichever model is selected in config `stt.local_model`:

  - shenava-koochik-1.0: the original Shenava Koochik bundle (NeMo
    FastConformer CTC, ONNX) through sherpa-onnx. Verified on 2026-12-02:
    numbers correct in 6/6 recorded sentences, 4 word-perfect.
  - shenava-rizeh-1.5: Rizeh v1.5 (Zipformer2 transducer, int4 TZF) through
    a tinyasr WASM sidecar in Node. Same audio API, different runtime.
"""

import json
import logging
import os
import queue
import shutil
import subprocess
import threading
import time
import uuid

import config_store
import google_audio
import model_catalog
import persian_text

LOG = logging.getLogger("voice.stt")

SHENAVA_DIR = os.path.join(config_store.MODELS_DIR, "shenava")
_RECOGNIZER = None
_RIZEH = None
_RIZEH_LOCK = threading.Lock()

# After a transient API failure in "auto" mode, skip the API for this long so
# a provider outage does not add a round-trip (or a timeout) to every turn.
API_COOLDOWN_SECONDS = 60
_api_down_until = 0.0


def _api_in_cooldown(now=None):
    return (now if now is not None else time.time()) < _api_down_until


def _note_api_failure(now=None):
    global _api_down_until
    _api_down_until = (now if now is not None else time.time()) + API_COOLDOWN_SECONDS


def clear_api_cooldown():
    """Forget a past API failure (called when settings change)."""
    global _api_down_until
    _api_down_until = 0.0


class ModelMissing(Exception):
    """The local STT model is not installed yet."""

    pass


class STTError(Exception):
    """A listening failure.

    ``transient`` is True for network/HTTP/timeout errors that may clear on
    their own. Config errors (missing provider/model/key) set it False so the
    API cooldown never skips a setup the user just fixed.
    """

    def __init__(self, message, transient=True):
        super().__init__(message)
        self.transient = transient


def shenava_status(model_id=None, cfg=None):
    """Return which files of the *active* local model are present."""
    if model_id:
        model = model_catalog.get(model_id)
    else:
        if cfg is None:
            cfg = config_store.load_config()
        model = model_catalog.get(model_catalog.active_id(cfg))
    if model is None:
        return {"ready": False, "files": {}, "model": model_id, "runtime": ""}
    state = model_catalog.installed(model)
    return {
        "ready": state["ready"],
        "files": state["files"],
        "model": model["id"],
        "runtime": model["runtime"],
    }


def _active_model(cfg=None):
    if cfg is None:
        cfg = config_store.load_config()
    return model_catalog.get(model_catalog.active_id(cfg))


class _TinyAsrSidecar:
    """A long-lived Node process running the tinyasr WASM model.

    Loading the 34 MB model takes about a second, so it is loaded once and
    reused for every turn. Requests and replies are one JSON line each.
    """

    def __init__(self, model):
        self.model = model
        self.proc = None
        self.lines = queue.Queue()
        self._start()

    def _start(self):
        node = shutil.which("node")
        if not node:
            raise STTError(
                "برای مدل Rizeh، Node.js لازم است اما در PATH پیدا نشد.",
                transient=False,
            )
        state = model_catalog.installed(self.model)
        if not state["ready"]:
            missing = [f for f, ok in state["files"].items() if not ok]
            raise ModelMissing(
                "مدل %s نصب نشده است (کم است: %s)"
                % (self.model["name"], ", ".join(missing))
            )
        root = os.path.dirname(os.path.abspath(__file__))
        script = os.path.join(root, "tinyasr_node.mjs")
        base = model_catalog.model_dir(self.model)
        cmd = [
            node,
            script,
            "--serve",
            os.path.join(base, "tinyasr.wasm"),
            os.path.join(base, "shenava-rizeh-v1.5.tzf"),
            os.path.join(base, "silero_vad.onnx"),
        ]
        self.proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
        threading.Thread(target=self._pump, daemon=True).start()
        msg = self._next(120)
        if not msg.get("ready"):
            self.close()
            raise STTError(
                "راه‌اندازی موتور Rizeh ممکن نشد: %s"
                % (msg.get("error") or "پاسخ نامشخص"),
                transient=False,
            )
        LOG.info("Rizeh sidecar ready in %sms", msg.get("load_ms"))

    def _pump(self):
        proc = self.proc
        try:
            for line in proc.stdout:
                self.lines.put(line)
        finally:
            self.lines.put(None)

    def _next(self, timeout):
        try:
            line = self.lines.get(timeout=timeout)
        except queue.Empty:
            self.close()
            raise STTError("پاسخ مدل Rizeh در %s ثانیه نرسید." % timeout)
        if line is None:
            self.close()
            detail = ""
            try:
                detail = (self.proc.stderr.read() or "").strip()[-300:]
            except Exception:
                pass
            raise STTError("فرایند Rizeh متوقف شد. %s" % detail)
        return json.loads(line)

    def transcribe(self, path, timeout=240):
        if not self.proc or self.proc.poll() is not None:
            self.close()
            self._start()
        payload = json.dumps({"wav": path, "langs": "fa", "beam": 4})
        with _RIZEH_LOCK:
            try:
                self.proc.stdin.write(payload + "\n")
                self.proc.stdin.flush()
            except Exception as e:
                self.close()
                raise STTError("ارسال صدا به Rizeh ممکن نشد: %s" % e)
            msg = self._next(timeout)
        if msg.get("error"):
            raise STTError("مدل Rizeh خطا داد: %s" % msg["error"])
        return persian_text.normalize(msg.get("text") or "")

    def close(self):
        proc = self.proc
        self.proc = None
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
        except Exception:
            pass
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass


def _get_rizeh(model):
    global _RIZEH
    if _RIZEH is not None and _RIZEH.model["id"] == model["id"]:
        return _RIZEH
    if _RIZEH is not None:
        _RIZEH.close()
    _RIZEH = _TinyAsrSidecar(model)
    return _RIZEH


def reset_local():
    """Drop loaded engines (after switching the active model)."""
    global _RECOGNIZER, _RIZEH
    if _RIZEH is not None:
        _RIZEH.close()
        _RIZEH = None
    _RECOGNIZER = None



def _load_mono_16k(path):
    """Load any wav file as 16 kHz mono float32 (same recipe as the verified
    test runner). Falls back to the stdlib wave module when soundfile is
    missing (wav files only)."""
    import numpy as np

    try:
        import soundfile as sf

        data, sr = sf.read(path, dtype="float32", always_2d=True)
        audio = data.mean(axis=1)
    except Exception:
        import wave

        with wave.open(path, "rb") as w:
            n = w.getnframes()
            raw = w.readframes(n)
            sr = w.getframerate()
            ch = w.getnchannels()
            width = w.getsampwidth()
        if width == 2:
            audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        elif width == 4:
            audio = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
        else:
            raise STTError("پشتیبانی‌نشده: عمق نمونهٔ فایل صوتی")
        if ch > 1:
            audio = audio.reshape(-1, ch).mean(axis=1)
    if sr != 16000:
        n = int(round(len(audio) * 16000 / sr))
        audio = np.interp(
            np.linspace(0, len(audio) - 1, n), np.arange(len(audio)), audio
        ).astype(np.float32)
    return audio


def _get_recognizer():
    global _RECOGNIZER
    if _RECOGNIZER is not None:
        return _RECOGNIZER
    try:
        import sherpa_onnx
    except Exception as e:
        raise STTError("sherpa-onnx نصب نشده است: %s" % e)
    status = shenava_status(model_catalog.KOCHIK)
    if not status["ready"]:
        missing = [f for f, ok in status["files"].items() if not ok]
        raise ModelMissing("مدل Shenava نصب نشده است (کم است: %s)" % ", ".join(missing))
    _RECOGNIZER = sherpa_onnx.OfflineRecognizer.from_nemo_ctc(
        model=os.path.join(SHENAVA_DIR, "model.onnx"),
        tokens=os.path.join(SHENAVA_DIR, "tokens.txt"),
        num_threads=4,
        decoding_method="greedy_search",
    )
    return _RECOGNIZER


def transcribe_local(path, cfg=None):
    """Transcribe a wav file with the active local Shenava model."""
    model = _active_model(cfg)
    if model is None:
        raise STTError("مدل شنیدن لوکال ناشناخته است.", transient=False)
    if model["runtime"] == "tinyasr":
        return _get_rizeh(model).transcribe(path)

    import sherpa_onnx  # noqa: F401  (import check; recognizer loads lazily)

    recognizer = _get_recognizer()
    audio = _load_mono_16k(path)
    stream = recognizer.create_stream()
    stream.accept_waveform(16000, audio)
    recognizer.decode_stream(stream)
    text = persian_text.normalize(stream.result.text or "")
    return text


def warm_local(cfg=None):
    """Load the active local recognizer ahead of the first turn (best effort).

    The first local decode in a fresh process spends seconds loading the
    model (ONNX or the tinyasr WASM). Doing it in a background thread at
    startup keeps the first real turn fast. Returns True when ready.
    """
    try:
        model = _active_model(cfg)
        if model is None or not shenava_status(cfg=cfg)["ready"]:
            return False
        if model["runtime"] == "tinyasr":
            _get_rizeh(model)
            return True
        _get_recognizer()
        return True
    except Exception as e:  # noqa: BLE001 - warmup must never crash the server
        LOG.warning("could not pre-load local STT: %s", e)
        return False


def _entry(raw):
    """Normalize one API chain entry (provider/model/base_url/voice)."""
    raw = raw if isinstance(raw, dict) else {}
    return {
        "provider": (raw.get("provider") or "").strip(),
        "model": (raw.get("model") or "").strip(),
        "base_url": (raw.get("base_url") or "").strip(),
    }


def api_candidates(cfg):
    """The API orders to try, in order: the primary entry, then fallbacks.

    The primary entry is always first so a half-filled card still produces a
    clear error instead of silently doing nothing.
    """
    section = cfg.get("stt_api") or {}
    out = [_entry(section)]
    for raw in section.get("fallbacks") or []:
        item = _entry(raw)
        if item["provider"] and item["model"]:
            if item not in out:
                out.append(item)
    return out


def _transcribe_entry(path, cfg, env, entry):
    """Transcribe through one Whisper-compatible API entry."""
    import urllib.error
    import urllib.request

    provider = None
    for p in cfg.get("providers", []):
        if p.get("id") == entry.get("provider"):
            provider = p
            break
    if provider is None:
        raise STTError(
            "برای شنیدن با API ارائه‌دهنده انتخاب نشده است. "
            "در تنظیمات، کارت «شنیدن» را روی API بگذار و یک ارائه‌دهنده انتخاب کن.",
            transient=False,
        )
    if "stt" not in (provider.get("capabilities") or ["chat"]):
        raise STTError(
            "ارائه‌دهندهٔ «%s» قابلیت شنیدن ندارد. یک ارائه‌دهندهٔ دیگر (مثلاً OpenAI یا Groq) انتخاب کن."
            % (provider.get("name") or provider.get("id")),
            transient=False,
        )
    if not entry.get("model"):
        raise STTError(
            "مدل شنیدن خالی است. در تنظیمات، کارت «شنیدن» یک مدل بنویس "
            "(مثلاً whisper-1 برای OpenAI یا gemini-3.5-transcribe برای Gemini).",
            transient=False,
        )
    key_env = provider.get("key_env") or ""
    api_key = env.get(key_env, "") if key_env else ""
    if key_env and not api_key:
        raise STTError(
            "کلید «%s» تنظیم نشده است. از بخش ارائه‌دهنده‌ها کلیدش را ذخیره کن."
            % (provider.get("name") or provider.get("id")),
            transient=False,
        )
    base_url = (entry.get("base_url") or provider.get("base_url", "")).rstrip("/")

    # Google's OpenAI-compatible surface has no /audio/transcriptions (404).
    # Use the native generateContent path instead.
    if google_audio.is_google(provider) and not entry.get("base_url"):
        try:
            text = google_audio.stt_transcribe(
                path, provider, entry["model"], api_key
            )
        except google_audio.GoogleAudioError as e:
            raise STTError("شنیدن با Gemini ممکن نشد: %s" % e)
        return persian_text.normalize(text)

    url = base_url + "/audio/transcriptions"

    boundary = uuid.uuid4().hex
    with open(path, "rb") as f:
        audio_bytes = f.read()
    body = (
        b"--" + boundary.encode() + b"\r\n"
        b'Content-Disposition: form-data; name="file"; filename="audio.wav"\r\n'
        b"Content-Type: audio/wav\r\n\r\n" + audio_bytes + b"\r\n"
        b"--" + boundary.encode() + b"\r\n"
        b'Content-Disposition: form-data; name="model"\r\n\r\n'
        + entry["model"].encode() + b"\r\n"
        b"--" + boundary.encode() + b"--\r\n"
    )
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "multipart/form-data; boundary=%s" % boundary},
        method="POST",
    )
    if api_key:
        req.add_header("Authorization", "Bearer %s" % api_key)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise STTError("خطای API شنیدن: HTTP %s" % e.code)
    except Exception as e:
        raise STTError("خطای اتصال به API شنیدن: %s" % e)
    text = (data.get("text") or "").strip()
    return persian_text.normalize(text)


def transcribe_api(path, cfg, env):
    """Transcribe with the primary API entry (kept for older callers)."""
    return _transcribe_entry(path, cfg, env, api_candidates(cfg)[0])


def _short(error, limit=180):
    """One-line, bounded reason text for a fallback note."""
    text = " ".join(str(error).split())
    return text[:limit] + ("…" if len(text) > limit else "")


def _try_api_chain(path, cfg, env):
    """Try every API entry in order. Returns (text, index) or raises the last.

    Each failure is logged so the settings page's test/status can explain why
    the chain moved on. The last error is re-raised (it is the most recent
    reason every candidate failed).
    """
    candidates = api_candidates(cfg)
    last = None
    for index, entry in enumerate(candidates):
        try:
            text = _transcribe_entry(path, cfg, env, entry)
            if index:
                LOG.info(
                    "listen api: fallback %d (%s/%s) answered",
                    index + 1,
                    entry["provider"],
                    entry["model"],
                )
            return text, index
        except Exception as e:  # noqa: BLE001 - try the next candidate
            last = e
            LOG.warning(
                "listen api: candidate %d failed (%s/%s): %s",
                index + 1,
                entry.get("provider"),
                entry.get("model"),
                _short(e),
            )
    raise last or STTError("هیچ مدل API برای شنیدن تنظیم نشده است.", transient=False)


def transcribe(path, cfg, env):
    """Transcribe a wav file using the configured listening stage.

    An explicit "api" stage never falls back to local: silently using a
    local model the user did not ask for was why the app kept demanding a
    download. The error says exactly what is missing instead.

    "auto" tries the whole API chain (primary, then the settings page's
    fallbacks), then Shenava, and returns a note saying which one ran and why
    the API did not. Returns (text, engine, note).
    """
    stage = cfg.get("stages", {}).get("listen", "local")
    if stage == "api":
        # API mode means exactly the configured endpoint. Ordering several
        # entries is an «خودکار» concept; hiding the chain there keeps what the
        # settings page shows and what runs in step.
        return transcribe_api(path, cfg, env), "api", "با API شنیده شد."
    if stage == "auto":
        local_ready = shenava_status()["ready"]
        if local_ready and _api_in_cooldown():
            # A recent transient API failure: do not pay it again on every
            # turn. Local Shenava still answers.
            left = int(max(0, _api_down_until - time.time())) or 1
            LOG.info("listen auto: API in cooldown (%ss left); using Shenava", left)
            return (
                transcribe_local(path, cfg),
                "local",
                "با Shenava لوکال شنیده شد (API اخیراً خطا داد؛ %d ثانیه صرف‌نظر شد.)"
                % left,
            )
        try:
            text, index = _try_api_chain(path, cfg, env)
            clear_api_cooldown()
            note = "با API شنیده شد." if index == 0 else "با API جایگزین شنیده شد (%d)." % (index + 1)
            return text, "api", note
        except Exception as e:
            reason = _short(e)
            if getattr(e, "transient", True):
                _note_api_failure()
            if not local_ready:
                raise STTError(
                    "حالت خودکار: هیچ‌کدام از مدل‌های API جواب نداد (%s) و مدل Shenava هم نصب نیست. "
                    "یکی از این دو را درست کن." % reason
                )
            LOG.warning("listen auto: all API candidates failed (%s); using Shenava", reason)
            return (
                transcribe_local(path, cfg),
                "local",
                "با Shenava لوکال شنیده شد (API: %s)" % reason,
            )
    return transcribe_local(path, cfg), "local", "با Shenava لوکال شنیده شد."
