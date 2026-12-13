from secrets import randbits
from time import time_ns

ULID_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
ULID_RANDOM_BITS = 80


def new_id() -> str:
    milliseconds = time_ns() // 1_000_000
    encoded = (milliseconds << ULID_RANDOM_BITS) | randbits(ULID_RANDOM_BITS)
    return "".join(ULID_ALPHABET[(encoded >> shift) & 31] for shift in range(125, -1, -5))
