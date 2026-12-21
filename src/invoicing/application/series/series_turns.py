from dataclasses import replace
from datetime import datetime, timedelta
from re import fullmatch
from secrets import randbelow, randbits

from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.admission.credit_release import release_credit
from invoicing.application.admission.retention_window import terminal_fields
from invoicing.application.document_effects import ABSENT, append_feed, enqueue_turn
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.due_index import epoch_ms
from invoicing.application.outbox.outbox_effect import OutboxEffect
from invoicing.application.security.access_error import AccessError
from invoicing.application.security.access_error_code import AccessErrorCode
from invoicing.application.security.client_access import ClientAccess
from invoicing.application.series.bulk_turns import guarded_hold, wake_after_conflict
from invoicing.application.series.grant_reason import GrantReason
from invoicing.application.series.grant_state import GrantState
from invoicing.application.series.invoice_number import InvoiceNumber
from invoicing.application.series.numbering_mode import MODE, NumberingMode
from invoicing.application.series.series_claims import CLAIMED, VOIDED, SeriesClaims
from invoicing.application.series.series_counter import SeriesCounter
from invoicing.application.series.series_document import UNASSIGNED, SeriesDocument
from invoicing.application.series.series_error_code import SeriesErrorCode
from invoicing.application.series.series_identity import MAX_SEQUENTIAL
from invoicing.application.series.series_updates import HOLD_FIELDS, hold_document, update_document
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.series_turn_state import SeriesTurnState
from invoicing.domain.states.transition import Transition
from invoicing.domain.states.transition_cause import TransitionCause
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.domain.ulid import ULID_ENTROPY_BITS, encode_ulid
from invoicing.ports.services.clock import Clock
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_check import StateCheck
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_store import StateOperation, StateStore
from invoicing.ports.state.state_value import StateValue

NUMERIC_CODE_LIMIT = 10**8
ORDER_HOLD_MAX = timedelta(seconds=60)
SERIES_NOT_INITIALIZED_METRIC = "SeriesNotInitialized"
SERIES_GAP_STILL_OPEN_METRIC = "SeriesGapStillOpen"
CLIENT_BLOCK_RETRY = timedelta(seconds=60)
CLIENT_BLOCKED_METRIC = "DispatchBlockedByClient"
CLIENT_CHECK_UNAVAILABLE_METRIC = "ClientCheckUnavailable"
MISSING_CLIENT_BINDING_METRIC = "MissingClientBinding"
TURN_CANDIDATES = frozenset(
    {FiscalStatus.ACCEPTED, FiscalStatus.ORDER_HOLD, FiscalStatus.GAP_DECISION_REQUIRED}
)
CORRECTION_CANDIDATES = frozenset({FiscalStatus.RETURNED, FiscalStatus.NOT_AUTHORIZED})
GAP_FIELDS = frozenset({"openGap", "gapDocumentId"})


class SeriesTurns:
    def __init__(
        self,
        store: StateStore,
        claims: SeriesClaims,
        clock: Clock,
        observer: TransitionObserver,
        *,
        hold: timedelta = ORDER_HOLD_MAX,
    ) -> None:
        if hold <= timedelta():
            raise ValueError("Order hold must be positive")
        self._store = store
        self._claims = claims
        self._clock = clock
        self._observer = observer
        self._hold = hold
        self._clients = ClientAccess(store, clock)

    def load(
        self, progress: DocumentProgress, *, include_newer: bool = False
    ) -> SeriesDocument | None:
        return SeriesDocument.load(self._store, progress, include_newer=include_newer)

    def prepare(self, document: SeriesDocument | None) -> OutboxEffect:
        now = self._clock.now()
        retry_at = epoch_ms(now + self._hold)
        if document is None:
            return OutboxEffect(retry_at=retry_at)
        if document.status not in TURN_CANDIDATES | CORRECTION_CANDIDATES:
            return OutboxEffect()
        if not self._can_start(document):
            return OutboxEffect(retry_at=epoch_ms(now + CLIENT_BLOCK_RETRY))
        return self._prepare_turn(document, now, retry_at)

    def _prepare_turn(self, document: SeriesDocument, now: datetime, retry_at: int) -> OutboxEffect:
        stored = self._store.get_strong(document.series.counter)
        if stored is None:
            self._observer.increment(SERIES_NOT_INITIALIZED_METRIC)
            operations = (
                StateCheck(document.series.counter, (ABSENT,)),
                update_document(
                    document, StateChanges(assign={"errorCode": SeriesErrorCode.NOT_INITIALIZED})
                ),
            )
            return OutboxEffect(operations, retry_at)
        counter = SeriesCounter.read(stored)
        if document.automatic != (NumberingMode.read(stored) is NumberingMode.AUTOMATIC):
            raise ValueError("Series numbering mismatch")
        if counter.frozen:
            return OutboxEffect(retry_at=retry_at)
        if document.sequential == UNASSIGNED:
            return self._assign(document, counter, now)
        if document.sequential < counter.next_number:
            return self._prepare_granted(document, counter, now, retry_at)
        if document.status in CORRECTION_CANDIDATES:
            return OutboxEffect()
        if document.sequential > counter.next_number:
            return self._wait(document, counter, now)
        if counter.in_flight is not None:
            return self._current_number_busy(document, now)
        return self._take(document, counter, now)

    def _assign(
        self, document: SeriesDocument, counter: SeriesCounter, now: datetime
    ) -> OutboxEffect:
        if not document.automatic or counter.open_gap is not None:
            raise ValueError("Unexpected automatic series state")
        if counter.in_flight is not None:
            return _defer_assignment(now)
        if not 1 <= counter.next_number <= MAX_SEQUENTIAL:
            return self._conflict(document, SeriesErrorCode.EXHAUSTED, now)
        if counter.last_date and document.issue_date < counter.last_date:
            return self._conflict(document, SeriesErrorCode.DATE_ORDER_VIOLATION, now)
        index = document.series.number(counter.next_number)
        if self._store.get_strong(index):
            return _defer_assignment(now)
        idle = counter.idle_condition()
        guard = replace(
            idle,
            equal={**idle.equal, MODE: NumberingMode.AUTOMATIC},
            absent=idle.absent | {"openGap"},
        )
        owner = StateChanges(assign={"documentId": document.progress.identifier})
        return OutboxEffect(
            (
                StateCheck(counter.key, (guard,)),
                StatePatch(index, owner, (ABSENT,)),
                update_document(document, StateChanges(assign={"sequential": counter.next_number})),
                enqueue_turn(document.progress, now),
            )
        )

    def _prepare_granted(
        self, document: SeriesDocument, counter: SeriesCounter, now: datetime, retry_at: int
    ) -> OutboxEffect:
        progress = document.progress
        key = document.series.grant(document.sequential, progress.revision)
        grant = self._store.get_strong(key)
        if grant is None:
            if document.status in CORRECTION_CANDIDATES:
                return OutboxEffect()
            return self._conflict(document, SeriesErrorCode.ALREADY_CLAIMED, now)
        reason = grant.attributes.get("reason")
        if not _valid_grant(document, grant.attributes, reason):
            return OutboxEffect()
        if counter.in_flight is not None:
            return OutboxEffect(retry_at=retry_at)
        claim = self._claims.read(document.series.claim(document.sequential))
        if claim is None or (
            claim.get("outcome") != CLAIMED or claim.get("documentId") != progress.identifier
        ):
            return OutboxEffect()
        return self._take_grant(document, counter, key, GrantReason(str(reason)), now)

    def _take_grant(
        self,
        document: SeriesDocument,
        counter: SeriesCounter,
        key: StateKey,
        reason: GrantReason,
        now: datetime,
    ) -> OutboxEffect:
        progress = document.progress
        SeriesTurnState.apply(Transition(counter.status, SeriesTurnState.HELD), self._observer)
        held = GrantState.apply(Transition(GrantState.PENDING, GrantState.HELD), self._observer)
        grant = StatePatch(
            key,
            StateChanges(assign={"state": held}),
            (
                StateCondition(
                    equal={
                        "documentId": progress.identifier,
                        "revision": progress.revision,
                        "reason": reason,
                        "state": GrantState.PENDING,
                    }
                ),
            ),
        )
        header = update_document(
            document,
            StateChanges(assign={"grantedSigningRevision": progress.revision}),
        )
        return OutboxEffect(
            (
                self._take_counter(document, counter, now, reason=reason),
                grant,
                header,
                enqueue_turn(progress, now),
            )
        )

    def _can_start(self, document: SeriesDocument) -> bool:
        client = document.client_id
        if client is None:
            self._observer.increment(MISSING_CLIENT_BINDING_METRIC)
            self._observer.increment(CLIENT_BLOCKED_METRIC)
            return False
        try:
            self._clients.profile(client)
        except AccessError as error:
            claim = (
                self._claims.read(document.series.claim(document.sequential))
                if document.sequential
                else None
            )
            can_resume = (
                claim is not None
                and claim.get("outcome") == CLAIMED
                and claim.get("documentId") == document.progress.identifier
            )
            if error.code is AccessErrorCode.AUTHORIZATION_UNAVAILABLE:
                self._observer.increment(CLIENT_CHECK_UNAVAILABLE_METRIC)
            elif not can_resume:
                self._observer.increment(CLIENT_BLOCKED_METRIC)
            return can_resume
        return True

    def _current_number_busy(self, document: SeriesDocument, now: datetime) -> OutboxEffect:
        claim = self._claims.read(document.series.claim(document.sequential))
        if claim is not None and claim.get("documentId") != document.progress.identifier:
            return self._conflict(document, SeriesErrorCode.ALREADY_CLAIMED, now)
        return OutboxEffect(retry_at=epoch_ms(now + self._hold))

    def _wait(
        self, document: SeriesDocument, counter: SeriesCounter, now: datetime
    ) -> OutboxEffect:
        deadline = epoch_ms(now + self._hold)
        if document.status == FiscalStatus.ACCEPTED:
            hold = hold_document(document, deadline, self._observer)
            guards = guarded_hold(self._store, document, counter, hold)
            feed = append_feed(self._store, document.progress, FiscalStatus.ORDER_HOLD, now)
            return OutboxEffect((*(guards or (hold,)), *feed), None if guards else deadline)
        if document.hold_until is not None and epoch_ms(now) < document.hold_until:
            return OutboxEffect(retry_at=document.hold_until)
        if document.status == FiscalStatus.ORDER_HOLD:
            renewal = hold_document(document, deadline, self._observer)
            if delegated := guarded_hold(self._store, document, counter, renewal):
                return OutboxEffect(delegated)
        if counter.in_flight is not None:
            return OutboxEffect(retry_at=deadline)
        predecessor = self._predecessor_checks(document.series.number(counter.next_number))
        if predecessor is None:
            return OutboxEffect(retry_at=deadline)
        if counter.open_gap is not None:
            if counter.gap_document != document.progress.identifier:
                return OutboxEffect(retry_at=deadline)
            self._observer.increment(SERIES_GAP_STILL_OPEN_METRIC)
        return OutboxEffect(self._open_gap(document, counter, now, predecessor), deadline)

    def _predecessor_checks(self, number: StateKey) -> tuple[StateCheck, ...] | None:
        indexed = self._store.get_strong(number)
        if indexed is None:
            return (StateCheck(number, (ABSENT,)),)
        document_id = indexed.attributes.get("documentId")
        if not isinstance(document_id, str):
            return None
        header_key = document_header_key(document_id)
        header = self._store.get_strong(header_key)
        if header is None or header.attributes.get("fiscalStatus") != FiscalStatus.CONFLICT:
            return None
        return (
            StateCheck(number, (StateCondition(equal={"documentId": document_id}),)),
            StateCheck(
                header_key, (StateCondition(equal={"fiscalStatus": FiscalStatus.CONFLICT}),)
            ),
        )

    def _open_gap(
        self,
        document: SeriesDocument,
        counter: SeriesCounter,
        now: datetime,
        predecessor: tuple[StateCheck, ...],
    ) -> tuple[StateOperation, ...]:
        if counter.open_gap is not None:
            counter_update: StateOperation = StateCheck(counter.key, (counter.gap_condition(),))
        else:
            SeriesTurnState.apply(
                Transition(counter.status, SeriesTurnState.GAP_OPEN), self._observer
            )
            counter_update = StatePatch(
                counter.key,
                StateChanges(
                    assign={
                        "openGap": counter.next_number,
                        "gapDocumentId": document.progress.identifier,
                        "turnVersion": counter.version + 1,
                    }
                ),
                (counter.idle_condition(),),
            )
        return (
            counter_update,
            *predecessor,
            *self._announce_gap(document, counter, now),
        )

    def _announce_gap(
        self, document: SeriesDocument, counter: SeriesCounter, now: datetime
    ) -> tuple[StateOperation, ...]:
        changes: dict[str, StateValue] = {"waitingForSequence": counter.next_number}
        status = document.status
        if status != FiscalStatus.GAP_DECISION_REQUIRED:
            status = FiscalStatus.apply(
                Transition(status, FiscalStatus.GAP_DECISION_REQUIRED), self._observer
            )
            changes["fiscalStatus"] = status
        elif counter.open_gap is not None:
            return ()
        return (
            update_document(document, StateChanges(assign=changes)),
            *append_feed(
                self._store, document.progress, status, now, missing_sequential=counter.next_number
            ),
        )

    def _take(
        self, document: SeriesDocument, counter: SeriesCounter, now: datetime
    ) -> OutboxEffect:
        key = document.series.claim(document.sequential)
        previous = self._claims.read(key)
        if previous is not None and previous.get("documentId") != document.progress.identifier:
            return self._conflict(document, SeriesErrorCode.ALREADY_CLAIMED, now)
        if previous is None:
            indexed = self._store.get_strong(document.series.number(document.sequential))
            if indexed is None:
                return OutboxEffect(retry_at=epoch_ms(now + self._hold))
            if indexed.attributes.get("documentId") != document.progress.identifier:
                return self._conflict(document, SeriesErrorCode.ALREADY_CLAIMED, now)
        if counter.last_date is not None and document.issue_date < counter.last_date:
            return self._conflict(document, SeriesErrorCode.DATE_ORDER_VIOLATION, now)
        claimed = self._number_claimed(document)
        numeric = f"{randbelow(NUMERIC_CODE_LIMIT):08d}"
        SeriesTurnState.apply(Transition(counter.status, SeriesTurnState.HELD), self._observer)
        stored = (
            previous
            if previous is not None
            else self._claims.reserve(
                key,
                {
                    "outcome": CLAIMED,
                    "documentId": document.progress.identifier,
                    **({"numericCode": numeric} if document.automatic else {}),
                },
            )
        )
        if (
            stored.get("outcome") != CLAIMED
            or stored.get("documentId") != document.progress.identifier
        ):
            return self._conflict(document, SeriesErrorCode.ALREADY_CLAIMED, now)
        if document.automatic:
            saved = stored.get("numericCode")
            if not isinstance(saved, str) or not fullmatch("[0-9]{8}", saved):
                raise ValueError("Invalid automatic claim")
            numeric = saved
        waiting = self._gap_document(document, counter)
        reset = self._reset_gap_document(waiting, now)
        following = (waiting.progress, FiscalStatus.ORDER_HOLD) if waiting is not None else None
        return OutboxEffect(
            (
                self._take_counter(document, counter, now),
                update_document(
                    document,
                    StateChanges(
                        assign={
                            "fiscalStatus": claimed,
                            "accessKey": _access_key(document, numeric),
                        },
                        remove=HOLD_FIELDS | {"errorCode"},
                    ),
                ),
                enqueue_turn(document.progress, now),
                *reset,
                *append_feed(self._store, document.progress, claimed, now, following=following),
            )
        )

    def _number_claimed(self, document: SeriesDocument) -> FiscalStatus:
        cause = TransitionCause.STANDARD
        if document.status == FiscalStatus.GAP_DECISION_REQUIRED:
            waiting_for = document.waiting_for
            evidence = (
                self._claims.read(document.series.claim(waiting_for))
                if waiting_for is not None
                else None
            )
            if evidence is not None and evidence.get("outcome") == VOIDED:
                cause = TransitionCause.SKIP_WITH_TURN
        return FiscalStatus.apply(
            Transition(document.status, FiscalStatus.NUMBER_CLAIMED, cause), self._observer
        )

    def _take_counter(
        self,
        document: SeriesDocument,
        counter: SeriesCounter,
        now: datetime,
        *,
        reason: GrantReason | None = None,
    ) -> StatePatch:
        granted: dict[str, StateValue] = (
            {"inFlightKind": reason, "inFlightRevision": document.progress.revision}
            if reason is not None
            else {}
        )
        return StatePatch(
            counter.key,
            StateChanges(
                assign={
                    **granted,
                    "inFlightSeq": document.sequential,
                    "inFlightAttemptId": encode_ulid(now, randbits(ULID_ENTROPY_BITS)),
                    "inFlightDocumentId": document.progress.identifier,
                    "turnVersion": counter.version + 1,
                },
                remove=GAP_FIELDS if reason is None else frozenset(),
            ),
            (counter.idle_condition(),),
        )

    def _gap_document(
        self, document: SeriesDocument, counter: SeriesCounter
    ) -> SeriesDocument | None:
        if counter.gap_document is None or counter.gap_document == document.progress.identifier:
            return None
        header = self._store.get_strong(document_header_key(counter.gap_document))
        revision = header.attributes.get("revision") if header is not None else None
        if header is None or type(revision) is not int:
            raise ValueError("Invalid waiting document")
        progress = DocumentProgress(document.progress.target, counter.gap_document, revision)
        waiting = SeriesDocument.read(header, progress)
        if waiting is None or waiting.series != document.series:
            raise ValueError("Invalid waiting document")
        return waiting if waiting.status == FiscalStatus.GAP_DECISION_REQUIRED else None

    def _reset_gap_document(
        self, waiting: SeriesDocument | None, now: datetime
    ) -> tuple[StateOperation, ...]:
        if waiting is None:
            return ()
        return (
            hold_document(
                waiting,
                epoch_ms(now + self._hold),
                self._observer,
                cause=TransitionCause.PREDECESSOR_TAKES_TURN,
            ),
        )

    def _conflict(
        self, document: SeriesDocument, code: SeriesErrorCode, now: datetime
    ) -> OutboxEffect:
        status = FiscalStatus.apply(
            Transition(document.status, FiscalStatus.CONFLICT), self._observer
        )
        patch = update_document(
            document,
            StateChanges(
                assign={"fiscalStatus": status, "errorCode": code, **terminal_fields(status, now)},
                remove=HOLD_FIELDS,
            ),
        )
        credit_release = (
            release_credit(self._store.get_strong(patch.key), document.progress.target)
            if document.series.document_type
            in (DocumentFamily.CREDIT_NOTE, DocumentFamily.DEBIT_NOTE)
            else ()
        )
        return OutboxEffect(
            (
                patch,
                *credit_release,
                *wake_after_conflict(self._store, document, now),
                *append_feed(self._store, document.progress, status, now, error_code=code),
            )
        )


def _defer_assignment(now: datetime) -> OutboxEffect:
    return OutboxEffect(retry_at=epoch_ms(now + timedelta(seconds=1 + randbelow(5))))


def _access_key(document: SeriesDocument, numeric: str) -> str:
    number = InvoiceNumber(document.series, document.sequential, document.issue_date)
    return number.access_key(numeric)


def _valid_grant(
    document: SeriesDocument, fields: dict[str, StateValue], reason: StateValue
) -> bool:
    return (
        isinstance(reason, str)
        and reason in GrantReason
        and reason == GrantReason.CORRECTION
        and document.status in CORRECTION_CANDIDATES
        and fields.get("state") == GrantState.PENDING
        and fields.get("documentId") == document.progress.identifier
        and fields.get("revision") == document.progress.revision
    )
