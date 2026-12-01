"""Configuration for Awaaz.

Two sources, kept strictly separate:

* **Secrets** come from environment variables only — never from a
  file, never hardcoded:

      WHATSAPP_TOKEN     Meta access token (permanent, via System User)
      PHONE_NUMBER_ID    The business number's phone-number ID
      VERIFY_TOKEN       Secret string chosen by us; must match the
                         token pasted into the Meta webhook settings
      APP_SECRET         Meta app secret, used to verify the
                         X-Hub-Signature-256 header on every POST
      OWNER_WHATSAPP_ID  Owner's WhatsApp number, international format
                         without '+' (falls back to business.json)

* **Business details** (name, services, prices, hours, slots) live in
  business.json at the project root — edit that file, not the code.
  Override its location with BUSINESS_CONFIG_PATH.

Optional environment variables:
    DATABASE_PATH        SQLite path (default: awaaz.db at project root)
    SESSION_TTL_MINUTES  Idle minutes before a session resets (30)
    GRAPH_API_VERSION    Meta Graph API version (v21.0)
    AWAAZ_WHISPER_MODEL  faster-whisper model size (small)
"""

from __future__ import annotations

import json
import os

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_CONFIG_PATH = os.environ.get(
    "BUSINESS_CONFIG_PATH",
    os.path.join(_PROJECT_ROOT, "business.json"),
)

# ---------------------------------------------------------------------------
# Secrets (environment only)
# ---------------------------------------------------------------------------

WHATSAPP_TOKEN = os.environ.get("WHATSAPP_TOKEN", "")
PHONE_NUMBER_ID = os.environ.get("PHONE_NUMBER_ID", "")
VERIFY_TOKEN = os.environ.get("VERIFY_TOKEN", "")
APP_SECRET = os.environ.get("APP_SECRET", "")

DATABASE_PATH = os.environ.get(
    "DATABASE_PATH", os.path.join(_PROJECT_ROOT, "awaaz.db")
)
SESSION_TTL_SECONDS = int(os.environ.get("SESSION_TTL_MINUTES", "30")) * 60
GRAPH_API_VERSION = os.environ.get("GRAPH_API_VERSION", "v21.0")
WHISPER_MODEL = os.environ.get("AWAAZ_WHISPER_MODEL", "small")


def missing_required() -> list[str]:
    """Names of required env vars that are empty (startup warnings)."""
    required = {
        "WHATSAPP_TOKEN": WHATSAPP_TOKEN,
        "PHONE_NUMBER_ID": PHONE_NUMBER_ID,
        "VERIFY_TOKEN": VERIFY_TOKEN,
        "APP_SECRET": APP_SECRET,
        "OWNER_WHATSAPP_ID": OWNER_WHATSAPP_ID,
    }
    return [name for name, value in required.items() if not value]


# ---------------------------------------------------------------------------
# Business configuration (business.json)
# ---------------------------------------------------------------------------

_REQUIRED_KEYS = (
    "business_name",
    "reference_prefix",
    "services",
    "opening_hours",
    "slots",
)


def _hours_text(opening_hours) -> str:
    """Normalise opening_hours (str | list | dict) to display lines."""
    if isinstance(opening_hours, str):
        return opening_hours
    lines: list[str] = []
    if isinstance(opening_hours, dict):
        entries = [
            {"days": days, "hours": hours}
            for days, hours in opening_hours.items()
        ]
    else:
        entries = opening_hours
    for entry in entries:
        if isinstance(entry, str):
            lines.append(entry)
        elif isinstance(entry, dict) and entry.get("days") \
                and entry.get("hours"):
            lines.append(f"{entry['days']}: {entry['hours']}")
        else:
            raise ValueError(
                "business.json: each opening_hours entry needs "
                "'days' and 'hours'"
            )
    return "\n".join(lines)


def load_business_config(path: str | None = None) -> dict:
    """Read and validate business.json into plain data:

        {
            "business_name":    str,
            "category":         str,
            "reference_prefix": str,   # e.g. "AWZ" -> refs AWZ-1001
            "owner_whatsapp":   str (may be ""),
            "languages":        [str, ...],
            "services":         {name: {"price": int | None,
                                        "duration_minutes": int | None}}
                                (ordered, as in the file),
            "opening_hours":    original value from the file,
            "hours_text":       display-ready opening hours,
            "slots":            [time label, ...],
        }

    A service price of None means "not published" — the bot shows
    "Confirmed at the <business>" and never invents a price.

    Raises ValueError with a clear message for any missing or
    malformed key, so a bad config fails loudly at startup instead
    of mid-conversation.
    """
    cfg_path = path or _CONFIG_PATH
    try:
        with open(cfg_path, encoding="utf-8") as fh:
            raw = json.load(fh)
    except FileNotFoundError:
        raise ValueError(
            f"business.json not found at {cfg_path} — create it or "
            "set BUSINESS_CONFIG_PATH"
        ) from None
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"business.json at {cfg_path} is not valid JSON: {exc}"
        ) from None

    missing = [key for key in _REQUIRED_KEYS if key not in raw]
    if missing:
        raise ValueError(
            "business.json is missing required keys: "
            + ", ".join(missing)
        )

    raw_services = raw["services"]
    if not isinstance(raw_services, list) or not raw_services:
        raise ValueError(
            "business.json: 'services' must be a non-empty list"
        )
    services: dict[str, dict] = {}
    for entry in raw_services:
        if not isinstance(entry, dict) or not entry.get("name"):
            raise ValueError(
                "business.json: every service needs a 'name'"
            )
        price = entry.get("price")
        if price is not None and not isinstance(price, int):
            raise ValueError(
                f"business.json: price for {entry['name']!r} must be "
                "an integer or null"
            )
        duration = entry.get("duration_minutes")
        if duration is not None and not isinstance(duration, int):
            raise ValueError(
                f"business.json: duration_minutes for "
                f"{entry['name']!r} must be an integer or null"
            )
        services[str(entry["name"])] = {
            "price": price,
            "duration_minutes": duration,
        }

    slots = raw["slots"]
    if not isinstance(slots, list) or not slots \
            or not all(isinstance(s, str) and s for s in slots):
        raise ValueError(
            "business.json: 'slots' must be a non-empty list of "
            "time labels like \"4:00 PM\""
        )

    return {
        "business_name": str(raw["business_name"]),
        "category": str(raw.get("category") or "custom"),
        "reference_prefix": str(raw["reference_prefix"]),
        "owner_whatsapp": str(raw.get("owner_whatsapp") or ""),
        "languages": list(raw.get("languages") or ["en"]),
        "services": services,
        "opening_hours": raw["opening_hours"],
        "hours_text": _hours_text(raw["opening_hours"]),
        "slots": [str(s) for s in slots],
    }


_BUSINESS = load_business_config()
BUSINESS: dict = _BUSINESS
BUSINESS_NAME: str = _BUSINESS["business_name"]
REFERENCE_PREFIX: str = _BUSINESS["reference_prefix"]

# Owner alerts: the env var wins; business.json is the fallback.
OWNER_WHATSAPP_ID = os.environ.get("OWNER_WHATSAPP_ID", "") \
    or _BUSINESS["owner_whatsapp"]
