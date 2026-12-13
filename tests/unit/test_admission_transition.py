from datetime import UTC, datetime

import pytest

from invoicing.application.admission.admission_state import AdmissionState
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.business_reservation import BusinessReservation
from invoicing.domain.states.invalid_transition import InvalidTransition
from invoicing.domain.states.reservation_state import ReservationState
from invoicing.domain.states.transition import INVALID_TRANSITION_METRIC
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from tests.fakes.memory_state_store import MemoryStateStore
from tests.fakes.recording_transition_observer import RecordingTransitionObserver


@pytest.mark.arch("Anexo 01 A4")
def test_activation_rejects_an_undeclared_reservation_transition() -> None:
    observer = RecordingTransitionObserver()
    state = AdmissionState(MemoryStateStore(), observer)
    target = AdmissionTarget("issuer-test", FiscalEnvironment.CERTIFICATION)
    reservation = BusinessReservation(
        "admission-test", "doc-test", "digest", ReservationState.ACTIVE
    )

    with pytest.raises(InvalidTransition):
        state.activate(target, "sale-test", reservation, datetime(2026, 12, 10, tzinfo=UTC))

    assert observer.metrics == [INVALID_TRANSITION_METRIC]
