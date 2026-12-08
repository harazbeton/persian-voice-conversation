// Voice conversation UI: record 16 kHz mono PCM in the browser, encode as
// WAV, send it to the server, and play the answer sentence by sentence.
// No external libraries and no CDN: everything runs on localhost.
(function () {
  var chat = document.getElementById("chat");
  var statusEl = document.getElementById("status");
  var banner = document.getElementById("install-banner");
  var micBtn = document.getElementById("mic-btn");
  var textInput = document.getElementById("text-input");
  var sendBtn = document.getElementById("send-btn");
  var player = document.getElementById("player");

  var chunks = [];
  var recording = false;
  var asking = false;   // getUserMedia is pending
  var askToken = 0;     // bumped to cancel a pending permission request
  var busy = false;     // a turn is being processed

  // Two ways to talk: "push" (press, speak, press again) and "call"
  // (continuous, ended by a silence detector). The mic is opened once per
  // call and stays open until the user hangs up.
  var mode = "push";
  var callActive = false;
  var liveCall = null;      // window.LiveCall instance in live mode
  var liveReplyBubble = null; // current assistant bubble in live mode
  var callState = "idle";   // idle | starting | listening | capturing | thinking | speaking
  var captureMode = null;   // "push" | "call" | null
  var mic = null;           // { stream, ctx, source, processor, rate, frameMs }
  var liveBubble = null;
  var vad = null;           // VoiceVad instance (static/vad.js)
  var barge = null;         // VoiceBarge instance (static/barge.js)
  var acoustic = null;      // VoiceAcoustic adapter (static/vad-acoustic.js)
  var acousticToken = 0;    // ignores a detector that arrives after hang-up
  var turnAbort = null;     // aborts the SSE turn when the user cuts in
  var preRoll = [];         // frames kept so the first syllable is not cut
  var callResumeAt = 0;     // ignore speaker tail right after a resume
  var callToken = 0;        // cancels a pending getUserMedia for call mode
  var turnToken = 0;        // cancels the SSE turn after hanging up
  var callChip = document.getElementById("call-state");
  var modeInputs = document.querySelectorAll('input[name="voice-mode"]');
  var hintEl = document.getElementById("hint");
  var vadTune = document.getElementById("vad-tune");
  var vadSelect = document.getElementById("vad-preset");
  var vadPresetName = "balanced";
  var workingBubble = null;   // the "…در حال شنیدن" placeholder of the live turn
  var perfEl = document.getElementById("perf");
  var turnStart = 0;          // Date.now() when the user utterance ended
  var heardMs = 0;            // ms from utterance end to the transcript
  var lastLatencyMs = 0;      // ms from utterance end to first reply audio/text
  var latencyPending = false;
  var perfTimer = null;
  var lastTrim = null;        // {leadMs,tailMs,keptMs} of the last upload

  var FA_DIGITS = ["۰", "۱", "۲", "۳", "۴", "۵", "۶", "۷", "۸", "۹"];

  function fa(value) {
    return String(value)
      .replace(/[0-9]/g, function (d) { return FA_DIGITS[+d]; })
      .replace(/\./g, "٫");
  }

  function seconds(ms) {
    return fa((ms / 1000).toFixed(2));
  }

  function updatePerf() {
    if (!perfEl) return;
    if (latencyPending) {
      var elapsed = (Date.now() - turnStart) / 1000;
      perfEl.textContent = "…در حال فکر (" + fa(elapsed.toFixed(2)) + " ثانیه)";
      perfEl.classList.remove("hidden");
    } else if (lastLatencyMs > 0) {
      // Show where the time went instead of one opaque number. "think" is
      // everything after the transcript: model tokens + first TTS sentence.
      var thinkMs = Math.max(0, lastLatencyMs - heardMs);
      var parts = [];
      if (heardMs > 0) parts.push("شنیدن " + seconds(heardMs));
      if (heardMs > 0) parts.push("فکر " + seconds(thinkMs));
      parts.push("اولین صدا " + seconds(lastLatencyMs));
      perfEl.textContent = parts.join(" • ") + " ثانیه";
      perfEl.classList.remove("hidden");
    } else {
      perfEl.classList.add("hidden");
    }
  }

  function startPerfTimer() {
    if (perfTimer) clearInterval(perfTimer);
    perfTimer = setInterval(updatePerf, 200);
  }

  function stopPerfTimer() {
    if (perfTimer) { clearInterval(perfTimer); perfTimer = null; }
  }

  function addMsg(text, cls) {
    var div = document.createElement("div");
    div.className = "msg " + cls;
    div.textContent = text;
    chat.appendChild(div);
    chat.scrollTop = chat.scrollHeight;
    return div;
  }

  function loadStatus() {
    fetch("/api/status")
      .then(function (r) { return r.json(); })
      .then(function (s) {
        var st = s.stages || {};
        var ready = s.readiness || {};
        function chip(key) {
          var item = ready[key] || {};
          var mark = item.level === "ready" ? "✅" : item.level === "warn" ? "⚠️" : "⛔";
          return mark + " " + (item.label || key);
        }
        statusEl.textContent =
          "مدل فعال: " + (s.active_model || "—") +
          " | " + chip("listen") + " (" + (st.listen || "?") + ")" +
          " | " + chip("brain") + " (" + (st.brain || "?") + ")" +
          " | " + chip("speak") + " (" + (st.speak || "?") + ")";

        // The live radio only works when a provider is enabled in settings.
        var liveRadio = document.querySelector('input[name="voice-mode"][value="live"]');
        if (liveRadio) {
          var liveReady = !!(s.live && s.live.enabled);
          liveRadio.disabled = !liveReady;
          var liveLabel = liveRadio.parentNode;
          if (liveLabel) {
            liveLabel.title = liveReady
              ? ""
              : "مکالمهٔ لایو در تنظیمات فعال نیست.";
          }
          if (!liveReady && mode === "live") setMode("push", true);
        }

        // Only ask for a local download when a local stage is actually in
        // use. An API-only setup must never show this banner.
        if (ready.needs_local_install) {
          banner.classList.remove("hidden");
        } else {
          banner.classList.add("hidden");
        }

        var hard = [];
        ["listen", "brain", "speak"].forEach(function (k) {
          var item = ready[k] || {};
          if (item.level === "error") hard.push(item.label + ": " + item.detail);
        });
        if (hard.length) {
          var div = document.getElementById("readiness-warning");
          if (div) {
            div.textContent = hard.join(" — ");
            div.classList.remove("hidden");
          }
        }
      })
      .catch(function () {
        statusEl.textContent = "وضعیت خوانده نشد.";
      });
  }

  // ---------------------------------------------------------------- audio out
  // Sentences arrive one at a time; play them in order, without gaps.
  var audioQueue = [];
  var audioPlaying = false;
  var speakSpan = null;
  var stallTimer = null;

  function highlight(span) {
    if (speakSpan && speakSpan !== span) speakSpan.classList.remove("speaking");
    speakSpan = span || null;
    if (speakSpan) {
      speakSpan.classList.add("speaking");
      if (speakSpan.scrollIntoView) {
        speakSpan.scrollIntoView({ block: "nearest" });
      }
    }
  }

  function pumpAudio() {
    if (audioPlaying) return;
    var item = audioQueue.shift();
    if (!item) return;
    audioPlaying = true;
    var span = item.index != null ? document.querySelector('[data-seg="' + item.index + '"]') : null;
    clearTimeout(stallTimer);
    player.onended = function () {
      clearTimeout(stallTimer);
      audioPlaying = false;
      highlight(null);
      pumpAudio();
      onAudioIdle();
    };
    player.onerror = function () {
      clearTimeout(stallTimer);
      audioPlaying = false;
      pumpAudio();
      onAudioIdle();
    };
    player.onplaying = function () {
      clearTimeout(stallTimer);
    };
    player.src = item.url;
    highlight(span);
    var p = player.play();
    if (p && p.catch) {
      p.catch(function () {
        // The browser blocked autoplay: keep the text, drop the rest.
        audioPlaying = false;
        audioQueue.length = 0;
        highlight(null);
        addMsg("مرورگر اجازهٔ پخش خودکار صدا نداد؛ یک‌بار روی صفحه کلیک کن.", "heard");
      });
    }
    // If the request never even returns headers (a busy server, or Chrome
    // deferring media in a background tab), the queue would hang here with a
    // sentence highlighted and no sound. Nudge it once.
    stallTimer = setTimeout(function () {
      if (audioPlaying && player.readyState < 2) {
        try {
          player.load();
          player.play();
        } catch (e) { /* the onerror path takes over */ }
      }
    }, 4000);
  }

  function enqueueAudio(url, index) {
    if (latencyPending) {
      lastLatencyMs = Date.now() - turnStart;
      latencyPending = false;
      stopPerfTimer();
      updatePerf();
    }
    audioQueue.push({ url: url, index: index });
    pumpAudio();
  }

  function stopAudio() {
    audioQueue.length = 0;
    audioPlaying = false;
    clearTimeout(stallTimer);
    highlight(null);
    try { player.pause(); } catch (e) { /* ignore */ }
    // Leave nothing for the next turn to resume from the middle.
    try { player.currentTime = 0; } catch (e) { /* ignore */ }
  }

  // ---------------------------------------------------------------- recording
  function encodeWAV(samples, sampleRate) {
    var buffer = new ArrayBuffer(44 + samples.length * 2);
    var view = new DataView(buffer);
    var offset = 0;
    function ws(s) { for (var i = 0; i < s.length; i++) view.setUint8(offset++, s.charCodeAt(i)); }
    function u32(v) { view.setUint32(offset, v, true); offset += 4; }
    function u16(v) { view.setUint16(offset, v, true); offset += 2; }
    ws("RIFF"); u32(36 + samples.length * 2); ws("WAVE");
    ws("fmt "); u32(16); u16(1); u16(1);
    u32(sampleRate); u32(sampleRate * 2); u16(2); u16(16);
    ws("data"); u32(samples.length * 2);
    for (var i = 0; i < samples.length; i++) {
      var s = Math.max(-1, Math.min(1, samples[i]));
      view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7FFF, true);
      offset += 2;
    }
    return new Blob([buffer], { type: "audio/wav" });
  }

  function resample(samples, fromRate, toRate) {
    if (fromRate === toRate) return samples;
    var n = Math.round(samples.length * toRate / fromRate);
    var out = new Float32Array(n);
    for (var i = 0; i < n; i++) {
      var pos = i * (samples.length - 1) / (n - 1);
      var j = Math.floor(pos);
      var frac = pos - j;
      var a = samples[j] || 0;
      var b = samples[Math.min(j + 1, samples.length - 1)] || 0;
      out[i] = a + (b - a) * frac;
    }
    return out;
  }

  function mergeChunks() {
    var total = 0;
    chunks.forEach(function (c) { total += c.length; });
    var out = new Float32Array(total);
    var off = 0;
    chunks.forEach(function (c) { out.set(c, off); off += c.length; });
    return out;
  }

  // 16 kHz samples in, the same speech without the dead air at both ends out.
  // The end-of-turn rule always leaves `endMs` of silence behind, and the
  // recognizer pays for every millisecond of it. On failure the untrimmed
  // audio still goes out, so a helpful extra can never break a turn.
  function trimUtterance(samples) {
    if (!window.VoiceTrim || !samples || !samples.length) return samples;
    try {
      var res = VoiceTrim.trim(samples, 16000);
      if (res && res.samples && res.samples.length) {
        if (res.changed) {
          lastTrim = res;
          return res.samples;
        }
        lastTrim = res;
      }
    } catch (e) { /* keep the untrimmed audio */ }
    return samples;
  }

  // A live bubble in the chat while recording: proof that something happens,
  // plus the elapsed seconds and a level bar fed by the real microphone RMS.
  function startLiveBubble() {
    var div = document.createElement("div");
    div.className = "msg heard live-msg";
    div.innerHTML =
      '<span class="live">' +
      '<span class="rec-dot"></span>' +
      '<span class="live-text">در حال شنیدن…</span>' +
      '<span class="rec-bar"><i style="width:0%"></i></span>' +
      '<span class="rec-time">۰٫۰ ثانیه</span>' +
      '</span>';
    chat.appendChild(div);
    chat.scrollTop = chat.scrollHeight;
    var startedAt = Date.now();
    var level = 0;
    var textEl = div.querySelector(".live-text");
    var barEl = div.querySelector(".rec-bar i");
    var timeEl = div.querySelector(".rec-time");

    div.observeLevel = function (rms) {
      level = Math.max(level * 0.65, rms);
    };
    div.liveTick = function () {
      var secs = (Date.now() - startedAt) / 1000;
      timeEl.textContent = fa(secs.toFixed(1)) + " ثانیه";
      barEl.style.width = Math.min(100, level * 500).toFixed(0) + "%";
      level = level * 0.85;
    };
    div.setWaiting = function (waiting) {
      textEl.textContent = waiting ? "منتظر اجازهٔ میکروفون…" : "در حال شنیدن…";
    };
    div.liveTimer = setInterval(div.liveTick, 100);
    return div;
  }

  function finishLiveBubble(live) {
    if (!live) return;
    if (live.liveTimer) clearInterval(live.liveTimer);
    live.remove();
  }

  function rmsOf(data) {
    var sum = 0;
    for (var i = 0; i < data.length; i += 8) sum += data[i] * data[i];
    return Math.sqrt(sum / Math.ceil(data.length / 8));
  }

  // One shared microphone graph. Push mode opens it per turn and closes it
  // afterwards; call mode keeps it open until hang-up.
  function openMic() {
    if (mic) return Promise.resolve(mic);
    return navigator.mediaDevices.getUserMedia({
      audio: {
        channelCount: 1,
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true
      }
    }).then(function (stream) {
      var Ctx = window.AudioContext || window.webkitAudioContext;
      var ctx = new Ctx({ sampleRate: 16000 });
      if (ctx.resume) { try { ctx.resume(); } catch (e) { /* already running */ } }
      var src = ctx.createMediaStreamSource(stream);
      var proc = ctx.createScriptProcessor(2048, 1, 1);
      proc.onaudioprocess = function (e) {
        var data = new Float32Array(e.inputBuffer.getChannelData(0));
        var rms = rmsOf(data);
        if (liveBubble) liveBubble.observeLevel(rms);
        if (captureMode === "push") {
          chunks.push(data);
        } else if (captureMode === "call") {
          onCallFrame(data, rms);
        }
      };
      src.connect(proc);
      proc.connect(ctx.destination);
      mic = {
        stream: stream,
        ctx: ctx,
        source: src,
        processor: proc,
        rate: ctx.sampleRate,
        frameMs: 1000 * 2048 / ctx.sampleRate
      };
      return mic;
    });
  }

  function closeMic() {
    if (!mic) return;
    try { mic.processor.disconnect(); } catch (e) { /* already gone */ }
    try { mic.source.disconnect(); } catch (e) { /* already gone */ }
    try { mic.stream.getTracks().forEach(function (t) { t.stop(); }); } catch (e) { /* already gone */ }
    try { mic.ctx.close(); } catch (e) { /* already gone */ }
    mic = null;
  }

  function startRecording() {
    if (recording || asking || busy || callActive) return;
    asking = true;
    var token = ++askToken;
    var live = startLiveBubble();
    liveBubble = live;
    live.setWaiting(true);
    micBtn.textContent = "…لغو";

    openMic().then(function () {
      // The user cancelled while the permission prompt was open.
      if (token !== askToken) {
        closeMic();
        finishLiveBubble(live);
        if (liveBubble === live) liveBubble = null;
        return;
      }
      live.setWaiting(false);
      chunks = [];
      captureMode = "push";
      recording = true;
      asking = false;
      micBtn.textContent = "⏹ تمام شد";
      micBtn.classList.add("recording");
    }).catch(function (e) {
      if (token !== askToken) return;  // cancelled by the user
      asking = false;
      micBtn.textContent = "🎤 حرف بزن";
      finishLiveBubble(live);
      if (liveBubble === live) liveBubble = null;
      addMsg("دسترسی به میکروفون ممکن نشد: " + e.message, "error");
    });
  }

  function stopRecording(send) {
    // Still waiting for the permission prompt: cancel instead of recording.
    if (asking) {
      asking = false;
      askToken += 1;
      micBtn.textContent = mode === "call" ? "📞 شروع مکالمه" : "🎤 حرف بزن";
      finishLiveBubble(liveBubble);
      liveBubble = null;
      return;
    }
    if (!recording) return;
    recording = false;
    captureMode = null;
    micBtn.textContent = "🎤 حرف بزن";
    micBtn.classList.remove("recording");
    var rate = mic ? mic.rate : 16000;
    var samples = trimUtterance(resample(mergeChunks(), rate, 16000));
    chunks = [];
    finishLiveBubble(liveBubble);
    liveBubble = null;
    closeMic();
    if (send === false) return;
    if (samples.length < 1600) {
      addMsg("خیلی کوتاه بود؛ دوباره حرف بزن.", "error");
      return;
    }
    sendAudio(encodeWAV(samples, 16000));
  }

  // ------------------------------------------------------------- call mode
  function setCallState(state) {
    callState = state;
    if (!callChip) return;
    if (state === "idle") {
      callChip.classList.add("hidden");
      callChip.textContent = "";
      return;
    }
    var text = {
      starting: "…آماده‌سازی میکروفون",
      listening: "🎙 گوش می‌دهم…",
      capturing: "⏺ می‌شنوم…",
      thinking: "…در حال فکر",
      speaking: "🔊 در حال جواب"
    }[state] || "";
    callChip.className = "chip " + (state === "listening" || state === "capturing" ? "ready" : "warn");
    callChip.textContent = text;
  }

  function vadOptions() {
    var presets = (window.VoiceVad && VoiceVad.PRESETS) || {};
    var chosen = presets[vadPresetName] || {};
    return {
      startMs: chosen.startMs,
      endMs: chosen.endMs,
      minMs: chosen.minMs
    };
  }

  function updateModeUi() {
    micBtn.classList.toggle("call-mode", mode === "call" || mode === "live");
    micBtn.classList.toggle(
      "recording",
      mode === "call" ? callActive : mode === "live" ? !!liveCall : recording
    );
    if (vadTune) vadTune.classList.toggle("hidden", mode !== "call");
    if (mode === "live") {
      micBtn.textContent = liveCall ? "⏹ پایان لایو" : "📞 شروع لایو";
      if (hintEl) {
        hintEl.textContent = "مکالمهٔ لایو فقط از API استفاده می‌کند؛ صدا در دو جهت از WebSocket رد و بدل می‌شود. «شروع لایو» را بزن، اجازهٔ میکروفون بده و حرف بزن. برای پایان دکمه را بزن.";
      }
    } else if (mode === "call") {
      micBtn.textContent = callActive ? "⏹ پایان مکالمه" : "📞 شروع مکالمه";
      if (hintEl) {
        hintEl.textContent = "حالت مکالمهٔ پیوسته: یک‌بار شروع کن و حرف بزن. بعد از حدود نیم ثانیه سکوت جواب می‌آید و بعد از تمام‌شدن صدا دوباره گوش می‌دهم. حین جواب هم گوش می‌دهم؛ اگر وسطش حرف بزنی، فوراً قطع می‌شود و حرفت شنیده می‌شود. «حساسیت» را با میکروفون خودت تنظیم کن. برای پایان، دکمه را بزن.";
      }
    } else {
      micBtn.textContent = recording ? "⏹ تمام شد" : "🎤 حرف بزن";
      if (hintEl) {
        hintEl.textContent = "دکمهٔ میکروفون را بزن، حرف بزن، دوباره بزن تا تمام شود. جواب جمله‌به‌جمله پخش می‌شود، لازم نیست تا آخرش صبر کنی.";
      }
    }
  }

  function setMode(next, announce) {
    if (next !== "push" && next !== "call" && next !== "live") return;
    if (next === mode) return;
    if (liveCall) stopLiveCall(true);
    if (callActive) stopCall(true);
    if (recording) stopRecording(false);
    if (asking) {
      asking = false;
      askToken += 1;
      finishLiveBubble(liveBubble);
      liveBubble = null;
    }
    mode = next;
    try { localStorage.setItem("voice.mode", mode); } catch (e) { /* private mode */ }
    updateModeUi();
    if (announce) {
      addMsg(
        mode === "live"
          ? "حالت مکالمهٔ لایو (API) روشن شد."
          : mode === "call"
            ? "حالت مکالمهٔ پیوسته روشن شد."
            : "حالت دکمه‌ای روشن شد.",
        "heard"
      );
    }
  }

  function startCall() {
    if (callActive || recording || asking) return;
    if (busy) {
      addMsg("…یک لحظه؛ جواب قبلی هنوز کامل نشده.", "heard");
      return;
    }
    callActive = true;
    var token = ++callToken;
    setCallState("starting");
    micBtn.textContent = "…آماده‌سازی";
    micBtn.classList.add("recording");

    openMic().then(function () {
      if (token !== callToken || !callActive) { closeMic(); return; }
      vad = new VoiceVad(vadOptions());
      vad.warmup = 400;         // learn the room before trusting it
      barge = null;
      preRoll = [];
      chunks = [];
      captureMode = "call";
      startAcoustic(mic.rate);
      micBtn.textContent = "⏹ پایان مکالمه";
      setCallState("listening");
      addMsg("مکالمهٔ پیوسته شروع شد؛ حرف بزن. برای پایان دکمه را بزن.", "heard");
    }).catch(function (e) {
      if (token !== callToken) return;
      callActive = false;
      captureMode = null;
      vad = null;
      stopAcoustic();
      setCallState("idle");
      updateModeUi();
      addMsg("دسترسی به میکروفون ممکن نشد: " + e.message, "error");
    });
  }

  function stopCall(silent) {
    if (!callActive) return;
    callToken += 1;
    turnToken += 1;            // stop playing/building the current answer
    callActive = false;
    captureMode = null;
    vad = null;
    barge = null;
    stopAcoustic();
    preRoll = [];
    busy = false;
    if (turnAbort) {
      try { turnAbort.abort(); } catch (e) { /* already gone */ }
      turnAbort = null;
    }
    stopAudio();
    finishLiveBubble(liveBubble);
    liveBubble = null;
    if (workingBubble) {
      workingBubble.remove();
      workingBubble = null;
    }
    closeMic();
    latencyPending = false;
    stopPerfTimer();
    heardMs = 0;
    lastLatencyMs = 0;
    if (perfEl) perfEl.classList.add("hidden");
    setCallState("idle");
    updateModeUi();
    if (!silent) addMsg("مکالمه بسته شد.", "heard");
  }

  // --------------------------------------------------------------- live mode
  var liveLevelEl = document.getElementById("live-level");
  var liveLevelBar = liveLevelEl ? liveLevelEl.querySelector("i") : null;
  var liveRxEl = document.getElementById("live-rx");
  var liveRxBar = liveRxEl ? liveRxEl.querySelector("i") : null;
  var liveLevelTimer = null;
  var liveRxTimer = null;

  function showLiveLevel(rms) {
    if (!liveLevelEl || !liveLevelBar) return;
    liveLevelEl.classList.remove("hidden");
    var pct = Math.min(100, Math.round(Math.sqrt(Math.max(0, rms)) * 220));
    liveLevelBar.style.width = pct + "%";
    liveLevelBar.style.background = rms > 0.012 ? "#16a34a" : "#94a3b8";
    if (liveLevelTimer) clearTimeout(liveLevelTimer);
    liveLevelTimer = setTimeout(function () {
      if (!liveCall) return;
      liveLevelBar.style.width = "0%";
    }, 400);
  }

  function showRxLevel(rms) {
    if (!liveRxEl || !liveRxBar) return;
    liveRxEl.classList.remove("hidden");
    var pct = Math.min(100, Math.round(Math.sqrt(Math.max(0, rms)) * 260));
    liveRxBar.style.width = Math.max(6, pct) + "%";
    if (liveRxTimer) clearTimeout(liveRxTimer);
    liveRxTimer = setTimeout(function () {
      if (!liveCall) return;
      liveRxBar.style.width = "0%";
    }, 320);
  }

  function hideLiveLevel() {
    if (liveLevelEl) liveLevelEl.classList.add("hidden");
    if (liveLevelBar) liveLevelBar.style.width = "0%";
    if (liveRxEl) liveRxEl.classList.add("hidden");
    if (liveRxBar) liveRxBar.style.width = "0%";
    if (liveLevelTimer) { clearTimeout(liveLevelTimer); liveLevelTimer = null; }
    if (liveRxTimer) { clearTimeout(liveRxTimer); liveRxTimer = null; }
  }

  function startLiveCall() {
    if (liveCall) return;
    if (recording || asking || callActive) return;
    if (!window.LiveCall) {
      addMsg("کلاینت مکالمهٔ لایو لود نشده است؛ صفحه را تازه کن.", "error");
      return;
    }
    stopAudio();
    liveReplyBubble = null;
    var call = new window.LiveCall({
      onUser: function (text) {
        addMsg("شنیدم: " + text, "heard");
      },
      onAssistant: function (text, delta) {
        if (!text) return;
        if (!delta) {
          addMsg(text, "assistant");
          return;
        }
        if (!liveReplyBubble) liveReplyBubble = addMsg("", "assistant");
        liveReplyBubble.textContent += text;
        chat.scrollTop = chat.scrollHeight;
      },
      onState: function (state) {
        if (state === "capturing") liveReplyBubble = null;
        if (state === "idle") {
          setCallState("idle");
          return;
        }
        setCallState(state);
      },
      onError: function (message) {
        addMsg(message, "error");
      },
      onInfo: function (message) {
        addMsg(message, "heard");
      },
      onLevel: function (rms) {
        showLiveLevel(rms);
      },
      onRemoteLevel: function (rms) {
        showRxLevel(rms);
      }
    });
    liveCall = call;
    updateModeUi();
    call.start().catch(function (e) {
      if (liveCall === call) {
        liveCall = null;
        updateModeUi();
        hideLiveLevel();
        setCallState("idle");
      }
      if (e && e.message) addMsg("لایو شروع نشد: " + e.message, "error");
    });
  }

  function stopLiveCall(silent) {
    if (!liveCall) return;
    var call = liveCall;
    liveCall = null;
    liveReplyBubble = null;
    try { call.stop(); } catch (e) { /* already gone */ }
    hideLiveLevel();
    setCallState("idle");
    updateModeUi();
    if (!silent) addMsg("مکالمهٔ لایو بسته شد.", "heard");
  }

  function preRollPush(data) {
    preRoll.push(data);
    // While the answer is playing the cut-in detector needs a little more
    // history than a normal turn does, so the first word is not lost when the
    // microphone takes over mid-sentence.
    var windowMs = audioPlaying ? 450 : 250;
    var limit = Math.max(3, Math.round(windowMs / (mic ? mic.frameMs : 128)));
    while (preRoll.length > limit) preRoll.shift();
  }

  function bargeOptions() {
    var presets = (window.VoiceBarge && VoiceBarge.PRESETS) || {};
    var chosen = presets[vadPresetName] || {};
    return { startMs: chosen.startMs, minRms: chosen.minRms };
  }

  // Acoustic VAD (WebRTC in wasm). It is optional on purpose: when the wasm
  // is missing or the browser is old, both detectors fall back to RMS.
  function acousticMode() {
    var api = window.VoiceAcoustic;
    if (!api || !api.MODES) return undefined;
    var name = (api.PRESET_MODES && api.PRESET_MODES[vadPresetName]) || "AGGRESSIVE";
    return api.MODES[name];
  }

  function startAcoustic(rate) {
    stopAcoustic();
    var api = window.VoiceAcoustic;
    if (!api || !api.create) return;
    var token = ++acousticToken;
    api.create({ rate: rate, mode: acousticMode() }).then(function (detector) {
      if (!detector) return;
      // A hang-up or a second start may have happened while the wasm loaded.
      if (token !== acousticToken || !callActive) { detector.destroy(); return; }
      acoustic = detector;
    }).catch(function () { acoustic = null; });
  }

  function stopAcoustic() {
    acousticToken += 1;
    if (!acoustic) return;
    try { acoustic.destroy(); } catch (e) { /* already gone */ }
    acoustic = null;
  }

  function onCallFrame(data, rms) {
    if (!callActive || captureMode !== "call") return;
    var frameMs = mic ? mic.frameMs : 128;

    // One acoustic verdict per microphone block; every branch below needs it.
    var voiced = null;
    if (acoustic) {
      try {
        voiced = acoustic.push(data);
      } catch (e) {
        stopAcoustic();       // a broken detector must not mute the call
        voiced = null;
      }
    }

    // The assistant is talking: keep listening so the user can cut in. This
    // used to return early ("never listen to our own answer"), which made
    // barge-in impossible.
    if (audioPlaying || audioQueue.length) {
      onSpeakingFrame(data, rms, frameMs, voiced);
      return;
    }

    if (callState === "listening") {
      preRollPush(data);
      if (Date.now() < callResumeAt) return;
      if (vad && vad.push(rms, frameMs, voiced) === "start") {
        chunks = preRoll.slice();
        preRoll = [];
        liveBubble = startLiveBubble();
        liveBubble.observeLevel(rms);
        setCallState("capturing");
      }
      return;
    }

    if (callState === "capturing") {
      chunks.push(data);
      if (liveBubble) liveBubble.observeLevel(rms);
      var ev = vad ? vad.push(rms, frameMs, voiced) : null;
      if (ev === "end" || ev === "cancel") finishUtterance(ev === "end");
    }
  }

  function onSpeakingFrame(data, rms, frameMs, voiced) {
    if (!window.VoiceBarge) return;
    preRollPush(data);
    if (!barge) barge = new VoiceBarge(bargeOptions());
    if (barge.push(rms, frameMs, voiced) === "barge") cutIn(rms);
  }

  // The user spoke over the answer: silence it this instant, drop the rest of
  // the stream (which also tells the server to stop synthesising), and keep
  // the words already captured as the start of the new turn.
  function cutIn(rms) {
    if (!callActive) return;
    stopAudio();
    turnToken += 1;              // stale SSE frames are dropped from now on
    if (turnAbort) {
      try { turnAbort.abort(); } catch (e) { /* already gone */ }
      turnAbort = null;
    }
    busy = false;
    latencyPending = false;
    stopPerfTimer();
    if (workingBubble) {
      workingBubble.remove();
      workingBubble = null;
    }
    chunks = preRoll.slice();
    preRoll = [];
    var carried = barge ? barge.opts.startMs : 0;
    barge = null;
    vad = new VoiceVad(vadOptions());
    if (vad.adopt) vad.adopt(carried);
    callResumeAt = 0;
    captureMode = "call";
    liveBubble = startLiveBubble();
    if (liveBubble) liveBubble.observeLevel(rms);
    setCallState("capturing");
    updatePerf();
  }

  function finishUtterance(ok) {
    turnStart = Date.now();
    heardMs = 0;
    lastLatencyMs = 0;
    latencyPending = true;
    startPerfTimer();
    setCallState("thinking");
    updatePerf();
    var rate = mic ? mic.rate : 16000;
    var samples = trimUtterance(resample(mergeChunks(), rate, 16000));
    chunks = [];
    finishLiveBubble(liveBubble);
    liveBubble = null;
    if (!ok || samples.length < 1600) {
      latencyPending = false;
      stopPerfTimer();
      updatePerf();
      resumeCallListening();
      return;
    }
    sendAudio(encodeWAV(samples, 16000));
  }

  function resumeCallListening() {
    if (!callActive) return;
    if (vad) {
      vad.softReset();
      vad.warmup = 250;         // ignore the speaker tail of the answer
    }
    barge = null;               // a fresh detector for the next answer
    preRoll = [];
    callResumeAt = Date.now() + 250;
    captureMode = "call";
    setCallState("listening");
  }

  // Called whenever the playback queue drains. Only call mode reacts.
  function onAudioIdle() {
    if (!callActive || busy) return;
    if (callState === "speaking") resumeCallListening();
  }

  // ------------------------------------------------------------------- turns
  function sendAudio(wavBlob) {
    if (!latencyPending) {
      turnStart = Date.now();
      heardMs = 0;
      lastLatencyMs = 0;
      latencyPending = true;
      startPerfTimer();
      updatePerf();
    }
    stopAudio();
    var working = addMsg("…در حال شنیدن", "heard");
    workingBubble = working;
    busy = true;
    var form = new FormData();
    form.append("audio", wavBlob, "speech.wav");
    var myTurn = turnToken;
    // streamTurn bumps turnToken immediately; a later bump means the user cut
    // in, so this stale completion must not clear `busy` or restart listening
    // in the middle of the new turn.
    function settle() {
      if (turnToken !== myTurn + 1) return;
      busy = false;
      afterTurn();
    }
    return streamTurn(form, working).then(settle, settle);
  }

  // After a turn: in call mode either wait for the answer audio to finish or
  // go back to listening. Push mode does nothing.
  function afterTurn() {
    if (latencyPending) {
      lastLatencyMs = Date.now() - turnStart;
      latencyPending = false;
      stopPerfTimer();
      updatePerf();
    }
    if (!callActive) return;
    // A cut-in has already moved the call into its next capture; the aborted
    // stream's completion must not reset that back to "listening".
    if (callState === "capturing") return;
    if (audioPlaying || audioQueue.length) setCallState("speaking");
    else resumeCallListening();
  }

  function parseFrame(frame) {
    var ev = "message";
    var data = "";
    frame.split("\n").forEach(function (line) {
      if (line.indexOf("event:") === 0) ev = line.slice(6).trim();
      else if (line.indexOf("data:") === 0) data += line.slice(5).trim();
    });
    if (!data) return null;
    try { return { event: ev, data: JSON.parse(data) }; } catch (e) { return null; }
  }

  function streamTurn(form, working) {
    var myToken = ++turnToken;
    var bubble = null;
    var sentences = [];
    var shown = 0;
    var sentenceCount = 0;
    var heard = false;
    var frames = 0;

    function showHeard(j) {
      heard = true;
      working.remove();
      if (workingBubble === working) workingBubble = null;
      addMsg("شنیدم: " + j.text, "heard");
      if (j.fallback && j.note) addMsg(j.note, "heard");
    }

    function ensureBubble() {
      if (!bubble) bubble = addMsg("", "assistant");
      return bubble;
    }

    // Append the next sentence to the answer bubble (empty until its audio
    // is ready, so what you read matches what you hear, in order).
    function appendSentence(index, text) {
      var b = ensureBubble();
      var span = document.createElement("span");
      span.className = "seg";
      span.setAttribute("data-seg", String(index));
      span.textContent = (b.textContent ? " " : "") + text;
      b.appendChild(span);
      chat.scrollTop = chat.scrollHeight;
    }

    function fillRest() {
      while (shown < sentences.length) {
        appendSentence(shown, sentences[shown]);
        shown += 1;
      }
    }

    function handle(j) {
      if (!j) return;
      if (myToken !== turnToken) return;  // hung up: drop the rest of the answer
      frames += 1;
      var d = j.data;
      if (j.event === "heard") {
        // The server reports its own listen time; the browser clock also
        // includes the upload. Keep the larger, honest number.
        heardMs = Math.max(heardMs, Date.now() - turnStart);
        if (d.timings && d.timings.listen_ms) {
          heardMs = Math.max(heardMs, d.timings.listen_ms);
        }
        showHeard(d);
      } else if (j.event === "reply") {
        // The reply summary now arrives after the first sentences (they are
        // streamed as soon as their audio exists). Keep the full list for
        // fillRest, without duplicating text already shown.
        if (d.sentences && d.sentences.length) sentences = d.sentences;
        if (d.switches && d.switches.length) {
          addMsg("مدل عوض شد: " + d.switches.map(function (s) {
            return s.from + " ← " + s.to + " (" + s.reason + ")";
          }).join("؛ "), "heard");
        }
      } else if (j.event === "sentence") {
        sentences[d.index] = d.text;
        sentenceCount = Math.max(sentenceCount, d.index + 1);
        appendSentence(d.index, d.text);
        shown = Math.max(shown, d.index + 1);
        enqueueAudio(d.audio, d.index);
      } else if (j.event === "done") {
        fillRest();
        // If a browser never fired "ended" (or audio was skipped), do not
        // leave the last sentence looking like it is still being spoken.
        if (!audioPlaying && !audioQueue.length) highlight(null);
        if (d.tts_fallback && d.tts_note) addMsg(d.tts_note, "heard");
        if (d.partial) addMsg("پاسخ کامل نشد؛ اتصال مدل وسط جمله قطع شد.", "heard");
        loadStatus();
      } else if (j.event === "error") {
        if (d.reply) {
          if (!sentenceCount) sentences = [d.reply];
          fillRest();
        }
        if (!(d.soft && !d.error)) addMsg(d.error || "خطا", "error");
        if (d.needs_install) addMsg("از تنظیمات مدل‌ها را نصب کن.", "error");
        working.remove();
        if (workingBubble === working) workingBubble = null;
        loadStatus();
      }
    }

    var controller = null;
    try {
      if (typeof AbortController !== "undefined") controller = new AbortController();
    } catch (e) { /* very old browser: no cancellation, still works */ }
    if (controller) turnAbort = controller;

    return fetch("/api/voice/turn/stream", {
      method: "POST",
      body: form,
      headers: { "Accept": "text/event-stream" },
      signal: controller ? controller.signal : undefined
    }).then(function (r) {
      if (!r.ok || !r.body || !r.body.getReader) {
        throw new Error("stream-unavailable-" + r.status);
      }
      var reader = r.body.getReader();
      var decoder = new TextDecoder("utf-8");
      var buffer = "";

      function pump() {
        return reader.read().then(function (step) {
          if (step.done) {
            if (buffer.trim()) handle(parseFrame(buffer));
            return;
          }
          buffer += decoder.decode(step.value, { stream: true });
          var cut = buffer.indexOf("\n\n");
          while (cut >= 0) {
            var frame = buffer.slice(0, cut);
            buffer = buffer.slice(cut + 2);
            handle(parseFrame(frame));
            cut = buffer.indexOf("\n\n");
          }
          return pump();
        });
      }
      return pump();
    }).catch(function (e) {
      // A cut-in aborts the request on purpose; that is not a broken answer.
      if (e && e.name === "AbortError") return;
      // The user cut in while the stream was failing: never replay the turn.
      if (myToken !== turnToken) return;
      // Older server, or something before the stream started: use the plain
      // endpoint so the conversation still works. If the stream had already
      // delivered something, do not repeat the turn - just say it broke.
      if (heard || frames > 0) {
        addMsg("ارتباط وسط جواب قطع شد؛ صداهای باقی‌مانده نیامد.", "error");
        return;
      }
      return fallbackTurn(form, working, bubble);
    }).finally(function () {
      if (turnAbort === controller) turnAbort = null;
    });
  }

  // Non-streaming fallback: one request, one file, one bubble.
  function fallbackTurn(form, working, bubble) {
    var myToken = turnToken;
    return fetch("/api/voice/turn", { method: "POST", body: form })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
      .then(function (res) {
        if (myToken !== turnToken) return;  // cut in meanwhile: discard the reply
        var j = res.j;
        working.remove();
        if (workingBubble === working) workingBubble = null;
        if (!res.ok) {
          addMsg(j.error || "خطا", "error");
          if (j.needs_install) addMsg("از تنظیمات مدل‌ها را نصب کن.", "error");
          return;
        }
        addMsg("شنیدم: " + j.heard, "heard");
        if (j.stt_fallback && j.stt_note) addMsg(j.stt_note, "heard");
        var b = bubble || addMsg("", "assistant");
        b.textContent = j.reply;
        if (j.tts_fallback && j.tts_note) addMsg(j.tts_note, "heard");
        if (j.switches && j.switches.length) {
          addMsg("مدل عوض شد: " + j.switches.map(function (s) {
            return s.from + " ← " + s.to + " (" + s.reason + ")";
          }).join("؛ "), "heard");
        }
        if (j.audio) enqueueAudio(j.audio, null);
        loadStatus();
      })
      .catch(function (e) {
        working.remove();
        addMsg("خطای اتصال: " + e.message, "error");
      });
  }

  function sendText() {
    var text = textInput.value.trim();
    if (!text || busy) return;
    textInput.value = "";
    addMsg(text, "user");
    if (liveCall) {
      liveCall.sendText(text);
      return;
    }
    fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: text })
    })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
      .then(function (res) {
        var j = res.j;
        if (!res.ok) {
          addMsg(j.error || "خطا", "error");
          return;
        }
        var div = addMsg(j.reply, "assistant");
        var speakBtn = document.createElement("button");
        speakBtn.textContent = "🔊 گوش بده";
        speakBtn.style.marginTop = "6px";
        speakBtn.onclick = function () {
          fetch("/api/tts", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ text: j.reply })
          })
            .then(function (r) { return r.json(); })
            .then(function (t) {
              if (t.audio) {
                if (callActive) {
                  setCallState("speaking");
                  if (vad) { vad.reset(); vad.warmup = 250; }
                }
                enqueueAudio(t.audio, null);
              } else {
                addMsg(t.error || "گفتن ممکن نشد.", "error");
                if (callActive) resumeCallListening();
              }
            });
        };
        div.appendChild(document.createElement("br"));
        div.appendChild(speakBtn);
      })
      .catch(function (e) { addMsg("خطای اتصال: " + e.message, "error"); });
  }

  micBtn.addEventListener("click", function () {
    if (mode === "live") {
      if (liveCall) stopLiveCall(false);
      else startLiveCall();
      return;
    }
    if (mode === "call") {
      if (callActive) stopCall(false);
      else startCall();
      return;
    }
    if (asking) { stopRecording(); return; }
    if (recording) { stopRecording(); return; }
    if (busy) {
      addMsg("…یک لحظه؛ جواب قبلی هنوز کامل نشده.", "heard");
      return;
    }
    startRecording();
  });

  for (var mi = 0; mi < modeInputs.length; mi += 1) {
    modeInputs[mi].addEventListener("change", function (e) {
      if (e.target && e.target.checked) setMode(e.target.value, true);
    });
  }
  try {
    var savedMode = localStorage.getItem("voice.mode");
    if (savedMode === "call" || savedMode === "live") mode = savedMode;
  } catch (e) { /* private mode */ }
  try {
    var savedVad = localStorage.getItem("voice.vad");
    if (savedVad && VoiceVad.PRESETS && VoiceVad.PRESETS[savedVad]) {
      vadPresetName = savedVad;
    }
  } catch (e) { /* private mode */ }
  if (vadSelect) {
    vadSelect.value = vadPresetName;
    vadSelect.addEventListener("change", function () {
      vadPresetName = vadSelect.value;
      try { localStorage.setItem("voice.vad", vadPresetName); } catch (e) { /* ignore */ }
      if (vad) {
        var o = vadOptions();
        vad.opts.startMs = o.startMs;
        vad.opts.endMs = o.endMs;
        vad.opts.minMs = o.minMs;
      }
      if (acoustic && acoustic.setMode) {
        try { acoustic.setMode(acousticMode()); } catch (e) { /* keep the old mode */ }
      }
    });
  }
  for (var mj = 0; mj < modeInputs.length; mj += 1) {
    modeInputs[mj].checked = modeInputs[mj].value === mode;
  }
  updateModeUi();

  sendBtn.addEventListener("click", sendText);
  textInput.addEventListener("keydown", function (e) {
    if (e.key === "Enter") sendText();
  });

  loadStatus();
})();
