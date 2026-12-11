from collections.abc import Callable
from enum import StrEnum
from itertools import product

import pytest

from invoicing.domain.states.delivery_status import DeliveryStatus
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.domain.states.invalid_transition import InvalidTransition
from invoicing.domain.states.transition import Transition
from invoicing.domain.states.transition_cause import TransitionCause
from invoicing.domain.states.transition_observer import TransitionObserver

pytestmark = pytest.mark.arch("Anexo 01 §A4")

type Apply[Status: StrEnum] = Callable[[Transition[Status], TransitionObserver], Status]

EXPECTED_FISCAL_PAIRS = {
    (FiscalStatus.ACCEPTED, FiscalStatus.ORDER_HOLD),
    (FiscalStatus.ACCEPTED, FiscalStatus.NUMBER_CLAIMED),
    (FiscalStatus.ACCEPTED, FiscalStatus.CONFLICT),
    (FiscalStatus.ORDER_HOLD, FiscalStatus.NUMBER_CLAIMED),
    (FiscalStatus.ORDER_HOLD, FiscalStatus.GAP_DECISION_REQUIRED),
    (FiscalStatus.ORDER_HOLD, FiscalStatus.CONFLICT),
    (FiscalStatus.GAP_DECISION_REQUIRED, FiscalStatus.CONFLICT),
    (FiscalStatus.NUMBER_CLAIMED, FiscalStatus.SIGNED),
    (FiscalStatus.NUMBER_CLAIMED, FiscalStatus.CONFLICT),
    (FiscalStatus.SIGNED, FiscalStatus.SUBMITTING),
    (FiscalStatus.SUBMITTING, FiscalStatus.SRI_RECEIVED),
    (FiscalStatus.SUBMITTING, FiscalStatus.RETURNED),
    (FiscalStatus.SUBMITTING, FiscalStatus.RECONCILING),
    (FiscalStatus.RECONCILING, FiscalStatus.SRI_RECEIVED),
    (FiscalStatus.RECONCILING, FiscalStatus.RETURNED),
    (FiscalStatus.RECONCILING, FiscalStatus.AUTH_PENDING),
    (FiscalStatus.RECONCILING, FiscalStatus.AUTHORIZED),
    (FiscalStatus.RECONCILING, FiscalStatus.NOT_AUTHORIZED),
    (FiscalStatus.SRI_RECEIVED, FiscalStatus.AUTH_PENDING),
    (FiscalStatus.SRI_RECEIVED, FiscalStatus.AUTHORIZED),
    (FiscalStatus.SRI_RECEIVED, FiscalStatus.NOT_AUTHORIZED),
    (FiscalStatus.SRI_RECEIVED, FiscalStatus.RECONCILING),
    (FiscalStatus.AUTH_PENDING, FiscalStatus.AUTHORIZED),
    (FiscalStatus.AUTH_PENDING, FiscalStatus.NOT_AUTHORIZED),
    (FiscalStatus.AUTH_PENDING, FiscalStatus.RECONCILING),
}

EXPECTED_FISCAL_QUALIFIED = {
    (FiscalStatus.ADMISSION_PENDING, FiscalStatus.ACCEPTED): frozenset(
        {TransitionCause.ACTIVATION}
    ),
    (FiscalStatus.ADMISSION_PENDING, FiscalStatus.ABANDONED): frozenset(
        {
            TransitionCause.ADMISSION_DECIDED,
        }
    ),
    (FiscalStatus.GAP_DECISION_REQUIRED, FiscalStatus.ORDER_HOLD): frozenset(
        {TransitionCause.WAIT, TransitionCause.PREDECESSOR_TAKES_TURN}
    ),
    (FiscalStatus.GAP_DECISION_REQUIRED, FiscalStatus.NUMBER_CLAIMED): frozenset(
        {
            TransitionCause.SKIP_WITH_TURN,
        }
    ),
    (FiscalStatus.SUBMITTING, FiscalStatus.SUBMITTING): frozenset(
        {
            TransitionCause.R1_WITH_NEW_ATTEMPT,
        }
    ),
    (FiscalStatus.RECONCILING, FiscalStatus.SUBMITTING): frozenset(
        {
            TransitionCause.R1_WITH_NEW_ATTEMPT,
            TransitionCause.R3,
        }
    ),
    (FiscalStatus.RETURNED, FiscalStatus.SIGNED): frozenset(
        {
            TransitionCause.CORRECTABLE_NEXT_REVISION,
        }
    ),
    (FiscalStatus.NOT_AUTHORIZED, FiscalStatus.SIGNED): frozenset(
        {
            TransitionCause.CORRECTABLE_NEXT_REVISION,
        }
    ),
}

EXPECTED_DELIVERY_PAIRS = {
    (DeliveryStatus.PENDING, DeliveryStatus.SENT),
    (DeliveryStatus.PENDING, DeliveryStatus.UNCERTAIN),
    (DeliveryStatus.PENDING, DeliveryStatus.REJECTED),
    (DeliveryStatus.PENDING, DeliveryStatus.DEFERRED_QUOTA),
    (DeliveryStatus.PENDING, DeliveryStatus.SUPPRESSED),
    (DeliveryStatus.PENDING, DeliveryStatus.PHYSICAL_DELIVERY),
    (DeliveryStatus.UNCERTAIN, DeliveryStatus.SENT),
    (DeliveryStatus.UNCERTAIN, DeliveryStatus.DELIVERED),
    (DeliveryStatus.UNCERTAIN, DeliveryStatus.BOUNCED),
    (DeliveryStatus.UNCERTAIN, DeliveryStatus.COMPLAINED),
    (DeliveryStatus.UNCERTAIN, DeliveryStatus.POSSIBLE_DUPLICATE),
    (DeliveryStatus.SENT, DeliveryStatus.DELIVERED),
    (DeliveryStatus.SENT, DeliveryStatus.DEFERRED),
    (DeliveryStatus.SENT, DeliveryStatus.BOUNCED),
    (DeliveryStatus.SENT, DeliveryStatus.COMPLAINED),
    (DeliveryStatus.DEFERRED, DeliveryStatus.DELIVERED),
    (DeliveryStatus.DEFERRED, DeliveryStatus.BOUNCED),
    (DeliveryStatus.DELIVERED, DeliveryStatus.COMPLAINED),
    (DeliveryStatus.DEFERRED_QUOTA, DeliveryStatus.PHYSICAL_DELIVERY),
    (DeliveryStatus.BOUNCED, DeliveryStatus.PHYSICAL_DELIVERY),
    (DeliveryStatus.SUPPRESSED, DeliveryStatus.PHYSICAL_DELIVERY),
}

EXPECTED_DELIVERY_QUALIFIED = {
    (DeliveryStatus.DEFERRED_QUOTA, DeliveryStatus.PENDING): frozenset(
        {
            TransitionCause.QUOTA_RELOADED,
        }
    ),
}

EXPECTED_INTENT_PAIRS = {
    (IntentStatus.PENDING, IntentStatus.CLAIMED),
    (IntentStatus.CLAIMED, IntentStatus.PUBLISHED),
}

EXPECTED_INTENT_QUALIFIED = {
    (IntentStatus.CLAIMED, IntentStatus.PENDING): frozenset({TransitionCause.CLAIM_EXPIRED}),
    (IntentStatus.PUBLISHED, IntentStatus.PUBLISHED): frozenset(
        {
            TransitionCause.REPUBLISH_WITH_INCREMENT,
        }
    ),
    (IntentStatus.PUBLISHED, IntentStatus.DONE): frozenset({TransitionCause.EFFECT_TRANSACTION}),
}


class RecordingObserver:
    def __init__(self) -> None:
        self.metrics: list[str] = []
        self.late_events: list[tuple[StrEnum, StrEnum]] = []

    def increment(self, metric: str) -> None:
        self.metrics.append(metric)

    def record_late_regression(self, current: StrEnum, target: StrEnum) -> None:
        self.late_events.append((current, target))


def _accepts[Status: StrEnum](
    apply: Apply[Status], current: Status, target: Status, cause: TransitionCause
) -> bool:
    try:
        applied_status = apply(Transition(current, target, cause), RecordingObserver())
    except InvalidTransition:
        return False
    assert applied_status is target
    return True


@pytest.mark.parametrize(
    ("status_type", "apply", "expected_pairs"),
    [
        pytest.param(FiscalStatus, FiscalStatus.apply, EXPECTED_FISCAL_PAIRS, id="fiscal"),
        pytest.param(DeliveryStatus, DeliveryStatus.apply, EXPECTED_DELIVERY_PAIRS, id="delivery"),
        pytest.param(IntentStatus, IntentStatus.apply, EXPECTED_INTENT_PAIRS, id="intent"),
    ],
)
def test_apply_standard_cause_accepts_exactly_annex_pairs[Status: StrEnum](
    status_type: type[Status], apply: Apply[Status], expected_pairs: set[tuple[Status, Status]]
) -> None:
    accepted_pairs = {
        (current, target)
        for current, target in product(status_type, repeat=2)
        if _accepts(apply, current, target, TransitionCause.STANDARD)
    }
    assert accepted_pairs == expected_pairs


@pytest.mark.parametrize(
    ("status_type", "apply", "ordinary_pairs", "expected_qualified"),
    [
        pytest.param(
            FiscalStatus,
            FiscalStatus.apply,
            EXPECTED_FISCAL_PAIRS,
            EXPECTED_FISCAL_QUALIFIED,
            id="fiscal",
        ),
        pytest.param(
            DeliveryStatus,
            DeliveryStatus.apply,
            EXPECTED_DELIVERY_PAIRS,
            EXPECTED_DELIVERY_QUALIFIED,
            id="delivery",
        ),
        pytest.param(
            IntentStatus,
            IntentStatus.apply,
            EXPECTED_INTENT_PAIRS,
            EXPECTED_INTENT_QUALIFIED,
            id="intent",
        ),
    ],
)
def test_apply_qualified_pair_accepts_only_annex_causes[Status: StrEnum](
    status_type: type[Status],
    apply: Apply[Status],
    ordinary_pairs: set[tuple[Status, Status]],
    expected_qualified: dict[tuple[Status, Status], frozenset[TransitionCause]],
) -> None:
    candidate_causes = frozenset(TransitionCause) - {TransitionCause.LATE_REGRESSION}
    accepted = {
        (current, target, cause)
        for current, target, cause in product(status_type, status_type, candidate_causes)
        if (current, target) not in ordinary_pairs and _accepts(apply, current, target, cause)
    }
    expected = {
        (current, target, cause)
        for (current, target), causes in expected_qualified.items()
        for cause in causes
    }
    assert accepted == expected


@pytest.mark.parametrize(
    ("current", "target", "cause"),
    [
        (FiscalStatus.GAP_DECISION_REQUIRED, FiscalStatus.ORDER_HOLD, TransitionCause.WAIT),
        (
            FiscalStatus.GAP_DECISION_REQUIRED,
            FiscalStatus.NUMBER_CLAIMED,
            TransitionCause.SKIP_WITH_TURN,
        ),
        (
            FiscalStatus.SUBMITTING,
            FiscalStatus.SUBMITTING,
            TransitionCause.R1_WITH_NEW_ATTEMPT,
        ),
        (FiscalStatus.RECONCILING, FiscalStatus.SUBMITTING, TransitionCause.R3),
        (FiscalStatus.RETURNED, FiscalStatus.SIGNED, TransitionCause.CORRECTABLE_NEXT_REVISION),
    ],
)
def test_fiscal_apply_qualified_transition_accepts_target(
    current: FiscalStatus, target: FiscalStatus, cause: TransitionCause
) -> None:
    assert FiscalStatus.apply(Transition(current, target, cause), RecordingObserver()) is target


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (FiscalStatus.AUTHORIZED, FiscalStatus.RECONCILING),
        (FiscalStatus.SUBMITTING, FiscalStatus.SUBMITTING),
        (FiscalStatus.RECONCILING, FiscalStatus.SUBMITTING),
        (FiscalStatus.RETURNED, FiscalStatus.SIGNED),
    ],
)
def test_fiscal_apply_forbidden_transition_raises_and_counts(
    current: FiscalStatus, target: FiscalStatus
) -> None:
    observer = RecordingObserver()
    with pytest.raises(InvalidTransition):
        FiscalStatus.apply(Transition(current, target), observer)

    assert observer.metrics == ["InvalidTransitionRejected"]


def test_delivery_apply_late_regression_records_event_and_preserves_state() -> None:
    observer = RecordingObserver()
    event = Transition(
        DeliveryStatus.DELIVERED, DeliveryStatus.SENT, TransitionCause.LATE_REGRESSION
    )

    assert DeliveryStatus.apply(event, observer) is DeliveryStatus.DELIVERED
    assert observer.late_events == [(DeliveryStatus.DELIVERED, DeliveryStatus.SENT)]


def test_fiscal_apply_late_regression_on_declared_transition_raises_and_counts() -> None:
    observer = RecordingObserver()
    event = Transition(
        FiscalStatus.SRI_RECEIVED, FiscalStatus.AUTHORIZED, TransitionCause.LATE_REGRESSION
    )

    with pytest.raises(InvalidTransition):
        FiscalStatus.apply(event, observer)

    assert observer.metrics == ["InvalidTransitionRejected"]
    assert observer.late_events == []


def test_delivery_apply_quota_reload_reopens_attempt() -> None:
    event = Transition(
        DeliveryStatus.DEFERRED_QUOTA, DeliveryStatus.PENDING, TransitionCause.QUOTA_RELOADED
    )

    assert DeliveryStatus.apply(event, RecordingObserver()) is DeliveryStatus.PENDING


def test_intent_apply_effect_transaction_marks_done() -> None:
    event = Transition(
        IntentStatus.PUBLISHED, IntentStatus.DONE, TransitionCause.EFFECT_TRANSACTION
    )

    assert IntentStatus.apply(event, RecordingObserver()) is IntentStatus.DONE


def test_intent_apply_done_without_effect_transaction_rejects_transition() -> None:
    event = Transition(IntentStatus.PUBLISHED, IntentStatus.DONE)

    with pytest.raises(InvalidTransition):
        IntentStatus.apply(event, RecordingObserver())
