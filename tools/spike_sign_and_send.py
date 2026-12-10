import argparse
import os
import subprocess
import sys
from getpass import getpass
from pathlib import Path

import httpx
import xmlsec
from lxml import etree
from signxml.exceptions import SignXMLException

from tools.xades_spike.invoice import DS, certification_key, parse_xml, validate_schema
from tools.xades_spike.signing import read_identity, sign_java, sign_python
from tools.xades_spike.sri import authorize, receive
from tools.xades_spike.verification import RSA_SHA1, verify_signature

REPOSITORY = Path(__file__).resolve().parent.parent


def _outside_checkout(path: Path) -> Path:
    resolved = path.resolve()
    if resolved.is_relative_to(REPOSITORY):
        raise ValueError("Keep certificates and generated XML outside the repository")
    return resolved


def _write_private(path: Path, payload: bytes) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as destination:
        destination.write(payload)


def _sign(arguments: argparse.Namespace, invoice: bytes) -> None:
    if parse_xml(invoice).find(f".//{DS}Signature") is not None:
        raise ValueError("Provide an unsigned invoice")
    if arguments.send and arguments.java_classpath is None:
        raise ValueError("Certification submission requires the Java RSA-SHA1 candidate")
    validate_schema(invoice, arguments.schema)
    certificate_path = _outside_checkout(arguments.pkcs12)
    output_path = _outside_checkout(arguments.output)
    if not sys.stdin.isatty():
        raise ValueError("Run in a terminal for hidden password entry")
    password = getpass("PKCS#12 password: ")
    private_key, certificate = read_identity(certificate_path, password)
    signed = (
        sign_java(invoice, certificate_path, password, arguments.java_classpath.read_text())
        if arguments.java_classpath is not None
        else sign_python(invoice, private_key, certificate)
    )
    validate_schema(signed, arguments.schema)
    if certification_key(signed) != certification_key(invoice):
        raise ValueError("The signed invoice has a different access key")
    algorithm = verify_signature(signed, certificate)
    if arguments.send and algorithm != RSA_SHA1:
        raise ValueError("Unexpected signature algorithm for certification")
    _write_private(output_path, signed)
    if arguments.send:
        with httpx.Client(timeout=30.0, trust_env=False) as client:
            status = receive(client, signed)
        print(status)
        if status != "RECIBIDA":
            raise SystemExit(2)
        return
    print("XSD_AND_SIGNATURE_VALID")


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Local XAdES experiment for SRI certification")
    operations = parser.add_subparsers(dest="operation", required=True)
    signing = operations.add_parser("sign", help="Sign and verify, optionally send once to celcer")
    signing.add_argument("invoice", type=Path)
    signing.add_argument("--schema", type=Path, required=True)
    signing.add_argument("--pkcs12", type=Path, required=True)
    signing.add_argument("--output", type=Path, required=True)
    signing.add_argument("--java-classpath", type=Path)
    signing.add_argument("--send", action="store_true")
    authorization = operations.add_parser("authorize", help="Look up a prior submission in celcer")
    authorization.add_argument("invoice", type=Path)
    return parser.parse_args()


def main() -> None:
    arguments = _arguments()
    try:
        invoice = arguments.invoice.read_bytes()
        access_key = certification_key(invoice)
        if arguments.operation == "sign":
            _sign(arguments, invoice)
            return
        with httpx.Client(timeout=30.0, trust_env=False) as client:
            status = authorize(client, access_key)
        print(status)
        if status != "AUTORIZADO":
            raise SystemExit(2)
    except (
        OSError,
        ValueError,
        etree.LxmlError,
        httpx.HTTPError,
        SignXMLException,
        subprocess.SubprocessError,
        xmlsec.Error,
    ) as error:
        raise SystemExit(f"Certification spike failed ({type(error).__name__})") from None


if __name__ == "__main__":
    main()
