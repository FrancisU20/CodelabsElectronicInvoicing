from datetime import UTC, datetime
from hashlib import sha256
from json import dumps, loads
from os import environ
from zoneinfo import ZoneInfo

import pytest

from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.admission.admission_records import batch_header_key
from invoicing.application.admission.admission_service import AFTER_COMMIT, AdmissionService
from invoicing.application.admission.admission_state import ADMISSION_TIMEOUT
from invoicing.application.admission.batch_request import BATCH_OPERATION
from invoicing.application.admission.batch_uploads import BatchUploads, staging_key
from invoicing.application.admission.decision_outcome import DecisionOutcome
from invoicing.application.due_index import due_shard
from invoicing.composition.reconcile import COMMITTED_ALERT
from invoicing.composition.reconcile_cursor import ReconcileCursor
from invoicing.domain.batch_row import row_document_id
from invoicing.domain.hashing.admission_key import AdmissionKey
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_range import StateRange
from tests.acceptance.test_sign_invoice import PAYLOAD
from tests.fakes.memory_clock import MemoryClock
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.memory_upload_url_signer import MemoryUploadUrlSigner
from tests.fakes.recording_transition_observer import RecordingTransitionObserver
from tests.integration.dev_batch import DevBatch, simulate_batch_role


def _prepare(dev: DevBatch, transport: str, offset: int, manifest: bool) -> None:
    now = datetime.now(UTC)
    clock = MemoryClock(now - ADMISSION_TIMEOUT if offset >= 2 else now)
    sequence = int(environ["INVOICING_DEV_BATCH_FIRST"]) + offset
    row: dict[str, JsonValue] = {
        **PAYLOAD,
        "externalId": transport,
        "estab": environ["INVOICING_DEV_BATCH_ESTAB"],
        "secuencial": f"{sequence:09d}",
        "fechaEmision": now.astimezone(ZoneInfo("America/Guayaquil")).strftime("%d/%m/%Y"),
    }
    payload = {"batchExternalId": transport, "documentType": "01"}
    if manifest:
        upload, _ = BatchUploads(MemoryUploadUrlSigner(), clock).issue(dev.scope, clock.now())
        source = dev.objects.put_if_absent(staging_key(dev.scope, upload), dumps(row).encode())
        payload.update(uploadId=upload, versionId=source.version_id)
    service = AdmissionService(
        dev.objects,
        dev.store,
        clock,
        MemoryFaultInjector(frozenset({AFTER_COMMIT})),
        observer=RecordingTransitionObserver(),
    )
    with pytest.raises(InjectedFault):
        service.admit_batch(
            dev.scope, transport, loads(dumps(payload if manifest else {**payload, "rows": [row]}))
        )


def _activate(dev: DevBatch, component: str, owner: str) -> None:
    shard = int(due_shard(dev.scope.environment, owner).split("#")[-1])
    event = ReconcileCursor(shard).event() if component == "reconciler" else {"admissionKey": owner}
    invocation = dev.session.client("lambda").invoke(
        FunctionName=f"invoicing-dev-{component}", Payload=dumps(event).encode()
    )
    assert invocation["StatusCode"] == 200 and "FunctionError" not in invocation
    outcome = loads(invocation["Payload"].read())
    if component == "admission-activator":
        assert outcome.get("activated") is True


def _verify(dev: DevBatch, component: str, identifier: str) -> None:
    key = batch_header_key(identifier)
    row = dev.store.get_strong(StateKey(key.partition_key, "ITEM#00001"))
    assert row and row.attributes["documentId"] == row_document_id(identifier, 1)
    header = dev.store.get_strong(key)
    assert header and header.attributes["importedThrough"] == 1
    (intent,) = dev.store.query_strong(
        StateRange(key.partition_key, "INTENT#", "INTENT#~"), limit=2
    ).items
    assert intent.attributes["operation"] == "IMPORT" and intent.attributes["state"] == "DONE"
    logs = dev.session.client("logs").get_paginator("filter_log_events")

    def check(worker: str) -> None:
        pages = logs.paginate(
            logGroupName=f"/aws/lambda/invoicing-dev-{worker}",
            startTime=int(dev.started.timestamp() * 1000),
        )
        messages = [event["message"] for page in pages for event in page["events"]]
        assert any(message.startswith("START") for message in messages)
        if any("AccessDenied" in message for message in messages):
            pytest.fail("AccessDenied in the recovery window")

    tuple(map(check, (component, "batch-importer")))
    print(
        f"{component} batch={sha256(identifier.encode()).hexdigest()[:12]} ITEM#00001 checkpoint=1"
    )


@pytest.mark.arch("§4.1 §7.1 §17 P-02(b)")
@pytest.mark.integration
@pytest.mark.parametrize("component", ["admission-activator", "reconciler"])
@pytest.mark.parametrize("manifest", [False, True], ids=["inline", "manifest"])
def test_dev_recovers_committed_batch_without_client_retry(component: str, manifest: bool) -> None:
    dev = DevBatch.open("P02")
    offset = 2 * int(component == "reconciler") + int(manifest)
    transport = f"p02-{dev.run}-{offset}"
    scope = dev.scope
    owner = AdmissionKey(
        scope.environment, scope.issuer_id, scope.client_id, BATCH_OPERATION, transport
    ).encode()
    phase = environ["INVOICING_DEV_BATCH_PHASE"]
    if phase == "prepare":
        started = datetime.now(UTC)
        _prepare(dev, transport, offset, manifest)
        _activate(dev, component, owner)
        if component == "admission-activator":
            assert datetime.now(UTC) - started < COMMITTED_ALERT
        return
    decision = AdmissionJournal(dev.objects).decision(scope.target, owner)
    assert decision and decision.outcome == DecisionOutcome.COMMITTED and decision.document_id
    assert phase == "verify"
    _verify(dev, component, decision.document_id)


@pytest.mark.integration
@pytest.mark.arch("§4.1 §7.1 §17 P-02(b)")
def test_dev_batch_roles_can_write_the_import_intent() -> None:
    dev = DevBatch.open("P02")
    tuple(
        map(
            lambda component: simulate_batch_role(dev.session, component, dev.run),
            ("api", "admission-activator", "reconciler"),
        )
    )
