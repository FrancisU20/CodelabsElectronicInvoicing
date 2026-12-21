from dataclasses import replace
from itertools import groupby
from json import loads
from operator import attrgetter

from invoicing.application.authorization.archived_authorization import ArchivedAuthorization
from invoicing.application.authorization.authorization_archive import AuthorizationArchive
from invoicing.application.authorization.authorization_state import AuthorizationState
from invoicing.application.dispatch.attempt_journal import AttemptJournal
from invoicing.application.dispatch.dispatch_attempt import DispatchAttempt
from invoicing.application.dispatch.dispatch_permit import DispatchPermit
from invoicing.application.dispatch.fiscal_rejection import rejection_fields
from invoicing.application.restore.admission_discovery import PAGE_SIZE
from invoicing.application.restore.erp_entry import ErpEntry
from invoicing.application.restore.object_pages import object_pages
from invoicing.application.restore.verified_dispatch import VerifiedDispatch
from invoicing.application.series.series_claims import CLAIMED, SeriesClaims
from invoicing.application.series.series_document import SeriesDocument
from invoicing.application.series.series_identity import SeriesIdentity
from invoicing.application.signing.sign_invoice import validate_access_key
from invoicing.application.signing.signed_invoice_archive import SignedInvoiceArchive
from invoicing.application.signing.signed_revision import SignedRevision
from invoicing.domain.access_key import AccessKey
from invoicing.domain.dispatch.dispatch_lane import DispatchLane, lane_for
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.objects.listing_view import ListingView
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.services.authorization_reply_classifier import AuthorizationReplyClassifier
from invoicing.ports.services.invoice_xml import InvoiceXml
from invoicing.ports.services.reception_status import ReceptionStatus
from invoicing.ports.services.sri_authorizer import SriAuthorizer
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_value import StateValue

REQUEST = ".request.json"
RESULT = ".result.json"


class SeriesEvidence:
    def __init__(
        self,
        objects: ObjectStore,
        xml: InvoiceXml,
        authorizer: SriAuthorizer,
        classifier: AuthorizationReplyClassifier,
    ) -> None:
        self._objects = objects
        self._signed = SignedInvoiceArchive(objects, xml)
        self._journal = AttemptJournal(objects)
        self._authorizer = authorizer
        self._classifier = classifier

    def require_cut(self, series: SeriesIdentity, last: int) -> None:
        prefix = series.claim(1).rsplit("/", 1)[0] + "/"
        if any(
            int(key.removeprefix(prefix)) > last
            for page in object_pages(self._objects, prefix, PAGE_SIZE, ListingView.MODIFIED)
            for key in page.modified
        ):
            raise ValueError("ERP cut precedes a fiscal claim")

    def verify(
        self, document: SeriesDocument, entry: ErpEntry, header: StateItem
    ) -> tuple[VerifiedDispatch, ...]:
        claim = SeriesClaims(self._objects).read(document.series.claim(document.sequential))
        if (
            not claim
            or claim.get("outcome") != CLAIMED
            or claim.get("documentId") != entry.progress.identifier
        ):
            raise ValueError("Missing or incompatible claim")
        validate_access_key(entry.access_key, document)
        if (
            document.automatic
            and claim.get("numericCode") != AccessKey.decode(entry.access_key).numeric_code
        ):
            raise ValueError("Automatic claim does not match access key")
        if entry.sent_revision < 1 or not (
            entry.pending or entry.sent_revision == entry.progress.revision
        ):
            raise ValueError("Inconsistent ERP revision")
        if entry.pending and self._signed.read(entry.progress, entry.access_key):
            raise ValueError("Pending correction already signed")
        attempts = self._attempts(document, entry.access_key)
        revisions = groupby(attempts, key=attrgetter("document.progress.revision"))
        latest = tuple(self._completed(tuple(group)) for _, group in revisions)
        if tuple(trial.document.progress.revision for trial in latest) != tuple(
            range(1, entry.sent_revision + 1)
        ):
            raise ValueError("Incomplete dispatch history")
        reply = self._authorizer.authorize(document.series.environment, entry.access_key)
        if not reply:
            raise ValueError("Missing fiscal reconciliation")
        return tuple(self._verified(trial, header, reply) for trial in latest)

    def _attempts(self, document: SeriesDocument, access_key: str) -> list[DispatchAttempt]:
        target = document.progress.target
        prefix = f"attempts/{target.environment}/{target.issuer_id}/{access_key}/"
        keys = {
            ref.key
            for page in object_pages(self._objects, prefix, PAGE_SIZE)
            for ref in page.objects
        }
        requests = {key for key in keys if key.endswith(REQUEST)}
        if keys != requests | {key.removesuffix(REQUEST) + RESULT for key in requests}:
            raise ValueError("Incomplete attempt pair")
        attempts = sorted(
            (self._read(document, access_key, key) for key in requests),
            key=attrgetter("turn_version"),
        )
        if len({trial.turn_version for trial in attempts}) != len(attempts):
            raise ValueError("Duplicate dispatch turn")
        return attempts

    def _read(self, document: SeriesDocument, access_key: str, key: str) -> DispatchAttempt:
        stored = self._objects.get(key)
        if stored is None:
            raise ValueError("Missing recorded dispatch")
        match loads(stored.content):
            case {
                "revision": int(revision),
                "turnVersion": int(version),
                "attemptId": str(identifier),
            } if type(revision) is int and type(version) is int and revision > 0 and version > 0:
                progress = replace(document.progress, revision=revision)
                archived = self._signed.read(progress, access_key)
                if not archived:
                    raise ValueError("Missing signature")
                signed = SignedRevision.read(archived.state_item)
                lane = lane_for(progress.identifier, DispatchLane.INTERACTIVE)
                permit = DispatchPermit(progress, identifier, lane)
                attempt = DispatchAttempt(
                    replace(document, progress=progress),
                    permit,
                    access_key,
                    signed.key,
                    signed.version,
                    signed.digest,
                    version,
                )
                if key != attempt.journal_prefix + REQUEST:
                    raise ValueError("Incorrect attempt location")
                self._journal.verify_request(attempt)
                return attempt
        raise ValueError("Malformed dispatch request")

    def _completed(self, attempts: tuple[DispatchAttempt, ...]) -> DispatchAttempt:
        if any(
            not (receipt := self._journal.result(trial))
            or receipt.outcome != ReceptionStatus.PRE_SEND_FAILURE
            for trial in attempts[:-1]
        ):
            raise ValueError("Unresolved or repeated transmission")
        return attempts[-1]

    def _verified(
        self, trial: DispatchAttempt, header: StateItem, reply: bytes
    ) -> VerifiedDispatch:
        received = self._journal.result(trial)
        if not received or (
            received.fiscal_status == FiscalStatus.RECONCILING and not received.key_processing
        ):
            raise ValueError("Unresolved fiscal attempt")
        signed = self._journal.signed_bytes(trial)
        revision = _signed_record(trial)
        observed = self._classifier.classify(
            trial.document.series.environment, trial.access_key, signed, reply
        )
        if observed.unclassified or received.outcome == ReceptionStatus.PRE_SEND_FAILURE:
            raise ValueError("Unverified fiscal reply")
        fields: dict[str, StateValue] = {"fiscalStatus": received.fiscal_status}
        if received.returned:
            if observed.status is not None:
                raise ValueError("Receipt contradicts fiscal reply")
            fields.update(
                rejection_fields(
                    received.fiscal_status, header, received.rejection_codes, received.recorded_at
                )
            )
        else:
            archived = self._authorization(header, trial, signed)
            if archived.status != observed.status or archived.number != observed.number:
                raise ValueError("Unconfirmed fiscal authorization")
            fields.update(archived.fields())
            fields["fiscalStatus"] = archived.status
        return VerifiedDispatch(trial, received, revision, fields)

    def _authorization(
        self, header: StateItem, trial: DispatchAttempt, signed: bytes
    ) -> ArchivedAuthorization:
        revision = SignedRevision(trial.signed_key, trial.signed_version, trial.signed_hash)
        state = AuthorizationState(
            header, trial.document, revision, trial.access_key, False, None, None, 0, 0
        )
        archived = AuthorizationArchive(self._objects, self._classifier).read(state, signed)
        if archived is None:
            raise ValueError("Missing archived authorization")
        return archived


def _signed_record(trial: DispatchAttempt) -> StateItem:
    progress = trial.document.progress
    key = StateKey(trial.permit.header.partition_key, f"REV#{progress.revision}")
    return StateItem(
        key,
        {
            "signedKey": trial.signed_key,
            "signedVersionId": trial.signed_version,
            "signedSha256": trial.signed_hash,
        },
    )
