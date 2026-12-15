from dataclasses import replace
from datetime import datetime

from invoicing.application.admission.admission_records import INITIAL_REVISION
from invoicing.application.document_effects import ABSENT, enqueue_turn
from invoicing.application.series.series_counter import SeriesCounter
from invoicing.application.series.series_document import SeriesDocument
from invoicing.application.series.series_identity import MAX_SEQUENTIAL, SeriesIdentity
from invoicing.application.series.series_number import indexed_header
from invoicing.application.series.series_updates import DELEGATED_TURN
from invoicing.domain.batch_row import is_batch_row
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_check import StateCheck
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_store import StateOperation, StateStore
from invoicing.ports.state.state_value import StateScalar


def _ownership(series: SeriesIdentity, number: int, identifier: str) -> StateCheck:
    return StateCheck(series.number(number), (StateCondition(equal={"documentId": identifier}),))


def _binding(store: StateStore, document: SeriesDocument) -> dict[str, StateScalar] | None:
    owner = store.get_strong(document.series.number(document.sequential))
    if not owner or owner.attributes.get("documentId") != document.progress.identifier:
        return None
    header = document.progress.current_header(store)
    if header is None:
        return None
    batch = header.attributes.get("batchId")
    generation = header.attributes.get("activationGeneration")
    if not isinstance(batch, str) or type(generation) is not int or not document.client_id:
        return None
    return {
        "batchId": batch,
        "activationGeneration": generation,
        "clientId": document.client_id,
        "issuerId": document.progress.target.issuer_id,
        "fiscalEnvironment": document.series.environment,
        "seriesKey": document.series.partition,
        "revision": INITIAL_REVISION,
    }


def _predecessor(
    store: StateStore, document: SeriesDocument, binding: dict[str, StateScalar]
) -> tuple[StateCheck, ...]:
    number = document.sequential - 1
    indexed = indexed_header(store, document.series, number)
    if not indexed:
        return ()
    prior, header = indexed
    if not is_batch_row(prior.identifier) or prior.identifier == document.progress.identifier:
        return ()
    if not binding.items() <= header.attributes.items():
        return ()
    status = header.attributes.get("fiscalStatus")
    if status not in (FiscalStatus.ACCEPTED, FiscalStatus.ORDER_HOLD):
        return ()
    expected = {**binding, "sequential": number}
    conditions = tuple(
        StateCondition(equal={**expected, "fiscalStatus": state})
        for state in (FiscalStatus.ACCEPTED, FiscalStatus.ORDER_HOLD)
    )
    return _ownership(document.series, number, prior.identifier), StateCheck(header.key, conditions)


def guarded_hold(
    store: StateStore, document: SeriesDocument, counter: SeriesCounter, hold: StatePatch
) -> tuple[StateOperation, ...]:
    identifier = document.progress.identifier
    if (
        not is_batch_row(identifier)
        or document.sequential <= counter.next_number + 1
        or counter.gap_document == identifier
        or document.progress.revision != INITIAL_REVISION
        or document.granted_signing
    ):
        return ()
    binding = _binding(store, document)
    if not binding or not (guards := _predecessor(store, document, binding)):
        return ()
    (original,) = hold.any_condition
    expected = {**binding, "sequential": document.sequential, **original.equal}
    condition = replace(original, equal=expected)
    cursor = StateCondition(
        equal={
            "turnVersion": counter.version,
            "nextToDispatch": counter.next_number,
            "frozen": False,
        }
    )
    changes = replace(hold.changes, assign={**hold.changes.assign, DELEGATED_TURN: True})
    return (
        replace(hold, changes=changes, any_condition=(condition,)),
        StateCheck(counter.key, (cursor,)),
        _ownership(document.series, document.sequential, identifier),
        *guards,
    )


def wake_after_conflict(
    store: StateStore, document: SeriesDocument, now: datetime
) -> tuple[StateOperation, ...]:
    if not is_batch_row(document.progress.identifier) or document.sequential >= MAX_SEQUENTIAL:
        return ()
    owner = store.get_strong(document.series.number(document.sequential))
    if not owner or owner.attributes.get("documentId") != document.progress.identifier:
        return ()
    number = document.sequential + 1
    indexed = indexed_header(store, document.series, number)
    if not indexed:
        return (StateCheck(document.series.number(number), (ABSENT,)),)
    successor, header = indexed
    if not is_batch_row(successor.identifier):
        return ()
    if header.attributes.get("fiscalStatus") == FiscalStatus.ACCEPTED:
        pending = StateCondition(equal={"fiscalStatus": FiscalStatus.ACCEPTED})
        return (StateCheck(header.key, (pending,)),)
    if header.attributes.get(DELEGATED_TURN) is not True:
        return ()
    condition = StateCondition(
        equal={
            DELEGATED_TURN: True,
            "revision": successor.revision,
            "fiscalStatus": FiscalStatus.ORDER_HOLD,
        }
    )
    clear = StateChanges(remove=frozenset({DELEGATED_TURN}))
    return StatePatch(header.key, clear, (condition,)), enqueue_turn(successor, now)


def wake_waiting_row(
    store: StateStore, series: SeriesIdentity, number: int, now: datetime
) -> tuple[StateOperation, ...]:
    indexed = indexed_header(store, series, number)
    if not indexed:
        return ()
    successor, header = indexed
    if (
        not is_batch_row(successor.identifier)
        or header.attributes.get("fiscalStatus") != FiscalStatus.ORDER_HOLD
    ):
        return ()
    return (enqueue_turn(successor, now),)
