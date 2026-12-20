from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import reduce
from hashlib import sha256
from unittest.mock import patch

import pytest
from hypothesis import given
from hypothesis import strategies as st

from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.authorization.authorization_settings import AUTHORIZE_OPERATION
from invoicing.application.dispatch.dispatch_permit import DispatchPermit
from invoicing.application.dispatch.dispatch_settings import (
    CERTIFICATION_LIMITS,
    RECEIVE_OPERATION,
    SEND_LEASE,
    DispatchSettings,
)
from invoicing.application.dispatch.slot_lease import SlotLease
from invoicing.application.dispatch.soap_fairness import BULK_WINDOW, FAIRNESS, WAIT_MS
from invoicing.application.dispatch.soap_limiter import SoapLimiter
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.due_index import epoch_ms
from invoicing.domain.dispatch.attempt_phase import AttemptPhase
from invoicing.domain.dispatch.dispatch_lane import DispatchLane
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_check import StateCheck
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateOperation
from tests.fakes.memory_clock import MemoryClock
from tests.fakes.memory_state_store import MemoryStateStore
from tests.fakes.recording_transition_observer import RecordingTransitionObserver

START = datetime(2026, 12, 10, tzinfo=UTC)
LIMITS = DispatchSettings(4, 2, 1, 12, 12, 0, 1)
ISSUERS = ("issuer-first", "issuer-second", "issuer-third")


class LimiterRig:
    def __init__(self, settings: DispatchSettings) -> None:
        self.state = MemoryStateStore()
        self.clock = MemoryClock(START)
        self.limiter = SoapLimiter(self.state, self.clock, settings, RecordingTransitionObserver())

    def ready(
        self, identifier: str, issuer: str, lane: DispatchLane = DispatchLane.INTERACTIVE
    ) -> DispatchPermit:
        permit = DispatchPermit(
            DocumentProgress(
                AdmissionTarget(issuer, FiscalEnvironment.CERTIFICATION), identifier, 1
            ),
            f"attempt-{identifier}",
            lane,
        )
        self.state.transact(
            (
                StatePut(
                    StateItem(
                        permit.header,
                        {
                            "fiscalStatus": FiscalStatus.SUBMITTING,
                            "currentAttemptId": permit.attempt_id,
                        },
                    ),
                    (),
                ),
                StatePut(StateItem(permit.attempt, {"phase": AttemptPhase.WAITING_SLOT}), ()),
            )
        )
        return permit


@pytest.mark.arch("§8")
@given(st.lists(st.tuples(st.sampled_from(ISSUERS), st.booleans()), min_size=1, max_size=45))
def test_limiter_never_exceeds_environment_or_issuer_slots(events: list[tuple[str, bool]]) -> None:
    rig = LimiterRig(LIMITS)

    def check(
        active: tuple[tuple[DispatchPermit, SlotLease], ...],
        event: tuple[int, tuple[str, bool]],
    ) -> tuple[tuple[DispatchPermit, SlotLease], ...]:
        index, (issuer, acquire) = event
        rig.clock.advance(timedelta(seconds=1))
        issuer_held = tuple(
            entry for entry in active if entry[0].document.target.issuer_id == issuer
        )
        if not acquire:
            if not issuer_held:
                return active
            to_release = issuer_held[0]
            rig.limiter.release(*to_release)
            return tuple(entry for entry in active if entry != to_release)
        permit = rig.ready(str(index), issuer)
        lease = rig.limiter.acquire(permit)
        assert (lease is not None) == (
            len(active) < LIMITS.environment_slots and len(issuer_held) < LIMITS.issuer_slots
        )
        return active if lease is None else (*active, (permit, lease))

    empty: tuple[tuple[DispatchPermit, SlotLease], ...] = ()
    reduce(check, enumerate(events), empty)


@pytest.mark.arch("§8")
def test_limiter_never_exceeds_the_rate_window() -> None:
    rig = LimiterRig(DispatchSettings(4, 4, 0, 2, 1, 0, 1))
    attempt = rig.ready("first", ISSUERS[0])
    lease = rig.limiter.acquire(attempt)
    assert lease is not None
    rig.limiter.release(attempt, lease)
    issuer_limited = rig.ready("same-issuer", ISSUERS[0])
    assert rig.limiter.acquire(issuer_limited) is None
    assert rig.limiter.acquire(rig.ready("second", ISSUERS[1])) is not None
    env_limited = rig.ready("third", ISSUERS[2])
    assert rig.limiter.acquire(env_limited) is None

    rig.clock.advance(timedelta(seconds=1))

    assert rig.limiter.acquire(issuer_limited) is not None
    assert rig.limiter.acquire(env_limited) is not None


@pytest.mark.arch("§8")
def test_bulk_lane_cannot_take_the_interactive_reserve() -> None:
    rig = LimiterRig(DispatchSettings(2, 2, 1, 2, 2, 1, 1))
    bulk = rig.ready("bulk", ISSUERS[0], DispatchLane.BULK)
    lease = rig.limiter.acquire(bulk)
    assert lease is not None and lease.environment_slot == 0
    another_bulk = rig.ready("bulk-again", ISSUERS[1], DispatchLane.BULK)
    assert rig.limiter.acquire(another_bulk) is None
    rig.limiter.release(bulk, lease)
    assert rig.limiter.acquire(another_bulk) is None

    interactive = rig.ready("interactive", ISSUERS[1])
    assert rig.limiter.acquire(interactive) is not None


@pytest.mark.arch("§8")
def test_expired_slot_lease_is_reusable_and_a_late_release_does_not_free_another_holder() -> None:
    rig = LimiterRig(DispatchSettings(1, 1, 0, 2, 2, 0, 1))
    first = rig.ready("first", ISSUERS[0])
    lease = rig.limiter.acquire(first)
    assert lease is not None
    second = rig.ready("second", ISSUERS[0])
    assert rig.limiter.acquire(second) is None
    rig.clock.advance(SEND_LEASE + timedelta(milliseconds=1))
    assert rig.limiter.acquire(second) is not None

    rig.limiter.release(first, lease)

    environment = rig.state.get_strong(StateKey(second.environment_partition, "SLOT#0"))
    issuer = rig.state.get_strong(StateKey(second.issuer_partition, "SLOT#0"))
    assert environment is not None and environment.attributes["holder"] == second.attempt_id
    assert issuer is not None and issuer.attributes["holder"] == second.attempt_id


@pytest.mark.arch("§8")
def test_bulk_attempt_remains_eligible_when_its_shard_has_no_quota_in_one_window() -> None:
    rig = LimiterRig(DispatchSettings(4, 2, 1, 2, 2, 1, 2))
    first_second = int(START.timestamp())
    fixture = next(
        number
        for number in range(20)
        if int.from_bytes(sha256(f"attempt-{number}".encode()).digest(), "big") % 2
        != first_second % 2
    )
    permit = rig.ready(str(fixture), ISSUERS[0], DispatchLane.BULK)

    assert rig.limiter.acquire(permit) is None
    rig.clock.advance(timedelta(seconds=1))

    assert rig.limiter.acquire(permit) is not None


@pytest.mark.arch("§8")
@pytest.mark.parametrize("case", ["header", "held", "sending", "breaker"])
def test_acquire_refuses_a_stale_or_blocked_attempt(case: str) -> None:
    rig = LimiterRig(LIMITS)
    permit = rig.ready("guarded", ISSUERS[0])
    turn = StateKey("SERIES#fixture", "COUNTER")
    rig.state.transact(
        (StatePut(StateItem(turn, {"turnVersion": 2 if case == "held" else 1}), ()),)
    )
    held = StateCheck(turn, (StateCondition(equal={"turnVersion": 1}),))
    match case:
        case "header":
            rig.state.transact(
                (
                    StatePatch(
                        permit.header,
                        StateChanges(assign={"currentAttemptId": "attempt-other"}),
                        (),
                    ),
                )
            )
        case "sending":
            assert rig.limiter.acquire(permit, held=held) is not None
        case "breaker":
            rig.state.transact(
                (
                    StatePut(
                        StateItem(
                            StateKey(permit.environment_partition, "BREAKER"),
                            {"openUntil": epoch_ms(rig.clock.now()) + 1},
                        ),
                        (),
                    ),
                )
            )

    assert rig.limiter.acquire(permit, held=held) is None


class StaleSlotReads(MemoryStateStore):
    def get_strong(self, key: StateKey) -> StateItem | None:
        return None if key.sort_key.startswith("SLOT#") else super().get_strong(key)


@pytest.mark.arch("§8")
def test_acquire_does_not_take_a_slot_that_a_stale_read_reported_free() -> None:
    settings = DispatchSettings(1, 1, 0, 2, 2, 0, 1)
    rig = LimiterRig(settings)
    rig.state = StaleSlotReads()
    rig.limiter = SoapLimiter(rig.state, rig.clock, settings, RecordingTransitionObserver())
    first = rig.ready("first", ISSUERS[0])
    assert rig.limiter.acquire(first) is not None

    assert rig.limiter.acquire(rig.ready("second", ISSUERS[1])) is None
    slot = MemoryStateStore.get_strong(rig.state, StateKey(first.environment_partition, "SLOT#0"))
    assert slot is not None and slot.attributes["holder"] == first.attempt_id


@pytest.mark.arch("§8")
def test_bulk_lane_leaves_the_reserved_slot_when_rate_is_available() -> None:
    rig = LimiterRig(DispatchSettings(2, 2, 1, 4, 4, 0, 1))
    assert rig.limiter.acquire(rig.ready("bulk", ISSUERS[0], DispatchLane.BULK)) is not None

    assert rig.limiter.acquire(rig.ready("bulk-again", ISSUERS[1], DispatchLane.BULK)) is None
    assert rig.limiter.acquire(rig.ready("interactive", ISSUERS[1])) is not None


@pytest.mark.arch("§8")
def test_slow_bulk_issuer_keeps_checkout_capacity_across_windows() -> None:
    rig = LimiterRig(CERTIFICATION_LIMITS)
    slow, other, checkout = ISSUERS
    assert rig.limiter.acquire(rig.ready("slow", slow, DispatchLane.BULK))
    competing = rig.ready("competing", other, DispatchLane.BULK)
    assert rig.limiter.acquire(competing) is None
    rig.clock.advance(timedelta(seconds=1))
    assert rig.limiter.acquire(rig.ready("slow-next", slow, DispatchLane.BULK)) is None
    assert rig.limiter.acquire(competing)
    assert rig.limiter.acquire(rig.ready("same-checkout", slow))
    assert rig.limiter.acquire(rig.ready("other-checkout", checkout)) is None
    rig.clock.advance(timedelta(seconds=1))
    assert rig.limiter.acquire(rig.ready("next-checkout", checkout))


@pytest.mark.arch("§8")
def test_single_issuer_slot_keeps_bulk_progress() -> None:
    rig = LimiterRig(replace(CERTIFICATION_LIMITS, issuer_slots=1))
    owner = ISSUERS[0]
    bulk = rig.ready("bulk-only", owner, DispatchLane.BULK)
    checkout = rig.ready("queued", owner)
    lease = rig.limiter.acquire(bulk)
    assert lease and lease.issuer_slot == 0
    assert rig.limiter.acquire(checkout) is None
    rig.limiter.release(bulk, lease)
    assert rig.limiter.acquire(checkout)


@pytest.mark.arch("§8")
@pytest.mark.parametrize(
    ("lane", "metric"),
    [
        (DispatchLane.INTERACTIVE, "SoapLimiterSaturated"),
        (DispatchLane.BULK, "BulkSoapLimiterSaturated"),
    ],
)
def test_bulk_saturation_does_not_raise_the_interactive_alarm(
    lane: DispatchLane, metric: str
) -> None:
    settings = DispatchSettings(2, 1, 0, 2, 2, 0, 1)
    rig = LimiterRig(settings)
    observer = RecordingTransitionObserver()
    limiter = SoapLimiter(rig.state, rig.clock, settings, observer)
    assert limiter.acquire(rig.ready("holder", ISSUERS[0], lane)) is not None
    assert limiter.acquire(rig.ready("waiting", ISSUERS[0], lane)) is None
    assert observer.metrics == [metric]


@pytest.mark.arch("§8")
def test_three_issuers_share_recovery_probes_without_blocking_authorization() -> None:
    rig = LimiterRig(LIMITS)
    first, second, third = tuple(rig.ready(issuer, issuer) for issuer in ISSUERS)
    _complete_call(rig, first, healthy=False)
    assert rig.limiter.acquire(second) is None
    assert rig.limiter.acquire(replace(third, operation=AUTHORIZE_OPERATION)) is not None
    rig.clock.advance(timedelta(seconds=30))
    probe = rig.limiter.acquire(second)
    assert probe is not None and probe.probe
    assert rig.limiter.acquire(third) is None
    rig.state.transact(rig.limiter.prepare_result(second, probe, rig.clock.now(), healthy=True))
    rig.limiter.release(second, probe)
    assert rig.limiter.acquire(third) is None
    rig.clock.advance(timedelta(seconds=1))
    _complete_call(rig, third, healthy=True)
    assert all(
        lease is not None and not lease.probe
        for lease in (
            rig.limiter.acquire(rig.ready("after-" + issuer, issuer)) for issuer in ISSUERS
        )
    )


def _complete_call(rig: LimiterRig, permit: DispatchPermit, *, healthy: bool) -> None:
    lease = rig.limiter.acquire(permit)
    assert lease is not None
    changes = rig.limiter.prepare_result(permit, lease, rig.clock.now(), healthy=healthy)
    rig.state.transact(changes)
    rig.limiter.release(permit, lease)


@pytest.mark.arch("§8")
def test_repeated_outage_backs_off_to_five_minutes() -> None:
    rig = LimiterRig(LIMITS)

    def fail(delay: int, index: int) -> None:
        permit = rig.ready(str(index), ISSUERS[index % len(ISSUERS)])
        _complete_call(rig, permit, healthy=False)
        expected = epoch_ms(rig.clock.now() + timedelta(seconds=delay))
        retry = rig.limiter.retry_at(permit)
        assert retry is not None and expected <= retry < expected + 5000
        rig.clock.advance(timedelta(seconds=delay))

    tuple(map(fail, (30, 60, 120, 240, 300, 300), range(6)))


@pytest.mark.arch("§8")
def test_late_probe_result_cannot_change_the_replacement_lease() -> None:
    rig = LimiterRig(LIMITS)
    first, second, third = tuple(rig.ready(issuer, issuer) for issuer in ISSUERS)
    _complete_call(rig, first, healthy=False)
    rig.clock.advance(timedelta(seconds=30))
    expired = rig.limiter.acquire(second)
    assert expired is not None
    stale = rig.limiter.prepare_result(second, expired, rig.clock.now(), healthy=True)
    rig.clock.advance(SEND_LEASE + timedelta(milliseconds=1))
    replacement = rig.limiter.acquire(third)
    assert replacement is not None and replacement.probe
    with pytest.raises(PreconditionFailed):
        rig.state.transact(stale)
    assert not rig.limiter.prepare_result(second, expired, rig.clock.now(), healthy=False)
    assert rig.limiter.acquire(rig.ready("waiting", ISSUERS[0])) is None


@pytest.mark.arch("§8")
@pytest.mark.parametrize("operation", [RECEIVE_OPERATION, AUTHORIZE_OPERATION])
def test_continuous_checkout_leaves_bulk_a_turn_for_each_waiting_issuer(operation: str) -> None:
    rig = LimiterRig(CERTIFICATION_LIMITS)
    rig.state.isolate_bulk = True
    issuers = (*ISSUERS, "issuer-fourth")
    waiting = [
        replace(rig.ready(owner, owner, DispatchLane.BULK), operation=operation)
        for owner in issuers
    ]

    def window(second: int) -> tuple[str, ...]:
        def take(permit: DispatchPermit) -> bool:
            lease = rig.limiter.acquire(permit)
            if not lease:
                return False
            rig.limiter.release(permit, lease)
            return True

        cash = tuple(
            replace(rig.ready(f"checkout-{second}-{owner}", owner), operation=operation)
            for owner in issuers[:2]
        )
        assert sum(map(take, cash)) == (2 if second == 0 else 1)
        served = tuple(permit for permit in waiting if take(permit))
        waiting[:] = [permit for permit in waiting if permit not in served]
        rig.clock.advance(timedelta(seconds=1))
        return tuple(permit.document.target.issuer_id for permit in served)

    assert tuple(map(window, range(5))) == ((), *((owner,) for owner in issuers))


@pytest.mark.arch("§8")
def test_idle_waiter_expires_without_stealing_the_next_issuers_slot() -> None:
    rig = LimiterRig(CERTIFICATION_LIMITS)
    rig.state.isolate_bulk = True
    winner, idle, active = tuple(rig.ready(owner, owner, DispatchLane.BULK) for owner in ISSUERS)
    lease = rig.limiter.acquire(winner)
    assert lease
    rig.limiter.release(winner, lease)
    assert rig.limiter.acquire(idle) is None and rig.limiter.acquire(active) is None
    assert rig.limiter.retry_at(active) == epoch_ms(START + timedelta(seconds=2))
    rig.clock.advance(timedelta(milliseconds=WAIT_MS // 2))
    assert rig.limiter.acquire(active) is None
    rig.clock.advance(timedelta(milliseconds=WAIT_MS // 2))
    assert rig.limiter.acquire(active) is not None


@pytest.mark.arch("§8")
@pytest.mark.parametrize("operation", [RECEIVE_OPERATION, AUTHORIZE_OPERATION])
def test_global_slot_saturation_preserves_the_oldest_waiter(operation: str) -> None:
    rig = LimiterRig(CERTIFICATION_LIMITS)
    rig.state.isolate_bulk = True
    issuers = (*ISSUERS, "issuer-fourth")
    held: dict[int, tuple[DispatchPermit, SlotLease]] = {}
    served: list[str] = []

    def window(second: int) -> None:
        if second in held:
            rig.limiter.release(*held.pop(second))

        def attempt(issuer: str) -> None:
            permit = rig.ready(f"{issuer}-{second}", issuer, DispatchLane.BULK)
            candidate = replace(permit, operation=operation)
            lease = rig.limiter.acquire(candidate)
            if lease:
                held[second + 4] = candidate, lease
                served.append(issuer)

        tuple(map(attempt, issuers))
        rig.clock.advance(timedelta(seconds=1))

    tuple(map(window, range(16)))
    assert tuple(served) == issuers * 3


@pytest.mark.arch("§8")
def test_bulk_grant_rechecks_priority_when_checkout_joins_concurrently() -> None:
    rig = LimiterRig(CERTIFICATION_LIMITS)
    rig.state.isolate_bulk = True
    held = tuple(rig.limiter.acquire(rig.ready(f"busy-{index}", ISSUERS[0])) for index in range(2))
    assert all(held)
    rig.clock.advance(timedelta(seconds=1))
    bulk = rig.ready("available", ISSUERS[1], DispatchLane.BULK)
    checkout = rig.ready("later", ISSUERS[0])
    transact = rig.state.transact
    injected = False

    def interleave(operations: tuple[StateOperation, ...]) -> None:
        nonlocal injected
        if not injected and any(
            isinstance(change, StatePatch) and BULK_WINDOW in change.changes.assign
            for change in operations
        ):
            injected = True
            assert rig.limiter.acquire(checkout) is None
        transact(operations)

    with patch.object(rig.state, "transact", side_effect=interleave):
        assert rig.limiter.acquire(bulk) is not None
    assert injected


@pytest.mark.arch("§8")
@pytest.mark.parametrize("operation", [RECEIVE_OPERATION, AUTHORIZE_OPERATION])
@pytest.mark.parametrize("bulk_waiting", [False, True])
def test_checkout_retry_uses_whole_windows_and_respects_bulk_demand(
    operation: str, bulk_waiting: bool
) -> None:
    rig = LimiterRig(CERTIFICATION_LIMITS)
    rig.state.isolate_bulk = True

    def request(identifier: str, issuer: str, lane: DispatchLane) -> DispatchPermit:
        return replace(rig.ready(identifier, issuer, lane), operation=operation)

    def consume_window(issuer: str) -> None:
        permit = request(f"used-{issuer}", issuer, DispatchLane.INTERACTIVE)
        lease = rig.limiter.acquire(permit)
        assert lease is not None
        rig.limiter.release(permit, lease)

    tuple(map(consume_window, ISSUERS[:2]))
    if bulk_waiting:
        assert rig.limiter.acquire(request("batch", ISSUERS[0], DispatchLane.BULK)) is None
    waiting = tuple(request(owner, owner, DispatchLane.INTERACTIVE) for owner in ISSUERS)
    assert all(rig.limiter.acquire(permit) is None for permit in waiting)
    if operation == AUTHORIZE_OPERATION:
        assert all(rig.limiter.retry_at(permit) is None for permit in waiting)
        return
    first = epoch_ms(START + timedelta(seconds=1))
    second = epoch_ms(START + timedelta(seconds=2))
    with patch("invoicing.application.dispatch.soap_fairness.randbelow", side_effect=(1, 1, 0)):
        assert rig.limiter.retry_at(waiting[0]) == first
        assert rig.limiter.retry_at(waiting[2]) == (second if bulk_waiting else first)
        assert rig.limiter.retry_at(waiting[0]) == second


def _consume_quota(rig: LimiterRig, permit: DispatchPermit) -> None:
    lease = rig.limiter.acquire(permit)
    assert lease is not None
    rig.limiter.release(permit, lease)


def _interleave_poll_registration(
    rig: LimiterRig, earliest: DispatchPermit, middle: DispatchPermit
) -> None:
    transact = rig.state.transact
    injected = False

    def interleave(operations: tuple[StateOperation, ...]) -> None:
        nonlocal injected
        if not injected and len(operations) == 1 and operations[0].key.sort_key == FAIRNESS:
            injected = True
            assert rig.limiter.acquire(middle) is None
        transact(operations)

    with patch.object(rig.state, "transact", side_effect=interleave):
        assert rig.limiter.acquire(earliest) is None
    assert injected


@pytest.mark.arch("§8")
@pytest.mark.parametrize("lane", [DispatchLane.INTERACTIVE, DispatchLane.BULK])
def test_earliest_authorization_keeps_issuer_turn_across_attempts(lane: DispatchLane) -> None:
    rig = LimiterRig(replace(CERTIFICATION_LIMITS, environment_rate=1, reserved_rate=0))
    rig.state.isolate_bulk = True
    due = epoch_ms(START)

    def poll(identifier: str, deadline: int) -> DispatchPermit:
        return replace(
            rig.ready(identifier, ISSUERS[0], lane),
            operation=AUTHORIZE_OPERATION,
            poll_due=deadline,
        )

    _consume_quota(rig, poll("used", due))
    recent = poll("recent", due)
    earliest = poll("earliest", due - 2)
    middle = poll("middle", due - 1)
    assert rig.limiter.acquire(recent) is None
    _interleave_poll_registration(rig, earliest, middle)
    rig.clock.advance(timedelta(seconds=1))

    assert rig.limiter.acquire(recent) is None
    assert rig.limiter.acquire(middle) is None
    assert rig.limiter.acquire(poll("same-deadline", due - 2)) is None
    _consume_quota(rig, replace(earliest, attempt_id="new-attempt"))
    rig.clock.advance(timedelta(seconds=1))
    assert rig.limiter.acquire(recent) is not None


@pytest.mark.arch("§8")
def test_newer_poll_cannot_renew_an_absent_owner() -> None:
    rig = LimiterRig(CERTIFICATION_LIMITS)
    rig.state.isolate_bulk = True
    owner = replace(
        rig.ready("owner", ISSUERS[0], DispatchLane.BULK),
        operation=AUTHORIZE_OPERATION,
        poll_due=epoch_ms(START),
    )
    _consume_quota(rig, replace(owner, poll_due=None))
    assert rig.limiter.acquire(owner) is None
    later = replace(
        rig.ready("later", ISSUERS[0], DispatchLane.BULK),
        operation=AUTHORIZE_OPERATION,
        poll_due=epoch_ms(START) + 1,
    )
    rig.clock.advance(timedelta(milliseconds=WAIT_MS // 2))
    assert rig.limiter.acquire(later) is None
    rig.clock.advance(timedelta(milliseconds=WAIT_MS // 2))
    assert rig.limiter.acquire(later) is not None
