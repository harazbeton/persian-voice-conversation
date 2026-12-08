"""Settings and secret storage for the voice conversation app.

Two stores, deliberately separate:
  - config.json : everything that is not a secret (providers, models, stages,
    gateway, system prompt). Safe to read, edit and show in the UI.
  - .env        : API keys only, one KEY=VALUE per line. Never shown in full,
    never logged, never put in the zip. The UI only ever sees masked values.

Provider entries name their key with "key_env" (the .env variable name), so
adding a provider never stores a secret in config.json.
"""

import json
import logging
import os
import re

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
CONFIG_BACKUP = CONFIG_PATH + ".bak"
ENV_PATH = os.path.join(BASE_DIR, ".env")
DATA_DIR = os.path.join(BASE_DIR, "data")
MODELS_DIR = os.path.join(BASE_DIR, "models")
AUDIO_DIR = os.path.join(DATA_DIR, "audio")

LOG = logging.getLogger("voice.config")

# A .env variable name, never the secret itself. Anything else (for example a
# pasted API key) is rejected so a secret can never end up in config.json.
ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

CAPABILITIES = ("chat", "stt", "tts", "live")
CAPABILITY_LABELS = {
    "chat": "گفت‌وگو",
    "stt": "شنیدن",
    "tts": "گفتن",
    "live": "مکالمهٔ لایو",
}

# Ready-made provider templates. Each one fills the add-provider form and
# declares what its OpenAI-compatible endpoint can actually do, so the UI
# never offers a provider for a job it cannot perform (for example Gemini
# for STT/TTS, which its OpenAI-compatible surface does not support).
PROVIDER_PRESETS = [
    {
        "id": "openrouter",
        "name": "OpenRouter",
        "type": "api",
        "base_url": "https://openrouter.ai/api/v1",
        "key_env": "OPENROUTER_API_KEY",
        "capabilities": ["chat"],
        "note": "مدل‌های رایگان و پولی؛ فقط گفت‌وگو (متن).",
    },
    {
        "id": "google",
        "name": "Google Gemini",
        "type": "api",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "key_env": "GEMINI_API_KEY",
        "capabilities": ["chat", "stt", "tts", "live"],
        "note": "گفت‌وگو، شنیدن، گفتن و مکالمهٔ لایو (Gemini Live) از مسیر بومی Google.",
    },
    {
        "id": "openai",
        "name": "OpenAI",
        "type": "api",
        "base_url": "https://api.openai.com/v1",
        "key_env": "OPENAI_API_KEY",
        "capabilities": ["chat", "stt", "tts", "live"],
        "note": "گفت‌وگو، شنیدن (Whisper)، گفتن (TTS) و مکالمهٔ لایو (Realtime).",
    },
    {
        "id": "groq",
        "name": "Groq",
        "type": "api",
        "base_url": "https://api.groq.com/openai/v1",
        "key_env": "GROQ_API_KEY",
        "capabilities": ["chat", "stt"],
        "note": "گفت‌وگوی سریع و شنیدن (Whisper Large v3).",
    },
    {
        "id": "ollama",
        "name": "Ollama (لوکال)",
        "type": "local",
        "base_url": "http://localhost:11434/v1",
        "key_env": "",
        "capabilities": ["chat"],
        "note": "مدل‌های لوکال روی همین کامپیوتر؛ کلید نمی‌خواهد.",
    },
    {
        "id": "custom",
        "name": "ارائه‌دهندهٔ دلخواه",
        "type": "api",
        "base_url": "",
        "key_env": "",
        "capabilities": ["chat"],
        "note": "هر نقطهٔ پایانی سازگار با OpenAI.",
    },
]

DEFAULT_SYSTEM_PROMPT = (
    "تو یک دستیار صوتی فارسی هستی. جواب‌هایت کوتاه باشد: "
    "یکی دو جمله، به فارسی ساده. اگر چیزی را نمی‌دانی، کوتاه بگو نمی‌دانم."
)

DEFAULT_CONFIG = {
    "version": 2,
    "providers": [
        {
            "id": "openrouter",
            "name": "OpenRouter",
            "type": "api",
            "base_url": "https://openrouter.ai/api/v1",
            "key_env": "OPENROUTER_API_KEY",
            "capabilities": ["chat"],
        },
        {
            "id": "ollama",
            "name": "Ollama (لوکال)",
            "type": "local",
            "base_url": "http://localhost:11434/v1",
            "key_env": "",
            "capabilities": ["chat"],
        },
    ],
    "models": [
        {
            "id": "baidu/ernie-5.5-flash-preview:free",
            "provider": "openrouter",
            "label": "ERNIE 5.5 Flash — اصلی",
        },
        {
            "id": "google/gemma-4-31b-it:free",
            "provider": "openrouter",
            "label": "Gemma 4 31B — جایگزین",
        },
    ],
    "active_model": "baidu/ernie-5.5-flash-preview:free",
    "fallback_chain": [
        "baidu/ernie-5.5-flash-preview:free",
        "google/gemma-4-31b-it:free",
    ],
    "stages": {"listen": "local", "brain": "api", "speak": "local"},
    "stt": {"local_model": "shenava-koochik-1.0"},
    "stt_api": {"provider": "", "model": "", "base_url": "", "fallbacks": []},
    "tts_api": {
        "provider": "",
        "model": "",
        "base_url": "",
        "voice": "alloy",
        "fallbacks": [],
    },
    "tts": {"primary": "ava", "fallback": "piper"},
    "gateway": {
        "rewrite_prompts": False,
        "category": "general",
        "max_retries_per_model": 1,
    },
    "system_prompt": DEFAULT_SYSTEM_PROMPT,
    "history": {"keep_turns": 6},
    "live": {
        "enabled": False,
        "provider": "",
        "model": "",
        "voice": "",
        "instructions": "",
        "vad_silence_ms": 500,
    },
}


def env_name_is_valid(name):
    """True when name is a .env variable name, not a pasted secret."""
    return bool(ENV_NAME_RE.match((name or "").strip()))


def normalize_base_url(provider):
    """Public wrapper: repair a known-wrong base URL in place."""
    return _normalize_base_url(provider)


def _preset_for_provider(provider):
    """Find the preset whose base_url matches this provider, if any."""
    base = (provider.get("base_url") or "").rstrip("/")
    for preset in PROVIDER_PRESETS:
        if preset["base_url"].rstrip("/") and preset["base_url"].rstrip("/") == base:
            return preset
    return None


def preset_for_provider(provider):
    """Public alias used by the server when saving a new provider."""
    return _preset_for_provider(provider)


def suggest_env_name(provider):
    """Pick a safe .env variable name for a provider."""
    preset = _preset_for_provider(provider)
    if preset and preset["key_env"]:
        return preset["key_env"]
    slug = re.sub(
        r"[^A-Za-z0-9]+", "_", (provider.get("name") or provider.get("id") or "PROVIDER")
    ).strip("_").upper()
    return (slug or "PROVIDER") + "_API_KEY"


def _is_google(provider):
    return "generativelanguage.googleapis.com" in (
        (provider or {}).get("base_url") or ""
    )


def _infer_capabilities(provider):
    preset = _preset_for_provider(provider)
    if preset:
        return list(preset["capabilities"])
    if _is_google(provider):
        # The native API does chat, STT and TTS even though the
        # OpenAI-compatible surface only does chat.
        return ["chat", "stt", "tts"]
    return ["chat"]


def _normalize_base_url(provider):
    """Repair a known-wrong base URL that would make every request 404."""
    base = (provider.get("base_url") or "").rstrip("/")
    if not base:
        return False
    # Gemini's OpenAI-compatible surface lives under /v1beta/openai, not
    # /v1beta. A bare /v1beta base makes /chat/completions a 404.
    if "generativelanguage.googleapis.com" in base and not base.endswith("/openai"):
        if base.endswith("/v1beta") or base.endswith("/v1"):
            provider["base_url"] = base + "/openai"
            return True
    # OpenRouter is sometimes pasted without /api/v1.
    if base in ("https://openrouter.ai", "https://openrouter.ai/api"):
        provider["base_url"] = "https://openrouter.ai/api/v1"
        return True
    return False


def _migrate_config(cfg):
    """Make an existing config.json safe and complete.

    Three repairs, all non-destructive:
      1. If a provider's key_env holds a literal secret (a pasted key instead
         of a variable name), move that value into .env under a proper name
         and keep only the name in config.json.
      2. Fix known-broken base URLs (Gemini needs /v1beta/openai).
      3. Give every provider a capabilities list so the settings page can
         only offer it for jobs it supports.
    """
    notes = []
    changed = False
    for p in cfg.get("providers", []):
        if _normalize_base_url(p):
            changed = True
            notes.append(
                "آدرس ارائه‌دهندهٔ «%s» به %s اصلاح شد."
                % (p.get("name") or p.get("id"), p.get("base_url"))
            )
        key_env = (p.get("key_env") or "").strip()
        if key_env and not env_name_is_valid(key_env):
            name = suggest_env_name(p)
            save_env_value(name, key_env)
            p["key_env"] = name
            changed = True
            notes.append(
                "کلید ارائه‌دهندهٔ «%s» از config.json به .env منتقل شد (%s)."
                % (p.get("name") or p.get("id"), name)
            )
        caps = p.get("capabilities")
        if not isinstance(caps, list) or not caps:
            p["capabilities"] = _infer_capabilities(p)
            changed = True
        else:
            clean = [c for c in caps if c in CAPABILITIES]
            if clean != caps:
                p["capabilities"] = clean or ["chat"]
                changed = True

    tts_api = cfg.get("tts_api")
    if isinstance(tts_api, dict) and "voice" not in tts_api:
        # Gemini voices are names like "Kore"; the field is shared, so only
        # fill it when absent rather than overwrite a real choice.
        tts_api["voice"] = "alloy"
        changed = True

    # A chain of extra API models per audio stage. Older configs only knew a
    # single API entry plus the local engine; an explicit empty list keeps the
    # settings page's «زنجیرهٔ جایگزینی» section valid without changing output.
    for section_key in ("stt_api", "tts_api"):
        section = cfg.get(section_key)
        if isinstance(section, dict) and not isinstance(section.get("fallbacks"), list):
            section["fallbacks"] = []
            changed = True

    # One-time upgrade: Gemini's native API can now do audio, so a config
    # written when only chat was allowed gets STT/TTS too. Guarded by the
    # version so a later deliberate choice is not overwritten on every start.
    try:
        version = int(cfg.get("version") or 1)
    except Exception:
        version = 1
    if version < 2:
        for p in cfg.get("providers", []):
            if not _is_google(p):
                continue
            caps = p.get("capabilities") or []
            missing = [c for c in ("chat", "stt", "tts") if c not in caps]
            if missing:
                p["capabilities"] = list(dict.fromkeys(list(caps) + missing))
                changed = True
                notes.append(
                    "قابلیت‌های صوتی «%s» فعال شد (مسیر بومی Google)."
                    % (p.get("name") or p.get("id"))
                )
        cfg["version"] = 2
        changed = True

    # Version 3: providers whose endpoint has a native realtime/live API get
    # the "live" capability, so the settings page can offer them for a call.
    if version < 3:
        for p in cfg.get("providers", []):
            preset = _preset_for_provider(p)
            if not preset or "live" not in preset.get("capabilities", []):
                continue
            caps = p.get("capabilities") or []
            if "live" not in caps:
                p["capabilities"] = list(dict.fromkeys(list(caps) + ["live"]))
                changed = True
                notes.append(
                    "قابلیت مکالمهٔ لایو برای «%s» فعال شد."
                    % (p.get("name") or p.get("id"))
                )
        cfg["version"] = 3
        changed = True

    # A Gemini provider with an empty audio model is unusable even though the
    # capability exists. Fill the verified defaults when the field is empty;
    # an explicit model is never overwritten.
    _OPENAI_VOICES = {"alloy", "echo", "fable", "onyx", "nova", "shimmer"}
    _defaults = (
        ("stt_api", "gemini-3.5-transcribe", None),
        ("tts_api", "gemini-3.8-flash-tts", "Kore"),
    )
    for section_key, default_model, default_voice in _defaults:
        section = cfg.get(section_key)
        if not isinstance(section, dict):
            continue
        provider = None
        for p in cfg.get("providers", []):
            if p.get("id") == section.get("provider"):
                provider = p
                break
        if provider is None or not _is_google(provider):
            continue
        if not (section.get("model") or "").strip():
            section["model"] = default_model
            changed = True
            notes.append(
                "مدل %s برای Gemini روی %s تنظیم شد."
                % ("شنیدن" if section_key == "stt_api" else "گفتن", default_model)
            )
        if default_voice:
            voice = (section.get("voice") or "").strip()
            if not voice or voice.lower() in _OPENAI_VOICES:
                section["voice"] = default_voice
                changed = True
                notes.append("صدای Gemini روی %s تنظیم شد." % default_voice)

    # tiny-ava is now chosen from the local-voice dropdown («صدای اصلی»),
    # not from a separate speak mode. Fold the old mode into the new shape.
    stages = cfg.get("stages")
    if isinstance(stages, dict) and stages.get("speak") == "tinyava":
        stages["speak"] = "local"
        tts_cfg = cfg.setdefault("tts", {})
        tts_cfg["primary"] = "tinyava"
        changed = True
        notes.append(
            "حالت گفتن از «tinyava» به «لوکال» منتقل شد؛ صدای لوکال tiny-ava است."
        )

    return changed, notes


def load_config():
    """Load config.json, creating it from defaults on first run."""
    if not os.path.exists(CONFIG_PATH):
        save_config(DEFAULT_CONFIG)
        return json.loads(json.dumps(DEFAULT_CONFIG))
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    # Fill in any keys missing from older configs.
    changed = False
    for key, value in DEFAULT_CONFIG.items():
        if key not in cfg:
            cfg[key] = value
            changed = True
    migrated, notes = _migrate_config(cfg)
    changed = changed or migrated
    if changed:
        save_config(cfg)
        # A pre-migration backup could itself contain a pasted secret, so
        # keep a sanitized snapshot instead of the raw original.
        try:
            with open(CONFIG_BACKUP, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
        except Exception:
            LOG.warning("could not write config.json.bak")
    for note in notes:
        LOG.warning("%s", note)
    return cfg


def save_config(cfg):
    """Save config.json (never contains secrets)."""
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def load_env():
    """Read .env into a dict. Missing file returns an empty dict."""
    env = {}
    if not os.path.exists(ENV_PATH):
        return env
    with open(ENV_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key:
                env[key] = value
    return env


def save_env_value(key, value):
    """Set one KEY=VALUE line in .env, keeping the other lines."""
    lines = []
    if os.path.exists(ENV_PATH):
        with open(ENV_PATH, "r", encoding="utf-8") as f:
            lines = [ln.rstrip("\n") for ln in f]
    out = []
    done = False
    for ln in lines:
        if ln.strip().startswith(key + "="):
            out.append("%s=%s" % (key, value))
            done = True
        else:
            out.append(ln)
    if not done:
        out.append("%s=%s" % (key, value))
    with open(ENV_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")


def delete_env_value(key):
    """Remove one KEY line from .env."""
    if not os.path.exists(ENV_PATH):
        return
    with open(ENV_PATH, "r", encoding="utf-8") as f:
        lines = [ln.rstrip("\n") for ln in f]
    kept = [ln for ln in lines if not ln.strip().startswith(key + "=")]
    with open(ENV_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(kept) + ("\n" if kept else ""))


def mask_key(value):
    """Mask an API key for display: first 4 chars + dots + last 4 chars.

    Returns "" when no key is set. The full value is never returned.
    """
    if not value:
        return ""
    if len(value) <= 8:
        return "••••••••"
    return value[:4] + "••••" + value[-4:]


def ensure_dirs():
    """Create the runtime folders the app needs."""
    for d in (DATA_DIR, MODELS_DIR, AUDIO_DIR):
        os.makedirs(d, exist_ok=True)
