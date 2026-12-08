// Trim the silence around a captured utterance before it is encoded and sent.
//
// Why: the browser records from the moment the VAD says "start" until it says
// "end", and the end-of-turn rule deliberately waits `endMs` of silence, so
// every upload carries a chunk of dead air. The recognizer still has to run
// over it: on the i3-3110M here a 2.8 s clip padded with 0.8 s of leading and
// 1.2 s of trailing silence decodes in 462 ms instead of 295 ms (two threads),
// and the tail made the CTC model invent an extra word ("... این"). Tight
// audio is both faster and cleaner.
//
// The gate is relative to the loud part, not an absolute level, so a quiet
// speaker is not cut off: the reference is the 95th-percentile frame RMS, not
// the single loudest frame, so one click or key press cannot raise the gate
// above the speech. A few `padMs` on both sides keep the first consonant and
// the last decaying vowel. When nothing stands out (no speech at all) the
// audio is returned untouched and the caller's own length check decides.
//
// Pure logic, no DOM: loadable as a page global and under `node --test`.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.VoiceTrim = factory();
  }
}(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  var DEFAULTS = {
    frameMs: 20,      // analysis frame; matches the VAD's 20 ms chunks
    padMs: 120,       // keep this much on both sides of the detected speech
    floorRms: 0.003,  // -50 dBFS: below this there is no speech to keep
    relative: 0.05,   // gate at 5% (-26 dB) of the loud reference frame
    minKeepMs: 300    // if trimming would leave less, keep the original
  };

  function frameRms(samples, start, end) {
    var sum = 0;
    var n = 0;
    // Every 4th sample is plenty for a gate and keeps this off the hot path.
    for (var i = start; i < end; i += 4) {
      var v = samples[i];
      sum += v * v;
      n += 1;
    }
    return n ? Math.sqrt(sum / n) : 0;
  }

  function percentile(values, q) {
    var sorted = Array.prototype.slice.call(values).sort(function (a, b) {
      return a - b;
    });
    if (!sorted.length) return 0;
    var at = Math.floor(q * (sorted.length - 1));
    return sorted[Math.max(0, Math.min(sorted.length - 1, at))];
  }

  function trim(samples, rate, options) {
    var fs = rate || 16000;
    var o = {};
    for (var key in DEFAULTS) o[key] = DEFAULTS[key];
    if (options) {
      for (var name in options) {
        if (options[name] != null) o[name] = options[name];
      }
    }

    var total = samples ? samples.length : 0;
    var result = {
      samples: samples,
      totalMs: total * 1000 / fs,
      keptMs: total * 1000 / fs,
      leadMs: 0,
      tailMs: 0,
      peak: 0,
      reference: 0,
      threshold: 0,
      changed: false
    };

    var frame = Math.max(1, Math.round(fs * o.frameMs / 1000));
    if (total < frame * 2) return result;

    var count = Math.ceil(total / frame);
    var rms = new Float64Array(count);
    var peak = 0;
    for (var f = 0; f < count; f += 1) {
      var from = f * frame;
      var to = Math.min(total, from + frame);
      rms[f] = frameRms(samples, from, to);
      if (rms[f] > peak) peak = rms[f];
    }

    var reference = percentile(rms, 0.95);
    var threshold = Math.max(o.floorRms, reference * o.relative);
    result.peak = peak;
    result.reference = reference;
    result.threshold = threshold;

    // All quiet: do not guess, leave the decision to the caller.
    if (peak < o.floorRms) return result;

    var first = -1;
    var last = -1;
    for (f = 0; f < count; f += 1) {
      if (rms[f] >= threshold) { first = f; break; }
    }
    for (f = count - 1; f >= 0; f -= 1) {
      if (rms[f] >= threshold) { last = f; break; }
    }
    if (first < 0) return result;

    var pad = Math.round(fs * o.padMs / 1000);
    var start = Math.max(0, first * frame - pad);
    var end = Math.min(total, (last + 1) * frame + pad);
    if (end - start < fs * o.minKeepMs / 1000) return result;

    result.samples = samples.subarray
      ? samples.subarray(start, end)
      : samples.slice(start, end);
    result.keptMs = (end - start) * 1000 / fs;
    result.leadMs = start * 1000 / fs;
    result.tailMs = (total - end) * 1000 / fs;
    result.changed = start > 0 || end < total;
    return result;
  }

  return { trim: trim, DEFAULTS: DEFAULTS };
}));
