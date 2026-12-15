import json

from invoicing.application.admission.batch_uploads import BatchUploads, staging_key
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.services.fault_injector import FaultPoint
from tests.acceptance.test_invoice_admission import SCOPE, _client
from tests.fakes.batch_rig import BATCH_BODY, BatchRig
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.memory_object_store import MemoryObjectStore
from tests.fakes.memory_upload_url_signer import MemoryUploadUrlSigner

LINES = "\r\n".join(map(json.dumps, json.loads(BATCH_BODY)["rows"])).encode() + b"\n"


class ManifestRig(BatchRig):
    def __init__(
        self,
        content: bytes = LINES,
        *,
        fault: FaultPoint | None = None,
        objects: MemoryObjectStore | None = None,
    ) -> None:
        super().__init__(objects)
        faults = MemoryFaultInjector(frozenset({fault}) if fault else frozenset())
        self.handler = _client(self.objects, self.store, faults, self.clock)
        uploads = BatchUploads(MemoryUploadUrlSigner(), self.clock)
        upload, _ = uploads.issue(SCOPE, self.clock.now())
        self.source = self.objects.put_if_absent(staging_key(SCOPE, upload), content)
        self.body = json.dumps(
            {
                "batchExternalId": self.request.external_id,
                "documentType": self.request.family,
                "uploadId": upload,
                "versionId": self.source.version_id,
            }
        )

    def anchor(self) -> dict[str, JsonValue]:
        key = self.request.admission_key
        anchor = self.journal.anchor(SCOPE.target, key)
        assert anchor is not None
        return self.journal.payload(SCOPE.target, key, anchor.document_id)
