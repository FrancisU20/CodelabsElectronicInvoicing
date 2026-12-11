from gzip import decompress
from hashlib import sha256

from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.delivery.delivery_notice import DeliveryNotice
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.signing.signed_revision import SignedRevision
from invoicing.domain.invoice.delivery_recipient import delivery_recipient
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.ride_renderer import RideRenderer
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_store import StateStore


class DeliverySource:
    def __init__(
        self,
        store: StateStore,
        objects: ObjectStore,
        admission: AdmissionJournal,
        ride: RideRenderer,
    ) -> None:
        self._store = store
        self._objects = objects
        self._admission = admission
        self._ride = ride

    def load(
        self, progress: DocumentProgress, request_id: str, intent_id: str, *, authorized: bool
    ) -> DeliveryNotice | None:
        header = self.header(progress)
        if header is None:
            return None
        admission = header.attributes.get("admissionKey")
        if not isinstance(admission, str):
            raise ValueError("Missing admission reference for delivery")
        recipient = delivery_recipient(
            self._admission.payload(progress.target, admission, progress.identifier)
        )
        if authorized and recipient is None:
            return None
        revision = self._store.get_strong(
            StateKey(header.key.partition_key, f"REV#{progress.revision}")
        )
        if revision is None:
            raise ValueError("Missing fiscal revision for delivery")
        signed = SignedRevision.read(revision)
        return self._render(progress, request_id, intent_id, header, signed, recipient)

    def header(self, progress: DocumentProgress) -> StateItem | None:
        header = self._store.get_strong(document_header_key(progress.identifier))
        if header is not None and (
            header.attributes.get("issuerId") == progress.target.issuer_id
            and header.attributes.get("fiscalEnvironment") == progress.target.environment
            and header.attributes.get("revision") == progress.revision
        ):
            return header
        return None

    def _render(
        self,
        progress: DocumentProgress,
        request_id: str,
        intent_id: str,
        header: StateItem,
        signed: SignedRevision,
        recipient: str | None,
    ) -> DeliveryNotice:
        authorized = header.attributes.get("fiscalStatus") == FiscalStatus.AUTHORIZED
        number = header.attributes.get("authorizationNumber")
        fiscal = (
            self._authorization_ref(header) if authorized else ObjectRef(signed.key, signed.version)
        )
        pdf = self._ride.render(
            signed.content(self._objects),
            authorization_number=number if authorized and isinstance(number, str) else None,
        )
        variant = "authorized" if authorized else "signed"
        target = progress.target
        key = (
            f"delivered/{target.environment}/{target.issuer_id}/{progress.identifier}/"
            f"rev-{progress.revision}.{variant}.ride.pdf"
        )
        ride = self._store_ride(key, pdf)
        return DeliveryNotice(
            progress, request_id, intent_id, recipient, (fiscal, ride), authorized
        )

    def _store_ride(self, key: str, content: bytes) -> ObjectRef:
        try:
            return self._objects.put_if_absent(
                key, content, tags={"sha256": sha256(content).hexdigest()}
            )
        except PreconditionFailed:
            stored = self._objects.get(key)
            if stored is None or stored.tags.get("sha256") != sha256(stored.content).hexdigest():
                raise
            return stored.reference

    def _authorization_ref(self, header: StateItem) -> ObjectRef:
        match header.attributes:
            case {
                "authorizedKey": str(key),
                "authorizedVersionId": str(version),
                "authorizedSha256": str(digest),
            }:
                stored = self._objects.get(key, version_id=version)
                if stored is None or sha256(decompress(stored.content)).hexdigest() != digest:
                    raise ValueError("Authorized attachment digest mismatch")
                return stored.reference
            case _:
                raise ValueError("Missing authorized evidence for delivery")
