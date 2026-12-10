from gzip import compress, decompress
from hashlib import sha256

from invoicing.application.document_effects import ABSENT
from invoicing.application.document_progress import DocumentProgress
from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.invoice_xml import InvoiceXml
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut


class SignedInvoiceArchive:
    def __init__(self, store: ObjectStore, invoice_xml: InvoiceXml) -> None:
        self._store = store
        self._xml = invoice_xml

    def read(self, document: DocumentProgress, access_key: str) -> StatePut | None:
        original = self._store.get(_path(document, access_key))
        if original is None:
            return None
        signed = decompress(original.content)
        self._xml.validate_signed(signed, access_key)
        return _evidence(document, original.reference, signed)

    def archive(self, document: DocumentProgress, access_key: str, signed: bytes) -> StatePut:
        self._xml.validate_signed(signed, access_key)
        try:
            reference = self._store.put_if_absent(
                _path(document, access_key), compress(signed, mtime=0)
            )
        except PreconditionFailed:
            existing = self.read(document, access_key)
            if existing is None:
                raise
            return existing
        return _evidence(document, reference, signed)


def _path(document: DocumentProgress, access_key: str) -> str:
    return (
        f"signed/{document.target.environment}/{document.target.issuer_id}/"
        f"{access_key}/rev-{document.revision}.xml.gz"
    )


def _evidence(document: DocumentProgress, reference: ObjectRef, signed: bytes) -> StatePut:
    revision_key = StateKey(f"DOC#{document.identifier}", f"REV#{document.revision}")
    return StatePut(
        StateItem(
            revision_key,
            {
                "signedKey": reference.key,
                "signedVersionId": reference.version_id,
                "signedSha256": sha256(signed).hexdigest(),
            },
        ),
        (ABSENT,),
    )
