// Unit tests for static/vad.js — the end-of-turn detector used by call mode.
// Run with: node --test tests/
const test = require("node:test");
const assert = require("node:assert");
const Vad = require("../static/vad.js");

const FRAME = 128; // ms, matches 2048 samples at 16 kHz

function feed(vad, rms, frames) {
  const events = [];
  for (let i = 0; i < frames; i += 1) {
    const ev = vad.push(rms, FRAME);
    if (ev) events.push(ev);
  }
  return events;
}

function feedVoiced(vad, rms, frames, voiced) {
  const events = [];
  for (let i = 0; i < frames; i += 1) {
    const ev = vad.push(rms, FRAME, voiced);
    if (ev) events.push(ev);
  }
  return events;
}

test("starts only after speech lasts startMs", () => {
  const vad = new Vad();
  assert.deepStrictEqual(feed(vad, 0.003, 10), []);
  assert.deepStrictEqual(feed(vad, 0.08, 1), []);
  assert.deepStrictEqual(feed(vad, 0.08, 1), ["start"]);
});

test("ends after endMs of silence", () => {
  const vad = new Vad();
  // At least minMs (300 ms) of voiced audio is needed for “end”;
  // 4 frames ≈ 512 ms > 300 ms.
  feed(vad, 0.08, 4);
  assert.deepStrictEqual(feed(vad, 0.003, 4), ["end"]);
});

test("a cough shorter than minMs is cancelled, not sent", () => {
  const vad = new Vad();
  feed(vad, 0.08, 2);            // 256 ms voiced: starts, below minMs
  assert.deepStrictEqual(feed(vad, 0.003, 6), ["cancel"]);
});

test("a short sentence passes minMs", () => {
  const vad = new Vad();
  feed(vad, 0.08, 2);
  feed(vad, 0.08, 4);
  assert.deepStrictEqual(feed(vad, 0.003, 6), ["end"]);
});

test("maxMs cuts a monologue", () => {
  const vad = new Vad({ startMs: 128, endMs: 10000, minMs: 100, maxMs: 500 });
  assert.deepStrictEqual(feed(vad, 0.08, 1), ["start"]);
  assert.deepStrictEqual(feed(vad, 0.08, 3), []);
  assert.deepStrictEqual(feed(vad, 0.08, 1), ["end"]);
});

test("adapts to a noisy room and does not fire on the fan", () => {
  const vad = new Vad({ warmupMs: 600 });
  feed(vad, 0.02, 12);           // warmup + settling: fan only
  assert.deepStrictEqual(feed(vad, 0.02, 20), []);   // still fan: no start
  assert.deepStrictEqual(feed(vad, 0.08, 2), ["start"]);
});

test("quiet speech still triggers in a silent room", () => {
  const vad = new Vad();
  feed(vad, 0.002, 10);
  assert.deepStrictEqual(feed(vad, 0.02, 2), ["start"]);
});

test("warmup ignores the speaker tail after a resume", () => {
  const vad = new Vad({ warmupMs: 500 });
  feed(vad, 0.08, 4);            // would start without warmup
  assert.strictEqual(vad.state, "idle");
});

test("softReset keeps the learned noise floor between turns", () => {
  const vad = new Vad({ warmupMs: 600 });
  feed(vad, 0.02, 12);
  const learned = vad.noise;
  assert.ok(learned > 0.012, "noise floor should have adapted, got " + learned);
  vad.softReset();
  assert.strictEqual(vad.noise, learned);
  assert.strictEqual(vad.state, "idle");
});

test("presets go from fast to careful", () => {
  const { fast, balanced, careful } = Vad.PRESETS;
  assert.ok(fast.endMs < balanced.endMs);
  assert.ok(balanced.endMs < careful.endMs);
  assert.ok(fast.startMs <= balanced.startMs);
  assert.ok(balanced.startMs < careful.startMs);
});

test("a preset can be passed straight to the constructor", () => {
  const vad = new Vad(Vad.PRESETS.fast);
  assert.strictEqual(vad.opts.startMs, Vad.PRESETS.fast.startMs);
  assert.strictEqual(vad.opts.endMs, Vad.PRESETS.fast.endMs);
  assert.strictEqual(vad.opts.minMs, Vad.PRESETS.fast.minMs);
});

test("adopt continues a turn that started before the detector saw it", () => {
  const vad = new Vad();
  vad.adopt(300);                // the cut-in already heard 300 ms
  assert.strictEqual(vad.state, "speech");
  assert.deepStrictEqual(feed(vad, 0.003, 4), ["end"]);
});

test("adopt still drops a cough shorter than minMs", () => {
  const vad = new Vad();
  vad.adopt(0);
  assert.deepStrictEqual(feed(vad, 0.003, 4), ["cancel"]);
});

// --- acoustic layer (static/vad-acoustic.js) -------------------------------
// When `push` receives a boolean from the WebRTC VAD, it decides what counts
// as speech; the energy thresholds are only the fallback.

test("a loud fan does not start a turn when the acoustic layer says no", () => {
  const vad = new Vad();
  assert.deepStrictEqual(feedVoiced(vad, 0.2, 20, false), []);
});

test("quiet speech starts a turn when the acoustic layer says yes", () => {
  const vad = new Vad();
  feedVoiced(vad, 0.001, 40, false);      // let the floor settle to 0.002
  // 0.006 is below the energy-only gate (0.0075) but above the 0.75 gate the
  // acoustic layer pays for.
  assert.deepStrictEqual(feedVoiced(vad, 0.006, 2, true), ["start"]);
});

test("an acoustic yes alone does not beat the room", () => {
  const vad = new Vad();
  assert.deepStrictEqual(feedVoiced(vad, 0.003, 20, true), []);
});

test("the acoustic layer ends a turn even while the room stays loud", () => {
  const vad = new Vad();
  feedVoiced(vad, 0.05, 4, true);
  assert.deepStrictEqual(feedVoiced(vad, 0.05, 4, false), ["end"]);
});

test("a short acoustic blip is cancelled like any other cough", () => {
  const vad = new Vad();
  feedVoiced(vad, 0.05, 2, true);
  assert.deepStrictEqual(feedVoiced(vad, 0.05, 6, false), ["cancel"]);
});

test("a null acoustic verdict keeps the energy path in charge", () => {
  const vad = new Vad();
  feedVoiced(vad, 0.003, 10, null);
  assert.deepStrictEqual(feedVoiced(vad, 0.08, 2, null), ["start"]);
});

test("warmup ignores frames even when the acoustic layer says voice", () => {
  const vad = new Vad({ warmupMs: 500 });
  assert.deepStrictEqual(feedVoiced(vad, 0.08, 4, true), []);
  assert.strictEqual(vad.state, "idle");
});

