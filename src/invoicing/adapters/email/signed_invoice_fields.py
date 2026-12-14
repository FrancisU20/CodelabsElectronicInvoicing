from invoicing.adapters.signing.document_xml_profile import DocumentXmlProfile
from invoicing.adapters.signing.xml_parser import parse_invoice
from invoicing.application.templates.invoice_template_fields import InvoiceTemplateFields


def signed_invoice_fields(invoice: bytes) -> InvoiceTemplateFields:
    root = parse_invoice(invoice)
    profile = DocumentXmlProfile.identify(root)
    serial = "-".join(
        root.findtext(f"infoTributaria/{name}") or "" for name in ("estab", "ptoEmi", "secuencial")
    )
    return InvoiceTemplateFields(
        root.findtext(f"{profile.information}/{profile.recipient_name}") or "",
        serial,
        root.findtext(f"{profile.information}/fechaEmision") or "",
        profile.total_text(root),
        profile.title,
        profile.total_label,
    )
