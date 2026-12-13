from dataclasses import replace
from gzip import decompress
from hashlib import sha256

from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.delivery.delivery_notice import DeliveryNotice
from invoicing.application.delivery.ride_generator import RideGenerator
from invoicing.application.delivery.ride_request import RideRequest
from invoicing.application.delivery.ride_selection_missing import RideSelectionMissing
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.series.series_identity import SeriesIdentity
from invoicing.application.signing.signed_revision import SignedRevision
from invoicing.application.templates.template_catalog import TemplateCatalog
from invoicing.application.templates.template_channel import TemplateChannel
from invoicing.application.templates.template_scope import TemplateScope
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.invoice.delivery_recipient import delivery_recipient
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_store import StateStore


class DeliverySource:
    def __init__(
        self,
        store: StateStore,
        objects: ObjectStore,
        admission: AdmissionJournal,
        ride: RideGenerator,
        templates: TemplateCatalog | None = None,
    ) -> None:
        self._store = store
        self._objects = objects
        self._admission = admission
        self._ride = ride
        self._templates = templates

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
        if authorized and header.attributes.get("fiscalStatus") != FiscalStatus.AUTHORIZED:
            return None
        return self._render(
            progress, request_id, intent_id, header, self._signed(progress), recipient
        )

    def signed_content(self, progress: DocumentProgress) -> bytes:
        return self._signed(progress).content(self._objects)

    def _signed(self, progress: DocumentProgress) -> SignedRevision:
        header = document_header_key(progress.identifier)
        revision = self._store.get_strong(
            StateKey(header.partition_key, f"REV#{progress.revision}")
        )
        if revision is None:
            raise ValueError("Missing fiscal revision for delivery")
        return SignedRevision.read(revision)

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
        timestamp = header.attributes.get("sriAuthorizedAt")
        fiscal = (
            self._authorization_ref(header) if authorized else ObjectRef(signed.key, signed.version)
        )
        series = header.attributes.get("seriesKey")
        family = (
            DocumentFamily(SeriesIdentity.read(series).document_type)
            if isinstance(series, str)
            else DocumentFamily.INVOICE
        )
        ride = self._generate_ride(
            RideRequest(
                progress,
                signed,
                authorized,
                number if authorized and isinstance(number, str) else None,
                timestamp if authorized and isinstance(timestamp, str) else None,
            ),
            family,
        )
        return DeliveryNotice(
            progress, request_id, intent_id, recipient, (fiscal, ride), authorized, family=family
        )

    def _generate_ride(
        self, request: RideRequest, family: DocumentFamily = DocumentFamily.INVOICE
    ) -> ObjectRef:
        if self._templates is None or family is DocumentFamily.CREDIT_NOTE:
            return self._ride.generate(request)
        try:
            return self._ride.generate(replace(request, recover_only=True))
        except RideSelectionMissing:
            target = request.progress.target
            scope = TemplateScope(target.environment, target.issuer_id)
            evidence = self._templates.evidence(scope, TemplateChannel.RIDE)
            return self._ride.generate(replace(request, template=evidence))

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
