from datetime import timedelta

from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.delivery.delivery_operation import DeliveryOperation
from invoicing.application.document_effects import append_feed, enqueue_turn
from invoicing.application.due_index import epoch_ms
from invoicing.application.outbox.outbox_effect import OutboxEffect
from invoicing.application.series.series_document import SeriesDocument
from invoicing.application.series.series_updates import update_document
from invoicing.application.signing.custody_policy import CustodyPolicy
from invoicing.application.signing.custody_records import REQUEST
from invoicing.application.signing.issuer_profile import load_issuer_profile, read_invoice_issuer
from invoicing.application.signing.signed_invoice_archive import SignedInvoiceArchive
from invoicing.application.signing.signing_error import SigningError
from invoicing.application.signing.signing_error_code import SigningErrorCode
from invoicing.application.signing.signing_exchange import SigningExchange
from invoicing.domain.access_key import AccessKey
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.transition import Transition
from invoicing.domain.states.transition_cause import TransitionCause
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.fault_injector import FaultInjector, FaultPoint
from invoicing.ports.services.invoice_xml import InvoiceXml
from invoicing.ports.services.signing_request import SigningRequest
from invoicing.ports.services.xml_signer import XmlSigner
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateStore

AFTER_INVOICE_XML = FaultPoint("invoice.after_xml")
SIGNING_RETRY = timedelta(minutes=1)
SIGNING_BLOCKED_METRIC = "SigningBlocked"


class SignInvoice:
    def __init__(
        self,
        state: StateStore,
        journal: AdmissionJournal,
        invoice_xml: InvoiceXml,
        signer: XmlSigner,
        *,
        archive: SignedInvoiceArchive,
        clock: Clock,
        observer: TransitionObserver,
        faults: FaultInjector,
        exchange: SigningExchange | None = None,
    ) -> None:
        self._state = state
        self._journal = journal
        self._xml = invoice_xml
        self._signer = signer
        self._archive = archive
        self._clock = clock
        self._observer = observer
        self._faults = faults
        self._exchange = exchange

    def prepare(self, document: SeriesDocument) -> OutboxEffect:
        try:
            next_status = FiscalStatus.apply(
                Transition(
                    document.status,
                    FiscalStatus.SIGNED,
                    TransitionCause.CORRECTABLE_NEXT_REVISION
                    if document.granted_signing
                    else TransitionCause.STANDARD,
                ),
                self._observer,
            )
            evidence = self._signed_revision(document)
            if isinstance(evidence, OutboxEffect):
                return evidence
        except SigningError as error:
            self._observer.increment(SIGNING_BLOCKED_METRIC)
            patch = update_document(document, StateChanges(assign={"errorCode": error.code}))
            return OutboxEffect((patch,), epoch_ms(self._clock.now() + SIGNING_RETRY))
        delivery = (
            ()
            if document.granted_signing
            else (
                enqueue_turn(
                    document.progress, self._clock.now(), operation=DeliveryOperation.INITIAL
                ),
            )
        )
        return OutboxEffect(
            (
                update_document(
                    document,
                    StateChanges(
                        assign={"fiscalStatus": next_status},
                        remove=frozenset({"errorCode", "grantedSigningRevision", REQUEST}),
                    ),
                ),
                evidence,
                enqueue_turn(document.progress, self._clock.now()),
                *delivery,
                *append_feed(self._state, document.progress, next_status, self._clock.now()),
            )
        )

    def _signed_revision(self, document: SeriesDocument) -> StatePut | OutboxEffect:
        progress = document.progress
        header = self._state.get_strong(document_header_key(progress.identifier))
        if header is None or SeriesDocument.read(header, progress) != document:
            raise SigningError(SigningErrorCode.SIGNING_SCOPE_MISMATCH)
        access_key = header.attributes.get("accessKey")
        admission_key = header.attributes.get("admissionKey")
        if not isinstance(access_key, str) or not isinstance(admission_key, str):
            raise SigningError(SigningErrorCode.ACCESS_KEY_MISSING)
        validate_access_key(access_key, document)
        previous = self._archive.read(progress, access_key)
        if previous is not None:
            return previous
        try:
            policy = CustodyPolicy.read(header.attributes)
        except ValueError:
            raise SigningError(SigningErrorCode.SIGNING_SCOPE_MISMATCH) from None
        if not policy.managed and REQUEST in header.attributes:
            return self._external(document, header, b"", access_key)
        issuer = read_invoice_issuer(load_issuer_profile(self._state, progress.target))
        payload = self._journal.payload(
            progress.target, admission_key, progress.identifier, header=header
        )
        xml = self._xml.render(issuer, access_key, payload)
        self._faults.hit(AFTER_INVOICE_XML)
        if not policy.managed:
            return self._external(document, header, xml, access_key)
        request = SigningRequest(
            progress.identifier,
            progress.target.issuer_id,
            progress.target.environment,
            xml,
            revision=progress.revision,
        )
        return self._archive.archive(progress, access_key, self._signer.sign(request))

    def _external(
        self, document: SeriesDocument, header: StateItem, xml: bytes, access_key: str
    ) -> StatePut | OutboxEffect:
        if self._exchange is None:
            raise SigningError(SigningErrorCode.SIGNER_UNAVAILABLE)
        signed = self._exchange.prepare(document.progress, header, xml)
        if isinstance(signed, OutboxEffect):
            return signed
        return self._archive.archive(document.progress, access_key, signed)


def validate_access_key(value: str, document: SeriesDocument) -> None:
    try:
        key = AccessKey.decode(value)
    except ValueError:
        raise SigningError(SigningErrorCode.INVALID_INVOICE) from None
    series = document.series
    if (
        key.fiscal_environment != series.environment.sri_code
        or key.issuer_tax_id != series.ruc
        or key.document_type != series.document_type
        or key.establishment != series.establishment
        or key.emission_point != series.point
        or int(key.sequential) != document.sequential
        or key.issue_date != document.issue_date
    ):
        raise SigningError(SigningErrorCode.SIGNING_SCOPE_MISMATCH)
