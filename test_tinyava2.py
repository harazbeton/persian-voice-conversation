import sys, os, time
sys.path.insert(0, '.')
import tinyava_engine as t

t._load()

# 1) phonemize a sample
text = "سلام، حال شما چطور است؟"
ph = t.phonemize(text)
print("phonemize result type:", type(ph).__name__)
if ph is not None:
    ids, stress, syms = ph
    print("num symbols:", len(ids))
    print("ids (first 20):", ids[:20])
    print("stress (first 20):", stress[:20])

# 2) synthesize
out = os.path.join('data', 'tinyava_sample.wav')
t0 = time.perf_counter()
path, rate, secs = t.synthesize('سلام', out, voice='mana')
wall = (time.perf_counter()-t0)*1000
with wave.open(path) as f:
    nframes = f.getnframes()
    rate_w = f.getframerate()
    dur = nframes / rate_w
print("synth: wall_ms=%d dur=%.2f rate=%d" % (wall, dur, rate_w))
print("wav frames:", nframes, "rate:", rate_w)

# 3) synthesize a longer sentence
t0 = time.perf_counter()
path2, rate2, secs2 = t.synthesize("سه میلیون و دویست هزار ضربدر دو می‌شود شش میلیون و چهارصد هزار.", out, voice='mana')
wall2 = (time.perf_counter()-t0)*1000
with wave.open(path2) as f:
    dur2 = f.getnframes() / f.getframerate()
print("synth2: wall_ms=%d dur=%.2f" % (wall2, dur2))