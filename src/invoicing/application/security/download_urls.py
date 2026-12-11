import logging
from datetime import datetime
from math import floor

from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.delivery.ride_artifact import ride_key, valid_ride_digest
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.security.access_error import AccessError
from invoicing.application.security.access_error_code import AccessErrorCode
from invoicing.application.security.download_variant import DownloadVariant
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.objects.download_url_signer import DownloadUrlSigner
from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_store import StateStore

LOGGER = logging.getLogger(__name__)
DOWNLOAD_SECONDS = 300
DOWNLOAD_UNAVAILABLE_METRIC = "DownloadUrlUnavailable"
RIDE_DIGEST_MISMATCH_METRIC = "RideDownloadDigestMismatch"
SIGNED_RIDE_STATES = frozenset(
    {
        FiscalStatus.SIGNED,
        FiscalStatus.SUBMITTING,
        FiscalStatus.SRI_RECEIVED,
        FiscalStatus.RECONCILING,
        FiscalStatus.AUTH_PENDING,
    }
)


class DownloadUrls:
    def __init__(
        self,
        store: StateStore,
        objects: ObjectStore,
        signer: DownloadUrlSigner,
        clock: Clock,
        *,
        observer: TransitionObserver,
    ) -> None:
        self._store = store
        self._objects = objects
        self._signer = signer
        self._clock = clock
        self._observer = observer

    def issue(self, header: StateItem, variant: DownloadVariant, checked_at: datetime) -> str:
        try:
            reference = self._reference(header, variant)
            elapsed = max(0.0, (self._clock.now() - checked_at).total_seconds())
            expires = floor(DOWNLOAD_SECONDS - elapsed)
            if expires <= 0:
                raise AccessError(AccessErrorCode.AUTHORIZATION_UNAVAILABLE)
            return self._signer.sign(reference, expires)
        except AccessError:
            raise
        except Exception as error:
            self._observer.increment(DOWNLOAD_UNAVAILABLE_METRIC)
            LOGGER.warning("download_url_unavailable", extra={"error_type": type(error).__name__})
            raise AccessError(AccessErrorCode.AUTHORIZATION_UNAVAILABLE) from None

    def _reference(self, header: StateItem, variant: DownloadVariant) -> ObjectRef:
        match header.attributes:
            case {
                "issuerId": str(issuer),
                "fiscalEnvironment": str(environment),
                "revision": int(revision),
                "fiscalStatus": str(status),
            } if environment in FiscalEnvironment and type(revision) is int and revision > 0:
                target = AdmissionTarget(issuer, FiscalEnvironment(environment))
                progress = DocumentProgress(
                    target, header.key.partition_key.removeprefix("DOC#"), revision
                )
            case _:
                raise AccessError(AccessErrorCode.ARTIFACT_NOT_AVAILABLE)
        if variant is DownloadVariant.RIDE:
            return self._ride(progress, status)
        return self._xml(header, progress, variant)

    def _xml(
        self, header: StateItem, progress: DocumentProgress, variant: DownloadVariant
    ) -> ObjectRef:
        access_key = header.attributes.get("accessKey")
        if (
            not isinstance(access_key, str)
            or not access_key.isascii()
            or not access_key.isdecimal()
        ):
            raise AccessError(AccessErrorCode.ARTIFACT_NOT_AVAILABLE)
        target = progress.target
        expected = (
            f"{variant}/{target.environment}/{target.issuer_id}/{access_key}/"
            f"rev-{progress.revision}.xml.gz"
        )
        if variant is DownloadVariant.SIGNED:
            row = self._store.get_strong(
                StateKey(header.key.partition_key, f"REV#{progress.revision}")
            )
            fields = row.attributes if row is not None else {}
        else:
            fields = header.attributes
        key, version = fields.get(f"{variant}Key"), fields.get(f"{variant}VersionId")
        if key != expected or not isinstance(version, str) or not version or version == "null":
            raise AccessError(AccessErrorCode.ARTIFACT_NOT_AVAILABLE)
        stored = self._objects.get(expected, version_id=version)
        if stored is None or stored.reference != ObjectRef(expected, version):
            raise AccessError(AccessErrorCode.ARTIFACT_NOT_AVAILABLE)
        return stored.reference

    def _ride(self, progress: DocumentProgress, status: str) -> ObjectRef:
        if status != FiscalStatus.AUTHORIZED and status not in SIGNED_RIDE_STATES:
            raise AccessError(AccessErrorCode.ARTIFACT_NOT_AVAILABLE)
        stored = self._objects.get(ride_key(progress, authorized=status == FiscalStatus.AUTHORIZED))
        if stored is None:
            raise AccessError(AccessErrorCode.ARTIFACT_NOT_AVAILABLE)
        if not valid_ride_digest(stored) or stored.reference.version_id in {"", "null"}:
            self._observer.increment(RIDE_DIGEST_MISMATCH_METRIC)
            raise AccessError(AccessErrorCode.AUTHORIZATION_UNAVAILABLE)
        return stored.reference
