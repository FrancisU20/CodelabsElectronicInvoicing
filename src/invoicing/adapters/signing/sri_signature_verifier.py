from base64 import b64decode
from binascii import Error as Base64Error
from dataclasses import replace
from datetime import datetime

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from lxml import etree
from signxml.algorithms import CanonicalizationMethod, SignatureConstructionMethod
from signxml.exceptions import SignXMLException
from signxml.verifier import SignatureConfiguration, XMLVerifier

from invoicing.adapters.signing.sri_profile_signer import DS, SRI_ALGORITHMS, XADES
from invoicing.adapters.signing.xml_parser import parse_invoice
from invoicing.application.signing.signing_error import SigningError
from invoicing.application.signing.signing_error_code import SigningErrorCode

SIGNATURE_REFERENCES = 3
SIGNED_PROPERTIES_TYPE = "http://uri.etsi.org/01903#SignedProperties"
VERIFIER_CONFIG = SignatureConfiguration(
    location="./",
    expect_references=SIGNATURE_REFERENCES,
    signature_methods=frozenset({SRI_ALGORITHMS[0]}),
    digest_algorithms=frozenset({SRI_ALGORITHMS[1]}),
)


def verify_signature(
    content: bytes, certificate: x509.Certificate | None = None, *, original: bytes | None = None
) -> None:
    try:
        root = parse_invoice(content)
        pinned = certificate or _embedded_certificate(root)
        signed_at = _verify_profile(root, pinned)
        config = replace(VERIFIER_CONFIG, verification_time=signed_at)
        verified = XMLVerifier().verify(content, x509_cert=pinned, expect_config=config)
        if original is not None:
            if certificate is None or _embedded_certificate(root) != certificate:
                raise ValueError("Unregistered signing identity")
            if not isinstance(verified, list) or len(root.findall(f".//{DS}Signature")) != 1:
                raise ValueError("Ambiguous signed document")
            expected = etree.tostring(parse_invoice(original), method="c14n", with_comments=False)
            signature = _element(root, f"{DS}Signature")
            if (
                signature.tail
                or len(signature.findall(f"{DS}KeyInfo/{DS}X509Data/{DS}X509Certificate")) != 1
            ):
                raise ValueError("Ambiguous signature content")
            root.remove(signature)
            if etree.tostring(root, method="c14n", with_comments=False) != expected:
                raise ValueError("Unexpected fiscal content")
            if sum(entry.signed_data == expected for entry in verified) != 1:
                raise ValueError("Signed document differs from request")
    except (ValueError, SignXMLException, etree.LxmlError, Base64Error):
        raise SigningError(SigningErrorCode.INVALID_INVOICE) from None


def _embedded_certificate(root: etree._Element) -> x509.Certificate:
    encoded = root.findtext(f"{DS}Signature/{DS}KeyInfo/{DS}X509Data/{DS}X509Certificate")
    if encoded is None:
        raise ValueError("Signed invoice has no certificate")
    return x509.load_der_x509_certificate(b64decode("".join(encoded.split()), validate=True))


def _verify_profile(root: etree._Element, certificate: x509.Certificate) -> datetime:
    signature = _element(root, f"{DS}Signature")
    info = _element(signature, f"{DS}SignedInfo")
    transform = _element(info, f"{DS}CanonicalizationMethod")
    if transform.get("Algorithm") != CanonicalizationMethod.CANONICAL_XML_1_0.value:
        raise ValueError("Unexpected signature canonicalization")
    qualifying = _element(signature, f"{DS}Object/{XADES}QualifyingProperties")
    if qualifying.get("Target") != _uri(signature, "Id"):
        raise ValueError("XAdES properties do not identify the signature")
    properties = _element(qualifying, f"{XADES}SignedProperties")
    keys = _element(signature, f"{DS}KeyInfo")
    references = info.findall(f"{DS}Reference")
    _verify_references(references, _uri(root, "id"), _uri(properties, "Id"), _uri(keys, "Id"))
    _verify_certificate_digest(properties, certificate)
    signing_time = datetime.fromisoformat(
        _element(properties, f"{XADES}SignedSignatureProperties").findtext(
            f"{XADES}SigningTime", default=""
        )
    )
    if signing_time.utcoffset() is None:
        raise ValueError("Signing time requires an explicit offset")
    return signing_time


def _verify_references(
    references: list[etree._Element], document: str, properties: str, keys: str
) -> None:
    by_uri = {ref.get("URI"): ref for ref in references}
    expected = {document, properties, keys}
    if len(expected) != SIGNATURE_REFERENCES or set(by_uri) != expected:
        raise ValueError("Unexpected signature references")
    if by_uri[properties].get("Type") != SIGNED_PROPERTIES_TYPE:
        raise ValueError("Missing signed XAdES properties reference")
    transforms = by_uri[document].findall(f"{DS}Transforms/{DS}Transform")
    if not any(
        entry.get("Algorithm") == SignatureConstructionMethod.enveloped.value
        for entry in transforms
    ):
        raise ValueError("Missing enveloped document reference")


def _verify_certificate_digest(properties: etree._Element, certificate: x509.Certificate) -> None:
    signed = _element(properties, f"{XADES}SignedSignatureProperties")
    digest = _element(signed, f"{XADES}SigningCertificate/{XADES}Cert/{XADES}CertDigest")
    algorithm = _element(digest, f"{DS}DigestMethod")
    value = digest.findtext(f"{DS}DigestValue")
    if algorithm.get("Algorithm") != SRI_ALGORITHMS[1].value or value is None:
        raise ValueError("Unexpected XAdES certificate digest")
    if b64decode(value, validate=True) != certificate.fingerprint(hashes.SHA1()):
        raise ValueError("XAdES certificate digest mismatch")


def _element(parent: etree._Element, path: str) -> etree._Element:
    found = parent.find(path)
    if found is None:
        raise ValueError("Incomplete signature")
    return found


def _uri(element: etree._Element, name: str) -> str:
    identifier = element.get(name)
    if not identifier:
        raise ValueError("Missing signature reference identifier")
    return f"#{identifier}"
