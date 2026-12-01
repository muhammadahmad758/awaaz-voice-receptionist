"""Rule-based intent classification for Awaaz.

Customers write/speak in English, Roman Urdu, Urdu script, or a mix of all
three — often in a single sentence. This module classifies the intent of a
message (transcribed from a WhatsApp voice note, or typed) using weighted
keyword patterns per language style. It is deliberately simple and fully
testable: the booking engine routes on these intents, and a future ML/LLM
layer can replace the internals without changing the interface.

Intents: greeting, book, price, timing, reschedule, cancel, human, unknown.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Each pattern is a regex matched against the normalised message.
# Patterns are grouped by intent; more specific intents are checked in an
# order that resolves overlaps (cancel/reschedule before book, etc.).
_PATTERNS: dict[str, list[str]] = {
    "cancel": [
        r"\bcancel\b", r"\b cancil\b", r"cancel kar", r"mansookh", r"منسوخ",
        r"nahi ana", r"nahi aana", r"nahin ana", r"rehne do", r"رہنے دو",
    ],
    "reschedule": [
        r"\breschedule\b", r"\bchange\b.*\b(time|date|booking|appointment)\b",
        r"tabdeel", r"تبدیل", r"dusre din", r"dosray din", r"aage kar",
        r"peeche kar", r"time change",
    ],
    "price": [
        r"\bprice\b", r"\brate\b", r"\bcharges\b", r"\bcost\b", r"kitne ka",
        r"kitnay ka", r"kitne paise", r"fees kya", r"قیمت", r"کتنے کا",
        r"charges kya", r"price kya",
    ],
    "timing": [
        r"\btiming", r"\bhours\b", r"\bopen\b", r"\bclose\b", r"kab khul",
        r"kab band", r"kis time", r"وقت", r"کھلتا", r"بند",
    ],
    "book": [
        r"\bbook", r"\bappointment\b", r"اپائنٹمنٹ", r"booking kar",
        r"book kar", r"appointment chahiye", r"اپوائنٹمنٹ چاہیے",
        r"chahiye", r"چاہیے", r"\bslot\b", r"number lag",
    ],
    "human": [
        r"\bhuman\b", r"\bowner\b", r"\bmanager\b", r"banday se bat",
        r"insaan se", r"call kar", r"بات کرنی ہے",
    ],
    "greeting": [
        r"^\s*(hi|hello|hey|salam|assalam|aoa|السلام علیکم|سلام)\b",
    ],
}

# Priority order: the first intent with a match wins, except that a pure
# greeting only wins when nothing else matched.
_PRIORITY = ["cancel", "reschedule", "price", "timing", "human", "book"]


@dataclass
class IntentResult:
    intent: str
    matched: list[str] = field(default_factory=list)


def _normalise(text: str) -> str:
    text = text.strip().lower()
    text = re.sub(r"\s+", " ", text)
    return text


def classify_intent(text: str) -> IntentResult:
    """Classify a customer message into one booking intent."""
    if not text or not text.strip():
        return IntentResult("unknown")
    norm = _normalise(text)
    for intent in _PRIORITY:
        hits = [p for p in _PATTERNS[intent] if re.search(p, norm)]
        if hits:
            return IntentResult(intent, hits)
    for p in _PATTERNS["greeting"]:
        if re.search(p, norm):
            return IntentResult("greeting", [p])
    return IntentResult("unknown")
