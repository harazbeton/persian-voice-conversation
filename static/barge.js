// Cut-in detector: "is the person talking over the assistant right now?"
//
// vad.js answers a different question ("has the turn ended?"). Keeping this
// separate matters because the two want opposite defaults: a turn should end
// calmly, but a cut-in has to fire quickly while the speaker is playing.
//
// Energy alone cannot tell a voice from the echo of our own speaker, so this
// deliberately sits behind the browser's echo cancellation (echoCancellation
// is on in getUserMedia) and asks for a louder, longer run than vad.js does.
// `push(rms, frameMs, voiced)` can add the acoustic layer's opinion from
// static/vad-acoustic.js. It is used only as a veto: a frame the VAD is sure
// contains no voice cannot be a cut-in, but a frame must still be loud enough
// on its own, so a soft interruption is never lost and the speaker-echo guard
// stays exactly as it was.
// The preset presets below trade responsiveness against false cut-ins.
//
// Pure logic only: app.js feeds RMS frames and owns the audio.
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.VoiceBarge = factory();
  }
}(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  var DEFAULTS = {
    startMs: 320,     // speech this long cuts the answer
    minRms: 0.02,     // quieter than this is never a person
    holdMs: 150       // a dip shorter than this does not restart the count
  };

  // "fast" cuts in sooner (and is likelier to mistake a loud speaker for the
  // user); "careful" needs a clearer, longer voice.
  Barge.PRESETS = {
    fast: { startMs: 220, minRms: 0.018 },
    balanced: { startMs: 320, minRms: 0.02 },
    careful: { startMs: 450, minRms: 0.025 }
  };

  function Barge(options) {
    this.opts = {};
    for (var k in DEFAULTS) {
      if (Object.prototype.hasOwnProperty.call(DEFAULTS, k)) {
        this.opts[k] = DEFAULTS[k];
      }
    }
    if (options) {
      for (var key in options) {
        // Ignore undefined so a preset with only one field keeps the rest.
        if (Object.prototype.hasOwnProperty.call(options, key) && options[key] != null) {
          this.opts[key] = options[key];
        }
      }
    }
    this.reset();
  }

  Barge.prototype.reset = function () {
    this.voicedMs = 0;
    this.gapMs = 0;
    this.fired = false;
  };

  // Returns "barge" once, then null until reset().
  Barge.prototype.push = function (rms, frameMs, voiced) {
    var o = this.opts;
    var ms = frameMs > 0 ? frameMs : 0;
    var level = rms > 0 ? Math.min(1, rms) : 0;

    if (this.fired) return null;

    var speechy = level >= o.minRms;
    // A confident "no voice" vetoes the frame; anything else keeps the old
    // loudness rule, so a quiet speaker is not locked out of cutting in.
    if (voiced === false) speechy = false;

    if (speechy) {
      this.voicedMs += ms;
      this.gapMs = 0;
      if (this.voicedMs >= o.startMs) {
        this.fired = true;
        return "barge";
      }
      return null;
    }

    this.gapMs += ms;
    if (this.gapMs >= o.holdMs) this.voicedMs = 0;
    return null;
  };

  return Barge;
}));
