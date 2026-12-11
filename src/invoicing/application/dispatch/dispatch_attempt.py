from dataclasses import dataclass
from datetime import datetime

from invoicing.application.dispatch.dispatch_permit import DispatchPermit
from invoicing.application.dispatch.dispatch_settings import RECEIVE_OPERATION
from invoicing.application.series.series_document import SeriesDocument
from invoicing.domain.hashing.canonical_json import JsonValue


@dataclass(frozen=True, slots=True)
class DispatchAttempt:
    document: SeriesDocument
    permit: DispatchPermit
    access_key: str
    signed_key: str
    signed_version: str
    signed_hash: str
    turn_version: int

    @property
    def journal_prefix(self) -> str:
        target = self.document.progress.target
        return "/".join(
            (
                "attempts",
                target.environment,
                target.issuer_id,
                self.access_key,
                self.permit.attempt_id,
            )
        )

    def request_record(self, now: datetime | None = None) -> dict[str, JsonValue]:
        progress = self.document.progress
        return {
            "attemptId": self.permit.attempt_id,
            "documentId": progress.identifier,
            "issuerId": progress.target.issuer_id,
            "fiscalEnvironment": progress.target.environment,
            "accessKey": self.access_key,
            "revision": progress.revision,
            "signedKey": self.signed_key,
            "signedVersionId": self.signed_version,
            "signedSha256": self.signed_hash,
            "turnVersion": self.turn_version,
            "operation": RECEIVE_OPERATION,
            **({"createdAt": now.isoformat()} if now is not None else {}),
        }
