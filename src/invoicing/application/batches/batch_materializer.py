from dataclasses import dataclass, replace
from typing import cast

from invoicing.application.admission.admission_error import (
    IN_PROGRESS,
    INVALID_REQUEST,
    UNAVAILABLE,
    AdmissionError,
)
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.admission_service import AdmissionService
from invoicing.application.admission.invoice_request import InvoiceRequest
from invoicing.application.batches.batch_counters import DUPLICATE, REJECTED, ROW_STATE, counter
from invoicing.application.batches.import_row import ImportRow
from invoicing.application.signing.signing_error import SigningError
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import PayloadValue
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.state.state_store import StateOperation
from invoicing.ports.state.state_value import StateValue


@dataclass(frozen=True, slots=True)
class BatchMaterializer:
    service: AdmissionService
    scope: AdmissionScope

    def effects(self, row: ImportRow) -> tuple[dict[str, StateValue], tuple[StateOperation, ...]]:
        if row.checkpoint.target != self.scope.target:
            raise ValueError("Foreign batch")
        fields: dict[str, StateValue] = {"externalId": str(row.payload["externalId"])}
        try:
            request = InvoiceRequest.from_payload(
                self.scope,
                row.document_id,
                cast(dict[str, PayloadValue], row.payload),
                DocumentFamily(str(row.payload["documentType"])),
            )
            request = replace(request, admission_key=row.checkpoint.admission_key)
            existing, writes = self.service.prepare_row(request, row)
            if existing:
                fields["existingDocumentId"] = existing
                return {**fields, ROW_STATE: DUPLICATE}, (counter(row.key, DUPLICATE),)
            status = FiscalStatus.ACCEPTED
            return {**fields, ROW_STATE: status}, (*writes, counter(row.key, status))
        except AdmissionError as error:
            if error.code in (IN_PROGRESS, UNAVAILABLE):
                raise
            fields["errorCode"] = error.code
        except SigningError as failure:
            fields["errorCode"] = failure.code
        except ValueError:
            fields["errorCode"] = INVALID_REQUEST
        return {**fields, ROW_STATE: REJECTED}, (counter(row.key, REJECTED),)
