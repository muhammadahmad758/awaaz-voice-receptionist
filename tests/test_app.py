"""Tests for the Awaaz webhook app (app.py), with NO real Meta
account and NO real audio stack:

* the WhatsApp client's send/download methods are replaced with
  recording fakes,
* app.transcribe_audio / app.synthesize_speech are replaced with
  fakes (faster-whisper and edge-tts are never imported),
* the database is a fresh temp SQLite file per test,
* webhook POSTs are signed with the test APP_SECRET exactly the
  way Meta signs them.

Run from the project root:
    .venv/bin/python -m unittest discover -s tests
"""

import hashlib
import hmac
import json
import os
import tempfile
import unittest
from unittest import mock

# --- environment must be set BEFORE importing config/app --------------
_TEST_DIR = tempfile.mkdtemp(prefix="awaaz_test_")
os.environ.update(
    {
        "WHATSAPP_TOKEN": "test-token",
        "PHONE_NUMBER_ID": "1234567890",
        "VERIFY_TOKEN": "test-verify-token",
        "APP_SECRET": "test-app-secret",
        "OWNER_WHATSAPP_ID": "923219876543",
        "DATABASE_PATH": os.path.join(_TEST_DIR, "test.db"),
    }
)

import app as awaaz_app  # noqa: E402
from awaaz import config  # noqa: E402
from awaaz.flow import Conversation  # noqa: E402
from awaaz.store import Store  # noqa: E402

CUSTOMER = "923001112233"
OWNER = "923219876543"


def sign(body: bytes) -> str:
    return "sha256=" + hmac.new(
        config.APP_SECRET.encode(), body, hashlib.sha256
    ).hexdigest()


def webhook_payload(message: dict) -> dict:
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "WABA123",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {"phone_number_id": "1234567890"},
                            "messages": [message],
                        },
                    }
                ],
            }
        ],
    }


def text_message(wa_id: str, body: str) -> dict:
    return {
        "from": wa_id,
        "id": "wamid.incoming",
        "timestamp": "1700000000",
        "type": "text",
        "text": {"body": body},
    }


def audio_message(wa_id: str, media_id: str = "media-123") -> dict:
    return {
        "from": wa_id,
        "id": "wamid.incoming",
        "timestamp": "1700000000",
        "type": "audio",
        "audio": {"id": media_id, "mime_type": "audio/ogg; codecs=opus"},
    }


class AppTests(unittest.TestCase):
    def setUp(self):
        # Fresh DB + engine per test so references are deterministic.
        fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.unlink(self.db_path)
        self.addCleanup(
            lambda: os.path.exists(self.db_path)
            and os.unlink(self.db_path)
        )
        awaaz_app.STORE = Store(self.db_path)
        awaaz_app.ENGINE = Conversation(config.BUSINESS, awaaz_app.STORE)

        self.sent_texts: list[tuple[str, str]] = []   # (to, body)
        self.sent_audio: list[tuple[str, bytes]] = []  # (to, bytes)
        self.downloads: list[str] = []
        patchers = [
            mock.patch.object(
                awaaz_app.WA, "send_text",
                side_effect=lambda to, body: self.sent_texts.append(
                    (to, body)),
            ),
            mock.patch.object(
                awaaz_app.WA, "send_audio_bytes",
                side_effect=lambda to, data, **kw:
                self.sent_audio.append((to, data)),
            ),
            mock.patch.object(
                awaaz_app.WA, "download_media",
                side_effect=self._fake_download,
            ),
        ]
        for p in patchers:
            p.start()
            self.addCleanup(p.stop)
        self.client = awaaz_app.app.test_client()

    def _fake_download(self, media_id: str) -> bytes:
        self.downloads.append(media_id)
        return b"fake-voice-note-bytes"

    # -- helpers ---------------------------------------------------------

    def post(self, message: dict):
        body = json.dumps(webhook_payload(message)).encode()
        return self.client.post(
            "/webhook",
            data=body,
            content_type="application/json",
            headers={"X-Hub-Signature-256": sign(body)},
        )

    def texts_to(self, wa_id: str) -> list[str]:
        return [body for to, body in self.sent_texts if to == wa_id]

    def bookings(self):
        return awaaz_app.STORE.all_bookings()

    # -- webhook verification & signature ---------------------------------

    def test_get_verify_with_correct_token_returns_challenge(self):
        resp = self.client.get(
            "/webhook",
            query_string={
                "hub.mode": "subscribe",
                "hub.verify_token": "test-verify-token",
                "hub.challenge": "challenge-42",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_data(as_text=True), "challenge-42")

    def test_get_verify_with_wrong_token_is_403(self):
        resp = self.client.get(
            "/webhook",
            query_string={
                "hub.mode": "subscribe",
                "hub.verify_token": "wrong",
                "hub.challenge": "challenge-42",
            },
        )
        self.assertEqual(resp.status_code, 403)

    def test_post_with_bad_signature_is_403_and_processes_nothing(self):
        body = json.dumps(
            webhook_payload(text_message(CUSTOMER, "hi"))
        ).encode()
        resp = self.client.post(
            "/webhook",
            data=body,
            content_type="application/json",
            headers={"X-Hub-Signature-256": "sha256=deadbeef"},
        )
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(self.sent_texts, [])
        self.assertEqual(self.bookings(), [])

    # -- full TEXT booking ----------------------------------------------------

    def test_full_text_booking_and_owner_alert(self):
        self.post(text_message(
            CUSTOMER, "Assalam o alaikum, I want to book an appointment"))
        self.post(text_message(CUSTOMER, "2"))   # Beard Grooming
        self.post(text_message(CUSTOMER, "1"))   # first slot
        self.post(text_message(CUSTOMER, "Ahmed Raza"))
        resp = self.post(text_message(CUSTOMER, "0312 3456789"))
        self.assertEqual(resp.status_code, 200)

        confirmations = [
            t for t in self.texts_to(CUSTOMER)
            if "Booking Confirmed" in t
        ]
        self.assertEqual(len(confirmations), 1)
        self.assertIn("AWZ-1001", confirmations[0])
        self.assertIn("Beard Grooming", confirmations[0])
        # Text conversation: no voice replies attempted.
        self.assertEqual(self.sent_audio, [])

        rows = self.bookings()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["reference"], "AWZ-1001")

        owner_texts = self.texts_to(OWNER)
        self.assertTrue(
            any("New booking" in t and "AWZ-1001" in t
                for t in owner_texts),
            f"owner alert missing; owner got: {owner_texts}",
        )

    # -- full VOICE booking -------------------------------------------------------

    def test_full_voice_booking_with_voice_reply(self):
        transcripts = [
            "mujhe haircut ki appointment chahiye",  # names the service
            "1",                                     # first slot
            "Ahmed Raza",
            "0312 3456789",
        ]
        with mock.patch.object(
            awaaz_app, "transcribe_audio",
            side_effect=transcripts,
        ) as mock_stt, mock.patch.object(
            awaaz_app, "synthesize_speech",
            return_value=b"fake-mp3",
        ) as mock_tts:
            for _ in transcripts:
                resp = self.post(audio_message(CUSTOMER))
                self.assertEqual(resp.status_code, 200)
        self.assertEqual(mock_stt.call_count, 4)
        self.assertEqual(len(self.downloads), 4)
        # Voice in -> voice reply attempted at least once.
        self.assertTrue(self.sent_audio, "no voice reply was sent")
        self.assertTrue(mock_tts.called)

        rows = self.bookings()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["service"], "Haircut")
        # The first transcript is stored as the booking's transcript.
        self.assertEqual(
            rows[0]["transcript"],
            "mujhe haircut ki appointment chahiye",
        )
        confirmations = [
            t for t in self.texts_to(CUSTOMER)
            if "Booking Confirmed" in t
        ]
        self.assertEqual(len(confirmations), 1)
        self.assertIn("AWZ-1001", confirmations[0])

    # -- failure handling -------------------------------------------------------------

    def test_tts_failure_still_completes_booking_with_text(self):
        transcripts = [
            "mujhe haircut ki appointment chahiye",
            "1",
            "Ahmed Raza",
            "0312 3456789",
        ]
        with mock.patch.object(
            awaaz_app, "transcribe_audio", side_effect=transcripts
        ), mock.patch.object(
            awaaz_app, "synthesize_speech",
            side_effect=RuntimeError("edge-tts is not installed"),
        ):
            for _ in transcripts:
                resp = self.post(audio_message(CUSTOMER))
                self.assertEqual(resp.status_code, 200)
        # No audio could be sent, but the booking completed by text.
        self.assertEqual(self.sent_audio, [])
        self.assertEqual(len(self.bookings()), 1)
        confirmations = [
            t for t in self.texts_to(CUSTOMER)
            if "Booking Confirmed" in t
        ]
        self.assertEqual(len(confirmations), 1)

    def test_transcription_failure_gives_fallback_and_no_booking(self):
        with mock.patch.object(
            awaaz_app, "transcribe_audio",
            side_effect=RuntimeError("faster-whisper not installed"),
        ):
            resp = self.post(audio_message(CUSTOMER))
        self.assertEqual(resp.status_code, 200)
        texts = self.texts_to(CUSTOMER)
        self.assertEqual(len(texts), 1)
        self.assertIn("couldn't understand that voice note", texts[0])
        self.assertEqual(self.bookings(), [])
        self.assertIsNone(awaaz_app.STORE.load_session(CUSTOMER))

    # -- routing through the webhook ------------------------------------------------------

    def test_price_question_via_webhook(self):
        self.post(text_message(
            CUSTOMER, "What is the price of a haircut?"))
        texts = self.texts_to(CUSTOMER)
        self.assertTrue(any("Rs. 500" in t for t in texts))
        self.assertEqual(self.bookings(), [])

    def test_human_intent_alerts_owner_via_webhook(self):
        self.post(text_message(CUSTOMER, "I want to talk to the owner"))
        texts = self.texts_to(CUSTOMER)
        self.assertTrue(any("owner" in t.lower() for t in texts))
        owner_texts = self.texts_to(OWNER)
        self.assertTrue(
            any("asked to talk to a person" in t for t in owner_texts),
            f"owner alert missing; owner got: {owner_texts}",
        )
        self.assertEqual(self.bookings(), [])

    def test_unsupported_message_type_gets_polite_reply(self):
        image = {
            "from": CUSTOMER,
            "id": "wamid.incoming",
            "timestamp": "1700000000",
            "type": "image",
            "image": {"id": "img-1"},
        }
        resp = self.post(image)
        self.assertEqual(resp.status_code, 200)
        texts = self.texts_to(CUSTOMER)
        self.assertTrue(
            any("only read text and voice notes" in t for t in texts))
        self.assertEqual(self.bookings(), [])


if __name__ == "__main__":
    unittest.main()
