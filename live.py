"""Realtime (WebSocket) live-conversation bridge.

The browser talks to this app over one WebSocket (``/ws/live``); this module
talks to the provider over a second WebSocket and translates between the two
protocols:

    browser  <--normalized JSON-->  live.LiveSession  <--provider JSON-->  API

Only API providers are supported here: there is no local model in the live
path. Two provider families are implemented:

  * openai : OpenAI Realtime (``/v1/realtime``), PCM16 24 kHz both ways.
  * gemini : Gemini Live (``BidiGenerateContent``), PCM16 16 kHz in / 24 kHz out.

The normalised messages the browser sees are:

    {"type": "ready", "provider": ..., "input_rate": ..., "output_rate": ...}
    {"type": "user_text", "text": ...}
    {"type": "assistant_text", "text": ..., "delta": true}
    {"type": "audio", "data": "<base64 pcm16>", "sample_rate": 24000}
    {"type": "turn_end"}
    {"type": "interrupted"}
    {"type": "speech_started"} / {"type": "speech_stopped"}
    {"type": "error", "message": ...}

The browser sends:

    {"type": "audio", "data": "<base64 pcm16>"}
    {"type": "text", "text": ...}
    {"type": "interrupt"}
    {"type": "stop"}

Keys never leave the server: the provider WebSocket is opened here.
"""

import asyncio
import base64
import json
import logging
import threading

LOG = logging.getLogger("voice.live")

OPENAI_WS = "wss://api.openai.com/v1/realtime"
GEMINI_WS = (
    "wss://generativelanguage.googleapis.com/ws/"
    "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
)

DEFAULT_MODELS = {
    "openai": [
        "gpt-realtime",
        "gpt-4o-realtime-preview",
        "gpt-4o-mini-realtime-preview",
    ],
    "gemini": [
        "gemini-3.1-flash-live-preview",
        "gemini-2.5-flash-native-audio-preview-09-2025",
    ],
}

DEFAULT_VOICES = {
    "openai": ["alloy", "echo", "fable", "onyx", "nova", "shimmer"],
    "gemini": ["Kore", "Puck", "Charon", "Aoede", "Fenrir", "Leda", "Orus", "Zephyr"],
}

INPUT_RATE = {"openai": 24000, "gemini": 16000}
OUTPUT_RATE = {"openai": 24000, "gemini": 24000}


def provider_kind(provider):
    """Return "openai", "gemini", or None for a provider entry."""
    base = ((provider or {}).get("base_url") or "").lower()
    name = ((provider or {}).get("name") or "").lower()
    pid = ((provider or {}).get("id") or "").lower()
    if "generativelanguage.googleapis.com" in base or "googleapis.com" in base:
        return "gemini"
    if "api.openai.com" in base:
        return "openai"
    if "gemini" in name or "gemini" in pid:
        return "gemini"
    if "openai" in name or "openai" in pid:
        return "openai"
    return None


def default_model(kind):
    return DEFAULT_MODELS.get(kind, [""])[0]


def default_voice(kind):
    return DEFAULT_VOICES.get(kind, [""])[0]


def supports(provider):
    return provider_kind(provider) is not None


def _short(text, limit=200):
    text = str(text or "").replace("\n", " ").strip()
    return text[:limit] + ("…" if len(text) > limit else "")


def build_connection(provider, live_cfg, key, system_prompt=""):
    """Return {uri, headers, setup, input_rate, output_rate, model, voice}."""
    kind = provider_kind(provider)
    if kind is None:
        raise ValueError("این ارائه‌دهنده مکالمهٔ لایو ندارد.")
    live_cfg = live_cfg or {}
    model = (live_cfg.get("model") or "").strip() or default_model(kind)
    voice = (live_cfg.get("voice") or "").strip() or default_voice(kind)
    instructions = (live_cfg.get("instructions") or "").strip() or system_prompt or ""

    if kind == "openai":
        uri = "%s?model=%s" % (OPENAI_WS, model)
        headers = {
            "Authorization": "Bearer %s" % key,
            "OpenAI-Beta": "realtime=v1",
        }
        session = {
            "modalities": ["audio", "text"],
            "instructions": instructions,
            "voice": voice,
            "input_audio_format": "pcm16",
            "output_audio_format": "pcm16",
            "input_audio_transcription": {"model": "whisper-1"},
            "turn_detection": {
                "type": "server_vad",
                "threshold": 0.5,
                "prefix_padding_ms": 300,
                "silence_duration_ms": int(live_cfg.get("vad_silence_ms") or 500),
            },
        }
        setup = [{"type": "session.update", "session": session}]
        return {
            "kind": kind,
            "uri": uri,
            "headers": headers,
            "setup": setup,
            "input_rate": INPUT_RATE[kind],
            "output_rate": OUTPUT_RATE[kind],
            "model": model,
            "voice": voice,
        }

    # Gemini Live
    gemini_model = model if model.startswith("models/") else "models/" + model
    uri = "%s?key=%s" % (GEMINI_WS, key)
    setup_cfg = {
        "model": gemini_model,
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}
            },
        },
        "inputAudioTranscription": {},
        "outputAudioTranscription": {},
    }
    if instructions:
        setup_cfg["systemInstruction"] = {"parts": [{"text": instructions}]}
    return {
        "kind": kind,
        "uri": uri,
        "headers": {},
        "setup": [{"setup": setup_cfg}],
        "input_rate": INPUT_RATE[kind],
        "output_rate": OUTPUT_RATE[kind],
        "model": model,
        "voice": voice,
    }


def encode_audio(kind, data_b64):
    """Translate one browser audio chunk into a provider frame."""
    if not data_b64:
        return None
    if kind == "openai":
        return {"type": "input_audio_buffer.append", "audio": data_b64}
    if kind == "gemini":
        # A single (non-list) object: the proto field "audio" is not repeating.
        return {
            "realtimeInput": {
                "audio": {
                    "mimeType": "audio/pcm;rate=%d" % INPUT_RATE[kind],
                    "data": data_b64,
                }
            }
        }
    return None


def text_frames(kind, text):
    """Translate a typed message into provider frames."""
    text = (text or "").strip()
    if not text:
        return []
    if kind == "openai":
        return [
            {
                "type": "conversation.item.create",
                "item": {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": text}],
                },
            },
            {"type": "response.create"},
        ]
    if kind == "gemini":
        return [
            {
                "clientContent": {
                    "turns": [{"role": "user", "parts": [{"text": text}]}],
                    "turnComplete": True,
                }
            }
        ]
    return []


def interrupt_frame(kind):
    if kind == "openai":
        return {"type": "response.cancel"}
    if kind == "gemini":
        return {"realtimeInput": {"activityStart": {}}}
    return None


def normalize_event(kind, msg):
    """Translate one provider message into a list of normalised events."""
    if not isinstance(msg, dict):
        return []
    if kind == "openai":
        return _normalize_openai(msg)
    if kind == "gemini":
        return _normalize_gemini(msg)
    return []


def _normalize_openai(msg):
    event = msg.get("type")
    out = []
    if event in ("response.audio.delta", "response.output_audio.delta"):
        delta = msg.get("delta")
        if delta:
            out.append({"type": "audio", "data": delta, "sample_rate": OUTPUT_RATE["openai"]})
    elif event in (
        "response.audio_transcript.delta",
        "response.output_audio_transcript.delta",
    ):
        delta = msg.get("delta")
        if delta:
            out.append({"type": "assistant_text", "text": delta, "delta": True})
    elif event == "conversation.item.input_audio_transcription.completed":
        text = msg.get("transcript")
        if text:
            out.append({"type": "user_text", "text": text})
    elif event == "input_audio_buffer.speech_started":
        out.append({"type": "speech_started"})
    elif event == "input_audio_buffer.speech_stopped":
        out.append({"type": "speech_stopped"})
    elif event == "response.done":
        out.append({"type": "turn_end"})
    elif event == "error":
        err = msg.get("error") or {}
        out.append(
            {
                "type": "error",
                "message": _short(err.get("message") or err or "خطای ارائه‌دهنده"),
            }
        )
    return out


def _normalize_gemini(msg):
    out = []
    if "setupComplete" in msg:
        out.append({"type": "ready"})
    server = msg.get("serverContent") or {}
    if server.get("interrupted"):
        out.append({"type": "interrupted"})
    turn = server.get("modelTurn") or {}
    for part in turn.get("parts") or []:
        if part.get("thought"):
            # Native-audio models narrate their reasoning; never show it.
            continue
        inline = part.get("inlineData") or {}
        data = inline.get("data")
        if data:
            out.append(
                {"type": "audio", "data": data, "sample_rate": OUTPUT_RATE["gemini"]}
            )
        text = part.get("text")
        if text:
            out.append({"type": "assistant_text", "text": text, "delta": True})
    user = server.get("inputTranscription") or {}
    if user.get("text"):
        out.append({"type": "user_text", "text": user["text"]})
    assistant = server.get("outputTranscription") or {}
    if assistant.get("text"):
        out.append(
            {"type": "assistant_text", "text": assistant["text"], "delta": True}
        )
    if server.get("turnComplete"):
        out.append({"type": "turn_end"})
    err = msg.get("error") or {}
    if err:
        out.append(
            {
                "type": "error",
                "message": _short(err.get("message") or err or "خطای ارائه‌دهنده"),
            }
        )
    return out


def probe(provider, live_cfg, key, timeout=20):
    """Connect, complete setup and ask one short turn, synchronously.

    Used by the settings page's «تست» button so the user can prove that the
    key, the model and the voice actually work before starting a call. It makes
    one tiny request (a single greeting), so it costs a few tokens/seconds.

    Returns a plain dict the browser can display:
        {ok, kind, model, voice, ready_ms, turn_ms, text, audio_bytes, detail}
    """
    import time as _time

    result = {
        "ok": False,
        "kind": "",
        "model": "",
        "voice": "",
        "ready_ms": None,
        "turn_ms": None,
        "text": "",
        "audio_bytes": 0,
        "detail": "",
    }
    try:
        info = build_connection(provider, live_cfg, key)
    except Exception as e:  # noqa: BLE001 - reported to the browser
        result["detail"] = _short(e)
        return result
    result.update(
        {"kind": info["kind"], "model": info["model"], "voice": info["voice"]}
    )

    try:
        from websockets.sync.client import connect
    except Exception as e:  # noqa: BLE001 - optional dependency
        result["detail"] = "کتابخانهٔ websockets نصب نیست: %s" % _short(e)
        return result

    started = _time.time()
    try:
        with connect(
            info["uri"],
            additional_headers=info["headers"] or None,
            max_size=None,
            open_timeout=timeout,
            close_timeout=3,
        ) as conn:
            for frame in info["setup"]:
                conn.send(json.dumps(frame))

            # 1) Wait until the provider confirms the session is ready.
            ready = False
            deadline = _time.time() + timeout
            while _time.time() < deadline:
                raw = conn.recv(timeout=max(1, deadline - _time.time()))
                try:
                    msg = json.loads(raw)
                except (TypeError, ValueError):
                    continue
                if info["kind"] == "gemini":
                    if "setupComplete" in msg:
                        ready = True
                        break
                elif msg.get("type") in ("session.created", "session.updated"):
                    ready = True
                    break
                err = msg.get("error")
                if err:
                    result["detail"] = _short(
                        err.get("message") if isinstance(err, dict) else err
                    )
                    return result
            if not ready:
                result["detail"] = "ارائه‌دهنده آماده‌سازی را تأیید نکرد."
                return result
            result["ready_ms"] = int((_time.time() - started) * 1000)

            # 2) One tiny turn, to prove that the model really answers.
            turn_started = _time.time()
            for frame in text_frames(info["kind"], "سلام، فقط بگو آماده‌ام."):
                conn.send(json.dumps(frame))
            turn_deadline = _time.time() + timeout
            while _time.time() < turn_deadline:
                try:
                    raw = conn.recv(timeout=max(1, turn_deadline - _time.time()))
                except Exception:  # noqa: BLE001 - timeout / closed
                    break
                try:
                    msg = json.loads(raw)
                except (TypeError, ValueError):
                    continue
                events = normalize_event(info["kind"], msg)
                for ev in events:
                    if ev["type"] == "audio" and ev.get("data"):
                        try:
                            result["audio_bytes"] += len(base64.b64decode(ev["data"]))
                        except Exception:  # noqa: BLE001 - bad base64
                            pass
                    elif ev["type"] == "assistant_text":
                        result["text"] += ev.get("text", "")
                    elif ev["type"] == "error":
                        result["detail"] = ev.get("message", "")
                        return result
                if any(ev["type"] == "turn_end" for ev in events):
                    result["turn_ms"] = int((_time.time() - turn_started) * 1000)
                    break

            result["ok"] = bool(result["audio_bytes"] or result["text"].strip())
            if not result["ok"] and not result["detail"]:
                result["detail"] = "پاسخی از مدل نرسید (نه صدا، نه متن)."
            return result
    except Exception as e:  # noqa: BLE001 - reported to the browser
        result["detail"] = _short(e)
        return result


class LiveSession:
    """One live call: client WebSocket in, provider WebSocket out."""

    def __init__(self, client_ws, provider, live_cfg, key, system_prompt=""):
        self.client = client_ws
        self.provider = provider
        self.cfg = live_cfg or {}
        self.key = key
        self.system_prompt = system_prompt
        self.loop = None
        self.queue = None
        self.thread = None
        self.ready_sent = False

    # -- lifecycle ---------------------------------------------------------
    def start(self):
        self.thread = threading.Thread(target=self._thread, daemon=True)
        self.thread.start()
        return self.thread

    def _thread(self):
        try:
            asyncio.run(self._main())
        except Exception as e:  # noqa: BLE001 - reported to the browser
            message = self._scrub(e)
            LOG.warning("live session ended: %s", message)
            self._send({"type": "error", "message": message})

    def _scrub(self, value):
        """Never let the provider key reach logs or the browser."""
        text = _short(value)
        if self.key:
            text = text.replace(self.key, "***")
        return text

    def push(self, raw):
        if self.loop is None or self.queue is None:
            return
        try:
            self.loop.call_soon_threadsafe(self.queue.put_nowait, raw)
        except RuntimeError:
            pass

    def stop(self):
        self.push(None)

    # -- asyncio side ------------------------------------------------------
    async def _main(self):
        from websockets.asyncio.client import connect

        info = build_connection(
            self.provider, self.cfg, self.key, self.system_prompt
        )
        self.loop = asyncio.get_running_loop()
        self.queue = asyncio.Queue()
        async with connect(
            info["uri"],
            additional_headers=info["headers"] or None,
            max_size=None,
            open_timeout=20,
            ping_interval=20,
        ) as conn:
            for frame in info["setup"]:
                await conn.send(json.dumps(frame))
            sender = asyncio.create_task(self._sender(conn, info))
            receiver = asyncio.create_task(self._receiver(conn, info))
            done, pending = await asyncio.wait(
                {sender, receiver}, return_when=asyncio.FIRST_COMPLETED
            )
            for task in pending:
                task.cancel()
            for task in done:
                exc = task.exception()
                if exc:
                    raise exc

    async def _sender(self, conn, info):
        while True:
            raw = await self.queue.get()
            if raw is None:
                break
            try:
                msg = json.loads(raw)
            except (TypeError, ValueError):
                continue
            kind = info["kind"]
            msg_type = msg.get("type")
            frames = []
            if msg_type == "audio":
                frame = encode_audio(kind, msg.get("data"))
                if frame:
                    frames.append(frame)
            elif msg_type == "text":
                frames.extend(text_frames(kind, msg.get("text")))
            elif msg_type == "interrupt":
                frame = interrupt_frame(kind)
                if frame:
                    frames.append(frame)
            for frame in frames:
                await conn.send(json.dumps(frame))

    async def _receiver(self, conn, info):
        async for raw in conn:
            try:
                msg = json.loads(raw)
            except (TypeError, ValueError):
                continue
            if not self.ready_sent:
                self.ready_sent = True
                self._send(
                    {
                        "type": "ready",
                        "provider": info["kind"],
                        "model": info["model"],
                        "voice": info["voice"],
                        "input_rate": info["input_rate"],
                        "output_rate": info["output_rate"],
                    }
                )
            for event in normalize_event(info["kind"], msg):
                if event["type"] == "ready":
                    continue  # already announced above, exactly once
                self._send(event)

    def _send(self, event):
        try:
            self.client.send(json.dumps(event, ensure_ascii=False))
        except Exception:  # noqa: BLE001 - client already gone
            pass
