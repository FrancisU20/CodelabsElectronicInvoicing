from dataclasses import dataclass

from invoicing.application.templates.template_revision import TemplateRevision
from invoicing.application.templates.template_scope import TemplateScope


@dataclass(frozen=True, slots=True)
class TemplateSnapshot:
    scope: TemplateScope
    revision: TemplateRevision
    logo: bytes | None = None
