"""Per-activity readiness: can the app actually run listening, thinking, speaking?

The settings page and the chat page both read this, so the "install a local
model" banner only appears when a stage is set to local and its model is
missing — never when everything is handled by an API.

Levels:
  ready : configured and usable
  warn  : usable, but something is optional/experimental (for example Ava)
  error : this stage will fail right now; detail explains what to change
"""


def _provider(cfg, provider_id):
    for p in cfg.get("providers", []):
        if p.get("id") == provider_id:
            return p
    return None


def _has_key(provider, env):
    if provider is None:
        return False
    if provider.get("type") == "local":
        return True
    name = (provider.get("key_env") or "").strip()
    return bool(name and env.get(name))


def _capabilities(provider):
    caps = (provider or {}).get("capabilities")
    if not isinstance(caps, list) or not caps:
        return ["chat"]
    return caps


def _api_stage(api_cfg, capability, label, cfg, env):
    """Check one API-backed stage (listen or speak)."""
    provider = _provider(cfg, (api_cfg or {}).get("provider"))
    if provider is None:
        return "error", "ارائه‌دهنده‌ای برای %s انتخاب نشده است." % label
    if capability not in _capabilities(provider):
        return (
            "error",
            "ارائه‌دهندهٔ «%s» قابلیت %s ندارد. یک ارائه‌دهندهٔ دیگر (مثلاً OpenAI) انتخاب کن."
            % (provider.get("name") or provider.get("id"), label),
        )
    if not ((api_cfg or {}).get("model") or "").strip():
        return "error", "مدل %s خالی است؛ یک مدل بنویس." % label
    if not _has_key(provider, env):
        return (
            "error",
            "کلید «%s» تنظیم نشده است. از بخش ارائه‌دهنده‌ها کلیدش را ذخیره کن."
            % (provider.get("name") or provider.get("id")),
        )
    return "ready", "با %s آماده است." % (provider.get("name") or provider.get("id"))


def compute(cfg, env, models_status):
    """Return {listen, brain, speak, needs_local_install, all_ready}."""
    stages = cfg.get("stages") or {}
    models_status = models_status or {}

    def model_state(name):
        return (models_status.get(name) or {}).get("state") or "missing"

    shenava = model_state("shenava")
    piper = model_state("piper")
    ava = model_state("ava")

    # --- listening ---------------------------------------------------------
    listen_mode = stages.get("listen", "local")
    api_listen_level, api_listen_detail = _api_stage(
        cfg.get("stt_api"), "stt", "شنیدن", cfg, env
    )
    if listen_mode == "api":
        listen_level, listen_detail = api_listen_level, api_listen_detail
    elif listen_mode == "auto":
        # Try the API, keep the local model as the safety net. Both missing is
        # the only hard error; one of them is enough to keep talking.
        if api_listen_level == "ready" and shenava == "ready":
            listen_level = "ready"
            listen_detail = "%s؛ اگر API خطا داد، Shenava لوکال می‌شنود." % api_listen_detail
        elif api_listen_level == "ready":
            listen_level = "warn"
            listen_detail = "%s؛ پشتیبان لوکال (Shenava) نصب نیست." % api_listen_detail
        elif shenava == "ready":
            listen_level = "warn"
            listen_detail = "API آماده نیست (%s)؛ فعلاً Shenava لوکال می‌شنود." % api_listen_detail
        else:
            listen_level = "error"
            listen_detail = "API آماده نیست (%s) و Shenava هم نصب نیست." % api_listen_detail
    elif shenava == "ready":
        listen_level = "ready"
        listen_detail = (models_status.get("shenava") or {}).get("detail") or "مدل Shenava نصب است."
    else:
        listen_level = "error"
        listen_detail = "مدل Shenava نصب نشده است. یا نصبش کن یا شنیدن را روی API بگذار."

    # --- thinking ----------------------------------------------------------
    brain_mode = stages.get("brain", "api")
    active = (cfg.get("active_model") or "").strip()
    brain_level, brain_detail = "error", "هیچ مدلی برای مغز انتخاب نشده است."
    if active:
        model = None
        for m in cfg.get("models", []):
            if m.get("id") == active:
                model = m
                break
        if model is None:
            brain_detail = "مدل فعال «%s» در فهرست مدل‌ها نیست." % active
        else:
            provider = _provider(cfg, model.get("provider"))
            if provider is None:
                brain_detail = "ارائه‌دهندهٔ این مدل پیدا نشد."
            elif not _has_key(provider, env):
                brain_detail = "کلید «%s» تنظیم نشده است." % (
                    provider.get("name") or provider.get("id")
                )
            else:
                brain_level = "ready"
                brain_detail = "مدل «%s» با %s آماده است." % (
                    active,
                    provider.get("name") or provider.get("id"),
                )

    # --- speaking ----------------------------------------------------------
    speak_mode = stages.get("speak", "local")
    api_speak_level, api_speak_detail = _api_stage(
        cfg.get("tts_api"), "tts", "گفتن", cfg, env
    )
    # tiny-ava is a local TTS engine; the installer reports its state, so the
    # readiness check stays pure data (no imports) and is testable.
    tinyava_ready = model_state("tinyava") == "ready"
    local_primary = (cfg.get("tts") or {}).get("primary", "ava")
    local_speak_ready = piper == "ready" or ava == "ready" or tinyava_ready
    if speak_mode == "tinyava":
        # Legacy configs; migration folds this into "local" + primary=tinyava.
        if tinyava_ready:
            speak_level = "ready"
            speak_detail = "tiny-ava v2 روی همین کامپیوتر آماده است."
        else:
            speak_level = "error"
            speak_detail = "مدل tiny-ava نصب نیست؛ از بخش «مدل‌های لوکال» نصبش کن."
    elif speak_mode == "api":
        speak_level, speak_detail = api_speak_level, api_speak_detail
    elif speak_mode == "auto":
        if api_speak_level == "ready" and local_speak_ready:
            speak_level = "ready"
            speak_detail = "%s؛ اگر API خطا داد، صدای لوکال انتخاب‌شده می‌سازد." % api_speak_detail
        elif api_speak_level == "ready":
            speak_level = "warn"
            speak_detail = "%s؛ پشتیبان لوکال نصب نیست." % api_speak_detail
        elif local_speak_ready:
            speak_level = "warn"
            speak_detail = "API آماده نیست (%s)؛ فعلاً صدای لوکال انتخاب‌شده صدا می‌سازد." % api_speak_detail
        else:
            speak_level = "error"
            speak_detail = "API آماده نیست (%s) و صدای لوکال هم نصب نیست." % api_speak_detail
    elif local_primary == "tinyava":
        if tinyava_ready:
            speak_level = "ready"
            speak_detail = "tiny-ava v2 روی همین کامپیوتر آماده است."
        elif piper == "ready":
            speak_level = "warn"
            speak_detail = "tiny-ava نصب نیست؛ Piper به‌جای آن صدا می‌سازد."
        else:
            speak_level = "error"
            speak_detail = "نه tiny-ava و نه Piper نصب نیستند."
    elif piper == "ready" or ava == "ready":
        speak_level = "ready"
        if piper == "ready" and ava != "ready":
            speak_level = "warn"
            speak_detail = "Piper آماده است؛ Ava نصب نیست و فقط جایگزین آزمایشی است."
        elif ava == "ready" and piper != "ready":
            speak_level = "warn"
            speak_detail = "Ava آماده است؛ Piper به‌عنوان پشتیبان نصب نیست."
        else:
            speak_detail = "Ava و Piper هر دو آماده‌اند."
    else:
        speak_level = "error"
        speak_detail = "هیچ صدای لوکالی نصب نیست. Piper را نصب کن یا گفتن را روی API بگذار."

    # The install banner is only for stages that truly need a local model.
    needs_local_install = (
        (listen_mode == "local" and shenava != "ready")
        or (speak_mode == "local" and not local_speak_ready)
        or (speak_mode == "tinyava" and not tinyava_ready)
    )

    stages_out = {
        "listen": {
            "label": "شنیدن",
            "mode": listen_mode,
            "level": listen_level,
            "detail": listen_detail,
        },
        "brain": {
            "label": "مغز",
            "mode": brain_mode,
            "level": brain_level,
            "detail": brain_detail,
        },
        "speak": {
            "label": "گفتن",
            "mode": speak_mode,
            "level": speak_level,
            "detail": speak_detail,
        },
    }
    all_ready = all(v["level"] in ("ready", "warn") for v in stages_out.values())
    return {
        "listen": stages_out["listen"],
        "brain": stages_out["brain"],
        "speak": stages_out["speak"],
        "needs_local_install": needs_local_install,
        "all_ready": all_ready,
    }


def stage_errors(cfg, env, models_status):
    """Only the hard errors, with the activity label in front."""
    report = compute(cfg, env, models_status)
    out = []
    for key in ("listen", "brain", "speak"):
        item = report[key]
        if item["level"] == "error":
            out.append("%s: %s" % (item["label"], item["detail"]))
    return out
