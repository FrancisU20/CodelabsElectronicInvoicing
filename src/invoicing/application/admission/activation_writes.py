from datetime import datetime, timedelta

from invoicing.application.admission.admission_error import UNAVAILABLE, AdmissionError
from invoicing.application.admission.admission_records import (
    admission_state_key,
    batch_header_key,
)
from invoicing.application.admission.admission_writes import change, create
from invoicing.application.admission.business_reservation import BusinessReservation
from invoicing.application.batch_schedule import schedule_batch
from invoicing.application.document_effects import (
    IMPORT_OPERATION,
    append_feed,
    enqueue_turn,
)
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.due_index import (
    DUE_ATTRIBUTES,
)
from invoicing.application.series.numbering_mode import MODE, NumberingMode
from invoicing.application.series.series_identity import SeriesIdentity
from invoicing.domain.states.admission_record_state import AdmissionRecordState
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.reservation_state import ReservationState
from invoicing.domain.states.transition import Transition
from invoicing.domain.states.transition_cause import TransitionCause
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_store import StateOperation, StateStore

TRANSPORT_TTL = timedelta(days=30)
TRANSPORT_EXPIRY_ATTRIBUTE = "expiresAt"


class ActivationWrites:
    def __init__(self, store: StateStore, observer: TransitionObserver) -> None:
        self._store = store
        self._observer = observer

    def controls(
        self, reference: StateKey, reservation: BusinessReservation, at: datetime
    ) -> tuple[StateOperation, ...]:
        identifier, key = reservation.document_id, reservation.owner
        activated = AdmissionRecordState.apply(
            Transition(AdmissionRecordState.PENDING, AdmissionRecordState.ACTIVE), self._observer
        )
        reserved = ReservationState.apply(
            Transition(reservation.state, ReservationState.ACTIVE), self._observer
        )
        return (
            change(
                admission_state_key(key),
                {"state": activated},
                {"state": AdmissionRecordState.PENDING, "resourceId": identifier},
                remove=DUE_ATTRIBUTES,
            ),
            change(
                reference,
                {"state": reserved},
                {
                    "state": ReservationState.RESERVED,
                    "ownerAdmissionKey": key,
                    "resourceId": identifier,
                    "payloadHash": reservation.digest,
                },
            ),
            create(
                StateKey(f"IDEM#{key}", "REQUEST"),
                {
                    "resourceId": identifier,
                    "payloadHash": reservation.digest,
                    TRANSPORT_EXPIRY_ATTRIBUTE: int((at + TRANSPORT_TTL).timestamp()),
                },
            ),
        )

    def resource(
        self, document: DocumentProgress, key: str, at: datetime, stored: StateItem
    ) -> tuple[StateOperation, ...]:
        accepted = FiscalStatus.apply(
            Transition(
                FiscalStatus.ADMISSION_PENDING, FiscalStatus.ACCEPTED, TransitionCause.ACTIVATION
            ),
            self._observer,
        )
        batch = stored.key == batch_header_key(document.identifier)
        header = change(
            stored.key,
            {
                "fiscalStatus": accepted,
                **(
                    schedule_batch(document.target.environment, document.identifier, at)
                    if batch
                    else {}
                ),
            },
            {
                "admissionKey": key,
                "fiscalStatus": FiscalStatus.ADMISSION_PENDING,
                **(
                    {"issuerId": document.target.issuer_id}
                    if batch and self._store.bulk_groups.slots
                    else {}
                ),
            },
        )
        if batch:
            return header, enqueue_turn(document, at, operation=IMPORT_OPERATION)
        return (
            header,
            *self._record_number(document, stored),
            enqueue_turn(document, at),
            *append_feed(self._store, document, accepted, at),
        )

    def _record_number(
        self, document: DocumentProgress, header: StateItem
    ) -> tuple[StateOperation, ...]:
        if (
            header.attributes.get(MODE) == NumberingMode.AUTOMATIC
            and "sequential" not in header.attributes
        ):
            return ()
        match header.attributes:
            case {"seriesKey": str(partition), "sequential": int(sequential)}:
                series = SeriesIdentity.read(partition)
                if series.environment != document.target.environment:
                    raise AdmissionError(UNAVAILABLE)
                number = series.number(sequential)
                if self._store.get_strong(number) is not None:
                    return ()
                return (create(number, {"documentId": document.identifier}),)
            case _ if (
                "seriesKey" not in header.attributes and "sequential" not in header.attributes
            ):
                return ()
            case _:
                raise AdmissionError(UNAVAILABLE)
