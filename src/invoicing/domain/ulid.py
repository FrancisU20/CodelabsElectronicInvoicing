from datetime import UTC, datetime
from hashlib import sha256

ULID_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
ULID_ENTROPY_BITS = 80
ULID_TIMESTAMP_BITS = 48
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def encode_ulid(instant: datetime, entropy: int) -> str:
    if instant.utcoffset() is None:
        raise ValueError("A ULID requires a timezone-aware instant")
    elapsed = instant - EPOCH
    milliseconds = (elapsed.days * 86_400 + elapsed.seconds) * 1_000 + elapsed.microseconds // 1_000
    if (
        not 0 <= milliseconds < 1 << ULID_TIMESTAMP_BITS
        or not 0 <= entropy < 1 << ULID_ENTROPY_BITS
    ):
        raise ValueError("ULID time or entropy is outside its bit range")
    encoded = (milliseconds << ULID_ENTROPY_BITS) | entropy
    return "".join(ULID_ALPHABET[(encoded >> shift) & 31] for shift in range(125, -1, -5))


def derive_ulid(instant: datetime, namespace: str) -> str:
    digest = sha256(namespace.encode()).digest()
    entropy = int.from_bytes(digest[: ULID_ENTROPY_BITS // 8])
    return encode_ulid(instant, entropy)
