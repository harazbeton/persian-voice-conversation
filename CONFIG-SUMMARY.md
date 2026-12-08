### تنظیمات پیش‌فرض
- `active_model`: `gemini-3.5-flash-lite` (TTFT ~1.0s)
- `fallback_chain`: `['gemini-3.5-flash-lite', 'openrouter/free', 'auto']`
- `stages`: `{'listen': 'local', 'brain': 'api', 'speak': 'auto'}`
- `tts_cache` auto-enabled under the hood
- CER evaluation: `python tools/eval_tts_cer.py --engine piper --json out.json`
- Download resume: supported automatically in `model_installer._download`
