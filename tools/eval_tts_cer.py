"""Measure Persian TTS quality with CER: synthesize, listen back, compare.

    python tools/eval_tts_cer.py                 # 20 sentences, current voice
    python tools/eval_tts_cer.py --engine piper  # force local Piper
    python tools/eval_tts_cer.py --limit 5 --json out.json
    python tools/eval_tts_cer.py --no-transcribe # synthesis speed only

Inspired by Ava-Voice: a TTS choice should be judged by an objective number
(re-read the audio with the local ASR and compute character error rate), not
by how it feels on one sentence.
"""

import argparse
import json
import os
import statistics
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import cer_eval  # noqa: E402
import config_store  # noqa: E402
import stt  # noqa: E402
import tts  # noqa: E402


def _cfg_for(engine):
    cfg = json.loads(json.dumps(config_store.load_config()))
    stages = cfg.setdefault("stages", {})
    if engine and engine != "keep":
        stages["speak"] = engine
    # Always listen back locally: an API STT would add its own errors and
    # make engine comparisons unfair.
    stages["listen"] = "local"
    return cfg


def run(engine="keep", limit=None, transcribe=True, out_dir=None):
    cfg = _cfg_for(engine)
    env = config_store.load_env()
    sentences = cer_eval.SENTENCES[: limit or len(cer_eval.SENTENCES)]
    workdir = out_dir or tempfile.mkdtemp(prefix="tts_cer_")
    os.makedirs(workdir, exist_ok=True)

    rows = []
    for index, sentence in enumerate(sentences):
        wav = os.path.join(workdir, "cer_%02d.wav" % index)
        row = {"index": index, "reference": sentence, "wav": wav}
        started = time.perf_counter()
        try:
            _, row["engine"], _ = tts.synthesize(sentence, cfg, env, wav)
            row["synth_ms"] = int((time.perf_counter() - started) * 1000)
        except Exception as e:
            row["error"] = str(e)[:200]
            rows.append(row)
            print("[%02d] SYNTH FAILED: %s" % (index + 1, row["error"]))
            continue
        if transcribe:
            heard_started = time.perf_counter()
            try:
                heard, stt_engine, _ = stt.transcribe(wav, cfg, env)
                row["heard"] = heard
                row["asr_engine"] = stt_engine
                row["asr_ms"] = int((time.perf_counter() - heard_started) * 1000)
                row["cer"] = cer_eval.cer(sentence, heard)
            except Exception as e:
                row["asr_error"] = str(e)[:200]
        rows.append(row)
        if row.get("cer") is not None:
            print(
                "[%02d] CER %.3f | %5dms synth | %5dms asr | %s"
                % (
                    index + 1,
                    row["cer"],
                    row["synth_ms"],
                    row["asr_ms"],
                    (row.get("heard") or "")[:70],
                )
            )
        else:
            print("[%02d] %5dms synth | (no transcript)" % (index + 1, row["synth_ms"]))

    summary = cer_eval.summarize(rows)
    print("-" * 70)
    if summary["count"]:
        print(
            "sentences=%d  mean CER=%.3f  median CER=%.3f  mean synth=%sms"
            % (
                summary["count"],
                summary["mean_cer"],
                summary["median_cer"],
                summary["mean_synth_ms"],
            )
        )
        print("worst: %s" % summary["worst"])
    else:
        print("no CER rows (synthesis or ASR failed)")
    return {"engine": engine, "rows": rows, "summary": summary}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Persian TTS CER evaluation")
    parser.add_argument(
        "--engine",
        default="keep",
        choices=["keep", "piper", "api", "auto", "local"],
        help="override stages.speak for this run",
    )
    parser.add_argument("--limit", type=int, default=None, help="first N sentences")
    parser.add_argument(
        "--no-transcribe",
        action="store_true",
        help="skip the listen-back step (synthesis speed only)",
    )
    parser.add_argument("--json", default=None, help="write full results here")
    parser.add_argument("--out-dir", default=None, help="keep wav files here")
    args = parser.parse_args(argv)

    result = run(
        engine=args.engine,
        limit=args.limit,
        transcribe=not args.no_transcribe,
        out_dir=args.out_dir,
    )
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        print("wrote %s" % args.json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
