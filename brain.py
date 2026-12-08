"""Gateway: the brain of the voice conversation app.

Responsibilities:
  - Call a chat model through any OpenAI-compatible endpoint (OpenRouter,
    Gemini's OpenAI-compatible endpoint, Ollama on localhost, ...).
  - Automatic model switching on quota exhaustion: on HTTP 429, a 5xx error,
    a network error, or an empty/null reply (reasoning-only models return no
    text), try the next model in the fallback chain, carrying a short summary
    of the conversation so far to the next model.
  - Log every switch to data/gateway_log.jsonl.
  - Never log an API key. Keys come from .env through config_store.

Design notes (measured 2026-12-02):
  - ERNIE 5.5 Flash answered both test questions correctly in Persian
    (5.7 s / 1.7 s, $0) and is the v1 primary.
  - Gemma 4 31B works but hit HTTP 429 twice in a row on the free tier.
  - Nemotron 3.5 Lightning returned a null reply (reasoning tokens only),
    so empty/null replies are treated as failures, never spoken.
  - Free-tier limits: 20 requests/minute, 50/day.
"""

import json
import logging
import os
import time
import urllib.error
import urllib.request

import config_store

LOG = logging.getLogger("voice.gateway")
LOG_PATH = os.path.join(config_store.DATA_DIR, "gateway_log.jsonl")

# HTTP statuses that mean "try the next model".
RETRYABLE_STATUSES = {429, 500, 502, 503, 504}

# A server that rejects "stream": true often answers 400/404/405/415/422/501.
# For those, retry the same model without streaming before moving on; a
# provider that only implements the plain OpenAI endpoint still works.
STREAM_UNSUPPORTED = {400, 404, 405, 415, 422, 501}


class GatewayError(Exception):
    """All models in the chain failed; carries a Persian message for the UI."""

    def __init__(self, message, attempts):
        super().__init__(message)
        self.message = message
        self.attempts = attempts


class NoKeyError(GatewayError):
    """The provider needs an API key and none is set in .env."""

    def __init__(self, provider_name):
        super().__init__(
            "برای %s کلید API تنظیم نشده است. از بخش تنظیمات، در مدیریت توکن کلید را اضافه کن."
            % provider_name,
            [],
        )


def _post_json(url, payload, api_key=None, auth_hook=None, timeout=60):
    """POST JSON to an OpenAI-compatible endpoint. Returns parsed JSON."""
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    if auth_hook is not None:
        auth_hook(req)
    elif api_key:
        req.add_header("Authorization", "Bearer %s" % api_key)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8")), None
    except urllib.error.HTTPError as e:
        try:
            detail = e.read().decode("utf-8", "ignore")[:300]
        except Exception:
            detail = ""
        return None, (e.code, detail)
    except Exception as e:  # network error, timeout, DNS, ...
        return None, ("network", str(e)[:200])


def _find_provider(cfg, provider_id):
    for p in cfg.get("providers", []):
        if p.get("id") == provider_id:
            return p
    return None


def _find_model(cfg, model_id):
    for m in cfg.get("models", []):
        if m.get("id") == model_id:
            return m
    return None


def _resolve_key(provider, env):
    """Return the provider's API key from .env, or "" when it needs none."""
    key_env = (provider or {}).get("key_env") or ""
    if not key_env:
        return ""
    return env.get(key_env, "")


def _log_switch(entry):
    try:
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        LOG.exception("could not write gateway log")


def build_summary(history):
    """Build a 1-2 sentence summary of the conversation so far (v1: extractive).

    history is a list of {"user": ..., "assistant": ...}. The summary is sent
    to the next model when the gateway switches, so the new model does not
    start cold.
    """
    if not history:
        return ""
    turns = history[-3:]
    parts = []
    for t in turns:
        u = (t.get("user") or "").strip()
        a = (t.get("assistant") or "").strip()
        if u:
            parts.append("کاربر گفت: %s" % u[:120])
        if a:
            parts.append("دستیار گفت: %s" % a[:120])
    if not parts:
        return ""
    summary = "خلاصهٔ گفت‌وگو تا اینجا: " + "؛ ".join(parts)
    return summary[:600]


def maybe_rewrite(text, cfg):
    """Prompt rewrite (v1: simple, off by default).

    When the gateway setting is on, the user text is normalized and the
    conversation category is attached as context. The system prompt already
    asks for short Persian answers, so the rewrite stays light.
    """
    from persian_text import normalize

    text = normalize(text)
    if not cfg.get("gateway", {}).get("rewrite_prompts"):
        return text
    category = (cfg.get("gateway", {}).get("category") or "general").strip()
    if category and category != "general":
        return "[موضوع: %s] %s" % (category, text)
    return text


def _attempt_models(cfg):
    """Active model first, then the fallback chain, without duplicates."""
    attempts = []
    seen = set()
    for mid in [cfg.get("active_model")] + list(cfg.get("fallback_chain", [])):
        if mid and mid not in seen:
            seen.add(mid)
            attempts.append(mid)
    return attempts


def _build_messages(cfg, user_text, history, idx, summary):
    """The exact message list sent to attempt number ``idx``."""
    system_prompt = cfg.get("system_prompt", "")
    category = (cfg.get("gateway", {}).get("category") or "").strip()
    if category and category != "general":
        system_prompt = system_prompt + "\nموضوع گفت‌وگو: %s" % category

    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    if idx > 0 and summary:
        messages.append({"role": "system", "content": summary})
    for t in history[-6:]:
        if t.get("user"):
            messages.append({"role": "user", "content": t["user"]})
        if t.get("assistant"):
            messages.append({"role": "assistant", "content": t["assistant"]})
    messages.append({"role": "user", "content": user_text})
    return messages


def _note_switch(switches, attempts, idx, reason, summary):
    """Remember (and log) that attempt ``idx`` handed over to the next one."""
    if idx >= len(attempts) - 1:
        return
    entry = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "from": attempts[idx],
        "to": attempts[idx + 1],
        "reason": reason,
        "summary_carried": bool(summary),
    }
    switches.append(entry)
    _log_switch(entry)


def _open_stream(url, payload, api_key=None, auth_hook=None, timeout=60):
    """Open a streaming POST. Returns (response, error) like _post_json."""
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    if auth_hook is not None:
        auth_hook(req)
    elif api_key:
        req.add_header("Authorization", "Bearer %s" % api_key)
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
        return resp, None
    except urllib.error.HTTPError as e:
        try:
            detail = e.read().decode("utf-8", "ignore")[:300]
        except Exception:
            detail = ""
        return None, (e.code, detail)
    except Exception as e:  # network error, timeout, DNS, ...
        return None, ("network", str(e)[:200])


def _sse_deltas(resp):
    """Yield content deltas from an OpenAI-compatible SSE response."""
    for raw in resp:
        line = raw.decode("utf-8", "replace").strip()
        if not line or line.startswith(":") or not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            return
        try:
            chunk = json.loads(data)
        except Exception:
            continue
        choices = chunk.get("choices") or []
        if not choices:
            continue
        delta = choices[0].get("delta") or {}
        piece = delta.get("content")
        if piece:
            yield piece


def chat_stream(user_text, cfg, env, history=None, auth_hook=None):
    """Stream one turn through the gateway, sentence-friendly.

    Yields ``{"type": "delta", "text": ...}`` as tokens arrive, then one
    ``{"type": "done", "result": {...}}`` when a model finishes. A model that
    fails before producing text is skipped exactly like :func:`chat`; a model
    that fails after producing text is kept (partial answer) because the
    browser may already have spoken part of it.

    Raises :class:`GatewayError` when every model fails before any text.
    """
    history = history or []
    user_text = maybe_rewrite(user_text, cfg)
    attempts = _attempt_models(cfg)
    summary = build_summary(history)
    switches = []
    errors = []
    started = time.time()

    for idx, model_id in enumerate(attempts):
        model = _find_model(cfg, model_id)
        provider = _find_provider(cfg, model.get("provider")) if model else None
        if model is None or provider is None:
            errors.append((model_id, "not-configured"))
            continue
        api_key = _resolve_key(provider, env)
        if provider.get("type") == "api" and not api_key:
            if idx == 0:
                raise NoKeyError(provider.get("name") or provider.get("id"))
            errors.append((model_id, "no-key"))
            continue

        messages = _build_messages(cfg, user_text, history, idx, summary)
        url = provider.get("base_url", "").rstrip("/") + "/chat/completions"
        payload = {
            "model": model_id,
            "messages": messages,
            "max_tokens": 300,
            "temperature": 0.7,
            "stream": True,
        }
        t0 = time.time()
        resp, err = _open_stream(url, payload, api_key=api_key, auth_hook=auth_hook)
        if err is not None:
            code, detail = err
            if isinstance(code, int) and code in (401, 403):
                raise GatewayError(
                    "کلید %s پذیرفته نشد (خطای %s). کلید را در مدیریت توکن بررسی کن."
                    % (provider.get("name") or provider.get("id"), code),
                    errors,
                )
            if isinstance(code, int) and code in STREAM_UNSUPPORTED:
                # Same model, plain endpoint: streaming is an optimization,
                # not a requirement.
                plain = dict(payload)
                plain.pop("stream", None)
                data, fallback_err = _post_json(
                    url, plain, api_key=api_key, auth_hook=auth_hook
                )
                fallback_text = ""
                if fallback_err is None:
                    try:
                        fallback_text = str(
                            data["choices"][0]["message"].get("content") or ""
                        ).strip()
                    except Exception:
                        fallback_text = ""
                if fallback_text:
                    yield {"type": "delta", "text": fallback_text}
                    yield {
                        "type": "done",
                        "result": {
                            "reply": fallback_text,
                            "model_used": model_id,
                            "switches": switches,
                            "seconds": round(time.time() - started, 2),
                            "model_seconds": round(time.time() - t0, 2),
                            "stream_fallback": True,
                        },
                    }
                    return
            reason = "http-%s" % code if isinstance(code, int) else code
            errors.append((model_id, reason))
            LOG.warning("stream model %s failed (%s), switching", model_id, reason)
            _note_switch(switches, attempts, idx, reason, summary)
            continue

        pieces = []
        stream_error = ""
        try:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if "text/event-stream" in ctype:
                for piece in _sse_deltas(resp):
                    pieces.append(piece)
                    yield {"type": "delta", "text": piece}
            else:
                # Some OpenAI-compatible servers ignore "stream": true and
                # answer with one JSON object. Treat it as one big delta.
                raw = resp.read().decode("utf-8", "replace")
                data = json.loads(raw)
                if not data.get("choices") and data.get("error"):
                    raise ValueError(str(data.get("error"))[:200])
                content = data["choices"][0]["message"].get("content")
                if content:
                    pieces.append(str(content))
                    yield {"type": "delta", "text": str(content)}
        except Exception as e:
            stream_error = str(e)[:200]
        finally:
            try:
                resp.close()
            except Exception:
                pass

        elapsed = time.time() - t0
        reply = "".join(pieces).strip()
        if reply:
            result = {
                "reply": reply,
                "model_used": model_id,
                "switches": switches,
                "seconds": round(time.time() - started, 2),
                "model_seconds": round(elapsed, 2),
            }
            if stream_error:
                result["partial"] = True
                result["error"] = stream_error
            yield {"type": "done", "result": result}
            return

        if stream_error:
            reason = "stream-error"
        else:
            reason = "empty-reply"
        errors.append((model_id, reason))
        LOG.warning("stream model %s returned no text (%s), switching", model_id, reason)
        _note_switch(switches, attempts, idx, reason, summary)

    detail = "؛ ".join("%s (%s)" % (m, r) for m, r in errors) if errors else "نامشخص"
    raise GatewayError(
        "همهٔ مدل‌ها جواب ندادند: %s. سهمیه یا اتصال را بررسی کن و دوباره تلاش کن." % detail,
        errors,
    )


def chat(user_text, cfg, env, history=None, auth_hook=None):
    """Send one user turn through the gateway.

    Tries the active model first, then each model in the fallback chain.
    On a retryable failure the next model receives a short summary of the
    conversation so far. Returns a dict with reply, model_used, switches and
    seconds. Raises GatewayError when every model fails.
    """
    history = history or []
    user_text = maybe_rewrite(user_text, cfg)
    attempts = _attempt_models(cfg)
    summary = build_summary(history)
    switches = []
    errors = []
    started = time.time()

    for idx, model_id in enumerate(attempts):
        model = _find_model(cfg, model_id)
        provider = _find_provider(cfg, model.get("provider")) if model else None
        if model is None or provider is None:
            errors.append((model_id, "not-configured"))
            continue
        api_key = _resolve_key(provider, env)
        if provider.get("type") == "api" and not api_key:
            if idx == 0:
                raise NoKeyError(provider.get("name") or provider.get("id"))
            errors.append((model_id, "no-key"))
            continue

        messages = _build_messages(cfg, user_text, history, idx, summary)
        url = provider.get("base_url", "").rstrip("/") + "/chat/completions"
        payload = {
            "model": model_id,
            "messages": messages,
            "max_tokens": 300,
            "temperature": 0.7,
        }
        t0 = time.time()
        data, err = _post_json(url, payload, api_key=api_key, auth_hook=auth_hook)
        elapsed = time.time() - t0

        if err is not None:
            code, detail = err
            if isinstance(code, int) and code in (401, 403):
                raise GatewayError(
                    "کلید %s پذیرفته نشد (خطای %s). کلید را در مدیریت توکن بررسی کن."
                    % (provider.get("name") or provider.get("id"), code),
                    errors,
                )
            reason = "http-%s" % code if isinstance(code, int) else code
            errors.append((model_id, reason))
            LOG.warning("model %s failed (%s), switching", model_id, reason)
            if idx < len(attempts) - 1:
                switches.append(
                    {
                        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                        "from": model_id,
                        "to": attempts[idx + 1],
                        "reason": reason,
                        "summary_carried": bool(summary),
                    }
                )
                _log_switch(switches[-1])
            continue

        try:
            content = data["choices"][0]["message"].get("content")
        except Exception:
            content = None
        if content is None or not str(content).strip():
            # Reasoning-only reply (measured with Nemotron Lightning): no
            # speakable text. Treat as a failure and switch.
            errors.append((model_id, "empty-reply"))
            LOG.warning("model %s returned an empty reply, switching", model_id)
            if idx < len(attempts) - 1:
                switches.append(
                    {
                        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                        "from": model_id,
                        "to": attempts[idx + 1],
                        "reason": "empty-reply",
                        "summary_carried": bool(summary),
                    }
                )
                _log_switch(switches[-1])
            continue

        return {
            "reply": str(content).strip(),
            "model_used": model_id,
            "switches": switches,
            "seconds": round(time.time() - started, 2),
            "model_seconds": round(elapsed, 2),
        }

    detail = "؛ ".join("%s (%s)" % (m, r) for m, r in errors) if errors else "نامشخص"
    raise GatewayError(
        "همهٔ مدل‌ها جواب ندادند: %s. سهمیه یا اتصال را بررسی کن و دوباره تلاش کن." % detail,
        errors,
    )


def read_log(limit=20):
    """Return the most recent gateway switch log entries (newest last)."""
    if not os.path.exists(LOG_PATH):
        return []
    try:
        with open(LOG_PATH, "r", encoding="utf-8") as f:
            lines = [ln.strip() for ln in f if ln.strip()]
        out = []
        for ln in lines[-limit:]:
            try:
                out.append(json.loads(ln))
            except Exception:
                continue
        return out
    except Exception:
        return []
