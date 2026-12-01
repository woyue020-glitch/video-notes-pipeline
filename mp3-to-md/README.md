# mp3-to-md — the shared transcription stage

This is the one stage every platform shares, and it is source-agnostic:
any MP3 (or any ffmpeg-decodable file — MP4, MKV, …) goes in, a transcript
comes out. The per-platform fetchers in `../fetchers/` only produce MP3s;
this stage never changes by source.

## Setup

```bash
pip install -r requirements.txt
# Download a CTranslate2 Whisper model (NOT in this repo — it is ~500 MB):
#   e.g. faster-whisper's "small" model, as a local directory containing
#   model.bin, config.json and tokenizer.json.
```

ffmpeg must be installed (`--ffmpeg` or `ffmpeg` on PATH).

## Usage

```bash
python3 transcribe_chunks.py \
  --input <audio-or-video-file> \
  --model <local-model-dir> \
  --output-dir <empty-dir> \
  --language zh \
  --chunk-seconds 60
```

- `--language zh` — use Chinese mode even for Cantonese audio.
  `--language yue` is broken in faster-whisper small (zero segments).
- `--output-dir` must be **empty** (a stray file inside it fails the run);
  keep logs outside it.
- The run is resumable: each 60 s chunk is checkpointed atomically, and a
  `complete.json` receipt is written at the end. Re-running with the same
  output dir reuses finished chunks.
- Output: `transcript.txt` (`[start - end] text` lines), one
  `chunk-<start>.json` receipt per chunk, and `complete.json`.

## Notes

- Transcription is single-threaded by design (`cpu_threads=1`,
  sequential chunk stitching). Parallelise at the episode/file level
  (multiple processes), never inside one transcription.
- The script decodes its input with ffmpeg
  (`-i <source> -vn -ac 1 -ar 16000 -f s16le pipe:1`), so it accepts any
  ffmpeg-supported file — the MP3 step can be skipped for video sources
  (kanpp.tv episodes are transcribed straight from MP4).
- Cleaning the transcript into a Markdown note (fix homophones, add
  punctuation, drop filler, preserve content, `## mm:ss–mm:ss` sections)
  is a separate, human/LLM step — see `../docs/`.
