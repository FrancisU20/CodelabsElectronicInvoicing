from html import escape
from string import Template

from invoicing.application.templates.email_template import EmailTemplate
from invoicing.application.templates.invoice_template_fields import InvoiceTemplateFields


def render_invoice_email(template: EmailTemplate, fields: InvoiceTemplateFields) -> EmailTemplate:
    substitutions = fields.substitutions()
    escaped = {name: escape(value, quote=True) for name, value in substitutions.items()}
    return EmailTemplate(
        Template(template.subject).substitute(substitutions),
        Template(template.html).substitute(escaped),
        Template(template.text).substitute(substitutions),
    )
