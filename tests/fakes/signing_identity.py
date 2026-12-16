from datetime import timedelta

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12

from invoicing.ports.services.certificate_material import CertificateMaterial
from tests.acceptance.test_series_turn import START

SYNTHETIC_PIN = b"fixture-pin"


def generate_identity(key_size: int = 2048) -> tuple[CertificateMaterial, str]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=key_size)
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Synthetic SRI signer")])
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(private_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(START - timedelta(days=1))
        .not_valid_after(START + timedelta(days=1))
        .sign(private_key, hashes.SHA256())
    )
    encrypted = pkcs12.serialize_key_and_certificates(
        b"synthetic",
        private_key,
        certificate,
        None,
        serialization.BestAvailableEncryption(SYNTHETIC_PIN),
    )
    return CertificateMaterial(encrypted, SYNTHETIC_PIN), certificate.fingerprint(
        hashes.SHA256()
    ).hex()
