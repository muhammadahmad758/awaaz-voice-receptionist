# Awaaz — AI Voice Receptionist (Urdu/English)

**Awaaz** (Urdu: آواز — "voice") is a 24/7 AI receptionist for local businesses — salons, clinics, restaurants, and other appointment-based shops — that live on WhatsApp.

Customers in Pakistan overwhelmingly prefer sending a **voice note in Urdu** over typing or filling in a form. Businesses, meanwhile, lose bookings every day because calls go unanswered and WhatsApp messages get a reply hours later — by which time the customer has booked with whoever answered first.

Awaaz answers instantly, in the customer's own language:

1. The customer sends a WhatsApp **voice note** (Urdu, English, or mixed).
2. Awaaz transcribes it and understands the intent — book, ask a price, ask timings, reschedule, cancel.
3. It **replies with a voice note in the same language**, plus a short text confirmation, and completes the booking in conversation.
4. The booking is saved and the business owner gets an **instant WhatsApp alert** with a booking reference.
5. The owner can review every conversation (audio + transcript) in a dashboard.

## Status

🚧 **Phase 1 — in active development.** The intent engine for English / Roman Urdu / Urdu-script messages is built and tested. The transcription risk test (the project's #1 technical risk: Whisper on code-switched Urdu+English speech) is the current step. Full spec: [docs/SPEC.md](docs/SPEC.md).

## Roadmap

- **Phase 1** — Voice-note booking on WhatsApp: voice in → transcript → booking → voice + text confirmation → owner alert.
- **Phase 2** — SaaS shell: multi-business configuration, owner dashboard (bookings + transcripts), business FAQ so answers come only from the business's real data.
- **Phase 3** — Retention: appointment reminders (day before + 2 hours before), no-show tracking, repeat-offender deposit flag.
- **Phase 4** — Real phone calls via a telephony provider.

## Tech

- Python + Flask webhook server on Meta's WhatsApp Cloud API
- faster-whisper for local, free speech-to-text (Urdu supported)
- Rule-based intent engine (this repo) for booking dialogue; LLM free tier for free-form questions, grounded in the business's own data
- edge-tts for Urdu/English voice replies
- SQLite for bookings, sessions and transcripts

## Try the intent engine

```bash
python -m unittest discover -s tests -v
```

```python
from awaaz.intent import classify_intent

classify_intent("kal shaam 6 baje haircut ki appointment chahiye").intent
# 'book'
classify_intent("haircut kitne ka hai?").intent
# 'price'
```

## Run the transcription risk test

```bash
pip install faster-whisper
python scripts/transcribe_test.py path/to/voice_notes/
```

## License

**Proprietary — all rights reserved.** © 2026 Muhammad Ahmad Farooq.

This code is published for evaluation only. It may not be used, copied, modified, distributed, or commercialized without prior written permission — see [LICENSE](LICENSE).

Built by [Muhammad Ahmad Farooq](https://github.com/muhammadahmad758) — BS Artificial Intelligence student, Islamabad, Pakistan.
