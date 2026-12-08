"""Ava-82M adapter (experimental, unverified).

Ava-82M (xmanii/Ava-82M, a Kokoro-82M Persian fine-tune) is the primary TTS
because natural voice matters most, but its runtime setup could not be
verified on this machine: the model card's install instructions are not
reproducible here, and the pinned Kokoro fork it needs was never installed
or tested here. So this adapter is deliberately defensive:

  - It never crashes the app. Any failure raises AvaUnavailable with a
    clear message and the model-card link, and the caller falls back to
    Piper automatically.
  - It never guesses a Python API. It probes the installed `ava_tts` tool's
    own `--help` output and only uses the `--text` / `--output` flags when
    the tool itself advertises them. When the interface is unknown, it
    reports that instead of guessing.
  - The model installer (model_installer.py) downloads the weights
    (model.pth, config.json) and the repo's own ava_tts wheel and attempts
    the install. If any step fails, Ava stays "pending" and Piper is used.
"""

import importlib.util
import os
import subprocess
import sys

import config_store

MODEL_CARD_URL = "https://huggingface.co/xmanii/Ava-82M"
AVA_DIR = os.path.join(config_store.MODELS_DIR, "ava-82m")

# Why the runtime cannot be installed on this interpreter (verified 2026-12-04).
# The ava_tts 0.2.0 wheel pins numpy==1.26.4 and sentencepiece==0.2.0. NumPy
# 1.26 supports Python 3.9-3.12 only, and sentencepiece only ships 3.13 wheels
# from 0.2.1 on. On 3.13 pip therefore falls back to building both from source,
# which needs an MSVC/gcc toolchain that this machine does not have; the whole
# install aborts and Ava stays "pending" (weights on disk, runtime missing).
AVA_MIN_BAD_PYTHON = (3, 13)


class AvaUnavailable(Exception):
    """Ava cannot synthesize right now; the caller must fall back to Piper."""

    pass


def install_blocker(version=None):
    """Reason the pip install cannot work here, or "" when it can.

    `version` is a (major, minor) tuple; it defaults to the running interpreter
    and is injectable so the check can be tested on any machine.
    """
    version = tuple(version or sys.version_info[:2])
    if version >= AVA_MIN_BAD_PYTHON:
        return (
            "Ava روی Python %d.%d نصب نمی‌شود: وابستگی‌های پین‌شدهٔ "
            "numpy==1.26.4 و sentencepiece==0.2.0 برای این نسخه wheel ندارند و "
            "ساخت از سورس به کامپایلر C نیاز دارد که روی این سیستم نیست. "
            "برای Ava به یک محیط Python 3.12 نیاز است."
            % version
        )
    return ""


def status():
    """Return Ava's install state without importing anything heavy."""
    weights = os.path.exists(os.path.join(AVA_DIR, "model.pth"))
    wheel = importlib.util.find_spec("ava_tts") is not None
    ready = weights and wheel
    reason = "" if ready else install_blocker()
    return {
        "weights": weights,
        "runtime": wheel,
        "ready": ready,
        "blocked": bool(reason),
        "reason": reason,
        "model_card": MODEL_CARD_URL,
    }


def _probe_cli():
    """Ask the installed ava_tts tool for its own help text.

    Returns (ok, detail): ok is True only when the help advertises a
    --text/--output style synthesis command. Never raises.
    """
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "ava_tts", "--help"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        help_text = (proc.stdout or "") + "\n" + (proc.stderr or "")
    except Exception as e:
        return False, "اجرای ava_tts ممکن نشد: %s" % e
    if proc.returncode != 0 and not help_text.strip():
        return False, "ava_tts خطا داد و راهنما برنگرداند."
    low = help_text.lower()
    if "--text" in low and ("--output" in low or "-o" in low):
        return True, help_text
    return False, "رابط خط فرمان Ava شناخته نشد."


def synthesize(text, out_wav):
    """Synthesize Persian text with Ava. Raises AvaUnavailable on any problem."""
    st = status()
    if not st["weights"]:
        raise AvaUnavailable(
            "فایل‌های مدل Ava دانلود نشده‌اند. از تنظیمات، بخش مدل‌ها، نصب Ava را بزن. "
            "صفحهٔ مدل: %s" % MODEL_CARD_URL
        )
    if not st["runtime"]:
        raise AvaUnavailable(
            "زمان‌اجرای Ava نصب نشده است. نصب آن را از تنظیمات، بخش مدل‌ها امتحان کن. "
            "اگر نشد، صفحهٔ مدل را ببین: %s" % MODEL_CARD_URL
        )
    ok, detail = _probe_cli()
    if not ok:
        raise AvaUnavailable(
            "Ava نصب است ولی رابط آن شناخته نشد (%s). فعلاً با Piper ادامه می‌دهم. "
            "صفحهٔ مدل: %s" % (detail, MODEL_CARD_URL)
        )
    try:
        proc = subprocess.run(
            [
                sys.executable, "-m", "ava_tts",
                "--text", text,
                "--output", out_wav,
            ],
            capture_output=True,
            text=True,
            timeout=180,
        )
    except Exception as e:
        raise AvaUnavailable("اجرای Ava ممکن نشد: %s" % e)
    if proc.returncode != 0 or not os.path.exists(out_wav):
        err = (proc.stderr or "").strip()[:300]
        raise AvaUnavailable(
            "Ava صدا نساخت%s. فعلاً با Piper ادامه می‌دهم. صفحهٔ مدل: %s"
            % ((" (%s)" % err) if err else "", MODEL_CARD_URL)
        )
    return out_wav
