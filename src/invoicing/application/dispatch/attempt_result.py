from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from re import fullmatch

from invoicing.domain.dispatch.return_classification import ReturnClassification
from invoicing.domain.dispatch.return_code import ReturnCode
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.services.reception_status import ReceptionStatus
from invoicing.ports.services.sri_reception import SriReception
from invoicing.ports.services.transport_failure import TransportFailure


@dataclass(frozen=True, slots=True)
class AttemptResult:
    outcome: ReceptionStatus
    classification: ReturnClassification | None
    recorded_at: datetime
    transport_failure: TransportFailure | None = None
    rejection_codes: tuple[str, ...] = ()
    verified_processing_response: bool = False
    client_error: bool = False

    @property
    def service_healthy(self) -> bool | None:
        if self.client_error or self.transport_failure in {
            TransportFailure.POOL_TIMEOUT,
            TransportFailure.SEND_LEASE_EXPIRED,
        }:
            return None
        return self.outcome in {ReceptionStatus.RECEIVED, ReceptionStatus.RETURNED}

    @property
    def key_processing(self) -> bool:
        return (
            self.outcome == ReceptionStatus.RETURNED
            and self.classification == ReturnClassification.RECONCILE
            and self.transport_failure is None
            and self.verified_processing_response
            and bool(self.rejection_codes)
            and all(code == ReturnCode.ACCESS_KEY_PROCESSING for code in self.rejection_codes)
        )

    @property
    def returned(self) -> bool:
        return (
            self.outcome == ReceptionStatus.RETURNED
            and self.classification == ReturnClassification.RETURNED
        )

    @property
    def unclassified(self) -> bool:
        return (
            self.outcome == ReceptionStatus.RETURNED and self.classification is None
        ) or self.transport_failure == TransportFailure.INVALID_SOAP

    @property
    def fiscal_status(self) -> FiscalStatus:
        if self.outcome == ReceptionStatus.RECEIVED:
            return FiscalStatus.SRI_RECEIVED
        if self.returned:
            return FiscalStatus.RETURNED
        return FiscalStatus.RECONCILING

    @classmethod
    def read(cls, record: dict[str, JsonValue]) -> AttemptResult:
        match record:
            case {"outcome": str(outcome), "classification": classification, "recordedAt": str(at)}:
                if classification is not None and not isinstance(classification, str):
                    raise ValueError("Invalid receipt classification")
                recorded = datetime.fromisoformat(at)
                if recorded.utcoffset() is None:
                    raise ValueError("Invalid receipt timestamp")
                return cls(
                    ReceptionStatus(outcome),
                    ReturnClassification(classification) if classification else None,
                    recorded,
                    _transport_failure(record.get("transportFailure")),
                    _rejection_codes(record.get("messages")),
                    record.get("processingKeyVerified") is True
                    and isinstance(digest := record.get("responseSha256"), str)
                    and fullmatch(r"[a-f0-9]{64}", digest) is not None,
                    record.get("clientError") is True,
                )
            case _:
                raise ValueError("Invalid dispatch result")


def classify(receipt: SriReception) -> ReturnClassification | None:
    if receipt.status != ReceptionStatus.RETURNED or not receipt.codes:
        return None
    if any(code not in ReturnCode for code in receipt.codes):
        return None
    if any(
        ReturnCode(code).classification == ReturnClassification.RECONCILE for code in receipt.codes
    ):
        return ReturnClassification.RECONCILE
    return ReturnClassification.RETURNED


def result_record(attempt_id: str, receipt: SriReception, now: datetime) -> dict[str, JsonValue]:
    messages: list[JsonValue] = [
        {"identificador": item.identifier, "mensaje": item.message, "tipo": item.kind}
        for item in receipt.messages
    ] or [{"identificador": code, "mensaje": None, "tipo": None} for code in receipt.codes]
    result: dict[str, JsonValue] = {
        "attemptId": attempt_id,
        "outcome": receipt.status,
        "classification": classify(receipt),
        "messages": messages,
        "recordedAt": now.isoformat(),
    }
    if receipt.transport_failure or receipt.status in {
        ReceptionStatus.PRE_SEND_FAILURE,
        ReceptionStatus.UNCERTAIN,
    }:
        result["transportFailure"] = receipt.transport_failure or TransportFailure.UNKNOWN_TRANSPORT
    if receipt.client_error:
        result["clientError"] = True
    if receipt.processing_key_verified:
        result["processingKeyVerified"] = True
    if receipt.response:
        result["responseSha256"] = sha256(receipt.response).hexdigest()
    return result


def _transport_failure(value: JsonValue) -> TransportFailure | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("Invalid transport failure")
    return TransportFailure(value)


def _rejection_codes(messages: JsonValue) -> tuple[str, ...]:
    if not isinstance(messages, list):
        return ()
    codes = tuple(
        code
        for entry in messages
        if isinstance(entry, dict) and isinstance(code := entry.get("identificador"), str)
    )
    return codes if len(codes) == len(messages) else ()
