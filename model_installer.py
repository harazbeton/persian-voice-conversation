"""In-app model installation.

The app itself downloads and installs the local models into its own
models/ folder — there is no separate manual install. Downloads run in a
background thread and report progress to data/install_status.json, which
the Settings page polls.

Local listening models come from model_catalog.py; the user picks one and
only that one is downloaded. Every install writes a manifest.json next to
the weights so check_updates() can compare the local copy with the repo.
  - Shenava Koochik v1.0 (STT): model.onnx + tokens.txt + persian_itn.py
    from Reza2kn/Shenava-Koochik-v1.0-sherpa-onnx (~440 MB).
  - Shenava Rizeh v1.5 (STT): .tzf + silero_vad.onnx + the tinyasr WASM
    engine (~35 MB). A different runtime, not an ONNX bundle.
  - Piper Mana (TTS): fa_IR-mana-medium.onnx + .onnx.json (~63.5 MB).
  - Ava-82M (TTS, experimental): weights + the repo's ava_tts wheel.
"""

import json
import logging
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

import config_store
import model_catalog
import ava_engine

LOG = logging.getLogger("voice.install")

STATUS_PATH = os.path.join(config_store.DATA_DIR, "install_status.json")
HF_API = "https://huggingface.co/api/models"
HF_RESOLVE = "https://huggingface.co/%s/resolve/main/%s"

# Backwards-compatible aliases for the original Shenava bundle.
SHENAVA_REPO = model_catalog.get(model_catalog.KOCHIK)["repo"]
SHENAVA_FILES = [
    (item["name"], item["min_size"])
    for item in model_catalog.get(model_catalog.KOCHIK)["files"]
]
PIPER_REPO = "MahtaFetrat/Mana-Persian-Piper"
PIPER_FILES = [
    ("fa_IR-mana-medium.onnx", 63000000),
    ("fa_IR-mana-medium.onnx.json", 7000),
]
AVA_REPO = "xmanii/Ava-82M"
AVA_CARD = "https://huggingface.co/xmanii/Ava-82M"

_updates_cache = {}
_updates_at = 0.0
UPDATES_TTL = 600

_lock = threading.Lock()
_status = {}


def _load_status():
    global _status
    if os.path.exists(STATUS_PATH):
        try:
            with open(STATUS_PATH, "r", encoding="utf-8") as f:
                _status = json.load(f)
                return
        except Exception:
            pass
    _status = {
        "shenava": {"state": "unknown", "detail": ""},
        "piper": {"state": "unknown", "detail": ""},
        "ava": {"state": "unknown", "detail": ""},
    }


def get_status():
    with _lock:
        _load_status()
        return json.loads(json.dumps(_status))


def _set_status(which, state, detail=""):
    with _lock:
        _load_status()
        _status[which] = {"state": state, "detail": detail}
        os.makedirs(os.path.dirname(STATUS_PATH), exist_ok=True)
        with open(STATUS_PATH, "w", encoding="utf-8") as f:
            json.dump(_status, f, ensure_ascii=False, indent=2)


def _download(url, dest, min_size=0, progress_cb=None):
    """Download a file with retries, resuming a partial ``.part`` file.

    Models are 35–438 MB. Without Range a dropped connection restarts from
    zero; with it, the next attempt continues where the last one stopped
    (the pattern vajin uses for its 3 GB model). Servers that ignore Range
    (or answer 200 instead of 206) are handled by restarting from zero.
    """
    part = dest + ".part"
    last_error = None
    for attempt in range(3):
        try:
            offset = os.path.getsize(part) if os.path.exists(part) else 0
            headers = {
                "User-Agent": "voice-app/1.0",
                "Accept-Encoding": "identity",
            }
            if offset:
                headers["Range"] = "bytes=%d-" % offset
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=120) as resp:
                status = getattr(resp, "status", 200) or 200
                if offset and status != 206:
                    # The server sent the whole file: start over.
                    offset = 0
                length = int(resp.headers.get("Content-Length") or 0)
                total = offset + length if (length and status == 206) else length
                got = offset
                with open(part, "ab" if offset else "wb") as f:
                    while True:
                        chunk = resp.read(1024 * 256)
                        if not chunk:
                            break
                        f.write(chunk)
                        got += len(chunk)
                        if progress_cb:
                            progress_cb(got, total)
            if got < min_size:
                raise IOError("دانلود ناقص است (%d بایت)" % got)
            os.replace(part, dest)
            return got
        except urllib.error.HTTPError as e:
            if e.code == 416:
                # The .part file is at or past the end; it is unusable as a
                # resume point, so drop it and fetch cleanly next time.
                try:
                    os.remove(part)
                except OSError:
                    pass
            last_error = e
            LOG.warning("download attempt %d of %s failed: %s", attempt + 1, url, e)
            time.sleep(2)
        except Exception as e:
            last_error = e
            LOG.warning("download attempt %d of %s failed: %s", attempt + 1, url, e)
            time.sleep(2)
    raise IOError("دانلود %s ممکن نشد: %s" % (url, last_error))


def _list_repo_files(repo):
    """List a HuggingFace repo's files (names only, no file contents)."""
    req = urllib.request.Request(
        "%s/%s" % (HF_API, repo), headers={"User-Agent": "voice-app/1.0"}
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return [s.get("rfilename", "") for s in data.get("siblings", [])]


def _repo_info(repo):
    """Remote metadata for a HuggingFace repo (sha, lastModified, sizes)."""
    req = urllib.request.Request(
        "%s/%s?blobs=true" % (HF_API, repo),
        headers={"User-Agent": "voice-app/1.0"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _manifest_path(model):
    return os.path.join(model_catalog.model_dir(model), "manifest.json")


def _read_manifest(model):
    try:
        with open(_manifest_path(model), "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _write_manifest(model, remote=None):
    state = model_catalog.installed(model)
    sizes = {}
    for item in model["files"]:
        path = os.path.join(model_catalog.model_dir(model), item["name"])
        sizes[item["name"]] = os.path.getsize(path) if os.path.exists(path) else 0
    manifest = {
        "id": model["id"],
        "repo": model["repo"],
        "repo_sha": (remote or {}).get("sha", ""),
        "last_modified": (remote or {}).get("lastModified", ""),
        "files": sizes,
        "installed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    os.makedirs(model_catalog.model_dir(model), exist_ok=True)
    with open(_manifest_path(model), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    return manifest


def install_local_model(model_id):
    """Download the files of one local STT model into models/<dir>/."""
    model = model_catalog.get(model_id)
    if model is None:
        raise ValueError("مدل ناشناخته: %s" % model_id)
    _set_status(model["id"], "downloading", "در حال دانلود %s…" % model["name"])
    dest_dir = model_catalog.model_dir(model)
    os.makedirs(dest_dir, exist_ok=True)
    try:
        for item in model["files"]:
            dest = os.path.join(dest_dir, item["name"])
            if os.path.exists(dest) and os.path.getsize(dest) >= item["min_size"]:
                continue
            _download(
                model_catalog.file_url(model, item["name"]),
                dest,
                min_size=item["min_size"],
            )
        state = model_catalog.installed(model)
        if not state["ready"]:
            missing = [f for f, ok in state["files"].items() if not ok]
            raise IOError("فایل‌های ناقص: %s" % ", ".join(missing))
        remote = None
        try:
            remote = _repo_info(model["repo"])
        except Exception as e:  # metadata is optional; the files are installed
            LOG.warning("could not record repo sha for %s: %s", model_id, e)
        _write_manifest(model, remote)
        _set_status(model["id"], "ready", "مدل %s آماده است." % model["name"])
        active = model_catalog.active_id(config_store.load_config())
        if active == model["id"]:
            import stt

            stt.reset_local()
            threading.Thread(target=stt.warm_local, daemon=True).start()
    except Exception as e:
        _set_status(model["id"], "failed", str(e))


def install_shenava():
    """Download the default Shenava model (kept for older callers)."""
    install_local_model(model_catalog.DEFAULT)


def install_piper():
    """Download the Piper Mana voice into models/piper/."""
    _set_status("piper", "downloading", "در حال دانلود صدای Piper…")
    dest_dir = os.path.join(config_store.MODELS_DIR, "piper")
    os.makedirs(dest_dir, exist_ok=True)
    try:
        for name, min_size in PIPER_FILES:
            dest = os.path.join(dest_dir, name)
            if os.path.exists(dest) and os.path.getsize(dest) >= min_size:
                continue
            url = HF_RESOLVE % (PIPER_REPO, name)
            _download(url, dest, min_size=min_size)
        _set_status("piper", "ready", "صدای Piper آماده است.")
    except Exception as e:
        _set_status("piper", "failed", str(e))


def install_ava():
    """Download Ava-82M weights and attempt the runtime setup.

    Best-effort only: the weights (model.pth, config.json) and the repo's
    own ava_tts wheel are downloaded, then the wheel is installed with pip.
    Any failure leaves Ava "pending" — the app keeps working with Piper,
    and Settings shows the model-card link.

    On Python 3.13+ the runtime cannot be installed at all (the wheel pins
    numpy 1.26.4 and sentencepiece 0.2.0, which have no 3.13 wheels), so the
    status is set to "unavailable" with the reason instead of downloading
    320 MB that would never be usable.
    """
    blocker = ava_engine.install_blocker()
    if blocker:
        _set_status("ava", "unavailable", "%s صفحهٔ مدل: %s" % (blocker, AVA_CARD))
        return
    _set_status("ava", "downloading", "در حال دانلود فایل‌های Ava…")
    dest_dir = os.path.join(config_store.MODELS_DIR, "ava-82m")
    os.makedirs(dest_dir, exist_ok=True)
    try:
        files = _list_repo_files(AVA_REPO)
        wanted = [f for f in files if f in ("model.pth", "config.json")]
        wheels = sorted([f for f in files if f.startswith("ava_tts-") and f.endswith(".whl")])
        if wheels:
            wanted.append(wheels[-1])
        if "model.pth" not in wanted:
            raise IOError("فایل model.pth در مخزن Ava پیدا نشد.")
        for name in wanted:
            dest = os.path.join(dest_dir, os.path.basename(name))
            if os.path.exists(dest) and os.path.getsize(dest) > 1000:
                continue
            _download(HF_RESOLVE % (AVA_REPO, name), dest, min_size=1000)
        wheel = os.path.join(dest_dir, os.path.basename(wheels[-1])) if wheels else None
        if wheel:
            _set_status("ava", "installing", "در حال نصب زمان‌اجرای Ava…")
            proc = subprocess.run(
                [sys.executable, "-m", "pip", "install", wheel],
                capture_output=True,
                text=True,
                timeout=900,
            )
            if proc.returncode != 0:
                tail = ((proc.stderr or "") + "\n" + (proc.stdout or "")).strip()
                raise IOError(
                    "نصب زمان‌اجرای Ava ممکن نشد: %s — صفحهٔ مدل: %s"
                    % (tail[-400:] or "خطای نامشخص", AVA_CARD)
                )
        _set_status("ava", "ready", "فایل‌های Ava دانلود شدند. پیش از استفاده، دکمهٔ «تست Ava» را بزن.")
    except Exception as e:
        _set_status("ava", "pending", "%s صفحهٔ مدل: %s" % (e, AVA_CARD))


def start_install(which):
    """Start an install in the background.

    which: a model id from model_catalog, "shenava" (the default listening
    model), "piper", "ava", or "all".
    """
    if which in ("shenava", "stt", "listen"):
        which = model_catalog.DEFAULT
    if which == "ava":
        blocker = ava_engine.install_blocker()
        if blocker:
            raise ValueError(blocker)
    if model_catalog.get(which):
        funcs = [lambda: install_local_model(which)]
    else:
        funcs = {
            "piper": [install_piper],
            "ava": [install_ava],
            "all": [lambda: install_local_model(model_catalog.DEFAULT), install_piper],
        }.get(which)
    if not funcs:
        raise ValueError("نامشخص: %s" % which)

    def run():
        for fn in funcs:
            fn()

    t = threading.Thread(target=run, daemon=True)
    t.start()
    return True


def _runtime_ready(entry):
    """Can this model's runtime actually run here? (cheap, no heavy import)"""
    import importlib.util
    import shutil

    runtime = entry.get("runtime")
    if runtime == "sherpa-onnx":
        if importlib.util.find_spec("sherpa_onnx") is None:
            return False, "sherpa-onnx نصب نیست (pip install sherpa-onnx)."
        return True, ""
    if runtime == "tinyasr":
        if shutil.which("node") is None:
            return False, "Node.js برای اجرای tinyasr پیدا نشد."
        return True, ""
    if runtime == "onnx":
        if importlib.util.find_spec("onnxruntime") is None:
            return False, "onnxruntime نصب نیست (pip install onnxruntime)."
        return True, ""
    return True, ""


def describe(cfg=None):
    """Catalogue entries plus the active local model (UI-ready)."""
    if cfg is None:
        cfg = config_store.load_config()
    items = model_catalog.describe(cfg)
    for item in items:
        entry = model_catalog.get(item["id"]) or {}
        ok, detail = _runtime_ready(entry)
        item["runtime_ok"] = ok
        item["runtime_detail"] = detail
    return items


def check_updates(force=False):
    """Compare installed files with the upstream repo.

    Uses the HuggingFace repo sha. For Rizeh the tinyasr WASM commit is not
    tracked by the model repo, so the model sha is the signal. The first check
    of an install without a manifest records the current remote sha instead of
    reporting a false update. Cached for 10 minutes.
    """
    global _updates_cache, _updates_at
    now = time.time()
    if not force and _updates_cache and now - _updates_at < UPDATES_TTL:
        return _updates_cache

    out = {"checked_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "models": {}}
    for model in model_catalog.all_models():
        state = model_catalog.installed(model)
        entry = {
            "id": model["id"],
            "name": model["name"],
            "installed": state["ready"],
            "update": False,
            "detail": "",
        }
        if not state["ready"]:
            entry["detail"] = "نصب نشده است."
            out["models"][model["id"]] = entry
            continue
        manifest = _read_manifest(model)
        try:
            remote = _repo_info(model["repo"])
        except Exception as e:
            entry["detail"] = "بررسی مخزن ممکن نشد: %s" % e
            out["models"][model["id"]] = entry
            continue
        remote_sha = remote.get("sha") or ""
        local_sha = manifest.get("repo_sha") or ""
        if not local_sha:
            manifest = _write_manifest(model, remote)
            local_sha = remote_sha
        changed = bool(remote_sha and local_sha and remote_sha != local_sha)
        entry.update(
            {
                "local_sha": local_sha,
                "remote_sha": remote_sha,
                "last_modified": remote.get("lastModified") or "",
                "update": changed,
                "detail": "نسخهٔ تازه‌تر موجود است." if changed else "به‌روز است.",
            }
        )
        out["models"][model["id"]] = entry

    _updates_cache = out
    _updates_at = now
    return out


def refresh_status_from_disk():
    """Re-check what is actually on disk and update the status file."""
    import stt
    import tts
    import ava_engine

    for model in model_catalog.all_models():
        state = model_catalog.installed(model)
        _set_status(
            model["id"],
            "ready" if state["ready"] else "missing",
            "نصب شده" if state["ready"] else "هنوز نصب نشده است",
        )

    # "shenava" stays as an alias for the active listening model so the
    # readiness code and older UI keep working after the model switch.
    active = model_catalog.active_id(config_store.load_config())
    active_model = model_catalog.get(active)
    active_state = model_catalog.installed(active_model)
    _set_status(
        "shenava",
        "ready" if active_state["ready"] else "missing",
        "%s: %s"
        % (
            active_model["name"],
            "نصب شده" if active_state["ready"] else "هنوز نصب نشده است",
        ),
    )

    p = tts.piper_status()
    _set_status("piper", "ready" if p["ready"] else "missing",
                "نصب شده" if p["ready"] else "هنوز نصب نشده است")
    a = ava_engine.status()
    if a["ready"]:
        _set_status("ava", "ready", "فایل‌ها و زمان‌اجرا آماده‌اند.")
    elif a.get("blocked"):
        _set_status(
            "ava",
            "unavailable",
            "%s صفحهٔ مدل: %s" % (a["reason"], a["model_card"]),
        )
    elif a["weights"]:
        _set_status("ava", "pending", "فایل‌ها دانلود شده‌اند؛ زمان‌اجرا نصب نشده است.")
    else:
        _set_status("ava", "missing", "هنوز نصب نشده است")
