from invoicing.adapters.signing.xml_parser import parse_invoice
from invoicing.application.templates.invoice_template_fields import InvoiceTemplateFields


def signed_invoice_fields(invoice: bytes) -> InvoiceTemplateFields:
    root = parse_invoice(invoice)
    serial = "-".join(
        root.findtext(f"infoTributaria/{name}") or "" for name in ("estab", "ptoEmi", "secuencial")
    )
    return InvoiceTemplateFields(
        root.findtext("infoFactura/razonSocialComprador") or "",
        serial,
        root.findtext("infoFactura/fechaEmision") or "",
        root.findtext("infoFactura/importeTotal") or "",
    )
