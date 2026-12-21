import re
from datetime import datetime
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from lxml import etree
from lxml.builder import E
from signxml.exceptions import SignXMLException

from invoicing.adapters.signing.document_xml_profile import XML_PROFILES, DocumentXmlProfile
from invoicing.adapters.signing.sri_profile_signer import DS, SriProfileSigner
from invoicing.adapters.signing.sri_signature_verifier import verify_signature
from invoicing.adapters.signing.xml_parser import parse_invoice
from invoicing.application.signing.signing_error import SigningError
from invoicing.application.signing.signing_error_code import SigningErrorCode
from invoicing.domain.access_key import AccessKey
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.services.invoice_issuer import InvoiceIssuer
from invoicing.ports.services.rimpe_profile import RimpeProfile

INVOICE_ID = "comprobante"
PROVIDER_RUC_FIELD = "RUC Proveedor"
PROVIDER_RUC = re.compile(r"[0-9]{13}")
ENTREPRENEUR_LEGEND = "CONTRIBUYENTE RÉGIMEN RIMPE"
SCHEMAS = Path(__file__).parent / "schemas"


class SriInvoiceXml:
    def __init__(self) -> None:
        parser = etree.XMLParser(no_network=True, resolve_entities=False)
        self._schemas = {
            profile.root: etree.XMLSchema(etree.parse(str(SCHEMAS / profile.schema), parser))
            for profile in XML_PROFILES.values()
        }

    def render(
        self, issuer: InvoiceIssuer, access_key: str, payload: dict[str, JsonValue]
    ) -> bytes:
        if issuer.rimpe == RimpeProfile.POPULAR:
            raise SigningError(SigningErrorCode.RIMPE_PROFILE_NOT_ENABLED)
        if PROVIDER_RUC.fullmatch(issuer.provider_ruc) is None:
            raise SigningError(SigningErrorCode.INVALID_INVOICE)
        try:
            key = AccessKey.decode(access_key)
            family = DocumentFamily(key.document_type)
            profile = XML_PROFILES[family]
            if issuer.ruc != key.issuer_tax_id or payload.get("documentType", family) != family:
                raise SigningError(SigningErrorCode.SIGNING_SCOPE_MISMATCH)
            root = E(
                profile.root,
                _tax_information(issuer, key, access_key),
                *profile.body(issuer, key, payload),
                E.infoAdicional(E.campoAdicional(issuer.provider_ruc, nombre=PROVIDER_RUC_FIELD)),
                id=INVOICE_ID,
                version=profile.version,
            )
            content = etree.tostring(root, encoding="UTF-8", xml_declaration=True)
        except SigningError:
            raise
        except (ValueError, ArithmeticError):
            raise SigningError(SigningErrorCode.INVALID_INVOICE) from None
        self.validate(content)
        return content

    def sign(
        self, original: bytes, key: RSAPrivateKey, cert: x509.Certificate, instant: datetime
    ) -> bytes:
        root = parse_invoice(original)
        try:
            signed = SriProfileSigner(instant).sign(
                root,
                key=key,
                cert=[cert],
                reference_uri=f"#{INVOICE_ID}",
                id_attribute="id",
            )
        except (SignXMLException, ValueError):
            raise SigningError(SigningErrorCode.INVALID_INVOICE) from None
        content = etree.tostring(signed, encoding="UTF-8", xml_declaration=True)
        self.validate(content)
        verify_signature(content, cert, original=original)
        return content

    def validate(self, content: bytes) -> None:
        try:
            root = parse_invoice(content)
            profile = DocumentXmlProfile.identify(root)
            self._schemas[profile.root].assertValid(root)
        except (etree.LxmlError, ValueError):
            raise SigningError(SigningErrorCode.INVALID_INVOICE) from None

    def validate_signed(self, content: bytes, access_key: str) -> None:
        self.validate(content)
        root = parse_invoice(content)
        if (
            root.find(f"{DS}Signature") is None
            or root.findtext("infoTributaria/claveAcceso") != access_key
        ):
            raise SigningError(SigningErrorCode.SIGNING_SCOPE_MISMATCH)
        verify_signature(content)


def _tax_information(issuer: InvoiceIssuer, key: AccessKey, access_key: str) -> etree._Element:
    information = E.infoTributaria(
        E.ambiente(key.fiscal_environment),
        E.tipoEmision(key.emission_type),
        E.razonSocial(issuer.business_name),
        E.ruc(key.issuer_tax_id),
        E.claveAcceso(access_key),
        E.codDoc(key.document_type),
        E.estab(key.establishment),
        E.ptoEmi(key.emission_point),
        E.secuencial(key.sequential),
        E.dirMatriz(issuer.head_office),
    )
    if issuer.rimpe == RimpeProfile.ENTREPRENEUR:
        information.append(E.contribuyenteRimpe(ENTREPRENEUR_LEGEND))
    return information
