import sys, os, time
sys.path.insert(0, '.')
import tinyava_engine as t

t._load()

# Test 1: phonemize
text = "سلام، حال شما چطور است؟"
ph = t.phonemize(text)
print("phonemize result type:", type(ph).__name__)
if ph is not None:
    ids, stress, syms = ph
    print("num symbols:", len(ids))
    print("ids (first 20):", ids[:20])
    print("stress (first 20):", stress[:20])

# Test 2: synthesize short
out = os.path.join('data', 'tinyava_sample.wav')
t0 = time.perf_counter()
path, rate, secs = t.synthesize("سلام", out, voice='mana')
wall = (time.perf_counter()-t0)*1000
print("synth: wall_ms=%d rate=%d" % (wall, rate))

# Test 3: synthesize long
t0 = time.perf_counter()
path2, rate2, secs2 = t.synthesize("سه میلیون و دویست هزار ضربدر دو می‌شود شش میلیون و چهارصد هزار.", out, voice='mana')
wall2 = (time.perf_counter()-t0)*1000
print("synth2: wall_ms=%d" % wall2)