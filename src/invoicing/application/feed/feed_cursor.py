from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.feed.feed_error import INVALID_CURSOR, FeedError
from invoicing.application.feed.feed_keys import SNAPSHOT_PREFIX
from invoicing.application.feed.feed_position import FeedPosition
from invoicing.application.security.signed_cursor import SignedCursor
from invoicing.domain.feed_sequence import FEED_SEQUENCE_MAX
from invoicing.domain.hashing.canonical_json import JsonValue


class FeedCursor:
    def __init__(self, secret: bytes) -> None:
        self._cursor = SignedCursor(secret)

    def encode(self, target: AdmissionTarget, position: FeedPosition) -> str:
        return self._cursor.encode(
            [
                target.environment,
                target.issuer_id,
                position.generation,
                position.sequence,
                position.after,
            ]
        )

    def decode(self, target: AdmissionTarget, token: str, *, snapshot: bool) -> FeedPosition:
        try:
            payload = self._cursor.decode(token)
        except ValueError:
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
