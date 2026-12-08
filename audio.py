"""Microphone and speaker helpers (server-side, optional).

The web UI records in the browser by default (see static/app.js: it captures
16 kHz mono PCM and uploads a wav), so the app works without any of this.
These helpers exist for the optional server-microphone mode: record from the
PC microphone until silence, and play a wav through the PC speakers.
sounddevice is imported lazily, so the server starts fine without it.
"""

import logging
import os
import time
import wave

LOG = logging.getLogger("voice.audio")


def record_wav(out_path, max_seconds=30, silence_seconds=1.5, sample_rate=16000):
    """Record from the default microphone until silence or the time limit.

    Energy-based end-of-speech detection: recording stops after
    `silence_seconds` of quiet audio (after at least 0.5 s of speech).
    Returns (path, seconds_recorded).
    """
    import numpy as np

    try:
        import sounddevice as sd
    except Exception as e:
        raise RuntimeError("sounddevice نصب نشده است: %s" % e)

    frames = []
    silent_chunks = 0
    started_speech = False
    chunk = int(sample_rate * 0.1)
    silence_limit = max(1, int(silence_seconds / 0.1))
    t0 = time.time()

    def callback(indata, frames_count, time_info, status):
        nonlocal silent_chunks, started_speech
        data = indata[:, 0].copy()
        frames.append(data)
        energy = float(np.sqrt(np.mean(data ** 2))) if len(data) else 0.0
        if energy > 0.01:
            started_speech = True
            silent_chunks = 0
        elif started_speech:
            silent_chunks += 1

    with sd.InputStream(samplerate=sample_rate, channels=1, dtype="float32",
                         blocksize=chunk, callback=callback):
        while time.time() - t0 < max_seconds:
            time.sleep(0.1)
            if started_speech and silent_chunks >= silence_limit:
                break

    if not frames:
        raise RuntimeError("چیزی ضبط نشد. میکروفون را بررسی کن.")
    audio = np.concatenate(frames).astype(np.float32)
    seconds = len(audio) / float(sample_rate)
    pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype(np.int16)
    with wave.open(out_path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm.tobytes())
    return out_path, seconds


def play_wav(path):
    """Play a wav file through the default speakers."""
    import numpy as np

    try:
        import sounddevice as sd
        import soundfile as sf
    except Exception as e:
        raise RuntimeError("پخش صدا ممکن نشد: %s" % e)
    data, sr = sf.read(path, dtype="float32")
    sd.play(data, sr)
    sd.wait()


def wav_duration(path):
    """Return the duration of a wav file in seconds (stdlib only)."""
    with wave.open(path, "rb") as w:
        return w.getnframes() / float(w.getframerate())


def wav_info(path):
    """Return (channels, sample_rate, seconds, size_bytes) for a wav file."""
    with wave.open(path, "rb") as w:
        seconds = w.getnframes() / float(w.getframerate())
        return {
            "channels": w.getnchannels(),
            "sample_rate": w.getframerate(),
            "seconds": round(seconds, 2),
            "bytes": os.path.getsize(path),
        }
