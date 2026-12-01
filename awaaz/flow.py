"""The Awaaz conversation engine.

One class, `Conversation`, drives a single customer's chat. It is
deliberately transport-free: app.py hands it the customer's message
text (typed, or the transcript of a voice note) plus a flag saying
whether it arrived as voice, and gets back a FlowResult — the reply
text, whether to also speak it, a completed booking if one was just
made, and/or an extra message for the business owner.

Routing is intent-first (awaaz.intent):

    price      -> answer from business.json prices, no booking made
    timing     -> answer from business.json opening hours
    cancel     -> cancel the in-progress or latest confirmed booking
    human      -> reassure the customer, alert the owner
    reschedule -> note it, alert the owner (Phase 1: owner confirms)
    book / greeting / unknown -> the booking dialogue

The booking dialogue is a state machine persisted in the store's
sessions table:  service -> slot -> name -> phone -> done. While the
machine is collecting a name or a phone number, messages are treated
as answers, not commands (a name is not an intent).

Language mirroring: if the customer writes in Urdu script, replies
are Urdu script and the session remembers it (short answers like
"1" still get Urdu replies). Everyone else gets simple English with
light Roman Urdu warmth. Replies are kept short — a voice reply
must stay listenable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from .intent import classify_intent
from .store import Store

RESTART_WORDS = {"restart", "start over", "menu"}
CANCEL_WORDS = {"cancel"}

_URDU_SCRIPT = re.compile(r"[\u0600-\u06FF]")


def contains_urdu_script(text: str) -> bool:
    return bool(_URDU_SCRIPT.search(text or ""))


# ---------------------------------------------------------------------------
# Pakistani phone numbers: 11 digits starting 03. Accepts common typed
# forms: 03123456789, 0312-3456789, +92 312 3456789.
# ---------------------------------------------------------------------------

def normalize_phone(raw: str) -> str:
    """Strip spaces/dashes and convert +92 / 92 prefixes to local 0."""
    digits = re.sub(r"[^\d+]", "", (raw or "").strip())
    if digits.startswith("+92"):
        digits = "0" + digits[3:]
    elif digits.startswith("92") and len(digits) == 12:
        digits = "0" + digits[2:]
    return digits


def validate_phone(raw: str) -> bool:
    """True only for an 11-digit Pakistani mobile starting with 03."""
    return re.fullmatch(r"03\d{9}", normalize_phone(raw)) is not None


def format_price(price: int | None, business_name: str) -> str:
    """'Rs. 3,000' for a known price, honest placeholder otherwise."""
    if price is None:
        return f"Confirmed at the {business_name}"
    return f"Rs. {price:,}"


# ---------------------------------------------------------------------------
# Replies. Two variants per message: "en" (simple English, light Roman
# Urdu warmth) and "ur" (Urdu script). Service/slot names come from
# business.json and are never translated.
# ---------------------------------------------------------------------------

def _numbered(options: list[str]) -> str:
    return "\n".join(f"{i + 1}. {opt}" for i, opt in enumerate(options))


_R = {
    "start": {
        "en": "Assalam o alaikum! Welcome to {business}. "
              "I can book your appointment in under a minute.\n\n"
              "Please choose a service:\n{options}",
        "ur": "السلام علیکم! {business} میں خوش آمدید۔ "
              "آپ کون سی سروس بک کرنا چاہتے ہیں؟\n{options}",
    },
    "start_with_service": {
        "en": "Assalam o alaikum! {service} — great choice "
              "({price}).\n\nWhich time suits you?\n{options}",
        "ur": "السلام علیکم! {service} ({price})۔\n\n"
              "کون سا وقت آپ کے لیے مناسب ہے؟\n{options}",
    },
    "ask_slot": {
        "en": "{service} ({price}) — noted.\n\n"
              "Which time suits you?\n{options}",
        "ur": "{service} ({price})۔\n\n"
              "کون سا وقت آپ کے لیے مناسب ہے؟\n{options}",
    },
    "bad_service": {
        "en": "Sorry, I didn't get that. Please choose a service "
              "(type its number or name):\n{options}",
        "ur": "معذرت، سمجھ نہیں آیا۔ براہ کرم سروس منتخب کریں:\n{options}",
    },
    "bad_slot": {
        "en": "Please pick one of the available times "
              "(type its number):\n{options}",
        "ur": "براہ کرم دستیاب اوقات میں سے منتخب کریں:\n{options}",
    },
    "ask_name": {
        "en": "Almost done. What is your name?",
        "ur": "براہ کرم اپنا نام بتائیں۔",
    },
    "bad_name": {
        "en": "Please tell me your name so we can hold the booking "
              "for you.",
        "ur": "بکنگ کے لیے براہ کرم اپنا نام بتائیں۔",
    },
    "ask_phone": {
        "en": "Thanks, {name}. What is your mobile number? "
              "(e.g. 0312 3456789)",
        "ur": "شکریہ {name}۔ اپنا موبائل نمبر بتائیں "
              "(مثلاً 03123456789)۔",
    },
    "bad_phone": {
        "en": "That number doesn't look right. Please send an "
              "11-digit mobile number starting with 03 "
              "(e.g. 0312 3456789).",
        "ur": "یہ نمبر درست نہیں لگتا۔ براہ کرم 03 سے شروع ہونے والا "
              "11 ہندسوں کا نمبر بھیجیں۔",
    },
    "confirmed": {
        "en": "✅ Booking Confirmed!\n"
              "------------------------\n"
              "Service: {service}\n"
              "Price: {price}\n"
              "When: {slot}\n"
              "Name: {name}\n"
              "Phone: {phone}\n"
              "------------------------\n"
              "Booking reference: {reference}\n"
              "Please arrive 10 minutes early and show this "
              "reference at the counter.",
        "ur": "✅ آپ کی بکنگ کنفرم ہو گئی ہے!\n"
              "سروس: {service}\n"
              "قیمت: {price}\n"
              "وقت: {slot}\n"
              "نام: {name}\n"
              "حوالہ نمبر: {reference}\n"
              "براہ کرم 10 منٹ پہلے تشریف لائیں۔",
    },
    "already_done": {
        "en": "Your booking is already confirmed ✅ "
              "(reference {reference}). Type 'restart' for a new "
              "booking, or 'cancel' to drop this one.",
        "ur": "آپ کی بکنگ پہلے ہی کنفرم ہے ✅ (حوالہ {reference})۔ "
              "نئی بکنگ کے لیے 'restart' لکھیں۔",
    },
    "cancelled_booking": {
        "en": "Your booking {reference} has been cancelled. "
              "Type anything to make a new booking.",
        "ur": "آپ کی بکنگ {reference} منسوخ کر دی گئی ہے۔ "
              "نئی بکنگ کے لیے کچھ بھی لکھیں۔",
    },
    "cancelled_flow": {
        "en": "Okay, I've cancelled that. "
              "Type anything to start a new booking.",
        "ur": "ٹھیک ہے، منسوخ کر دیا گیا ہے۔ "
              "نئی بکنگ کے لیے کچھ بھی لکھیں۔",
    },
    "prices": {
        "en": "Our prices at {business}:\n{lines}\n\n"
              "Type 'book' or tell me a service name to book.",
        "ur": "{business} کی قیمتیں:\n{lines}\n\n"
              "بکنگ کے لیے سروس کا نام لکھیں۔",
    },
    "timings": {
        "en": "Our opening hours at {business}:\n{hours}\n\n"
              "Tell me a service name whenever you're ready to book.",
        "ur": "{business} کے اوقات:\n{hours}\n\n"
              "بکنگ کے لیے سروس کا نام لکھیں۔",
    },
    "human": {
        "en": "No problem — I've let the owner know. "
              "They'll message you here shortly.",
        "ur": "ٹھیک ہے، میں نے مالک کو اطلاع دے دی ہے۔ "
              "وہ جلد آپ سے یہیں رابطہ کریں گے۔",
    },
    "reschedule": {
        "en": "Noted — I've told the owner you'd like to change "
              "your time. They'll confirm the new time here shortly.",
        "ur": "نوٹ کر لیا ہے — میں نے مالک کو بتا دیا ہے کہ آپ وقت "
              "تبدیل کرنا چاہتے ہیں۔ وہ جلد تصدیق کریں گے۔",
    },
}


def _pick(message: str, options: list[str]) -> str | None:
    """Match a message to an offered option: number, exact text, or a
    clear partial match. None if nothing fits."""
    msg = (message or "").strip().lower()
    if not msg:
        return None
    if msg.isdigit():
        idx = int(msg) - 1
        return options[idx] if 0 <= idx < len(options) else None
    for opt in options:
        if msg == opt.lower():
            return opt
    for opt in options:
        if msg in opt.lower() or opt.lower() in msg:
            return opt
    return None


def build_slots(times: list[str]) -> list[str]:
    """Bookable slot labels: first 3 times today, next 3 tomorrow."""
    slots: list[str] = []
    for offset, label in ((0, "Today"), (1, "Tomorrow")):
        day = date.today() + timedelta(days=offset)
        for t in times[offset * 3:(offset + 1) * 3]:
            slots.append(f"{label} ({day.strftime('%a %d %b')}) · {t}")
    return slots


@dataclass
class FlowResult:
    """What one handled message produced."""

    text: str                      # the reply to send (always text)
    lang: str = "en"               # "ur" | "en" — reply language
    speak: bool = False            # also send a voice reply
    booking: dict | None = None    # completed booking (has reference)
    owner_message: str | None = None  # extra alert for the owner


class Conversation:
    """Drives one customer's conversation against the store.

    Construct once (app.py does); call handle() per incoming message.
    """

    def __init__(self, business: dict, store: Store):
        self.business = business
        self.store = store
        self.name = business["business_name"]
        self.services: dict = business["services"]

    # -- public ---------------------------------------------------------

    def handle(self, customer_id: str, text: str,
               via_voice: bool = False) -> FlowResult:
        session = self.store.load_session(customer_id)
        state, data = session if session else ("new", {})
        if contains_urdu_script(text):
            data["lang"] = "ur"
        lang = data.get("lang", "en")
        word = (text or "").strip().lower()

        def result(reply_text: str, **kw) -> FlowResult:
            return FlowResult(
                text=reply_text, lang=lang, speak=via_voice, **kw
            )

        # --- global commands ------------------------------------------
        if word in RESTART_WORDS:
            self.store.delete_session(customer_id)
            return result(self._start(customer_id, {}, lang))

        intent = classify_intent(text).intent

        if word in CANCEL_WORDS or intent == "cancel":
            return result(self._cancel(customer_id, data, lang))

        if intent == "human" and state not in ("name", "phone"):
            self.store.save_session(customer_id, state, data)
            return result(
                self._t("human", lang),
                owner_message=(
                    f"🙋 {self.name}: a customer ({customer_id}) "
                    "asked to talk to a person. Please message them "
                    "on WhatsApp."
                ),
            )

        if intent == "reschedule" and state not in ("name", "phone"):
            self.store.save_session(customer_id, state, data)
            return result(
                self._t("reschedule", lang),
                owner_message=(
                    f"🔁 {self.name}: a customer ({customer_id}) "
                    "wants to reschedule. Please confirm a new time "
                    "with them on WhatsApp."
                ),
            )

        # --- questions (not while collecting name/phone) ---------------
        if state not in ("name", "phone"):
            if intent == "price":
                self.store.save_session(customer_id, state, data)
                return result(self._price_answer(lang))
            if intent == "timing":
                self.store.save_session(customer_id, state, data)
                return result(self._timing_answer(lang))

        # --- booking dialogue -------------------------------------------
        if state == "new":
            return result(self._start(customer_id, data, lang,
                                      first_message=text))
        handler = {
            "item": self._step_item,
            "slot": self._step_slot,
            "name": self._step_name,
            "phone": self._step_phone,
            "done": self._step_done,
        }.get(state)
        if handler is None:  # unknown persisted state: restart cleanly
            self.store.delete_session(customer_id)
            return result(self._start(customer_id, {}, lang))
        out = handler(customer_id, state, data, text, lang)
        if isinstance(out, FlowResult):
            # A completed booking: stamp this message's language and
            # voice flag onto the result the step built.
            out.lang = lang
            out.speak = via_voice
            return out
        return result(out)

    # -- helpers ----------------------------------------------------------

    def _t(self, key: str, lang: str, **fmt) -> str:
        return _R[key][lang].format(**fmt)

    def _service_lines(self) -> list[str]:
        lines = []
        for svc_name, info in self.services.items():
            price = format_price(info["price"], self.name)
            if info.get("duration_minutes"):
                lines.append(
                    f"{svc_name} — {price} "
                    f"({info['duration_minutes']} min)"
                )
            else:
                lines.append(f"{svc_name} — {price}")
        return lines

    def _price_answer(self, lang: str) -> str:
        lines = "\n".join(
            f"{name}: {format_price(info['price'], self.name)}"
            for name, info in self.services.items()
        )
        return self._t("prices", lang, business=self.name, lines=lines)

    def _timing_answer(self, lang: str) -> str:
        return self._t(
            "timings", lang,
            business=self.name, hours=self.business["hours_text"],
        )

    # -- states -----------------------------------------------------------

    def _start(self, customer_id: str, data: dict, lang: str,
               first_message: str = "") -> str:
        data = dict(data)
        data["request"] = first_message
        slots = build_slots(self.business["slots"])
        data["slots"] = slots
        # A first message that already names a service ("mujhe haircut
        # ki appointment chahiye") skips straight to slot picking.
        choice = _pick(first_message, list(self.services.keys())) \
            if first_message else None
        if choice:
            data["service"] = choice
            data["price"] = self.services[choice]["price"]
            self.store.save_session(customer_id, "slot", data)
            return self._t(
                "start_with_service", lang,
                service=choice,
                price=format_price(data["price"], self.name),
                options=_numbered(slots),
            )
        self.store.save_session(customer_id, "item", data)
        return self._t(
            "start", lang, business=self.name,
            options=_numbered(self._service_lines()),
        )

    def _step_item(self, customer_id, state, data, text, lang) -> str:
        choice = _pick(text, list(self.services.keys()))
        if choice is None:
            self.store.save_session(customer_id, state, data)
            return self._t(
                "bad_service", lang,
                options=_numbered(self._service_lines()),
            )
        data["service"] = choice
        data["price"] = self.services[choice]["price"]
        self.store.save_session(customer_id, "slot", data)
        return self._t(
            "ask_slot", lang, service=choice,
            price=format_price(data["price"], self.name),
            options=_numbered(data.get("slots")
                                or build_slots(self.business["slots"])),
        )

    def _step_slot(self, customer_id, state, data, text, lang) -> str:
        slots = data.get("slots") or build_slots(self.business["slots"])
        data["slots"] = slots
        choice = _pick(text, slots)
        if choice is None:
            self.store.save_session(customer_id, state, data)
            return self._t("bad_slot", lang, options=_numbered(slots))
        data["slot"] = choice
        self.store.save_session(customer_id, "name", data)
        return self._t("ask_name", lang)

    def _step_name(self, customer_id, state, data, text, lang) -> str:
        name = (text or "").strip()
        if len(name) < 2:
            self.store.save_session(customer_id, state, data)
            return self._t("bad_name", lang)
        data["name"] = name.title()
        self.store.save_session(customer_id, "phone", data)
        return self._t("ask_phone", lang, name=data["name"])

    def _step_phone(self, customer_id, state, data, text, lang) -> FlowResult:
        if not validate_phone(text):
            self.store.save_session(customer_id, state, data)
            return self._t("bad_phone", lang)
        data["phone"] = normalize_phone(text)
        reference = self.store.reserve_reference(
            self.business["reference_prefix"]
        )
        booking = {
            "reference": reference,
            "customer_id": customer_id,
            "name": data["name"],
            "phone": data["phone"],
            "service": data["service"],
            "price": data.get("price"),
            "slot": data["slot"],
            "transcript": data.get("request", ""),
        }
        self.store.save_booking(booking)
        data["reference"] = reference
        self.store.save_session(customer_id, "done", data)
        reply = self._t(
            "confirmed", lang,
            service=booking["service"],
            price=format_price(booking["price"], self.name),
            slot=booking["slot"], name=booking["name"],
            phone=booking["phone"], reference=reference,
        )
        return FlowResult(text=reply, booking=booking)

    def _step_done(self, customer_id, state, data, text, lang) -> str:
        self.store.save_session(customer_id, state, data)
        return self._t(
            "already_done", lang,
            reference=data.get("reference", ""),
        )

    def _cancel(self, customer_id: str, data: dict, lang: str) -> str:
        reference = data.get("reference")
        cancelled_ref = None
        if reference and self.store.cancel_booking(reference):
            cancelled_ref = reference
        else:
            latest = self.store.latest_booking(customer_id)
            if latest is not None \
                    and self.store.cancel_booking(latest["reference"]):
                cancelled_ref = latest["reference"]
        self.store.delete_session(customer_id)
        if cancelled_ref:
            return self._t("cancelled_booking", lang,
                           reference=cancelled_ref)
        return self._t("cancelled_flow", lang)
