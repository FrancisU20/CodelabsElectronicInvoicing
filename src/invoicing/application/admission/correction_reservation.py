from datetime import datetime

from invoicing.application.admission.admission_error import (
    DOCUMENT_NOT_CORRECTABLE,
    UNAVAILABLE,
    AdmissionError,
)
from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.correction_identity import CORRECTION_OWNER, CorrectionIdentity
from invoicing.application.admission.credit_tax_bases import INVOICE_VAT_BASE, RESERVED_VAT_BASE
from invoicing.application.admission.invoice_request import InvoiceRequest
from invoicing.application.admission.prepare_correction import CORRECTABLE_STATES, correction_header
from invoicing.application.document_effects import ABSENT, append_feed, enqueue_turn
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.series.grant_reason import GrantReason
from invoicing.application.series.grant_state import GrantState
from invoicing.application.series.series_identity import SeriesIdentity
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateOperation, StateStore
from invoicing.ports.state.state_value import StateValue


def correction_fields(identity: CorrectionIdentity | None) -> dict[str, StateValue]:
    if identity is None:
        return {}
    return {"baseRevision": identity.base_revision, "correctionId": identity.reference}


def read_correction(fields: dict[str, StateValue], document: str) -> CorrectionIdentity | None:
    if "correctionId" not in fields:
        return None
    reference = fields.get("correctionId")
    revision = fields.get("baseRevision")
    if not isinstance(reference, str) or type(revision) is not int or revision < 1:
        raise AdmissionError(UNAVAILABLE)
    return CorrectionIdentity(document, reference, revision)


def hold_correction(
    store: StateStore, request: InvoiceRequest, identity: CorrectionIdentity
) -> StatePatch:
    header = correction_header(store, request)
    status = header.attributes.get("fiscalStatus")
    if not isinstance(status, str):
        raise AdmissionError(DOCUMENT_NOT_CORRECTABLE)
    return StatePatch(
        header.key,
        StateChanges(assign={CORRECTION_OWNER: request.admission_key}),
        (
            StateCondition(
                equal={
                    "revision": identity.base_revision,
                    "issuerId": request.scope.issuer_id,
                    "fiscalEnvironment": request.scope.environment,
                    "fiscalStatus": status,
                },
                absent=frozenset({CORRECTION_OWNER, "closedWithoutCorrection"}),
            ),
        ),
    )


def grant_correction(
    store: StateStore,
    progress: DocumentProgress,
    admission_key: str,
    at: datetime,
    *,
    updates: dict[str, StateValue],
) -> tuple[StateOperation, ...]:
    key = document_header_key(progress.identifier)
    header = store.get_strong(key)
    if header is None:
        raise AdmissionError(UNAVAILABLE)
    match header.attributes:
        case {
            "seriesKey": str(series),
            "sequential": int(sequential),
            "fiscalStatus": str(status),
        } if type(sequential) is int and status in CORRECTABLE_STATES:
            grant_key = SeriesIdentity.read(series).grant(sequential, progress.revision)
            return (
                _activate_header(header, progress, admission_key, FiscalStatus(status), updates),
                _new_grant(grant_key, progress),
                enqueue_turn(progress, at),
                *append_feed(store, progress, FiscalStatus(status), at),
            )
        case _:
            raise AdmissionError(DOCUMENT_NOT_CORRECTABLE)


def _activate_header(
    header: StateItem,
    progress: DocumentProgress,
    admission_key: str,
    status: FiscalStatus,
    updates: dict[str, StateValue],
) -> StatePatch:
    return StatePatch(
        header.key,
        StateChanges(
            assign={**updates, "revision": progress.revision, "admissionKey": admission_key},
            remove=_obsolete_header_fields(header, updates),
        ),
        (
            StateCondition(
                equal={
                    "revision": progress.revision - 1,
                    CORRECTION_OWNER: admission_key,
                    "fiscalStatus": status,
                    "issuerId": progress.target.issuer_id,
                    "fiscalEnvironment": progress.target.environment,
                },
            ),
        ),
    )


def _obsolete_header_fields(header: StateItem, updates: dict[str, StateValue]) -> frozenset[str]:
    stale_vat_fields = frozenset(
        field
        for field in header.attributes.keys() - updates.keys()
        if field.startswith((INVOICE_VAT_BASE, RESERVED_VAT_BASE))
    )
    return stale_vat_fields | {
        "finalAt",
        "currentAttemptId",
        "errorCode",
        "authorizedKey",
        "authorizedVersionId",
        "authorizedSha256",
        "authorizationNumber",
        "authorizedAt",
        "sriAuthorizedAt",
    }


def _new_grant(key: StateKey, progress: DocumentProgress) -> StatePut:
    return StatePut(
        StateItem(
            key,
            {
                "documentId": progress.identifier,
                "revision": progress.revision,
                "reason": GrantReason.CORRECTION,
                "state": GrantState.PENDING,
            },
        ),
        (ABSENT,),
    )


def abandon_correction(
    identity: CorrectionIdentity, owner: str, target: AdmissionTarget
) -> StatePatch:
    return StatePatch(
        document_header_key(identity.document_id),
        StateChanges(remove=frozenset({CORRECTION_OWNER})),
        (
            StateCondition(
                equal={
                    CORRECTION_OWNER: owner,
                    "revision": identity.base_revision,
                    "issuerId": target.issuer_id,
                    "fiscalEnvironment": target.environment,
                }
            ),
        ),
    )
