"""Disk cache for synthesized sentences.

Answers are spoken one sentence at a time. Short, repeated sentences
(«باشه»، «حتماً»، «سلام») were synthesized from scratch on every turn —
0.3–1.2 s of work for audio we already had on disk. This module keeps the
wav files under ``data/tts_cache`` keyed by a hash of the sentence, the
engine that produced it, and the voice settings.

Design notes:
  * The key includes the *engine* ("api", "piper", "ava"), so a Piper file
    is never served for an API turn and vice versa. If the API is down and
    "auto" falls back to Piper, the Piper file is cached under "piper";
    when the API recovers, the "api" lookup simply misses and synthesizes.
  * The voice signature includes ``tts.primary`` and the API model/voice,
    so changing the voice invalidates old entries without a manual clear.
  * Files are pruned to ``MAX_FILES`` by modification time.
"""

import hashlib
import os
import shutil

import config_store

CACHE_DIR = os.path.join(config_store.DATA_DIR, "tts_cache")
MAX_FILES = 400


def _norm(text):
    return " ".join((text or "").split())


def _voice_signature(cfg):
    tts_cfg = cfg.get("tts") or {}
    api = cfg.get("tts_api") or {}
    return "|".join(
        [
            str(tts_cfg.get("primary", "ava")),
            str(api.get("provider") or ""),
            str(api.get("model") or ""),
            str(api.get("voice") or ""),
            str(api.get("base_url") or ""),
        ]
    )


def cache_key(text, engine, cfg):
    """Stable key for one sentence + engine + voice settings."""
    raw = "\x1f".join([_norm(text), str(engine), _voice_signature(cfg)])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def path_for(text, engine, cfg):
    return os.path.join(CACHE_DIR, "%s.wav" % cache_key(text, engine, cfg))


def engine_order(cfg):
    """Engines worth checking, in the order :func:`tts.synthesize` would try."""
    import tts

    stage = (cfg.get("stages") or {}).get("speak", "local")
    primary = (cfg.get("tts") or {}).get("primary", "ava")
    local = ["ava", "piper"] if primary == "ava" else ["piper"]
    if stage == "api":
        return ["api"]
    if stage == "auto":
        # Mirrors tts.synthesize: during an API cooldown the local voice wins.
        if tts.piper_status()["ready"] and tts._api_in_cooldown():
            return local
        return ["api"] + local
    return local


def lookup(text, cfg):
    """Return ``(path, engine)`` for a cached sentence, or ``None``."""
    if not _norm(text):
        return None
    for engine in engine_order(cfg):
        path = path_for(text, engine, cfg)
        try:
            if os.path.getsize(path) > 44:  # more than a bare WAV header
                return path, engine
        except OSError:
            continue
    return None


def store(text, engine, cfg, wav_path):
    """Copy a freshly synthesized wav into the cache. Returns the cache path."""
    if not _norm(text) or not engine:
        return None
    try:
        if os.path.getsize(wav_path) <= 44:
            return None
    except OSError:
        return None
    os.makedirs(CACHE_DIR, exist_ok=True)
    dest = path_for(text, engine, cfg)
    tmp = dest + ".tmp"
    shutil.copyfile(wav_path, tmp)
    os.replace(tmp, dest)
    _prune()
    return dest


def stats():
    """File count and total bytes, for ``/api/status``."""
    try:
        names = [n for n in os.listdir(CACHE_DIR) if n.endswith(".wav")]
    except OSError:
        return {"files": 0, "bytes": 0}
    total = 0
    for name in names:
        try:
            total += os.path.getsize(os.path.join(CACHE_DIR, name))
        except OSError:
            pass
    return {"files": len(names), "bytes": total}


def clear():
    """Delete every cached wav. Returns how many files were removed."""
    try:
        names = [n for n in os.listdir(CACHE_DIR) if n.endswith(".wav")]
    except OSError:
        return 0
    for name in names:
        try:
            os.remove(os.path.join(CACHE_DIR, name))
        except OSError:
            pass
    return len(names)


def _prune():
    try:
        entries = [
            (os.path.getmtime(os.path.join(CACHE_DIR, n)), n)
            for n in os.listdir(CACHE_DIR)
            if n.endswith(".wav")
        ]
    except OSError:
        return
    if len(entries) <= MAX_FILES:
        return
    entries.sort()
    for _, name in entries[: len(entries) - MAX_FILES]:
        try:
            os.remove(os.path.join(CACHE_DIR, name))
        except OSError:
            pass
