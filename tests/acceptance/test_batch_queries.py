import json
from datetime import timedelta
from unittest.mock import Mock
from urllib.parse import urlencode

import pytest

from invoicing.application.admission.admission_records import batch_header_key, document_header_key
from invoicing.application.admission.admission_service import AFTER_COMMIT, AFTER_RESERVATION
from invoicing.application.batches.batch_counters import CLOSED, counter
from invoicing.application.batches.batch_lifecycle import BatchLifecycle
from invoicing.application.batches.batch_queries import BatchQueries
from invoicing.application.security.client_access import ClientAccess
from invoicing.domain.batch_row import row_document_id
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.handlers.batch_handler import BatchHandler
from invoicing.handlers.http_response import HttpResponse
from invoicing.handlers.invoice_handler import InvoiceHandler
from invoicing.handlers.m2m_handler import M2mHandler
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_value import StateValue
from tests.acceptance.test_batch_activation import _imports, _post
from tests.acceptance.test_batch_reservation import BatchRig
from tests.acceptance.test_invoice_admission import SCOPE, _validate_invoice
from tests.acceptance.test_m2m_security import SecurityRig
from tests.integration.acceptance_stores import AcceptanceStores


class QueryRig(BatchRig):
    def __init__(self) -> None:
        super().__init__()
        self.security = SecurityRig(AcceptanceStores(self.store, self.objects))
        service = self.service()
        self.handler = M2mHandler(
            ClientAccess(self.store, self.clock),
            SCOPE.environment,
            invoice=InvoiceHandler(service, _validate_invoice),
            feed=self.security.feed,
            gaps=Mock(),
            downloads=self.security.downloads,
            batches=BatchHandler(BatchQueries(service, self.store, b"q" * 32)),
        )

    def get(self, path: str, **query: str) -> HttpResponse:
        event = self.security.event("GET", path)
        event["rawQueryString"] = urlencode(query)
        return self.handler.handle(event)

    def active(self) -> str:
        return str(json.loads(_post(self.service()).body)["id"])


@pytest.mark.arch("§4.1 §7.1")
def test_batch_get_waits_for_commit_and_recovers_activation_once() -> None:
    rig = QueryRig()
    batch_id = rig.interrupt(AFTER_RESERVATION)
    path = f"/v1/batches/{batch_id}"
    hidden = rig.get(path)
    assert hidden.status_code == 404
    assert json.loads(hidden.body) == {"code": "ADMISSION_NOT_CONFIRMED"}
    with pytest.raises(InjectedFault):
        _post(rig.service(AFTER_COMMIT))
    assert not _imports(rig, batch_id)
    accepted = rig.get(path)
    assert accepted.status_code == 200
    assert json.loads(accepted.body)["countsAreFinal"] is False
    assert rig.get(path).body == accepted.body
    assert len(_imports(rig, batch_id)) == 1


@pytest.mark.arch("§6 §7.1")
def test_batch_get_sums_closed_shards() -> None:
    rig = QueryRig()
    batch_id = rig.active()
    header = batch_header_key(batch_id)
    rig.store.transact(
        (
            StatePatch(header, StateChanges(assign={"importedThrough": 2, "closedAt": 42})),
            StatePut(
                StateItem(StateKey(header.partition_key, "COUNTER#00#AUTHORIZED"), {"count": 1})
            ),
            StatePut(
                StateItem(StateKey(header.partition_key, "COUNTER#01#AUTHORIZED"), {"count": 1})
            ),
        )
    )
    summary = json.loads(rig.get(f"/v1/batches/{batch_id}").body)
    assert summary["countsAreFinal"] is True
    assert summary["counts"] == {"AUTHORIZED": 2}


@pytest.mark.arch("§6 §7.1 §9 P-07")
@pytest.mark.parametrize(
    ("field", "value"),
    [("clientId", "other"), ("issuerId", "other"), ("fiscalEnvironment", "PRODUCTION")],
)
def test_batch_get_hides_foreign_context(field: str, value: str) -> None:
    rig = QueryRig()
    batch_id = rig.active()
    rig.store.transact(
        (StatePatch(batch_header_key(batch_id), StateChanges(assign={field: value})),)
    )
    path = f"/v1/batches/{batch_id}"
    missing = rig.get("/v1/batches/missing")
    assert missing.status_code == 404
    assert rig.get(path) == rig.get(f"{path}/items") == missing


@pytest.mark.arch("§6 §7.1 §9")
def test_batch_items_cursor_preserves_filtered_position_and_context() -> None:
    rig = QueryRig()
    batch_id = rig.active()
    path = f"/v1/batches/{batch_id}/items"
    _seed_items(rig, batch_id)
    first = json.loads(rig.get(path, state="CONFLICT", limit="1").body)
    assert first["items"] == []
    cursor = first["cursor"]
    page = rig.get(path, state="CONFLICT", limit="1", cursor=cursor)
    assert "never-return" not in page.body
    assert json.loads(page.body)["items"] == [
        {
            "position": 2,
            "externalId": "row-2",
            "documentId": row_document_id(batch_id, 2),
            "state": "CONFLICT",
        }
    ]
    other = QueryRig()
    other_path = f"/v1/batches/{other.active()}/items"
    assert other.get(other_path, state="CONFLICT", cursor=cursor).status_code == 400
    assert rig.get(path, state="AUTHORIZED", cursor=cursor).status_code == 400
    payload, signature = cursor.split(".")
    changed = ("B" if signature[0] == "A" else "A") + signature[1:]
    assert rig.get(path, state="CONFLICT", cursor=f"{payload}.{changed}").status_code == 400
    assert rig.get(path, limit="0").status_code == rig.get(path, limit="101").status_code == 400


@pytest.mark.arch("§6 §9 P-07")
def test_document_get_handles_opaque_batch_and_individual_ids() -> None:
    rig = QueryRig()
    batch_id = rig.active()
    row_id = row_document_id(batch_id, 1)
    row = document_header_key(row_id)
    fields: dict[str, StateValue] = {
        "issuerId": SCOPE.issuer_id,
        "fiscalEnvironment": SCOPE.environment,
        "externalId": "fixture",
        "clientId": SCOPE.client_id,
        "admissionKey": "owner",
        "fiscalStatus": FiscalStatus.ACCEPTED,
    }
    rig.store.transact(
        (
            StatePut(StateItem(row, {**fields, "batchId": batch_id})),
            StatePut(StateItem(document_header_key(batch_id), fields)),
        )
    )
    assert json.loads(rig.get(f"/v1/documents/{row_id}").body)["id"] == row_id
    assert json.loads(rig.get(f"/v1/documents/{batch_id}").body)["id"] == batch_id
    rig.store.transact((StatePatch(row, StateChanges(assign={"clientId": "other"})),))
    assert rig.get(f"/v1/documents/{row_id}").status_code == 404


def _seed_items(rig: QueryRig, batch_id: str) -> None:
    partition = batch_header_key(batch_id).partition_key
    rig.store.transact(
        tuple(
            StatePut(
                StateItem(
                    StateKey(partition, f"ITEM#{position:05d}"),
                    {
                        "documentId": row_document_id(batch_id, position),
                        "externalId": f"row-{position}",
                        "rowState": status,
                        "private": "never-return",
                    },
                )
            )
            for position, status in enumerate(("AUTHORIZED", "CONFLICT"), 1)
        )
    )


@pytest.mark.arch("§6 §7.1 §7.5")
def test_batch_does_not_close_on_an_inconsistent_counter_view() -> None:
    rig = QueryRig()
    batch = rig.active()
    key = batch_header_key(batch)
    first = StateKey(key.partition_key, "ITEM#00001")
    second = StateKey(key.partition_key, "ITEM#00002")
    rig.store.transact(
        (
            StatePatch(key, StateChanges(assign={"importedThrough": 2})),
            counter(first, FiscalStatus.AUTHORIZED),
            counter(second, FiscalStatus.ACCEPTED),
            counter(second, CLOSED),
        )
    )
    rig.clock.advance(timedelta(minutes=5))
    lifecycle = BatchLifecycle(rig.store, rig.objects, rig.clock)
    assert lifecycle.reconcile(key, SCOPE.environment)
    header = rig.store.get_strong(key)
    assert header and "closedAt" not in header.attributes
    path = f"/v1/batches/{batch}"
    assert json.loads(rig.get(path).body)["countsAreFinal"] is False
    rig.store.transact((counter(second, FiscalStatus.ACCEPTED, -1),))
    assert json.loads(rig.get(path).body)["countsAreFinal"] is False
