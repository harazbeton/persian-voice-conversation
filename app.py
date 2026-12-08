"""Voice conversation web app (v1) — Flask server.

Runs on the user's own Windows PC (localhost:5000). One conversation turn:
browser records 16 kHz mono wav -> STT (local Shenava or API) -> brain
(gateway with automatic fallback on quota exhaustion) -> TTS (Ava, then
Piper) -> the browser plays the answer.

Secrets live in .env only. The server never prints a key and never puts
one in a response; the UI only sees masked values.
"""

import json
import logging
import os
import re
import shutil
import threading
import time
import uuid

from flask import (
    Flask,
    Response,
    jsonify,
    render_template,
    request,
    send_from_directory,
    stream_with_context,
)

import audio as audio_mod
import brain
import config_store
import google_audio
import known_models
import live
import measure
import model_catalog
import model_installer
import persian_text
import readiness
import stt
import tts
import tts_cache
from flask_sock import Sock

logging.basicConfig(level=logging.INFO)
LOG = logging.getLogger("voice.app")

app = Flask(__name__)
sock = Sock(app)
config_store.ensure_dirs()

# Create .env from the example on first run (keys stay empty).
if not os.path.exists(config_store.ENV_PATH):
    example = os.path.join(config_store.BASE_DIR, ".env.example")
    if os.path.exists(example):
        with open(example, "r", encoding="utf-8") as f:
            content = f.read()
        with open(config_store.ENV_PATH, "w", encoding="utf-8") as f:
            f.write(content)

CFG = config_store.load_config()
HISTORY_PATH = os.path.join(config_store.DATA_DIR, "history.jsonl")
LAST_RUN_PATH = os.path.join(config_store.DATA_DIR, "last_run.json")
_MODELS_CACHE = {}


def _load_history():
    if not os.path.exists(HISTORY_PATH):
        return []
    out = []
    try:
        with open(HISTORY_PATH, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    out.append(json.loads(line))
    except Exception:
        return []
    return out


def _save_turn(user_text, reply, model_used):
    os.makedirs(config_store.DATA_DIR, exist_ok=True)
    entry = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
             "user": user_text, "assistant": reply,
             "model": model_used}
    try:
        with open(HISTORY_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        LOG.exception("could not append history")


def _save_last_run(info):
    os.makedirs(config_store.DATA_DIR, exist_ok=True)
    try:
        with open(LAST_RUN_PATH, "w", encoding="utf-8") as f:
            json.dump(info, f, ensure_ascii=False, indent=2)
    except Exception:
        LOG.exception("could not write last run")


def _filter_model_ids(ids, mode, google=False):
    """Filter and rank model IDs for a given stage.

    Google audio models are ranked so a stable release beats a preview of a
    newer version, and a newer stable release beats an older one.
    """
    if google:
        return _filter_google_audio_ids(ids, mode)
    # Non-Google: drop the google family, then keep stage-appropriate names.
    ids = [m for m in ids if not m.startswith("gemini-")]
    if mode == "stt":
        return [m for m in ids if "transcribe" in m or "whisper" in m]
    if mode == "tts":
        return [m for m in ids if "tts" in m]
    return ids


def _google_version(model_id):
    """Extract the numeric version (e.g. 3.8) from a Gemini model id."""
    match = re.search(r"gemini-(\d+(?:\.\d+)?)", model_id)
    return float(match.group(1)) if match else 0.0


def _filter_google_audio_ids(ids, mode):
    """Keep Google audio models, stable first, newest version next."""
    if mode == "stt":
        return [m for m in ids if "transcribe" in m]
    if mode == "tts":
        tts = [m for m in ids if "tts" in m]

        def sort_key(model_id):
            preview = 1 if "preview" in model_id else 0
            return (preview, -_google_version(model_id), len(model_id))

        return sorted(tts, key=sort_key)
    return ids


def _short(e):
    return str(e)[:120]


def _sse(event, payload):
    """One Server-Sent Event frame."""
    return "event: %s\ndata: %s\n\n" % (
        event,
        json.dumps(payload, ensure_ascii=False),
    )


def backchannel_stream(source, backchannel_cfg):
    """Wrap ``brain.chat_stream`` with periodic backchannel events.

    While the model is thinking (before its first token), yield
    ``{"type": "backchannel", "text": ...}`` events every
    ``interval_ms`` milliseconds (after an initial ``delay_ms``
    delay), then the original source events.
    """
    import queue as _queue

    if not (backchannel_cfg or {}).get("enabled", False):
        yield from source
        return

    delay_ms = int(backchannel_cfg.get("delay_ms", 1500))
    interval_ms = int(backchannel_cfg.get("interval_ms", 2500))
    filler = (backchannel_cfg or {}).get("text", "در حال فکر کردن…")

    events = _queue.Queue()
    done = threading.Event()

    def _pump():
        try:
            for ev in source:
                events.put(ev)
        finally:
            events.put({"type": "__done__"})
            done.set()

    threading.Thread(target=_pump, daemon=True).start()

    first = True
    while True:
        try:
            item = events.get(timeout=(delay_ms if first else interval_ms) / 1000.0)
        except _queue.Empty:
            if done.is_set() and events.empty():
                break
            yield {"type": "backchannel", "text": filler}
            if first:  # After the first filler, switch to interval timing.
                first = False
            continue

        if item.get("type") == "__done__":
            break

        if first and item.get("type") == "delta":
            first = False

        yield item

    while not events.empty():
        yield events.get_nowait()


def _settings_errors(cfg, data):
    """Validate the shape of a settings save (not key availability)."""
    errors = []
    stages = (data.get("stages") if "stages" in data else cfg.get("stages")) or {}
    for name, label in (("listen", "شنیدن"), ("brain", "مغز"), ("speak", "گفتن")):
        mode = stages.get(name, "local")
        allowed = ("local", "api", "auto", "tinyava") if name in ("listen", "speak") else ("local", "api")
        if mode not in allowed:
            errors.append("حالت %s نامعتبر است." % label)

    def check_api(api_key, capability, label):
        api_cfg = (data.get(api_key) if api_key in data else cfg.get(api_key)) or {}
        mode = stages.get("listen" if api_key == "stt_api" else "speak", "local")
        if mode != "api":
            return
        provider = None
        for p in cfg.get("providers", []):
            if p.get("id") == api_cfg.get("provider"):
                provider = p
                break
        if provider is None:
            errors.append("%s: ارائه‌دهنده انتخاب نشده است." % label)
            return
        if capability not in (provider.get("capabilities") or ["chat"]):
            errors.append(
                "%s: ارائه‌دهندهٔ «%s» قابلیت لازم را ندارد."
                % (label, provider.get("name") or provider.get("id"))
            )
        if not (api_cfg.get("model") or "").strip():
            errors.append("%s: مدل خالی است." % label)

    check_api("stt_api", "stt", "شنیدن")
    check_api("tts_api", "tts", "گفتن")

    live_cfg = (data.get("live") if "live" in data else cfg.get("live")) or {}
    if not isinstance(live_cfg, dict):
        errors.append("تنظیمات مکالمهٔ لایو معتبر نیست.")
    else:
        pid = (live_cfg.get("provider") or "").strip()
        if pid:
            provider = None
            for p in cfg.get("providers", []):
                if p.get("id") == pid:
                    provider = p
                    break
            if provider is None:
                errors.append("ارائه‌دهندهٔ مکالمهٔ لایو پیدا نشد.")
            elif "live" not in (provider.get("capabilities") or []):
                errors.append(
                    "ارائه‌دهندهٔ «%s» مکالمهٔ لایو ندارد."
                    % (provider.get("name") or provider.get("id"))
                )
            elif not live.supports(provider):
                errors.append(
                    "ارائه‌دهندهٔ «%s» با پروتکل مکالمهٔ لایو سازگار نیست."
                    % (provider.get("name") or provider.get("id"))
                )
    return errors


def _find_provider(pid):
    for p in CFG.get("providers", []):
        if p.get("id") == pid:
            return p
    return None


def _live_provider():
    """The provider chosen for live calls, or the first live-capable one."""
    live_cfg = CFG.get("live") or {}
    pid = (live_cfg.get("provider") or "").strip()
    if pid:
        provider = _find_provider(pid)
        if provider and "live" in (provider.get("capabilities") or []) and live.supports(provider):
            return provider
    for provider in CFG.get("providers", []):
        if "live" in (provider.get("capabilities") or []) and live.supports(provider):
            return provider
    return None


def _live_key(provider):
    env = config_store.load_env()
    name = ((provider or {}).get("key_env") or "").strip()
    return env.get(name, "") if name else ""


def _provider_models(provider, key):
    """List model ids from an OpenAI-compatible ``/models`` endpoint."""
    import urllib.request

    base = (provider.get("base_url") or "").rstrip("/")
    req = urllib.request.Request(
        base + "/models",
        headers={"Authorization": "Bearer %s" % key},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return [m.get("id") for m in data.get("data", []) if m.get("id")]


def _known_free_models():
    return [
        {"id": model_id, "modality": modality, "note": note}
        for model_id, modality, note in known_models.FREE_MODELS_2026_12_02
    ]


def _safe_readiness():
    try:
        status = dict(model_installer.get_status() or {})
        try:
            import tinyava_engine

            status["tinyava"] = {
                "state": "ready" if tinyava_engine.installed() else "missing",
                "detail": "",
            }
        except Exception:
            status.setdefault("tinyava", {"state": "missing", "detail": ""})
        return readiness.compute(CFG, config_store.load_env(), status)
    except Exception:
        LOG.exception("readiness failed")
        return _readiness()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/settings")
def settings():
    return render_template("settings.html")


@app.route("/api/models", methods=["GET"])
def api_models():
    return jsonify(model_catalog.describe(CFG))


@app.route("/api/providers", methods=["GET"])
def api_providers():
    return jsonify({"providers": CFG.get("providers", [])})


@app.route("/api/providers", methods=["POST"])
def api_add_provider():
    global CFG
    data = request.get_json(force=True, silent=True) or {}
    name = (data.get("name") or data.get("id") or "").strip()
    if not name:
        return jsonify({"error": "نام ارائه‌دهنده خالی است."}), 400

    base = (data.get("base_url") or "").strip().rstrip("/")
    ptype = (data.get("type") or "api").strip() or "api"
    caps = [
        c for c in (data.get("capabilities") or []) if c in config_store.CAPABILITIES
    ]

    pid = (data.get("id") or "").strip()
    if not pid:
        pid = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    pid = pid or uuid.uuid4().hex[:8]
    if _find_provider(pid) is not None:
        return jsonify({"error": "ارائه‌دهنده قبلاً وجود دارد."}), 400

    provider = {
        "id": pid,
        "name": name,
        "type": ptype,
        "base_url": base,
        "key_env": (data.get("key_env") or "").strip(),
        "capabilities": caps,
        "note": (data.get("note") or "").strip(),
    }
    config_store.normalize_base_url(provider)
    if not provider["capabilities"]:
        provider["capabilities"] = config_store._infer_capabilities(provider)
    if ptype != "local":
        if not config_store.env_name_is_valid(provider["key_env"]):
            provider["key_env"] = config_store.suggest_env_name(provider)

    key = (data.get("key") or "").strip()
    if key and provider["key_env"]:
        config_store.save_env_value(provider["key_env"], key)
        os.environ[provider["key_env"]] = key

    CFG.setdefault("providers", []).append(provider)
    config_store.save_config(CFG)
    _MODELS_CACHE.clear()
    return jsonify({"ok": True, "provider": provider})


@app.route("/api/providers", methods=["DELETE"])
def api_remove_provider():
    global CFG
    pid = request.args.get("id", "").strip()
    CFG["providers"] = [p for p in CFG.get("providers", []) if p.get("id") != pid]
    config_store.save_config(CFG)
    _MODELS_CACHE.clear()
    return jsonify({"ok": True})


@app.route("/api/providers/<pid>/models", methods=["GET"])
def api_provider_models(pid):
    provider = _find_provider(pid)
    if provider is None:
        return jsonify({"ok": False, "error": "ارائه‌دهنده پیدا نشد."}), 404
    capability = request.args.get("capability", "chat")
    env = config_store.load_env()
    key = ""
    if provider.get("type") != "local":
        key = brain._resolve_key(provider, env) or ""
        if not key:
            return jsonify({"ok": False, "error": "کلید تنظیم نشده است."}), 200
    google = google_audio.is_google(provider)
    try:
        if google:
            ids = google_audio.list_models(provider, key)
        else:
            ids = _provider_models(provider, key)
    except Exception as e:
        return jsonify({"ok": False, "error": _short(e)}), 200
    return jsonify({"ok": True, "models": _filter_model_ids(ids, capability, google=google)})


@app.route("/api/providers/<pid>/test", methods=["POST"])
def api_test_provider(pid):
    provider = _find_provider(pid)
    if provider is None:
        return jsonify({"ok": False, "error": "ارائه‌دهنده پیدا نشد."}), 404
    env = config_store.load_env()
    key = ""
    if provider.get("type") != "local":
        key = brain._resolve_key(provider, env) or ""
        if not key:
            return jsonify({"ok": False, "error": "کلید تنظیم نشده است."}), 200
    google = google_audio.is_google(provider)
    try:
        if google:
            ids = google_audio.list_models(provider, key)
        else:
            ids = _provider_models(provider, key)
    except Exception as e:
        return jsonify({"ok": False, "error": _short(e)}), 200
    return jsonify({"ok": True, "detail": "اتصال برقرار است (%d مدل)." % len(ids)})


@app.route("/api/tokens", methods=["POST"])
def api_save_token():
    global CFG
    data = request.get_json(force=True, silent=True) or {}
    provider = _find_provider((data.get("provider") or "").strip())
    if provider is None:
        return jsonify({"error": "ارائه‌دهنده پیدا نشد."}), 404
    key = (data.get("key") or "").strip()
    if not key:
        return jsonify({"error": "کلید خالی است."}), 400
    name = (provider.get("key_env") or "").strip()
    if not config_store.env_name_is_valid(name):
        name = config_store.suggest_env_name(provider)
        provider["key_env"] = name
        config_store.save_config(CFG)
    config_store.save_env_value(name, key)
    os.environ[name] = key
    return jsonify({"ok": True, "key_status": _key_status()})


@app.route("/api/tokens/<pid>", methods=["DELETE"])
def api_delete_token(pid):
    provider = _find_provider(pid)
    if provider is None:
        return jsonify({"error": "ارائه‌دهنده پیدا نشد."}), 404
    name = (provider.get("key_env") or "").strip()
    if name:
        config_store.delete_env_value(name)
        os.environ.pop(name, None)
    return jsonify({"ok": True, "key_status": _key_status()})


@app.route("/api/models", methods=["POST"])
def api_add_model():
    global CFG
    data = request.get_json(force=True, silent=True) or {}
    mid = (data.get("id") or "").strip()
    pid = (data.get("provider") or "").strip()
    if not mid:
        return jsonify({"error": "شناسهٔ مدل خالی است."}), 400
    if _find_provider(pid) is None:
        return jsonify({"error": "ارائه‌دهنده پیدا نشد."}), 404
    if any(m.get("id") == mid for m in CFG.get("models", [])):
        return jsonify({"error": "این مدل قبلاً اضافه شده است."}), 400
    CFG.setdefault("models", []).append(
        {"id": mid, "provider": pid, "label": (data.get("label") or mid).strip()}
    )
    config_store.save_config(CFG)
    _MODELS_CACHE.clear()
    return jsonify({"ok": True, "models": CFG["models"]})


@app.route("/api/models/<path:mid>", methods=["DELETE"])
def api_delete_model(mid):
    global CFG
    models = CFG.get("models", [])
    kept = [m for m in models if m.get("id") != mid]
    if len(kept) == len(models):
        return jsonify({"error": "مدل پیدا نشد."}), 404
    CFG["models"] = kept
    CFG["fallback_chain"] = [m for m in CFG.get("fallback_chain", []) if m != mid]
    if CFG.get("active_model") == mid:
        CFG["active_model"] = kept[0]["id"] if kept else ""
    config_store.save_config(CFG)
    _MODELS_CACHE.clear()
    return jsonify({"ok": True, "models": kept})


@app.route("/api/models/install/status", methods=["GET"])
def api_install_status():
    model_installer.refresh_status_from_disk()
    return jsonify(model_installer.get_status())


@app.route("/api/gateway/log", methods=["GET"])
def api_gateway_log():
    return jsonify(_read_gateway_log())


@app.route("/api/test/brain", methods=["POST"])
def api_test_brain():
    """One short chat turn, used by the «تست مغز» button."""
    env = config_store.load_env()
    started = time.time()
    box = {}

    def _call():
        try:
            box["result"] = brain.chat(
                "سلام! در یک جملهٔ کوتاه بگو آماده‌ای.", CFG, env, history=[]
            )
        except Exception as e:  # noqa: BLE001 - reported to the UI
            box["error"] = e

    worker = threading.Thread(target=_call, daemon=True)
    worker.start()
    worker.join(45)
    if worker.is_alive():
        return jsonify({"ok": False, "error": "مدل در ۴۵ ثانیه پاسخ نداد."}), 200
    if "error" in box:
        err = box["error"]
        message = getattr(err, "message", None) or _short(err)
        return jsonify({"ok": False, "error": message}), 200
    result = box.get("result") or {}
    reply = (result.get("reply") or "").strip()
    if not reply:
        return jsonify({"ok": False, "error": "پاسخ خالی از مدل آمد."}), 200
    return jsonify(
        {
            "ok": True,
            "reply": reply,
            "model_used": result.get("model_used", ""),
            "seconds": round(time.time() - started, 2),
        }
    )


@sock.route("/ws/live")
def ws_live(ws):
    """Realtime live call: browser <-> here <-> provider WebSocket."""
    live_cfg = CFG.get("live") or {}
    if not live_cfg.get("enabled"):
        ws.send(
            json.dumps(
                {
                    "type": "error",
                    "message": "مکالمهٔ لایو در تنظیمات فعال نیست؛ از بخش «مکالمهٔ لایو» روشنش کن.",
                },
                ensure_ascii=False,
            )
        )
        return
    provider = _live_provider()
    if provider is None:
        ws.send(
            json.dumps(
                {
                    "type": "error",
                    "message": "هیچ ارائه‌دهنده‌ای برای مکالمهٔ لایو فعال نیست؛ از تنظیمات یکی را انتخاب کن.",
                },
                ensure_ascii=False,
            )
        )
        return
    key = _live_key(provider)
    if not key:
        ws.send(
            json.dumps(
                {
                    "type": "error",
                    "message": "کلید ارائه‌دهندهٔ «%s» تنظیم نشده است."
                    % (provider.get("name") or provider.get("id")),
                },
                ensure_ascii=False,
            )
        )
        return
    session = live.LiveSession(
        ws, provider, live_cfg, key, CFG.get("system_prompt", "")
    )
    session.start()
    try:
        while True:
            raw = ws.receive()
            if raw is None:
                break
            session.push(raw)
    except Exception:  # noqa: BLE001 - the client hung up
        pass
    finally:
        session.stop()


@app.route("/api/live/test", methods=["POST"])
def api_live_test():
    """Prove that the chosen live provider, key, model and voice work.

    Body may carry {"live": {...}} to test unsaved settings; otherwise the
    saved live block is used. One short greeting is sent upstream.
    """
    data = request.get_json(force=True, silent=True) or {}
    live_cfg = data.get("live") if isinstance(data.get("live"), dict) else None
    live_cfg = live_cfg or CFG.get("live") or {}

    provider = None
    pid = (live_cfg.get("provider") or "").strip()
    if pid:
        provider = _find_provider(pid)
    if provider is None:
        provider = _live_provider()
    if provider is None:
        return jsonify(
            {
                "ok": False,
                "detail": "هیچ ارائه‌دهندهٔ مکالمهٔ لایو پیدا نشد؛ اول یکی را اضافه یا انتخاب کن.",
            }
        )
    if not live.supports(provider):
        return jsonify(
            {
                "ok": False,
                "detail": "ارائه‌دهندهٔ «%s» با پروتکل مکالمهٔ لایو سازگار نیست."
                % (provider.get("name") or provider.get("id")),
            }
        )
    key = _live_key(provider)
    if not key:
        return jsonify(
            {
                "ok": False,
                "detail": "کلید ارائه‌دهندهٔ «%s» تنظیم نشده است."
                % (provider.get("name") or provider.get("id")),
            }
        )
    result = live.probe(provider, live_cfg, key)
    result["provider"] = provider.get("name") or provider.get("id")
    return jsonify(result)


@app.route("/api/live/provider", methods=["POST"])
def api_live_provider():
    """Add a live-capable provider or replace the key of an existing one."""
    global CFG
    data = request.get_json(force=True, silent=True) or {}
    key = (data.get("key") or "").strip()
    pid = (data.get("provider_id") or "").strip()
    preset_id = (data.get("preset_id") or "").strip()

    if pid:
        provider = _find_provider(pid)
        if provider is None:
            return jsonify({"ok": False, "error": "ارائه‌دهنده پیدا نشد."}), 404
        if not live.supports(provider):
            return jsonify(
                {"ok": False, "error": "این ارائه‌دهنده از مکالمهٔ لایو پشتیبانی نمی‌کند."}
            ), 400
        if key:
            name = (provider.get("key_env") or "").strip()
            if not config_store.env_name_is_valid(name):
                name = config_store.suggest_env_name(provider)
                provider["key_env"] = name
            config_store.save_env_value(name, key)
            os.environ[name] = key
        caps = provider.get("capabilities") or []
        if "live" not in caps:
            provider["capabilities"] = list(dict.fromkeys(list(caps) + ["live"]))
        config_store.save_config(CFG)
        return jsonify({"ok": True, "provider": provider})

    preset = None
    for p in config_store.PROVIDER_PRESETS:
        if p.get("id") == preset_id:
            preset = p
            break
    if preset is None or "live" not in (preset.get("capabilities") or []):
        return jsonify({"ok": False, "error": "قالب لایو پیدا نشد."}), 400

    key_env = (preset.get("key_env") or "").strip()
    existing = None
    for p in CFG.get("providers", []):
        if key_env and (p.get("key_env") or "").strip() == key_env:
            existing = p
            break
    if existing is not None:
        # Reuse (e.g. the existing GEMINI provider) instead of a duplicate.
        existing["base_url"] = preset["base_url"]
        if not existing.get("name"):
            existing["name"] = preset["name"]
        caps = existing.get("capabilities") or []
        if "live" not in caps:
            existing["capabilities"] = list(dict.fromkeys(list(caps) + ["live"]))
        if key and key_env:
            config_store.save_env_value(key_env, key)
            os.environ[key_env] = key
        CFG.setdefault("live", {})["provider"] = existing["id"]
        config_store.save_config(CFG)
        _MODELS_CACHE.clear()
        return jsonify({"ok": True, "provider": existing, "reused": True})

    new_pid = preset["id"]
    if _find_provider(new_pid) is not None:
        new_pid = "%s-%s" % (preset["id"], uuid.uuid4().hex[:4])
    provider = {
        "id": new_pid,
        "name": preset["name"],
        "type": preset.get("type", "api"),
        "base_url": preset["base_url"],
        "key_env": key_env,
        "capabilities": list(
            dict.fromkeys(list(preset.get("capabilities") or []) + ["live"])
        ),
        "note": preset.get("note", ""),
    }
    if key and key_env:
        config_store.save_env_value(key_env, key)
        os.environ[key_env] = key
    CFG.setdefault("providers", []).append(provider)
    CFG.setdefault("live", {})["provider"] = provider["id"]
    config_store.save_config(CFG)
    _MODELS_CACHE.clear()
    return jsonify({"ok": True, "provider": provider})


@app.route("/api/chat", methods=["POST"])
def api_chat():
    data = request.get_json(force=True, silent=True) or {}
    message = (data.get("message") or "").strip()
    if not message:
        return jsonify({"error": "پیام خالی است."}), 400
    env = config_store.load_env()
    try:
        result = brain.chat(message, CFG, env, history=_load_history())
    except brain.GatewayError as e:
        return jsonify({"error": e.message, "attempts": e.attempts}), 502
    reply = result.get("reply", "")
    if not reply:
        return jsonify({"error": "پاسخ خالی از مدل آمد."}), 500
    _save_turn(message, reply, result.get("model_used", ""))
    return jsonify(
        {
            "reply": reply,
            "model_used": result.get("model_used", ""),
            "switches": result.get("switches", []),
        }
    )


@app.route("/api/tts", methods=["POST"])
def api_tts():
    data = request.get_json(force=True, silent=True) or {}
    text = (data.get("text") or "").strip()
    if not text:
        return jsonify({"error": "متنی نفرستادی."}), 400
    env = config_store.load_env()
    name = "tts_%s.wav" % uuid.uuid4().hex[:8]
    out_path = os.path.join(config_store.AUDIO_DIR, name)
    try:
        _, engine, note = tts.synthesize(text, CFG, env, out_path)
    except Exception as e:
        return jsonify({"error": "گفتن ممکن نشد: %s" % _short(e)}), 500
    return jsonify({"audio": "/audio/" + name, "engine": engine, "note": note})


@app.route("/api/voice/test-ava", methods=["POST"])
def api_test_ava():
    import ava_engine

    name = "ava_%s.wav" % uuid.uuid4().hex[:8]
    out_path = os.path.join(config_store.AUDIO_DIR, name)
    try:
        ava_engine.synthesize("سلام، این یک آزمایش صدای آوا است.", out_path)
    except Exception as e:
        return jsonify({"ok": False, "error": _short(e)}), 200
    return jsonify({"ok": True, "audio": "/audio/" + name})


@app.route("/api/settings", methods=["GET"])
def api_settings():
    return jsonify(
        {
            "config": CFG,
            "providers": CFG.get("providers", []),
            "models": model_installer.get_status(),
            "capabilities": [
                {"id": "chat", "label": "گفت‌وگو"},
                {"id": "stt", "label": "شنیدن"},
                {"id": "tts", "label": "گفتن"},
                {"id": "live", "label": "مکالمهٔ لایو"},
            ],
            "local_models": model_installer.describe(CFG),
            "presets": config_store.PROVIDER_PRESETS,
            "readiness": _safe_readiness(),
            "live_providers": [
                {
                    "id": p.get("id"),
                    "name": p.get("name") or p.get("id"),
                    "kind": live.provider_kind(p),
                    "key_set": bool(_live_key(p)),
                }
                for p in CFG.get("providers", [])
                if "live" in (p.get("capabilities") or []) and live.supports(p)
            ],
            "live_models": live.DEFAULT_MODELS,
            "live_voices": live.DEFAULT_VOICES,
            "stt_models": known_models.flat_stt_models(),
            "tts_models": known_models.flat_tts_models(),
            "tts_voices": known_models.TTS_VOICES,
            "tts_voices_gemini": known_models.TTS_VOICES_GEMINI,
            "key_status": _key_status(),
            "known_free_models": _known_free_models(),
            "free_list_checked": known_models.CHECKED_DATE,
        }
    )


def _clean_audio_fallbacks(section, keep_voice):
    """Normalize one audio section's fallback chain.

    Entries without both a provider and a model cannot be tried, so they are
    dropped; duplicates (same provider/model/base_url) are collapsed. This
    keeps the saved config small and the settings page's list honest.
    """
    clean = []
    seen = set()
    for raw in section.get("fallbacks") or []:
        if not isinstance(raw, dict):
            continue
        provider = (raw.get("provider") or "").strip()
        model = (raw.get("model") or "").strip()
        if not provider or not model:
            continue
        item = {
            "provider": provider,
            "model": model,
            "base_url": (raw.get("base_url") or "").strip(),
        }
        if keep_voice:
            item["voice"] = (raw.get("voice") or "").strip()
        sig = (item["provider"], item["model"], item["base_url"])
        if sig in seen:
            continue
        seen.add(sig)
        clean.append(item)
    return clean


@app.route("/api/settings", methods=["POST"])
def api_save_settings():
    global CFG
    data = request.get_json(force=True, silent=True) or {}
    errors = _settings_errors(CFG, data)
    if errors:
        return jsonify({"error": " ".join(errors), "errors": errors}), 400
    allowed = (
        "stages", "stt_api", "tts_api", "tts", "gateway",
        "system_prompt", "active_model", "fallback_chain", "live",
    )
    for key in allowed:
        if key in data:
            CFG[key] = data[key]
    if "tts_api" in data and isinstance(CFG["tts_api"], dict):
        CFG["tts_api"].setdefault("voice", "alloy")
    for key in ("stt_api", "tts_api"):
        section = CFG.get(key)
        if isinstance(section, dict):
            section["fallbacks"] = _clean_audio_fallbacks(
                section, keep_voice=(key == "tts_api")
            )
    if "live" in data and isinstance(CFG["live"], dict):
        CFG["live"].setdefault("enabled", False)
        CFG["live"].setdefault("provider", "")
        CFG["live"].setdefault("model", "")
        CFG["live"].setdefault("voice", "")
        CFG["live"].setdefault("instructions", "")
        CFG["live"].setdefault("vad_silence_ms", 500)
    config_store.save_config(CFG)
    _MODELS_CACHE.clear()
    stt.clear_api_cooldown()
    tts.clear_api_cooldown()
    return jsonify({"ok": True, "config": CFG, "readiness": _safe_readiness()})


@app.route("/api/models/local/select", methods=["POST"])
def api_select_local_model():
    global CFG
    data = request.get_json(force=True, silent=True) or {}
    mid = data.get("id", "")
    entry = model_catalog.get(mid)
    if entry is None:
        return jsonify({"error": "مدل ناشناخته: %s" % mid}), 404
    if "stt" not in (entry.get("capabilities") or []):
        return jsonify(
            {"error": "این مدل برای شنیدن نیست؛ از بخش «گفتن» فعالش کن."}
        ), 400
    status = model_catalog.installed(mid)
    if not status.get("ready"):
        return jsonify({"error": "مدل نصب نیست", "needs_install": True}), 400
    cfg_new = dict(CFG)
    cfg_new.setdefault("stt", {})
    cfg_new["stt"]["local_model"] = mid
    config_store.save_config(cfg_new)
    CFG = cfg_new
    stt.reset_local()
    threading.Thread(target=stt.warm_local, daemon=True).start()
    return jsonify({"ok": True, "local_model": mid})


@app.route("/api/models/local/check-updates", methods=["POST"])
def api_check_updates():
    try:
        payload = model_installer.check_updates(force=True)
        return jsonify({"ok": True, "result": payload})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 502


@app.route("/api/models/install", methods=["POST"])
def api_install():
    global CFG
    data = request.get_json(force=True, silent=True) or {}
    which = data.get("which", "")
    model_installer.start_install(which)
    return jsonify({"ok": True, "status": model_installer.get_status()})


@app.route("/api/status", methods=["GET"])
def api_status():
    model_installer.refresh_status_from_disk()
    return jsonify(
        {
            "version": 1,
            "active_model": CFG.get("active_model"),
            "key_status": _key_status(),
            "stages": CFG.get("stages", {}),
            "readiness": _safe_readiness(),
            "local_models": model_installer.describe(CFG),
            "models": model_installer.get_status(),
            "tts_cache": tts_cache.stats(),
            "gateway_log": _read_gateway_log(),
            "history_count": len(_load_history()),
            "live": {
                "enabled": bool((CFG.get("live") or {}).get("enabled")),
                "provider": (CFG.get("live") or {}).get("provider", ""),
                "model": (CFG.get("live") or {}).get("model", ""),
            },
        }
    )


def _key_status():
    """Masked key presence info (never reveals the key itself)."""
    env = config_store.load_env()
    for name, value in os.environ.items():
        if value:
            env.setdefault(name, value)
    out = {}
    for p in CFG.get("providers", []):
        key_env = (p.get("key_env") or "").strip()
        value = env.get(key_env, "") if key_env else ""
        set_bool = bool(value)
        out[p.get("id")] = {
            "key_env": key_env,
            "masked": mask_key(value) if set_bool else "",
            "set": set_bool,
        }
    return out


def mask_key(key):
    if not key:
        return ""
    return key[:4] + "•" * (max(0, len(key) - 8)) + key[-4:] if len(key) > 8 else key[:2] + "•"


def _read_gateway_log():
    try:
        return brain.read_log(limit=20)
    except Exception:
        return []


def _readiness():
    listen = CFG.get("stages", {}).get("listen", "local")
    speak = CFG.get("stages", {}).get("speak", "local")
    listen_detail = ""
    listen_ok = True
    if listen == "api":
        listen_detail = "در انتظار API."
        listen_ok = False
    elif listen == "auto":
        listen_detail = "API اول؛ اگر خطا داد، Shenava لوکال می‌شنود."
    else:
        listen_detail = "شنیدن لوکال فعال است."
    speak_detail = ""
    speak_ok = True
    if speak == "api":
        speak_detail = "در انتظار API."
        speak_ok = False
    elif speak == "auto":
        speak_detail = "API اول؛ اگر خطا داد، صدا لوکال ساخته می‌شود."
    else:
        speak_detail = "گفتن لوکال فعال است."

    brain_mode = CFG.get("stages", {}).get("brain", "api")
    brain_detail = "مغز با API آماده است."
    if brain_mode == "local":
        brain_detail = "مغز لوکال (حذف‌نشتیبانی شده)."

    return {
        "all_ready": listen_ok and speak_ok,
        "brain": {"label": "مغز", "level": "ready",
                  "mode": brain_mode, "detail": brain_detail},
        "listen": {"label": "شنیدن", "level": "ready" if listen_ok else "warn",
                   "mode": listen, "detail": listen_detail},
        "speak": {"label": "گفتن", "level": "ready" if speak_ok else "warn",
                  "mode": speak, "detail": speak_detail},
        "needs_local_install": False,
    }


@app.route("/api/voice/turn", methods=["POST"])
def api_voice_turn():
    """One voice turn, non-streamed (used by older clients/tests)."""
    if "audio" not in request.files:
        return jsonify({"error": "فایل صوتی نفرستادی."}), 400

    f = request.files["audio"]
    tag = uuid.uuid4().hex[:8]
    in_path = os.path.join(config_store.AUDIO_DIR, "in_%s.wav" % tag)
    f.save(in_path)

    cfg = CFG
    env = config_store.load_env()

    try:
        heard, stt_engine, stt_note = stt.transcribe(in_path, cfg, env)
    except stt.ModelMissing as e:
        return jsonify({"error": str(e), "needs_install": True}), 503
    except Exception as e:
        return jsonify({"error": "شنیدن ممکن نشد: %s" % str(e)}), 500

    if not heard:
        return jsonify({"heard": "", "reply": "", "error": None}), 200

    stages = cfg.get("stages") or {}
    try:
        result = brain.chat(heard, cfg, env, history=_load_history())
    except brain.GatewayError as e:
        return jsonify({"error": e.message, "attempts": e.attempts, "heard": heard}), 502

    reply = result.get("reply", "")
    if not reply:
        return jsonify({"error": "پاسخ خالی از مدل آمد. دوباره تلاش کن."}), 500

    # Synthesize full reply
    out_name = "out_%s_00.wav" % tag
    out_path = os.path.join(config_store.AUDIO_DIR, out_name)
    try:
        _, tts_engine, tts_note = tts.synthesize(reply, cfg, env, out_path)
    except Exception as e:
        return jsonify({
            "heard": heard,
            "reply": reply,
            "error": "گفتن ممکن نشد: %s" % str(e),
            "stt_engine": stt_engine,
            "tts_engine": "",
        }), 500

    _save_turn(heard, reply, result.get("model_used", ""))
    fallback = stages.get("listen") == "auto" and stt_engine != "api"
    return jsonify({
        "heard": heard,
        "reply": reply,
        "audio": "/audio/" + out_name,
        "stt_engine": stt_engine,
        "tts_engine": tts_engine,
        "stt_note": stt_note,
        "tts_note": tts_note,
        "stt_fallback": fallback,
        "tts_fallback": stages.get("speak") == "auto",
        "model_used": result.get("model_used", ""),
        "switches": result.get("switches", []),
        "timings": {},
        "ram_before_mb": None,
        "ram_after_mb": None,
    })


@app.route("/api/voice/test-stt", methods=["POST"])
def api_test_stt():
    """Simple endpoint for testing STT functionality without full stream processing."""
    if "audio" not in request.files:
        return jsonify({"error": "فایل صوتی نفرستادی."}), 400
    
    f = request.files["audio"]
    tag = uuid.uuid4().hex[:8]
    in_path = os.path.join(config_store.AUDIO_DIR, "in_%s.wav" % tag)
    f.save(in_path)
    
    try:
        heard, stt_engine, stt_note = stt.transcribe(in_path, CFG, config_store.load_env())
        return jsonify({
            "text": heard,
            "engine": stt_engine,
            "note": stt_note,
            "status": "success"
        })
    except Exception as e:
        return jsonify({
            "error": "شنیدن ممکن نشد",
            "error_detail": str(e),
            "status": "error"
        }), 500


@app.route("/api/voice/turn/stream", methods=["POST"])
def api_voice_turn_stream():
    """One voice turn, streamed: hear -> think -> speak sentence by sentence.

    Server-Sent Events over POST. The browser gets the transcript and then
    each sentence's audio as soon as that sentence is synthesized, so the
    answer starts playing instead of waiting for the whole reply.

    Events: heard, reply, sentence, done, error.
    """
    if "audio" not in request.files:
        return jsonify({"error": "فایل صوتی نفرستادی."}), 400

    f = request.files["audio"]
    tag = uuid.uuid4().hex[:8]
    in_path = os.path.join(config_store.AUDIO_DIR, "in_%s.wav" % tag)
    f.save(in_path)

    # Snapshot the settings so a save in another tab cannot change this turn
    # halfway through.
    cfg = CFG
    env = config_store.load_env()

    # Filled as the turn advances. A cut-in closes this stream early, and the
    # wrapper below uses this to keep the exchange in history instead of
    # losing the question the user asked.
    track = {"heard": "", "reply": "", "model": "", "saved": False}

    def _turn_events():
        timer = measure.Timer()
        ram_before = measure.ram_mb()
        timer.start("total")
        turn_started = time.perf_counter()
        timeline = {}

        timer.start("listen")
        try:
            heard, stt_engine, stt_note = stt.transcribe(in_path, cfg, env)
        except stt.ModelMissing as e:
            yield _sse("error", {"error": str(e), "needs_install": True, "stage": "listen"})
            return
        except Exception as e:
            yield _sse(
                "error",
                {"error": "شنیدن ممکن نشد: %s" % _short(e), "stage": "listen"},
            )
            return
        timer.stop("listen")
        timeline["listen_ms"] = int((time.perf_counter() - turn_started) * 1000)
        track["heard"] = heard

        stages = cfg.get("stages") or {}
        yield _sse(
            "heard",
            {
                "text": heard,
                "engine": stt_engine,
                "note": stt_note,
                "timings": {"listen_ms": timeline["listen_ms"]},
                # Honest fallback flag: only "auto" may take the local road.
                "fallback": stages.get("listen") == "auto" and stt_engine != "api",
            },
        )
        if not heard:
            yield _sse(
                "error",
                {"error": "کسی خبری بود. دوباره بگویید.", "stage": "listen", "soft": True},
            )
            return

        timer.start("brain")
        timer.start("speak")
        stream = persian_text.SentenceStream()
        reply_parts = []
        spoken_sentences = []
        tts_engine = ""
        tts_note = ""
        speak_error = ""
        made = 0
        result = None
        first_token_ms = None
        first_audio_ms = None

        def speak(new_sentences):
            """Synthesize newly completed sentences and yield their SSE frames."""
            nonlocal tts_engine, tts_note, speak_error, made, first_audio_ms
            for sentence in new_sentences:
                if speak_error:
                    return
                name = "seg_%s_%02d.wav" % (tag, made)
                out_path = os.path.join(config_store.AUDIO_DIR, name)
                cached = tts_cache.lookup(sentence, cfg)
                if cached:
                    cache_path, tts_engine = cached
                    try:
                        shutil.copyfile(cache_path, out_path)
                    except OSError as e:
                        LOG.warning("tts cache copy failed: %s", e)
                        cached = None
                if not cached:
                    try:
                        _, tts_engine, tts_note = tts.synthesize(
                            sentence, cfg, env, out_path
                        )
                    except Exception as e:
                        speak_error = "گفتن ممکن نشد: %s" % _short(e)
                        return
                    try:
                        tts_cache.store(sentence, tts_engine, cfg, out_path)
                    except OSError as e:
                        LOG.warning("tts cache store failed: %s", e)
                if first_audio_ms is None:
                    first_audio_ms = int((time.perf_counter() - turn_started) * 1000)
                index = made
                made += 1
                spoken_sentences.append(sentence)
                yield _sse(
                    "sentence",
                    {
                        "index": index,
                        "text": sentence,
                        "audio": "/audio/" + name,
                        "engine": tts_engine,
                        "note": tts_note,
                        "cached": bool(cached),
                    },
                )

        try:
            backchannel_cfg = CFG.get("backchannel") or {}
            wrapped = backchannel_stream(
                brain.chat_stream(heard, cfg, env, history=_load_history()),
                backchannel_cfg,
            )
            for event in wrapped:
                if event.get("type") == "backchannel":
                    # emit backchannel text to the UI
                    yield _sse(
                        "backchannel",
                        {"text": event["text"]},
                    )
                    # after yielding backchannel, continue to process
                    # the original event as the loop continues
                    # but we already consumed it; need to track this
                    continue
                if event.get("type") == "delta":
                    piece = event.get("text") or ""
                    if not piece:
                        continue
                    if first_token_ms is None:
                        first_token_ms = int((time.perf_counter() - turn_started) * 1000)
                    reply_parts.append(piece)
                    track["reply"] += piece
                    if not speak_error:
                        for sentence in stream.feed(piece):
                            yield from speak([sentence])
                            if speak_error:
                                break
                elif event.get("type") == "done":
                    result = event.get("result") or {}
                    track["model"] = result.get("model_used", "")
        except brain.GatewayError as e:
            if "".join(reply_parts).strip():
                timer.stop("speak")
                yield _sse(
                    "error",
                    {"error": e.message, "stage": "brain", "attempts": e.attempts, "heard": heard},
                )
                return
            try:
                result = brain.chat(heard, cfg, env, history=_load_history())
            except brain.GatewayError as plain_error:
                timer.stop("speak")
                yield _sse(
                    "error",
                    {
                        "error": plain_error.message,
                        "stage": "brain",
                        "attempts": plain_error.attempts,
                        "heard": heard,
                    },
                )
                return
            reply_parts = [result["reply"]]
            track["reply"] = result["reply"]
            first_token_ms = int((time.perf_counter() - turn_started) * 1000)
            for sentence in stream.feed(result["reply"]):
                yield from speak([sentence])
                if speak_error:
                    break

        timer.stop("brain")
        if not speak_error:
            for sentence in stream.flush():
                yield from speak([sentence])
                if speak_error:
                    break
        timer.stop("speak")
        timer.stop("total")

        reply = ((result or {}).get("reply") or "".join(reply_parts)).strip()
        if not reply:
            yield _sse(
                "error",
                {"error": "پاسخ خالی از مدل آمد. دوباره تلاش کن.", "stage": "brain"},
            )
            return

        cursor = {
            **timeline,
            "first_token_ms": first_token_ms,
            "first_audio_ms": first_audio_ms,
            "total_ms": int((time.perf_counter() - turn_started) * 1000),
        }
        sentences = persian_text.split_sentences(reply) or spoken_sentences
        yield _sse(
            "reply",
            {
                "text": reply,
                "sentences": sentences,
                "model_used": (result or {}).get("model_used", ""),
                "switches": (result or {}).get("switches", []),
                "timings": timer.as_dict(),
                "timeline": cursor,
                "partial": bool((result or {}).get("partial")),
                "tts_fallback": stages.get("speak") == "auto" and tts_engine != "api",
                "tts_note": tts_note,
            },
        )

        model_used = (result or {}).get("model_used", "")
        track.update(reply=reply, model=model_used, saved=True)
        _save_turn(heard, reply, model_used)
        run_info = {
            "timings": timer.as_dict(),
            "timeline": cursor,
            "ram_before_mb": ram_before,
            "ram_after_mb": measure.ram_mb(),
            "stt_engine": stt_engine,
            "tts_engine": tts_engine,
            "model_used": model_used,
            "switches": (result or {}).get("switches", []),
            "sentences": len(sentences),
            "spoken": made,
            "partial": bool((result or {}).get("partial")),
        }
        _save_last_run(run_info)

        if speak_error:
            yield _sse(
                "error",
                {
                    "error": speak_error,
                    "stage": "speak",
                    "reply": reply,
                    "made": made,
                    "spoken": made,
                },
            )
            return

        yield _sse(
            "done",
            {
                "reply": reply,
                "sentences": len(sentences),
                "spoken": made,
                "tts_engine": tts_engine,
                "tts_fallback": stages.get("speak") == "auto" and tts_engine != "api",
                "tts_note": tts_note,
                "timings": timer.as_dict(),
                "timeline": cursor,
            },
        )

    def _turn_events_keeping_history():
        """Keep the exchange even when the browser hangs up mid-answer.

        A cut-in aborts the fetch, which closes this generator. Without this
        the user's question disappeared from history, so a follow-up ("why?")
        reached the model with no idea what had been asked.
        """
        try:
            yield from _turn_events()
        except GeneratorExit:
            if not track["saved"] and track["heard"]:
                # The reply may be empty when the cut came before the first
                # token; _save_turn and _build_messages both tolerate that.
                _save_turn(track["heard"], track["reply"].strip(), track["model"])
            raise

    return Response(
        stream_with_context(_turn_events_keeping_history()),
        mimetype="text/event-stream",
    )


@app.route("/audio/<path:name>", methods=["GET"])
def api_audio(name):
    return send_from_directory(config_store.AUDIO_DIR, name)


if __name__ == "__main__":
    import stt
    threading.Thread(target=stt.warm_local, daemon=True).start()
    app.run(host="127.0.0.1", port=5000, debug=False)
