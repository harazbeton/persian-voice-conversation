// Acoustic voice-activity detector for continuous ("call") mode.
//
// vad.js answers "has the turn started / ended?" from a yes/no speech signal.
// Energy alone cannot tell a person from a fan, a keyboard or a door, so this
// file supplies a better signal: WebRTC's own VAD (libfvad) compiled to
// WebAssembly and vendored in static/vendor/libfvad.wasm (MIT).
//
// The split of work matters:
// - this file: "is there voice in this frame?" (acoustic, no timing policy)
// - vad.js / barge.js: turn timing, barge-in, endpoint delay
// - semantic VAD (later step): "has the person finished the thought?"
//
// If the wasm cannot load (old browser, file missing, unsupported sample
// rate) create() resolves to null and app.js keeps the old energy thresholds.
// Nothing breaks and no error is shown.
//
// Frames arrive as Float32 at the AudioContext rate (16 kHz by default, but a
// browser may hand back 32/48 kHz). libfvad only accepts 10/20/30 ms frames,
// so the block is cut into 20 ms chunks and the remainder is carried into the
// next call. A frame counts as voice when enough of its chunks are voiced,
// and "voice" is held briefly so one dropped chunk is not read as silence.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.VoiceAcoustic = factory();
  }
}(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  var MODES = {
    NORMAL: 0,
    LOW_BITRATE: 1,
    AGGRESSIVE: 2,
    VERY_AGGRESSIVE: 3
  };

  // "fast" listens more permissively (soft speech is caught sooner), "careful"
  // needs a clearer voice. Timing still comes from VoiceVad.PRESETS.
  var PRESET_MODES = {
    fast: MODES.NORMAL,
    balanced: MODES.AGGRESSIVE,
    careful: MODES.VERY_AGGRESSIVE
  };

  var SUPPORTED_RATES = [8000, 16000, 32000, 48000];

  var DEFAULTS = {
    rate: 16000,
    mode: MODES.AGGRESSIVE,
    wasmUrl: "/static/vendor/libfvad.wasm",
    wasmBinary: null,   // tests pass bytes instead of fetching
    voiceRatio: 0.4,    // share of 20 ms chunks that must be voiced
    holdMs: 200         // keep "voice" for about one 128 ms frame
  };

  function merge(base, extra) {
    var out = {};
    var k;
    for (k in base) {
      if (Object.prototype.hasOwnProperty.call(base, k)) out[k] = base[k];
    }
    if (extra) {
      for (k in extra) {
        if (Object.prototype.hasOwnProperty.call(extra, k) && extra[k] != null) {
          out[k] = extra[k];
        }
      }
    }
    return out;
  }

  // Wraps an instantiated libfvad namespace. Kept separate from create() so
  // the splitting / smoothing logic can be tested with a fake wasm.
  function Adapter(lib, options) {
    this.opts = merge(DEFAULTS, options);
    this.rate = this.opts.rate;
    if (SUPPORTED_RATES.indexOf(this.rate) === -1) {
      throw new Error("unsupported sample rate: " + this.rate);
    }
    this.lib = lib;
    this.frameSize = Math.round(this.rate / 50);   // 20 ms (160/320/640/960)
    this.frameMs = (1000 * this.frameSize) / this.rate;
    this.carry = new Int16Array(0);
    this.holdLeft = 0;
    this.handle = 0;
    this.destroyed = false;

    this.handle = lib.fvad_new();
    if (!this.handle) throw new Error("libfvad could not allocate a detector");
    if (lib.fvad_set_mode(this.handle, this.opts.mode) < 0) {
      throw new Error("libfvad rejected mode " + this.opts.mode);
    }
    if (lib.fvad_set_sample_rate(this.handle, this.rate) < 0) {
      throw new Error("libfvad rejected sample rate " + this.rate);
    }
  }

  // One 20 ms chunk -> true when libfvad hears voice.
  Adapter.prototype._chunk = function (chunk) {
    var bytes = chunk.length * 2;
    var ptr = this.lib.malloc(bytes);
    if (!ptr) throw new Error("libfvad malloc failed");
    // The view is built after malloc: growing the wasm memory detaches old
    // buffers.
    var view = new Uint8Array(this.lib.memory.buffer, ptr, bytes);
    view.set(new Uint8Array(chunk.buffer, chunk.byteOffset, bytes));
    var result = this.lib.fvad_process(this.handle, ptr, chunk.length);
    this.lib.free(ptr);
    return result === 1;
  };

  // Feed one block of Float32 samples in [-1, 1].
  // Returns true (voice), false (silence) or null (not enough samples yet).
  Adapter.prototype.push = function (data) {
    if (this.destroyed) throw new Error("detector already destroyed");
    if (!data || !data.length) return null;

    var carryLen = this.carry.length;
    var block = new Int16Array(carryLen + data.length);
    block.set(this.carry);
    for (var i = 0; i < data.length; i += 1) {
      var s = data[i];
      if (s > 1) s = 1;
      else if (s < -1) s = -1;
      block[carryLen + i] = s < 0 ? s * 0x8000 : s * 0x7fff;
    }

    var size = this.frameSize;
    var offset = 0;
    var total = 0;
    var voiced = 0;
    while (offset + size <= block.length) {
      if (this._chunk(block.subarray(offset, offset + size))) voiced += 1;
      total += 1;
      offset += size;
    }
    this.carry = block.slice(offset);

    if (!total) return null;

    var spoke = voiced / total >= this.opts.voiceRatio;
    if (spoke) {
      this.holdLeft = this.opts.holdMs;
      return true;
    }
    this.holdLeft = Math.max(0, this.holdLeft - total * this.frameMs);
    return this.holdLeft > 0;
  };

  Adapter.prototype.setMode = function (mode) {
    if (this.destroyed) return false;
    if (this.lib.fvad_set_mode(this.handle, mode) < 0) return false;
    this.opts.mode = mode;
    return true;
  };

  // Clear the carry and what libfvad learned about the noise; the detector
  // itself stays usable (called when a new turn begins).
  Adapter.prototype.reset = function () {
    if (this.destroyed) return;
    this.carry = new Int16Array(0);
    this.holdLeft = 0;
    if (this.lib.fvad_reset) this.lib.fvad_reset(this.handle);
  };

  Adapter.prototype.destroy = function () {
    if (this.destroyed) return;
    this.destroyed = true;
    this.carry = new Int16Array(0);
    if (this.handle) {
      this.lib.fvad_free(this.handle);
      this.handle = 0;
    }
  };

  function fetchBinary(url) {
    if (typeof fetch !== "function") return Promise.reject(new Error("no fetch"));
    return fetch(url, { cache: "no-store" }).then(function (response) {
      if (!response.ok) throw new Error("wasm " + response.status);
      return response.arrayBuffer();
    });
  }

  // Resolves to a ready Adapter, or to null when wasm is not available.
  function create(options) {
    var opts = merge(DEFAULTS, options);
    var bytes = opts.wasmBinary ? Promise.resolve(opts.wasmBinary) : fetchBinary(opts.wasmUrl);

    return bytes
      .then(function (binary) {
        return WebAssembly.instantiate(binary);
      })
      .then(function (result) {
        var exports = (result && result.instance ? result.instance : result).exports;
        if (!exports || !exports.memory || !exports.fvad_process ||
            !exports.fvad_new || !exports.fvad_set_mode ||
            !exports.fvad_set_sample_rate || !exports.malloc || !exports.free) {
          throw new Error("unexpected libfvad build");
        }
        return new Adapter(exports, opts);
      })
      .catch(function () {
        return null;
      });
  }

  return {
    create: create,
    Adapter: Adapter,
    MODES: MODES,
    PRESET_MODES: PRESET_MODES,
    SUPPORTED_RATES: SUPPORTED_RATES
  };
}));
