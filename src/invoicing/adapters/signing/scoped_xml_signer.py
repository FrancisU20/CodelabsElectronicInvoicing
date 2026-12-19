from datetime import datetime, timedelta
from hmac import compare_digest

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from cryptography.hazmat.primitives.serialization import pkcs12
from lxml import etree
from signxml.exceptions import SignXMLException

from invoicing.adapters.signing.active_certificate import ActiveCertificate
from invoicing.adapters.signing.document_xml_profile import DocumentXmlProfile
from invoicing.adapters.signing.sri_invoice_xml import INVOICE_ID, SriInvoiceXml
from invoicing.adapters.signing.sri_profile_signer import DS, SriProfileSigner
from invoicing.adapters.signing.sri_signature_verifier import verify_signature
from invoicing.adapters.signing.xml_parser import parse_invoice
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.family_gate import environment_allows_family
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.fiscal_generation import STALE_GENERATION_WORK, generation_can_process
from invoicing.application.signing.custody_policy import CustodyPolicy
from invoicing.application.signing.issuer_profile import load_issuer_profile
from invoicing.application.signing.signing_error import SigningError
from invoicing.application.signing.signing_error_code import SigningErrorCode
from invoicing.domain.access_key import AccessKey
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.services.certificate_material_store import CertificateMaterialStore
from invoicing.ports.services.certificate_scope import CertificateScope
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.signing_request import SigningRequest
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_store import StateStore

MIN_RSA_BITS = 2048
CERTIFICATE_CACHE_SIZE = 16
CERTIFICATE_CACHE_TTL = timedelta(minutes=15)


class ScopedXmlSigner:
    def __init__(
        self,
        state: StateStore,
        certificates: CertificateMaterialStore,
        clock: Clock,
        invoice_xml: SriInvoiceXml,
        *,
        observer: TransitionObserver,
    ) -> None:
        self._state = state
        self._certificates = certificates
        self._clock = clock
        self._invoice_xml = invoice_xml
        self._observer = observer
        self._identity_cache: dict[
            tuple[CertificateScope, str], tuple[datetime, RSAPrivateKey, x509.Certificate]
        ] = {}

    def sign(self, request: SigningRequest) -> bytes:
        root, custody = self._check_document(request)
        self._invoice_xml.validate(request.unsigned_xml)
        target = AdmissionTarget(request.issuer_id, request.environment)
        selected = self._active(target, root, custody)
        key, cert = self._load_identity(selected)
        if self._active(target, root, custody) != selected:
            raise SigningError(SigningErrorCode.CERTIFICATE_NOT_ACTIVE)
        self._remember_identity(selected, key, cert)
        try:
            signed = SriProfileSigner(self._clock.now()).sign(
                root,
                key=key,
                cert=[cert],
                reference_uri=f"#{INVOICE_ID}",
                id_attribute="id",
            )
        except (SignXMLException, ValueError):
            raise SigningError(SigningErrorCode.INVALID_INVOICE) from None
        content = etree.tostring(signed, encoding="UTF-8", xml_declaration=True)
        self._invoice_xml.validate(content)
        verify_signature(content, cert, original=request.unsigned_xml)
        return content

    def _check_document(self, request: SigningRequest) -> tuple[etree._Element, CustodyPolicy]:
        target = AdmissionTarget(request.issuer_id, request.environment)
        progress = DocumentProgress(target, request.document_id, request.revision)
        header = progress.current_header(self._state)
        if header is None:
            raise SigningError(SigningErrorCode.SIGNING_SCOPE_MISMATCH)
        fields = header.attributes
        status = fields.get("fiscalStatus")
        can_sign_correction = (
            status in {FiscalStatus.RETURNED, FiscalStatus.NOT_AUTHORIZED}
            and fields.get("grantedSigningRevision") == request.revision
        )
        if status != FiscalStatus.NUMBER_CLAIMED and not can_sign_correction:
            raise SigningError(SigningErrorCode.SIGNING_SCOPE_MISMATCH)
        if not generation_can_process(self._state, target, header):
            self._observer.increment(STALE_GENERATION_WORK)
            raise SigningError(SigningErrorCode.SIGNING_SCOPE_MISMATCH)
        access_key = fields.get("accessKey")
        if not isinstance(access_key, str):
            raise SigningError(SigningErrorCode.ACCESS_KEY_MISSING)
        return _check_xml_identity(request, access_key), _managed_policy(header)

    def _active(
        self, target: AdmissionTarget, root: etree._Element, custody: CustodyPolicy
    ) -> ActiveCertificate:
        profile = load_issuer_profile(self._state, target)
        if profile is None or profile.attributes.get("ruc") != root.findtext("infoTributaria/ruc"):
            raise SigningError(SigningErrorCode.SIGNING_SCOPE_MISMATCH)
        if _managed_policy(profile) != custody:
            raise SigningError(SigningErrorCode.SIGNING_SCOPE_MISMATCH)
        return ActiveCertificate.read(profile, target)

    def _load_identity(self, selected: ActiveCertificate) -> tuple[RSAPrivateKey, x509.Certificate]:
        cache_key = (selected.scope, selected.fingerprint)
        cached = self._identity_cache.get(cache_key)
        if cached is not None and self._clock.now() < cached[0]:
            _expires_at, key, certificate = cached
        else:
            self._identity_cache.pop(cache_key, None)
            key, certificate = self._read_identity(selected)
        now = self._clock.now()
        if (
            key.key_size < MIN_RSA_BITS
            or not certificate.not_valid_before_utc <= now <= certificate.not_valid_after_utc
            or not compare_digest(
                certificate.fingerprint(hashes.SHA256()).hex(), selected.fingerprint
            )
        ):
            raise SigningError(SigningErrorCode.CERTIFICATE_NOT_ACTIVE)
        return key, certificate

    def _read_identity(self, selected: ActiveCertificate) -> tuple[RSAPrivateKey, x509.Certificate]:
        material = self._certificates.read(selected.scope)
        try:
            key, certificate, _chain = pkcs12.load_key_and_certificates(
                material.pkcs12, material.password
            )
        except ValueError:
            raise SigningError(SigningErrorCode.CERTIFICATE_NOT_ACTIVE) from None
        if not isinstance(key, RSAPrivateKey) or certificate is None:
            raise SigningError(SigningErrorCode.CERTIFICATE_NOT_ACTIVE)
        return key, certificate

    def _remember_identity(
        self, selected: ActiveCertificate, key: RSAPrivateKey, certificate: x509.Certificate
    ) -> None:
        cache_key = (selected.scope, selected.fingerprint)
        if cache_key in self._identity_cache:
            return
        if len(self._identity_cache) >= CERTIFICATE_CACHE_SIZE:
            oldest = next(iter(self._identity_cache))
            del self._identity_cache[oldest]
        self._identity_cache[cache_key] = (
            self._clock.now() + CERTIFICATE_CACHE_TTL,
            key,
            certificate,
        )


def _managed_policy(record: StateItem) -> CustodyPolicy:
    try:
        policy = CustodyPolicy.read(record.attributes)
    except ValueError:
        raise SigningError(SigningErrorCode.SIGNING_SCOPE_MISMATCH) from None
    if not policy.managed:
        raise SigningError(SigningErrorCode.SIGNING_SCOPE_MISMATCH)
    return policy


def _check_xml_identity(request: SigningRequest, access_key: str) -> etree._Element:
    try:
        key = AccessKey.decode(access_key)
        root = parse_invoice(request.unsigned_xml)
        profile = DocumentXmlProfile.identify(root)
    except (ValueError, etree.LxmlError):
        raise SigningError(SigningErrorCode.INVALID_INVOICE) from None
    if not environment_allows_family(key.document_type, request.environment):
        raise SigningError(SigningErrorCode.DOCUMENT_TYPE_NOT_ALLOWED)
    if (
        key.fiscal_environment != request.environment.sri_code
        or root.findtext("infoTributaria/ambiente") != key.fiscal_environment
        or root.findtext("infoTributaria/claveAcceso") != access_key
        or not _matches_access_key(root, key, profile)
        or root.get("id") != INVOICE_ID
        or root.find(f".//{DS}Signature") is not None
    ):
        raise SigningError(SigningErrorCode.SIGNING_SCOPE_MISMATCH)
    return root


def _matches_access_key(root: etree._Element, key: AccessKey, profile: DocumentXmlProfile) -> bool:
    expected = {
        "infoTributaria/ruc": key.issuer_tax_id,
        "infoTributaria/codDoc": key.document_type,
        "infoTributaria/tipoEmision": key.emission_type,
        "infoTributaria/estab": key.establishment,
        "infoTributaria/ptoEmi": key.emission_point,
        "infoTributaria/secuencial": key.sequential,
    }
    return profile.issue_date(root) == key.issue_date.strftime("%d/%m/%Y") and all(
        root.findtext(path) == value for path, value in expected.items()
    )
