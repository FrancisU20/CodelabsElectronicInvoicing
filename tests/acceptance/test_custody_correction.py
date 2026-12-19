import json
from dataclasses import replace
from hashlib import sha256

import pytest

from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.document_effects import INVOICE_OPERATION
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.signing.custody_policy import CustodyPolicy
from invoicing.application.signing.custody_records import REQUEST
from invoicing.handlers.http_request import HttpRequest
from invoicing.ports.services.reception_status import ReceptionStatus
from invoicing.ports.services.sri_reception import SriReception
from invoicing.ports.state.state_changes import StateChanges
from tests.acceptance.test_custody import CLIENT, CustodyRig
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_sign_invoice import PAYLOAD
from tests.fakes.soap_receiver import reception_sequence


def _process(custody: CustodyRig, document: str, revision: int) -> None:
    series = custody.series
    pending = next(
        key
        for key in series.intents(document)
        if series.attributes(key)["state"] == "PENDING"
        and series.attributes(key)["operation"] == INVOICE_OPERATION
    )
    assert series.outbox.publish_pending(pending, SCOPE.environment)
    assert (
        series.worker.process(pending, SCOPE.environment, revision) == OutboxEffectOutcome.APPLIED
    )


@pytest.mark.arch("§7.2 §7.3 §9")
def test_correction_freezes_new_revision_without_repeating_original_reception() -> None:
    custody = CustodyRig()
    receiver = reception_sequence(custody.rig, SriReception(ReceptionStatus.RETURNED, ("35",)))
    custody.rig.patch_profile(StateChanges(assign={"correctionEnabled": True}))
    document, identifier = custody.request()
    access_key = custody.rig.access_key(document)
    signed = custody.sign(identifier)
    digest = sha256(signed).hexdigest()
    custody.connector.complete(identifier, signed, digest)
    _process(custody, document, 1)
    _process(custody, document, 1)
    scope = replace(SCOPE, custody=CustodyPolicy(CLIENT, 2), enforce_profile=True)
    body = {"correctionId": "fix", "baseRevision": 1, "document": PAYLOAD}
    request = HttpRequest(
        "POST",
        f"/v1/documents/{document}/corrections",
        {"Idempotency-Key": "correction"},
        json.dumps(body),
    )
    assert custody.series.invoice.correct(scope, document, request).status_code == 202
    _process(custody, document, 2)
    _process(custody, document, 2)
    revised = str(custody.series.attributes(document_header_key(document))[REQUEST])
    assert revised != identifier and custody.rig.access_key(document) == access_key
    custody.connector.complete(identifier, signed, digest)
    assert receiver.receive.call_count == 1 and custody.connector.download(revised)
