from datetime import datetime

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.serialization import pkcs12

from invoicing.adapters.signing.scoped_xml_signer import MIN_RSA_BITS
from invoicing.adapters.signing.sri_signature_verifier import verify_signature
from invoicing.ports.services.certificate_material import CertificateMaterial


def _public(certificate: x509.Certificate) -> rsa.RSAPublicKey:
    public = certificate.public_key()
    if not isinstance(public, rsa.RSAPublicKey) or public.key_size < MIN_RSA_BITS:
        raise ValueError("Invalid signing key")
    return public


def confirms_pair(material: CertificateMaterial, fingerprint: str) -> bool:
    key, certificate, _chain = pkcs12.load_key_and_certificates(material.pkcs12, material.password)
    return (
        certificate is not None
        and isinstance(key, rsa.RSAPrivateKey)
        and certificate.fingerprint(hashes.SHA256()).hex() == fingerprint
        and key.public_key() == _public(certificate)
    )


class RegisteredSignature:
    def expiration(self, der: bytes, now: datetime) -> int:
        certificate = x509.load_der_x509_certificate(der)
        _public(certificate)
        if not certificate.not_valid_before_utc <= now < certificate.not_valid_after_utc:
            raise ValueError("Certificate outside validity interval")
        extensions = certificate.extensions
        try:
            usage = extensions.get_extension_for_class(x509.KeyUsage).value
            if not usage.digital_signature and not usage.content_commitment:
                raise ValueError("Certificate cannot sign")
        except x509.ExtensionNotFound:
            pass
        return int(certificate.not_valid_after_utc.timestamp())

    def possession(self, der: bytes, challenge: bytes, proof: bytes) -> None:
        try:
            _public(x509.load_der_x509_certificate(der)).verify(
                proof, challenge, padding.PKCS1v15(), hashes.SHA256()
            )
        except InvalidSignature:
            raise ValueError("Invalid possession proof") from None

    def verify(self, der: bytes, original: bytes, signed: bytes) -> None:
        verify_signature(signed, x509.load_der_x509_certificate(der), original=original)
