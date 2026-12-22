#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Speaker diarization with sherpa-onnx (pyannote segmentation + CAM++ embedding).

Usage: python3 diarize.py <audio> <out.json> [--num-speakers N]

Writes JSON:
  {"num_speakers": 2,
   "durations": {"A": 791.3, "B": 343.5},
   "segments": [{"start": 0.0, "end": 63.1, "speaker": 0, "label": "A"}, ...]}

Labels: speakers sorted by total speaking time (longest = "A", then "B", ...).
Models: $DIARIZATION_DIR (default /data/home/diarization) containing
  sherpa-onnx-pyannote-segmentation-3-0/model.onnx and campplus.onnx.
Exit code 3 when models/modules are unavailable (caller should skip).
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import wave

DIAR_DIR = os.environ.get("DIARIZATION_DIR", "/data/home/diarization")
SEG_MODEL = os.path.join(DIAR_DIR, "sherpa-onnx-pyannote-segmentation-3-0", "model.onnx")
EMB_MODEL = os.path.join(DIAR_DIR, "campplus.onnx")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("audio")
    ap.add_argument("out")
    ap.add_argument("--num-speakers", type=int, default=0,
                    help="expected speaker count (0 = auto by threshold)")
    args = ap.parse_args()

    if not (os.path.exists(SEG_MODEL) and os.path.exists(EMB_MODEL)):
        print(f"diarize: models not found in {DIAR_DIR}; skipped", file=sys.stderr)
        return 3
    try:
        import numpy as np
        import sherpa_onnx
    except ImportError as e:
        print(f"diarize: missing module ({e}); skipped", file=sys.stderr)
        return 3

    fd, wav = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    try:
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", args.audio,
                        "-ac", "1", "-ar", "16000", wav], check=True)
        w = wave.open(wav, "rb")
        raw = w.readframes(w.getnframes())
        sr = w.getframerate()
        w.close()
    finally:
        try:
            os.unlink(wav)
        except OSError:
            pass
    if sr != 16000:
        print(f"diarize: unexpected wav rate {sr}", file=sys.stderr)
        return 1
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0

    if args.num_speakers and args.num_speakers > 0:
        clustering = sherpa_onnx.FastClusteringConfig(num_clusters=args.num_speakers, threshold=0.5)
    else:
        clustering = sherpa_onnx.FastClusteringConfig(num_clusters=-1, threshold=0.7)

    cfg = sherpa_onnx.OfflineSpeakerDiarizationConfig(
        segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
            pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(model=SEG_MODEL),
            num_threads=2),
        embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=EMB_MODEL, num_threads=2),
        clustering=clustering,
        min_duration_on=0.3,
        min_duration_off=0.5,
    )
    sd = sherpa_onnx.OfflineSpeakerDiarization(cfg)
    res = sd.process(samples).sort_by_start_time()
    segs = [{"start": round(float(s.start), 2), "end": round(float(s.end), 2), "speaker": int(s.speaker)}
            for s in res]
    dur = {}
    for s in segs:
        dur[s["speaker"]] = dur.get(s["speaker"], 0.0) + (s["end"] - s["start"])
    order = sorted(dur, key=lambda k: -dur[k])
    labels = {k: chr(65 + i) for i, k in enumerate(order)}   # longest speaker -> A
    for s in segs:
        s["label"] = labels[s["speaker"]]
    out = {
        "num_speakers": len(dur),
        "durations": {labels[k]: round(dur[k], 1) for k in order},
        "num_clusters_requested": args.num_speakers,
        "audio_bytes": os.path.getsize(args.audio),
        "segments": segs,
    }
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False)
    print(f"diarize: {len(segs)} segments, {len(dur)} speakers {out['durations']}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
