"""Text-to-speech for Awaaz's voice replies, via edge-tts.

edge-tts is imported lazily, inside the function, so the rest of
Awaaz (and the whole test suite) runs on machines without it. If it
is missing, synthesize() raises RuntimeError with a clear install
hint — and app.py treats ANY synthesis failure as non-fatal: the
customer always gets the text reply; voice is the bonus.

edge-tts produces MP3. WhatsApp accepts MP3 audio messages; true
voice-note format (OGG/Opus) needs an ffmpeg conversion step and is
a known Phase 1 refinement, not a blocker.
"""

from __future__ import annotations

import asyncio
import io

# Language -> (preferred voice, fallback voice). Pakistani voices
# first; the fallback keeps English replies working if a regional
# voice is ever unavailable.
VOICES: dict[str, tuple[str, str]] = {
    "ur": ("ur-PK-UzmaNeural", "ur-PK-UzmaNeural"),
    "en": ("en-PK-AsmaNeural", "en-US-AriaNeural"),
}

INSTALL_HINT = (
    "edge-tts is not installed. Install the audio dependencies "
    "with: pip install -r requirements-audio.txt"
)


async def _synthesise_async(text: str, voice: str) -> bytes:
    import edge_tts  # lazy: optional dependency

    buffer = io.BytesIO()
    async for chunk in edge_tts.Communicate(text, voice).stream():
        if chunk["type"] == "audio":
            buffer.write(chunk["data"])
    data = buffer.getvalue()
    if not data:
        raise RuntimeError(f"edge-tts produced no audio for {voice}")
    return data


def synthesize(text: str, lang: str = "en") -> bytes:
    """Speak `text` and return MP3 audio bytes.

    lang is "ur" or "en" (anything else falls back to English).
    Raises RuntimeError with an install hint when edge-tts is not
    installed.
    """
    try:
        import edge_tts  # noqa: F401  (presence check, lazy import)
    except ImportError:
        raise RuntimeError(INSTALL_HINT) from None
    primary, fallback = VOICES.get(lang, VOICES["en"])
    try:
        return asyncio.run(_synthesise_async(text, primary))
    except Exception:
        if fallback == primary:
            raise
        return asyncio.run(_synthesise_async(text, fallback))
