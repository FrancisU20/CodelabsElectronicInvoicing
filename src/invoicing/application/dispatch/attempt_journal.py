import json
from datetime import datetime
from gzip import decompress
from hashlib import sha256

from invoicing.application.dispatch.attempt_result import AttemptResult, result_record
from invoicing.application.dispatch.dispatch_attempt import DispatchAttempt
from invoicing.domain.hashing.canonical_json import JsonValue, canonical_json_bytes
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.sri_reception import SriReception


class AttemptJournal:
    def __init__(self, objects: ObjectStore) -> None:
        self._objects = objects

    def request(self, attempt: DispatchAttempt, now: datetime) -> None:
        expected = attempt.request_record(now)
        observed = self._record(f"{attempt.journal_prefix}.request.json", expected)
        self._check_request(observed, expected)

    def verify_request(self, attempt: DispatchAttempt) -> datetime:
        stored = self._objects.get(f"{attempt.journal_prefix}.request.json")
        if stored is None:
            raise ValueError("Missing immutable request")
        observed = _decode(stored.content)
        self._check_request(observed, attempt.request_record())
        value = observed.get("createdAt")
        if (
            not isinstance(value, str)
            or (created := datetime.fromisoformat(value)).utcoffset() is None
        ):
            raise ValueError("Invalid immutable request timestamp")
        return created

    @staticmethod
    def _check_request(observed: dict[str, JsonValue], expected: dict[str, JsonValue]) -> None:
        if any(
            observed.get(field) != value
            for field, value in expected.items()
            if field != "createdAt"
        ):
            raise ValueError("Dispatch attempt does not match its immutable request")

    def result(self, attempt: DispatchAttempt) -> AttemptResult | None:
        stored = self._objects.get(f"{attempt.journal_prefix}.result.json")
        if stored is None:
            return None
        return _result(attempt, _decode(stored.content))

    def record_result(
        self, attempt: DispatchAttempt, receipt: SriReception, now: datetime
    ) -> AttemptResult:
        record = self._record(
            f"{attempt.journal_prefix}.result.json",
            result_record(attempt.permit.attempt_id, receipt, now),
        )
        return _result(attempt, record)

    def signed_bytes(self, attempt: DispatchAttempt) -> bytes:
        stored = self._objects.get(attempt.signed_key, version_id=attempt.signed_version)
        if stored is None:
            raise ValueError("Signed artifact is missing")
        content = decompress(stored.content)
        if sha256(content).hexdigest() != attempt.signed_hash:
            raise ValueError("Signed artifact digest mismatch")
        return content

    def _record(self, key: str, record: dict[str, JsonValue]) -> dict[str, JsonValue]:
        try:
            self._objects.put_if_absent(key, canonical_json_bytes(record))
        except PreconditionFailed:
            previous = self._objects.get(key)
            if previous is None:
                raise
            return _decode(previous.content)
        return record


def _result(attempt: DispatchAttempt, record: dict[str, JsonValue]) -> AttemptResult:
    if record.get("attemptId") != attempt.permit.attempt_id:
        raise ValueError("Receipt does not match its dispatch attempt")
    return AttemptResult.read(record)


def _decode(content: bytes) -> dict[str, JsonValue]:
    parsed: JsonValue = json.loads(content)
    if not isinstance(parsed, dict):
        raise ValueError("Invalid attempt evidence")
    return parsed
