"""Model catalog for locally installed ASR/TTS models.

This module is the single source of truth for which local models exist,
where their files live, and which one is active. These tests do not touch the
network or the real models folder.
"""

import os
import config_store

# Model ID constants
KOCHIK = "shenava-koochik-1.0"
RIZEH = "shenava-rizeh-1.5"
TINY_AVA_V2 = "tiny-ava-v2"
DEFAULT = KOCHIK

# Tiny-ava WASM sidecar URL (Node.js tinyasr runner)
TINYASR_WASM_URL = (
    "https://raw.githubusercontent.com/Reza2kn/Shenava-Rizeh-v1.5/main/tinyasr.wasm"
)


# ----------------------------------------------------------------------
# Catalog entries
# ----------------------------------------------------------------------

MODEL_CATALOG = [
    {
        "id": KOCHIK,
        "name": "Shenava Koochik v1.0",
        "description": "FastConformer streaming ASR (sherpa-onnx), 438 MB",
        "repo": "Reza2kn/Shenava-Koochik-v1.0-sherpa-onnx",
        "dir": "shenava",
        "runtime": "sherpa-onnx",
        "license": "Apache-2.0",
        "size_mb": 438,
        "platform": "CPU",
        "capabilities": ["stt", "streaming", "farsi"],
        "streaming": True,
        "files": [
            {"name": "model.onnx", "min_size": 430000000},
            {"name": "tokens.txt", "min_size": 100},
            {"name": "persian_itn.py", "min_size": 100},
        ],
        "manifest_files": ["manifest.json"],
    },
    {
        "id": RIZEH,
        "name": "Shenava Rizeh v1.5",
        "description": "Zipformer2 transducer ASR (tinyasr/WASM), 35 MB",
        "repo": "Reza2kn/Shenava-Rizeh-v1.5",
        "dir": "shenava-rizeh-1.5",
        "runtime": "tinyasr",
        "license": "GPL-3.0",
        "size_mb": 35,
        "platform": "CPU",
        "capabilities": ["stt", "streaming", "farsi", "tinyasr"],
        "streaming": True,
        "files": [
            {"name": "shenava-rizeh-v1.5.tzf", "min_size": 34000000},
            {"name": "tinyasr.wasm", "min_size": 1000000},
        ],
        "manifest_files": ["manifest.json"],
    },
    {
        "id": TINY_AVA_V2,
        "name": "tiny-ava v2",
        "description": "8.2M parameter bilingual (Persian/English) TTS model",
        "repo": "mehdi-hf/tiny-ava",
        "dir": "tinyava",
        "runtime": "onnx",
        "license": "CC BY 4.0",
        "size_mb": 34,
        "platform": "CPU",
        "capabilities": ["tts", "bilingual", "farsi", "english", "tiny-voca"],
        "streaming": False,
        "files": [
            {"name": "tiny-ava-v2.onnx", "min_size": 34000000},
            {"name": "g2p_encoder.onnx", "min_size": 3000000},
            {"name": "g2p_decoder.onnx", "min_size": 5000000},
        ],
        "manifest_files": ["manifest.json"],
    },
]


# Map model ID -> catalog entry
_MODEL_MAP = {m["id"]: m for m in MODEL_CATALOG}


# ----------------------------------------------------------------------
# Helper functions
# ----------------------------------------------------------------------
def all_models():
    """Return the full catalog (list of dicts)."""
    return list(MODEL_CATALOG)


def get(model_id):
    """Return the catalog entry for ``model_id``, or ``None`` if unknown."""
    return _MODEL_MAP.get(model_id)


def active_id(cfg=None):
    """Return the active local listening model ID, falling back to DEFAULT."""
    if cfg is None:
        import json

        cfg = json.load(
            open(os.path.join(config_store.BASE_DIR, "config.json"), encoding="utf-8")
        )
    local = (cfg.get("stt") or {}).get("local_model", "")
    if local in _MODEL_MAP:
        return local
    return DEFAULT


def file_url(model, filename):
    """Build a download URL for a file inside a model repo.

    For tinyasr.wasm (Rizeh), returns the raw GitHub URL instead. Tiny-ava
    splits its sources: the ONNX model lives under ``onnx/`` in the HuggingFace
    repo, while the G2P files come from the GitHub repo at mallahyari/tiny-ava.
    """
    if "repo" not in model:
        return ""
    if model["id"] == RIZEH and filename == "tinyasr.wasm":
        return TINYASR_WASM_URL
    if model["id"] == TINY_AVA_V2:
        tinyava_urls = {
            "tiny-ava-v2.onnx": (
                "https://huggingface.co/mehdi-hf/tiny-ava/resolve/main/onnx/"
                "tiny-ava-v2.onnx"
            ),
            "g2p_encoder.onnx": (
                "https://raw.githubusercontent.com/mallahyari/tiny-ava/main/"
                "demo/assets/g2p/g2p_encoder.onnx"
            ),
            "g2p_decoder.onnx": (
                "https://raw.githubusercontent.com/mallahyari/tiny-ava/main/"
                "demo/assets/g2p/g2p_decoder.onnx"
            ),
        }
        if filename in tinyava_urls:
            return tinyava_urls[filename]
    return (
        "https://huggingface.co/%s/resolve/main/%s"
        % (model["repo"], filename)
    )


def model_dir(model):
    """Return the absolute on-disk directory for a model entry."""
    if isinstance(model, str):
        model = _MODEL_MAP[model]
    return os.path.join(config_store.MODELS_DIR, model["dir"])


def _manifest_path(model):
    return os.path.join(model_dir(model), "manifest.json")


def installed(model):
    """Check whether all required files are present and large enough.
    
    Returns a dict::
    
        {"ready": bool, "files": {name: bool}, "bytes": int, "path": dir}
    """
    if isinstance(model, str):
        model = _MODEL_MAP[model]
    if model is None:
        return {"ready": False, "files": {}, "bytes": 0, "path": None}
    d = model_dir(model)
    files = {}
    total = 0
    all_ok = True
    for item in model["files"]:
        path = os.path.join(d, item["name"])
        exists = os.path.exists(path)
        size = os.path.getsize(path) if exists else 0
        ok = exists and size >= item["min_size"]
        files[item["name"]] = ok
        if not ok:
            all_ok = False
        total += size
    # Also count manifest files but don't gate readiness on them.
    manifest_path = _manifest_path(model)
    manifest_size = os.path.getsize(manifest_path) if os.path.exists(manifest_path) else 0
    total += manifest_size
    return {
        "ready": all_ok,
        "files": files,
        "bytes": total,
        "path": d,
    }


def describe(cfg):
    """Return a list of dicts with install status for the UI."""
    items = []
    active = active_id(cfg)
    for entry in MODEL_CATALOG:
        mid = entry["id"]
        state = installed(entry)
        items.append(
            {
                "id": mid,
                "name": entry["name"],
                "description": entry["description"],
                "runtime": entry.get("runtime"),
                "license": entry.get("license"),
                "size_mb": entry.get("size_mb"),
                "streaming": entry.get("streaming", False),
                "capabilities": entry.get("capabilities"),
                "kind": "stt" if "stt" in (entry.get("capabilities") or []) else "tts",
                "installed": state["ready"],
                "active": mid == active,
            }
        )
    return items


# Map model ID -> catalog entry
_MODEL_MAP = {m["id"]: m for m in MODEL_CATALOG}