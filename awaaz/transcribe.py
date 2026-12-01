"""Speech-to-text for customer voice notes, via faster-whisper.

faster-whisper is imported lazily, inside the function, so the rest
of Awaaz (and the whole test suite) runs on machines without it. If
it is missing, transcribe() raises RuntimeError with a clear install
hint instead of an ImportError traceback.

The Whisper model is loaded once and cached — loading takes seconds
and must not happen per message.
"""

from __future__ import annotations

import os
import tempfile

from . import config

_MODEL = None  # cached faster-whisper model, loaded on first use

INSTALL_HINT = (
    "faster-whisper is not installed. Install the audio dependencies "
    "with: pip install -r requirements-audio.txt"
)


def _load_model():
    global _MODEL
    if _MODEL is None:
        try:
            from faster_whisper import WhisperModel
        except ImportError:
            raise RuntimeError(INSTALL_HINT) from None
        _MODEL = WhisperModel(
            config.WHISPER_MODEL, device="cpu", compute_type="int8"
        )
    return _MODEL


def transcribe(audio_bytes: bytes, suffix: str = ".ogg") -> str:
    """Transcribe voice-note bytes to text (Urdu/English auto-detected).

    Raises RuntimeError with an install hint when faster-whisper is
    not installed.
    """
    model = _load_model()
    fd, path = tempfile.mkstemp(suffix=suffix)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(audio_bytes)
        segments, _info = model.transcribe(path, beam_size=5)
        return " ".join(seg.text for seg in segments).strip()
    finally:
        os.unlink(path)
