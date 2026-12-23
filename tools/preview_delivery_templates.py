from argparse import ArgumentParser
from base64 import b64encode
from dataclasses import replace
from json import loads
from pathlib import Path

from invoicing.adapters.email.signed_invoice_fields import signed_invoice_fields
from invoicing.adapters.ride.branded_invoice_layout import BrandedInvoiceLayout
from invoicing.adapters.ride.invoice_ride import InvoiceRide
from invoicing.adapters.signing.sri_invoice_xml import SriInvoiceXml
from invoicing.adapters.signing.xml_parser import parse_invoice
from invoicing.application.templates.email_template import EmailTemplate
from invoicing.application.templates.invoice_template_fields import InvoiceTemplateFields
from invoicing.application.templates.render_invoice_email import render_invoice_email
from invoicing.application.templates.ride_template import RideTemplate
from invoicing.application.templates.template_channel import TemplateChannel
from invoicing.application.templates.template_revision import TemplateRevision

ROOT = Path(__file__).resolve().parent.parent
BRAND = ROOT / "templates" / "codelabs"
FIXTURE = ROOT / "tests" / "fixtures" / "codelabs_invoice_preview.xml"
HOSTED_LOGO = "https://codelabsecuador.com/icon-192.png"
PREVIEW_AUTHORIZATION_TIMESTAMP = "10/12/2026 10:30:00"


def email_template() -> EmailTemplate:
    return EmailTemplate(
        (BRAND / "subject.txt").read_text().strip(),
        (BRAND / "email.html").read_text(),
        (BRAND / "email.txt").read_text(),
    )


def ride_template() -> RideTemplate:
    revision = TemplateRevision.read(
        1, TemplateChannel.RIDE, loads((BRAND / "ride.json").read_text())
    )
    if not isinstance(revision.template, RideTemplate):
        raise ValueError("RIDE template unavailable")
    return revision.template


def invoice_fields(invoice: bytes, *, authorized: bool) -> InvoiceTemplateFields:
    return signed_invoice_fields(invoice, authorized=authorized)


def write_email_preview(output: Path, invoice: bytes, *, authorized: bool) -> None:
    email = render_invoice_email(email_template(), invoice_fields(invoice, authorized=authorized))
    embedded_logo = "data:image/png;base64," + b64encode((BRAND / "logo.png").read_bytes()).decode()
    output.write_text(email.html.replace(HOSTED_LOGO, embedded_logo))


def main() -> None:
    parser = ArgumentParser(
        description="Render the Codelabs tenant templates with a synthetic invoice"
    )
    parser.add_argument("output", type=Path)
    arguments = parser.parse_args()
    arguments.output.mkdir(parents=True, exist_ok=True)
    invoice = FIXTURE.read_bytes()
    SriInvoiceXml().validate(invoice)
    write_email_preview(arguments.output / "codelabs-email-issued.html", invoice, authorized=False)
    write_email_preview(
        arguments.output / "codelabs-email-authorized.html", invoice, authorized=True
    )
    preview_style = replace(
        ride_template(), footer="Codelabs Ecuador · Muestra sin validez tributaria"
    )
    wordmark = (BRAND / "ride-wordmark.png").read_bytes()
    pdf = InvoiceRide(BrandedInvoiceLayout(preview_style, wordmark)).render(
        invoice,
        authorization_number=parse_invoice(invoice).findtext("infoTributaria/claveAcceso"),
        authorization_timestamp=PREVIEW_AUTHORIZATION_TIMESTAMP,
    )
    (arguments.output / "codelabs-ride.pdf").write_bytes(pdf)


if __name__ == "__main__":
    main()
