// Energy-based end-of-turn detector for continuous ("call") mode.
//
// Pure logic only: it takes the RMS of each audio frame plus the frame
// duration and reports "start" / "end" / "cancel". The browser glue in
// app.js owns the buffers. Keeping it dependency-free means it runs in the
// page and under `node --test` without a DOM.
//
// `push(rms, frameMs, voiced)` also accepts the acoustic layer's opinion
// (static/vad-acoustic.js: WebRTC VAD in wasm). It is a co-requirement, not
// a replacement: WebRTC's VAD also calls a loud fan or a keyboard "voice",
// so a frame must still stand out from the learned room level. With the
// verdict the gate is 25% lower, which is what catches quiet speech.
// A `null` verdict runs the old energy-only path unchanged.
//
// Design notes:
// - The noise floor adapts while waiting, so a fan or a laptop mic hiss does
//   not look like speech, but a quieter room still catches soft speech.
// - One short spike (a click, a door) does not start a turn: speech must last
//   `startMs`. That is also why the first syllable is covered by the caller's
//   pre-roll buffer.
// - After a resume, `warmupMs` ignores the speaker tail that the microphone
//   still hears.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.VoiceVad = factory();
  }
}(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  var DEFAULTS = {
    startMs: 180,        // speech this long before a turn begins
    endMs: 500,          // silence this long ends the turn
    minMs: 300,          // less voiced audio than this is dropped (coughs)
    maxMs: 20000,        // hard cut for a monologue
    minThreshold: 0.0075,
    noiseFactor: 2.5,
    noiseDecay: 0.97,
    floor: 0.002,
    warmupMs: 0
  };

  // Presets exposed to the page. "balanced" is the measured default; the
  // other two let the user trade a little latency for fewer false turns
  // (or the reverse) without editing code.
  Vad.PRESETS = {
    fast: { startMs: 150, endMs: 380, minMs: 250 },
    balanced: { startMs: 180, endMs: 500, minMs: 300 },
    careful: { startMs: 260, endMs: 700, minMs: 400 }
  };

  function Vad(options) {
    this.opts = {};
    for (var k in DEFAULTS) {
      if (Object.prototype.hasOwnProperty.call(DEFAULTS, k)) {
        this.opts[k] = DEFAULTS[k];
      }
    }
    if (options) {
      for (var key in options) {
        if (Object.prototype.hasOwnProperty.call(options, key)) {
          this.opts[key] = options[key];
        }
      }
    }
    this.reset();
  }

  Vad.prototype.reset = function () {
    this.noise = 0.005;
    this.state = "idle";      // "idle" | "speech"
    this.speechMs = 0;
    this.voicedMs = 0;
    this.silenceMs = 0;
    this.elapsedMs = 0;
    this.warmup = this.opts.warmupMs;
  };

  // Start a new turn but keep what was learned about the room.
  Vad.prototype.softReset = function () {
    this.state = "idle";
    this.speechMs = 0;
    this.voicedMs = 0;
    this.silenceMs = 0;
    this.elapsedMs = 0;
    this.warmup = 0;
  };

  // Take over a turn that is already under way (a barge-in was detected by
  // the cut-in detector, so the person is speaking now). Without this the
  // first `startMs` would be counted twice and the reply would wait again.
  Vad.prototype.adopt = function (voicedMs) {
    this.state = "speech";
    this.speechMs = 0;
    this.voicedMs = Math.max(0, voicedMs || 0);
    this.silenceMs = 0;
    this.elapsedMs = 0;
    this.warmup = 0;
  };

  Vad.prototype.threshold = function () {
    return Math.max(this.opts.minThreshold, this.noise * this.opts.noiseFactor);
  };

  Vad.prototype._trackNoise = function (rms) {
    var d = this.opts.noiseDecay;
    this.noise = Math.max(this.opts.floor, this.noise * d + rms * (1 - d));
  };

  // Returns "start", "end", "cancel", or null.
  Vad.prototype.push = function (rms, frameMs, voiced) {
    var o = this.opts;
    var ms = frameMs > 0 ? frameMs : 0;
    var level = rms > 0 ? Math.min(1, rms) : 0;
    var acoustic = typeof voiced === "boolean";

    if (this.warmup > 0) {
      // Learn the room quickly for a moment so a fan or hiss is not mistake
      // for the first word; then settle to the slow tracker.
      this.warmup = Math.max(0, this.warmup - ms);
      this.noise = Math.max(this.opts.floor, this.noise * 0.75 + level * 0.25);
      return null;
    }

    if (this.state === "idle") {
      this._trackNoise(level);
      // The acoustic layer answers "voice or not?" but it also calls a loud
      // fan and a keyboard "voice", so it cannot replace the loudness gate:
      // the frame must still stand out from the room. It does pay for a 25%
      // lower bar, which is what saves quiet speech.
      var speaking = acoustic
        ? voiced && level >= this.threshold() * 0.75
        : level >= this.threshold();
      if (speaking) {
        this.speechMs += ms;
      } else {
        this.speechMs = 0;
      }
      if (this.speechMs >= o.startMs) {
        this.state = "speech";
        this.elapsedMs = 0;
        this.silenceMs = 0;
        this.voicedMs = this.speechMs;
        this.speechMs = 0;
        return "start";
      }
      return null;
    }

    // state === "speech"
    this.elapsedMs += ms;
    var heard = acoustic
      ? voiced && level >= this.threshold() * 0.75
      : level >= this.threshold() * 0.8;
    if (heard) {
      this.voicedMs += ms;
      this.silenceMs = 0;
    } else {
      this.silenceMs += ms;
    }
    if (this.silenceMs >= o.endMs || this.elapsedMs >= o.maxMs) {
      var spokeMs = this.voicedMs;
      this.reset();
      return spokeMs >= o.minMs ? "end" : "cancel";
    }
    return null;
  };

  return Vad;
}));
