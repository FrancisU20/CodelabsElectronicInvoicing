from invoicing.adapters.signing.document_xml_profile import DocumentXmlProfile
from invoicing.adapters.signing.xml_parser import parse_invoice
from invoicing.application.templates.invoice_template_fields import InvoiceTemplateFields


def signed_invoice_fields(invoice: bytes) -> InvoiceTemplateFields:
    root = parse_invoice(invoice)
    profile = DocumentXmlProfile.identify(root)
    serial = "-".join(
        root.findtext(f"infoTributaria/{name}") or "" for name in ("estab", "ptoEmi", "secuencial")
    )
    total = profile.total_text(root)
    amount_text = (
        root.findtext(f"{profile.information}/{profile.amount_field}", "")
        if profile.amount_field
        else f"USD {total}"
    )
    recipient_path = profile.recipient_path or profile.information
    return InvoiceTemplateFields(
        root.findtext(f"{recipient_path}/{profile.recipient_name}") or "",
        serial,
        profile.issue_date(root),
        total,
        profile.title,
        profile.total_label,
        amount_text,
    )
