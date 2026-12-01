"""Meta WhatsApp Cloud API client — stdlib urllib only.

Everything network-shaped in Awaaz goes through this module, and the
HTTP layer is a single injectable function, so tests can replace it
and no real Meta account is ever needed.

Sending a voice reply is two Graph API calls (upload the audio file,
then send a message referencing the returned media id). Downloading a
customer's voice note is also two calls (media id -> temporary URL ->
bytes). Signature verification is HMAC-SHA256 over the raw webhook
body, compared in constant time, and fails closed.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import urllib.error
import urllib.request

GRAPH_BASE = "https://graph.facebook.com"


def verify_signature(payload: bytes, header: str,
                     app_secret: str) -> bool:
    """True iff header is 'sha256=' + HMAC_SHA256(app_secret, payload).

    Fails closed: no secret configured (or no header) means no trust.
    """
    if not app_secret or not header:
        return False
    expected = "sha256=" + hmac.new(
        app_secret.encode("utf-8"), payload, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(header, expected)


def _default_http(method: str, url: str, data: bytes | None,
                  headers: dict) -> bytes:
    """The one real network call. Returns the response body bytes."""
    req = urllib.request.Request(url, data=data, method=method,
                                 headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read()


class WhatsAppClient:
    """A minimal client for one business phone number.

    `http` is injectable for tests: a callable with the same shape as
    _default_http (method, url, data, headers) -> response bytes.
    """

    def __init__(self, token: str, phone_number_id: str,
                 api_version: str = "v21.0", http=None):
        self.token = token
        self.phone_number_id = phone_number_id
        self.api_version = api_version
        self._http = http or _default_http

    # -- plumbing ------------------------------------------------------

    def _url(self, path: str) -> str:
        return f"{GRAPH_BASE}/{self.api_version}/{path}"

    def _auth_headers(self) -> dict:
        return {"Authorization": f"Bearer {self.token}"}

    def _post_json(self, path: str, payload: dict) -> dict:
        body = json.dumps(payload).encode("utf-8")
        headers = dict(self._auth_headers())
        headers["Content-Type"] = "application/json"
        raw = self._http("POST", self._url(path), body, headers)
        return json.loads(raw.decode("utf-8")) if raw else {}

    def _get_json(self, url_or_path: str) -> dict:
        url = url_or_path if url_or_path.startswith("http") \
            else self._url(url_or_path)
        raw = self._http("GET", url, None, self._auth_headers())
        return json.loads(raw.decode("utf-8")) if raw else {}

    # -- sending ---------------------------------------------------------

    def send_text(self, to: str, body: str) -> dict:
        """Send a plain text message."""
        return self._post_json(
            f"{self.phone_number_id}/messages",
            {
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": to,
                "type": "text",
                "text": {"preview_url": False, "body": body},
            },
        )

    def upload_media(self, data: bytes,
                     mime_type: str = "audio/mpeg",
                     filename: str = "voice.mp3") -> str:
        """Upload a media file; returns the media id."""
        boundary = "----awaaz" + secrets.token_hex(8)
        parts = [
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="messaging_product"\r\n'
            "\r\nwhatsapp\r\n",
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; '
            f'filename="{filename}"\r\n'
            f"Content-Type: {mime_type}\r\n\r\n",
        ]
        body = parts[0].encode() + parts[1].encode() + data \
            + f"\r\n--{boundary}--\r\n".encode()
        headers = dict(self._auth_headers())
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
        raw = self._http(
            "POST", self._url(f"{self.phone_number_id}/media"),
            body, headers,
        )
        result = json.loads(raw.decode("utf-8"))
        media_id = result.get("id")
        if not media_id:
            raise RuntimeError(
                f"Media upload failed: {result.get('error', result)}"
            )
        return str(media_id)

    def send_audio(self, to: str, media_id: str) -> dict:
        """Send an audio message referencing an uploaded media id."""
        return self._post_json(
            f"{self.phone_number_id}/messages",
            {
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": to,
                "type": "audio",
                "audio": {"id": media_id},
            },
        )

    def send_audio_bytes(self, to: str, data: bytes,
                         mime_type: str = "audio/mpeg",
                         filename: str = "voice.mp3") -> dict:
        """Upload audio bytes and send them as an audio message."""
        media_id = self.upload_media(data, mime_type, filename)
        return self.send_audio(to, media_id)

    # -- receiving -------------------------------------------------------

    def download_media(self, media_id: str) -> bytes:
        """Two-step download: media id -> temporary URL -> bytes."""
        info = self._get_json(media_id)
        url = info.get("url")
        if not url:
            raise RuntimeError(
                f"No download URL for media {media_id}: "
                f"{info.get('error', info)}"
            )
        return self._http("GET", url, None, self._auth_headers())
