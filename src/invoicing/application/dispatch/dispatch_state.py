from invoicing.application.admission.correction_identity import CORRECTION_OWNER
from invoicing.application.dispatch.attempt_state import AttemptState
from invoicing.application.dispatch.dispatch_attempt import DispatchAttempt
from invoicing.application.dispatch.dispatch_context import DispatchContext
from invoicing.application.dispatch.dispatch_permit import DispatchPermit
from invoicing.application.document_effects import ABSENT
from invoicing.application.fiscal_generation import STALE_GENERATION_WORK, generation_can_process
from invoicing.application.series.series_counter import SeriesCounter
from invoicing.application.series.series_document import SeriesDocument
from invoicing.application.stale_fiscal_generation import StaleFiscalGeneration
from invoicing.domain.dispatch.attempt_phase import AttemptPhase
from invoicing.domain.dispatch.dispatch_lane import DispatchLane
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_check import StateCheck
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateStore


class DispatchState:
    def __init__(self, store: StateStore, observer: TransitionObserver) -> None:
        self._store = store
        self._observer = observer

    def context(self, document: SeriesDocument, lane: DispatchLane) -> DispatchContext | None:
        item = self._store.get_strong(document.series.counter)
        if item is None:
            return None
        counter = SeriesCounter.read(item)
        if (
            counter.frozen
            or counter.document_id != document.progress.identifier
            or counter.attempt_id is None
            or (
                counter.granted_revision is not None
                and counter.granted_revision != document.progress.revision
            )
        ):
            return None
        permit = DispatchPermit(document.progress, counter.attempt_id, lane)
        return self._snapshot(document, counter, permit)

    def _snapshot(
        self, document: SeriesDocument, counter: SeriesCounter, permit: DispatchPermit
    ) -> DispatchContext | None:
        header = self._store.get_strong(permit.header)
        if header is None or SeriesDocument.read(header, document.progress) != document:
            return None
        if (
            document.status == FiscalStatus.SUBMITTING
            and header.attributes.get("currentAttemptId") != permit.attempt_id
        ):
            return None
        if not generation_can_process(self._store, document.progress.target, header):
            self._observer.increment(STALE_GENERATION_WORK)
            raise StaleFiscalGeneration
        revision = self._store.get_strong(
            StateKey(permit.header.partition_key, f"REV#{document.progress.revision}")
        )
        return _snapshot_attempt(document, counter, permit, header, revision)

    def attempt(self, permit: DispatchPermit) -> AttemptState | None:
        record = self._store.get_strong(permit.attempt)
        return AttemptState.read(record) if record is not None else None


def _snapshot_attempt(
    document: SeriesDocument,
    counter: SeriesCounter,
    permit: DispatchPermit,
    header: StateItem,
    revision: StateItem | None,
) -> DispatchContext | None:
    if revision is None:
        return None
    access_key = header.attributes.get("accessKey")
    match revision.attributes:
        case {
            "signedKey": str(key),
            "signedVersionId": str(version),
            "signedSha256": str(digest),
        } if isinstance(access_key, str):
            return DispatchContext(
                DispatchAttempt(
                    document, permit, access_key, key, version, digest, counter.version
                ),
                counter,
            )
        case _:
            return None


def wait_attempt(attempt: DispatchAttempt, not_before: int) -> StatePut:
    return StatePut(
        StateItem(
            attempt.permit.attempt,
            {
                "phase": AttemptPhase.WAITING_SLOT,
                "notBefore": not_before,
                "turnVersion": attempt.turn_version,
            },
        ),
        (ABSENT,),
    )


def start_header(attempt: DispatchAttempt, status: FiscalStatus) -> StatePatch:
    fields = dict(attempt.document.condition().equal)
    fields["accessKey"] = attempt.access_key
    return StatePatch(
        attempt.permit.header,
        StateChanges(
            assign={"currentAttemptId": attempt.permit.attempt_id, "fiscalStatus": status}
        ),
        (StateCondition(equal=fields, absent=frozenset({"currentAttemptId"})),),
    )


def attempt_header(
    attempt: DispatchAttempt, status: FiscalStatus, **changes: str | int
) -> StatePatch:
    fields = dict(attempt.document.condition().equal)
    fields.update({"accessKey": attempt.access_key, "currentAttemptId": attempt.permit.attempt_id})
    return StatePatch(
        attempt.permit.header,
        StateChanges(
            assign={"fiscalStatus": status, **changes},
            remove=frozenset({CORRECTION_OWNER})
            if status is FiscalStatus.RETURNED
            else frozenset(),
        ),
        (StateCondition(equal=fields),),
    )


def held_turn(context: DispatchContext) -> StateCheck:
    return StateCheck(context.counter.key, (context.counter.held_condition(),))
