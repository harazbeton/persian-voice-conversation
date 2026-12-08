// Unit tests for static/barge.js — the cut-in detector used in call mode.
// Run with: node --test tests/
const test = require("node:test");
const assert = require("node:assert");
const Barge = require("../static/barge.js");

const FRAME = 128; // ms, matches 2048 samples at 16 kHz

function feed(barge, rms, frames) {
  const events = [];
  for (let i = 0; i < frames; i += 1) {
    const ev = barge.push(rms, FRAME);
    if (ev) events.push(ev);
  }
  return events;
}

function feedVoiced(barge, rms, frames, voiced) {
  const events = [];
  for (let i = 0; i < frames; i += 1) {
    const ev = barge.push(rms, FRAME, voiced);
    if (ev) events.push(ev);
  }
  return events;
}

test("a quiet room never cuts the answer", () => {
  const barge = new Barge();
  assert.deepStrictEqual(feed(barge, 0.01, 30), []);
});

test("starts only after startMs of loud speech", () => {
  const barge = new Barge({ startMs: 320 });
  assert.deepStrictEqual(feed(barge, 0.08, 2), []); // 256 ms
  assert.deepStrictEqual(feed(barge, 0.08, 1), ["barge"]); // 384 ms
});

test("fires once, then waits for reset", () => {
  const barge = new Barge({ startMs: 128 });
  assert.deepStrictEqual(feed(barge, 0.08, 1), ["barge"]);
  assert.deepStrictEqual(feed(barge, 0.08, 5), []);
  barge.reset();
  assert.deepStrictEqual(feed(barge, 0.08, 1), ["barge"]);
});

test("a long dip restarts the count", () => {
  const barge = new Barge({ startMs: 320, holdMs: 150 });
  feed(barge, 0.08, 2); // 256 ms
  feed(barge, 0.001, 2); // 256 ms of silence > holdMs
  assert.deepStrictEqual(feed(barge, 0.08, 1), []); // only 128 ms again
});

test("a short dip does not restart the count", () => {
  const barge = new Barge({ startMs: 320, holdMs: 300 });
  feed(barge, 0.08, 2); // 256 ms
  feed(barge, 0.001, 1); // 128 ms gap
  assert.deepStrictEqual(feed(barge, 0.08, 1), ["barge"]); // 384 ms voiced
});

test("presets trade speed for confidence", () => {
  const fast = new Barge(Barge.PRESETS.fast);
  const careful = new Barge(Barge.PRESETS.careful);
  assert.strictEqual(fast.opts.startMs, 220);
  assert.strictEqual(careful.opts.startMs, 450);
  assert.deepStrictEqual(feed(fast, 0.08, 2), ["barge"]);
  assert.deepStrictEqual(feed(careful, 0.08, 2), []);
});

test("an unknown preset field does not wipe the defaults", () => {
  const barge = new Barge({ startMs: 220 });
  assert.strictEqual(barge.opts.startMs, 220);
  assert.strictEqual(barge.opts.minRms, 0.02);
});

// --- acoustic layer (static/vad-acoustic.js) -------------------------------
// The WebRTC VAD can veto a loud frame, but it never lowers the loudness gate.

test("a loud non-voice clatter does not cut the answer", () => {
  const barge = new Barge({ startMs: 320 });
  assert.deepStrictEqual(feedVoiced(barge, 0.08, 5, false), []);
  assert.deepStrictEqual(feedVoiced(barge, 0.08, 3, true), ["barge"]);
});

test("a quiet frame is not a cut-in even when the acoustic layer says voice", () => {
  const barge = new Barge({ startMs: 128 });
  assert.deepStrictEqual(feedVoiced(barge, 0.005, 5, true), []);
});

test("a confident non-voice run restarts the count", () => {
  const barge = new Barge({ startMs: 320, holdMs: 150 });
  feedVoiced(barge, 0.08, 2, true);          // 256 ms
  feedVoiced(barge, 0.08, 2, false);         // 256 ms vetoed > holdMs
  assert.deepStrictEqual(feedVoiced(barge, 0.08, 1, true), []);  // 128 ms again
});

test("a null acoustic verdict keeps the energy path in charge", () => {
  const barge = new Barge({ startMs: 320 });
  assert.deepStrictEqual(feedVoiced(barge, 0.08, 3, null), ["barge"]);
});

