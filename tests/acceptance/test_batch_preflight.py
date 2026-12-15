from dataclasses import replace
from json import dumps
from unittest.mock import Mock

import pytest

from invoicing.application.admission.admission_records import document_header_key
from invoicing.ports.services.reception_status import ReceptionStatus
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from tests.acceptance.test_invoice_admission import SCOPE
from tests.fakes.memory_object_store import MemoryObjectStore
from tests.fakes.memory_state_store import MemoryStateStore
from tests.integration.batch_traffic import receipt
from tests.integration.dev_batch import DevBatch, preflight, simulate_batch_role
from tests.integration.test_dev_pilot import SECOND_ISSUER

pytestmark = pytest.mark.arch("§4.1 §7.3 §9 §17 P-02 P-14")


def test_batch_role_simulation_requires_leading_keys_and_enclosing_operation() -> None:
    session = Mock()
    clients = session.client.return_value
    clients.get_function_configuration.return_value = {
        "Role": "fixture",
        "Environment": {"Variables": {"STATE_TABLE": "state"}},
    }
    clients.describe_table.return_value = {"Table": {"TableArn": "state"}}
    simulate = clients.simulate_principal_policy
    deny = {"EvaluationResults": [{"EvalDecision": "implicitDeny"}]}
    simulate.side_effect = [{"EvaluationResults": [{"EvalDecision": "allowed"}]}, deny, deny]
    simulate_batch_role(session, "reconciler", "fixture")
    positive, negative = simulate.call_args_list
    leading = {
        "ContextKeyName": "dynamodb:LeadingKeys",
        "ContextKeyValues": ["BATCH#fixture"],
        "ContextKeyType": "stringList",
    }
    assert positive.kwargs["ContextEntries"] == [
        leading,
        {
            "ContextKeyName": "dynamodb:EnclosingOperation",
            "ContextKeyType": "string",
            "ContextKeyValues": ["TransactWriteItems"],
        },
    ]
    assert negative.kwargs["ContextEntries"] == [leading]
    with pytest.raises(ValueError, match="Unexpected batch policy"):
        simulate_batch_role(session, "api", "fixture")


@pytest.mark.parametrize("bound", [False, True], ids=["unbound", "foreign-poller"])
def test_dev_batch_preflight_rejects_unbound_client_or_foreign_poller(bound: bool) -> None:
    session = Mock()
    clients = session.client.return_value
    clients.describe_stacks.return_value = {
        "Stacks": [
            {
                "Outputs": [
                    {"OutputKey": "EmailSimulatorArn", "OutputValue": "fixture"},
                    {"OutputKey": "SriSoapUrl", "OutputValue": "sim"},
                ]
            }
        ]
    }
    scope = replace(SCOPE, issuer_id=SECOND_ISSUER, issuer_ruc="00" + "1" * 11)

    def variables(*, FunctionName: str) -> dict[str, dict[str, dict[str, str]]]:
        url = "foreign" if FunctionName.endswith("poller") else "sim"
        return {
            "Environment": {
                "Variables": {
                    "EMAIL_SIMULATOR_ARN": "fixture",
                    "DEPLOYMENT_ENVIRONMENT": "dev",
                    "FISCAL_ENVIRONMENT": scope.environment,
                    "SRI_SIMULATOR_URL": url,
                }
            }
        }

    clients.get_function_configuration.side_effect = variables
    store = Mock()
    store.get_strong.side_effect = [
        StateItem(StateKey("client", "profile"), {}),
        Mock() if bound else None,
    ]
    with pytest.raises(ValueError, match="same simulator" if bound else "Unbound"):
        preflight(session, store, scope)
    store.transact.assert_not_called()
    clients.put_object.assert_not_called()
    clients.invoke.assert_not_called()


@pytest.mark.parametrize(
    "first", [ReceptionStatus.PRE_SEND_FAILURE, ReceptionStatus.RECEIVED, None]
)
def test_receipt_accepts_r1_and_requires_one_received_pair(first: ReceptionStatus | None) -> None:
    store = MemoryStateStore()
    objects = MemoryObjectStore()
    key = document_header_key("document")
    store.transact(
        (StatePut(StateItem(key, {"fiscalStatus": "AUTHORIZED", "accessKey": "synthetic"})),)
    )

    def pair(attempt: str, status: ReceptionStatus | None) -> None:
        store.transact(
            (StatePut(StateItem(StateKey(key.partition_key, f"ATTEMPT#{attempt}"), {})),)
        )
        prefix = f"attempts/{SCOPE.environment}/{SCOPE.issuer_id}/synthetic/{attempt}"
        objects.put_if_absent(
            prefix + ".request.json",
            dumps(
                {
                    "attemptId": attempt,
                    "accessKey": "synthetic",
                    "documentId": "document",
                    "createdAt": "2026-01-01T00:00:00Z",
                }
            ).encode(),
        )
        if status:
            objects.put_if_absent(
                prefix + ".result.json",
                dumps(
                    {"attemptId": attempt, "outcome": status, "recordedAt": "2026-01-01T00:00:01Z"}
                ).encode(),
            )

    pair("first", first)
    pair("second", ReceptionStatus.RECEIVED)
    dev = Mock(spec=DevBatch, store=store, objects=objects, scope=SCOPE)
    if first == ReceptionStatus.PRE_SEND_FAILURE:
        assert receipt(dev, "document")[1].second == 1
        return
    with pytest.raises(ValueError):
        receipt(dev, "document")
