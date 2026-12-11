from unittest.mock import Mock

import httpx
import pytest

from invoicing.adapters.email.brevo_account_balance import BrevoAccountBalance
from invoicing.application.delivery.brevo_credit_ledger import BREVO_CREDITS
from invoicing.application.delivery.brevo_reconciliation import BrevoReconciliation
from invoicing.ports.services.brevo_balance_unavailable import BrevoBalanceUnavailable
from tests.acceptance.test_delivery_guards import GuardRig
from tests.fakes.memory_brevo_balance import MemoryBrevoBalance
from tests.fakes.memory_fault_injector import MemoryFaultInjector

pytestmark = pytest.mark.arch("§10.2")
MAIL_PLAN = {"type": "free", "creditsType": "sendLimit", "credits": 10.9}
SMS_PLAN = {"type": "sms", "creditsType": "sendLimit", "credits": 80}


@pytest.mark.parametrize(
    ("status", "plan", "expected"),
    [
        (200, [MAIL_PLAN, SMS_PLAN], 10),
        (200, [SMS_PLAN], BrevoBalanceUnavailable.INVALID),
        (401, [], BrevoBalanceUnavailable.INVALID),
        (429, [], BrevoBalanceUnavailable.THROTTLED),
    ],
)
def test_brevo_balance_port_contract(
    status: int, plan: list[dict[str, str | float]], expected: int | BrevoBalanceUnavailable
) -> None:
    def account(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET" and request.url.path == "/v3/account"
        assert request.headers["api-key"] == "fixture"
        return httpx.Response(status, json={"plan": plan})

    assert (
        BrevoAccountBalance("fixture", httpx.MockTransport(account)).read()
        == MemoryBrevoBalance(expected).read()
    )


@pytest.mark.parametrize(
    ("status", "plan", "metric_name"),
    [
        (200, [SMS_PLAN], "BrevoReconcileInvalid"),
        (200, [dict(MAIL_PLAN, credits="wrong")], "BrevoReconcileInvalid"),
        (429, [], "BrevoReconcileThrottled"),
    ],
)
def test_reconciliation_ignores_sms_and_invalid_plans(
    status: int, plan: list[dict[str, str | float]], metric_name: str
) -> None:
    rig = GuardRig()
    rig.credits(4)
    transport = httpx.MockTransport(lambda request: httpx.Response(status, json={"plan": plan}))
    metric = Mock()
    BrevoReconciliation(
        rig.state,
        rig.clock,
        BrevoAccountBalance("fixture", transport),
        metric,
        MemoryFaultInjector(),
    ).run()
    balance = rig.state.get_strong(BREVO_CREDITS)
    assert balance is not None and balance.attributes == {"remaining": 4}
    metric.assert_called_once_with(metric_name)
