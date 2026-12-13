import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from cryptography import x509
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from cryptography.hazmat.primitives.serialization import pkcs12
from lxml import etree

from tools.xades_spike.invoice import DOCUMENT_ID, parse_xml
from tools.xades_spike.sri_profile_signer import SriProfileSigner

JAVA_CLASSES = Path(__file__).parent / "build/classes"


def read_identity(path: Path, password: str) -> tuple[RSAPrivateKey, x509.Certificate]:
    private_key, certificate, _chain = pkcs12.load_key_and_certificates(
        path.read_bytes(), password.encode("utf-8")
    )
    if not isinstance(private_key, RSAPrivateKey) or certificate is None:
        raise ValueError("Expected an RSA signing key and its certificate")
    if private_key.key_size < 2048:
        raise ValueError("Expected an RSA key of at least 2048 bits")
    return private_key, certificate


def sign_python(invoice: bytes, private_key: RSAPrivateKey, certificate: x509.Certificate) -> bytes:
    signed = SriProfileSigner().sign(
        parse_xml(invoice),
        key=private_key,
        cert=[certificate],
        reference_uri=f"#{DOCUMENT_ID}",
        id_attribute="id",
    )
    return etree.tostring(signed, encoding="UTF-8", xml_declaration=True)


def sign_java(invoice: bytes, pkcs12_path: Path, password: str, dependencies: str) -> bytes:
    if {"\n", "\r"}.intersection(password):
        raise ValueError("Java signer requires a single-line password")
    if not JAVA_CLASSES.is_dir() or not dependencies.strip():
        raise ValueError("Build the Java candidate and supply its dependency classpath first")
    with TemporaryDirectory(prefix="xades-spike-") as directory:
        source = Path(directory) / "unsigned.xml"
        target = Path(directory) / "signed.xml"
        source.write_bytes(invoice)
        classpath = os.pathsep.join((str(JAVA_CLASSES), dependencies.strip()))
        subprocess.run(
            ["java", "-cp", classpath, "InvoiceSigner", str(source), str(pkcs12_path), str(target)],
            input=password.encode("utf-8") + b"\n",
            capture_output=True,
            check=True,
            timeout=30,
        )
        return target.read_bytes()
