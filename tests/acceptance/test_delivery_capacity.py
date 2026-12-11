import json
from datetime import timedelta
from unittest.mock import Mock

import pytest

from invoicing.application.delivery.brevo_credit_ledger import BREVO_CREDITS
from invoicing.application.delivery.delivery_capacity import DeliveryCapacity
from invoicing.application.due_index import epoch_ms
from invoicing.application.security.client_access import ClientAccess
from invoicing.handlers.m2m_handler import M2mHandler
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_m2m_security import OTHER, SecurityRig
from tests.acceptance.test_series_turn import START

pytestmark = pytest.mark.arch("§10.2")
CAPACITY_PATH = f"/v1/issuers/{SCOPE.issuer_id}/delivery-capacity"


def _handler(rig: SecurityRig, capacity: int = 100) -> M2mHandler:
    return M2mHandler(
        ClientAccess(rig.store, rig.clock),
        SCOPE.environment,
        invoice=rig.invoice,
        feed=rig.feed,
        gaps=Mock(),
        downloads=rig.downloads,
        capacity=DeliveryCapacity(rig.store, rig.clock, capacity),
    )


@pytest.mark.parametrize(
    ("configured", "remaining", "age", "band"),
    [
        (100, 20, None, "UNKNOWN"),
        (100, 20, timedelta(hours=26, milliseconds=1), "UNKNOWN"),
        (0, 20, timedelta(), "UNKNOWN"),
        (100, 1, timedelta(), "EXHAUSTED"),
        (100, 2, timedelta(), "LOW"),
        (100, 19, timedelta(), "LOW"),
        (100, 20, timedelta(), "SUFFICIENT"),
    ],
)
def test_capacity_bands(configured: int, remaining: int, age: timedelta | None, band: str) -> None:
    rig = SecurityRig()
    rig.store.transact(
        (
            StatePut(
                StateItem(
                    BREVO_CREDITS,
                    {
                        "remaining": remaining,
                        **({"reconciledAt": epoch_ms(START - age)} if age is not None else {}),
                    },
                )
            ),
        )
    )
    response = _handler(rig, configured).handle(rig.event("GET", CAPACITY_PATH))
    assert response.status_code == 200 and json.loads(response.body)["capacity"] == band


def test_capacity_never_exposes_balance() -> None:
    rig = SecurityRig()
    response = _handler(rig).handle(rig.event("GET", CAPACITY_PATH))
    assert set(json.loads(response.body)) == {"capacity", "basis", "reconciledAt"}


def test_capacity_unknown_issuer_is_identical_to_forbidden() -> None:
    rig = SecurityRig()
    rig.store.transact(
        (StatePut(StateItem(StateKey(f"ISSUER#{OTHER}", f"PROFILE#{SCOPE.environment}"), {})),)
    )
    handler = _handler(rig)
    forbidden = handler.handle(rig.event("GET", f"/v1/issuers/{OTHER}/delivery-capacity"))
    missing = handler.handle(rig.event("GET", "/v1/issuers/missing/delivery-capacity"))
    assert forbidden == missing and missing.status_code == 404


def test_capacity_reports_suspended_issuer() -> None:
    rig = SecurityRig()
    rig.store.transact(
        (
            StatePut(
                StateItem(StateKey(f"EMAIL_SUSPENSION#{SCOPE.issuer_id}", "STATE"), {"epoch": 0})
            ),
        )
    )
    response = _handler(rig, 0).handle(rig.event("GET", CAPACITY_PATH))
    assert json.loads(response.body)["capacity"] == "SUSPENDED"
