"""Tests for the Awaaz conversation engine (awaaz.flow) + store.

No Flask, no network: the engine is driven directly against a temp
SQLite store, using the real business.json shipped in this repo
("Demo Salon", reference prefix AWZ).

Run from the project root:
    .venv/bin/python -m unittest discover -s tests
"""

import os
import sqlite3
import tempfile
import time
import unittest

from awaaz import config
from awaaz.flow import Conversation, contains_urdu_script
from awaaz.store import Store

CUSTOMER = "923001112233"


class FlowTests(unittest.TestCase):
    def setUp(self):
        fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.unlink(self.db_path)
        self.store = Store(self.db_path)
        self.addCleanup(
            lambda: os.path.exists(self.db_path)
            and os.unlink(self.db_path)
        )
        self.engine = Conversation(config.BUSINESS, self.store)

    # -- helpers ---------------------------------------------------------

    def drive(self, *messages, via_voice=False):
        """Send messages in order; return the last FlowResult."""
        result = None
        for msg in messages:
            result = self.engine.handle(CUSTOMER, msg,
                                        via_voice=via_voice)
        return result

    def complete_booking(self):
        return self.drive(
            "I want to book an appointment",
            "1",                # Haircut
            "1",                # first slot
            "Ahmed Raza",
            "0312 3456789",
        )

    # -- the full booking ---------------------------------------------------

    def test_full_text_booking_completes_and_saves(self):
        result = self.complete_booking()
        self.assertIsNotNone(result.booking)
        self.assertEqual(result.booking["reference"], "AWZ-1001")
        self.assertIn("AWZ-1001", result.text)
        self.assertIn("Booking Confirmed", result.text)
        rows = self.store.all_bookings()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["service"], "Haircut")
        self.assertEqual(row["price"], 500)
        self.assertEqual(row["customer_name"], "Ahmed Raza")
        self.assertEqual(row["phone"], "03123456789")
        self.assertEqual(row["status"], "confirmed")
        # The original request is kept as the booking's transcript.
        self.assertEqual(row["transcript"],
                         "I want to book an appointment")

    def test_service_named_in_first_message_skips_to_slot(self):
        result = self.engine.handle(
            CUSTOMER, "mujhe haircut ki appointment chahiye"
        )
        self.assertIn("Which time suits you?", result.text)
        session = self.store.load_session(CUSTOMER)
        self.assertEqual(session[0], "slot")
        self.assertEqual(session[1]["service"], "Haircut")

    def test_voice_messages_request_a_voice_reply(self):
        result = self.engine.handle(CUSTOMER, "hello", via_voice=True)
        self.assertTrue(result.speak)
        result = self.engine.handle(CUSTOMER, "hello", via_voice=False)
        self.assertFalse(result.speak)

    # -- questions ------------------------------------------------------------

    def test_price_question_answered_no_booking(self):
        result = self.engine.handle(
            CUSTOMER, "What is the price of a haircut?"
        )
        self.assertIn("Rs. 500", result.text)
        self.assertIn("Facial", result.text)
        self.assertIsNone(result.booking)
        self.assertEqual(self.store.all_bookings(), [])

    def test_timing_question_answered_from_config(self):
        result = self.engine.handle(
            CUSTOMER, "What are your timings on Sunday?"
        )
        self.assertIn("Sunday", result.text)
        self.assertIn("2:00 PM - 9:00 PM", result.text)
        self.assertEqual(self.store.all_bookings(), [])

    # -- cancel / restart -------------------------------------------------------

    def test_cancel_during_booking_clears_session(self):
        self.drive("hi", "1")  # at slot step
        result = self.engine.handle(CUSTOMER, "cancel")
        self.assertIn("cancelled", result.text.lower())
        self.assertIsNone(self.store.load_session(CUSTOMER))
        self.assertEqual(self.store.all_bookings(), [])
        # Next message starts a fresh conversation.
        result = self.engine.handle(CUSTOMER, "hi")
        self.assertIn("choose a service", result.text)

    def test_cancel_after_booking_cancels_the_booking(self):
        self.complete_booking()
        result = self.engine.handle(CUSTOMER, "cancel")
        self.assertIn("AWZ-1001", result.text)
        row = self.store.get_booking("AWZ-1001")
        self.assertEqual(row["status"], "cancelled")

    def test_restart_resets_mid_flow_state(self):
        self.drive("hi", "1", "1")  # at name step, service+slot chosen
        session = self.store.load_session(CUSTOMER)
        self.assertEqual(session[0], "name")
        result = self.engine.handle(CUSTOMER, "restart")
        self.assertIn("choose a service", result.text)
        session = self.store.load_session(CUSTOMER)
        self.assertEqual(session[0], "item")
        self.assertNotIn("service", session[1])

    # -- phone validation ---------------------------------------------------------

    def test_invalid_phone_rejected_then_valid_completes(self):
        self.drive("hi", "1", "1", "Ahmed Raza")
        result = self.engine.handle(CUSTOMER, "12345")
        self.assertIn("doesn't look right", result.text)
        self.assertIsNone(result.booking)
        self.assertEqual(self.store.all_bookings(), [])
        # Still on the phone step: a valid number now completes it.
        result = self.engine.handle(CUSTOMER, "+92 312 3456789")
        self.assertIsNotNone(result.booking)
        self.assertEqual(result.booking["phone"], "03123456789")

    # -- session expiry --------------------------------------------------------------

    def test_expired_session_restarts_cleanly(self):
        self.drive("hi", "1", "1", "Ahmed Raza")  # at phone step
        # Backdate the session beyond the 30-minute TTL.
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute(
                "UPDATE sessions SET updated_at = ? "
                "WHERE customer_id = ?",
                (time.time() - 31 * 60, CUSTOMER),
            )
            conn.commit()
        finally:
            conn.close()
        # A phone number now must NOT complete the stale booking —
        # the conversation restarts with the service menu instead.
        result = self.engine.handle(CUSTOMER, "03123456789")
        self.assertIsNone(result.booking)
        self.assertIn("choose a service", result.text)
        self.assertEqual(self.store.all_bookings(), [])

    # -- language mirroring -------------------------------------------------------------

    def test_urdu_script_message_gets_urdu_reply(self):
        result = self.engine.handle(CUSTOMER, "مجھے اپائنٹمنٹ چاہیے")
        self.assertEqual(result.lang, "ur")
        self.assertTrue(contains_urdu_script(result.text))
        # The session remembers: a bare number still gets Urdu back.
        result = self.engine.handle(CUSTOMER, "1")
        self.assertEqual(result.lang, "ur")
        self.assertTrue(contains_urdu_script(result.text))

    # -- human handoff -----------------------------------------------------------------------

    def test_human_intent_alerts_owner(self):
        result = self.engine.handle(
            CUSTOMER, "I want to talk to the owner"
        )
        self.assertIn("owner", result.text.lower())
        self.assertIsNotNone(result.owner_message)
        self.assertIn(CUSTOMER, result.owner_message)
        self.assertEqual(self.store.all_bookings(), [])


if __name__ == "__main__":
    unittest.main()
