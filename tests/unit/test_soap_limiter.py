from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import reduce
from hashlib import sha256

import pytest
from hypothesis import given
from hypothesis import strategies as st

from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.dispatch.dispatch_permit import DispatchPermit
from invoicing.application.dispatch.dispatch_settings import (
    CERTIFICATION_LIMITS,
    SEND_LEASE,
    DispatchSettings,
)
from invoicing.application.dispatch.slot_lease import SlotLease
from invoicing.application.dispatch.soap_limiter import SoapLimiter
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.due_index import epoch_ms
from invoicing.domain.dispatch.attempt_phase import AttemptPhase
from invoicing.domain.dispatch.dispatch_lane import DispatchLane
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_check import StateCheck
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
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
