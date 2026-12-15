import json
from datetime import timedelta

import pytest

from invoicing.application.admission.admission_records import batch_header_key
from invoicing.application.admission.batch_uploads import BatchUploads, staging_key
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.ports.state.state_delete import StateDelete
from invoicing.ports.state.state_key import StateKey
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_sign_invoice import SigningTestRig
from tests.fakes.batch_operations import import_intents, post_batch
from tests.fakes.batch_rig import TRANSPORT
from tests.fakes.bulk_dispatch import FIRST, LAST, held_batch, import_batch
from tests.fakes.manifest_rig import ManifestRig
from tests.fakes.memory_upload_url_signer import MemoryUploadUrlSigner
from tests.fakes.signing_identity import generate_identity as _generate_identity
from tests.integration.acceptance_stores import AcceptanceStores


def _content(batch: ManifestRig, manifest: bool, *, changed: bool) -> str:
    last = json.loads(LAST)
    if changed:
        last["externalId"] = "different"
    envelope = json.loads(batch.body)
    if not manifest:
        return json.dumps(
            {
                "batchExternalId": envelope["batchExternalId"],
                "documentType": envelope["documentType"],
                "rows": [json.loads(FIRST), last],
            }
        )
    uploads = BatchUploads(MemoryUploadUrlSigner(), batch.clock)
    upload, _ = uploads.issue(SCOPE, batch.clock.now())
    content = f"{FIRST}\r\n{json.dumps(last)}".encode()
    pinned = batch.objects.put_if_absent(staging_key(SCOPE, upload), content)
    return json.dumps({**envelope, "uploadId": upload, "versionId": pinned.version_id})


def _check_replays(batch: ManifestRig, identifier: str, manifest: bool) -> None:
    header = batch.store.get_strong(batch_header_key(identifier))
    assert header and header.attributes["importedThrough"] == 2
    original = _content(batch, manifest, changed=False)
    changed = _content(batch, manifest, changed=True)

    def check(transport: str, conflict: str) -> None:
        replay = post_batch(batch.service(), transport, original)
        assert replay.status_code == 202 and replay.headers["Idempotent-Replay"] == "true"
        assert replay.headers["Location"] == f"/v1/batches/{identifier}"
        body = json.loads(replay.body)
        assert (
            body["id"] == identifier and body["fiscalStatus"] == header.attributes["fiscalStatus"]
        )
        rejected = post_batch(batch.service(), transport, changed)
        assert rejected.status_code == 409 and json.loads(rejected.body)["code"] == conflict

    check(TRANSPORT, "IDEMPOTENCY_KEY_REUSED")
    check("fresh", "BUSINESS_KEY_CONFLICT")
    assert batch.store.get_strong(header.key) == header


@pytest.mark.arch("§4.1 §6.2 §7.1 §7.5 §17 P-09")
@pytest.mark.parametrize("manifest", [False, True], ids=["inline", "manifest"])
def test_batch_replays_at_day_thirty_and_after_transport_expiry(manifest: bool) -> None:
    batch, intent = held_batch(manifest)
    rig = SigningTestRig(_generate_identity(), AcceptanceStores(batch.store, batch.objects))
    import_batch(batch, intent, rig)
    identifier = intent.message.resource_id
    (done,) = import_intents(batch, identifier)
    assert done.attributes["state"] == IntentStatus.DONE
    business = batch.store.get_strong(batch.request.reservation_key)
    assert business and "expiresAt" not in business.attributes
    transport = StateKey(f"IDEM#{batch.request.admission_key}", "REQUEST")
    batch.clock.advance(timedelta(days=30))
    record = batch.store.get_strong(transport)
    assert record and record.attributes["expiresAt"] == int(batch.clock.now().timestamp())
    if manifest:
        batch.objects.expire(batch.source.key)
    _check_replays(batch, identifier, manifest)
    batch.clock.advance(timedelta(days=1))
    batch.store.transact((StateDelete(transport),))
    _check_replays(batch, identifier, manifest)
    assert batch.store.get_strong(business.key) == business
    assert import_intents(batch, identifier) == (done,)
