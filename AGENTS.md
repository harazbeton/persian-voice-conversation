# دستیار صوتی فارسی — voice-conversation-v1

گفت‌وگوی صوتی فارسی دوطرفه، لوکال روی ویندوز. نسخهٔ اول (v1).

## اطلاعات سریع

- **مسیر:** `C:\Users\AvAweb\Documents\OpenCode\04-coding\voice-conversation-v1`
- **معماری:** آبشاری — Shenava (STT) → LLM (OpenRouter/Gemini/Groq/Ollama/freellmapi، با streaming) → Piper یا Ava (TTS)
- **مدل شنیدن:** انتخابی از تنظیمات — Koochik v1.0 (ONNX/sherpa-onnx) یا Rizeh v1.5 (tinyasr WASM؛ نیازمند Node.js، مجوز GPL-3.0)
- **حالت‌ها:** دکمه‌ای (push) و مکالمهٔ پیوسته (call) با VAD دو لایه — WebRTC (libfvad در wasm) + انرژی — و سه پریست حساسیت
- **سرور:** Flask روی `http://127.0.0.1:5000`
- **محیط:** `.venv` با Python 3.13.14 (README می‌گوید ۳.۱۲ — ناسازگاری مستندات)
- **گزارش نهایی:** [`docs/FINAL-REPORT.md`](docs/FINAL-REPORT.md)
- **تاریخچهٔ توسعه:** [`docs/conversations/2026-12-02-voice-dev-log.md`](docs/conversations/2026-12-02-voice-dev-log.md)
- **تحقیق‌ها:** [`docs/research/`](docs/research/) — از جمله بررسی ۱۲ پروژهٔ فارسی صدا
  ([`2026-12-04-persian-voice-projects-review.md`](docs/research/2026-12-04-persian-voice-projects-review.md))
- **متن بستر پروژه:** [`PROJECT_CONTEXT.md`](PROJECT_CONTEXT.md)

## اجرا و تست

```powershell
run.bat                                  # ساخت/فعال‌سازی venv و اجرا
.\.venv\Scripts\python.exe app.py        # اجرای مستقیم
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
node --test "tests/*.test.cjs"          # تست‌های VAD و barge-in سمت مرورگر
```

## قواعد

- `run.bat` باید **ASCII خالص با CRLF** بماند؛ فارسی داخل `.bat` باعث خرابی `cmd.exe` می‌شود.
- کلیدها فقط در `.env`؛ هرگز در کد، لاگ، مستند یا پاسخ چت. UI فقط نسخهٔ پوشیده را نشان می‌دهد.
- **Ava را نصب نکن** — روی Python 3.13 نصب‌شدنی نیست (پین `numpy==1.26.4` و
  `sentencepiece==0.2.0` بدون wheel برای ۳.۱۳)؛ وضعیت `unavailable` با دلیل نمایش داده می‌شود.
- پاسخ‌های گفتاری کوتاه (۱–۲ جمله) و بدون مدل reasoning.
- مسیرها را با `config_store.BASE_DIR` بساز (نسبت به `__file__`)، نه مطلق — پروژه یک‌بار
  جابه‌جا شده و مسیر مطلق، venv و launcherها را می‌شکند.
- مدل‌های رایگان OpenRouter ناپایدارند (۴۲۹ و پاسخ خالی)؛ تغییر را در `data/gateway_log.jsonl` ثبت کن.

## وضعیت (۲۰۲۶-۱۲-۰۷)

- **۱۷۳ تست Python + ۴۰ تست Node قبول** · سرور و `/`، `/settings`، `/api/status` هر سه ۲۰۰
- Shenava و Piper `ready`؛ Ava `unavailable` (روی Python 3.13 نصب‌شدنی نیست؛ دلیل در UI)
- مدل شنیدن از تنظیمات انتخاب می‌شود؛ Rizeh v1.5 نصب است ولی Koochik پیش‌فرض/فعال ماند (سریع‌تر)
- بررسی به‌روزرسانی مدل با `sha` مخزن HuggingFace انجام می‌شود (کش ۱۰ دقیقه‌ای)
- حالت call، VAD با پریست، streaming LLM و نمایش تفکیکی تأخیر فعال است
- VAD آکوستیکی (WebRTC/libfvad) فعال است: `static/vad-acoustic.js` + `static/vendor/libfvad.wasm`؛
  اگر wasm بار نشود یا نرخ نمونه پشتیبانی نشود، بی‌صدا به همان VAD انرژی برمی‌گردد
- barge-in در حالت call فعال است: میکروفون حین پخش باز می‌ماند، `static/barge.js`
  صحبت کاربر را تشخیص می‌دهد، پخش فوراً قطع و stream با `AbortController` بسته می‌شود
- مسیر واقعی میکروفون/بلندگو هنوز تست نشده — بزرگ‌ترین ریسک باز
- streaming STT (سشن Rizeh) و semantic turn detection هنوز انجام نشده؛ حساسیت barge-in با پریست VAD تنظیم می‌شود
- بدون repo گیت

