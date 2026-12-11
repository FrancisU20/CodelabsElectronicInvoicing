from dataclasses import replace
from datetime import timedelta
from unittest.mock import Mock

import pytest
from hypothesis import given
from hypothesis import strategies as st

from invoicing.application.delivery.deliver_notice import DeliverNotice
from invoicing.application.delivery.email_ingress import EmailIngress
from invoicing.application.delivery.email_provider import EmailProvider
from invoicing.application.delivery.guarded_email_sender import GuardedEmailSender
from invoicing.application.delivery.mail_reputation import (
    AFTER_REPUTATION_COUNT,
    BEFORE_REPUTATION_COUNT,
    MailReputation,
)
from invoicing.application.due_index import epoch_ms
from invoicing.domain.states.delivery_status import DeliveryStatus
from invoicing.ports.services.email_send_result import EmailSendResult
from invoicing.ports.services.email_send_status import EmailSendStatus
from invoicing.ports.services.fault_injector import FaultPoint
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.write_conflict import WriteConflict
from tests.acceptance.test_delivery_guards import NOTICE, GuardRig
from tests.acceptance.test_delivery_safety import ENVIRONMENT, ISSUER, START, _event
from tests.fakes.memory_fault_injector import MemoryFaultInjector

pytestmark = pytest.mark.arch("§10.1")
COHORT = f"E#0#DAY#{START.date()}"
PARTITION = f"REPUTATION#{ENVIRONMENT}#{ISSUER}"
SUSPENSION = StateKey(f"EMAIL_SUSPENSION#{ISSUER}", "STATE")
SIGNALS = (
    DeliveryStatus.SENT,
    DeliveryStatus.DELIVERED,
    DeliveryStatus.DEFERRED,
    DeliveryStatus.BOUNCED,
    DeliveryStatus.COMPLAINED,
)


def _counts(rig: GuardRig, cohort: str = COHORT) -> dict[str, int]:
    row = rig.state.get_strong(StateKey(PARTITION, cohort))
    return (
        {name: int(value) for name, value in row.attributes.items() if type(value) is int}
        if row
        else {}
    )


def _reputation(rig: GuardRig, faults: MemoryFaultInjector | None = None) -> MailReputation:
    return MailReputation(
        rig.state, ENVIRONMENT, rig.clock, Mock(), faults or MemoryFaultInjector()
    )


@given(st.lists(st.tuples(st.integers(1, 4), st.sampled_from(SIGNALS)), max_size=30))
def test_reputation_counts_are_order_and_duplicate_independent(
    events: list[tuple[int, DeliveryStatus]],
) -> None:
    rig = GuardRig()
    reputation = _reputation(rig)
    _ = tuple(map(lambda entry: reputation.record(ISSUER, str(entry[0]), START, entry[1]), events))
    unique = set(events)
    expected = {
        "sends": len({attempt for attempt, status in unique}),
        "bounces": sum(status == DeliveryStatus.BOUNCED for attempt, status in unique),
        "complaints": sum(status == DeliveryStatus.COMPLAINED for attempt, status in unique),
    }
    assert {name: _counts(rig).get(name, 0) for name in expected} == expected


def _ingress(rig: GuardRig, reputation: MailReputation) -> EmailIngress:
    return EmailIngress(
        ENVIRONMENT,
        rig.control,
        rig.objects,
        rig.suppressions,
        MemoryFaultInjector(),
        clock=rig.clock,
        reputation=reputation,
    )


def _sent(rig: GuardRig) -> None:
    rig.fiscal_header()
    rig.state.transact(rig.processor().prepare(NOTICE).operations)


def test_late_event_counts_in_attempt_cohort() -> None:
    rig = GuardRig()
    _sent(rig)
    rig.clock.advance(timedelta(days=3))
    event = replace(_event(), occurred_at=rig.clock.now(), status=DeliveryStatus.COMPLAINED)
    _ingress(rig, _reputation(rig)).receive_bound(event, EmailProvider.SES, rig.index)
    assert _counts(rig)["complaints"] == 1


def test_unbound_event_never_counts() -> None:
    rig = GuardRig()
    _sent(rig)
    event = replace(_event(), recipient="wrong@example.invalid")
    with pytest.raises(ValueError, match="outside"):
        _ingress(rig, _reputation(rig)).receive_bound(event, EmailProvider.SES, rig.index)
    assert not _counts(rig)


@pytest.mark.parametrize(
    ("sends", "bounces", "complaints", "suspended"),
    [
        (199, 5, 0, False),
        (200, 4, 0, False),
        (200, 5, 0, True),
        (2000, 0, 1, False),
        (2000, 0, 2, True),
    ],
)
def test_issuer_is_suspended_only_above_thresholds(
    sends: int, bounces: int, complaints: int, suspended: bool
) -> None:
    rig = GuardRig()
    status = DeliveryStatus.BOUNCED if bounces else DeliveryStatus.COMPLAINED
    rig.state.transact(
        (
            StatePut(
                StateItem(
                    StateKey(PARTITION, COHORT),
                    {
                        "sends": sends - 1,
                        "bounces": max(0, bounces - 1),
                        "complaints": max(0, complaints - 1),
                    },
                )
            ),
        )
    )
    _reputation(rig).record(ISSUER, NOTICE.attempt_id, START, status)
    assert (rig.state.get_strong(SUSPENSION) is not None) is suspended


def test_count_failure_after_s3_is_retried_without_double_count() -> None:
    rig = GuardRig()
    _sent(rig)
    reputation = _reputation(rig, MemoryFaultInjector(frozenset({AFTER_REPUTATION_COUNT})))
    ingress = _ingress(rig, reputation)
    event = replace(_event(), status=DeliveryStatus.COMPLAINED)
    with pytest.raises(InjectedFault):
        ingress.receive_bound(event, EmailProvider.SES, rig.index)
    ingress.receive_bound(event, EmailProvider.SES, rig.index)
    assert _counts(rig)["complaints"] == 1


def test_reactivation_ignores_pre_reset_events() -> None:
    rig = GuardRig()
    reputation = _reputation(rig)
    rig.state.transact(
        (StatePut(StateItem(SUSPENSION, {"epoch": 0, "suspendedAt": epoch_ms(START)})),)
    )
    rig.clock.advance(timedelta(hours=1))
    assert reputation.reactivate(ISSUER, "Reputation reviewed")
    reputation.record(ISSUER, NOTICE.attempt_id, START, DeliveryStatus.COMPLAINED)
    assert rig.state.get_strong(SUSPENSION) is None
    assert not _counts(rig, f"E#1#DAY#{START.date()}")


def test_simulator_acceptance_counts_as_one_send() -> None:
    rig = GuardRig()
    rig.fiscal_header()
    simulator = rig.factories[EmailProvider.SIMULATOR].return_value
    simulator.send.return_value = EmailSendResult(EmailSendStatus.ACCEPTED, "fixture")
    guard = GuardedEmailSender(
        rig.state,
        rig.control,
        rig.suppressions,
        rig.factories,
        dev=True,
        allowlist={},
        environment=ENVIRONMENT,
        clock=rig.clock,
    )
    processor = DeliverNotice(
        rig.journal,
        guard,
        rig.clock,
        rig.observer,
        store=rig.state,
        attempts=rig.index,
        reputation=_reputation(rig),
    )
    rig.state.transact(processor.prepare(NOTICE).operations)
    processor.prepare(NOTICE)
    simulator.send.assert_called_once()
    assert _counts(rig) == {"sends": 1}


def test_concurrent_duplicate_event_counts_once() -> None:
    rig = GuardRig()
    duplicate = _reputation(rig)
    event = (ISSUER, NOTICE.attempt_id, START, DeliveryStatus.COMPLAINED)

    def count_duplicate(point: FaultPoint) -> None:
        if point == BEFORE_REPUTATION_COUNT:
            duplicate.record(*event)

    faults = Mock()
    faults.hit.side_effect = count_duplicate
    reputation = MailReputation(rig.state, ENVIRONMENT, rig.clock, Mock(), faults)

    try:
        reputation.record(*event)
    except WriteConflict:
        reputation.record(*event)

    assert _counts(rig) == {"sends": 1, "complaints": 1}


def test_reactivated_issuer_is_not_resuspended_by_previous_counts() -> None:
    rig = GuardRig()
    reputation = _reputation(rig)
    previous = {"sends": 200, "bounces": 5}
    marker = StateKey(f"REPUTATION_ATTEMPT#{ENVIRONMENT}#{NOTICE.attempt_id}", "STATE")
    rig.state.transact(
        (
            StatePut(StateItem(StateKey(PARTITION, COHORT), {**previous})),
            StatePut(
                StateItem(
                    marker,
                    {
                        "epoch": 0,
                        "cohort": START.date().isoformat(),
                        "accepted": True,
                        "bounced": True,
                    },
                )
            ),
        )
    )
    reputation.record(ISSUER, NOTICE.attempt_id, START, DeliveryStatus.BOUNCED)
    assert rig.state.get_strong(SUSPENSION) is not None
    assert reputation.reactivate(ISSUER, "Reputation reviewed")
    rig.clock.advance(timedelta(hours=1))
    started = rig.clock.now()

    reputation.record(ISSUER, "new-attempt", started, DeliveryStatus.SENT)
    reputation.record(ISSUER, "new-attempt", started, DeliveryStatus.BOUNCED)

    assert rig.state.get_strong(SUSPENSION) is None
    assert _counts(rig, f"E#1#DAY#{started.date()}") == {"sends": 1, "bounces": 1}
    assert _counts(rig) == previous


@pytest.mark.parametrize(("days_ago", "suspended"), [(29, True), (30, False)])
def test_reputation_window_includes_day_29_and_excludes_day_30(
    days_ago: int, suspended: bool
) -> None:
    rig = GuardRig()
    cohort = (START - timedelta(days=days_ago)).date()
    rig.state.transact(
        (
            StatePut(
                StateItem(StateKey(PARTITION, f"E#0#DAY#{cohort}"), {"sends": 200, "bounces": 5})
            ),
        )
    )

    _reputation(rig).record(ISSUER, NOTICE.attempt_id, START, DeliveryStatus.BOUNCED)

    assert (rig.state.get_strong(SUSPENSION) is not None) is suspended
