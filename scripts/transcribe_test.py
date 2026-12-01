"""Phase 1, step 1: the transcription risk test.

Awaaz's biggest technical risk is speech-to-text on real customer speech:
Urdu + English + Roman Urdu mixed in one sentence. Before building anything
else, record ~10 realistic voice notes (booking requests, price questions,
cancellations — the way customers actually talk) and run them through this
script to see what Whisper actually understands.

Usage:
    pip install faster-whisper
    python scripts/transcribe_test.py path/to/voice_notes_folder

Each audio file in the folder is transcribed with the multilingual Whisper
'small' model and printed next to the filename, so accuracy can be judged
by eye against what was actually said. Urdu script output is expected —
the intent engine (awaaz/intent.py) handles Urdu script, Roman Urdu and
English.
"""

from __future__ import annotations

import sys
from pathlib import Path

AUDIO_EXTS = {".ogg", ".opus", ".mp3", ".m4a", ".wav", ".webm"}


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    folder = Path(sys.argv[1])
    if not folder.is_dir():
        print(f"Not a folder: {folder}")
        return 2
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        print("faster-whisper is not installed. Run: pip install faster-whisper")
        return 1

    files = sorted(p for p in folder.iterdir() if p.suffix.lower() in AUDIO_EXTS)
    if not files:
        print(f"No audio files found in {folder}")
        return 1

    print("Loading Whisper 'small' model (first run downloads it)...")
    model = WhisperModel("small", device="cpu", compute_type="int8")
    for f in files:
        segments, info = model.transcribe(str(f), beam_size=5)
        text = " ".join(s.text for s in segments).strip()
        print(f"\n[{f.name}] detected language: {info.language} "
              f"(probability {info.language_probability:.2f})")
        print(f"  transcript: {text}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
