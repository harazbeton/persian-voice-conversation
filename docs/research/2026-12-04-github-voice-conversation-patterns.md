# تحقیق الگوهای پیاده‌سازی مکالمهٔ صوتی پیوسته (GitHub)

**تاریخ:** ۲۰۲۶-۱۲-۰۴  
**دامنه:** ۲۰ پروژهٔ متن‌باز مرتبط با دستیار صوتی، مکالمهٔ پیوسته، تشخیص نوبت (turn detection)، STT/TTS کم‌تأخیر و انتقال صدا.  
**روش:** جست‌وجوی GitHub API + بررسی توضیحات/README سطح بالا. این تحقیق **ممیزی کد** نیست؛ مواردی که در README صریح نبوده‌اند با «فرضیه» علامت‌گذاری شده‌اند. ستاره‌ها snapshot تاریخ ۲۰۲۶-۱۲-۰۴ هستند.

---

## ۱) جدول مقایسه — چارچوب‌های کامل و پلتفرم‌ها

| پروژه | ستاره | الگوی اصلی | تشخیص نوبت / Barge-in | مزیت کلیدی | محدودیت کلیدی |
|---|---:|---|---|---|---|
| [pipecat-ai/pipecat](https://github.com/pipecat-ai/pipecat) | ۱۷٬۵۹۷ | Pipeline مبتنی بر frame، ترنسپورت‌های WebRTC/WebSocket/Daily | VAD + قلاب‌های turn detection؛ barge-in دارد | ماژولار، production‑ready، integrations زیاد، کنترل کامل روی هر stage | برای یک اپ کوچک Flask سنگین است؛ منحنی یادگیری دارد |
| [livekit/agents](https://github.com/livekit/agents) | ۱۵٬۴۶۷ | WebRTC + عامل‌های realtime | VAD و turn detector داخلی؛ interruption | تأخیر شبکهٔ کم، echo cancellation، مقیاس‌پذیری | نیاز به LiveKit server و زیرساخت جدا |
| [vocodedev/vocode-core](https://github.com/vocodedev/vocode-core) | ۳٬۸۱۲ | Streaming STT → LLM → TTS، اتصال Twilio/WebRTC | VAD؛ پشتیبانی barge-in «فرضیه» | ساده و ماژولار برای شروع | نسبت به Pipecat/LiveKit اکوسیستم کوچک‌تری دارد |
| [dograh-hq/dograh](https://github.com/dograh-hq/dograh) | ۶٬۳۲۸ | پلتفرم self-hosted، Pipecat، تلفن و WebRTC | VAD/turn + barge-in | ویژگی‌های production (workflow، تلفن، BYOK) | برای یک پروژهٔ تک‌کاربره overkill است |
| [stimm-ai/stimm](https://github.com/stimm-ai/stimm) | ۵۳ | Orchestration روی LiveKit/WebRTC | VAD؛ barge-in «فرضیه» | تمرکز روی WebRTC و تأخیر کم | پروژهٔ جوان و کوچک |
| [opendilab/CleanS2S](https://github.com/opendilab/CleanS2S) | ۵۴۳ | Speech-to-Speech تمام‌دوبلکس در یک فایل | مدل‌محور؛ full-duplex | نمونهٔ سادهٔ S2S و streaming | آزمایشی، وابسته به GPU/مدل، کنترل کمتر روی متن |
| [fluxions-ai/vui](https://github.com/fluxions-ai/vui) | ۷۸۷ | TTS کوچک و streaming روی CPU | N/A (فقط TTS) | TTS بسیار سبک، مناسب edge | فقط TTS است، عامل کامل نیست |
| [RasaHQ/rasa](https://github.com/RasaHQ/rasa) | ۲۱٬۴۱۰ | NLU + dialogue management | اتصال به کانال صوتی، نه pipeline صوتی | دیالوگ و NLU قوی | برای latency صوتی ساخته نشده |
| [Rhasspy/rhasspy](https://github.com/Rhasspy/rhasspy) | ۲٬۷۵۱ | دستیار آفلاین، wake word، STT/TTS محلی | VAD/wake word؛ barge-in محدود | حریم خصوصی و آفلاین | معماری قدیمی‌تر، راه‌اندازی پیچیده |
| [OpenVoiceOS/ovos-core](https://github.com/OpenVoiceOS/ovos-core) | ۳۰۴ | پلتفرم دستیار FOSS و skill‑محور | VAD/wake word | توسعه‌پذیری بالا | اکوسیستم و پیچیدگی زیاد |

---

## ۲) جدول مقایسه — بلوک‌های سازندهٔ کم‌تأخیر

| پروژه | ستاره | نقش | مزیت کلیدی | محدودیت کلیدی |
|---|---:|---|---|---|
| [KoljaB/RealtimeSTT](https://github.com/KoljaB/RealtimeSTT) | ۱۰٬۲۶۸ | STT کم‌تأخیر + VAD + wake word | ring buffer، endpointing آماده، مناسب مکالمهٔ پیوسته | Python desktop؛ مستقیماً در مرورگر اجرا نمی‌شود |
| [KoljaB/RealtimeTTS](https://github.com/KoljaB/RealtimeTTS) | ۴٬۰۶۲ | TTS streaming | chunking جمله‌ای و پخش تدریجی | سمت سرور؛ برای وب باید adapter نوشت |
| [KoljaB/LocalAIVoiceChat](https://github.com/KoljaB/LocalAIVoiceChat) | ۷۳۹ | نمونهٔ کامل STT+LLM+TTS محلی | مرجع خوب برای pipeline محلی | سنگین و desktop‑محور |
| [sshah03/CueLight](https://github.com/sshah03/CueLight) | ۱۵ | تشخیص پایان نوبت (end-of-turn) | مدل ۰٫۵M/۲MB، هر ۲۰ms، کاهش false endpoint | پروژهٔ جدید؛ نیاز به integration |
| [attenlabs/saa-sdk](https://github.com/attenlabs/saa-sdk) | ۱۳۴ | Addressee detection قبل از STT | نادیده‌گرفتن صدای پس‌زمینه و echo خود TTS؛ کمک به barge-in | مدل/وابستگی اضافه |
| [rhasspy/piper](https://github.com/rhasspy/piper) | ۱۱٬۳۴۶ | TTS محلی سریع | کیفیت خوب، مدل‌های کوچک، latency پایین | فقط TTS |
| [SYSTRAN/faster-whisper](https://github.com/SYSTRAN/faster-whisper) | ۲۷٬۲۲۴ | STT سریع با CTranslate2 | سرعت بالا روی CPU/GPU | خودش agent کامل نیست |
| [snakers4/silero-vad](https://github.com/snakers4/silero-vad) | ۱۰٬۸۲۷ | VAD از پیش آموزش‌دیده | دقت خوب، ONNX، سبک | فقط VAD |
| [wiseman/py-webrtcvad](https://github.com/wiseman/py-webrtcvad) | ۲٬۵۰۳ | VAD مبتنی بر WebRTC | بسیار سبک و سریع | در نویز ضعیف‌تر از مدل‌های جدید |
| [coqui-ai/TTS](https://github.com/coqui-ai/TTS) | ۴۶٬۲۹۵ | جعبه‌ابزار TTS | تنوع مدل و کیفیت بالا | سنگین‌تر؛ برای realtime نیاز به بهینه‌سازی |

---

## ۳) الگوهای اصلی که از این پروژه‌ها بیرون می‌آید

### الگوی A — Cascaded Streaming (رایج‌ترین)
`mic → VAD → STT → LLM (stream) → TTS (stream/sentence) → speaker`

- نمونه‌ها: Pipecat، Vocode، Dograh، RealtimeSTT/RealtimeTTS.
- مزیت: کنترل روی هر مرحله، امکان تعویض provider، دیباگ آسان‌تر.
- عیب: latency جمعی چند مرحله؛ نیاز به بهینه‌سازی sentence-level و queue.

### الگوی B — Speech-to-Speech
`mic → مدل S2S → speaker`

- نمونه‌ها: CleanS2S، Vui، Openai Realtime demo.
- مزیت: کمترین latency و طبیعی‌ترین مکالمه.
- عیب: vendor/model lock-in، کنترل کمتر روی متن/دستور، هزینهٔ GPU.

### الگوی C — WebRTC Transport
- نمونه‌ها: LiveKit Agents، Stimm، Dograh.
- مزیت: jitter buffer، echo cancellation، مقیاس‌پذیری.
- عیب: زیرساخت سنگین‌تر؛ برای localhost تک‌کاربره لازم نیست.

### الگوی D — Turn Detection Model‑based
- نمونه‌ها: CueLight، SAA SDK.
- مزیت: کاهش قطع‌شدن اشتباه و تشخیص بهتر پایان جمله.
- عیب: مدل اضافه و نیاز به tuning.

### الگوی E — Offline/Local
- نمونه‌ها: Rhasspy، OVOS، Piper، faster-whisper.
- مزیت: حریم خصوصی و هزینهٔ صفر.
- عیب: کیفیت/سرعت وابسته به سخت‌افزار.

---

## ۴) توصیه برای پروژهٔ فعلی (Flask + WebAudio + SSE)

**بهترین الگو برای این پروژه:** **A (Cascaded Streaming) با VAD سبک و TTS جمله‌به‌جمله**، نه WebRTC و نه S2S.

دلیل:
- پروژه تک‌کاربره و localhost است؛ WebRTC/Pipecat زیرساخت اضافه می‌خواهد.
- مرورگر از قبل WebAudio و ScriptProcessor دارد؛ نیازی به signaling نیست.
- SSE فعلی برای LLM streaming و TTS جمله‌به‌جمله کافی است.
- provider abstraction فعلی اجازهٔ تعویض STT/LLM/TTS را می‌دهد.

### نقشهٔ راه پیشنهادی

| فاز | کار | اثر | وضعیت |
|---|---|---|---|
| ۰ | حالت call، VAD انرژی، pre-roll، resume بعد از پخش، نمایش تأخیر | مکالمهٔ پیوستهٔ پایه | انجام‌شده |
| ۱ | تنظیم `startMs/endMs/minMs` و اندازهٔ pre-roll؛ نمایش زندهٔ latency | حس سریع‌تر و شفافیت | انجام‌شده: سه پریست + نمایش تفکیکی شنیدن/فکر/اولین صدا |
| ۲ | جایگزینی/ترکیب VAD انرژی با Silero VAD (ONNX) یا WebRTC VAD | کاهش false trigger در نویز | باقی‌مانده |
| ۳ | streaming STT (partial) اگر provider پشتیبانی کند + اولویت جملهٔ اول | کاهش زمان تا اولین صدا | نیمه‌انجام: streaming LLM + TTS جمله‌اول انجام شد؛ streaming STT باقی است |
| ۴ | barge-in واقعی با WebRTC/LiveKit یا S2S | مکالمهٔ تمام‌دوبلکس | اختیاری |

> به‌روزرسانی ۲۰۲۶-۱۲-۰۴: پاسخ LLM حالا با `stream: true` خوانده می‌شود و هر جمله به‌محض کامل‌شدن به TTS می‌رود؛ اگر provider استریم را رد کند، همان مدل به‌صورت غیراستریمی امتحان می‌شود. جزئیات در `docs/FINAL-REPORT.md`.

### اهداف عددی پیشنهادی (برای اندازه‌گیری، نه ادعا)

- پایان گفتار تا اولین ویدیوی پاسخ: **< ۱٫۲ ثانیه** (فرضیه)
- پایان گفتار تا اولین جملهٔ متنی: **< ۸۰۰ms** (فرضیه)
- پایان گفتار تا تشخیص VAD: **< ۳۰۰ms** با `endMs=500` و frame 128ms
- نرخ false trigger در سکوت: **< ۵٪** پس از warmup (فرضیه)

---

## ۵) نتیجهٔ کوتاه

- اگر هدف **کیفیت مکالمهٔ طبیعی و کم‌تأخیر** است: **Pipecat** یا **LiveKit Agents** بهترین گزینه‌های آماده‌اند.
- اگر هدف **حداقل تغییر در پروژهٔ فعلی** است: همان **Cascaded Streaming + VAD سبک + TTS جمله‌به‌جمله** را نگه دارید و فقط VAD را قوی‌تر کنید.
- اگر **barge-in** واقعی می‌خواهید: بدون echo cancellation و مدل turn detection، ریسک false trigger زیاد است؛ ابتدا SAA/CueLight یا WebRTC را آزمایش کنید.

---

## ۶) پیوست — منابع

- GitHub API (جست‌وجو و metadata) — snapshot ۲۰۲۶-۱۲-۰۴.
- README/description پروژه‌های فهرست‌شده.
- مستندات داخلی پروژه: `docs/FINAL-REPORT.md`، `static/vad.js`، `static/app.js`، `app.py`.
