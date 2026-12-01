# Awaaz — AI Voice Receptionist (Urdu/English) · Spec v1

Working name: **Awaaz** (Urdu: آواز — "voice"). Picked by Boss, 2026-12-02.
Purpose: (1) Alignerr "Project Creation" application project, (2) sellable SaaS in the $2,000/month plan, (3) portfolio flagship.

## The problem (researched, 2026-12-02)
Local businesses in Pakistan run on WhatsApp and phone calls. Customers message or call early, late, or while staff are busy; replies come hours later — and the customer has already booked with whoever answered first. Complaint data ranks "leads and customer messages lost or answered too late" as the #2 small-business pain (71/100). Pakistani salon/clinic owners report the same: unanswered calls and slow WhatsApp replies are where revenue leaks. Customers overwhelmingly prefer sending a **voice note in Urdu** over typing or filling a form.

## The product
A 24/7 AI receptionist that lives on the business's WhatsApp number:
1. Customer sends a **voice note** (Urdu, English, or mixed) — "Assalam o alaikum, kal shaam 6 baje haircut ki appointment chahiye."
2. Awaaz transcribes it, understands the intent (book / ask price / ask timing / reschedule / cancel).
3. It **replies with a voice note in the same language** + a short text confirmation, and completes the booking in conversation.
4. Booking is saved; the **owner gets an instant WhatsApp alert**; the customer gets a confirmation with a booking reference.
5. Owner dashboard: today's bookings, full conversation transcripts (audio + text), no-show history.

## Why WhatsApp-first (honest engineering call)
Real phone calls need a telephony provider (Twilio-type), per-minute costs, and Pakistani number support is poor — that breaks the $0 rule and adds weeks. WhatsApp voice notes are how Pakistan actually talks to businesses, ride on the Meta API Boss's booking bot already uses, and cost nothing to prototype. **Phone calls = Phase 4**, once revenue exists.

## Architecture (reuses the booking-bot engine)
- **Server:** Flask webhook (from the WhatsApp booking bot) + SQLite. Multi-tenant: every business is a row + config (name, services, prices, hours, language), same pattern as the bot's business.json.
- **Audio in:** Meta media download → **faster-whisper** (local, free; Whisper supports Urdu) → transcript.
- **Brain:** booking dialogue engine (from the bot's flow.py) for structured steps; **Gemini free tier** for free-form questions (prices, services, timings) answered from the business's own config/FAQ — never invented facts.
- **Audio out:** **edge-tts** (free; has ur-PK voices) → OGG/Opus voice note via the WhatsApp API, always paired with a text reply (voice can fail; text is the guarantee).
- **Sessions:** same 30-minute expiry + signature verification + masked-phone logging as the bot.

## Data model
businesses · services · bookings (incl. transcript_id) · conversations · messages (audio_path, transcript, intent) · customers (no-show count)

## Build order
- **Phase 1 — Voice booking demo (the Alignerr core):** voice note in → transcript → booking completed → voice + text confirmation → owner alert. One demo business (a salon preset). Tests for transcription handling, intent routing, and the full flow with sample audio.
- **Phase 2 — SaaS shell:** multi-business config, owner dashboard (bookings + transcripts), business FAQ so the AI answers prices/timings from real data.
- **Phase 3 — Retention features:** appointment reminders (day before + 2h before), no-show tracking, repeat-offender deposit flag.
- **Phase 4 — Real phone calls:** telephony provider, live call audio streaming. Only with revenue or a paying pilot.

## Honest risks (test early, in Phase 1)
- **Code-switching:** real customers mix Urdu + English + Roman Urdu in one sentence. Whisper's Urdu transcription of mixed speech is the #1 technical risk — Phase 1 starts by testing 10 real-style sample voice notes before building anything else.
- **TTS quality:** edge-tts Urdu voices are understandable, not beautiful. Acceptable for confirmations; long answers stay text-first.
- **Latency:** transcribe → think → speak must stay under ~10 seconds or the chat feels dead. Keep replies short.
- **Meta rules:** voice notes are user-initiated replies inside the 24h window — fine. Marketing-style outbound voice is NOT in scope.

## Costs
$0 to build and demo: local Whisper, edge-tts, Gemini free tier, Render free tier hosting (same route as the bot). Paid costs appear only with real clients (Meta conversation fees on the client's own account).

## Selling shape (later, per the money plan)
Setup fee + monthly per business; BGK is the natural pilot (Boss already runs their Instagram). Awaaz is the premium tier above the text booking bot: bot = types, Awaaz = talks.

## Alignerr notes
Repo: new public GitHub repo (e.g. `awaaz-voice-receptionist`) — Boss creates it (account-owner step) when ready to apply. Application text in the Alignerr pack gets updated to lead with Awaaz once the repo exists; until then the bot/Focus Timer remain the fallback projects.
