"""tiny-ava v2 Persian/English TTS engine (ONNX, CPU).

Inspired by mallahyari/tiny-ava (Apache-2.0 code, CC-BY-4.0 weights) and its
browser worker (demo/worker.js). This is an independent Python port of the
inference path only:

    text -> (persian-g2p-tiny encoder+decoder ONNX) -> repr-1
         -> IPA phonemes + stress -> tiny-ava-v2.onnx -> 24 kHz float32 wave

The three ONNX files live in ``models/tinyava``:
  * tiny-ava-v2.onnx   (~34 MB)  tokens+stress+voice+prosody -> audio
  * g2p_encoder.onnx   (~3.5 MB) ByT5 encoder
  * g2p_decoder.onnx   (~5.3 MB) ByT5 decoder (greedy)

No PyTorch, no transformers: only onnxruntime + numpy, both already in the
venv. English words are transliterated with a small letter->IPA table; for
Persian-only use (our case) the English path is a fallback.

License note: the *code* here is our own; the *weights* are CC-BY-4.0, so
attribution (mehdi-hf/tiny-ava) must ship with any distribution.
"""

import logging
import os
import re

import numpy as np

import config_store

LOG = logging.getLogger("voice.tinyava")

MODEL_DIR = os.path.join(config_store.MODELS_DIR, "tinyava")
TTS_MODEL = os.path.join(MODEL_DIR, "tiny-ava-v2.onnx")
G2P_ENC = os.path.join(MODEL_DIR, "g2p_encoder.onnx")
G2P_DEC = os.path.join(MODEL_DIR, "g2p_decoder.onnx")

SAMPLE_RATE = 24000
PEAK = 0.99

# 84-symbol unified FA+EN table (matches onnx/tiny-ava-v2.json).
SYMBOLS = [
    "<pad>", "<bos>", "<eos>", "<sp>", "<unk>",
    ",", ".", "?", "!", ";", ":", '"', "'", "(", ")", "—", "…",
    "p", "b", "t", "d", "k", "ɡ", "f", "v", "θ", "ð", "s", "z", "ʃ", "ʒ", "h",
    "m", "n", "ŋ", "l", "ɹ", "j", "w", "tʃ", "dʒ", "ɾ", "ʔ", "q", "x", "r",
    "ə", "ɐ", "ɚ", "ᵻ", "ɪ", "i", "iː", "ɛ", "æ", "ʌ", "ɑː", "ɔ", "ɔː", "ʊ", "uː", "ɜː",
    "eɪ", "aɪ", "ɔɪ", "oʊ", "aʊ", "iə", "oː",
    "ɑːɹ", "ɔːɹ", "oːɹ", "ɪɹ", "ɛɹ", "ʊɹ", "aɪɚ", "aɪə", "əl", "n̩",
    "a", "e", "o", "u", "ɑ",
]
BOS, EOS, SP, UNK = "<bos>", "<eos>", "<sp>", "<unk>"
SYMBOL_TO_ID = {s: i for i, s in enumerate(SYMBOLS)}
PHONE_SET = set(SYMBOLS[17:])
VOWELS = set(SYMBOLS[46:])

VOICES = ["parisa", "voa_man", "mana", "en_f2"]
VOICE_IDS = {name: i for i, name in enumerate(VOICES)}

REPR1_TO_IPA = {
    "a": "a", "A": "ɑ", "e": "e", "o": "o", "i": "i", "u": "u",
    "p": "p", "b": "b", "t": "t", "d": "d", "k": "k", "g": "ɡ", "q": "q", "?": "ʔ",
    "f": "f", "v": "v", "s": "s", "z": "z", "S": "ʃ", "Z": "ʒ", ";": "ʒ", "x": "x", "h": "h",
    "C": "tʃ", "j": "dʒ", "m": "m", "n": "n", "l": "l", "r": "r", "y": "j",
}

CHAR_MAP = {
    "\u064a": "\u06cc", "\u0649": "\u06cc", "\u0643": "\u06a9", "\u0629": "\u0647",
    "\u06c0": "\u0647", "\u0623": "\u0627", "\u0625": "\u0627", "\u0671": "\u0627",
    "\u0640": "", "\u200b": "", "\u200d": "", "\ufeff": "", "\u00a0": " ",
    "،": ",", "؟": "?", "؛": ";", "«": '"', "»": '"',
    "‘": "'", "’": "'", "“": '"', "”": '"', "–": "—", "―": "—",
}

EN_LETTERS = {
    "a": "ˈeɪ", "b": "b ˈiː", "c": "s ˈiː", "d": "d ˈiː", "e": "ˈiː", "f": "ˈɛ f",
    "g": "dʒ ˈiː", "h": "ˈeɪ tʃ", "i": "ˈaɪ", "j": "dʒ ˈeɪ", "k": "k ˈeɪ",
    "l": "ˈɛ l", "m": "ˈɛ m", "n": "ˈɛ n", "o": "ˈoʊ", "p": "p ˈiː",
    "q": "k j ˈuː", "r": "ˈɑːɹ", "s": "ˈɛ s", "t": "t ˈiː", "u": "j ˈuː",
    "v": "v ˈiː", "w": "d ˈʌ b əl j uː", "x": "ˈɛ k s", "y": "w ˈaɪ", "z": "z ˈiː",
}

_tts_sess = None
_g2p_enc = None
_g2p_dec = None


class TinyAvaUnavailable(Exception):
    """Raised when the tiny-ava models are not installed or fail."""


def installed():
    return all(os.path.exists(p) for p in (TTS_MODEL, G2P_ENC, G2P_DEC))


def status():
    files = {os.path.basename(p): os.path.exists(p) for p in (TTS_MODEL, G2P_ENC, G2P_DEC)}
    return {"ready": all(files.values()), "files": files}


def _load():
    global _tts_sess, _g2p_enc, _g2p_dec
    if _tts_sess is not None:
        return
    import onnxruntime as ort

    if not installed():
        missing = [os.path.basename(p) for p in (TTS_MODEL, G2P_ENC, G2P_DEC) if not os.path.exists(p)]
        raise TinyAvaUnavailable("مدل tiny-ava نصب نشده است (کم است: %s)" % ", ".join(missing))
    providers = ["CPUExecutionProvider"]
    _tts_sess = ort.InferenceSession(TTS_MODEL, providers=providers)
    _g2p_enc = ort.InferenceSession(G2P_ENC, providers=providers)
    _g2p_dec = ort.InferenceSession(G2P_DEC, providers=providers)


def _byt5_encode(text):
    return np.array([b + 3 for b in text.encode("utf-8")] + [1], dtype=np.int64)


def _byt5_decode(ids):
    raw = bytes(i - 3 for i in ids if 3 <= i <= 258)
    return raw.decode("utf-8", errors="ignore").strip()


def _run_fa_g2p(clause, max_len=256):
    in_ids = _byt5_encode(clause)
    attn = np.ones((1, len(in_ids)), dtype=np.int64)
    enc_hidden = _g2p_enc.run(
        None, {"input_ids": in_ids.reshape(1, -1), "attention_mask": attn}
    )[0]
    dec_ids = [0]
    for _ in range(max_len):
        d_in = np.array([dec_ids], dtype=np.int64)
        logits = _g2p_dec.run(
            None,
            {
                "decoder_input_ids": d_in,
                "encoder_hidden_states": enc_hidden,
                "encoder_attention_mask": attn,
            },
        )[0]
        best_id = int(np.argmax(logits[0, -1, :]))
        if best_id == 1:  # EOS
            break
        dec_ids.append(best_id)
    return _byt5_decode(dec_ids[1:])


def _repr1_to_words(repr1):
    words = []
    for raw_w in repr1.strip().split():
        if not raw_w:
            continue
        m = re.match(r"^(.*?)-(ye|e)$", raw_w)
        stem = (m.group(1).replace("-", "") if m and m.group(1) else raw_w.replace("-", ""))
        ez = m.group(2) if m and m.group(1) else ""
        if len(stem) >= 2 and stem[0] == "?" and stem[1] in "aAeoiu":
            stem = stem[1:]
        phones = []
        i = 0
        while i < len(stem):
            if i + 1 < len(stem) and stem[i] == "z" and stem[i + 1] == "h":
                phones.append(["ʒ", 0])
                i += 2
                continue
            ipa = REPR1_TO_IPA.get(stem[i])
            if ipa:
                phones.append([ipa, 0])
            i += 1
        for k in range(len(phones) - 1, -1, -1):
            if phones[k][0] in VOWELS:
                phones[k][1] = 1
                break
        if ez:
            for ch in ez:
                ipa = REPR1_TO_IPA.get(ch)
                if ipa:
                    phones.append([ipa, 0])
        if phones:
            words.append(phones)
    return words


def _english_to_words(span):
    words = []
    for raw in span.split():
        phones = []
        for ch in raw.lower():
            ipa = EN_LETTERS.get(ch)
            if ipa:
                for p in ipa.split():
                    if p in PHONE_SET:
                        phones.append([p, 0])
        for k in range(len(phones) - 1, -1, -1):
            if phones[k][0] in VOWELS:
                phones[k][1] = 1
                break
        if phones:
            words.append(phones)
    return words


def _normalize_text(text):
    for ch, rep in CHAR_MAP.items():
        text = text.replace(ch, rep)
    return re.sub(r"\s+", " ", text).strip()


def _split_lang_spans(piece):
    has_fa = bool(re.search(r"[\u0600-\u06FF]", piece))
    has_en = bool(re.search(r"[A-Za-z]", piece))
    if has_fa and not has_en:
        return [("fa", piece)]
    if has_en and not has_fa:
        return [("en", piece)]
    if not has_fa and not has_en:
        return [("fa", piece)]
    spans, cur, buf = [], None, []
    for tok in piece.split():
        lang = "fa" if re.search(r"[\u0600-\u06FF]", tok) else ("en" if re.search(r"[A-Za-z]", tok) else (cur or "fa"))
        if cur and lang != cur:
            spans.append((cur, " ".join(buf)))
            buf = []
        cur = lang
        buf.append(tok)
    if buf and cur:
        spans.append((cur, " ".join(buf)))
    return spans


def _ensure_mark(sentence):
    s = sentence.strip()
    if s and s[-1] not in ".!?؟…؛;:":
        s += "."
    return s


def phonemize(sentence):
    """Return (ids, stress) for one sentence, or None if nothing pronounceable."""
    norm = _normalize_text(_ensure_mark(sentence))
    syms = [BOS]
    stress = [0]
    for piece in re.split(r"([.,!?؟…؛;:\"'«»()\[\]{}—–-])", norm):
        if not piece:
            continue
        if re.fullmatch(r"[.,!?؟…؛;:\"'«»()\[\]{}—–-]", piece):
            if syms[-1] != piece and piece in SYMBOL_TO_ID:
                syms.append(piece)
                stress.append(0)
            continue
        for lang, span in _split_lang_spans(piece):
            if lang == "fa":
                words = _repr1_to_words(_run_fa_g2p(span))
            else:
                words = _english_to_words(span)
            # words is list[list[[ipa, lvl]]]
            for word in words:
                if syms[-1] in PHONE_SET or syms[-1] == UNK:
                    syms.append(SP)
                    stress.append(0)
                for ph, lvl in word:
                    syms.append(ph if ph in PHONE_SET else UNK)
                    stress.append(lvl if ph in PHONE_SET else 0)
    syms.append(EOS)
    stress.append(0)
    if not any(s in PHONE_SET for s in syms):
        return None
    return [SYMBOL_TO_ID[s] for s in syms], stress, syms


def _limit_peak(wave):
    m = float(np.max(np.abs(wave))) if len(wave) else 0.0
    if m <= PEAK or m == 0:
        return wave
    return wave * (PEAK / m)


def synthesize(text, out_wav, voice="mana", speed=1.0, pitch_shift=0.0, pitch_range=1.05):
    """Synthesize one sentence to a 24 kHz mono wav. Returns (path, rate, seconds)."""
    import wave

    _load()
    ph = phonemize(text)
    if ph is None:
        raise TinyAvaUnavailable("متن قابل تلفظ نبود: %s" % text[:40])
    ids, stress, _ = ph
    n = len(ids)
    voice_id = VOICE_IDS.get(voice, VOICE_IDS["mana"])
    audio = _tts_sess.run(
        None,
        {
            "tokens": np.array([ids], dtype=np.int64),
            "stress": np.array([stress], dtype=np.int64),
            "voice": np.array([voice_id], dtype=np.int64),
            "speed": np.array([speed], dtype=np.float32),
            "pitch_shift": np.array([pitch_shift], dtype=np.float32),
            "pitch_range": np.array([pitch_range], dtype=np.float32),
        },
    )[0]
    audio = _limit_peak(np.asarray(audio, dtype=np.float32))
    pcm = np.clip(audio, -1.0, 1.0)
    pcm = (pcm * 32767.0).astype(np.int16)
    with wave.open(out_wav, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(SAMPLE_RATE)
        f.writeframes(pcm.tobytes())
    seconds = len(pcm) / float(SAMPLE_RATE)
    return out_wav, SAMPLE_RATE, seconds