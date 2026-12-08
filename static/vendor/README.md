# Vendor: libfvad (WebRTC VAD)

`libfvad.wasm` is the WebAssembly build of [libfvad](https://github.com/dpirch/libfvad),
packaged by [`@ozymandiasthegreat/vad`](https://github.com/OzymandiasTheGreat/libfvad-wasm)
version 2.0.7 (`dist/libfvad.wasm`, 15,331 bytes).

- License: MIT — see `libfvad.LICENSE.txt`; authors in `libfvad.AUTHORS.txt`.
- Why vendored: call mode must keep working offline, with no npm install at
  runtime and no CDN request. `static/vad-acoustic.js` loads this file with
  `fetch` + `WebAssembly.instantiate` (not `instantiateStreaming`, so the
  server's Content-Type does not matter).
- To update: `npm pack @ozymandiasthegreat/vad@<version>`, take
  `package/dist/libfvad.wasm` and `package/LICENSE`, then run
  `node --test "tests/*.test.cjs"` (the wasm integration test loads this file).
