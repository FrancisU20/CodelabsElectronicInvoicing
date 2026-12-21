from invoicing.application.admission.admission_activator import AdmissionActivator
from invoicing.application.admission.admission_anchor import AdmissionAnchor
from invoicing.application.admission.admission_decision import AdmissionDecision
from invoicing.application.admission.admission_error import (
    ABANDONED,
    BUSINESS_CONFLICT,
    IN_PROGRESS,
    NOT_CONFIRMED,
    NOT_FOUND,
    UNAVAILABLE,
    AdmissionError,
)
from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.admission.admission_outcome import AdmissionOutcome
from invoicing.application.admission.admission_request import AdmissionRequest
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.admission_state import AdmissionState
from invoicing.application.admission.batch_request import BatchRequest
from invoicing.application.admission.business_reservation import BusinessReservation
from invoicing.application.admission.decision_outcome import DecisionOutcome
from invoicing.application.admission.invoice_request import InvoiceRequest
from invoicing.application.series.numbering_mode import MODE, NumberingMode
from invoicing.application.series.series_error_code import conflict_code
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.reservation_state import ReservationState
from invoicing.ports.state.state_item import StateItem


class AdmissionResolution:
    def __init__(
        self, state: AdmissionState, journal: AdmissionJournal, activator: AdmissionActivator
    ) -> None:
        self._state = state
        self._journal = journal
        self._activator = activator

    def read(self, scope: AdmissionScope, document_id: str) -> AdmissionOutcome:
        header = self.confirmed_header(scope, document_id)
        status = header.attributes["fiscalStatus"]
        if status == FiscalStatus.ADMISSION_PENDING:
            return self._accepted(document_id)
        code = conflict_code(str(status), header.attributes.get("errorCode"))
        number = header.attributes.get("sequential")
        claimed = header.attributes.get(MODE) == NumberingMode.AUTOMATIC and isinstance(
            header.attributes.get("accessKey"), str
        )
        return AdmissionOutcome(
            document_id,
            FiscalStatus(str(status)),
            error_code=code,
            sequential=number if claimed and type(number) is int else None,
        )

    def confirmed_header(
        self, scope: AdmissionScope, identifier: str, *, batch: bool = False
    ) -> StateItem:
        header = self._state.header(identifier, batch=batch)
        if header is None or header.attributes.get("issuerId") != scope.issuer_id:
            raise AdmissionError(NOT_FOUND)
        fields = header.attributes
        if fields.get("fiscalEnvironment") != scope.environment:
            raise AdmissionError(NOT_FOUND)
        if (batch or "batchId" in fields) and fields.get("clientId") != scope.client_id:
            raise AdmissionError(NOT_FOUND)
        external = fields.get("batchExternalId" if batch else "externalId")
        owner = fields.get("admissionKey")
        status = fields.get("fiscalStatus")
        if (
            not isinstance(external, str)
            or not isinstance(owner, str)
            or not isinstance(status, str)
        ):
            raise AdmissionError(UNAVAILABLE)
        if status == FiscalStatus.ABANDONED:
            raise AdmissionError(NOT_CONFIRMED)
        if status != FiscalStatus.ADMISSION_PENDING:
            return header
        self._recover_activation(scope, identifier, owner, external)
        if not batch:
            return header
        recovered = self._state.header(identifier, batch=True)
        if recovered is None or recovered.attributes.get("fiscalStatus") != FiscalStatus.ACCEPTED:
            raise AdmissionError(UNAVAILABLE)
        return recovered

    def _recover_activation(
        self, scope: AdmissionScope, identifier: str, owner: str, external: str
    ) -> None:
        decision = self._journal.decision(scope.target, owner)
        if decision is None or decision.outcome != DecisionOutcome.COMMITTED:
            raise AdmissionError(NOT_CONFIRMED)
        if decision.document_id != identifier or decision.digest is None:
            raise AdmissionError(UNAVAILABLE)
        identity = BusinessReservation(
            owner, identifier, decision.digest, ReservationState.RESERVED
        )
        self._activator.apply(scope.target, external, identity, decision)

    def resolve(
        self,
        request: AdmissionRequest,
        anchor: AdmissionAnchor,
        decision: AdmissionDecision,
        *,
        replay: bool,
    ) -> AdmissionOutcome:
        correction = request.correction if isinstance(request, InvoiceRequest) else None
        if decision.outcome == DecisionOutcome.SUPERSEDED:
            if correction is not None:
                winner = self._state.reservation_for(request.reservation_key)
                if winner is None or winner.document_id != decision.document_id:
                    raise AdmissionError(IN_PROGRESS)
                return self.business_replay(request, winner)
            return self._resolve_superseded(request, decision.document_id)
        if decision.outcome == DecisionOutcome.ABANDONED:
            raise AdmissionError(ABANDONED)
        if decision.document_id != anchor.document_id or decision.digest != anchor.digest:
            raise AdmissionError(UNAVAILABLE)
        identity = BusinessReservation(
            request.admission_key,
            anchor.document_id,
            anchor.digest,
            ReservationState.RESERVED,
            correction,
        )
        self._activator.apply(request.scope.target, request.business_reference, identity, decision)
        return self._accepted(
            anchor.document_id,
            replay=replay,
            batch=isinstance(request, BatchRequest),
            revision=identity.correction.revision if identity.correction else None,
        )

    def _resolve_superseded(
        self, request: AdmissionRequest, winner_id: str | None
    ) -> AdmissionOutcome:
        if (
            winner_id is None
            or (header := self._state.header(winner_id, batch=isinstance(request, BatchRequest)))
            is None
        ):
            raise AdmissionError(IN_PROGRESS)
        if (
            header.attributes.get("issuerId") != request.scope.issuer_id
            or header.attributes.get("fiscalEnvironment") != request.scope.environment
        ):
            raise AdmissionError(IN_PROGRESS)
        status = header.attributes.get("fiscalStatus")
        if status == FiscalStatus.ABANDONED:
            raise AdmissionError(ABANDONED)
        owner = header.attributes.get("admissionKey")
        if not isinstance(owner, str):
            raise AdmissionError(IN_PROGRESS)
        if status == FiscalStatus.ADMISSION_PENDING:
            decision = self._journal.decision(request.scope.target, owner)
            if decision is not None and decision.outcome == DecisionOutcome.ABANDONED:
                raise AdmissionError(ABANDONED)
        current = self._state.reservation_for(request.reservation_key)
        if current is None:
            raise AdmissionError(IN_PROGRESS)
        same_owner = current.owner == owner
        same_document = current.document_id == winner_id
        if same_owner != same_document:
            raise AdmissionError(IN_PROGRESS)
        return self.business_replay(request, current)

    def business_replay(
        self, request: AdmissionRequest, reservation: BusinessReservation
    ) -> AdmissionOutcome:
        if reservation.digest != request.digest:
            raise AdmissionError(BUSINESS_CONFLICT)
        if reservation.state == ReservationState.RESERVED:
            raise AdmissionError(IN_PROGRESS)
        return self._accepted(
            reservation.document_id,
            replay=True,
            batch=isinstance(request, BatchRequest),
            revision=reservation.correction.revision if reservation.correction else None,
        )

    def _accepted(
        self,
        document_id: str,
        *,
        replay: bool = False,
        revision: int | None = None,
        batch: bool = False,
    ) -> AdmissionOutcome:
        header = self._state.header(document_id, batch=batch)
        status = header.attributes.get("fiscalStatus") if header is not None else None
        if not isinstance(status, str) or status == FiscalStatus.ADMISSION_PENDING:
            return AdmissionOutcome(document_id, FiscalStatus.ACCEPTED, replay, revision)
        return AdmissionOutcome(document_id, FiscalStatus(status), replay, revision)
