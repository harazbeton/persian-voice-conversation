# تاریخچهٔ توسعه — voice-conversation-v1

> منتقل‌شده از `04-coding/notes/log.md` در ۲۰۲۶-۱۲-۰۳. عین متن، بدون ویرایش.

---

## ۱۴۰۵-۰۹-۱۲ — voice-conversation-v1: بازبینی وضعیت (بدون تغییر کد)

- **تاریخ:** ۱۴۰۵-۰۹-۱۲ (2026-12-02)
- **پروژه:** `voice-conversation-v1` — دستیار صوتی فارسی دوطرفه (نسخهٔ اول)
- **مسیر:** `C:\Users\AvAweb\Desktop\voice-conversation-v1`
- **تغییر/تصمیم:** فقط بازبینی و ثبت وضعیت؛ **هیچ فایلی از پروژه تغییر نکرد**. تصمیم‌های بعدی به تأیید کاربر موکول شد.

### وضعیت اندازه‌گیری‌شده

| مورد | نتیجه | شاهد |
|---|---|---|
| فایل‌های سورس | ۲۶ فایل (بدون `.venv` و `__pycache__`) | شمارش پوشه |
| محیط مجازی | Python 3.13.14 (README می‌گوید ۳.۱۲) | `.venv\Scripts\python.exe --version` |
| وابستگی‌ها | `sherpa-onnx 2.0.3`، `piper-tts 1.8.0`، `onnxruntime 1.32.0`، `Flask 3.1.3` | `pip list` |
| تست واحد گیت‌وی | ۴/۴ قبول در ۰.۰۵۱s | `python -m unittest discover -s tests -v` |
| اجرای سرور | بالا آمد روی `127.0.0.1:5000`؛ `/` = 200، `/settings` = 200، `/api/status` = 200 | `app.py` |
| مدل‌های لوکال | Shenava / Piper / Ava هر سه `missing`؛ `models/` فقط README دارد | `data/install_status.json` |
| مرحله‌ها | `{"listen":"api","brain":"api","speak":"api"}` — همه API | `config.json` |
| مدل فعال | `google/gemma-4-31b-it:free` (نه ERNIE) | `config.json` |

### یافتهٔ امنیتی (باز است)

- کلید Gemini در فیلد `key_env` پروایدر `p1796220413` ذخیره شده — یعنی **خود کلید** به‌جای نام متغیر محیطی.
- نتیجه: کلید به‌صورت plaintext در `config.json` است و از `GET /api/status` و `GET /api/settings` خام برگردانده می‌شود؛ `static/settings.js:52` هم آن را در HTML چاپ می‌کند.
- ریشه: `POST /api/providers` هیچ اعتبارسنجی‌ای روی `key_env` ندارد (`app.py:172`).
- اقدام پیشنهادی (انجام نشد): اعتبارسنجی الگوی `^[A-Za-z_][A-Za-z0-9_]*$`، انتقال کلید به `.env` زیر `GEMINI_API_KEY`، حذف `key_env` از پاسخ‌های API، و **بازتولید کلید در Google AI Studio** چون افشا شده است.

### اختلاف گزارش با واقعیت

- گزارش پروژه می‌گوید «مغز نسخهٔ اول ERNIE 5.5 Flash»؛ ولی `config.json` روی Gemma تنظیم است. ERNIE در فهرست مدل‌ها هست، فقط فعال نیست.
- گزارش می‌گوید «مدل‌ها از داخل برنامه نصب شده‌اند»؛ در این کپی هیچ مدلی دانلود نشده است.
- `python-dotenv` نصب نیست؛ Flask هنگام اجرا هشدار می‌دهد. کلیدها با parser دستی خود `config_store` خوانده می‌شوند، پس فعلاً کار می‌کند.

### کار باقی‌مانده (به ترتیب پیشنهادی)

1. رفع افشای کلید + بازتولید کلید Gemini.
2. نصب Shenava + Piper (~۵۰۰MB) و اجرای چرخهٔ کامل صوتی روی همین سخت‌افزار (i3-3110M، بدون AVX2) و ثبت زمان/حافظه.
3. هم‌ترازکردن README با واقعیت (نسخهٔ پایتون، وضعیت مدل‌ها، مدل فعال).
4. نسخهٔ دوم: Streaming جمله‌به‌جمله، Barge-in، حافظهٔ مکالمه.

---


## ۱۴۰۵-۰۹-۱۲ — voice-conversation-v1: بازطراحی تنظیمات + رفع باگ «درخواست مدل لوکال»

- **تاریخ:** ۱۴۰۵-۰۹-۱۲ (2026-12-02)
- **پروژه:** `voice-conversation-v1` — مسیر `C:\Users\AvAweb\Desktop\voice-conversation-v1`
- **تغییر/تصمیم:** صفحهٔ تنظیمات از نو ساخته شد و سه ریشهٔ «برنامه کار نمی‌کند» برطرف شد.

### ریشهٔ باگ (اندازه‌گیری‌شده)

1. `static/app.js` بنر نصب را **بی‌قید** نشان می‌داد: هر بار Shenava یا Piper `ready` نبود، حتی وقتی هر سه مرحله روی `api` بودند.
2. `stt.py` / `tts.py` اگر مرحله `api` بود ولی مدل خالی/ارائه‌دهنده ناتوان بود، **بی‌صدا به لوکال برمی‌گشت** و همان درخواست دانلود را تولید می‌کرد.
3. `stt_api.model` و `tts_api.model` خالی بودند و پروایدر انتخاب‌شده (`GEMINI`) اصلاً قابلیت صدا نداشت. آدرس Gemini هم `/v1beta` بود (بدون `/openai`) و `/chat/completions` آن ۴۰۴ می‌شد.

### کارهای انجام‌شده

- `readiness.py` (جدید): برای هر مرحله `ready/warn/error` + دلیل فارسی + `needs_local_install`.
- `app.py`: `/api/status` و `/api/settings` حالا `readiness` می‌دهند؛ `/api/settings` ترکیب نامعتبر (مثلاً STT با پروایدر chat-only یا مدل خالی) را با ۴۰۰ رد می‌کند؛ `/api/providers/<id>/test` و `/api/test/brain` اضافه شد.
- `config_store.py`: `PROVIDER_PRESETS` با قابلیت‌های `chat/stt/tts`؛ اعتبارسنجی `key_env` با regex؛ مهاجرت امن که کلید paste‌شده را از `config.json` به `.env` می‌برد و آدرس Gemini را به `/v1beta/openai` اصلاح می‌کند. بکاپ `.bak` هم sanitized نوشته می‌شود (بدون راز).
- `stt.py` / `tts.py`: مرحلهٔ `api` دیگر هرگز بی‌صدا به لوکال برنمی‌گردد؛ خطا دقیقاً می‌گوید چه کم است.
- `templates/settings.html` + `static/settings.js` + `static/style.css`: سه کارت فعالیت (شنیدن/مغز/گفتن)، داشبورد آماده‌بودن، انتخاب پروایدر بر اساس قابلیت، قالب‌های آماده، تست اتصال/مغز/صدا، زنجیرهٔ جایگزینی با ↑↓، کارت مدل‌های لوکال، و نوار ذخیرهٔ چسبان. ریسپانسیو تا ۳۹۰px بررسی شد.
- `static/app.js` + `templates/index.html`: بنر فقط وقتی `needs_local_install` باشد؛ وضعیت هر مرحله با ✅/⚠️/⛔ و پیام خطای دقیق.
- `tests/test_settings.py` (جدید): ۱۲ تست برای کلید/مهاجرت/آماده‌بودن/عدم‌بازگشت بی‌صدا. مجموع تست‌ها: **۱۶/۱۶ قبول**.

### نتیجهٔ تست واقعی

- `GET /api/status` بدون اجرای سرور قدیمی: `needs_local_install=false`، `brain=ready`، `listen/speak=error` با پیام «GEMINI قابلیت … ندارد».
- `POST /api/test/brain` با OpenRouter/ERNIE: پاسخ سالم در ۲٫۵۸s.
- `POST /api/providers/<id>/test`: Gemini ۲۰۰ (۶۵ مدل)، OpenRouter ۲۰۰ (۴۳۳ مدل)، Ollama خطای اتصال تمیز.
- کلید خام در `/api/status` و `/api/settings`: **۰ مورد** (قبلاً مستقیم برمی‌گشت).
- `node --check` برای هر دو فایل JS: سالم؛ `compileall` پایتون: سالم. اسکرین‌شات دسکتاپ و موبایل (۳۹۰px) بدون سرریز افقی.

### نکتهٔ باز

- سرور قدیمی کاربر روی `127.0.0.1:5000` (PID 10220) هنوز نسخهٔ قبل را سرو می‌کند؛ برای دیدن تغییرات باید یک‌بار بسته و `run.bat` دوباره اجرا شود.
- برای شنیدن/گفتن با API به پروایدری با قابلیت صدا نیاز است (OpenAI/Groq) یا نصب Shenava/Piper. Gemini فقط chat است.
- کلید Gemini که قبلاً در `config.json` لو رفته بود، همچنان باید در Google AI Studio بازتولید شود.

---


## ۱۴۰۵-۰۹-۱۲ (ادامه) — voice-conversation-v1: بارگذاری خودکار مدل‌ها + صدای بومی Gemini

- **پروژه:** `voice-conversation-v1`
- **شکایت کاربر:** بعد از انتخاب ارائه‌دهنده، لیست مدل‌ها روی کارت‌های شنیدن/مغز/گفتن خودکار نمی‌آید؛ امکان انتخاب مدل و دکمهٔ تست زیر هر کارت لازم است. همچنین چرا Gemini «قابلیت شنیدن/گفتن ندارد»؟

### کشف واقعیت API (با کلید واقعی، ۲۰۲۶-۱۲-۰۲)

- سطح سازگار با OpenAI گوگل (`/v1beta/openai`) برای `/audio/transcriptions` و `/audio/speech` هر دو **۴۰۴** می‌دهد؛ پس ادعای قبلی برای آن سطح درست بود.
- اما API بومی گوگل هر دو کار را می‌کند و تست شد:
  - **STT:** `models/gemini-3.5-transcribe:generateContent` فایل WAV فارسی را دقیقاً رونویسی کرد. مدل `gemini-2.5-flash` برای کاربران جدید ۴۰۴ است.
  - **TTS:** `gemini-3.8-flash-tts` و `gemini-3.8-flash-lite-tts` فایل **WAV کامل** برمی‌گردانند؛ `gemini-2.5-flash-preview-tts` فقط PCM خام little-endian ۲۴kHz می‌دهد (mime: `audio/l16; rate=24000`).
- لیست مدل‌های گوگل داینامیک است (۶۵ مدل، شامل Gemini 3.x)؛ فهرست ثابت زود منسوخ می‌شود، پس فهرست باید زنده خوانده شود.

### تغییرات

- `google_audio.py` (جدید): `is_google`، `native_base` (حذف `/openai`)، `list_models`، `stt_transcribe`، `tts_synthesize` (تشخیص WAV کامل در برابر PCM و ساخت هدر WAV)، `normalize_voice` (نام‌های OpenAI → `Kore`).
- `stt.py` / `tts.py`: اگر ارائه‌دهنده Google باشد و `base_url` سفارشی نداشته باشد، مسیر بومی را انتخاب می‌کنند؛ هیچ fallback بی‌صدایی نیست.
- `config_store.py`: پریست Gemini حالا `chat+stt+tts` است؛ `_infer_capabilities` برای Google هر سه را می‌دهد؛ مهاجرت نسخهٔ ۲ قابلیت‌های صوتی Gemini را فعال می‌کند و اگر مدل شنیدن/گفتن خالی باشد، `gemini-3.5-transcribe` / `gemini-3.8-flash-tts` و صدای `Kore` را می‌گذارد (روی مقدار صریح کاربر نمی‌نویسد).
- `app.py`: اندپوینت جدید `GET /api/providers/<id>/models?capability=stt|tts|chat` با کش ۵ دقیقه‌ای؛ فیلتر مدل‌ها بر اساس قابلیت (`transcribe`/`whisper`/`tts`) و مرتب‌سازی مدل‌های Gemini (پایدار قبل از preview، نسخهٔ بالاتر اول). اگر فهرست صوتی خالی بود، همهٔ مدل‌های چت را برنمی‌گرداند؛ پیام می‌دهد.
- `known_models.py`: مدل‌ها و صداهای Gemini اضافه شد + `stt_models_for` / `tts_models_for` / `tts_voices_for`.
- `templates/settings.html` + `static/settings.js`:
  - مدل هر کارت یک **select** است که با انتخاب ارائه‌دهنده خودکار پر می‌شود، به‌علاوهٔ گزینهٔ «مدل دلخواه» برای تایپ دستی. اولین مدل پیشنهادی خودکار انتخاب می‌شود.
  - دکمهٔ **«تست شنیدن»** با ضبط ۳ ثانیه از میکروفون و ارسال به `/api/voice/test-stt`؛ «تست گفتن» و «تست مغز» هم زیر همان کارت‌ها.
  - در «مدل‌های مغز»، فهرست مدل‌های ارائه‌دهنده زیر فیلد شناسه به‌صورت datalist می‌آید.
  - صدا برای Gemini خودکار `Kore` می‌شود و برعکس.
- `tests/test_settings.py`: ۸ تست جدید (بومی Google، هدر WAV، فیلتر/مرتب‌سازی مدل، voice، readiness). مجموع: **۲۴/۲۴ قبول**.

### نتیجهٔ تست

- `GET /api/providers/p1796220413/models?capability=stt` → ۲ مدل زنده (`gemini-3.5-transcribe`, `...-live`) از ۶۵.
- همان برای `tts` → ۵ مدل، و `chat` → ۵۵ مدل. OpenRouter/chat → ۴۳۳ مدل؛ OpenRouter/stt → خالی با پیام روشن.
- دور کامل واقعی: TTS با `gemini-3.8-flash-tts` صدا ساخت، STT با `gemini-3.5-transcribe` همان را «سلام، این یک آزمایش صدا است.» شنید.
- `POST /api/tts` با کانفیگ ذخیره‌شده: `engine=api`، فایل WAV ساخته شد.
- `/api/status`: هر سه مرحله `ready`، `needs_local_install=false`، `all_ready=true`؛ بنر نصب و هشدار در صفحهٔ اصلی مخفی.
- اسکرین‌شات دسکتاپ و موبایل ۳۹۰px: بدون خطای JS و بدون سرریز افقی.

### نکتهٔ باز

- سرور قدیمی روی پورت ۵۰۰۰ (PID 10220) هنوز نسخهٔ قبل را سرو می‌کند؛ یک‌بار بسته و `run.bat` دوباره اجرا شود.
- کلید Gemini باید در Google AI Studio بازتولید شود (قبلاً در `config.json` خام بود).

---


---

## ۱۴۰۵-۰۹-۱۲ (ادامهٔ دوم) — مدل‌های لوکال + حالت خودکار (auto)

- **پروژه:** `voice-conversation-v1`
- **درخواست:** نصب مدل‌های لوکال و سپس ساخت حالتی که اگر API خطا داد، برنامه خودش لوکال برود.

### نصب مدل‌ها (از مسیر خود برنامه)

- `models/shenava/` — `model.onnx` ۴۵۸MB + `tokens.txt` + `persian_itn.py`؛ `models/piper/` — `fa_IR-mana-medium.onnx` ۶۳MB + json. هر دو `ready`.
- دانلود ~۶ دقیقه با ~۱٫۷MB/s از HuggingFace؛ فضا ۲۳GB آزاد بود.
- تست واقعی روی i3-3110M (بدون AVX2): بارگذاری اول Shenava ۴٫۰s، Piper ۶٫۲s؛ بعدی‌ها شنیدن ۰٫۳۹s، گفتن ۰٫۸۵s. RAM بعد از بارگذاری هر دو ~۲٫۷GB آزاد از ۸GB.
- کیفیت Shenava: کلمات درست، ولی بدون علائم نگارشی و نیم‌فاصله («می شود»). Gemini دقیق‌تر است.

### تغییرات کد

- `stt.py` / `tts.py`: حالت سوم `auto` — اول API، در صورت خطا مدل لوکال، با `note` فارسی که می‌گوید کدام اجرا شد و چرا API نشد. حالت‌های `local` و `api` همچنان قطعی‌اند و به هم سوییچ نمی‌کنند. `transcribe` حالا `(text, engine, note)` برمی‌گرداند؛ `synthesize_local` از `synthesize` جدا شد.
- `readiness.py`: حالت auto اگر هر دو طرف آماده باشند `ready`، اگر فقط یکی باشد `warn` (با توضیح)، اگر هیچ‌کدام نباشد `error`. بنر نصب فقط برای حالت `local` است.
- `app.py`: اعتبارسنجی `stages` مقدار `auto` را برای شنیدن/گفتن قبول می‌کند (مغز نه)؛ پاسخ `/api/voice/turn` حالا `stt_engine/stt_note/stt_fallback` و `tts_fallback` هم دارد؛ `/api/voice/test-stt` هم `note` می‌دهد.
- `templates/settings.html` + `static/settings.js`: گزینهٔ سوم «خودکار» با راهنمای زیرش؛ در این حالت پنل API دیده می‌شود (چون API اول است) و نشان آماده‌بودن «خودکار» را نشان می‌دهد.
- `static/app.js`: اگر fallback رخ داد، در گفت‌وگو یک خط توضیح نشان می‌دهد.
- `tests/test_settings.py`: ۹ تست جدید (auto شنیدن/گفتن، هر دو خطا، قطعی بودن حالت api، و سه حالت readiness).

### نتیجهٔ تست

- `unittest`: **۳۳/۳۳ قبول**. `py_compile` و `node --check` سالم.
- زنده: با API سالم → شنیدن ۱٫۴۴s (`api`)، گفتن ۳٫۳۴s (`api`). با API خراب (ارائه‌دهندهٔ بدون قابلیت صدا) → شنیدن لوکال (متن درست) و گفتن با Piper، همراه با پیام دلیل.
- تنظیمات ذخیره‌شده: `stages = {listen: auto, brain: api, speak: auto}`؛ `/api/status` هر سه `ready`، `needs_local_install=false`.
- صفحهٔ تنظیمات: گزینهٔ «خودکار» انتخاب و راهنمایش دیده می‌شود، بدون خطای JS.

### نکتهٔ باز

- Ava نصب نیست؛ در حالت auto/local صدا با Piper ساخته می‌شود. اگر طبیعی‌تر خواستی، «نصب Ava» را بزن.
- سرور پورت ۵۰۰۰ باید یک‌بار دیگر ری‌استارت شود تا کد جدید و حالت auto را سرو کند.

### Ava: بررسی حجم و باگ آداپتور (۲۰۲۶-۱۲-۰۲) — فعلاً انجام نشد

- کاربر فعلاً Ava را نمی‌خواهد؛ Piper می‌ماند.
- حجم واقعی: `model.pth` ۳۱۲MB + `voice.pt` ۰٫۵MB؛ ولی با `torch 2.6.0` (۱۹۵MB)، وابستگی‌ها (~۴۰MB)،
  مدل G2P (`homo-ge2pe.zip` ۸۶MB) و دانلود تکراری وزن‌ها در کش پکیج (~۳۱۲MB) ⇒
  **~۹۵۰MB دانلود و ~۲٫۴GB فضا**.
- **باگ مهم:** `ava_engine.py` فرمان `--text/--output` می‌فرستد، ولی CLI واقعی `ava "متن" -o out.wav` است.
  argparse در `--text` آن را پیشوند `--text-file` می‌گیرد و جمله را مسیر فایل فرض می‌کند ⇒ همیشه شکست
  و بازگشت به Piper. علاوه بر آن، `Ava()` وزن‌ها را در `~/.cache/ava-tts` دوباره دانلود می‌کند و
  نصب‌کننده `voice.pt` و `pronunciations.json` را نمی‌گیرد.
- اگر بعداً Ava خواسته شد: استفاده از API پایتونی با `local_dir=models/ava-82m`، تنظیم `AVA_CACHE_DIR`
  و دانلود کامل چهار فایل. تا آن موقع دکمهٔ «نصب Ava» در تنظیمات وجود دارد ولی نتیجه‌اش Piper است.

### تست مسیر مکالمه + تلاش برای چرخش کلید Gemini (۲۰۲۶-۱۲-۰۲)

**۱) تست خودکار مسیر اصلی — انجام شد**

- فایل جدید `tests/test_voice_turn.py` با ۱۰ تست (unittest، بدون شبکه؛ Shenava/Gateway/TTS همه mock):
  مسیر سالم کامل، نبود فایل صوتی (۴۰۰)، مدل لوکال نصب‌نشده (۵۰۳ + `needs_install`)،
  متن خالی (مغز صدا زده نمی‌شود)، خطای مغز (۵۰۲ + `heard` و `attempts` حفظ می‌شود)،
  خطای گفتن (۵۰۰ + متن جواب در پاسخ می‌ماند)، حالت `auto` که fallback را صادقانه گزارش می‌کند،
  و حالت `api` که هرگز fallback گزارش نمی‌کند. به‌علاوه ۲ تست برای `/api/voice/test-stt`.
- `_save_turn` و `_save_last_run` در تست‌ها mock شده‌اند تا به `data\history.jsonl` واقعی دست نزنند
  و `AUDIO_DIR` به پوشهٔ موقت اشاره می‌کند.
- نتیجه: **۴۳/۴۳ تست قبول** (۳۳ قبلی + ۱۰ جدید). `py_compile` سالم.

**۲) چرخش کلید Gemini — انجام نشد (در این شبکه/حساب بلاک است)**

- کلید فعلی هنوز معتبر است (`GET /v1beta/models` ⇒ ۲۰۰).
- در AI Studio (حساب `[redacted-email]`): فهرست API Keyها خالی است و می‌گوید
  «This list only shows API keys for projects imported into Google AI Studio»؛
  ساخت کلید جدید نیاز به انتخاب project دارد و پیام «No Cloud Projects Available» می‌دهد.
- تلاش برای «Create project» در همان دیالوگ: صفحه بسته می‌شود ولی پروژه‌ای ساخته نمی‌شود.
  «Import project» ⇒ «Network error, try again».
- `console.cloud.google.com/projectcreate` و `/apis/credentials` و `/cloud-resource-manager`
  هر سه **HTTP 403** برمی‌گردانند (صفحهٔ خطای خود گوگل)، در حالی که همان دامنه با PowerShell
  بدون کوکی ۲۰۰ می‌دهد ⇒ مشکل حساب/دسترسی به Google Cloud است، نه قطعی شبکه.
- نتیجه‌گیری: کلید `AQ.Ab8…` احتمالاً متعلق به پروژه/حساب دیگری است که در این مرورگر وارد نشده.
  برای چرخش واقعی: ورود به همان حساب (یا VPN + Cloud Console) و ساخت/حذف کلید از آنجا.

### جواب جمله‌به‌جمله + بازخورد زندهٔ ضبط (۲۰۲۶-۱۲-۰۲)

**۱) جواب جمله‌به‌جمله — انجام شد**

- مشکل: کاربر تا آماده‌شدن کل جواب صبر می‌کرد (مغز + کل TTS یک‌جا). حالا هر جمله
  جدا ساخته و همان لحظه پخش می‌شود.
- `persian_text.py`: `SENTENCE_ENDERS`، `split_sentences(text, max_chars=220, min_chars=10)`، `_clamp()`.
  نقطهٔ اعشاری (`۳.۵`، `۲.۵.۱`) جمله را نمی‌شکند، تکه‌های زیر ۱۰ نویسه به جملهٔ بعد
  می‌چسبند، و جملهٔ بلندتر از ۲۲۰ نویسه از آخرین `،` / `؛` / `;` یا فاصله شکسته می‌شود.
- `app.py`: مسیر جدید `POST /api/voice/turn/stream` (SSE روی POST) به‌همراه `_sse()`.
  رویدادها: `heard`، `reply` (متن کامل + فهرست جمله‌ها)، `sentence` (هر جمله با فایل
  جداگانهٔ `seg_<tag>_<NN>.wav`)، `done`، `error`. فایل ورودی قبل از ساخت generator ذخیره
  می‌شود و تنظیمات/کلیدها همان‌جا snapshot می‌شوند. پوشش `generate()` هر خطای غیرمنتظره
  را هم به‌صورت رویداد `error` می‌فرستد تا مرورگر معلق نماند.
- مسیر قدیمی `/api/voice/turn` دست‌نخورده ماند؛ اگر stream در دسترس نباشد مرورگر همان
  را صدا می‌زند (`fallbackTurn`).
- `static/app.js`: صف پخش (`enqueueAudio` / `pumpAudio` / `stopAudio`)، هایلایت جملهٔ در
  حال پخش (کلاس `.seg.speaking`)، پارسر SSE (`parseFrame` / `streamTurn`) و شمارنده‌های
  heard/frames تا اگر اتصال وسط جواب قطع شد، کل مکالمه دوباره تکرار نشود.
- `static/style.css`: `.live`، `.rec-dot` (نقطهٔ قرمز چشمک‌زن)، `.rec-bar`، `.rec-time`،
  `.seg.speaking`.
- اندازه‌گیری واقعی با `curl -N`: heard در ۱.۸ ثانیه، reply در ۳.۷، جملهٔ اول در ۶.۷ و
  جملهٔ دوم در ۹.۵ ثانیه. یعنی پخش از ۶.۷ شروع می‌شود، نه ۹.۵.
- در تست مرورگر یک‌بار صف پخش روی جملهٔ دوم گیر کرد (`networkState=LOADING` و
  `readyState=0` در حالی که `fetch` همان فایل فوری ۲۰۰ می‌داد). برای اینکه مکالمه
  بی‌صدا یخ نزند، نگهبان ۴ ثانیه‌ای اضافه شد: اگر صدا حتی متادیتا هم نگرفته باشد،
  یک‌بار `load()` + `play()` دوباره زده می‌شود. بعد از آن هر دو جمله پشت سر هم پخش شدند.

**۲) بازخورد زندهٔ ضبط — انجام شد**

- گزارش کاربر: «بعد از زدن دکمه حرف بزن در کادر هیچ اتفاقی نمی‌افتد و بعد از زدن پایان
  مکالمه می‌نویسد درحال گوش دادن و کل مکالمه را یک‌جا وارد می‌کند.»
- حالا با کلیک روی میکروفون یک حباب زنده در کادر می‌آید: نقطهٔ قرمز چشمک‌زن، ثانیه‌شمار
  فارسی (هر ۱۰۰ میلی‌ثانیه) و نوار سطح صدا از RMS واقعی میکروفون.
- تا وقتی `getUserMedia` جواب نداده می‌نویسد «منتظر اجازهٔ میکروفون…» و دکمه «…لغو»
  می‌شود؛ کلیک دوم طلب اجازه را لغو می‌کند (`askToken`) و حباب را برمی‌دارد.
- اگر وسط جواب قبلی دکمه بزنی، پیام «…یک لحظه؛ جواب قبلی هنوز کامل نشده» می‌آید
  (به‌جای اینکه کلیک بی‌صدا بلعیده شود).
- بررسی در کروم واقعی با میکروفون شبیه‌سازی‌شده: ثانیه‌شمار بالا رفت، نوار از ۰٪ به ۱۰۰٪
  و پایین آمد، دکمه به «تمام شد» عوض شد، کنسول بدون خطا.

**۳) تست‌ها — انجام شد**

- `tests/test_sentences.py`: ۹ تست برای شکستن جمله.
- `tests/test_voice_turn.py`: ۷ تست SSE جدید (ترتیب heard→reply→sentence×N→done، خطای
  مغز، خطای گفتنِ وسط کار با حفظ جمله‌های ساخته‌شده، متن خالی، fallback صادقانهٔ auto،
  ذخیرهٔ یک‌بارهٔ turn، نبود فایل صوتی).
- نکتهٔ تستی: بدنهٔ SSE تنبل تولید می‌شود؛ اگر خارج از بلاک `mock.patch` خوانده شود،
  STT/مغز/TTS واقعی اجرا می‌شوند. در تست‌ها `get_data()` داخل بلاک گذاشته شد.
- نتیجه: ۵۹/۵۹ تست قبول (۴۳ قبلی + ۹ + ۷ جدید). `py_compile` و `node --check` سالم.
- مدل مردهٔ `gemini-2.5-flash` با `gemini-3.5-flash-lite` عوض شد (خود گوگل گفت ۲.۵ برای
  کاربر جدید ۴۰۴ می‌دهد) و زنجیرهٔ جایگزینی مغز به‌روز شد.

### مکالمهٔ پیوسته + streaming + پریست VAD (۲۰۲۶-۱۲-۰۴)

**۱) حالت مکالمهٔ پیوسته (call) — انجام شد**

- کنار حالت دکمه‌ای، رادیوباتن «📞 مکالمهٔ پیوسته» اضافه شد. میکروفون یک‌بار باز می‌شود
  و تا پایان مکالمه باز می‌ماند؛ چرخه: `listening → capturing → thinking → speaking → listening`.
- VAD انرژی در `static/vad.js`: شروع ۱۸۰ms، پایان ۵۰۰ms، حداقل ۳۰۰ms، سقف ۲۰ ثانیه،
  نویز تطبیقی و pre-roll ۲۵۰ms تا هجای اول بریده نشود. بعد از پخش پاسخ، ۲۵۰ms warm-up
  جلوی trigger شدن از ته صدای بلندگو را می‌گیرد.
- barge-in عمداً نیست: با بلندگوی لپ‌تاپ و echo، قطع‌کردن پاسخ در v1 false trigger زیاد
  می‌دهد. می‌شود بعداً opt-in کرد.

**۲) streaming پاسخ LLM — انجام شد**

- `brain.chat_stream(...)`: درخواست `stream: true` می‌فرستد و `delta.content` را
  تکه‌تکه yield می‌کند. اگر provider استریم را با `400/404/405/415/422/501` رد کند،
  همان مدل یک‌بار بدون استریم امتحان می‌شود (`stream_fallback`). اگر اتصال بعد از
  تولید متن قطع شود، پاسخ ناقص حفظ می‌شود (`partial=true`) و مدل عوض نمی‌شود.
- `persian_text.SentenceStream`: تقسیم‌کنندهٔ افزایشی. به‌محض دیدن پایان جمله + فاصله،
  همان جمله را برمی‌گرداند؛ نقطهٔ اعشاری را نمی‌شکند و تکهٔ کوتاه را برای جملهٔ بعد
  نگه می‌دارد. `flush()` آخرین جملهٔ بدون نقطه را برمی‌گرداند.
- `app.py`: مسیر `/api/voice/turn/stream` حالا داخل حلقهٔ delta، هر جملهٔ کامل را
  فوراً به TTS می‌دهد. ترتیب رویدادها عوض شد:
  `heard → sentence… → reply → done` (قبلاً `reply` دوم بود). اگر استریم قبل از هر
  متنی شکست بخورد، همان درخواست یک‌بار با `brain.chat` غیراستریمی تکرار می‌شود.
- `brain.chat` دست‌نخورده ماند (مسیر غیراستریمی و fallback).

**۳) نمایش تفکیکی تأخیر — انجام شد**

- `#perf` حالا سه عدد نشان می‌دهد: «شنیدن … • فکر … • اولین صدا …».
  «شنیدن» از پایان utterance تا رویداد `heard`، «فکر» از `heard` تا اولین جملهٔ صوتی،
  و «اولین صدا» از پایان utterance تا آماده‌شدن اولین فایل TTS. اعداد از ساعت مرورگر
  می‌آیند تا آپلود و شبکه هم حساب شود.
- سرور هم `timeline` می‌فرستد: `listen_ms`، `first_token_ms`، `first_audio_ms`،
  `total_ms`؛ در `data/last_run.json` ذخیره می‌شود.

**۴) پریست VAD — انجام شد**

- `VoiceVad.PRESETS`: `fast` (150/380/250)، `balanced` (180/500/300)،
  `careful` (260/700/400). در حالت call یک select «حساسیت پایان جمله» در UI اضافه شد
  و انتخاب در `localStorage` می‌ماند. تغییر وسط مکالمه همان VAD فعال را به‌روز می‌کند.
- عدد اول شروع گفتار، دوم سکوت پایان نوبت، سوم حداقل مدت گفتار است (میلی‌ثانیه).

**۵) ارائه‌دهندهٔ محلی — انجام شد**

- `freellmapi` با `base_url=http://127.0.0.1:31415/v1` و `key_env=FREELMAPI_API_KEY`
  به `config.json` اضافه شد؛ کلید فقط در `.env` است. چهار مدل ثبت شد:
  `deepseek-v4-flash`، `gemini-3.5-flash`، `qwen3.8-flash`، `gpt-oss-120b`.
- تست اتصال از خود برنامه: `ok=true`، «اتصال برقرار است؛ 333 مدل برگشت.»
- پروکسی برای بعضی مدل‌ها `429/503` می‌دهد؛ زنجیرهٔ جایگزینی و fallback غیراستریمی
  پوشش می‌دهند. مدل `auto` با SSE دستی تست شد و محتوای فارسی تکه‌تکه آمد.
- بعداً معلوم شد سه مدل از چهار مدل (`deepseek-v4-flash`، `gemini-3.5-flash`،
  `qwen3.8-flash`) روی پروکسی `unavailable_reason=no_key` هستند؛ فقط `gpt-oss-120b`
  و `auto` کار می‌کنند. مدل `auto` (روتر) به `config.json` اضافه و به‌عنوان
  `active_model` پیش‌فرض شد (`fallback_chain` = `openrouter/free`، `gemini-3.5-flash-lite`).
- تست زندهٔ مسیر واقعی: `POST /api/voice/turn/stream` با WAV ضبط‌شده، ترتیب
  `heard → sentence… → reply → done` و `timeline` را برگرداند. `auto` اولین توکن را
  در **۲٫۶s** داد، در حالی که `openrouter/free` در همان شرایط **۱۴٫۴s** بود.
  تست بعد از تغییر پیش‌فرض `model_used="auto"` و `switches=[]` برگرداند
  (زمان مغز ۲٫۱s)؛ تأخیر غالب حالا STT است (۵٫۷s)، نه مدل.

**۶) تست‌ها**

- `python -m unittest discover -s tests -v` → **۷۴/۷۴ قبول**.
- `node --test tests/vad.test.cjs` → **۱۱/۱۱ قبول** (۹ قبلی + ۲ پریست).
- `node --check static/app.js` و `node --check static/vad.js` سالم.
- تست‌های جدید: `SentenceStream` (۶)، `chat_stream` (۶)، fallback غیراستریمی (۱)،
  پریست VAD (۲)، و به‌روزرسانی تست UI برای `#vad-preset`.

**۷) نکته‌های باز**

- streaming STT (متن partial قبل از پایان نوبت) هنوز نیست.
- Silero VAD / WebRTC VAD هنوز وصل نشده؛ VAD فعلی انرژی + نویز تطبیقی است.
- barge-in واقعی نیاز به echo cancellation/WebRTC دارد.
- سرور Flask باید ری‌استارت شود و مرورگر hard refresh تا `app.js`/`vad.js` جدید Load شود.

### بهینه‌سازی تأخیر شنیدن (STT) — ۲۰۲۶-۱۲-۰۴

**۱) اندازه‌گیری**

- Shenava لوکال، اولین بار (cold start ONNX): **۵٫۲–۶٫۰s**.
- Shenava لوکال، warm: **۰٫۳۵–۰٫۴۸s**.
- Gemini API شنیدن، وقتی کار می‌کند: **~۵٫۴s**.
- Gemini API شنیدن، وقتی ۵۰۳ می‌دهد: ~۱٫۲s هدر، بعد لوکال.
- نتیجه: حتی API سالم از Shenava لوکالِ warm کندتر است؛ `auto` فقط برای
  «نقطه‌گذاری بهتر» API-first است.

**۲) cooldown خطای API — انجام شد**

- `stt.API_COOLDOWN_SECONDS = 60`: پس از خطای گذرا (شبکه/HTTP/تایم‌اوت) در حالت
  `auto`، تا ۶۰ ثانیه API دوباره امتحان نمی‌شود و Shenava مستقیم جواب می‌دهد.
- خطای پیکربندی (کلید/مدل/ارائه‌دهنده) با `STTError(..., transient=False)` cooldown
  نمی‌سازد؛ ذخیرهٔ تنظیمات هم `stt.clear_api_cooldown()` را صدا می‌زند.
- اثر: نوبت دوم به بعد ~۱s صرفه‌جویی (۰٫۴۸s و ۰٫۳۵s در برابر ۱٫۹s).

**۳) pre-warm Shenava — انجام شد**

- `stt.warm_local()` مدل را best-effort بارگذاری می‌کند.
- `app.py` هنگام `__main__` یک ترد daemon برای warm اجرا می‌کند تا نوبت اول
  هزینهٔ cold-start چندثانیه‌ای را ندهد (۵٫۲۴s در پس‌زمینه).

**۴) تست‌ها**

- `tests/test_stt_cooldown.py`: ۶ تست (transient→cooldown، config→بدون cooldown،
  success→پاک‌شدن، auto بدون لوکال→خطا، warm با/بدون مدل).
- `tests/test_settings.py::AutoStageTest` حالا `setUp` دارد که cooldown را پاک
  می‌کند تا تست‌ها ترتیب‌وابسته نباشند.
- کل: **۱۱۸/۱۱۸ تست Python** + **۱۱/۱۱ Node** قبول.

**۵) پیش‌فرض‌ها و TTS — انجام شد**

- `stages.listen` پیش‌فرض به **`local`** تغییر کرد (~۰٫۴s در برابر ~۵٫۴s API).
  گزینهٔ `auto` در تنظیمات با برچسب **«کیفیت (API اول)»** باقی ماند.
- `tts.py` هم همان cooldown را گرفت (`TTS_API_COOLDOWN_SECONDS = 60`):
  چون پاسخ جمله‌به‌جمله ساخته می‌شود، فقط جملهٔ اول در هر پنجره هزینهٔ خطای API
  را می‌دهد و بقیه مستقیم Piper می‌شوند.
- `tests/test_tts_cooldown.py`: ۴ تست.
- شاهد زنده در پاسخ دوجمله‌ای: جملهٔ ۰ `engine=piper` با «API: … 429»؛
  جملهٔ ۱ `engine=piper` با «API اخیراً خطا داد؛ ۵۶ ثانیه صرف‌نظر شد».
- `stages.speak` در این نصب `local` است؛ برای حداکثر سرعت همین می‌ماند.

**۶) انتخاب مدل شنیدن + بررسی به‌روزرسانی — انجام شد**

- `model_catalog.py` دو مدل را ثبت می‌کند: `shenava-koochik-1.0` (ONNX،
  sherpa-onnx، ۴۳۸MB، Apache-2.0) و `shenava-rizeh-1.5` (TZF، tinyasr WASM،
  ۳۵MB، GPL-3.0).
- `tinyasr_node.mjs`: اجرای Rizeh با WASM؛ حالت `--serve` یک فرایند پایدار که
  مدل را یک‌بار load می‌کند. `stt.py` با `_TinyAsrSidecar` همین را زنده نگه می‌دارد.
- `POST /api/models/local/select` مدل فعال را در `config.json` (`stt.local_model`)
  ذخیره و engineها را reset می‌کند؛ `POST /api/models/local/check-updates`
  `sha` مخزن HF را با `manifest.json` مقایسه می‌کند.
- UI: هر مدل کارت جدا با حجم/مجوز/توضیح + دکمهٔ دانلود یا فعال‌سازی؛ دکمهٔ
  «بررسی به‌روزرسانی» در سربرگ «مدل‌های لوکال».
- تست‌ها: `test_model_catalog.py` (۸)، `test_local_models_api.py` (۷)،
  `test_stt_local_model.py` (۵)، `test_update_check.py` (۵) + یک تست UI.
- شاهد زنده: دانلود Rizeh (~۲۴s)، فعال‌سازی، `listen_ms≈۱٫۹s`، متن درست.
  Koochik دوباره فعال شد: `listen_ms=0.54s`.
- اندازه‌گیری: Koochik warm ۰٫۳۱–۰٫۵۹s؛ Rizeh در WASM تک‌رشته ۱٫۹–۲٫۵s
  (کلیپ ۲٫۸s) و ۴٫۵s (کلیپ ۲۹s). Rizeh کوچک‌تر است ولی برای کلیپ کوتاه کندتر.
- بررسی واقعی HF: `sha` لوکال و ریموت Koochik یکی بود → «به‌روز است».

**۷) چرا Ava نصب نمی‌شد — انجام شد**

- علت: wheel «ava_tts 0.2.0» وابستگی‌های `numpy==1.26.4` و `sentencepiece==0.2.0`
  را پین می‌کند؛ هیچ‌کدام برای Python 3.13 wheel ندارند (numpy 1.26 تا ۳.۱۲،
  sentencepiece از 0.2.1 به بعد). pip از سورس می‌سازد و کامپایلر C نیست
  (`ERROR: Unknown compiler(s)`), پس کل نصب باطل می‌شد.
- `install_ava()` همهٔ وابستگی‌ها را یک‌جا نصب می‌کرد؛ یک شکست، همه را می‌برد.
  وزن‌ها روی دیسک می‌ماندند و وضعیت «نیمه‌نصب» با پیام گنگ می‌شد.
- حالا `ava_engine.install_blocker()` دلیل را برمی‌گرداند؛ `status()` فیلدهای
  `blocked`/`reason` دارد؛ `install_ava` به‌جای دانلود ۳۲۰MB بی‌مصرف،
  `unavailable` ثبت می‌کند و `POST /api/models/install {"which":"ava"}` با ۴۰۰
  همان دلیل را برمی‌گرداند.
- UI: برچسب «نصب‌شدنی نیست» و حذف دکمهٔ نصب برای Ava؛ دلیل کامل در متن کارت.
- تست‌ها: `test_ava_status.py` (۷ تست) + یک assert جدید در `test_ui_shell.py`.
  کل: **۱۱۸/۱۱۸ Python** + ۱۱/۱۱ Node.
- راه آینده (اختیاری): محیط Python 3.12 + PyTorch 2.6 (۲۰۴MB wheel، ~۲GB نصب) و
  تنظیم `ava_engine` روی همان مفسر؛ روی i3-3110M بدون AVX2 سرعت real-time
  تضمین نیست (آزمایش‌نشده).

**۸) تحقیق ۱۲ پروژهٔ فارسی صدا — انجام شد**

- گزارش: `docs/research/2026-12-04-persian-voice-projects-review.md`.
- ۱۲ مخزن + اکوسیستم Reza2kn بررسی شد (README، درخت فایل، سندهای فنی، متادیتای GitHub).
- سه ایدهٔ قابل اجرا: G2P عصبی/ارزیابی CER، کش + پیش‌ساخت TTS، دانلود قابل ادامه.
- اندازه‌گیری محلی Piper: RTF ۰٫۱۷–۰٫۱۹؛ بار اول صدا ۳٫۱s.
- اندازه‌گیری ttft: gemini-3.5-flash-lite ~۱٫۰s (پایدار)؛ openrouter/free
  ۱٫۴–۱۲٫۹s؛ auto ۲٫۳–۱۲٫۳s؛ gpt-oss-120b ۷٫۲s و ۴۲۹.
- نتیجه: گلوگاه اصلی مغز است، نه STT/TTS؛ پیش‌فرض پیشنهادی `gemini-3.5-flash-lite`.


## 1395-09-13 — voice-conversation-v1: backchannel (P3) — 2026-12-04

- **تاریخ:** ۱۴۰۵-۰۹-۱۳ (2026-12-04)
- **پروژه:** voice-conversation-v1 — مسیر C:/Users/AvAweb/Documents/OpenCode/04-coding/voice-conversation-v1
- **تغییر/تصمیم:** backchannel P3 به مسیر SSE اضافه شد. وقتی مدل فکر می‌کند (قبل از اولین توکن)، هر interval_ms میلی‌ثانیه یک پیام {"type":"backchannel","text":"..."} ارسال می‌شود تا کاربر بداند وضعیت inert نیست. قابلیت از config.json (backchannel.enabled/delay_ms/interval_ms) کنترل می‌شود. پیش‌فرض مقدار enabled: false دارد تا اعمال مشتری انجام نشود. 6 تست جدید برای backchannel: tests/test_backchannel.py.

- **تأثیر روی تست‌ها:** 138 تست Python + 11 تست Node همه با موفقیت عبور می‌کنند.
