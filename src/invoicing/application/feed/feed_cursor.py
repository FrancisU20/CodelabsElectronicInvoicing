import json
from base64 import b64decode, urlsafe_b64encode
from binascii import Error as Base64Error
from hmac import compare_digest, digest

from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.feed.feed_error import INVALID_CURSOR, FeedError
from invoicing.application.feed.feed_keys import SNAPSHOT_PREFIX
from invoicing.application.feed.feed_position import FeedPosition
from invoicing.domain.feed_sequence import FEED_SEQUENCE_MAX
from invoicing.domain.hashing.canonical_json import JsonValue, canonical_json_bytes

MIN_KEY_BYTES = 32
MAX_CURSOR_LENGTH = 4096


class FeedCursor:
    def __init__(self, secret: bytes) -> None:
        if len(secret) < MIN_KEY_BYTES:
            raise ValueError("Feed cursor key must have at least 32 bytes")
        self._secret = secret

    def encode(self, target: AdmissionTarget, position: FeedPosition) -> str:
        body = _base64(
            canonical_json_bytes(
                [
                    target.environment,
                    target.issuer_id,
                    position.generation,
                    position.sequence,
                    position.after,
                ]
            )
        )
        signature = _base64(digest(self._secret, body.encode("ascii"), "sha256"))
        return f"{body}.{signature}"

    def decode(self, target: AdmissionTarget, token: str, *, snapshot: bool) -> FeedPosition:
        if len(token) > MAX_CURSOR_LENGTH:
            raise FeedError(INVALID_CURSOR)
        try:
            body, signature = token.split(".")
            mac = digest(self._secret, body.encode("ascii"), "sha256")
            raw_mac = _decode(signature)
            if not compare_digest(mac, raw_mac):
                raise FeedError(INVALID_CURSOR)
            payload: JsonValue = json.loads(_decode(body))
        except (ValueError, Base64Error, RecursionError):
            raise FeedError(INVALID_CURSOR) from None
        match payload:
            case [environment, issuer, int(generation), int(sequence), after] if (
                environment == target.environment
                and issuer == target.issuer_id
                and type(generation) is int
                and generation >= 0
                and type(sequence) is int
                and 0 <= sequence <= FEED_SEQUENCE_MAX
                and _valid_after(after, snapshot)
            ):
                return FeedPosition(generation, sequence, after if isinstance(after, str) else None)
            case _:
                raise FeedError(INVALID_CURSOR)


def _valid_after(after: JsonValue, snapshot: bool) -> bool:
    if snapshot:
        return (
            isinstance(after, str)
            and after.startswith(SNAPSHOT_PREFIX)
            and after != SNAPSHOT_PREFIX
        )
    return after is None


def _base64(content: bytes) -> str:
    return urlsafe_b64encode(content).decode("ascii").rstrip("=")


def _decode(token: str) -> bytes:
    content = b64decode(token + "=" * (-len(token) % 4), altchars=b"-_", validate=True)
    if _base64(content) != token:
        raise FeedError(INVALID_CURSOR)
    return content
