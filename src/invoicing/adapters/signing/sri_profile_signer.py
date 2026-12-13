from base64 import b64encode
from datetime import datetime

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from lxml import etree
from signxml.algorithms import CanonicalizationMethod, DigestAlgorithm, SignatureMethod
from signxml.exceptions import InvalidInput
from signxml.util import SigningSettings
from signxml.xades.xades import XAdESSigner

DS = "{http://www.w3.org/2000/09/xmldsig#}"
XADES = "{http://uri.etsi.org/01903/v1.3.2#}"

SRI_ALGORITHMS = (SignatureMethod.RSA_SHA1, DigestAlgorithm.SHA1)


class SriProfileSigner(XAdESSigner):
    def __init__(self, signed_at: datetime) -> None:
        self._signed_at = signed_at
        super().__init__(
            signature_algorithm=SRI_ALGORITHMS[0],
            digest_algorithm=SRI_ALGORITHMS[1],
            c14n_algorithm=CanonicalizationMethod.CANONICAL_XML_1_0,
        )

    def check_deprecated_methods(self) -> None:
        if (self.sign_alg, self.digest_alg) != SRI_ALGORITHMS:
            raise InvalidInput("The SRI profile only allows RSA-SHA1 with SHA-1 digests")

    def add_signing_time(
        self,
        signed_signature_properties: etree._Element,
        sig_root: etree._Element,
        signing_settings: SigningSettings,
    ) -> None:
        etree.SubElement(
            signed_signature_properties, f"{XADES}SigningTime"
        ).text = self._signed_at.isoformat(timespec="seconds")

    def add_signing_certificate(
        self,
        signed_signature_properties: etree._Element,
        sig_root: etree._Element,
        signing_settings: SigningSettings,
    ) -> None:
        chain = signing_settings.cert_chain
        if not chain or not isinstance(chain[0], x509.Certificate):
            raise InvalidInput("The SRI profile requires an X.509 signing certificate")
        certificate = chain[0]
        signing_certificate = etree.SubElement(
            signed_signature_properties, f"{XADES}SigningCertificate"
        )
        reference = etree.SubElement(signing_certificate, f"{XADES}Cert")
        digest = etree.SubElement(reference, f"{XADES}CertDigest")
        etree.SubElement(digest, f"{DS}DigestMethod", Algorithm=self.digest_alg.value)
        certificate_digest = certificate.fingerprint(hashes.SHA1())
        etree.SubElement(digest, f"{DS}DigestValue").text = b64encode(certificate_digest).decode()
        issuer_serial = etree.SubElement(reference, f"{XADES}IssuerSerial")
        etree.SubElement(
            issuer_serial, f"{DS}X509IssuerName"
        ).text = certificate.issuer.rfc4514_string()
        etree.SubElement(issuer_serial, f"{DS}X509SerialNumber").text = str(
            certificate.serial_number
        )
