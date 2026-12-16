import argparse
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from getpass import getpass
from pathlib import Path
from secrets import randbelow

import httpx
import xmlsec
from lxml import etree
from signxml.exceptions import SignXMLException

from invoicing.adapters.signing.sri_invoice_xml import SriInvoiceXml
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.series.invoice_number import InvoiceNumber
from invoicing.domain.access_key import AccessKey
from invoicing.domain.civil_date import EstablishmentZone, civil_date
from invoicing.domain.document_family import DocumentFamily
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.invoice_issuer import InvoiceIssuer
from invoicing.ports.services.rimpe_profile import RimpeProfile
from tools.xades_spike.certification_invoice import (
    DEFAULT_SERIES_PART,
    DEFAULT_VAT,
    RIMPE_LEGENDS,
    VAT_CODES,
    CertificationInvoice,
)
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


def _prepare(arguments: argparse.Namespace) -> None:
    output_path = _outside_checkout(arguments.output)
    invoice = CertificationInvoice(
        ruc=arguments.ruc,
        business_name=arguments.business_name,
        address=arguments.address,
        establishment=arguments.establishment,
        emission_point=arguments.emission_point,
        rimpe=arguments.rimpe,
        accounting_required=arguments.accounting_required,
        vat=arguments.vat,
    )
    payload = invoice.to_xml(civil_date(datetime.now(UTC), EstablishmentZone.GUAYAQUIL))
    if arguments.schema is not None:
        validate_schema(payload, arguments.schema)
    _write_private(output_path, payload)
    print("XML_PREPARED")


def _prepare_credit_note(arguments: argparse.Namespace) -> None:
    original = _outside_checkout(arguments.original_xml).read_bytes()
    source = AccessKey.decode(certification_key(original))
    if source.document_type != DocumentFamily.INVOICE:
        raise ValueError("The modified document must be a certification invoice")
    buyer = parse_xml(original).find("infoFactura")
    payload = json.loads(_outside_checkout(arguments.payload).read_text())
    if buyer is None or not isinstance(payload, dict):
        raise ValueError("Expected an invoice buyer and a credit note JSON object")
    scoped = {
        **payload,
        "documentType": DocumentFamily.CREDIT_NOTE,
        "tipoIdentificacionComprador": buyer.findtext("tipoIdentificacionComprador", ""),
        "razonSocialComprador": buyer.findtext("razonSocialComprador", ""),
        "identificacionComprador": buyer.findtext("identificacionComprador", ""),
        "numDocModificado": f"{source.establishment}-{source.emission_point}-{source.sequential}",
        "fechaEmisionDocSustento": source.issue_date.strftime("%d/%m/%Y"),
    }
    scope = AdmissionScope(
        "certification", "operator", FiscalEnvironment.CERTIFICATION, 0, source.issuer_tax_id
    )
    key = InvoiceNumber.read(scope, scoped, DocumentFamily.CREDIT_NOTE).access_key(
        f"{randbelow(100_000_000):08d}"
    )
    issuer = InvoiceIssuer(
        source.issuer_tax_id,
        arguments.business_name,
        arguments.address,
        arguments.provider_ruc,
        arguments.accounting_required,
        RimpeProfile(arguments.rimpe),
    )
    content = SriInvoiceXml().render(issuer, key, scoped)
    _write_private(_outside_checkout(arguments.output), content)
    print("XML_PREPARED")


def _sign(arguments: argparse.Namespace, invoice: bytes) -> None:
    if parse_xml(invoice).find(f".//{DS}Signature") is not None:
        raise ValueError("Provide an unsigned invoice")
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
            outcome = receive(client, signed)
        print(f"{outcome.status} {','.join(outcome.codes)}".strip())
        if outcome.status != "RECIBIDA":
            raise SystemExit(2)
        return
    print("XSD_AND_SIGNATURE_VALID")


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Local XAdES experiment for SRI certification")
    operations = parser.add_subparsers(dest="operation", required=True)
    preparation = operations.add_parser("prepare", help="Build an unsigned certification invoice")
    preparation.add_argument("--ruc", required=True)
    preparation.add_argument("--business-name", required=True)
    preparation.add_argument("--address", required=True)
    preparation.add_argument("--output", type=Path, required=True)
    preparation.add_argument("--establishment", default=DEFAULT_SERIES_PART)
    preparation.add_argument("--emission-point", default=DEFAULT_SERIES_PART)
    preparation.add_argument("--rimpe", choices=RIMPE_LEGENDS)
    preparation.add_argument("--accounting-required", action="store_true")
    preparation.add_argument("--vat", type=int, choices=VAT_CODES, default=DEFAULT_VAT)
    preparation.add_argument("--schema", type=Path)
    credit = operations.add_parser("prepare-credit-note", help="Build a certification credit note")
    credit.add_argument("--original-xml", type=Path, required=True)
    credit.add_argument("--payload", type=Path, required=True)
    credit.add_argument("--output", type=Path, required=True)
    credit.add_argument("--business-name", required=True)
    credit.add_argument("--address", required=True)
    credit.add_argument("--provider-ruc", required=True)
    credit.add_argument("--accounting-required", action="store_true")
    credit.add_argument("--rimpe", choices=tuple(RimpeProfile), default=RimpeProfile.NONE)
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
        if arguments.operation == "prepare":
            _prepare(arguments)
            return
        if arguments.operation == "prepare-credit-note":
            _prepare_credit_note(arguments)
            return
        invoice = arguments.invoice.read_bytes()
        access_key = certification_key(invoice)
        if arguments.operation == "sign":
            _sign(arguments, invoice)
            return
        with httpx.Client(timeout=30.0, trust_env=False) as client:
            outcome = authorize(client, access_key)
        print(f"{outcome.status} {','.join(outcome.codes)}".strip())
        if outcome.status != "AUTORIZADO":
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
