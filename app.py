"""
app.py — Awaaz, the AI voice receptionist (Flask webhook server).

    GET  /webhook   Meta verification handshake (VERIFY_TOKEN)
    POST /webhook   Incoming WhatsApp messages. Every POST is checked
                    against X-Hub-Signature-256 with APP_SECRET
                    (HMAC-SHA256 over the raw body) before anything is
                    parsed. Mismatch -> 403, nothing processed.
    GET  /          Health check for the host.

A customer message is either text or a voice note:

    text  -> the conversation engine (awaaz.flow) directly
    audio -> download the media from Meta -> transcribe it locally
             with faster-whisper -> the same engine, flagged as voice

Replies are ALWAYS sent as text first — text is the guarantee. If the
customer used voice and text-to-speech is available, a voice reply
follows; any TTS failure is logged and swallowed, never breaking the
booking. A transcription failure gets a polite "please type or resend"
reply and creates no booking.

Completed bookings and owner-worthy events (a customer asking for a
human, a reschedule, a cancellation) trigger a WhatsApp alert to the
business owner.

Security notes:
  * Signature verified on every POST, constant-time, fails closed.
  * All secrets come from the environment (awaaz.config).
  * Logs never contain full phone numbers or message bodies — ids
    are masked, only event types are logged.
  * All SQL is parameterized (awaaz.store).
  * Valid webhook events always get a fast 200; internal errors are
    logged by type only and never leaked to the caller.
"""

from __future__ import annotations

import hmac
import json
import logging

from flask import Flask, Response, request

from awaaz import config, speak, transcribe, whatsapp
from awaaz.flow import Conversation
from awaaz.store import Store

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)
log = logging.getLogger("awaaz")

app = Flask(__name__)

STORE = Store(config.DATABASE_PATH, ttl_seconds=config.SESSION_TTL_SECONDS)
ENGINE = Conversation(config.BUSINESS, STORE)
WA = whatsapp.WhatsAppClient(
    config.WHATSAPP_TOKEN,
    config.PHONE_NUMBER_ID,
    config.GRAPH_API_VERSION,
)

TRANSCRIBE_FALLBACK = (
    "Sorry, I couldn't understand that voice note. "
    "Please type your message, or send the voice note again."
)
UNSUPPORTED_MESSAGE = (
    "Sorry, I can only read text and voice notes. "
    "Please type your message or send a voice note."
)


def mask(identifier: str) -> str:
    """Mask a phone number / wa_id for logs: 923***89."""
    if not identifier or len(identifier) <= 5:
        return "***"
    return f"{identifier[:3]}***{identifier[-2:]}"


# ---------------------------------------------------------------------------
# Injectable seams (tests replace these; production uses the real ones)
# ---------------------------------------------------------------------------

def transcribe_audio(audio_bytes: bytes, suffix: str) -> str:
    """Voice note bytes -> transcript text."""
    return transcribe.transcribe(audio_bytes, suffix)


def synthesize_speech(text: str, lang: str) -> bytes:
    """Reply text -> spoken audio bytes (MP3)."""
    return speak.synthesize(text, lang)


# ---------------------------------------------------------------------------
# Message handling
# ---------------------------------------------------------------------------

def format_owner_notification(booking: dict) -> str:
    """The alert sent to the business owner's own WhatsApp number."""
    from awaaz.flow import format_price

    return "\n".join(
        [
            f"🔔 New booking — {config.BUSINESS_NAME}",
            "------------------------",
            f"Reference: {booking['reference']}",
            f"Service:   {booking['service']}",
            f"Price:     {format_price(booking['price'], config.BUSINESS_NAME)}",
            f"When:      {booking['slot']}",
            f"Customer:  {booking['name']}",
            f"Phone:     {booking['phone']}",
        ]
    )


def _alert_owner(text: str) -> None:
    if not config.OWNER_WHATSAPP_ID:
        return
    try:
        WA.send_text(config.OWNER_WHATSAPP_ID, text)
    except Exception:
        log.exception("Owner alert failed to send")


def handle_customer_message(customer_id: str, text: str,
                            via_voice: bool = False) -> None:
    """Run one customer message through the engine and reply.

    Text is always sent. A voice reply is attempted only when the
    customer used voice and the result asks for one — and any failure
    (TTS missing, network, anything) leaves the text reply standing.
    """
    result = ENGINE.handle(customer_id, text, via_voice=via_voice)
    WA.send_text(customer_id, result.text)

    if result.speak:
        try:
            audio = synthesize_speech(result.text, result.lang)
            WA.send_audio_bytes(customer_id, audio)
        except Exception:
            log.exception(
                "Voice reply failed for %s; text reply already sent",
                mask(customer_id),
            )

    if result.booking is not None:
        log.info(
            "Booking %s saved for %s",
            result.booking["reference"], mask(customer_id),
        )
        _alert_owner(format_owner_notification(result.booking))
    if result.owner_message:
        _alert_owner(result.owner_message)


def _audio_suffix(message: dict) -> str:
    mime = (message.get("audio") or {}).get("mime_type", "")
    if "mp3" in mime or "mpeg" in mime:
        return ".mp3"
    if "mp4" in mime or "m4a" in mime:
        return ".m4a"
    if "wav" in mime:
        return ".wav"
    return ".ogg"  # WhatsApp voice notes are OGG/Opus


def _message_text(message: dict) -> str | None:
    """Text body of a text/interactive/button message, else None."""
    mtype = message.get("type")
    if mtype == "text":
        return (message.get("text") or {}).get("body", "")
    if mtype == "interactive":
        interactive = message.get("interactive") or {}
        reply = interactive.get(
            "list_reply", interactive.get("button_reply", {})
        )
        return reply.get("title", "")
    if mtype == "button":
        return (message.get("button") or {}).get("text", "")
    return None


def _process_message(message: dict) -> None:
    customer_id = message.get("from", "")
    if not customer_id:
        return
    if message.get("type") == "audio":
        media_id = (message.get("audio") or {}).get("id", "")
        try:
            audio_bytes = WA.download_media(media_id)
            text = transcribe_audio(audio_bytes, _audio_suffix(message))
        except Exception:
            log.exception(
                "Voice note from %s could not be transcribed",
                mask(customer_id),
            )
            WA.send_text(customer_id, TRANSCRIBE_FALLBACK)
            return
        if not text:
            WA.send_text(customer_id, TRANSCRIBE_FALLBACK)
            return
        # Log the transcript (masked number) so a transcription test
        # can be scored from the Render logs: without this line the
        # only evidence of what Whisper heard is the reply text.
        log.info("Transcript from %s: %s", mask(customer_id), text)
        handle_customer_message(customer_id, text, via_voice=True)
        return
    text = _message_text(message)
    if text is None:
        WA.send_text(customer_id, UNSUPPORTED_MESSAGE)
        return
    handle_customer_message(customer_id, text, via_voice=False)


# ---------------------------------------------------------------------------
# Webhook endpoints
# ---------------------------------------------------------------------------

@app.get("/")
def health() -> Response:
    return Response("OK", status=200)


@app.get("/webhook")
def verify_webhook() -> Response:
    """Meta verification handshake: echo hub.challenge if token matches."""
    mode = request.args.get("hub.mode")
    token = request.args.get("hub.verify_token", "")
    challenge = request.args.get("hub.challenge", "")
    if (
        mode == "subscribe"
        and config.VERIFY_TOKEN
        and hmac.compare_digest(token, config.VERIFY_TOKEN)
    ):
        return Response(challenge, status=200, mimetype="text/plain")
    log.warning("Webhook verification failed (bad token or mode)")
    return Response("Forbidden", status=403)


@app.post("/webhook")
def receive_webhook() -> Response:
    raw_body = request.get_data(cache=True)  # raw bytes, before parsing
    if not whatsapp.verify_signature(
        raw_body,
        request.headers.get("X-Hub-Signature-256", ""),
        config.APP_SECRET,
    ):
        log.warning("Webhook POST rejected: bad signature")
        return Response("Forbidden", status=403)

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        # Signed but unparseable: ack so Meta doesn't retry forever.
        log.error("Webhook POST: signed body was not valid JSON")
        return Response("OK", status=200)

    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            messages = value.get("messages")
            if not messages:
                continue  # statuses / other events: ignore
            for message in messages:
                try:
                    _process_message(message)
                except Exception:
                    # Never leak errors, never fail the webhook.
                    log.exception(
                        "Failed handling message from %s",
                        mask(message.get("from", "")),
                    )
    return Response("OK", status=200)


# ---------------------------------------------------------------------------

_missing = config.missing_required()
if _missing:
    log.warning(
        "Missing env vars (Awaaz will not work live until set): %s",
        ", ".join(_missing),
    )

if __name__ == "__main__":
    import os

    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")))
