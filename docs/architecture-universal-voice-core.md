# معماری هستهٔ صوتی فراگیر (Universal Voice Core)

> نسخهٔ ۰.۱ — ۲۰۲۶-۱۲-۰۸
> وضعیت: پیش‌نویس معماری برای بازطراحی پروژهٔ «ویس» به یک هستهٔ قابل استفاده در ویندوز، اندروید و وب.

---

## ۱. خلاصهٔ اجرایی

هدف این است که پروژهٔ فعلی از یک «اپ Flask + مرورگر» به یک **هستهٔ صوتی محلی (local voice core)** تبدیل شود که چند کلاینت نازک روی آن سوار می‌شوند:

- **ویندوز:** دکمهٔ شناور + دیکته در محل نشانگر در هر برنامه
- **اندروید:** صفحه‌کلید صوتی (IME) + حباب شناور
- **وب:** افزونهٔ مرورگر برای فیلدهای متنی صفحات
- **وب دمو:** همان رابط Flask فعلی به‌عنوان مرجع و محیط آزمایش

نتیجهٔ اصلی این سند:

1. **بله، هستهٔ فعلی قابل استفاده است، ولی باید از UI جدا شود.**
2. **دیکته (dictation) باید از دستیار (assistant) جدا باشد.** در دیکته، LLM به‌صورت پیش‌فرض دخالت نمی‌کند.
3. **STT فعلی batch است و برای تجربهٔ تایپ کافی نیست.** باید streaming ASR یا حداقل حالت «رها کن → درج کن» داشته باشیم.
4. **تزریق متن (text injection) سمت کلاینت است، نه سمت هسته.** هر پلتفرم آداپتر خودش را دارد.
5. **یک هستهٔ پایتونی روی اندروید/آی‌او‌اس اجرا نمی‌شود.** بین پلتفرم‌ها «پروتکل و مدل» را به اشتراک می‌گذاریم، نه runtime را.

---

## ۲. اهداف و غیراهداف

### اهداف (Goals)

- دیکتهٔ صوتی در محل نشانگر در برنامه‌های متنی رایج
- دکمهٔ شناور (floating button) کم‌مزاحمت و بدون دزدیدن فوکوس
- صفحهٔ تنظیمات واحد برای صدا، مدل، میان‌بر، حریم خصوصی و پروفایل برنامه‌ها
- کارکرد آفلاین با مدل محلی؛ امکان استفادهٔ ابری به‌صورت انتخابی
- تأخیر قابل‌قبول: اولین نتیجهٔ جزئی زیر ۵۰۰ms، متن نهایی زیر ۱ ثانیه بعد از پایان گفتار
- معماری چندکلاینتی با یک پروتکل پایدار
- قابلیت استفاده به‌عنوان SDK برای برنامه‌های دیگر (API محلی)

### غیراهداف (Non-goals در فاز اول)

- دستیار همه‌کارهٔ سیستم‌عامل (تولید کد، کنترل اپلیکیشن‌ها، …)
- تشخیص کلمهٔ بیدار (wake word) به‌صورت پیش‌فرض
- تایپ در iOS به‌صورت سراسری (محدودیت جدی پلتفرم)
- ترجمهٔ هم‌زمان
- ضبط و خلاصه‌سازی جلسات
- تایپ در محیط‌های امن (UAC، صفحهٔ قفل، فیلد رمز)

---

## ۳. اصول طراحی

| اصل | معنا در عمل |
|-----|--------------|
| **Core/UI separation** | هسته هیچ HTML و پنجره‌ای ندارد؛ فقط IPC و pipeline |
| **Local-first** | مسیر پیش‌فرض محلی است؛ ابر فقط با انتخاب کاربر |
| **Focus-safe** | پنجرهٔ شناور هرگز فوکوس را از برنامهٔ مقصد نمی‌گیرد |
| **No silent rewrite** | متن دیکته بدون اجازهٔ کاربر بازنویسی نمی‌شود |
| **Graceful degradation** | اگر streaming نبود، batch؛ اگر محلی نبود، ابری؛ اگر هیچ‌کدام نبود، خطای شفاف |
| **Thin clients** | کلاینت‌ها فقط UI، ضبط صدا و تزریق متن را می‌دانند |
| **Protocol first** | هر قابلیت جدید اول در پروتکل تعریف می‌شود، بعد در کلاینت‌ها |
| **Privacy by default** | ذخیرهٔ صدا/متن پیش‌فرض خاموش؛ لاگ‌ها بدون محتوا |
| **Measurable** | هر فاز معیار پذیرش و بودجهٔ تأخیر دارد |

---

## ۴. معماری کلی

### ۴.۱ نمای کلان

```mermaid
flowchart LR
  subgraph Clients["کلاینت‌ها"]
    W["Windows Overlay<br/>(Tauri)"]
    A["Android IME<br/>+ Bubble"]
    B["Browser Extension<br/>(MV3)"]
    D["Web Demo<br/>(Flask فعلی)"]
  end

  subgraph Core["Voice Core Daemon (بدون UI)"]
    P["Protocol Server<br/>IPC"]
    AU["Audio Pipeline<br/>Capture + VAD"]
    ASR["ASR Router<br/>Streaming / Batch"]
    TX["Text Pipeline<br/>Normalize + Punct + ITN"]
    LLM["LLM Gateway<br/>(اختیاری)"]
    TTS["TTS<br/>(اختیاری)"]
    CFG["Config + Secrets"]
    MD["Model Manager"]
  end

  W & A & B & D -->|"IPC محلی"| P
  P --> AU --> ASR --> TX
  TX -->|"حالت دیکته"| P
  TX -->|"حالت دستیار"| LLM --> TTS --> P
  CFG --- P
  MD --- ASR
```

نکتهٔ مهم: **تزریق متن داخل هسته نیست.** هسته متن نهایی را برمی‌گرداند و کلاینت با آداپتر خودش آن را در برنامهٔ مقصد می‌نویسد. دلیل: تزریق به فوکوس، مجوزها و APIهای هر OS وابسته است و نباید هسته را به یک پلتفرم قفل کند.

### ۴.۲ جریان «دیکته» (پیش‌فرض)

```mermaid
sequenceDiagram
  autonumber
  participant U as کاربر
  participant C as کلاینت
  participant K as هسته
  participant R as ASR

  U->>C: نگه‌داشتن میان‌بر
  C->>K: session.start (mode=dictation)
  loop هر ۲۰ms
    C->>K: audio.frame (PCM16)
    K->>R: frame
    R-->>K: partial
    K-->>C: partial
    C->>C: جایگزینی متن در حال تکمیل
  end
  U->>C: رها کردن میان‌بر
  C->>K: session.stop
  K->>R: finalize
  R-->>K: final
  K-->>C: final
  C->>C: commit در محل نشانگر
```

### ۴.۳ جریان «دستیار» (اختیاری)

```mermaid
sequenceDiagram
  participant C as کلاینت
  participant K as هسته
  C->>K: assistant.ask (text یا audio)
  K->>K: STT → LLM → TTS
  K-->>C: answer.text
  K-->>C: answer.audio (chunked)
  C->>C: پخش صدا
```

### ۴.۴ ماشین حالت نشست

```mermaid
stateDiagram-v2
  [*] --> Idle
  Idle --> Arming: hotkey down
  Arming --> Listening: stream ready
  Listening --> Finalizing: hotkey up / endpoint
  Finalizing --> Injecting: final text
  Injecting --> Idle: success
  Listening --> Cancelled: Esc
  Finalizing --> Error: timeout / ASR fail
  Injecting --> Error: injection fail
  Error --> Idle: dismiss / retry
  Cancelled --> Idle
```

---

## ۵. مؤلفه‌ها

### ۵.۱ Audio Pipeline

- فرمت داخلی: **PCM16 LE، 16kHz، mono، فریم‌های ۲۰ms** (۶۴۰ بایت)
- VAD: فریم‌های ۱۰ms، آستانهٔ قابل تنظیم، **pre-roll ۳۰۰ms** برای از دست نرفتن هجای اول
- Endpointing: سکوت ۳۰۰–۷۰۰ms (پروفایل‌محور)
- AEC/NS: در دسکتاپ با WebRTC Audio Processing؛ در اندروید از قابلیت سیستم
- انتخاب دستگاه: دستگاه پیش‌فرض + انتخاب دستی + مدیریت hot-plug
- نشانگر ضبط: همیشه روشن و قابل‌دیدن؛ ضبط مخفی ممنوع

### ۵.۲ ASR Router

رابط مشترک:

```python
class StreamingRecognizer:
    def start(self, cfg) -> None: ...
    def push(self, frame: bytes) -> None: ...
    def poll(self) -> list[AsrEvent]: ...   # partial | final | error
    def stop(self) -> None: ...
```

ترتیب انتخاب (router):

1. **Local streaming** (اگر مدل و CPU کافی بود)
2. **Cloud realtime** (اگر کاربر اجازه داد)
3. **Local batch** (حالت سازگاری)

واقعیت مهم دربارهٔ فارسی:

- مدل محلی فعلی (Shenava Koochik) **offline/batch** است.
- streaming محلی فارسی محدود است؛ ممکن است نیاز به مدل online یا fine-tune داشته باشیم.
- **pseudo-streaming** با تکه‌های ۱.۵–۲ ثانیه‌ای برای حالت composing توصیه نمی‌شود (خطا در مرز تکه‌ها و تأخیر بالا).
- برای MVP، ترکیب «VAD + batch» با درج یک‌باره در پایان گفتار، تجربهٔ قابل‌قبولی می‌دهد؛ streaming در فاز بعد.

### ۵.۳ Text Pipeline

مراحل:

1. نرمال‌سازی فارسی: ی/ک عربی، نیم‌فاصله، اعداد فارسی/لاتین
2. restoration علائم نگارشی (قاعده‌محور + مدل اختیاری)
3. ITN: «بیست و سه» → «۲۳»، تاریخ، ساعت، پول
4. واژگان سفارشی: نام افراد، اصطلاحات، hotwords
5. دستورهای صوتی: «کاما»، «نقطه»، «خط جدید»، «پاک کن»، «آخرین جمله را حذف کن»
6. LLM post-edit **فقط با دستور صریح** و با محافظ diff (متن نباید بی‌دلیل تغییر کند)

### ۵.۴ LLM Gateway و TTS

- `brain.py` فعلی پایهٔ خوبی است: provider/model، fallback، streaming.
- برای دیکته پیش‌فرض خاموش.
- برای دستیار: پاسخ متنی + TTS اختیاری.
- TTS پیش‌فرض فقط در حالت دستیار یا «بازخوانی متن تایپ‌شده» با درخواست کاربر.

### ۵.۵ Config و Secrets

- `core.json` با schema version و مهاجرت خودکار
- **رازها در keychain سیستم**:
  - Windows: Credential Manager / DPAPI
  - Android: Keystore
  - macOS: Keychain
- `.env` فقط برای محیط توسعه/وب دمو می‌ماند؛ در محصول مصرفی استفاده نمی‌شود
- پروفایل per-app: نام فایل اجرایی/package/domain → روش تزریق، واژگان، زبان
- تنظیمات قابل export/import (بدون راز)

### ۵.۶ Model Manager

- manifest امضاشده: URL، SHA-256، حجم، مجوز، حداقل RAM/CPU
- دانلود resumable + بررسی یکپارچگی + نصب اتمی
- نمایش مصرف دیسک، حذف، به‌روزرسانی
- بستهٔ آفلاین اختیاری
- بررسی مجوز مدل‌ها قبل از توزیع در محصول

### ۵.۷ Protocol Server

- IPC محلی، نه سرور عمومی
- **Windows:** named pipe `\\.\pipe\voicecore-<sid>` با DACL فقط برای کاربر جاری
- **macOS/Linux:** Unix socket با مجوز `0600`
- **Web Demo / مرورگر:** WebSocket روی `127.0.0.1` با پورت تصادفی + توکن ۳۲ بایتی + بررسی `Origin`
- کشف سرویس: فایل `runtime.json` در پوشهٔ دادهٔ کاربر (پورت، PID، نسخه، توکن کوتاه‌عمر)
- نسخه‌بندی پروتکل: `v: 1` در همهٔ پیام‌ها؛ تغییر ناسازگار → `v: 2`

---

## ۶. پروتکل v1

### ۶.۱ اصول

- کنترل: پیام‌های JSON
- صدا: فریم‌های binary (بدون base64) روی همان اتصال
- هر نشست `session_id` دارد
- هر utterance یک `segment` دارد و هر نتیجهٔ جزئی یک `revision`
- **partial قابل‌حذف است، final تضمین‌شده است**
- backpressure: اگر صف partial پر شد، قدیمی‌ترین دور ریخته می‌شود

### ۶.۲ پیام‌های کنترلی (نمونه)

```json
{"v":1,"type":"hello","client":{"name":"windows-overlay","version":"0.1.0","platform":"win32"}}
{"v":1,"type":"hello.ok","server":{"version":"0.1.0","capabilities":["streaming","dictation","assistant","inject.report"]}}
```

```json
{"v":1,"type":"session.start","session_id":"s-1","mode":"dictation","language":"fa","audio":{"codec":"pcm16","rate":16000,"channels":1,"frame_ms":20}}
```

```json
{"v":1,"type":"partial","session_id":"s-1","segment":0,"revision":3,"text":"سلام می‌خواستم"}
{"v":1,"type":"final","session_id":"s-1","segment":0,"text":"سلام، می‌خواستم بپرسم."}
```

```json
{"v":1,"type":"inject.report","session_id":"s-1","ok":true,"method":"sendinput","chars":24}
{"v":1,"type":"cancel","session_id":"s-1","reason":"user_escape"}
```

```json
{"v":1,"type":"error","session_id":"s-1","code":"ASR_UNAVAILABLE","message":"مدل محلی بارگذاری نشد","retryable":true}
```

### ۶.۳ فریم صوتی binary

```text
byte 0      : version (1)
byte 1      : type (1 = audio)
bytes 2..5  : sequence (uint32 LE)
bytes 6..13 : timestamp_ms (uint64 LE)
bytes 14..  : PCM16 LE payload
```

### ۶.۴ RPC تنظیمات

```json
{"v":1,"id":"r1","type":"config.get","keys":["audio","hotkeys","stt"]}
{"v":1,"id":"r1","type":"config.patch","patch":{"hotkeys":{"dictation":"Ctrl+Alt+Space"}}}
{"v":1,"id":"r2","type":"models.list"}
{"v":1,"id":"r3","type":"models.install","model_id":"shenava-koochik"}
{"v":1,"id":"r4","type":"health.check"}
```

### ۶.۵ کدهای خطا

| کد | معنا | retryable |
|----|------|-----------|
| `AUTH_FAILED` | توکن/IPC نامعتبر | خیر |
| `PROTOCOL_MISMATCH` | نسخهٔ ناسازگار | خیر |
| `AUDIO_DEVICE_LOST` | دستگاه قطع شد | بله |
| `ASR_UNAVAILABLE` | مدل/سرویس آماده نیست | بله |
| `ASR_TIMEOUT` | پاسخ دیر شد | بله |
| `NETWORK_ERROR` | خطای ابری | بله |
| `INJECTION_FAILED` | تزریق انجام نشد | بله |
| `TARGET_SENSITIVE` | فیلد حساس/امن | خیر |
| `CANCELLED` | لغو کاربر | خیر |
| `RATE_LIMITED` | محدودیت provider | بله |

### ۶.۶ بودجهٔ تأخیر (هدف، نه تضمین)

| مرحله | هدف |
|-------|------|
| فشردن کلید → شروع ضبط | < ۵۰ms |
| اولین partial | ۳۰۰–۵۰۰ms (ابر) / ۵۰۰–۹۰۰ms (محلی) |
| final بعد از پایان گفتار | ۳۰۰–۸۰۰ms |
| تزریق متن | < ۳۰ms |
| باز شدن تنظیمات | < ۲۰۰ms |

---

## ۷. کلاینت‌ها

### ۷.۱ ویندوز (اولویت اول)

**پیشنهاد فنی:** Tauri + یک helper بومی کوچک (Rust) برای تزریق و میان‌بر.

- پنجرهٔ شناور: `WS_EX_TOPMOST | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW`
- DPI-aware، RTL، قابل‌درگ، snap به لبه
- میان‌بر سراسری: hold-to-talk یا toggle (قابل تنظیم + تشخیص تعارض)
- تزریق:
  1. **UI Automation** برای بررسی فیلد مقصد (IsPassword، IsEnabled، الگو)
  2. **SendInput + KEYEVENTF_UNICODE** برای درج مستقیم
  3. **Clipboard fallback** (ذخیره/بازگردانی کلیپ‌بورد) برای کنترل‌های مقاوم
- ممنوعیت تزریق در secure desktop و پنجره‌های elevated (بدون helper ادمین)
- tray icon + auto-start + single-instance
- امضای کد (Authenticode) برای کاهش هشدارهای آنتی‌ویروس

### ۷.۲ اندروید (اولویت دوم)

**روش درست: صفحه‌کلید سفارشی (IME)، نه Accessibility.**

- `InputMethodService` با `setComposingText` / `commitText` / `deleteSurroundingText`
- حباب شناور (`TYPE_APPLICATION_OVERLAY`) فقط برای شروع/توقف و وضعیت
- برای باز شدن کیبورد در فیلد فعال: `requestShowSelf` (نیازمند بررسی نسخه‌های API) یا هدایت کاربر
- Foreground service با نوع `microphone` (الزام اندروید ۱۴+)
- مجوزها: `RECORD_AUDIO`، `SYSTEM_ALERT_WINDOW`، `POST_NOTIFICATIONS`
- مصرف باتری: توقف کامل ASR در حالت idle؛ unload مدل بعد از بی‌کاری
- توزیع: APK/AAB، بررسی سیاست Play برای IME و overlay

محدودیت‌ها:

- کاربر باید کیبورد را یک‌بار انتخاب کند
- بعضی اپ‌ها کیبورد سفارشی را مسدود می‌کنند
- IME در فیلدهای امن عمل نمی‌کند

### ۷.۳ افزونهٔ مرورگر (وب)

- Manifest V3 + content script
- درج در `document.activeElement`
- برای inputهای کنترل‌شده (React/Vue): استفاده از native setter + `InputEvent`
- پشتیبانی از iframe (با host permissions) و shadow DOM
- مسدودسازی `type=password` و فیلدهای پرداخت
- صفحات `chrome://`، PDF viewer و برخی اپ‌های canvas پشتیبانی نمی‌شوند
- گزینهٔ «فقط دیکته» در popup + میان‌بر داخلی

### ۷.۴ وب دمو (فعلی)

- همان Flask app فعلی می‌ماند برای تست pipeline و نمایش
- به‌عنوان مرجع رفتار (reference implementation)
- در محصول نهایی، جای اصلی را به هستهٔ daemon می‌دهد

### ۷.۵ macOS / Linux / iOS

| پلتفرم | امکان | روش | محدودیت اصلی |
|--------|-------|-----|----------------|
| macOS | ✅ | `AXUIElement` + `CGEventPost` | مجوز Accessibility/Input Monitoring |
| Linux X11 | ✅ | XTEST / `xdotool` | — |
| Linux Wayland | ⚠️ | `ydotool`/uinput یا IME | تزریق سراسری عمداً محدود است |
| iOS | ⚠️ | keyboard extension | بدون overlay؛ حافظهٔ محدود؛ دسترسی محدود |

---

## ۸. بازآرایی مخزن (Refactor)

### ۸.۱ ساختار پیشنهادی

```text
voice-core/
├─ core/
│  └─ voicecore/
│     ├─ audio/          # capture, vad, pre-roll, devices
│     ├─ asr/            # router, streaming, batch, local, cloud
│     ├─ llm/            # gateway, fallback (از brain.py)
│     ├─ tts/            # piper/api (از tts.py)
│     ├─ live/           # realtime duplex (از live.py)
│     ├─ text/           # normalize, punct, itn, commands
│     ├─ config/         # schema, migration, secrets
│     ├─ models/         # manifest, downloader, integrity
│     ├─ protocol/       # v1 messages, validation
│     └─ server/         # IPC server, sessions, auth
├─ protocol/
│  └─ v1/                # JSON Schema + codegen
├─ clients/
│  ├─ windows-tauri/
│  ├─ android-ime/
│  ├─ browser-ext/
│  └─ web-demo/          # Flask فعلی
├─ tests/
│  ├─ contract/
│  ├─ latency/
│  └─ e2e/
├─ docs/
└─ scripts/
```

### ۸.۲ نگاشت فایل‌های فعلی

| فعلی | مقصد |
|------|------|
| `app.py` | `clients/web-demo/` + منطق مشترک به `core/server/` |
| `stt.py` | `core/asr/` (batch + local) |
| `tts.py` | `core/tts/` |
| `brain.py` | `core/llm/` |
| `live.py` | `core/live/` |
| `config_store.py` | `core/config/` (تفکیک secrets) |
| `model_installer.py` | `core/models/` |
| `readiness.py` | `core/models/readiness.py` |
| `persian_text.py` | `core/text/` |
| `audio.py` | `core/audio/` |
| `static/vad.js` | `clients/shared/vad/` (کلاینت) |
| `templates/`, `static/app.js` | `clients/web-demo/` |
| `tests/` | `tests/` (تفکیک contract/latency/e2e) |

### ۸.۳ قاعدهٔ مهاجرت

- هیچ تغییر رفتاری در فاز ۰ جز جداسازی.
- APIهای عمومی (`transcribe`, `synthesize`, `chat_stream`) حفظ می‌شوند تا تست‌های فعلی پاس بمانند.
- `app.py` تا پایان فاز ۲ به کار خود ادامه می‌دهد؛ حذف نمی‌شود.

---

## ۹. امنیت و حریم خصوصی

### ۹.۱ مدل تهدید

| تهدید | مسیر | کاهش |
|-------|------|------|
| اتصال وب‌سایت مخرب به IPC | `ws://127.0.0.1` | named pipe/Unix socket + توکن + بررسی Origin |
| شنود صدا | شبکه/ابر | local-first، نشانگر روشن، رضایت صریح |
| نشت کلیپ‌بورد | fallback | بازگردانی فوری + پاک‌سازی + عدم استفاده در فیلد حساس |
| تزریق در فیلد رمز | فوکوس اشتباه | UIA/IME sensitive check + مسدودسازی |
| لاگ حاوی متن | دیباگ | redaction پیش‌فرض، debug opt-in |
| زنجیرهٔ تأمین مدل | دانلود | HTTPS + SHA-256 + manifest امضا |
| به‌روزرسانی مخرب | updater | امضای بسته + rollback |
| هوک سراسری | آنتی‌ویروس | فقط میان‌بر محدود، امضای کد، مستندسازی |

### ۹.۲ قواعد سخت

- ضبط بدون نشانگر بصری ممنوع.
- متن/صدا پیش‌فرض ذخیره نمی‌شود.
- در secure desktop (UAC) و صفحهٔ قفل هیچ تزریقی انجام نمی‌شود.
- کلیدهای API فقط در keychain؛ هیچ‌وقت در `config.json` یا log.
- هر کلاینت باید بتواند «حالت کاملاً آفلاین» را اجباری کند.

---

## ۱۰. کارایی و منابع

| شاخص | هدف |
|-------|------|
| RAM در idle (با مدل بارگذاری‌شده) | < ۴۰۰MB |
| RAM در حالت فعال | < ۱GB |
| CPU idle | < ۵٪ |
| CPU فعال (۴ هسته) | < ۵۰٪ |
| مصرف باتری اندروید (idle) | < ۳٪ در ساعت |
| نرخ crash-free | > ۹۹.۵٪ |
| موفقیت تزریق در اپ‌های پشتیبانی‌شده | > ۹۸٪ |
| از دست رفتن فوکوس | ۰ مورد |

این اهداف پس از اندازه‌گیری واقعی روی دستگاه‌های مرجع بازنگری می‌شوند.

---

## ۱۱. تست و تضمین کیفیت

### ۱۱.۱ سطوح تست

1. **Unit:** نرمال‌سازی، ITN، VAD، router، config migration
2. **Contract:** پیام‌های پروتکل با golden files؛ سازگاری v1
3. **Integration:** ASR جعلی (fake) + injector جعلی برای CI
4. **Latency:** WAVهای از پیش ضبط‌شده؛ اندازه‌گیری partial/final p50/p95
5. **E2E ویندوز:** Notepad، Word، Chrome، VS Code، Terminal
6. **E2E اندروید:** UI Automator روی ایمولاتور + دستگاه واقعی
7. **E2E وب:** Playwright + افزونه
8. **Privacy:** تلاش تزریق در فیلد رمز باید رد شود
9. **Focus:** هنگام دیکته، پنجرهٔ مقصد فوکوس خود را از دست ندهد
10. **Soak:** ۸ ساعت idle و ۲ ساعت استفادهٔ پیوسته

### ۱۱.۲ کیفیت فارسی

- مجموعهٔ تست CER/WER فارسی (سخت‌خوانی، محاوره، اسم خاص، عدد)
- آستانهٔ regression: بدتر شدن بیش از ۵٪ نسبی = شکست build
- ماتریس: محلی / ابری / ترکیبی

---

## ۱۲. بسته‌بندی و توزیع

| پلتفرم | بسته | نکته |
|--------|------|------|
| ویندوز | MSI/EXE (+ sidecar) | Authenticode، auto-update امضا‌شده |
| اندروید | APK/AAB | keystore، سیاست Play، حجم مدل |
| وب | Chrome/Firefox extension | review، حداقل permissions |
| هسته | executable/سرویس | PyInstaller یا Rust؛ uninstall پاک |
| مدل‌ها | دانلود first-run | resumable، checksum، آفلاین‌پک |

---

## ۱۳. ریسک‌ها و کاهش

| ریسک | احتمال | اثر | کاهش |
|------|---------|-----|------|
| کیفیت streaming فارسی ضعیف | بالا | بالا | MVP با batch؛ ارزیابی مدل‌ها؛ fine-tune |
| تأخیر روی سخت‌افزار ضعیف | بالا | متوسط | مدل کوچک‌تر؛ ابر اختیاری؛ unload مدل |
| تزریق در اپ‌های سفارشی | متوسط | بالا | UIA + کلیپ‌بورد + پروفایل per-app |
| محدودیت background اندروید | متوسط | متوسط | foreground service + IME |
| Wayland / iOS | بالا | متوسط | خارج از دامنهٔ اولیه؛ مستندسازی |
| حجم و RAM مدل | متوسط | متوسط | دانلود اختیاری؛ نسخهٔ کوچک |
| نگهداری سه کلاینت | بالا | بالا | پروتکل مشترک؛ کلاینت نازک؛ CI ماتریسی |
| هشدار آنتی‌ویروس | متوسط | متوسط | امضای کد؛ رفتار شفاف |
| انتظار «تایپ در همه‌جا» | متوسط | متوسط | پیام واضح دربارهٔ محدودیت‌ها |
| نشت داده | کم | بالا | local-first، redaction، keychain |

---

## ۱۴. نقشهٔ راه

### فاز ۰ — پایه (۱–۲ هفته)

- بازآرایی مخزن طبق بخش ۸
- پروتکل v1 + JSON Schema + تست contract
- daemon بدون UI که WAV می‌گیرد و متن چاپ می‌کند
- **معیار پذیرش:** CLI دیکته کار کند؛ تست‌های فعلی پاس بمانند.

### فاز ۱ — MVP ویندوز (۲–۳ هفته)

- overlay شناور focus-safe + tray + میان‌بر
- دیکتهٔ batch در Notepad/Chrome
- تنظیمات: دستگاه، میان‌بر، مدل، حریم خصوصی
- keychain برای رازها
- **معیار پذیرش:** ۱۰ جملهٔ فارسی در ۳ اپ مختلف بدون از دست رفتن فوکوس.

### فاز ۲ — Streaming و تجربهٔ تایپ (۳–۵ هفته)

- partial + composing + final
- endpointing و pre-roll
- پروفایل per-app و واژگان سفارشی
- بودجهٔ تأخیر بخش ۶.۶
- **معیار پذیرش:** p95 اولین partial < ۹۰۰ms؛ p95 final < ۱.۲s.

### فاز ۳ — اندروید (۴–۶ هفته)

- IME + حباب شناور + foreground service
- زنجیرهٔ محلی/ابری + مدیریت باتری
- **معیار پذیرش:** دیکته در ۵ اپ رایج اندروید؛ idle battery < ۳٪/h.

### فاز ۴ — افزونهٔ مرورگر (۲–۳ هفته)

- درج در input/textarea/contenteditable
- پشتیبانی React/Vue و iframe
- **معیار پذیرش:** دیکته در Gmail، GitHub، Google Docs (تا حد امکان).

### فاز ۵ — سخت‌سازی و انتشار (۲–۴ هفته)

- امضای بسته‌ها، auto-update، accessibility، مستندات، beta
- **معیار پذیرش:** نصب تمیز روی دستگاه بدون ابزار توسعه.

---

## ۱۵. تصمیمات باز (ADRs)

| شناسه | تصمیم | گزینه‌ها |
|-------|-------|----------|
| ADR-001 | زبان هسته | Python (سرعت توسعه) / Rust (کارایی و توزیع) |
| ADR-002 | IPC | named pipe / Unix socket / WebSocket محلی |
| ADR-003 | استراتژی ASR | batch اول / streaming اول / ترکیبی |
| ADR-004 | پوستهٔ ویندوز | Tauri / Electron / native |
| ADR-005 | روش پیش‌فرض تزریق | SendInput / Clipboard / UIA |
| ADR-006 | محل رازها | keychain OS / فایل رمزگذاری‌شده |
| ADR-007 | توزیع مدل | first-run download / bundled |
| ADR-008 | مجوز پروژه | MIT / Apache-2.0 / proprietary |

پیشنهاد اولیه: **Python برای هسته + Tauri برای ویندوز**، با مرزبندی پروتکل تا مهاجرت بعدی به Rust ممکن باشد.

---

## ۱۶. معیار موفقیت محصول

- کاربر بتواند در Notepad، مرورگر و Slack/Telegram دیکته کند و متن در محل نشانگر ظاهر شود.
- هیچ‌وقت فوکوس از برنامهٔ مقصد دزدیده نشود.
- متن نهایی بدون بازنویسی بی‌اجازه باشد.
- حالت آفلاین کامل قابل انتخاب باشد.
- تنظیمات در کمتر از ۲ دقیقه در اولین اجرا قابل انجام باشد.
- نرخ اصلاح دستی کاربر کمتر از ۵٪ کلمات باشد (هدف اولیه).

---

## ۱۷. واژه‌نامه

| اصطلاح | معنا |
|--------|------|
| **ASR / STT** | تبدیل گفتار به متن |
| **TTS** | تبدیل متن به گفتار |
| **VAD** | تشخیص فعالیت صوتی |
| **Endpointing** | تشخیص پایان گفتار |
| **Partial** | نتیجهٔ جزئی و قابل‌تغییر |
| **Final** | متن نهایی یک utterance |
| **ITN** | نرمال‌سازی متن به عدد/زمان/تاریخ |
| **IME** | صفحه‌کلید ورودی سیستم (اندروید) |
| **UIA** | UI Automation ویندوز |
| **Focus-safe** | بدون دزدیدن فوکوس برنامهٔ مقصد |
| **Composing text** | متن در حال تکمیل که هنوز commit نشده |
| **Hotword** | واژهٔ تقویتی برای تشخیص بهتر |

---

## ۱۸. پیوست: نمونهٔ سناریوی کامل

```text
1. کاربر در VS Code روی فیلد جست‌وجو کلیک می‌کند.
2. Ctrl+Alt+Space را نگه می‌دارد.
3. کلاینت session.start می‌فرستد و فریم‌ها را stream می‌کند.
4. هسته partial می‌فرستد: «تست» → «تست کردن» → «تست کردن یک»
5. کلاینت متن composing را جایگزین می‌کند (بدون commit).
6. کاربر کلید را رها می‌کند.
7. هسته final می‌فرستد: «تست کردن یک قابلیت جدید».
8. کلاینت final را commit می‌کند و inject.report می‌فرستد.
9. اگر کاربر Esc بزند، cancel می‌شود و متن composing پاک می‌شود.
```

---

*این سند یک پیش‌نویس است؛ پس از انتخاب ADRها و اندازه‌گیری فاز ۰ به‌روزرسانی می‌شود.*
