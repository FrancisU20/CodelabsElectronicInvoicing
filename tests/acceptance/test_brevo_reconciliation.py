from datetime import timedelta
from unittest.mock import Mock

import pytest

from invoicing.application.delivery.brevo_credit_ledger import BREVO_CREDITS
from invoicing.application.delivery.brevo_reconciliation import (
    AFTER_PROVIDER_BALANCE,
    BrevoReconciliation,
)
from invoicing.application.delivery.email_provider import EmailProvider
from invoicing.application.due_index import epoch_ms
from invoicing.ports.services.fault_injector import FaultPoint
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from tests.acceptance.test_delivery_guards import REQUEST, GuardRig
from tests.acceptance.test_delivery_safety import ISSUER, START
from tests.fakes.mail_controls import control as _control
from tests.fakes.memory_brevo_balance import MemoryBrevoBalance
from tests.fakes.memory_fault_injector import MemoryFaultInjector

pytestmark = pytest.mark.arch("§10.2 P-13")


def _reconcile(rig: GuardRig, credits: int | None = 300) -> tuple[BrevoReconciliation, Mock]:
    metric = Mock()
    return BrevoReconciliation(
        rig.state, rig.clock, MemoryBrevoBalance(credits), metric, MemoryFaultInjector()
    ), metric


def _balance(rig: GuardRig) -> StateItem:
    balance = rig.state.get_strong(BREVO_CREDITS)
    assert balance is not None
    return balance


def test_reconciliation_discards_snapshot_after_concurrent_reservation() -> None:
    rig = GuardRig()
    rig.credits(4)
    rig.control.read_email_control.return_value = _control(
        brevo=True
    ).read_email_control.return_value

    def reserve(point: FaultPoint) -> None:
        if point == AFTER_PROVIDER_BALANCE:
            rig.guard.submit(ISSUER, EmailProvider.BREVO, REQUEST)

    faults = Mock()
    faults.hit.side_effect = reserve
    BrevoReconciliation(rig.state, rig.clock, MemoryBrevoBalance(10), Mock(), faults).run()
    assert _balance(rig).attributes == {"remaining": 3, "version": 1}


def test_reconciliation_subtracts_recent_reservations() -> None:
    rig = GuardRig()
    rig.credits(7)
    ages = (5, 5, 5, 20, 20)
    rig.state.transact(
        tuple(
            StatePut(
                StateItem(
                    StateKey(
                        "CREDIT_RESERVATIONS#BREVO",
                        f"AT#{epoch_ms(START - timedelta(minutes=age)):013d}#{index}",
                    ),
                    {},
                )
            )
            for index, age in enumerate(ages)
        )
    )
    _reconcile(rig, 10)[0].run()
    assert _balance(rig).attributes["remaining"] == 7


def test_reconciliation_refills_after_provider_reset() -> None:
    rig = GuardRig()
    rig.credits(0)
    reconciliation, metric = _reconcile(rig)
    reconciliation.run()
    assert _balance(rig).attributes == {
        "remaining": 300,
        "providerCredits": 300,
        "version": 1,
        "reconciledAt": epoch_ms(START),
    }
    metric.assert_called_once_with("BrevoReconcileSucceeded")


def test_reconciliation_without_key_leaves_balance() -> None:
    rig = GuardRig()
    rig.credits(4)
    reconciliation, metric = _reconcile(rig, None)
    reconciliation.run()
    assert _balance(rig).attributes == {"remaining": 4}
    metric.assert_called_once_with("BrevoReconcileSkipped")


def test_reconciliation_subtracts_a_reservation_made_by_the_sender() -> None:
    rig = GuardRig()
    rig.credits(4)
    rig.control.read_email_control.return_value = _control(
        brevo=True
    ).read_email_control.return_value
    rig.guard.submit(ISSUER, EmailProvider.BREVO, REQUEST)
    rig.clock.advance(timedelta(minutes=5))

    _reconcile(rig, 10)[0].run()

    assert _balance(rig).attributes["remaining"] == 9
