import pytest
from hypothesis import given
from hypothesis import strategies as st

from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.due_index import epoch_ms
from invoicing.application.series.grant_reason import GrantReason
from invoicing.application.series.grant_state import GrantState
from invoicing.application.series.series_counter import SeriesCounter
from invoicing.application.series.turn_receipt import TurnReceipt
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.reception_status import ReceptionStatus
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateOperation
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_series_turn import CUT, SERIES, SeriesTestRig

PREVIOUS = 1042
NEXT = 1043
REVISION = 2


@pytest.mark.arch("§7.2 P-05")
def test_granted_turn_release_never_moves_next_to_dispatch() -> None:
    rig = SeriesTestRig()
    previous = _previous_revision(rig)
    following = rig.admit(NEXT)
    before = _counter(rig)

    assert _take_grant(rig, previous)
    assert _release(rig)
    after = _counter(rig)

    assert after.next_number == before.next_number
    assert after.last_date == before.last_date
    assert after.in_flight is None
    assert rig.attributes(SERIES.grant(PREVIOUS, REVISION))["state"] == GrantState.DONE
    assert len(rig.intents(following)) == 2


@pytest.mark.arch("§7.2 P-05")
def test_granted_turn_and_next_number_never_hold_the_turn_together() -> None:
    rig = SeriesTestRig()
    previous = _previous_revision(rig)
    following = rig.admit(NEXT)
    normal = _prepare(rig, following, 1)

    assert _take_grant(rig, previous)
    with pytest.raises(PreconditionFailed):
        rig.state.transact(normal)
    assert _counter(rig).document_id == previous


@pytest.mark.arch("§7.2 P-05")
def test_granted_turn_waits_while_the_next_number_holds_the_turn() -> None:
    rig = SeriesTestRig()
    previous = _previous_revision(rig)
    following = rig.admit(NEXT)
    prepared_grant = _prepare(rig, previous, REVISION)
    assert prepared_grant

    rig.state.transact(_prepare(rig, following, 1))
    with pytest.raises(PreconditionFailed):
        rig.state.transact(prepared_grant)
    candidate = rig.turns.load(DocumentProgress(SCOPE.target, previous, REVISION))
    waiting = rig.turns.prepare(candidate)

    assert waiting.operations == ()
    assert waiting.retry_at is not None and waiting.retry_at > epoch_ms(rig.clock.now())
    assert _counter(rig).document_id == following
    assert rig.attributes(SERIES.grant(PREVIOUS, REVISION))["state"] == GrantState.PENDING


@pytest.mark.arch("§7.2 P-05")
@pytest.mark.parametrize(
    "claim", [b'{"outcome":"VOIDED"}', b'{"outcome":"CLAIMED","documentId":"other"}']
)
def test_granted_turn_fails_closed_when_the_claim_belongs_to_another_document(
    claim: bytes,
) -> None:
    rig = SeriesTestRig()
    previous = _previous_revision(rig, claim)

    assert not _take_grant(rig, previous)
    assert _counter(rig).in_flight is None
    assert rig.attributes(SERIES.grant(PREVIOUS, REVISION))["state"] == GrantState.PENDING


@pytest.mark.arch("§7.2 P-05")
@given(grant_first=st.booleans(), ordinary_numbers=st.integers(min_value=1, max_value=4))
def test_series_cursor_stays_monotonic_across_ordinary_and_granted_turns(
    grant_first: bool, ordinary_numbers: int
) -> None:
    rig = SeriesTestRig()
    previous = _previous_revision(rig)
    if grant_first:
        assert _take_grant(rig, previous) and _release(rig)
    final = _complete_ordinary_turns(rig, ordinary_numbers)
    if not grant_first:
        assert _take_grant(rig, previous) and _release(rig)
    assert _counter(rig).next_number == final
    assert _counter(rig).in_flight is None


def _complete_ordinary_turns(rig: SeriesTestRig, remaining: int) -> int:
    cursor = _counter(rig).next_number
    if remaining == 0:
        return cursor
    identifier = rig.admit(cursor)
    rig.state.transact(_prepare(rig, identifier, 1))
    assert _counter(rig).document_id == identifier
    assert _release(rig)
    assert _counter(rig).next_number == cursor + 1
    return _complete_ordinary_turns(rig, remaining - 1)


def _previous_revision(rig: SeriesTestRig, claim: bytes | None = None) -> str:
    rig.initializer.execute(SERIES, CUT)
    identifier = rig.admit(PREVIOUS)
    progress = DocumentProgress(SCOPE.target, identifier, REVISION)
    if claim is None:
        claim = f'{{"outcome":"CLAIMED","documentId":"{identifier}"}}'.encode()
    rig.objects.put_if_absent(SERIES.claim(PREVIOUS), claim)
    rig.state.transact(
        (
            StatePatch(SERIES.counter, StateChanges(assign={"nextToDispatch": NEXT}), ()),
            StatePatch(
                document_header_key(identifier),
                StateChanges(assign={"revision": REVISION, "fiscalStatus": FiscalStatus.RETURNED}),
                (),
            ),
            StatePut(
                StateItem(
                    SERIES.grant(PREVIOUS, REVISION),
                    {
                        "state": GrantState.PENDING,
                        "reason": GrantReason.CORRECTION,
                        "documentId": progress.identifier,
                        "revision": progress.revision,
                    },
                )
            ),
        )
    )
    return identifier


def _prepare(rig: SeriesTestRig, identifier: str, revision: int) -> tuple[StateOperation, ...]:
    document = rig.turns.load(DocumentProgress(SCOPE.target, identifier, revision))
    return rig.turns.prepare(document).operations


def _take_grant(rig: SeriesTestRig, identifier: str) -> bool:
    operations = _prepare(rig, identifier, REVISION)
    if not operations:
        return False
    rig.state.transact(operations)
    return True


def _counter(rig: SeriesTestRig) -> SeriesCounter:
    stored = rig.state.get_strong(SERIES.counter)
    assert stored is not None
    return SeriesCounter.read(stored)


def _release(rig: SeriesTestRig) -> bool:
    held = _counter(rig)
    assert held.attempt_id is not None
    return rig.release.execute(
        TurnReceipt(SERIES, held.attempt_id, held.version, ReceptionStatus.RECEIVED)
    )
