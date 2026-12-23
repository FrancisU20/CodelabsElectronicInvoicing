from collections.abc import Callable

from invoicing.adapters.email.signed_invoice_fields import signed_invoice_fields
from invoicing.application.delivery.delivery_notice import DeliveryNotice
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.templates.invoice_template_fields import InvoiceTemplateFields


def delivery_notice_fields(
    signed_content: Callable[[DocumentProgress], bytes], notice: DeliveryNotice
) -> InvoiceTemplateFields:
    return signed_invoice_fields(signed_content(notice.progress), authorized=notice.authorized)
