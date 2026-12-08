// Realtime live-call client: one WebSocket to the local server, PCM16 audio
// in both directions. The server talks to the provider, so no API key ever
// reaches this file.
//
// Server -> browser messages: ready, user_text, assistant_text, audio,
// turn_end, interrupted, speech_started, speech_stopped, error.
// Browser -> server messages: audio, text, interrupt.
(function () {
  function bytesToBase64(bytes) {
    var bin = "";
    var chunk = 0x8000;
    for (var i = 0; i < bytes.length; i += chunk) {
      bin += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
    }
    return btoa(bin);
  }

  function base64ToI16(b64) {
    var bin = atob(b64);
    var bytes = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i += 1) bytes[i] = bin.charCodeAt(i);
    return new Int16Array(bytes.buffer, 0, Math.floor(bin.length / 2));
  }

  function f32ToI16Base64(samples) {
    var view = new DataView(new ArrayBuffer(samples.length * 2));
    for (var i = 0; i < samples.length; i += 1) {
      var s = Math.max(-1, Math.min(1, samples[i]));
      view.setInt16(i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true);
    }
    return bytesToBase64(new Uint8Array(view.buffer));
  }

  function resample(samples, fromRate, toRate) {
    if (fromRate === toRate) return samples;
    var n = Math.max(1, Math.round(samples.length * toRate / fromRate));
    var out = new Float32Array(n);
    for (var i = 0; i < n; i += 1) {
      var pos = i * (samples.length - 1) / (n - 1);
      var j = Math.floor(pos);
      var frac = pos - j;
      var a = samples[j] || 0;
      var b = samples[j + 1] || a;
      out[i] = a + (b - a) * frac;
    }
    return out;
  }

  function LiveCall(opts) {
    opts = opts || {};
    this.onUser = opts.onUser || function () {};
    this.onAssistant = opts.onAssistant || function () {};
    this.onState = opts.onState || function () {};
    this.onError = opts.onError || function () {};
    this.onInfo = opts.onInfo || function () {};
    this.onLevel = opts.onLevel || function () {};
    this.onRemoteLevel = opts.onRemoteLevel || function () {};

    this.ws = null;
    this.stream = null;
    this.ctx = null;
    this.source = null;
    this.proc = null;
    this.playCtx = null;
    this.sources = [];
    this.nextTime = 0;
    this.inputRate = 24000;
    this.outputRate = 24000;
    this.active = false;
    this.speaking = false;
    this._capturing = false;
    this._lastVoice = 0;
    this._audioReady = false;
  }

  LiveCall.prototype._send = function (obj) {
    if (this.ws && this.ws.readyState === 1) {
      this.ws.send(JSON.stringify(obj));
    }
  };

  LiveCall.prototype._play = function (b64) {
    if (!this.playCtx || !b64) return;
    var i16 = base64ToI16(b64);
    if (!i16.length) return;
    var ctx = this.playCtx;
    var buffer = ctx.createBuffer(1, i16.length, this.outputRate);
    var data = buffer.getChannelData(0);
    var sum = 0;
    for (var i = 0; i < i16.length; i += 1) {
      data[i] = i16[i] / 32768;
      sum += data[i] * data[i];
    }
    if (this.onRemoteLevel) {
      this.onRemoteLevel(Math.sqrt(sum / Math.max(1, i16.length)));
    }
    var src = ctx.createBufferSource();
    src.buffer = buffer;
    src.connect(ctx.destination);
    var now = ctx.currentTime;
    if (this.nextTime < now + 0.05) this.nextTime = now + 0.05;
    src.start(this.nextTime);
    this.nextTime += buffer.duration;
    this.speaking = true;
    this._capturing = false;
    this.onState("speaking");
    var self = this;
    src.onended = function () {
      self.sources = self.sources.filter(function (s) { return s !== src; });
      if (!self.sources.length) {
        self.nextTime = 0;
        self.speaking = false;
        if (self.active) self.onState("listening");
      }
    };
    this.sources.push(src);
  };

  LiveCall.prototype._interrupt = function () {
    this.sources.forEach(function (src) {
      try { src.stop(); } catch (e) { /* already stopped */ }
    });
    this.sources = [];
    this.nextTime = 0;
    this.speaking = false;
    this._capturing = false;
  };

  // Show local capture immediately (the provider may not send speech events),
  // while never overriding the "speaking" state of the model's own audio.
  LiveCall.prototype._trackLevel = function (rms) {
    if (this.onLevel) this.onLevel(rms);
    if (this.speaking) return;
    var now = Date.now();
    if (rms > 0.012) {
      this._lastVoice = now;
      if (!this._capturing) {
        this._capturing = true;
        this.onState("capturing");
      }
    } else if (this._capturing && this._lastVoice && now - this._lastVoice > 700) {
      this._capturing = false;
      if (this.active) this.onState("listening");
    }
  };

  LiveCall.prototype._startMic = function () {
    var self = this;
    return navigator.mediaDevices.getUserMedia({
      audio: {
        channelCount: 1,
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true
      }
    }).then(function (stream) {
      self.stream = stream;
      var Ctx = window.AudioContext || window.webkitAudioContext;
      // Keep the device's own rate; per-frame resampling below maps it to the
      // provider's expected rate. Forcing a context rate made some browsers
      // leave the graph suspended, so no audio ever reached the provider.
      self.ctx = new Ctx();
      if (self.ctx.resume) {
        try { self.ctx.resume(); } catch (e) { /* already running */ }
      }
      self.source = self.ctx.createMediaStreamSource(stream);
      self.proc = self.ctx.createScriptProcessor(2048, 1, 1);
      self.proc.onaudioprocess = function (e) {
        if (!self.active) return;
        var data = new Float32Array(e.inputBuffer.getChannelData(0));
        var sum = 0;
        var step = Math.max(1, Math.floor(data.length / 256));
        var count = 0;
        for (var k = 0; k < data.length; k += step) {
          sum += data[k] * data[k];
          count += 1;
        }
        self._trackLevel(Math.sqrt(sum / Math.max(1, count)));
        if (!self._audioReady) return;
        var rate = self.ctx.sampleRate;
        var pcm = rate === self.inputRate ? data : resample(data, rate, self.inputRate);
        self._send({ type: "audio", data: f32ToI16Base64(pcm) });
      };
      self.source.connect(self.proc);
      self.proc.connect(self.ctx.destination);
    });
  };

  LiveCall.prototype._teardownMic = function () {
    if (this.proc) {
      try { this.proc.disconnect(); } catch (e) { /* gone */ }
      this.proc = null;
    }
    if (this.source) {
      try { this.source.disconnect(); } catch (e) { /* gone */ }
      this.source = null;
    }
    if (this.stream) {
      try {
        this.stream.getTracks().forEach(function (t) { t.stop(); });
      } catch (e) { /* gone */ }
      this.stream = null;
    }
    if (this.ctx) {
      try { this.ctx.close(); } catch (e) { /* gone */ }
      this.ctx = null;
    }
  };

  LiveCall.prototype.start = function () {
    var self = this;
    this.active = true;
    this._audioReady = false;
    this.onState("starting");

    // Ask for the microphone and create the playback context right away, while
    // we are still inside the click handler. Doing this only after "ready"
    // (an async network event) let browsers leave the audio graph suspended,
    // so no microphone frames were ever sent.
    var Ctx = window.AudioContext || window.webkitAudioContext;
    this.playCtx = new Ctx();
    if (this.playCtx.resume) {
      try { this.playCtx.resume(); } catch (e) { /* already running */ }
    }
    var micError = null;
    var micReady = this._startMic().catch(function (e) {
      micError = e;
      throw e;
    });
    micReady.catch(function () { /* handled in the ready/close path */ });

    var proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    var ws = new WebSocket(proto + "//" + window.location.host + "/ws/live");
    this.ws = ws;

    return new Promise(function (resolve, reject) {
      var settled = false;
      var readyTimer = setTimeout(function () {
        if (settled) return;
        settled = true;
        var err = new Error("ارائه‌دهنده در زمان مقرر پاسخ آماده‌سازی نداد.");
        reject(err);
        self.onError(err.message);
        self.stop();
      }, 30000);

      ws.onmessage = function (ev) {
        var msg;
        try { msg = JSON.parse(ev.data); } catch (e) { return; }

        if (msg.type === "ready") {
          self.inputRate = msg.input_rate || 24000;
          self.outputRate = msg.output_rate || 24000;
          if (self.playCtx && self.playCtx.resume) {
            try { self.playCtx.resume(); } catch (e) { /* already running */ }
          }
          if (self.ctx && self.ctx.resume) {
            try { self.ctx.resume(); } catch (e) { /* already running */ }
          }
          self._audioReady = true;
          micReady.then(function () {
            clearTimeout(readyTimer);
            self.onState("listening");
            self.onInfo("مکالمهٔ لایو با " + (msg.provider || "") + " شروع شد.");
            if (!settled) { settled = true; resolve(); }
          }).catch(function (e) {
            clearTimeout(readyTimer);
            var reason = (e && e.message) || "Permission denied";
            if (!settled) { settled = true; reject(e); }
            self.onError("دسترسی به میکروفون ممکن نشد: " + reason);
            self.stop();
          });
        } else if (msg.type === "error") {
          clearTimeout(readyTimer);
          self.onError(msg.message || "خطای مکالمهٔ لایو");
          if (!settled) {
            settled = true;
            reject(new Error(msg.message || "live error"));
          }
          self.stop();
        } else if (msg.type === "audio") {
          self._play(msg.data);
        } else if (msg.type === "user_text") {
          self.onUser(msg.text);
        } else if (msg.type === "assistant_text") {
          self.onAssistant(msg.text, msg.delta);
        } else if (msg.type === "interrupted") {
          self._interrupt();
        } else if (msg.type === "speech_started") {
          self.onState("capturing");
        } else if (msg.type === "speech_stopped") {
          self.onState("thinking");
        }
      };

      ws.onerror = function () {
        clearTimeout(readyTimer);
        if (!settled) {
          settled = true;
          reject(new Error("اتصال WebSocket برقرار نشد."));
        }
      };

      ws.onclose = function () {
        clearTimeout(readyTimer);
        if (micError && !settled) {
          settled = true;
          reject(micError);
        }
        if (self.active) {
          self.active = false;
          self.onState("idle");
        }
      };
    });
  };

  LiveCall.prototype.sendText = function (text) {
    if (text) this._send({ type: "text", text: text });
  };

  LiveCall.prototype.interrupt = function () {
    this._interrupt();
    this._send({ type: "interrupt" });
  };

  LiveCall.prototype.stop = function () {
    this.active = false;
    this._audioReady = false;
    this.speaking = false;
    this._capturing = false;
    if (this.ws) {
      try { this.ws.close(); } catch (e) { /* gone */ }
      this.ws = null;
    }
    this._teardownMic();
    this._interrupt();
    if (this.playCtx) {
      try { this.playCtx.close(); } catch (e) { /* gone */ }
      this.playCtx = null;
    }
  };

  window.LiveCall = LiveCall;
})();
