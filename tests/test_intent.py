import unittest

from awaaz.intent import classify_intent


class TestClassifyIntent(unittest.TestCase):
    def test_english_booking(self):
        self.assertEqual(classify_intent("I want to book an appointment").intent, "book")

    def test_roman_urdu_booking(self):
        self.assertEqual(classify_intent("kal shaam 6 baje haircut ki appointment chahiye").intent, "book")

    def test_urdu_script_booking(self):
        self.assertEqual(classify_intent("مجھے اپائنٹمنٹ چاہیے").intent, "book")

    def test_english_price(self):
        self.assertEqual(classify_intent("What is the price of a haircut?").intent, "price")

    def test_roman_urdu_price(self):
        self.assertEqual(classify_intent("haircut kitne ka hai?").intent, "price")

    def test_urdu_script_price(self):
        self.assertEqual(classify_intent("اس کی قیمت کیا ہے").intent, "price")

    def test_timing_question(self):
        self.assertEqual(classify_intent("What are your timings on Sunday?").intent, "timing")

    def test_roman_urdu_timing(self):
        self.assertEqual(classify_intent("shop kab khulta hai?").intent, "timing")

    def test_cancel_english(self):
        self.assertEqual(classify_intent("Please cancel my booking").intent, "cancel")

    def test_cancel_roman_urdu_beats_book(self):
        # Contains "booking" but the intent is clearly cancellation.
        self.assertEqual(classify_intent("meri booking cancel kar do").intent, "cancel")

    def test_reschedule(self):
        self.assertEqual(classify_intent("Can I reschedule my appointment to Friday?").intent, "reschedule")

    def test_greeting_only(self):
        self.assertEqual(classify_intent("Assalam o alaikum").intent, "greeting")

    def test_greeting_with_booking_is_book(self):
        self.assertEqual(classify_intent("Salam, mujhe appointment chahiye").intent, "book")

    def test_human_request(self):
        self.assertEqual(classify_intent("I want to talk to the owner").intent, "human")

    def test_unknown(self):
        self.assertEqual(classify_intent("ok thanks bye").intent, "unknown")

    def test_empty(self):
        self.assertEqual(classify_intent("").intent, "unknown")
        self.assertEqual(classify_intent("   ").intent, "unknown")


if __name__ == "__main__":
    unittest.main()
