// tinyasr (WebAssembly) runner for the Shenava Rizeh v1.5 model.
//
// Two modes:
//   node tinyasr_node.mjs <tinyasr.wasm> <model.tzf> <silero_vad.onnx> <audio.wav> [langs]
//       transcribe one file and print one JSON line.
//   node tinyasr_node.mjs --serve <tinyasr.wasm> <model.tzf> <silero_vad.onnx>
//       load the model once, then read {"wav","langs","beam"} JSON lines from
//       stdin and answer with {"text",...} lines. stt.py keeps this process
//       alive so a turn does not pay the ~1 s model load every time.
//
// No npm packages: talks to the tinyasr C API through the prebuilt WASM.
import fs from "node:fs";
import readline from "node:readline";

const argv = process.argv.slice(2);
const serve = argv[0] === "--serve";
const args = serve ? argv.slice(1) : argv;
const [wasmPath, modelPath, vadPath, wavPath, langs = "fa", beamArg = "4"] = args;

function loadWasm() {
  const bytes = fs.readFileSync(wasmPath);
  const instance = new WebAssembly.Instance(new WebAssembly.Module(bytes), {
    env: { now: () => performance.now() / 1000 },
  });
  return instance.exports;
}

const x = loadWasm();
const mem = () => new Uint8Array(x.memory.buffer);

function put(bytes) {
  const p = x.tinyasr_alloc(bytes.length);
  mem().set(bytes, p);
  return [p, bytes.length];
}
function cstr(s) {
  return put(Buffer.from(s + "\0", "utf8"));
}
function str(p) {
  if (!p) return null;
  const m = mem();
  let e = p;
  while (m[e]) e++;
  return Buffer.from(m.slice(p, e)).toString("utf8");
}
function free([p, n]) {
  x.tinyasr_dealloc(p, n);
}

function decodeWav(path) {
  const b = fs.readFileSync(path);
  if (b.toString("ascii", 0, 4) !== "RIFF") throw new Error("not a RIFF wav");
  let off = 12;
  let fmt = null;
  let data = null;
  while (off + 8 <= b.length) {
    const id = b.toString("ascii", off, off + 4);
    const size = b.readUInt32LE(off + 4);
    const body = off + 8;
    if (id === "fmt ") {
      fmt = {
        format: b.readUInt16LE(body),
        channels: b.readUInt16LE(body + 2),
        rate: b.readUInt32LE(body + 4),
        bits: b.readUInt16LE(body + 14),
      };
    } else if (id === "data") {
      data = b.subarray(body, body + size);
    }
    off = body + size + (size % 2);
  }
  if (!fmt || !data) throw new Error("missing fmt/data chunk");

  const n = Math.floor(data.length / (fmt.bits / 8) / fmt.channels);
  const mono = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    let sum = 0;
    for (let c = 0; c < fmt.channels; c++) {
      const at = (i * fmt.channels + c) * (fmt.bits / 8);
      if (fmt.format === 1 && fmt.bits === 16) sum += data.readInt16LE(at) / 32768;
      else if (fmt.format === 1 && fmt.bits === 32) sum += data.readInt32LE(at) / 2147483648;
      else if (fmt.format === 3 && fmt.bits === 32) sum += data.readFloatLE(at);
      else throw new Error("unsupported wav: format " + fmt.format + " bits " + fmt.bits);
    }
    mono[i] = sum / fmt.channels;
  }
  if (fmt.rate === 16000) return mono;

  const outN = Math.round((n * 16000) / fmt.rate);
  const out = new Float32Array(outN);
  const step = fmt.rate / 16000;
  for (let i = 0; i < outN; i++) {
    const src = i * step;
    const i0 = Math.floor(src);
    const i1 = Math.min(i0 + 1, n - 1);
    const t = src - i0;
    out[i] = mono[i0] * (1 - t) + mono[i1] * t;
  }
  return out;
}

const loadStart = performance.now();
const asr = put(fs.readFileSync(modelPath));
const vad = put(fs.readFileSync(vadPath));
const err = x.tinyasr_alloc(256);
const models = x.tinyasr_load(asr[0], asr[1], vad[0], vad[1], err, 256);
if (!models) throw new Error("tinyasr_load failed: " + (str(err) || "unknown"));
free(asr);
free(vad);
x.tinyasr_dealloc(err, 256);
const loadMs = Math.round(performance.now() - loadStart);

function transcribe(wav, langs = "fa", beam = 4) {
  const pcm = decodeWav(wav);
  const pcmPtr = x.tinyasr_alloc(pcm.length * 4);
  new Float32Array(x.memory.buffer, pcmPtr, pcm.length).set(pcm);
  const l = cstr(langs);
  const started = performance.now();
  try {
    const file = x.tinyasr_file_new(models, pcmPtr, pcm.length, l[0], beam);
    if (!file) throw new Error("tinyasr_file_new failed");
    const words = [];
    for (let r; (r = x.tinyasr_file_next(file));) {
      words.push(...JSON.parse(str(r)));
    }
    const lang = str(x.tinyasr_file_lang(file));
    x.tinyasr_file_free(file);
    return {
      text: words
        .map((w) => w.text)
        .join(" ")
        .replace(/\s+([,.!?؛:])/g, "$1")
        .trim(),
      words: words.length,
      lang,
      run_ms: Math.round(performance.now() - started),
      audio_ms: Math.round((pcm.length / 16000) * 1000),
    };
  } finally {
    free(l);
    x.tinyasr_dealloc(pcmPtr, pcm.length * 4);
  }
}

if (!serve) {
  const out = transcribe(wavPath, langs, Number(beamArg) || 4);
  console.log(JSON.stringify({ ...out, load_ms: loadMs }));
} else {
  process.stdout.write(JSON.stringify({ ready: true, load_ms: loadMs }) + "\n");
  const rl = readline.createInterface({ input: process.stdin });
  rl.on("line", (line) => {
    if (!line.trim()) return;
    let req;
    try {
      req = JSON.parse(line);
    } catch (e) {
      process.stdout.write(JSON.stringify({ error: "bad json: " + e.message }) + "\n");
      return;
    }
    try {
      const out = transcribe(req.wav, req.langs || "fa", Number(req.beam) || 4);
      process.stdout.write(JSON.stringify(out) + "\n");
    } catch (e) {
      process.stdout.write(JSON.stringify({ error: String(e && e.message || e) }) + "\n");
    }
  });
  rl.on("close", () => process.exit(0));
  // Do not keep the event loop alive just because stdin is a pipe.
  process.stdin.resume();
}

process.on("uncaughtException", (e) => {
  process.stdout.write(JSON.stringify({ error: String(e && e.message || e) }) + "\n");
  process.exit(1);
});
