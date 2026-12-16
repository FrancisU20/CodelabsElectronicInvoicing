from collections.abc import Callable

from invoicing.application.delivery.delivery_journal import DeliveryJournal
from invoicing.application.delivery.delivery_notice import DeliveryNotice
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.templates.email_template import EmailTemplate
from invoicing.application.templates.invoice_template_fields import InvoiceTemplateFields
from invoicing.application.templates.render_invoice_email import render_invoice_email
from invoicing.application.templates.template_archive import TemplateArchive
from invoicing.application.templates.template_catalog import TemplateCatalog
from invoicing.application.templates.template_channel import TemplateChannel
from invoicing.application.templates.template_scope import TemplateScope
from invoicing.domain.document_family import DocumentFamily
from invoicing.ports.services.email_content import EmailContent


class NoticeEmailTemplate:
    def __init__(
        self,
        catalog: TemplateCatalog,
        archive: TemplateArchive,
        journal: DeliveryJournal,
        invoice_fields: Callable[[DocumentProgress], InvoiceTemplateFields],
    ) -> None:
        self._catalog = catalog
        self._archive = archive
        self._journal = journal
        self._invoice_fields = invoice_fields

    def render(self, notice: DeliveryNotice) -> EmailContent | None:
        if notice.family is DocumentFamily.CREDIT_NOTE:
            return None
        target = notice.progress.target
        scope = TemplateScope(target.environment, target.issuer_id)
        snapshot = self._journal.pin_email(
            notice,
            lambda: self._catalog.evidence(scope, TemplateChannel.EMAIL),
            lambda evidence: self._archive.load(scope, TemplateChannel.EMAIL, evidence),
        )
        if snapshot is None:
            return None
        definition = snapshot.revision.template
        if not isinstance(definition, EmailTemplate):
            raise ValueError("Invalid delivery email template channel")
        rendered = render_invoice_email(definition, self._invoice_fields(notice.progress))
        return EmailContent(rendered.subject, rendered.html, rendered.text)
