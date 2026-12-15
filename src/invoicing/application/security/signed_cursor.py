import json
from base64 import b64decode, urlsafe_b64encode
from binascii import Error as Base64Error
from hmac import compare_digest, digest

from invoicing.domain.hashing.canonical_json import JsonValue, canonical_json_bytes

MIN_KEY_BYTES = 32
MAX_CURSOR_LENGTH = 4096


class SignedCursor:
    def __init__(self, secret: bytes) -> None:
        if len(secret) < MIN_KEY_BYTES:
            raise ValueError("Cursor key must have at least 32 bytes")
        self._secret = secret

    def encode(self, payload: JsonValue) -> str:
        body = _base64(canonical_json_bytes(payload))
        signature = _base64(digest(self._secret, body.encode("ascii"), "sha256"))
        return f"{body}.{signature}"

    def decode(self, token: str) -> JsonValue:
        if len(token) > MAX_CURSOR_LENGTH:
            raise ValueError("Invalid cursor")
        try:
            body, signature = token.split(".")
            mac = digest(self._secret, body.encode("ascii"), "sha256")
            raw_mac = _decode(signature)
            if not compare_digest(mac, raw_mac):
                raise ValueError("Invalid cursor")
            payload: JsonValue = json.loads(_decode(body))
            return payload
        except (ValueError, Base64Error, RecursionError):
            raise ValueError("Invalid cursor") from None


def _base64(content: bytes) -> str:
    return urlsafe_b64encode(content).decode("ascii").rstrip("=")


def _decode(token: str) -> bytes:
    content = b64decode(token + "=" * (-len(token) % 4), altchars=b"-_", validate=True)
    if _base64(content) != token:
        raise ValueError("Invalid cursor")
    return content
