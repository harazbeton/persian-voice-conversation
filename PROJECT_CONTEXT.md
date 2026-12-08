# Persian Two-Way Voice Conversation — v1 (context for the coding agent)

## Goal
A small local web app on the user's Windows PC: speak Persian, get a short spoken
Persian answer. Cascade architecture: STT -> LLM (brain) -> TTS. No good
end-to-end local Persian voice model exists, so the cascade is the design.

## Stack (verified)
- Python 3.12, Flask web app on http://localhost:5000. Browser records 16 kHz mono
  PCM, encodes WAV in JS, POST /api/voice/turn. Server-mic via sounddevice is a
  secondary path only.
- STT: Shenava Koochik v1.0 via Sherpa-ONNX (OfflineRecognizer from_nemo_ctc,
  greedy search, 16 kHz mono). Bundle: Reza2kn/Shenava-Koochik-v1.0-sherpa-onnx
  (model.onnx 438 MB, tokens.txt, persian_itn.py). Do NOT use browser Web Speech
  API for STT (too weak for Persian — that was the calculator project's mistake).
- Brain: OpenRouter chat completions (OpenAI-compatible). Primary:
  baidu/ernie-5.5-flash-preview:free. Fallback: google/gemma-4-31b-it:free.
  Never use reasoning models for spoken answers (Nemotron Lightning returned
  null text — all tokens were reasoning). Free limits: 20 req/min, 50/day.
  The free-model list churns within days — refresh from
  https://openrouter.ai/api/v1/models before hard-coding a list.
- TTS: Ava-82M (xmanii/Ava-82M, Kokoro-82M Persian fine-tune) is primary because
  natural voice matters most. Piper Mana is the guaranteed fallback.
  Mana voice source is MahtaFetrat/Mana-Persian-Piper (rhasspy/piper-voices has
  NO Mana voice). Sherpa-ONNX VITS cannot run the Mana voice — use piper-tts.
  Ava needs the pinned Kokoro fork named on its model card; if its setup fails,
  fall back to Piper automatically. Ava on the user's old PC (Pentium E5700,
  6 GB RAM) is untested — first run must measure RAM/latency per stage.
- System prompt: short answers, 1-2 sentences, simple Persian.

## v1 scope
Simple turn-taking only. No barge-in, no streaming (v2). Short answers.
First-run measurement of per-stage latency + RAM is real (shown in the UI,
saved to data/last_run.json).

## Settings (must exist)
- Providers: add/list/delete (name, type API/local, base URL).
- Models: add (provider + model ID), list, select active.
- Mode per stage: listen (local Shenava / API), brain (API / local Ollama-compatible),
  speak (local Ava-Piper / API). Two modes: whole process to API, or listen+speak
  local with thinking via API.
- Gateway section: ordered fallback chain, quota-switch policy, category field
  (v1: simple default routing), prompt-rewrite toggle (off by default).
- Token manager: API keys per provider. Keys ONLY in .env, never in code, never
  in logs. UI shows masked keys only (first 4 + ... + last 4).

## Gateway: automatic model switch
On HTTP 429, 5xx, network error, or empty/null reply: try the next model in the
fallback chain, carrying a 1-2 sentence summary of the conversation so far.
Log every switch to data/gateway_log.jsonl and show it in Settings.
401/403 stops with a "check your key" message. If all models fail, show a clear
Persian error.

## Model install (firm requirement)
The app itself downloads and installs local models into its own models/ folder
on first run or from Settings. NO separate manual install guide. Shenava bundle
+ Piper Mana auto-install; Ava is an explicit Settings install (PyTorch + 327 MB).

## STT text normalisation (verified test results)
Shenava got the numbers right in 6/6 recorded test sentences; normalise these
two slips in the parser: «ضبدر» -> «ضربدر», «تقسیم برای» -> «تقسیم بر».

## Verified numbers (2026-12-02)
- Gateway unit tests: 4/4 pass (429 -> switch, summary carried, all-fail error).
- Real ERNIE call via brain.py: 1.43 s, $0. Piper Mana end-to-end: 0.79 s
  synthesis -> 5.05 s audio.
- NOT verified: full mic/speaker path on the user's PC; Ava on his hardware.

## Rules
- run.bat must stay pure ASCII with CRLF endings (Persian text in a .bat breaks
  cmd.exe — that bug already happened once). Use goto-style error handling.
- Never commit a real API key. .env is created from .env.example on first run.
- Target is the user's Windows PC only. Nothing in this project installs or runs
  on any remote VM.
