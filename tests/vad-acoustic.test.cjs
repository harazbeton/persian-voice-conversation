// Unit tests for static/vad-acoustic.js — the WebRTC (libfvad) voice layer.
// The splitting / smoothing logic runs against a fake wasm so the checks are
// deterministic; one final test loads the real vendored module.
// Run with: node --test tests/
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const assert = require("node:assert");
const VoiceAcoustic = require("../static/vad-acoustic.js");

const WASM = path.join(__dirname, "..", "static", "vendor", "libfvad.wasm");

// Minimal stand-in for the libfvad exports. `decide(chunkIndex, size)` says
// whether that chunk is voice.
function fakeLib(decide) {
  const state = { chunks: 0, sizes: [], freed: 0, resets: 0, memory: new ArrayBuffer(1 << 20) };
  const lib = {
    memory: { buffer: state.memory },
    fvad_new: () => 7,
    fvad_free: () => { state.freed += 1; },
    fvad_reset: () => { state.resets += 1; },
    fvad_set_mode: () => 0,
    fvad_set_sample_rate: () => 0,
    malloc: () => 32,
    free: () => {},
    fvad_process: (handle, ptr, size) => {
      const i = state.chunks;
      state.chunks += 1;
      state.sizes.push(size);
      return decide(i, size) ? 1 : 0;
    }
  };
  return { lib, state };
}

test("splits a 2048-sample block into 20 ms chunks and carries the rest", () => {
  const { lib, state } = fakeLib(() => false);
  const detector = new VoiceAcoustic.Adapter(lib, { rate: 16000 });
  detector.push(new Float32Array(2048));
  assert.deepStrictEqual(state.sizes, [320, 320, 320, 320, 320, 320]);
  assert.strictEqual(detector.carry.length, 128);

  detector.push(new Float32Array(2048));      // 128 + 2048 = 2176 samples
  assert.strictEqual(state.chunks, 12);
  assert.strictEqual(detector.carry.length, 256);

  detector.push(new Float32Array(320));       // 256 + 320 = 576 samples
  assert.strictEqual(state.chunks, 13);
  assert.strictEqual(detector.carry.length, 256);
});

test("uses 960-sample chunks at 48 kHz", () => {
  const { lib, state } = fakeLib(() => false);
  const detector = new VoiceAcoustic.Adapter(lib, { rate: 48000 });
  detector.push(new Float32Array(2048));
  assert.deepStrictEqual(state.sizes, [960, 960]);
  assert.strictEqual(detector.carry.length, 128);
});

test("returns null until there is a full chunk", () => {
  const { lib } = fakeLib(() => true);
  const detector = new VoiceAcoustic.Adapter(lib, { rate: 16000 });
  assert.strictEqual(detector.push(new Float32Array(100)), null);
  assert.strictEqual(detector.push(new Float32Array(220)), true);
});

test("reports voice only when enough chunks are voiced", () => {
  // First block: 2 of 6 voiced. Second block: 3 of 6 voiced.
  const { lib } = fakeLib((i) => i < 2 || (i >= 6 && i < 9));
  const detector = new VoiceAcoustic.Adapter(lib, { rate: 16000, holdMs: 0 });
  assert.strictEqual(detector.push(new Float32Array(2048)), false);
  assert.strictEqual(detector.push(new Float32Array(2048)), true);
});

test("holds voice for about one frame after speech stops", () => {
  const { lib } = fakeLib((i) => i < 6);
  const detector = new VoiceAcoustic.Adapter(lib, { rate: 16000, holdMs: 200 });
  assert.strictEqual(detector.push(new Float32Array(2048)), true);
  assert.strictEqual(detector.push(new Float32Array(2048)), true);   // held
  assert.strictEqual(detector.push(new Float32Array(2048)), false);
});

test("reset drops the carry and destroy frees the detector once", () => {
  const { lib, state } = fakeLib(() => true);
  const detector = new VoiceAcoustic.Adapter(lib, { rate: 16000 });
  detector.push(new Float32Array(100));
  assert.strictEqual(detector.carry.length, 100);
  detector.reset();
  assert.strictEqual(detector.carry.length, 0);
  assert.strictEqual(state.resets, 1);
  detector.destroy();
  detector.destroy();
  assert.strictEqual(state.freed, 1);
  assert.throws(() => detector.push(new Float32Array(320)));
});

test("an unsupported sample rate is refused, not guessed", () => {
  const { lib } = fakeLib(() => true);
  assert.throws(() => new VoiceAcoustic.Adapter(lib, { rate: 44100 }));
});

test("create() resolves to null when the wasm cannot be used", async () => {
  const detector = await VoiceAcoustic.create({ wasmBinary: new Uint8Array([0, 1, 2, 3]) });
  assert.strictEqual(detector, null);
});

test("the vendored wasm loads and separates silence from speech", async () => {
  const detector = await VoiceAcoustic.create({
    wasmBinary: fs.readFileSync(WASM),
    rate: 16000
  });
  assert.ok(detector, "static/vendor/libfvad.wasm should load");

  const silence = new Float32Array(16000);
  const quiet = [];
  for (let i = 0; i < silence.length; i += 2048) {
    quiet.push(detector.push(silence.subarray(i, i + 2048)));
  }
  assert.strictEqual(quiet.filter((v) => v === true).length, 0, "silence is not voice");

  // A voiced harmonic stack: 120 Hz plus its second and third harmonics.
  const speech = new Float32Array(16000);
  for (let i = 0; i < speech.length; i += 1) {
    const t = i / 16000;
    speech[i] = 0.25 * (
      Math.sin(2 * Math.PI * 120 * t) +
      0.6 * Math.sin(2 * Math.PI * 240 * t) +
      0.4 * Math.sin(2 * Math.PI * 360 * t)
    ) / 2;
  }
  let heard = 0;
  for (let i = 0; i < speech.length; i += 2048) {
    if (detector.push(speech.subarray(i, i + 2048)) === true) heard += 1;
  }
  assert.ok(heard >= 4, "harmonic speech should be voiced, got " + heard + " frames");

  detector.destroy();
});
